#include <math.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include "config.h"
#include "Reading.h"
#include "AnalogMux.h"
#include "CurrentSensor.h"
#include "ThermalSensor.h"
#include "Failsafe.h"
#include "WiFiManager.h"
#include "TimeSync.h"
#include "RingBuffer.h"
#include "MQTTHandler.h"

AnalogMux     mux;
CurrentSensor currentSensor;
ThermalSensor thermalSensor;
Failsafe      failsafe;      
WiFiManager   wifiManager;
TimeSync      timeSync;
RingBuffer    ringBuffer;
MQTTHandler   mqttHandler;

// Each quantity keeps its OWN count of good readings, so a failed sensor
// read is left out of the average instead of being counted as a zero
// (which would drag the average down and fake a huge temperature gap).
struct BreakerAccumulator {
  double sumI = 0, sumTh = 0, sumTa = 0;
  uint16_t nI = 0, nTh = 0, nTa = 0;
};
static BreakerAccumulator accum[NUM_BREAKERS];

unsigned long lastSampleMs = 0;
unsigned long lastSendMs = 0;
bool statusSent = false;

static const char* resetReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "power_on";
    case ESP_RST_SW:        return "software";
    case ESP_RST_PANIC:     return "crash";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:       return "watchdog";
    case ESP_RST_BROWNOUT:  return "brownout";
    default:                return "other";
  }
}

// Works on both Arduino-ESP32 core 2.x and 3.x (the watchdog API changed).
static void watchdogBegin() {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t cfg = {
    .timeout_ms     = WATCHDOG_TIMEOUT_S * 1000,
    .idle_core_mask = 0,      // only watch our own loop task
    .trigger_panic  = true    // restart the chip on timeout
  };
  if (esp_task_wdt_init(&cfg) == ESP_ERR_INVALID_STATE) {
    esp_task_wdt_reconfigure(&cfg); // core already started one; just change it
  }
#else
  esp_task_wdt_init(WATCHDOG_TIMEOUT_S, true);
#endif
  esp_task_wdt_add(NULL);         // watch the current (loop) task
}

void setup() {
  // Relay pin goes to its safe "off" state before anything else runs.
  failsafe.begin();

  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("NPMAI Predictive Sensor - Layer 1 edge firmware (Node-v2) booting...");
  Serial.printf("[BOOT] Last restart reason: %s\n", resetReasonText());

  mux.begin();
  currentSensor.begin();
  thermalSensor.begin();

  wifiManager.begin();
  if (wifiManager.isConnected()) {
    Serial.println("[BOOT] WiFi connected, syncing NTP...");
    if (!timeSync.begin()) {
      Serial.println("[BOOT] NTP sync timed out - will keep the system clock's best effort"
                      " and readings will carry timestamp=0 until it eventually syncs.");
    }
  } else {
    Serial.println("[BOOT] WiFi not connected at boot - will keep retrying in the background."
                    " The local thermal failsafe is fully active regardless of network state.");
  }

  mqttHandler.begin();

  // Start the watchdog only now: the WiFi/NTP waits above can legitimately
  // take a while, and loop() feeds it from here on.
  watchdogBegin();

  // Pretend a full interval has already passed so the first sample (and
  // failsafe check) runs immediately - important right after a watchdog
  // restart, so an overheated breaker is re-detected within seconds.
  lastSampleMs = millis() - SAMPLE_INTERVAL_MS;
  lastSendMs = millis();

  Serial.println("[BOOT] Setup complete, entering main loop.");
}

