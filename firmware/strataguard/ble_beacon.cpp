#include "ble_beacon.h"
#include "config.h"

#include <BLE.h>

namespace {

bool     g_bleReady = false;
uint32_t g_nodeId = 0;
uint32_t g_seq = 0;
uint32_t g_lastAdvUpdateMs = 0;
bool     g_isAdvertising = false;

}  // namespace

uint16_t crc16CcittFalse(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (uint8_t bit = 0; bit < 8; ++bit) {
      if (crc & 0x8000) {
        crc = static_cast<uint16_t>((crc << 1) ^ 0x1021);
      } else {
        crc = static_cast<uint16_t>(crc << 1);
      }
    }
  }
  return crc;
}

void bleBeaconInit(uint32_t nodeId) {
  g_nodeId = nodeId;
  g_seq = 0;
  g_lastAdvUpdateMs = 0;
  g_isAdvertising = false;

  BTStatus status = BLE.begin(BLE_DEVICE_NAME);
  g_bleReady = static_cast<bool>(status);
  if (g_bleReady) {
    BLEAdvertising adv = BLE.getAdvertising();
    adv.setType(BLEAdvType::NonConnectable);
  }
}

void bleBeaconStop() {
  if (g_bleReady && g_isAdvertising) {
    BLEAdvertising adv = BLE.getAdvertising();
    adv.stop();
    g_isAdvertising = false;
  }
}

void bleBeaconUpdate(bool wifiOnline, uint32_t nowMs, const SurvivalPacket& pktTemplate) {
  if (!g_bleReady) {
    return;
  }

  if (wifiOnline) {
    bleBeaconStop();
    return;
  }

  if (g_isAdvertising && (nowMs - g_lastAdvUpdateMs < BLE_ADV_INTERVAL_MS)) {
    return;
  }
  g_lastAdvUpdateMs = nowMs;

  SurvivalPacket pkt = pktTemplate;
  pkt.magic    = BLE_SURVIVAL_MAGIC;
  pkt.node_id  = g_nodeId;
  pkt.seq      = ++g_seq;
  pkt.reserved = 0;
  pkt.crc16    = crc16CcittFalse(reinterpret_cast<const uint8_t*>(&pkt), sizeof(SurvivalPacket) - sizeof(uint16_t));

  // Place bytes 0..1 (magic=0x5347) as BLE Manufacturer Company ID and bytes 2..27 as payload
  // so the 28-byte SurvivalPacket fits inside a single 31-byte legacy BLE advertisement.
  BLEAdvertisementData advData;
  advData.setManufacturerData(
      BLE_SURVIVAL_MAGIC,
      reinterpret_cast<const uint8_t*>(&pkt) + sizeof(uint16_t),
      sizeof(SurvivalPacket) - sizeof(uint16_t));

  BLEAdvertising adv = BLE.getAdvertising();
  if (g_isAdvertising) {
    adv.stop();
  }
  adv.setAdvertisementData(advData);
  adv.start();
  g_isAdvertising = true;
}
