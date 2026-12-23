# System Architecture Specification

Dhumajana (**StrataGuard + Blind-Visor**) is engineered around four primary operational failure modes observed in underground mining environments. Every hardware interface, firmware state transition, BLE frame field, and flash storage record maps directly to mitigating one or more of these failure modes.

---

## 1. Underground Mine Failure Modes

| ID | Failure Mode | Physical / Operational Mechanism | StrataGuard + Blind-Visor Mitigation |
|---|---|---|---|
| **FM-1** | **Methane / Hydrocarbon & CO Poisoning** | Methane (`CH4`) pockets stratify near roofs and blind headings; carbon monoxide (`CO`) accumulates silently from blasting, diesel exhaust, or smoldering coal. | Dual-ADC1 gas sensing (`MQ-4` on `GPIO 34`, `MQ-7` at constant `5 V` on `GPIO 32`) via `10 kOhm / 10 kOhm` dividers (`V_RL = 2.0 * V_pin`). |
| **FM-2** | **Incapacitation, Fall & Post-Shock Immobilization** | Roof falls, equipment strikes, or CO-induced disorientation leave a miner unsteady or motionless underground without a witness. | `MPU-6050` (`I2C 0x68`) detects high-G shock (`STATIC` & `HANDHELD`), sustained shaky wobble paired with rising CO (`HANDHELD`), and 15-second motionless SOS (`HANDHELD`). |
| **FM-3** | **Zero-Visibility Smoke & Dust Occlusion** | Coal dust suspension or fire smoke reduces visual range to zero; screens and status tables become unreadable. | **Blind-Visor** coded alerting drives `Active Buzzer` (`GPIO 25`) and `Hazard LED #1` (`GPIO 26`) with three distinct temporal rhythms identifiable by ear or peripheral flash. |
| **FM-4** | **Telemetry Blackout & Post-Incident Tampering** | Rockfalls, power loss, or 2.4 GHz tunnel attenuation sever live RF links; volatile RAM logs are lost on reset and mutable logs are vulnerable to tampering. | Append-only **LittleFS SHA-256 hash-chained blackbox** persists every hazard event locally for cryptographic post-incident audit. |

---

## 2. Dual-Mode State Machine (`STATIC` vs `HANDHELD`)

Mode selection is read from the 3-pin SPDT slide switch on `GPIO 14` (`INPUT_PULLUP`) and reflected on `Mode LED #2` (`GPIO 27`):
- **`STATIC` (`mode = 0x00`)**: `GPIO 14` open (`HIGH`). Fixed gallery/anchor deployment. Monitors `MQ-4` gas surge (`bit 0`) and high-G impact/shock (`bit 2`). Suppresses `HANDHELD`-only personal motion rules (`CO_WOBBLE`, `MOTIONLESS_SOS`).
- **`HANDHELD` (`mode = 0x01`)**: `GPIO 14` closed to `GND` (`LOW`). Wearable/handheld scout deployment. Enables all four hazard detectors: `MQ-4` gas surge (`bit 0`), `MQ-7` CO trend + `MPU-6050` shaky wobble (`bit 1`), high-G shock (`bit 2`), and 15-second motionless SOS (`bit 3`).

```mermaid
stateDiagram-v2
    [*] --> BOOT_SELF_TEST
    BOOT_SELF_TEST --> PREHEAT_BASELINE : MPU-6050 (0x68) + LittleFS OK
    PREHEAT_BASELINE --> MONITOR_STATIC : Baseline ready & GPIO14 == HIGH
    PREHEAT_BASELINE --> MONITOR_HANDHELD : Baseline ready & GPIO14 == LOW

    MONITOR_STATIC --> MONITOR_HANDHELD : GPIO14 -> LOW
    MONITOR_HANDHELD --> MONITOR_STATIC : GPIO14 -> HIGH

    MONITOR_STATIC --> ALERT_TRIPLE_CHIRP : MQ-4 gas surge
    MONITOR_HANDHELD --> ALERT_TRIPLE_CHIRP : MQ-4 gas surge

    MONITOR_HANDHELD --> ALERT_1HZ_PULSE : Rising MQ-7 CO + MPU-6050 wobble
    MONITOR_STATIC --> ALERT_5HZ_BURST : High-G shock
    MONITOR_HANDHELD --> ALERT_5HZ_BURST : High-G shock OR 15s Motionless SOS

    ALERT_TRIPLE_CHIRP --> MONITOR_STATIC : Cleared & GPIO14 == HIGH
    ALERT_TRIPLE_CHIRP --> MONITOR_HANDHELD : Cleared & GPIO14 == LOW
    ALERT_1HZ_PULSE --> MONITOR_HANDHELD : Cleared
    ALERT_5HZ_BURST --> MONITOR_STATIC : Cleared & GPIO14 == HIGH
    ALERT_5HZ_BURST --> MONITOR_HANDHELD : Cleared & GPIO14 == LOW
```

