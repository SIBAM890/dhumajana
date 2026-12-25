# Hardware Wiring & Bring-Up Guide

This document defines the exact bill of materials, passive component identification, dual-port USB power bank + MB-102 rail isolation rules, voltage divider math, and staged bring-up procedure for the Dhumajana (**StrataGuard + Blind-Visor**) Phase 1 hardware node.

---

## 1. Exact Hardware Bill of Materials (BOM)

| Qty | Component | Specification / Rating | Role |
|---|---|---|---|
| `1` | **ESP32 DevKit v1** | `ESP-WROOM-32`, `3.3 V` logic, `ADC1` (`GPIO 32, 34`) | Main MCU, BLE radio, LittleFS blackbox |
| `1` | **Dual-Port USB Power Bank** | Port 1: Type-C data cable to ESP32; Port 2: stripped USB-A (`Red +5V` / `Black GND`) | Primary portable power source |
| `1` | **MB-102 Breadboard Power Supply** | Breadboard dual-rail `3.3 V` / `5.0 V` power distribution | Distributes `5.0 V` and `3.3 V` rails to breadboard |
| `1` | **MQ-4 Gas Sensor Module** | `5.0 V` heater, analog `AO` (`0..5.0 V`) | Methane / hydrocarbon surge sensing (`GPIO 34`) |
| `1` | **MQ-7 Gas Sensor Module** | Constant `5.0 V` heater, analog `AO` (`0..5.0 V`) | Carbon monoxide (`CO`) trend sensing (`GPIO 32`) |
| `1` | **MPU-6050 IMU Breakout** | 6-axis accel/gyro, `3.3 V` I2C (`0x68`) | Shock, sustained wobble, and 15 s motionless SOS (`GPIO 21/22`) |
| `1` | **Active Buzzer (3-pin)** | `3.3 V–5.0 V` active module (`VCC`, `GND`, `I/O`) | Blind-Visor acoustic coded alert (`GPIO 25`) |
| `1` | **Hazard LED #1** | Standard LED | Visual hazard strobe/pulse (`GPIO 26` via `220 Ohm`) |
| `1` | **Mode LED #2** | Standard LED | Indicates `STATIC` vs `HANDHELD` (`GPIO 27` via `220 Ohm`) |
| `1` | **3-Pin SPDT Slide Switch** | Middle pin to `GPIO 14` (`INPUT_PULLUP`), outer pin to `GND` | Mode selector (`HIGH` = `STATIC`, `LOW` = `HANDHELD`) |
| `4` | **Resistor `10 kOhm`** | `0.25 W`, `1%` or `5%` | Two `2:1` voltage dividers (`R1`, `R2` for `MQ-4`; `R3`, `R4` for `MQ-7`) |
| `2` | **Resistor `220 Ohm`** | `0.25 W`, `1%` or `5%` | Current limiting for `Hazard LED #1` and `Mode LED #2` |
| `1` | **Electrolytic Capacitor** | `470 uF`, rated **`16 V` or higher** (`16 V+`) | Bulk decoupling across `+5 V` breadboard rail |

---

## 2. Resistor Color Bands & Capacitor Polarity

### Resistor Color Code Reference

Verify every resistor with a multimeter before insertion.

| Value | 4-Band (`5%` Tolerance) | 5-Band (`1%` Tolerance) | Usage in Circuit |
|---|---|---|---|
| **`10 kOhm`** (`10,000 Ohm`) | **Brown - Black - Orange - Gold** | **Brown - Black - Black - Red - Brown** | `MQ-4` and `MQ-7` `2:1` voltage dividers (`4x` total) |
| **`220 Ohm`** (`220E`) | **Red - Red - Brown - Gold** | **Red - Red - Black - Black - Brown** | Series current limiting for `Hazard LED #1` and `Mode LED #2` (`2x` total) |

### `470 uF 16V+` Electrolytic Capacitor Polarity

The `470 uF` (`16 V` or `25 V` rated) electrolytic capacitor is **polarized** and must be installed across the `+5 V` breadboard rail (`+` to `+5V`, `-` to `GND`) near the `MQ-4` / `MQ-7` heater loads to absorb current surges:

- **Anode (`+`)**: Longer lead, unmarked side of the cylindrical sleeve. Connect to **`+5 V`**.
- **Cathode (`-`)**: Shorter lead, marked by a **white/grey vertical stripe with `-` symbols** on the sleeve. Connect to **`GND`**.
- **Voltage Rating**: Must be **`16 V` or higher** (`16V+`) for derating margin on a `5 V` rail. Reverse polarity will overheat and rupture the capacitor.

---

## 3. Power Bank & MB-102 Power Rail Isolation

