#include <Arduino.h>
#include <WebServer.h>
#include <WiFi.h>
#include <Wire.h>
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
uint32_t g_nodeId = 0;

// Mode switch state
DeviceMode g_mode = DeviceMode::STATIC;
int        g_lastRawSwitch = HIGH;
uint32_t   g_lastSwitchChangeMs = 0;

// Sensor baselines & state
int32_t  g_mq4Baseline = 0;
int32_t  g_mq7Baseline = 0;
int32_t  g_mq4WindowRef = 0;
uint32_t g_mq4WindowMs = 0;
int16_t  g_mq4Delta = 0;
uint16_t g_coTrend = 0;

// MPU-6050 & motion state
bool     g_mpuReady = false;
uint16_t g_prevAccelMg = 1000;
uint16_t g_peakGMg = 1000;
uint32_t g_lastSampleMs = 0;
uint32_t g_lastShockMs = 0;
uint32_t g_shockAlertUntilMs = 0;
uint32_t g_motionlessStartMs = 0;
uint32_t g_lastWobbleMs = 0;

uint32_t deriveNodeId() {
  uint64_t mac = ESP.getEfuseMac();
  return static_cast<uint32_t>((mac >> 16) ^ (mac & 0xFFFFFFFFULL));
}

bool initMpu6050() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x6B);  // PWR_MGMT_1
  Wire.write(0x00);  // Wake up MPU-6050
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

  float gx = static_cast<float>(ax) / 16384.0f;
  float gy = static_cast<float>(ay) / 16384.0f;
  float gz = static_cast<float>(az) / 16384.0f;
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
    DeviceMode nextMode = (raw == LOW) ? DeviceMode::HANDHELD : DeviceMode::STATIC;
    if (nextMode != g_mode) {
      g_mode = nextMode;
      g_motionlessStartMs = nowMs;
      Serial.printf("[MODE] Switched to %s\n",
                    (g_mode == DeviceMode::HANDHELD) ? "HANDHELD" : "STATIC");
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

void toggleWifiSync() {
  g_wifiEnabled = !g_wifiEnabled;
  if (g_wifiEnabled) {
    bleBeaconStop();
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    Serial.printf("[WIFI] Sync test ON: connecting to %s\n", WIFI_SSID);
  } else {
    if (g_serverStarted) {
      g_server.stop();
      g_serverStarted = false;
    }
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    Serial.println("[WIFI] Sync test OFF: BLE beacon resumed");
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
  analogReadResolution(12);

  alertsInit();

  Wire.begin(MPU_SDA, MPU_SCL);
  g_mpuReady = initMpu6050();
  Serial.printf("[MPU] MPU-6050 %s\n", g_mpuReady ? "ready" : "not detected");

  if (g_blackbox.begin()) {
    Serial.printf("[BLACKBOX] LittleFS mounted, events=%u\n", g_blackbox.getEventCount());
  } else {
    Serial.println("[BLACKBOX] LittleFS mount failed");
  }

  g_nodeId = deriveNodeId();
  bleBeaconInit(g_nodeId);
  Serial.printf("[BLE] Survival beacon ready, node_id=0x%08lX\n", static_cast<unsigned long>(g_nodeId));

  zeroGasBaselines();
  g_motionlessStartMs = millis();

  Serial.println("[READY] Commands: 'z'=zero baseline, 'w'=toggle Wi-Fi sync, 't'=simulate tamper");
}

void loop() {
  uint32_t nowMs = millis();

  handleSerialCommands();
  updateModeSwitch(nowMs);

  // Manage Wi-Fi & HTTP sync server
  bool wifiOnline = g_wifiEnabled && (WiFi.status() == WL_CONNECTED);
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

    long rawDelta4 = mq4Raw - g_mq4Baseline;
    g_mq4Delta = static_cast<int16_t>(constrain(rawDelta4, -32768L, 32767L));

    bool mq4Surge = (g_mq4Delta >= MQ4_SURGE_DELTA_ADC) ||
                    ((mq4Raw - g_mq4WindowRef) >= MQ4_ROR_STEP_ADC);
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

    // 2. Read MPU-6050 acceleration
    uint16_t accelMg = g_prevAccelMg;
    if (g_mpuReady && readMpuAccelMg(accelMg)) {
      uint16_t deltaMg = (accelMg > g_prevAccelMg)
                             ? (accelMg - g_prevAccelMg)
                             : (g_prevAccelMg - accelMg);
      g_prevAccelMg = accelMg;

      if (accelMg > g_peakGMg) {
        g_peakGMg = accelMg;
      }

      if (deltaMg >= WOBBLE_DELTA_MG) {
        g_lastWobbleMs = nowMs;
      }

      if (accelMg >= SHOCK_THRESHOLD_MG && (nowMs - g_lastShockMs >= SHOCK_COOLDOWN_MS)) {
        g_lastShockMs = nowMs;
        g_shockAlertUntilMs = nowMs + SHOCK_ALERT_HOLD_MS;
        g_blackbox.appendEvent(nowMs, "VIBRATION_EVENT", accelMg, static_cast<uint8_t>(g_mode));
        Serial.printf("[SHOCK] Logged VIBRATION_EVENT peak=%u mg\n", accelMg);
      }

      if (g_mode == DeviceMode::HANDHELD) {
        if (deltaMg > MOTIONLESS_DELTA_MG) {
          g_motionlessStartMs = nowMs;
        }
      } else {
        g_motionlessStartMs = nowMs;
      }
    }

    // 3. Evaluate alert flags
    uint8_t flags = 0;
    if (mq4Surge) {
      flags |= ALERT_FLAG_MQ4_SURGE;
    }
    if (g_mode == DeviceMode::HANDHELD &&
        g_coTrend >= CO_TREND_THRESHOLD &&
        (nowMs - g_lastWobbleMs <= WOBBLE_HOLD_MS)) {
      flags |= ALERT_FLAG_CO_WOBBLE;
    }
    if (nowMs < g_shockAlertUntilMs) {
      flags |= ALERT_FLAG_SHOCK;
    }
    if (g_mode == DeviceMode::HANDHELD &&
        g_mpuReady &&
        (nowMs - g_motionlessStartMs >= MOTIONLESS_SOS_MS)) {
      flags |= ALERT_FLAG_MOTIONLESS_SOS;
    }

    s_alertFlags = flags;
  }

  // 4. Non-blocking alert state machine
  alertsUpdate(s_alertFlags, g_mode, nowMs);

  // 5. BLE survival beacon when Wi-Fi is offline
  SurvivalPacket pkt = {};
  pkt.mode        = static_cast<uint8_t>(g_mode);
  pkt.alert_flags = s_alertFlags;
  pkt.mq4_delta   = g_mq4Delta;
  pkt.co_trend    = g_coTrend;
  pkt.peak_g_mg   = g_peakGMg;
  pkt.uptime_s    = nowMs / 1000U;
  pkt.event_count = g_blackbox.getEventCount();

  bleBeaconUpdate(wifiOnline, nowMs, pkt);
}