---

## 3. Coded Alert Timing Specification

All Blind-Visor outputs use non-blocking `millis()` scheduling on `Active Buzzer` (`GPIO 25`) and `Hazard LED #1` (`GPIO 26`) so BLE advertising, sensor polling, and LittleFS writes remain responsive during alarms.

| Rhythm | Timing Pattern | Condition | Active Modes | `alert_flags` Bit |
|---|---|---|---|---|
| **Triple-Chirp** | `3x (80 ms ON / 80 ms OFF) + 600 ms pause` | `MQ-4` gas surge | `STATIC` & `HANDHELD` | `bit 0` (`MQ4_SURGE = 0x01`) |
| **1 Hz Slow Heavy Pulse** | `500 ms ON / 500 ms OFF` | Rising CO trend (`MQ-7`) + sustained shaky wobble (`MPU-6050`) | `HANDHELD` only | `bit 1` (`CO_WOBBLE = 0x02`) |
| **5 Hz Rapid Burst / Strobe** | `100 ms ON / 100 ms OFF` | High-G impact/shock (`STATIC` & `HANDHELD`) or 15 s Motionless SOS (`HANDHELD`) | `STATIC` & `HANDHELD` (`SHOCK`), `HANDHELD` (`SOS`) | `bit 2` (`SHOCK = 0x04`), `bit 3` (`MOTIONLESS_SOS = 0x08`) |

---

## 4. 28-Byte BLE Packet Specification

Telemetry is broadcast in BLE GAP Manufacturer Specific Data (`AD Type 0xFF`) as a packed, little-endian **28-byte** binary structure matching Python `struct` format **`<HIIBBhHHIHHH`**.

- **Byte Order**: Little-endian (`<`)
- **Total Size**: `2 + 4 + 4 + 1 + 1 + 2 + 2 + 2 + 4 + 2 + 2 + 2 = 28 bytes`
- **Integrity Check**: `CRC-16/CCITT-FALSE` computed over bytes `0..25` (first 26 bytes) and stored in bytes `26..27`.

### Byte-Offset Table (`<HIIBBhHHIHHH`)

| Offset | Size (B) | Struct Type | C Type | Field Name | Encoding / Values | Description |
|---|---|---|---|---|---|---|
| `0..1` | `2` | `H` | `uint16_t` | `magic` | `0x5347` (`"SG"`) | StrataGuard protocol magic header |
| `2..5` | `4` | `I` | `uint32_t` | `node_id` | `uint32` | Unique 32-bit node identifier |
| `6..9` | `4` | `I` | `uint32_t` | `seq` | `uint32` | Monotonic BLE packet sequence counter |
| `10` | `1` | `B` | `uint8_t` | `mode` | `0=STATIC`, `1=HANDHELD` | Hardware SPDT switch state (`GPIO 14`) |
| `11` | `1` | `B` | `uint8_t` | `alert_flags` | Bitmask | `bit0=MQ4_SURGE`, `bit1=CO_WOBBLE`, `bit2=SHOCK`, `bit3=MOTIONLESS_SOS` |
| `12..13` | `2` | `h` | `int16_t` | `mq4_delta` | Signed `int16` | `MQ-4` delta relative to baseline (`GPIO 34`) |
| `14..15` | `2` | `H` | `uint16_t` | `co_trend` | `uint16` | `MQ-7` rising CO trend metric (`GPIO 32`) |
| `16..17` | `2` | `H` | `uint16_t` | `peak_g_mg` | Millig (`mg`) | Peak acceleration magnitude from `MPU-6050` |
| `18..21` | `4` | `I` | `uint32_t` | `uptime_s` | Seconds | Monotonic node uptime in seconds |
| `22..23` | `2` | `H` | `uint16_t` | `event_count` | `uint16` | Total blackbox hazard events recorded |
| `24..25` | `2` | `H` | `uint16_t` | `reserved` | `0x0000` | Reserved for future flags/extensions |
| `26..27` | `2` | `H` | `uint16_t` | `crc16` | `CRC-16/CCITT-FALSE` | Checksum over bytes `0..25` |