1. **Port 1 (ESP32 Logic)**: Connect Power Bank Port 1 to the ESP32 via a Type-C data cable (provides `5 V` to the ESP32 onboard `3.3 V` regulator and allows USB serial monitoring).
2. **Port 2 (Breadboard `+5 V` Heater Rail)**: Connect Power Bank Port 2 via a stripped USB-A cable (**Red `+5 V`**, **Black `GND`**) to the MB-102 breadboard power rails, with the `470 uF 16V+` capacitor across `+5 V` and `GND`.
3. **Sensor & Actuator Rail Assignment**:
   - **`+5 V` Rail**: `MQ-4` `VCC`, `MQ-7` `VCC` (constant `5 V`).
   - **`3.3 V` (`3V3` from ESP32 or isolated `3.3 V` MB-102 rail)**: `MPU-6050` `VCC`, `Active Buzzer` `VCC`.
4. **Strict Rail Isolation & Common Ground Rules**:
   - **NEVER** bridge an external `3.3 V` rail to the ESP32 `3V3` pin while USB is connected to Port 1, and **NEVER** connect `+5 V` directly to any ESP32 GPIO or `3V3` pin.
   - **ALWAYS** connect a **common `GND`** jumper between the ESP32 `GND` pin and the breadboard `GND` rail so all analog and I2C signals share a single zero-volt reference.

---

## 4. Voltage Divider Math (`V_RL = 2.0 * V_pin`)

Both `MQ-4` and `MQ-7` heaters operate at `5.0 V`, so their analog outputs `AO` (`V_RL`) can swing from `0 V` up to `5.0 V`. ESP32 GPIO pins are **not 5 V tolerant** (`3.6 V` absolute maximum).

Each sensor `AO` feeds an identical symmetric divider using two **`10 kOhm`** resistors (`R1 = 10 kOhm`, `R2 = 10 kOhm`):

```text
MQ-4 AO (V_RL, 0..5.0 V) ──[ R1 = 10 kOhm ]──┬──> ESP32 GPIO 34 (V_pin, 0..2.5 V)
                                               │
                                          [ R2 = 10 kOhm ]
                                               │
                                              GND

MQ-7 AO (V_RL, 0..5.0 V) ──[ R3 = 10 kOhm ]──┬──> ESP32 GPIO 32 (V_pin, 0..2.5 V)
                                               │
                                          [ R4 = 10 kOhm ]
                                               │
                                              GND
```

$$V_{\text{pin}} = V_{\text{RL}} \cdot \frac{R_2}{R_1 + R_2} = V_{\text{RL}} \cdot \frac{10\,\text{k}\Omega}{10\,\text{k}\Omega + 10\,\text{k}\Omega} = 0.5 \cdot V_{\text{RL}}$$

Rearranging for firmware reconstruction of the true sensor voltage:

$$V_{\text{RL}} = 2.0 \cdot V_{\text{pin}}$$

At worst-case `V_RL = 5.0 V`, `V_pin = 2.50 V`, which is safely below the `3.3 V` rail and within the ESP32 ADC's `11 dB` attenuation range.

---

## 5. Stage-by-Stage Bring-Up (Stages 0–4)

Complete Stages 0 through 4 in order before running full telemetry.

### Stage 0: Bare Power & Rail Verification
- **Setup**: Wire Power Bank Port 2 (`Red +5V`, `Black GND`) to the MB-102 breadboard rails and install the `470 uF 16V+` capacitor across `+5 V` and `GND` (stripe `-` to `GND`). Do **not** insert the ESP32, `MQ-4`, `MQ-7`, or `MPU-6050`.
- **Check**: Measure `4.90 V–5.10 V` on the `+5 V` rail and verify `GND` continuity across rails.

### Stage 1: ESP32 Minimal Boot & Serial Verification
- **Setup**: Insert ESP32 DevKit v1. Verify **`GPIO 12` is completely untouched/floating**. Connect the ESP32 Type-C cable to the **host PC** for flashing and serial verification (before moving Port 1 to the Power Bank for standalone operation), and tie ESP32 `GND` to breadboard `GND`.
- **Check**: Run `make flash` and `make monitor` over the host PC USB-C connection. Confirm clean boot banner, LittleFS mount, and zero brownout resets.

### Stage 2: MQ-4 / MQ-7 Sensors & Voltage Divider Verification
- **Setup**: Wire `MQ-4` and `MQ-7` `VCC` to `+5 V` and `GND` to `GND`. Build both `10 kOhm / 10 kOhm` dividers, leaving the midpoints **disconnected** from `GPIO 34` and `GPIO 32`.
- **Check**: Power on for 60 seconds. Measure `V_RL` at `AO` and `V_pin` at each midpoint with a multimeter. Confirm `V_RL = 2.0 * V_pin` and `V_pin <= 2.50 V`. Power off, connect `MQ-4` midpoint to `GPIO 34` and `MQ-7` midpoint to `GPIO 32`, and verify ADC1 readings on serial monitor.

