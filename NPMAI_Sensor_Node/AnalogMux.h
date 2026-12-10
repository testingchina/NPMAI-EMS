#pragma once
#include <Arduino.h>

// Driver for the two CD74HC4067 16-channel analog multiplexers. Both
// share the same four select lines (S0-S3), so one select() call routes
// CT channel N and NTC channel N to their ADC pins together. The EN pin
// on each module is tied to GND (always enabled).
class AnalogMux {
public:
  void begin();
  // channel 0-15. Waits MUX_SETTLE_US after a change so the ADC input
  // has settled before the caller reads. No-op if already on that channel.
  void select(uint8_t channel);

private:
  int8_t _last = -1;
};
