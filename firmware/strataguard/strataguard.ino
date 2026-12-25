#include <Arduino.h>
#include <WebServer.h>
#include <WiFi.h>
#include <Wire.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <math.h>

#include "alerts.h"
#include "blackbox.h"
#include "ble_beacon.h"
#include "config.h"

namespace {

BlackboxLogger g_blackbox;
WebServer      g_server(WEB_SERVER_PORT);

bool     g_wifiEnabled = false;
bool     g_serverStarted = false;
bool     g_espNowReady = false;
uint32_t g_wifiConnectStartMs = 0;
uint32_t g_lastEspNowMs = 0;
uint32_t g_nodeId = 0;
const uint8_t ESPNOW_BCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// Mode switch state (hybrid hardware switch + software Serial override)
DeviceMode g_mode = DeviceMode::STATIC;
int        g_lastRawSwitch = HIGH;
int        g_debouncedSwitch = HIGH;
uint32_t   g_lastSwitchChangeMs = 0;
bool       g_modeSoftwareOverride = false;

// Sensor baselines & state
int32_t  g_mq4Baseline = 0;
int32_t  g_mq7Baseline = 0;
int32_t  g_mq4WindowRef = 0;
uint32_t g_mq4WindowMs = 0;
int16_t  g_mq4Delta = 0;
uint32_t g_mq4SurgeUntilMs = 0;
uint16_t g_coTrend = 0;

// MPU-6050 & motion state
bool     g_mpuReady = false;
bool     g_debugTelemetry = false;
uint16_t g_prevAccelMg = 1000;
uint16_t g_peakGMg = 1000;
uint32_t g_lastSampleMs = 0;
uint32_t g_lastDebugMs = 0;
uint32_t g_lastShockMs = 0;
bool     g_shockLogged = false;
uint32_t g_shockAlertUntilMs = 0;
uint32_t g_motionlessStartMs = 0;
uint32_t g_lastWobbleMs = 0;
uint8_t  g_motionActiveSamples = 0;
uint8_t  g_mpuErrorStreak = 0;

// Per-type blackbox event log cooldown state
uint32_t g_lastMq4LogMs = 0;
bool     g_mq4Logged = false;
uint32_t g_lastCoWobbleLogMs = 0;
bool     g_coWobbleLogged = false;
uint32_t g_lastSosLogMs = 0;
bool     g_sosLogged = false;

uint32_t deriveNodeId() {
  uint64_t mac = ESP.getEfuseMac();
  return static_cast<uint32_t>((mac >> 16) ^ (mac & 0xFFFFFFFFULL));
}

bool initMpu6050() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x75);  // WHO_AM_I
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(MPU_ADDR, static_cast<uint8_t>(1), static_cast<uint8_t>(true)) != 1) {
    return false;
  }
  uint8_t whoAmI = Wire.read();
  if (whoAmI != 0x68 && whoAmI != 0x70 && whoAmI != 0x98) {
    return false;
  }

  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B);  // PWR_MGMT_1
  Wire.write(0x00);  // Wake up MPU-6050
  if (Wire.endTransmission(true) != 0) {
    return false;
  }

  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x1C);  // ACCEL_CONFIG
  Wire.write(0x10);  // +-8g full scale (4096 LSB/g)
  return Wire.endTransmission(true) == 0;
}

bool readMpuAccelMg(uint16_t& outAccelMg) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B);  // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) {
    return false;
  }

  uint8_t count = Wire.requestFrom(MPU_ADDR, static_cast<uint8_t>(6), static_cast<uint8_t>(true));
  if (count != 6) {
    return false;
  }

  int16_t ax = static_cast<int16_t>((Wire.read() << 8) | Wire.read());
  int16_t ay = static_cast<int16_t>((Wire.read() << 8) | Wire.read());
  int16_t az = static_cast<int16_t>((Wire.read() << 8) | Wire.read());

  float gx = static_cast<float>(ax) / 4096.0f;
  float gy = static_cast<float>(ay) / 4096.0f;
  float gz = static_cast<float>(az) / 4096.0f;
  float magG = sqrtf(gx * gx + gy * gy + gz * gz);

  uint32_t mg = static_cast<uint32_t>(magG * 1000.0f);
  outAccelMg = (mg > 65535U) ? 65535U : static_cast<uint16_t>(mg);
  return true;
}

