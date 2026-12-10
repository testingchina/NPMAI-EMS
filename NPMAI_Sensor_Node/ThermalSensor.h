#pragma once
#include <Arduino.h>
#include "config.h"

// Reads the 10k NTC thermistors through the second analog mux. Replaces
// the old MLX90640 camera driver: one thermistor per breaker lug plus
// one for panel air.
class ThermalSensor {
public:
  // Sets up the ADC pin. Call once at boot.
  void begin();

  // The caller must have already selected the NTC's mux channel.
  // Returns temperature in deg C, or NAN if the sensor looks open
  // (unplugged) or shorted, or the result is outside -40..150 C.
  float readCelsius();
};
