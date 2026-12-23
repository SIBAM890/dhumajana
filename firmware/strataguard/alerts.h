#ifndef STRATAGUARD_ALERTS_H
#define STRATAGUARD_ALERTS_H

#include <Arduino.h>

enum class DeviceMode : uint8_t {
  STATIC = 0,
  HANDHELD = 1
};

enum class AlertPattern : uint8_t {
  NONE = 0,
  CO_WOBBLE_1HZ = 1,
  MQ4_TRIPLE_CHIRP = 2,
  CRITICAL_5HZ = 3
};

constexpr uint8_t ALERT_FLAG_MQ4_SURGE      = (1 << 0);
constexpr uint8_t ALERT_FLAG_CO_WOBBLE      = (1 << 1);
constexpr uint8_t ALERT_FLAG_SHOCK          = (1 << 2);
constexpr uint8_t ALERT_FLAG_MOTIONLESS_SOS = (1 << 3);

// Initialize buzzer and LED GPIO pins in safe LOW state.
void alertsInit();

// Non-blocking millis() state machine updating BUZZER_PIN, LED_HAZARD, and LED_MODE.
void alertsUpdate(uint8_t alertFlags, DeviceMode mode, uint32_t nowMs);

// Returns the currently active prioritized alert pattern.
AlertPattern alertsGetActivePattern();

#endif  // STRATAGUARD_ALERTS_H
