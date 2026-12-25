#ifndef STRATAGUARD_CONFIG_H
#define STRATAGUARD_CONFIG_H

#include <Arduino.h>

// ============================================================================
// Hardware Pinout (GPIO 12 MUST remain untouched - ESP32 strapping pin)
// ============================================================================
constexpr uint8_t MQ4_PIN    = 34;  // ADC1_CH6 (input only)
constexpr uint8_t MQ7_PIN    = 32;  // ADC1_CH4
constexpr uint8_t MPU_SDA    = 21;  // I2C SDA
constexpr uint8_t MPU_SCL    = 22;  // I2C SCL
constexpr uint8_t BUZZER_PIN        = 25;   // Active buzzer output (3.3V-5V module)
constexpr bool    BUZZER_ACTIVE_LOW = true; // Most 3-pin buzzer modules are Active-LOW (LOW = ON, HIGH = OFF)
constexpr uint8_t LED_HAZARD = 26;  // Hazard indicator LED
constexpr uint8_t LED_MODE   = 27;  // Yellow motionless-SOS LED (active only on 15s motionless in HANDHELD)
constexpr uint8_t SWITCH_PIN = 14;  // Mode toggle switch (INPUT_PULLUP)

constexpr uint8_t MPU_ADDR   = 0x68;

// ============================================================================
// Wi-Fi & BLE Constants
// ============================================================================
constexpr char     WIFI_SSID[]          = "StrataGuard-Sync";
constexpr char     WIFI_PASS[]          = "strataguard123";
constexpr uint16_t WEB_SERVER_PORT      = 80;
constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 10000;

constexpr char     BLE_DEVICE_NAME[]    = "StrataGuard-Node";
constexpr uint16_t BLE_SURVIVAL_MAGIC   = 0x5347;  // "SG"
constexpr uint32_t BLE_ADV_INTERVAL_MS  = 300;     // 250-500 ms update window

// ============================================================================
// Sensor Sampling & Thresholds
// ============================================================================
constexpr uint32_t SENSOR_SAMPLE_INTERVAL_MS = 50;   // 20 Hz sensor loop
constexpr uint32_t MODE_DEBOUNCE_MS          = 50;
constexpr uint8_t  BASELINE_AVG_SAMPLES      = 16;

// MQ-4 (Methane / Natural Gas) rate-of-rise / delta over baseline (12-bit ADC)
constexpr uint32_t WARMUP_BASELINE_MS        = 8000; // Auto-track heater warmup for 8s after boot
constexpr int16_t  MQ4_SURGE_DELTA_ADC       = 500;
constexpr int16_t  MQ4_ROR_STEP_ADC          = 180;  // Rapid step rise per window
constexpr uint32_t MQ4_ROR_WINDOW_MS         = 1000;
constexpr uint32_t MQ4_SURGE_HOLD_MS         = 700;

// MQ-7 (CO) cumulative trend & wobble AND-gate (in HANDHELD mode)
constexpr uint16_t CO_TREND_THRESHOLD        = 1500;
constexpr uint16_t CO_DELTA_DEADBAND_ADC     = 40;
constexpr uint16_t WOBBLE_DELTA_MG           = 180;  // Acceleration delta indicating wobble
constexpr uint32_t WOBBLE_HOLD_MS            = 3000;

// MPU-6050 Shock & Motionless SOS
constexpr uint16_t SHOCK_THRESHOLD_MG        = 2200; // > 2.2g triggers VIBRATION_EVENT
constexpr uint32_t SHOCK_COOLDOWN_MS         = 2000;
constexpr uint32_t SHOCK_ALERT_HOLD_MS       = 800;
constexpr uint16_t MOTIONLESS_DELTA_MG       = 140;  // Max delta considered motionless
constexpr uint32_t MOTIONLESS_SOS_MS         = 15000; // 15 seconds motionless in HANDHELD

// ============================================================================
// Alert Timing Constants (Non-blocking millis() state machine)
// ============================================================================
// Priority 1: SHOCK / MOTIONLESS_SOS -> 5 Hz (100 ms ON / 100 ms OFF)
constexpr uint32_t ALERT_5HZ_ON_MS           = 100;
constexpr uint32_t ALERT_5HZ_OFF_MS          = 100;

// Priority 2: MQ4_SURGE -> Triple-chirp (3x 50 ms ON / 50 ms OFF + 300 ms pause)
constexpr uint32_t ALERT_CHIRP_ON_MS         = 50;
constexpr uint32_t ALERT_CHIRP_OFF_MS        = 50;
constexpr uint8_t  ALERT_CHIRP_COUNT         = 3;
constexpr uint32_t ALERT_CHIRP_PAUSE_MS      = 300;

// Priority 3: CO + wobble -> 1 Hz (500 ms ON / 500 ms OFF)
constexpr uint32_t ALERT_1HZ_ON_MS           = 500;
constexpr uint32_t ALERT_1HZ_OFF_MS          = 500;

// ============================================================================
// Blackbox Storage Constants
// ============================================================================
constexpr char     BLACKBOX_FILE_PATH[]      = "/blackbox.jsonl";
constexpr uint32_t EVENT_LOG_COOLDOWN_MS     = 5000;

#endif  // STRATAGUARD_CONFIG_H
