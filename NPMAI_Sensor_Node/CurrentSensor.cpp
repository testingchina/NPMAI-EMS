#include "CurrentSensor.h"
#include <math.h>

void CurrentSensor::begin() {
  analogReadResolution(12);
  // 11 dB attenuation = the ADC can read up to roughly 2.5 V reliably.
  analogSetPinAttenuation(CT_MUX_SIG_PIN, ADC_11db);
}

float CurrentSensor::readRMSCurrent(float burden_ohms, float ct_ratio) {
  // ============================================================
  // True RMS current calculation - the math, explained
  // ============================================================
  //
  // A CT induces a small AC current in its secondary winding, scaled
  // down from the breaker wire's current by the turns ratio (a 1000:1 CT
  // gives 1/1000th). The burden resistor turns that into a voltage:
  // V = I_secondary * R_burden.
  //
  // The ESP32 ADC cannot read negative voltages, so the board adds a DC
  // "bias" of about 1.65 V (half the supply) and the waveform swings
  // above and below that. Every raw sample is:
  //
  //     sample = DC_bias + AC_swing(t)
  //
  // Averaging the samples would only return the bias, so we compute RMS
  // (Root Mean Square): remove the bias, square, average, square-root.
  // Squaring matters because heat in a wire scales with I^2 * R, which
  // is exactly the physics this product monitors.
  //
  // Removing the bias: instead of tracking it with a filter, we use the
  // identity  variance = mean(x^2) - mean(x)^2.  Over a window of whole
  // mains cycles, the variance IS the mean square of the AC part, with
  // the bias removed exactly and no filter warm-up needed. (The previous
  // ADS1115 version used a slow moving-average filter, which could not
  // settle within a short window.)
  //
  // We sample for CT_WINDOW_MS = 100 ms: exactly 5 cycles at 50 Hz and
  // 6 at 60 Hz, so the window always covers whole cycles.

  analogReadMilliVolts(CT_MUX_SIG_PIN); // throw away first read after a mux change

  double sum = 0.0, sumSquares = 0.0;
  uint32_t n = 0;
  uint32_t startMs = millis();
  while ((millis() - startMs) < CT_WINDOW_MS) {
    double mv = (double)analogReadMilliVolts(CT_MUX_SIG_PIN);
    sum += mv;
    sumSquares += mv * mv;
    n++;
  }
  if (n < 100) return NAN; // ADC too slow / something is badly wrong

  double mean = sum / (double)n;

  // Sanity check: with the CT and bias network wired correctly the mean
  // sits near 1.65 V. Far from that means a missing bias, broken wire
  // or floating input - report a fault instead of a fake current.
  if (fabs(mean - (double)CT_BIAS_MV) > (double)CT_BIAS_TOLERANCE_MV) return NAN;

  double variance = sumSquares / (double)n - mean * mean;
  if (variance < 0.0) variance = 0.0;
  double rmsVolts = sqrt(variance) / 1000.0; // mV -> V, RMS voltage across the burden

  // Ohm's law: I_secondary = V / R_burden, then scale up by the CT ratio
  // to get the breaker wire's (primary) current.
  double amps = (rmsVolts / (double)burden_ohms) * (double)ct_ratio;

  if (amps < (double)CT_MIN_AMPS) amps = 0.0; // ADC noise floor, not real current
  return (float)amps;
}
