# NPMAI-Predictive Sensor — Layer 1: ESP32-C3 Edge Firmware (Node-v2)

Pure acquisition + relay. No physics is computed here — that's Layers 3/4
in the cloud. This device's job: read CT current + NTC temperature
accurately, get the data off-device reliably (buffering through outages),
and guarantee the local overtemp failsafe fires regardless of connectivity.

Hardware: ESP32-C3 SuperMini, 12x ZMCT103C CTs and 13x NTC 10k B3950
thermistors read through two CD74HC4067 analog muxes, ULN2003A driving a
relay + buzzer failsafe. Powered from an HLK-PM01.

## File structure

```
NPMAI_Sensor_Node/
├── NPMAI_Sensor_Node.ino   Main sketch — setup()/loop(), watchdog, ties everything together
├── config.h                 EVERYTHING you edit per-site: WiFi, MQTT, pins, burden resistor, breaker table
├── Reading.h                 Shared telemetry struct
├── AnalogMux.h / .cpp         Drives the shared S0-S3 select lines of both CD74HC4067 muxes
├── CurrentSensor.h / .cpp     CT reading + true-RMS calculation (ESP32 ADC)
├── ThermalSensor.h / .cpp     NTC thermistor reading (Beta equation)
├── Failsafe.h / .cpp          Local, network-independent overtemp trip
├── WiFiManager.h / .cpp       Non-blocking connect/reconnect
├── TimeSync.h / .cpp          NTP-based real timestamps
├── RingBuffer.h / .cpp        In-RAM circular buffer for offline periods
└── MQTTHandler.h / .cpp       Topic building, JSON payload, publish, one-shot restart-status message
```

## Building

- **Arduino IDE**: open `NPMAI_Sensor_Node.ino`. Board: "ESP32C3 Dev Module",
  **USB CDC On Boot: Enabled** (needed for Serial over the SuperMini's USB-C).
- **PlatformIO**: open this folder directly; `platformio.ini` is included.

## Libraries — exact versions

| Library | Author | Version | Notes |
|---|---|---|---|
| **PubSubClient** | Nick O'Leary (knolleary) | **2.8** | MQTT client |
| **ArduinoJson** | Benoit Blanchon | **7.4.2** | This code uses the v7 `JsonDocument` API, NOT v6 |
| ESP32 board package | Espressif Systems | 2.0.x or 3.x | Watchdog code in the sketch handles both |

(No ADS1115 / MLX90640 / BusIO libraries are needed any more.)

## Wiring

| Function | GPIO |
|---|---|
| CT mux (CD74HC4067 #1) common output | 0 |
| NTC mux (CD74HC4067 #2) common output | 1 |
| Mux select S0 / S1 / S2 / S3 (shared by both muxes) | 6 / 7 / 8 / 10 |
| Failsafe output (ULN2003A input) | 4 |
| Reset / acknowledge button (to GND) | 9 |

- Breaker N uses channel N on BOTH muxes. Channel 12 of the NTC mux is the panel-air thermistor.
- **CT**: each ZMCT103C secondary has its own burden resistor across it; one side
  goes to the shared 1.65 V bias (2x 10k from 3V3/GND + 10 µF), the other side to the mux channel.
- **NTC**: 3V3 → 10k → node → NTC → GND; node goes to the mux channel. (If wired the other
  way, set `NTC_ON_BOTTOM false` in `config.h`.)
- Add a 10k pulldown on GPIO4 so the relay cannot twitch while the chip boots.
- GPIO8 and GPIO9 are boot-strapping pins on the C3: don't hold the button while powering on.

## Setup you MUST do per physical install

1. **Burden resistor**: set `CT_BURDEN_OHMS` in `config.h` to the value you soldered
   (33 Ω ≈ up to 16–20 A, 56 Ω ≈ up to 10 A). Verify with a known load (space heater of known
   wattage) against a clamp meter.
2. **3V3 rail**: measure it and set `ADC_SUPPLY_MV` (it affects temperature accuracy).
3. **Temperature check**: compare each thermistor against a trusted thermometer
   (room temperature and an ice-water bath). Accuracy near the 90 °C trip point is about ±2–3 °C.
4. **Breaker table**: edit names / per-breaker overrides (`ct_ratio`, `ct_burden_ohms`,
   `failsafe_temp_c`) in `BREAKERS[]`.

## Timing / safety notes

- Each breaker takes ~100 ms (`CT_WINDOW_MS`, 5 mains cycles), so a full 12-breaker tick is
  about 1.5 s, well inside the 10 s `SAMPLE_INTERVAL_MS`.
- Currents below `CT_MIN_AMPS` (0.15 A) are reported as 0: that is the ADC's noise floor.
- **Watchdog**: if `loop()` stalls for `WATCHDOG_TIMEOUT_S` (30 s) the chip restarts. After a
  restart the first sample runs immediately.
- **Restart reason**: printed on Serial at boot and published once to
  `building/{id}/panel/{id}/status` after MQTT connects (`power_on`, `watchdog`, `brownout`, `crash`...).
  Repeated `brownout` means the 5V rail needs a bigger capacitor.
- A thermistor that reads open or shorted is logged and skipped; it does NOT trip the failsafe.

## What this firmware deliberately does NOT do

- No R_effective, EWMA, CUSUM, or any trend math — raw readings only.
  That's Layer 3/4's job, working from the raw rows this device writes
  via Layer 2's ingestion API.
- No AI/LLM calls, no severity classification — that's Layer 5.
- The failsafe threshold here is a single hardcoded trip point per
  breaker (with hysteresis), not the physics-aware Delta-T severity
  scale used upstream — it's intentionally dumb and independent, as the
  offline failsafe of last resort.
