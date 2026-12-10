#pragma once
#include <Arduino.h>
#include "config.h"

class CurrentSensor {
public:
  // Sets up the ADC pin (full 0-3.3V range). Call once at boot.
  void begin();

  // Blocking for CT_WINDOW_MS. The caller must have already selected the
  // CT's mux channel (AnalogMux::select). Returns true-RMS primary-side
  // current in Amps, or NAN if the signal looks wrong (CT or bias wiring
  // fault). Readings below CT_MIN_AMPS are returned as 0.
  float readRMSCurrent(float burden_ohms, float ct_ratio);
};