### Stage 3: Blind-Visor Actuators & SPDT Mode Switch
- **Setup**: Wire `Active Buzzer` (`VCC 3V3`, `GND`, `I/O -> GPIO 25`), `Hazard LED #1` (`GPIO 26 -> 220 Ohm -> LED -> GND`), `Mode LED #2` (`GPIO 27 -> 220 Ohm -> LED -> GND`), and `3-Pin SPDT Slide Switch` (middle pin `-> GPIO 14`, outer pin `-> GND`).
- **Check**: Toggle the SPDT switch and verify `STATIC` (`HIGH`) / `HANDHELD` (`LOW`) transitions on `Mode LED #2` and serial logs. Verify buzzer and `Hazard LED #1` rhythms.

### Stage 4: MPU-6050 Integration & BLE + LittleFS Smoke Test
- **Setup**: Wire `MPU-6050` (`VCC 3V3`, `GND`, `SDA -> GPIO 21`, `SCL -> GPIO 22`).
- **Check**: Confirm I2C address `0x68` detection at boot. Run `make serve` and `make scan` on the surface host; verify 28-byte BLE frames (`magic = 0x5347`) decode with zero `CRC-16/CCITT-FALSE` errors and LittleFS blackbox records pass SHA-256 chain verification.

---

## 6. Pre-Power Safety Checklist

- [ ] **`GPIO 12` (`MTDI`) is completely untouched and floating** (not connected to any sensor, pull-up, LED, or jumper).
- [ ] **Common `GND`** connects ESP32 `GND` to the breadboard `GND` rail.
- [ ] **No `5 V` signal** connects directly to any ESP32 pin (`GPIO 34` and `GPIO 32` receive `V_pin = 0.5 * V_RL <= 2.5 V`).
- [ ] **`470 uF 16V+` capacitor** polarity is verified (`-` stripe to `GND`, long lead to `+5 V`).
- [ ] **All analog gas inputs use `ADC1` (`GPIO 34`, `GPIO 32`)**, never `ADC2`, so BLE radio operation does not block ADC reads.
- [ ] **`MPU-6050` and `Active Buzzer`** are powered from `3V3` (not `5 V` into ESP32 I2C lines).

---

## 7. Troubleshooting Table

| Symptom | Root Cause | Diagnostic Check | Resolution |
|---|---|---|---|
| ESP32 fails to boot / flash error `Timed out waiting for packet header` or `Brownout detector` | `GPIO 12` (`MTDI`) pulled `HIGH` at boot (sets `1.8 V` flash), or missing `470 uF` cap during MQ heater/BLE surge | Inspect `GPIO 12` for stray wires; measure `+5 V` rail dip during BLE TX | Leave `GPIO 12` completely unconnected; verify `470 uF 16V+` cap across `+5 V` rail |
| `MQ-4` or `MQ-7` ADC reading stuck at `4095` (`~3.3 V`) | Voltage divider missing or lower `10 kOhm` resistor to `GND` open-circuited | Measure `V_pin` at `GPIO 34` / `GPIO 32` with multimeter | Reseat lower `10 kOhm` resistor to `GND`; verify `V_RL = 2.0 * V_pin` |
| `MQ-4` or `MQ-7` ADC reading stuck at `0` | Upper `10 kOhm` resistor open, `AO` disconnected, or sensor heater unpowered | Measure `+5 V` across sensor `VCC` and `GND` | Verify Power Bank Port 2 is active and common `GND` is connected |
| `MPU-6050` not found on I2C (`0x68`) | `SDA`/`SCL` swapped, missing `3V3`, or missing common `GND` | Check `GPIO 21` (`SDA`), `GPIO 22` (`SCL`), and `3V3` | Correct `SDA`/`SCL` wiring and verify `3.3 V` supply |
| `analogRead()` fails when BLE is active | Analog pin wired to an `ADC2` channel instead of `ADC1` | Check pin numbers against `GPIO 32` / `GPIO 34` | Keep `MQ-4` on `GPIO 34` and `MQ-7` on `GPIO 32` (`ADC1`) |
| `ble_scanner` drops frames with CRC error | Wrong endianness or mismatched CRC polynomial | Inspect raw 28-byte hex dump | Verify `<HIIBBhHHIHHH` packing (`magic = 0x5347`) and `CRC-16/CCITT-FALSE` (`0x1021`, init `0xFFFF`) over bytes `0..25` |
