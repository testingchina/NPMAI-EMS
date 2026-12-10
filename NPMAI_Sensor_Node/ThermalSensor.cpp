#include "ThermalSensor.h"
#include <math.h>

void ThermalSensor::begin() {
  analogReadResolution(12);
  analogSetPinAttenuation(NTC_MUX_SIG_PIN, ADC_11db);
}

float ThermalSensor::readCelsius() {
  analogReadMilliVolts(NTC_MUX_SIG_PIN); // throw away first read after a mux change

  double sum = 0.0;
  for (uint8_t i = 0; i < NTC_ADC_SAMPLES; i++) {
    sum += (double)analogReadMilliVolts(NTC_MUX_SIG_PIN);
  }
  double mv = sum / (double)NTC_ADC_SAMPLES;

  // Voltage at the divider is (almost) 0 V if the NTC is shorted and
  // (almost) the full supply if it is unplugged. Either is a sensor
  // fault, not a temperature.
  if (mv < 50.0 || mv > (double)ADC_SUPPLY_MV - 50.0) return NAN;

  // Voltage divider -> NTC resistance.
  double rNtc = NTC_ON_BOTTOM
    ? (double)NTC_FIXED_OHMS * mv / ((double)ADC_SUPPLY_MV - mv)
    : (double)NTC_FIXED_OHMS * ((double)ADC_SUPPLY_MV - mv) / mv;

  // Beta equation (the one-coefficient form of Steinhart-Hart, the
  // right model when the datasheet gives only B = 3950):
  //     1/T = 1/T0 + ln(R/R0) / B        (temperatures in Kelvin)
  double invT = 1.0 / 298.15 + log(rNtc / (double)NTC_R25_OHMS) / (double)NTC_BETA;
  double tC = 1.0 / invT - 273.15;

  if (tC < -40.0 || tC > 150.0) return NAN;
  return (float)tC;
}
