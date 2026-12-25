<div align="center">

# Dhumajana

**StrataGuard + Blind-Visor: an underground mine safety node with non-visual coded acoustic/LED alerting,
a 28-byte BLE telemetry beacon, and a SHA-256 LittleFS blackbox backed by a FastAPI audit station.**

![ESP32](https://img.shields.io/badge/ESP32-ESP--WROOM--32-E7352C?logo=espressif&logoColor=white)
![Arduino C++](https://img.shields.io/badge/Arduino-C%2B%2B-00979D?logo=arduino&logoColor=white)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-surface_station-009688?logo=fastapi&logoColor=white)
![BLE Beacon](https://img.shields.io/badge/BLE-28--Byte_Beacon-0082FC?logo=bluetooth&logoColor=white)
![SHA-256 Blackbox](https://img.shields.io/badge/LittleFS-SHA--256_Blackbox-4A5568)
![License](https://img.shields.io/badge/license-MIT-blue)

</div>

---

## System Overview

Dhumajana implements the **StrataGuard + Blind-Visor** underground mine safety architecture: an ESP32 (`ESP-WROOM-32`) edge node paired with a Python 3.12 / FastAPI surface audit station. It addresses underground environments where smoke, dust, and tunnel geometry degrade visual displays and sever live RF uplinks.

- **Dual-Mode Edge Node (`STATIC` / `HANDHELD`)**: Uses a hardware 3-pin SPDT slide switch (`GPIO 14`) to switch between fixed gallery/roof-anchor monitoring (`STATIC`) and wearable/handheld scout monitoring (`HANDHELD`), indicated on `Mode LED #2` (`GPIO 27`).
- **Multi-Sensor Hazard Fusion**: Combines `MQ-4` (methane/hydrocarbon, `GPIO 34`), `MQ-7` (carbon monoxide at constant `5 V`, `GPIO 32`), and an `MPU-6050` 6-axis IMU (`I2C 0x68`) for shock, sustained shaky wobble, and motionless SOS detection.
- **Blind-Visor Coded Alerting**: Drives an `Active Buzzer` (`GPIO 25`) and `Hazard LED #1` (`GPIO 26`) with three distinct deterministic rhythms so operators distinguish hazard type in zero-visibility smoke without reading a screen.
- **28-Byte BLE Telemetry Beacon**: Broadcasts packed little-endian frames (`<HIIBBhHHIHHH`, magic `0x5347`) protected by `CRC-16/CCITT-FALSE` over bytes `0..25`.
- **Tamper-Evident LittleFS Blackbox**: Appends every hazard event to an on-flash SHA-256 hash chain using canonical input `f"{index}|{timestamp_ms}|{event_type}|{peak_g_mg}|{mode}|{prev_hash}"` anchored at genesis `prev_hash = "0" * 64`.
- **Surface Audit Station**: `strataguard_surface` (`FastAPI` + `ble_scanner`) ingests live 28-byte BLE beacons, validates CRC-16 frames, and verifies exported LittleFS hash chains.

```mermaid
flowchart LR
    MQ4["MQ-4 CH4 (GPIO 34 via 10k/10k)"] --> E["ESP32 Edge Node"]
    MQ7["MQ-7 CO (GPIO 32 via 10k/10k)"] --> E
    IMU["MPU-6050 IMU (I2C 0x68: GPIO 21/22)"] --> E
    SW["SPDT Mode Switch (GPIO 14)"] --> E
    E -->|"Coded Rhythms"| BV["Blind-Visor: Active Buzzer (GPIO 25) + Hazard LED #1 (GPIO 26)"]
    E -->|"Mode Indicator"| MLED["Mode LED #2 (GPIO 27)"]
    E -->|"SHA-256 Hash Chain"| FS[("LittleFS Blackbox")]
    E -->|"28B BLE Beacon + CRC-16"| BLE["ble_scanner"]
    BLE -->|"Decoded Telemetry"| API["FastAPI Surface Station"]
    FS -->|"Forensic Export"| API
```

---

## Dual-Mode & Alert Matrix

### Operating Modes

| Parameter | `STATIC` (Anchor Mode) | `HANDHELD` (Scout Mode) |
|---|---|---|
| Hardware selector (`GPIO 14`) | SPDT open (`HIGH` via `INPUT_PULLUP`) | SPDT closed to `GND` (`LOW`) |
| `Mode LED #2` (`GPIO 27`) | Indicates `STATIC` mode | Indicates `HANDHELD` mode |
| Beacon `mode` byte (`offset 10`) | `0x00` | `0x01` |
| Active hazard detectors | `MQ-4` gas surge (`bit0`), High-G shock (`bit2`) | `MQ-4` gas surge (`bit0`), CO + wobble (`bit1`), High-G shock (`bit2`), 15 s Motionless SOS (`bit3`) |

### Coded Alert Cadence (Active Buzzer `GPIO 25` + Hazard LED #1 `GPIO 26`)

| Rhythm | Timing Pattern | Trigger Condition | Active Modes | `alert_flags` Bit |
|---|---|---|---|---|
| **Triple-Chirp** | `3x (80 ms ON / 80 ms OFF) + 600 ms pause` | `MQ-4` methane/hydrocarbon gas surge | `STATIC` & `HANDHELD` | `bit 0` (`MQ4_SURGE`) |
| **1 Hz Slow Heavy Pulse** | `500 ms ON / 500 ms OFF` | Rising CO trend (`MQ-7`) + sustained shaky wobble (`MPU-6050`) | `HANDHELD` | `bit 1` (`CO_WOBBLE`) |
| **5 Hz Rapid Burst / Strobe** | `100 ms ON / 100 ms OFF` | High-G impact/shock (`STATIC` & `HANDHELD`) or 15 s Motionless SOS (`HANDHELD`) | `STATIC` & `HANDHELD` (`SHOCK`); `HANDHELD` (`SOS`) | `bit 2` (`SHOCK`) / `bit 3` (`MOTIONLESS_SOS`) |

---

## Hardware Pinout Summary

All analog sensing uses **ADC1** (`GPIO 34`, `GPIO 32`) because **ADC2** is unavailable while the ESP32 BLE radio is active. `GPIO 12` (`MTDI`) is left completely untouched to preserve `3.3 V` flash boot voltage. See [`docs/HARDWARE_WIRING.md`](docs/HARDWARE_WIRING.md) for full BOM, resistor color bands, power bank + MB-102 rail wiring, and bring-up stages.

| ESP32 Pin | Component / Function | Interface | Hardware Notes |
|---|---|---|---|
| `GPIO 34` | `MQ-4` Methane / Hydrocarbon `AO` | `ADC1_CH6` (input-only) | `10 kOhm / 10 kOhm` divider (`V_RL = 2.0 * V_pin`) |
| `GPIO 32` | `MQ-7` CO (constant `5 V`) `AO` | `ADC1_CH4` | `10 kOhm / 10 kOhm` divider (`V_RL = 2.0 * V_pin`) |
| `GPIO 21` | `MPU-6050` `SDA` (`0x68`) | I2C Data | `VCC 3V3`, `GND` |
| `GPIO 22` | `MPU-6050` `SCL` (`0x68`) | I2C Clock | `VCC 3V3`, `GND` |
| `GPIO 25` | `Active Buzzer` (3-pin, `3.3V-5V`) `I/O` | Digital out | `VCC 3V3`, `GND` |
| `GPIO 26` | `Hazard LED #1` | Digital out | Series `220 Ohm` resistor to `GND` |
| `GPIO 27` | `Mode LED #2` | Digital out | Series `220 Ohm` resistor to `GND` |
| `GPIO 14` | `3-Pin SPDT Slide Switch` (middle pin) | Digital `INPUT_PULLUP` | Outer pin to `GND` (`HIGH` = `STATIC`, `LOW` = `HANDHELD`) |
| `GPIO 12` | **UNTOUCHED (Reserved Strapping Pin)** | `MTDI` | Must remain floating at boot |

**Power Architecture**: Dual-port USB power bank — Port 1 feeds the ESP32 via Type-C data cable; Port 2 feeds a stripped USB-A cable (Red `+5V` / Black `GND`) to the MB-102 breadboard rails with a `470 uF 16V+` electrolytic capacitor across the `+5V` rail and common `GND` shared between ESP32 and breadboard.

---

## Repository Structure

```text
dhumajana/
├── .gitignore
├── Makefile
├── README.md
├── android/
│   └── beacon-finder/         # Android 12+ BLE Beacon Finder app, unit tests, and APK build scripts
├── docs/
│   ├── ARCHITECTURE.md          # Failure modes, state machine, 28B BLE spec, SHA-256 chain, roadmap
│   └── HARDWARE_WIRING.md       # BOM, resistor bands, 470 uF polarity, MB-102 rails, bring-up
├── firmware/
│   └── strataguard/             # ESP32 Arduino C++ firmware (MQ-4, MQ-7, MPU-6050, BLE, LittleFS)
└── surface/
    ├── strataguard_surface/     # Python 3.12 FastAPI server, BLE scanner, blackbox verifier
    └── tests/                   # Pytest protocol, CRC-16, and hash-chain verification suite
```

---

## Quickstart

### Prerequisites

- **Firmware**: `arduino-cli` with `esp32:esp32` core installed (`esp32:esp32:esp32:PartitionScheme=huge_app` FQBN).
- **Surface**: Python 3.12+, `pytest`, `uvicorn`, `fastapi`, and BLE host support (`bleak` / BlueZ on Linux).

### 1. Firmware Build & Flash

```bash
# Verify hardware wiring stages 0-4 before connecting power bank + USB
make compile

# Flash to ESP32 (default PORT=/dev/ttyUSB0)
make flash PORT=/dev/ttyUSB0

# Open serial monitor at 115200 baud
make monitor PORT=/dev/ttyUSB0
```

#### Firmware Serial Commands & HTTP Endpoints

- **Serial commands (`115200` baud)**:
  - `'z'` / `'Z'`: Zero `MQ-4` and `MQ-7` gas baselines.
  - `'w'` / `'W'`: Toggle Wi-Fi sync mode (stops BLE advertising and starts the firmware HTTP server; toggling off stops the server and resumes BLE advertising).
  - `'t'` / `'T'`: Simulate blackbox tamper by modifying a record without updating the SHA-256 hash chain.
- **HTTP endpoints** (active while Wi-Fi sync is enabled via `'w'`):
  - `GET /blackbox`: Returns `200 application/json` with the exported LittleFS blackbox hash-chain log.
  - `GET /status`: Returns `200 application/json` with `node_id`, `mode`, `mq4_delta`, `co_trend`, `peak_g_mg`, and `event_count`.

### 2. Surface Station & Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e 'surface[dev]'

# Run unit and protocol tests
make test

# Start the FastAPI surface server on 0.0.0.0:8000
make serve

# In a second terminal, start the 28-byte BLE beacon scanner
make scan
```

### Hackathon features

1. **Tunnel map and replay.** Open the existing dashboard and click **Simulate movement** for the bench route. Use **Seed Demo Chain** to try the replay slider and **Simulate Tamper** to see the first failed record. For live proximity, place receivers at the mapped anchors and give each scanner its location with `--receiver-id portal`, `--receiver-id crosscut`, or `--receiver-id face`. Every scanner should point to the same `--server-url`. The map uses the strongest recent receiver for each node.
2. **Incident Copilot.** Click **Inject Sample BLE** or send a live alert. The dashboard retrieves relevant references and displays a bench checklist. **Download incident report** includes the surface reception time, uploaded firmware timestamps, and records checked before any chain failure. No internet or model service is required for the default workflow. If a local Ollama model is available, set `STRATAGUARD_OLLAMA_MODEL` to its name before starting the surface server. The model can highlight a retrieved reference in the downloaded report.
3. **Android Beacon Finder.** Build the debug APK from Windows PowerShell using JDK 17+, SDK Platform 36, and Android Build-Tools 36.0.0. Then install it on an Android 12+ phone, grant Nearby devices and precise location, and start scanning while the ESP32 is advertising. Enter the target node ID or use the first valid beacon. The app has a toggle for sound and vibration cues. Measured signal strength is a bench proximity cue.

```powershell
./android/beacon-finder/build.ps1
```

To index additional SOP PDFs, install `surface[pdf]`, set `STRATAGUARD_SOP_DIR` to a local directory, and place a `sources.json` file next to its PDFs. Each entry maps a PDF filename to a title and an HTTPS source. Files stay local and each citation links to the page that matched.

```json
{
  "site-sop.pdf": {
    "title": "Site emergency plan",
    "url": "https://example.org/site-sop.pdf"
  }
}
```

The dashboard and finder are bench demonstration tools. Use the approved site plan and certified equipment for actual mine incidents.

---

## Verification Protocol (4-Act Demo)

| Act | Objective | Procedure | Expected Pass Criterion |
|---|---|---|---|
| **Act 1: Cold Boot & Genesis** | Validate safe boot, SPDT mode switch, and blackbox genesis | Power node with `GPIO 12` floating; toggle `GPIO 14` SPDT switch between `STATIC` (`HIGH`) and `HANDHELD` (`LOW`) | Clean boot without brownout; `Mode LED #2` (`GPIO 27`) reflects mode; LittleFS initializes genesis `prev_hash = "0" * 64` |
| **Act 2: Hazard Excursions & Blind-Visor** | Validate all 3 coded rhythms across sensors | Expose `MQ-4` to gas surge; induce `MQ-7` CO rise + `MPU-6050` wobble (`HANDHELD`); apply high-G shock or 15 s stillness (`HANDHELD`) | `V_pin <= 2.50 V`; Active Buzzer (`GPIO 25`) + Hazard LED #1 (`GPIO 26`) emit Triple-Chirp, 1 Hz Pulse, and 5 Hz Burst respectively |
| **Act 3: Surface BLE Ingestion** | Validate 28-byte packet framing and `CRC-16/CCITT-FALSE` | Run `make serve` and `make scan` within BLE range of the node | `ble_scanner` decodes `<HIIBBhHHIHHH` frames (`magic = 0x5347`) with zero CRC errors and posts telemetry to FastAPI |
| **Act 4: Blackbox Forensic Audit** | Validate tamper-evident SHA-256 hash chain | Export LittleFS blackbox log and run surface verifier; test negative case by altering 1 character in a record | Unmodified log passes canonical SHA-256 chain check; single-byte mutation is flagged at the exact corrupted record `index` |

---

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Underground mine failure modes, dual-mode state machine, coded alert timing spec, 28-byte BLE packet layout, SHA-256 LittleFS blackbox format, and 4-phase roadmap.
- [`docs/HARDWARE_WIRING.md`](docs/HARDWARE_WIRING.md) — Exact BOM, resistor color bands, `470 uF 16V+` capacitor polarity, dual-port USB power bank + MB-102 rail isolation, `V_RL = 2.0 * V_pin` divider math, Stages 0–4 bring-up, safety checklist, and troubleshooting.