void loop() {
  esp_task_wdt_reset(); // "pet the dog": proves loop() is still running

  wifiManager.update();
  mqttHandler.update();

  if (!statusSent && mqttHandler.isConnected()) {
    statusSent = mqttHandler.publishStatus(resetReasonText());
  }

  unsigned long now = millis();

  if (now - lastSampleMs >= SAMPLE_INTERVAL_MS) {
    lastSampleMs = now;

    // Panel-air thermistor: read once per tick, shared by every breaker.
    mux.select(AMBIENT_MUX_CHANNEL);
    float ambientC = thermalSensor.readCelsius();
    if (isnan(ambientC)) {
      Serial.println("[SAMPLE] Ambient thermistor invalid (unplugged/shorted?)");
    }

    for (uint8_t b = 0; b < NUM_BREAKERS; b++) {
      esp_task_wdt_reset(); // each breaker takes ~100 ms; keep feeding the watchdog

      const BreakerCfg &bc = BREAKERS[b];
      float burden = (bc.ct_burden_ohms > 0) ? bc.ct_burden_ohms : CT_BURDEN_OHMS;
      float ratio  = (bc.ct_ratio > 0)       ? bc.ct_ratio       : CT_RATIO;

      // One select routes this breaker's CT (mux 1) AND its NTC (mux 2).
      mux.select(bc.mux_channel);

      float iRms = currentSensor.readRMSCurrent(burden, ratio);
      float hotspotC = thermalSensor.readCelsius();

      if (isnan(iRms)) {
        Serial.printf("[SAMPLE] %s: CT signal invalid (wiring/bias fault?)\n", bc.breaker_id);
      }

      if (isnan(hotspotC)) {
        Serial.printf("[SAMPLE] %s: thermistor invalid (unplugged/shorted?) - failsafe not evaluated\n",
                      bc.breaker_id);
      } else {
        failsafe.evaluate(hotspotC, bc.failsafe_temp_c);
      }

      BreakerAccumulator &a = accum[b];
      if (!isnan(iRms)) {
        a.sumI += iRms;
        a.nI++;
      }
      if (!isnan(hotspotC)) {
        a.sumTh += hotspotC;
        a.nTh++;
      }
      if (!isnan(ambientC)) {
        a.sumTa += ambientC;
        a.nTa++;
      }
    }
  }

  if (now - lastSendMs >= SEND_INTERVAL_MS) {
    lastSendMs = now;

    for (uint8_t b = 0; b < NUM_BREAKERS; b++) {
      BreakerAccumulator &a = accum[b];
      // Need at least one good current, hotspot and ambient reading this
      // minute. Otherwise skip: a made-up value is worse than no reading,
      // because the server would compute resistance from it.
      if (a.nI == 0 || a.nTh == 0 || a.nTa == 0) {
        Serial.printf("[SEND] %s: no valid sensor data this interval (I=%u, Thotspot=%u, Tambient=%u good reads) - skipping\n",
                        BREAKERS[b].breaker_id, a.nI, a.nTh, a.nTa);
        a = BreakerAccumulator();
        continue;
      }

      Reading r;
      strlcpy(r.device_id, DEVICE_ID, MAX_ID_LEN);
      strlcpy(r.panel_id, PANEL_ID, MAX_ID_LEN);
      strlcpy(r.breaker_id, BREAKERS[b].breaker_id, MAX_ID_LEN);
      r.timestamp  = timeSync.nowUnix(); // 0 if NTP has never synced - see TimeSync.h
      r.I_rms      = (float)(a.sumI / a.nI);
      r.T_hotspot  = (float)(a.sumTh / a.nTh);
      r.T_ambient  = (float)(a.sumTa / a.nTa);
      r.wifi_rssi  = wifiManager.rssi();

      bool sent = mqttHandler.isConnected() && mqttHandler.publish(r);
      if (!sent) {
        if (!ringBuffer.push(r)) {
          Serial.printf("[SEND] Ring buffer full (%u/%u) - dropping this reading for %s\n",
                        ringBuffer.count(), RING_BUFFER_CAPACITY, r.breaker_id);
        }
      }

      a = BreakerAccumulator();
    }

    const uint16_t MAX_FLUSH_PER_TICK = 20;
    uint16_t flushed = 0;
    Reading buffered;
    while (mqttHandler.isConnected() && flushed < MAX_FLUSH_PER_TICK && ringBuffer.pop(buffered)) {
      if (!mqttHandler.publish(buffered)) {

        ringBuffer.push(buffered);
        break;
      }
      flushed++;
    }
    if (flushed > 0) {
      Serial.printf("[SEND] Flushed %u buffered reading(s), %u remaining\n",
                    flushed, ringBuffer.count());
    }
  }
}
