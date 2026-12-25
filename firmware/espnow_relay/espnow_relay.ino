#include <Arduino.h>
#include <BLE.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

static constexpr uint8_t  LED_PIN     = 2;
static constexpr uint16_t MAGIC_SG    = 0x5347;
static constexpr uint8_t  ESPNOW_CH   = 1;
static constexpr uint8_t  BCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

#pragma pack(push, 1)
struct SurvivalPacket {
  uint16_t magic;
  uint32_t node_id;
  uint32_t seq;
  uint8_t  mode;
  uint8_t  alert_flags;
  int16_t  mq4_delta;
  uint16_t co_trend;
  uint16_t peak_g_mg;
  uint32_t uptime_s;
  uint16_t event_count;
  uint16_t reserved;
  uint16_t crc16;
};
#pragma pack(pop)
static_assert(sizeof(SurvivalPacket) == 28, "SurvivalPacket must be 28 bytes");

uint16_t crc16CcittFalse(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (uint8_t bit = 0; bit < 8; ++bit) {
      crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021)
                           : static_cast<uint16_t>(crc << 1);
    }
  }
  return crc;
}

volatile bool g_hasPacket = false;
SurvivalPacket g_rxPkt{};
portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;

uint32_t g_lastNode = 0;
uint32_t g_lastSeq  = 0;
bool     g_isAdvertising = false;

void onEspNowRecv(const esp_now_recv_info_t* /*info*/, const uint8_t* data, int len) {
  if (len != sizeof(SurvivalPacket)) return;
  SurvivalPacket pkt{};
  memcpy(&pkt, data, sizeof(SurvivalPacket));
  if (pkt.magic != MAGIC_SG) return;
  if (pkt.crc16 != crc16CcittFalse(reinterpret_cast<const uint8_t*>(&pkt), 26)) return;

  portENTER_CRITICAL_ISR(&g_mux);
  g_rxPkt = pkt;
  g_hasPacket = true;
  portEXIT_CRITICAL_ISR(&g_mux);
}

void advertiseBle(const SurvivalPacket& pkt) {
  BLEAdvertisementData advData;
  advData.setManufacturerData(MAGIC_SG, reinterpret_cast<const uint8_t*>(&pkt) + 2, sizeof(SurvivalPacket) - 2);
  BLEAdvertising adv = BLE.getAdvertising();
  if (g_isAdvertising) {
    adv.stop();
  }
  adv.setAdvertisementData(advData);
  adv.start();
  g_isAdvertising = true;
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_PIN, OUTPUT);

  WiFi.mode(WIFI_STA);
  esp_wifi_set_channel(ESPNOW_CH, WIFI_SECOND_CHAN_NONE);
  if (esp_now_init() != ESP_OK) {
    Serial.println("[RELAY] esp_now_init failed");
  } else {
    esp_now_register_recv_cb(onEspNowRecv);
    esp_now_peer_info_t peer{};
    memcpy(peer.peer_addr, BCAST_MAC, 6);
    peer.channel = ESPNOW_CH;
    peer.encrypt = false;
    esp_now_add_peer(&peer);
  }

  if (BLE.begin("Dhumajana-Relay")) {
    BLEAdvertising adv = BLE.getAdvertising();
    adv.setType(BLEAdvType::NonConnectable);
  }
  Serial.println("[RELAY] ESP-NOW -> BLE/ESP-NOW relay ready");
}

void loop() {
  if (g_hasPacket) {
    SurvivalPacket pkt{};
    portENTER_CRITICAL(&g_mux);
    pkt = g_rxPkt;
    g_hasPacket = false;
    portEXIT_CRITICAL(&g_mux);

    if (pkt.node_id == g_lastNode && pkt.seq == g_lastSeq) {
      return; // Deduplicate loops across multiple relays
    }
    g_lastNode = pkt.node_id;
    g_lastSeq  = pkt.seq;

    digitalWrite(LED_PIN, HIGH);
    esp_now_send(BCAST_MAC, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    advertiseBle(pkt);
    Serial.printf("[RELAY] node=0x%08lX seq=%lu mode=%u flags=0x%02X mq4=%d co=%u peak_g=%u\n",
                  static_cast<unsigned long>(pkt.node_id),
                  static_cast<unsigned long>(pkt.seq),
                  pkt.mode, pkt.alert_flags, pkt.mq4_delta, pkt.co_trend, pkt.peak_g_mg);
    delay(25);
    digitalWrite(LED_PIN, LOW);
  }
  delay(10);
}