void zeroGasBaselines() {
  int32_t sum4 = 0;
  int32_t sum7 = 0;
  for (uint8_t i = 0; i < BASELINE_AVG_SAMPLES; ++i) {
    sum4 += analogRead(MQ4_PIN);
    sum7 += analogRead(MQ7_PIN);
    delay(5);
  }
  g_mq4Baseline = sum4 / BASELINE_AVG_SAMPLES;
  g_mq7Baseline = sum7 / BASELINE_AVG_SAMPLES;
  g_mq4WindowRef = g_mq4Baseline;
  g_mq4WindowMs = millis();
  g_mq4Delta = 0;
  g_mq4SurgeUntilMs = 0;
  g_coTrend = 0;

  Serial.printf("[CAL] Baselines zeroed: MQ4=%ld MQ7=%ld\n",
                static_cast<long>(g_mq4Baseline),
                static_cast<long>(g_mq7Baseline));
}

void updateModeSwitch(uint32_t nowMs) {
  int raw = digitalRead(SWITCH_PIN);
  if (raw != g_lastRawSwitch) {
    g_lastRawSwitch = raw;
    g_lastSwitchChangeMs = nowMs;
  }

  if (nowMs - g_lastSwitchChangeMs >= MODE_DEBOUNCE_MS) {
    // Physical switch change always overrides any prior software command
    if (raw != g_debouncedSwitch) {
      g_debouncedSwitch = raw;
      g_modeSoftwareOverride = false;
    }
    if (!g_modeSoftwareOverride) {
      DeviceMode nextMode = (g_debouncedSwitch == LOW) ? DeviceMode::HANDHELD : DeviceMode::STATIC;
      if (nextMode != g_mode) {
        g_mode = nextMode;
        g_motionlessStartMs = nowMs;
        Serial.printf("[MODE] Switched to %s (hardware)\n",
                      (g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC");
      }
    }
  }
}

void setupWebServer() {
  g_server.on("/blackbox", HTTP_GET, []() {
    g_server.send(200, "application/json", g_blackbox.exportJson());
  });

  g_server.on("/status", HTTP_GET, []() {
    String json = String("{\"node_id\":") + String(g_nodeId) +
                  ",\"mode\":\"" + ((g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC") + "\"" +
                  ",\"mq4_delta\":" + String(g_mq4Delta) +
                  ",\"co_trend\":" + String(g_coTrend) +
                  ",\"peak_g_mg\":" + String(g_peakGMg) +
                  ",\"event_count\":" + String(g_blackbox.getEventCount()) + "}";
    g_server.send(200, "application/json", json);
  });

  g_server.begin();
  g_serverStarted = true;
  Serial.print("[WIFI] WebServer started at http://");
  Serial.println(WiFi.localIP());
}

void disableWifiSync(const char* logMessage) {
  g_wifiEnabled = false;
  if (g_serverStarted) {
    g_server.stop();
    g_serverStarted = false;
  }
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  Serial.println(logMessage);
}

void toggleWifiSync() {
  if (!g_wifiEnabled) {
    g_wifiEnabled = true;
    g_wifiConnectStartMs = millis();
    bleBeaconStop();
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    Serial.printf("[WIFI] Sync test ON: connecting to %s\n", WIFI_SSID);
  } else {
    disableWifiSync("[WIFI] Sync test OFF: BLE beacon resumed");
  }
}

void logHazardEventWithCooldown(const char* eventType,
                                uint16_t peakGMg,
                                uint32_t nowMs,
                                uint32_t cooldownMs,
                                uint32_t& lastLogMs,
                                bool& hasLogged) {
  if (hasLogged && (nowMs - lastLogMs < cooldownMs)) {
    return;
  }
  lastLogMs = nowMs;
  hasLogged = true;
  if (g_blackbox.appendEvent(nowMs, eventType, peakGMg, static_cast<uint8_t>(g_mode), g_nodeId)) {
    Serial.printf("[BLACKBOX] Logged %s peak=%u mg\n", eventType, peakGMg);
  }
}

void handleSerialCommands() {
  while (Serial.available() > 0) {
    char cmd = static_cast<char>(Serial.read());
    switch (cmd) {
      case 'z':
      case 'Z':
        zeroGasBaselines();
        break;
      case 'w':
      case 'W':
        toggleWifiSync();
        break;
      case 'd':
      case 'D':
        g_debugTelemetry = !g_debugTelemetry;
        Serial.printf("[DBG] Live telemetry %s\n", g_debugTelemetry ? "ON" : "OFF");
        break;
      case 'm':
      case 'M':
        g_modeSoftwareOverride = true;
        g_mode = (g_mode == DeviceMode::HANDHELD) ? DeviceMode::STATIC : DeviceMode::HANDHELD;
        g_motionlessStartMs = millis();
        Serial.printf("[MODE] Switched to %s (software)\n",
                      (g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC");
        break;
      case 't':
      case 'T':
        if (g_blackbox.simulateTamper()) {
          Serial.println("[TAMPER] Record modified without updating hash chain:");
          Serial.println(g_blackbox.exportJson());
        } else {
          Serial.println("[TAMPER] No blackbox records available to tamper");
        }
        break;
      default:
        break;
    }
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(100);
  Serial.println("[BOOT] StrataGuard + Blind-Visor initializing...");

  pinMode(SWITCH_PIN, INPUT_PULLUP);
  g_lastRawSwitch = digitalRead(SWITCH_PIN);
  g_debouncedSwitch = g_lastRawSwitch;
  g_mode = (g_debouncedSwitch == LOW) ? DeviceMode::HANDHELD : DeviceMode::STATIC;
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);

  alertsInit();
  Serial.printf("[MODE] Boot mode: %s (GPIO14=%s)\n",
                (g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC",
                (g_debouncedSwitch == LOW) ? "LOW" : "HIGH");

  Wire.begin(MPU_SDA, MPU_SCL);
  g_mpuReady = initMpu6050();
  Serial.printf("[MPU] MPU-6050 %s\n", g_mpuReady ? "ready" : "not detected");

  if (g_blackbox.begin()) {
    Serial.printf("[BLACKBOX] LittleFS mounted, events=%u\n", g_blackbox.getEventCount());
  } else {
    Serial.println("[BLACKBOX] LittleFS mount failed");
  }

  g_nodeId = deriveNodeId();

  WiFi.mode(WIFI_STA);
  esp_wifi_set_channel(1, WIFI_SECOND_CHAN_NONE);
  if (esp_now_init() == ESP_OK) {
    esp_now_peer_info_t peer{};
    memcpy(peer.peer_addr, ESPNOW_BCAST_MAC, 6);
    peer.channel = 1;
    peer.encrypt = false;
    if (esp_now_add_peer(&peer) == ESP_OK) {
      g_espNowReady = true;
    }
  }
  Serial.printf("[ESP-NOW] Broadcast relay %s\n", g_espNowReady ? "ready (ch 1)" : "init failed");

  bleBeaconInit(g_nodeId);
  Serial.printf("[BLE] Survival beacon ready, node_id=0x%08lX\n", static_cast<unsigned long>(g_nodeId));

  zeroGasBaselines();
  g_motionlessStartMs = millis();

  Serial.println("[READY] Commands: 'z'=zero baseline, 'w'=toggle Wi-Fi sync, 'm'=toggle mode, 'd'=debug, 't'=simulate tamper");
}

void loop() {
  uint32_t nowMs = millis();

  handleSerialCommands();
  updateModeSwitch(nowMs);

  // Manage Wi-Fi & HTTP sync server
  bool wifiOnline = g_wifiEnabled && (WiFi.status() == WL_CONNECTED);
  if (g_wifiEnabled && !wifiOnline && (nowMs - g_wifiConnectStartMs >= WIFI_CONNECT_TIMEOUT_MS)) {
    disableWifiSync("[WIFI] Connect timeout: falling back to BLE beacon");
  }
  if (wifiOnline) {
    if (!g_serverStarted) {
      setupWebServer();
    }
    g_server.handleClient();
  }

  // Periodic sensor sampling
  static uint8_t s_alertFlags = 0;
  if (nowMs - g_lastSampleMs >= SENSOR_SAMPLE_INTERVAL_MS) {
    g_lastSampleMs = nowMs;

    // 1. Read MQ-4 and MQ-7 on ADC1
    int32_t mq4Raw = analogRead(MQ4_PIN);
    int32_t mq7Raw = analogRead(MQ7_PIN);

    bool mq4Surge = false;
    if (nowMs < WARMUP_BASELINE_MS) {
      // Continuously track heater warmup so Power Bank boot never triggers false alarms
      g_mq4Baseline     = mq4Raw;
      g_mq7Baseline     = mq7Raw;
      g_mq4WindowRef    = mq4Raw;
      g_mq4WindowMs     = nowMs;
      g_mq4Delta        = 0;
      g_coTrend         = 0;
      g_mq4SurgeUntilMs = 0;
    } else {
      long rawDelta4 = mq4Raw - g_mq4Baseline;
      g_mq4Delta = static_cast<int16_t>(constrain(rawDelta4, -32768L, 32767L));

      bool mq4SurgeRaw = (g_mq4Delta >= MQ4_SURGE_DELTA_ADC) ||
                         ((mq4Raw - g_mq4WindowRef) >= MQ4_ROR_STEP_ADC);
      if (mq4SurgeRaw) {
        g_mq4SurgeUntilMs = nowMs + MQ4_SURGE_HOLD_MS;
      }
      mq4Surge = (nowMs < g_mq4SurgeUntilMs);
      if (nowMs - g_mq4WindowMs >= MQ4_ROR_WINDOW_MS) {
        g_mq4WindowMs = nowMs;
        g_mq4WindowRef = mq4Raw;
      }

      int32_t coExcess = mq7Raw - g_mq7Baseline;
      if (coExcess > CO_DELTA_DEADBAND_ADC) {
        uint32_t nextTrend = static_cast<uint32_t>(g_coTrend) + static_cast<uint32_t>(coExcess / 16);
        g_coTrend = (nextTrend > 65535U) ? 65535U : static_cast<uint16_t>(nextTrend);
      } else if (g_coTrend > 0) {
        g_coTrend--;
      }
    }

    // Reset g_peakGMg when shock hold expires
    if (g_shockAlertUntilMs != 0 && nowMs >= g_shockAlertUntilMs) {
      g_shockAlertUntilMs = 0;
      g_peakGMg = g_prevAccelMg;
    }

    // 2. Read MPU-6050 acceleration
    uint16_t accelMg = g_prevAccelMg;
    uint16_t deltaMg = 0;
    if (g_mpuReady && readMpuAccelMg(accelMg)) {
      g_mpuErrorStreak = 0;
      deltaMg = (accelMg > g_prevAccelMg)
                    ? (accelMg - g_prevAccelMg)
                    : (g_prevAccelMg - accelMg);
      g_prevAccelMg = accelMg;

      if (accelMg > g_peakGMg) {
        g_peakGMg = accelMg;
      }

      if (deltaMg >= WOBBLE_DELTA_MG) {
        g_lastWobbleMs = nowMs;
      }

      if (accelMg >= SHOCK_THRESHOLD_MG &&
          (!g_shockLogged || (nowMs - g_lastShockMs >= SHOCK_COOLDOWN_MS))) {
        g_shockAlertUntilMs = nowMs + SHOCK_ALERT_HOLD_MS;
        logHazardEventWithCooldown("VIBRATION_EVENT",
                                   accelMg,
                                   nowMs,
                                   SHOCK_COOLDOWN_MS,
                                   g_lastShockMs,
                                   g_shockLogged);
      }

      if (g_mode == DeviceMode::HANDHELD) {
        // Require either a clear surge (>2x threshold) or 2 consecutive samples > threshold
        // so single-sample MPU-6050 noise never resets the 15s motionless timer.
        if (deltaMg > (MOTIONLESS_DELTA_MG * 2U)) {
          g_motionlessStartMs = nowMs;
          g_motionActiveSamples = 0;
        } else if (deltaMg > MOTIONLESS_DELTA_MG) {
          if (++g_motionActiveSamples >= 2) {
            g_motionlessStartMs = nowMs;
            g_motionActiveSamples = 0;
          }
        } else {
          g_motionActiveSamples = 0;
        }
      } else {
        g_motionlessStartMs = nowMs;
        g_motionActiveSamples = 0;
      }
    } else {
      g_motionActiveSamples = 0;
      if (!g_mpuReady || g_mpuErrorStreak < 10) {
        g_mpuErrorStreak++;
      }
      if (!g_mpuReady || g_mpuErrorStreak >= 10) {
        g_motionlessStartMs = nowMs;
      }
    }

    if (g_debugTelemetry && (nowMs - g_lastDebugMs >= 1000)) {
      g_lastDebugMs = nowMs;
      Serial.printf("[DBG] mode=%s accel=%u delta=%u still=%lus mq4=%ld mq7=%ld\n",
                    (g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC",
                    accelMg,
                    deltaMg,
                    static_cast<unsigned long>((nowMs - g_motionlessStartMs) / 1000U),
                    static_cast<long>(mq4Raw),
                    static_cast<long>(mq7Raw));
    }

    // 3. Evaluate alert flags and log all hazard events with per-type cooldowns
    uint8_t flags = 0;
    if (mq4Surge) {
      flags |= ALERT_FLAG_MQ4_SURGE;
      logHazardEventWithCooldown("MQ4_SURGE",
                                 g_peakGMg,
                                 nowMs,
                                 EVENT_LOG_COOLDOWN_MS,
                                 g_lastMq4LogMs,
                                 g_mq4Logged);
    }
    if (g_mode == DeviceMode::HANDHELD &&
        g_coTrend >= CO_TREND_THRESHOLD &&
        (nowMs - g_lastWobbleMs <= WOBBLE_HOLD_MS)) {
      flags |= ALERT_FLAG_CO_WOBBLE;
      logHazardEventWithCooldown("CO_WOBBLE",
                                 g_peakGMg,
                                 nowMs,
                                 EVENT_LOG_COOLDOWN_MS,
                                 g_lastCoWobbleLogMs,
                                 g_coWobbleLogged);
    }
    if (nowMs < g_shockAlertUntilMs) {
      flags |= ALERT_FLAG_SHOCK;
    }
    if (g_mode == DeviceMode::HANDHELD &&
        g_mpuReady &&
        (nowMs - g_motionlessStartMs >= MOTIONLESS_SOS_MS)) {
      flags |= ALERT_FLAG_MOTIONLESS_SOS;
      logHazardEventWithCooldown("MOTIONLESS_SOS",
                                 g_peakGMg,
                                 nowMs,
                                 EVENT_LOG_COOLDOWN_MS,
                                 g_lastSosLogMs,
                                 g_sosLogged);
    }

    s_alertFlags = flags;
  }

  // 4. Non-blocking alert state machine
  alertsUpdate(s_alertFlags, g_mode, nowMs);

  // 5. BLE survival beacon when Wi-Fi is disabled
  SurvivalPacket pkt = {};
  pkt.mode        = static_cast<uint8_t>(g_mode);
  pkt.alert_flags = s_alertFlags;
  pkt.mq4_delta   = g_mq4Delta;
  pkt.co_trend    = g_coTrend;
  pkt.peak_g_mg   = g_peakGMg;
  pkt.uptime_s    = nowMs / 1000U;
  pkt.event_count = g_blackbox.getEventCount();

  bleBeaconUpdate(g_wifiEnabled, nowMs, pkt);
  if (!g_wifiEnabled && g_espNowReady && pkt.magic == BLE_SURVIVAL_MAGIC &&
      (nowMs - g_lastEspNowMs >= BLE_ADV_INTERVAL_MS)) {
    g_lastEspNowMs = nowMs;
    esp_now_send(ESPNOW_BCAST_MAC, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
  }
}
