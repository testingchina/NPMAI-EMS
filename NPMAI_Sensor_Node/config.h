#pragma once
#include <Arduino.h>

// =====================================================================
// EDIT EVERYTHING IN THIS FILE FOR YOUR SITE. Nothing in the other
// .cpp/.h files should need to change per-installation.
// =====================================================================

// ---------------- WiFi ----------------
#define WIFI_SSID                  "YOUR_WIFI_SSID"
#define WIFI_PASSWORD               "YOUR_WIFI_PASSWORD"
#define WIFI_CONNECT_TIMEOUT_MS     15000   // bounded wait at boot only
#define WIFI_RECONNECT_INTERVAL_MS  10000   // background retry cadence once running

// ---------------- MQTT ----------------
#define MQTT_BROKER_HOST            "your-broker-host-or-ip"
#define MQTT_BROKER_PORT            1883
#define MQTT_USERNAME               ""      // leave "" for no-auth brokers
#define MQTT_PASSWORD               ""
#define MQTT_CLIENT_ID_PREFIX       "npmai-node-"
// PubSubClient's default internal buffer is only 256 bytes for the WHOLE
// packet (topic + payload + MQTT headers). Our topic strings plus JSON
// payload can exceed that, so we grow it explicitly in MQTTHandler.
#define MQTT_MAX_PAYLOAD_BYTES      512

// ---------------- NTP ----------------
#define NTP_SERVER_1                "pool.ntp.org"
#define NTP_SERVER_2                "time.nist.gov"
#define GMT_OFFSET_SEC               0       // set to your building's UTC offset in seconds
#define DAYLIGHT_OFFSET_SEC          0
#define NTP_SYNC_TIMEOUT_MS          15000

// ---------------- Device / building identity ----------------
#define BUILDING_ID   "bldg01"
#define PANEL_ID      "panel-2F-main"
#define DEVICE_ID     "esp32-2F-01"

// ---------------- Pins: NPMAI-Node-v2 (ESP32-C3 SuperMini) ----------------
// Two CD74HC4067 analog muxes SHARE the same 4 select lines, so selecting
// channel N routes CT N (mux 1) and NTC N (mux 2) at the same time.
#define CT_MUX_SIG_PIN    0    // mux 1 common output -> ADC1_CH0 (12 CT channels, 0-11)
#define NTC_MUX_SIG_PIN   1    // mux 2 common output -> ADC1_CH1 (13 NTC channels, 0-12)
#define MUX_S0_PIN        6
#define MUX_S1_PIN        7
#define MUX_S2_PIN        8    // strapping pin on the C3, fine as an output after boot
#define MUX_S3_PIN        10
#define MUX_SETTLE_US     150  // wait after changing channel before the ADC reads
#define AMBIENT_MUX_CHANNEL 12 // NTC mux channel that holds the panel-air thermistor

// ---------------- Local safety failsafe ----------------
#define FAILSAFE_GPIO_PIN        4      // ULN2003A input -> relay + buzzer
#define FAILSAFE_RESET_BTN_PIN   9      // active-low, wired to GND via button, uses internal pullup
                                        // (strapping pin: do NOT hold it while powering on)
#define FAILSAFE_TEMP_C_DEFAULT  90.0f  // global default; override per-breaker below if needed
#define FAILSAFE_HYSTERESIS_C    5.0f   // must drop this far below threshold before auto-clearing
#define FAILSAFE_ACTIVE_HIGH     true   // set false if your relay/buzzer module is active-low

// ---------------- Watchdog ----------------
// If loop() stops running for this long the chip restarts itself, so a
// frozen device can never sit silently without watching temperatures.
#define WATCHDOG_TIMEOUT_S       30

// ---------------- ADC / supply ----------------
#define ADC_SUPPLY_MV            3300   // measure the 3V3 pin with a multimeter and put the real value here

// ---------------- Current transformers (ZMCT103C, 1000:1) ----------------
// CT_BURDEN_OHMS MUST equal the burden resistor you actually soldered.
//   33 ohm -> accurate up to about 16-20 A per breaker wire  (default here)
//   56 ohm -> accurate up to about 10 A (this is what the BOM currently lists)
// A wrong value here gives wrong current readings, nothing else breaks.
#define CT_BURDEN_OHMS           33.0f
#define CT_RATIO                 1000.0f
#define CT_WINDOW_MS             100    // 5 mains cycles at 50 Hz (6 at 60 Hz): whole cycles keep RMS accurate
#define CT_BIAS_MV               1650   // the 1.65 V mid-rail the CT signal rides on
#define CT_BIAS_TOLERANCE_MV     400    // mean outside 1650 +/- this = CT/bias wiring fault, reading rejected
#define CT_MIN_AMPS              0.15f  // below this is ADC noise, reported as 0 A

// ---------------- Thermistors (NTC 10k, B3950) ----------------
// Wiring assumed: 3V3 -> 10k fixed resistor -> node -> NTC -> GND, node goes to the mux.
// If you wire it the other way round (NTC to 3V3), set NTC_ON_BOTTOM to false.
#define NTC_FIXED_OHMS           10000.0f
#define NTC_R25_OHMS             10000.0f   // NTC resistance at 25 C
#define NTC_BETA                 3950.0f
#define NTC_ON_BOTTOM            true
#define NTC_ADC_SAMPLES          16         // averaged per reading to reduce ADC noise

// ---------------- Sampling / send cadence ----------------
#define SAMPLE_INTERVAL_MS      10000   // how often raw sensors are read + failsafe evaluated
#define SEND_INTERVAL_MS        60000   // how often the SAMPLE_INTERVAL_MS averages are transmitted

// ---------------- Ring buffer (offline buffering) ----------------
#define RING_BUFFER_CAPACITY 360  // 360 readings x 60s send interval = 6 hrs bridged outage per breaker's queue slot

// ---------------- Breaker table ----------------
// Breaker N is wired to CT mux channel N and NTC mux channel N.
struct BreakerCfg {
  const char* breaker_id;
  uint8_t mux_channel;          // 0-11, same channel number for the CT and the NTC
  float failsafe_temp_c;        // per-breaker override in deg C; 0 = use FAILSAFE_TEMP_C_DEFAULT
  float ct_ratio;               // 0 = use CT_RATIO (set for a different CT, e.g. SCT-013 on an incomer)
  float ct_burden_ohms;         // 0 = use CT_BURDEN_OHMS
};

#define NUM_BREAKERS 12

static const BreakerCfg BREAKERS[NUM_BREAKERS] = {
  {"brk-01",  0, 0, 0, 0},
  {"brk-02",  1, 0, 0, 0},
  {"brk-03",  2, 0, 0, 0},
  {"brk-04",  3, 0, 0, 0},
  {"brk-05",  4, 0, 0, 0},
  {"brk-06",  5, 0, 0, 0},
  {"brk-07",  6, 0, 0, 0},
  {"brk-08",  7, 0, 0, 0},
  {"brk-09",  8, 0, 0, 0},
  {"brk-10",  9, 0, 0, 0},
  {"brk-11", 10, 0, 0, 0},
  {"brk-12", 11, 0, 0, 0},
};
