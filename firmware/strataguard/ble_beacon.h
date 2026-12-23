#ifndef STRATAGUARD_BLE_BEACON_H
#define STRATAGUARD_BLE_BEACON_H

#include <Arduino.h>

struct __attribute__((packed)) SurvivalPacket {
  uint16_t magic;        // 0x5347
  uint32_t node_id;
  uint32_t seq;
  uint8_t  mode;         // 0=STATIC, 1=HANDHELD
  uint8_t  alert_flags;  // bit0=MQ4_SURGE, bit1=CO_WOBBLE, bit2=SHOCK, bit3=MOTIONLESS_SOS
  int16_t  mq4_delta;
  uint16_t co_trend;
  uint16_t peak_g_mg;
  uint32_t uptime_s;
  uint16_t event_count;
  uint16_t reserved;     // 0
  uint16_t crc16;        // CRC-16/CCITT-FALSE over bytes 0..25
};

static_assert(sizeof(SurvivalPacket) == 28, "SurvivalPacket must be exactly 28 bytes");

// Compute CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, no final XOR).
uint16_t crc16CcittFalse(const uint8_t* data, size_t len);

// Initialize BLE device and advertising instance.
void bleBeaconInit(uint32_t nodeId);

// Update and broadcast the 28-byte survival packet every BLE_ADV_INTERVAL_MS when Wi-Fi is offline.
void bleBeaconUpdate(bool wifiOnline, uint32_t nowMs, const SurvivalPacket& pktTemplate);

// Stop BLE advertising (called automatically when Wi-Fi comes online).
void bleBeaconStop();

#endif  // STRATAGUARD_BLE_BEACON_H
