#include "AnalogMux.h"
#include "config.h"

void AnalogMux::begin() {
  pinMode(MUX_S0_PIN, OUTPUT);
  pinMode(MUX_S1_PIN, OUTPUT);
  pinMode(MUX_S2_PIN, OUTPUT);
  pinMode(MUX_S3_PIN, OUTPUT);
  _last = -1;
  select(0);
}

void AnalogMux::select(uint8_t channel) {
  channel &= 0x0F;
  if (_last == (int8_t)channel) return;

  // The 4067 reads S3..S0 as a 4-bit binary number: channel 5 = 0101
  // means S0=1, S1=0, S2=1, S3=0.
  digitalWrite(MUX_S0_PIN, (channel >> 0) & 1);
  digitalWrite(MUX_S1_PIN, (channel >> 1) & 1);
  digitalWrite(MUX_S2_PIN, (channel >> 2) & 1);
  digitalWrite(MUX_S3_PIN, (channel >> 3) & 1);
  _last = channel;
  delayMicroseconds(MUX_SETTLE_US);
}