### CRC-16/CCITT-FALSE Parameters

| Parameter | Value |
|---|---|
| Polynomial | `0x1021` |
| Initial Value | `0xFFFF` |
| Input Reflected (`RefIn`) | `false` |
| Output Reflected (`RefOut`) | `false` |
| Final XOR (`XorOut`) | `0x0000` |
| Check (`"123456789"`) | `0x29B1` |

Any frame received by `ble_scanner` whose computed `CRC-16/CCITT-FALSE` over `payload[0:26]` does not match `crc16` at `payload[26:28]` (or whose `magic != 0x5347`) is rejected before entering the FastAPI telemetry store.

---

## 5. SHA-256 LittleFS Hash-Chain Specification

To guarantee post-incident forensic integrity when RF links are unavailable, every hazard event is appended to a SHA-256 hash chain stored in LittleFS flash.

### Chain Construction

1. **Genesis Anchor**:
   - `prev_hash = "0" * 64` (64 ASCII `'0'` hex characters).
2. **Canonical Hash Input**:
   ```python
   canonical = f"{index}|{timestamp_ms}|{event_type}|{peak_g_mg}|{mode}|{prev_hash}"
   record_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
   ```
3. **Chaining**:
   - For record `index = i`, `prev_hash` equals the lowercase 64-character hex SHA-256 digest of record `i - 1` (or `"0" * 64` for `i = 0`).
4. **Boot Recovery**:
   - On reboot, the firmware reads the LittleFS log to the last complete valid record, recovers `prev_hash = last_record.hash` and `index = last_record.index + 1`, and resumes chaining across power cycles.

```mermaid
flowchart LR
    G["Genesis: prev_hash = '0' * 64"] --> R0["Record 0: 0|ts|event|peak_g|mode|prev_hash"]
    R0 -->|"SHA-256"| H0["H_0 (64 hex chars)"]
    H0 --> R1["Record 1: 1|ts|event|peak_g|mode|H_0"]
    R1 -->|"SHA-256"| H1["H_1 (64 hex chars)"]
    H1 --> RN["Record N: N|ts|event|peak_g|mode|H_{N-1}"]
    RN -->|"SHA-256"| HN["H_N (64 hex chars)"]
```

### Surface Forensic Verification

The surface verifier (`strataguard_surface`) validates an exported LittleFS blackbox log by:
1. Initializing `expected_prev = "0" * 64`.
2. Iterating through each record `i = 0..N`:
   - Verifying `record["prev_hash"] == expected_prev`.
   - Computing `expected_hash = sha256(f"{index}|{timestamp_ms}|{event_type}|{peak_g_mg}|{mode}|{prev_hash}".encode("utf-8")).hexdigest()`.
   - Verifying `record["hash"] == expected_hash`.
   - Updating `expected_prev = record["hash"]`.
3. Reporting the exact record `index` and failure reason if any field is modified, deleted, or reordered.

---

## 6. Phased Engineering Roadmap

| Phase | Scope | Transport & Hardware | Key Deliverable |
|---|---|---|---|
| **Phase 1: Bench Prototype** | Single-node validation on breadboard/MB-102 | ESP32 + `MQ-4` + `MQ-7` (`10k/10k` dividers) + `MPU-6050` + Active Buzzer + Dual LEDs + SPDT switch + 28B BLE + LittleFS SHA-256 | Verified 4-Act Demo, `CRC-16/CCITT-FALSE` framing, FastAPI surface audit station |
| **Phase 2: Static / Handheld Mesh** | Multi-node underground relay | Dual-mode `STATIC` anchors + `HANDHELD` scouts over BLE + ESP-NOW peer-to-peer mesh | Multi-hop hazard propagation and RSSI zone proximity tracking |
| **Phase 3: Sub-GHz LoRa + Breadcrumbs** | Extended tunnel range beyond 2.4 GHz attenuation | 433 MHz LoRa (`SX1278`) transceivers + deployable battery-backed breadcrumb relay pucks | Line-of-sight and around-corner tunnel telemetry relay for rescue teams |
| **Phase 4: Intrinsic Safety & Mine Backbone** | Production underground deployment | ATEX / IECEx intrinsically safe current-limited enclosure + Leaky Feeder RF coupling + Through-The-Earth (TTE) ELF/VLF emergency uplink | Certified hazardous-atmosphere operation and mine-wide surface integration |
