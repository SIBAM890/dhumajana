#include "alerts.h"
#include "config.h"

namespace {

AlertPattern g_activePattern = AlertPattern::NONE;
uint32_t     g_lastTransitionMs = 0;
bool         g_outputOn = false;
uint8_t      g_chirpStep = 0;  // 0..2 for 3 chirps, 3 for long pause

void setHazardOutputs(bool on, bool motionlessSosActive) {
  g_outputOn = on;
  const uint8_t buzzerLevel = (on != BUZZER_ACTIVE_LOW) ? HIGH : LOW;
  digitalWrite(BUZZER_PIN, buzzerLevel);
  digitalWrite(LED_HAZARD, on ? HIGH : LOW);
  digitalWrite(LED_MODE, (on && motionlessSosActive) ? HIGH : LOW);
}

AlertPattern resolvePriority(uint8_t alertFlags) {
  if ((alertFlags & (ALERT_FLAG_SHOCK | ALERT_FLAG_MOTIONLESS_SOS)) != 0) {
    return AlertPattern::CRITICAL_5HZ;
  }
  if ((alertFlags & ALERT_FLAG_MQ4_SURGE) != 0) {
    return AlertPattern::MQ4_TRIPLE_CHIRP;
  }
  if ((alertFlags & ALERT_FLAG_CO_WOBBLE) != 0) {
    return AlertPattern::CO_WOBBLE_1HZ;
  }
  return AlertPattern::NONE;
}

void updatePeriodicPattern(uint32_t nowMs, uint32_t onMs, uint32_t offMs, bool motionlessSosActive) {
  uint32_t interval = g_outputOn ? onMs : offMs;
  if (nowMs - g_lastTransitionMs >= interval) {
    g_lastTransitionMs = nowMs;
    setHazardOutputs(!g_outputOn, motionlessSosActive);
  }
}

void updateTripleChirp(uint32_t nowMs, bool motionlessSosActive) {
  uint32_t elapsed = nowMs - g_lastTransitionMs;

  if (g_chirpStep < ALERT_CHIRP_COUNT) {
    if (g_outputOn) {
      if (elapsed >= ALERT_CHIRP_ON_MS) {
        g_lastTransitionMs = nowMs;
        setHazardOutputs(false, motionlessSosActive);
        g_chirpStep++;
      }
    } else {
      if (elapsed >= ALERT_CHIRP_OFF_MS) {
        g_lastTransitionMs = nowMs;
        setHazardOutputs(true, motionlessSosActive);
      }
    }
  } else {
    // Inter-burst pause after 3 chirps
    if (elapsed >= ALERT_CHIRP_PAUSE_MS) {
      g_lastTransitionMs = nowMs;
      g_chirpStep = 0;
      setHazardOutputs(true, motionlessSosActive);
    }
  }
}

}  // namespace

void alertsInit() {
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_HAZARD, OUTPUT);
  pinMode(LED_MODE, OUTPUT);

  setHazardOutputs(false, false);
  g_activePattern = AlertPattern::NONE;
  g_lastTransitionMs = millis();
  g_chirpStep = 0;
}

void alertsUpdate(uint8_t alertFlags, DeviceMode mode, uint32_t nowMs) {
  const bool motionlessSosActive =
      (mode == DeviceMode::HANDHELD) && ((alertFlags & ALERT_FLAG_MOTIONLESS_SOS) != 0);
  if (!motionlessSosActive) {
    digitalWrite(LED_MODE, LOW);
  }

  AlertPattern nextPattern = resolvePriority(alertFlags);
  if (nextPattern != g_activePattern) {
    g_activePattern = nextPattern;
    g_lastTransitionMs = nowMs;
    g_chirpStep = 0;
    setHazardOutputs(nextPattern != AlertPattern::NONE, motionlessSosActive);
    return;
  }

  switch (g_activePattern) {
    case AlertPattern::CRITICAL_5HZ:
      updatePeriodicPattern(nowMs, ALERT_5HZ_ON_MS, ALERT_5HZ_OFF_MS, motionlessSosActive);
      break;
    case AlertPattern::MQ4_TRIPLE_CHIRP:
      updateTripleChirp(nowMs, motionlessSosActive);
      break;
    case AlertPattern::CO_WOBBLE_1HZ:
      updatePeriodicPattern(nowMs, ALERT_1HZ_ON_MS, ALERT_1HZ_OFF_MS, motionlessSosActive);
      break;
    case AlertPattern::NONE:
    default:
      if (g_outputOn) {
        setHazardOutputs(false, motionlessSosActive);
      }
      break;
  }
}

AlertPattern alertsGetActivePattern() {
  return g_activePattern;
}
