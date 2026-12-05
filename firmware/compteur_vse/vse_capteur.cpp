#include "vse_capteur.h"

#include "config.h"

#ifndef VSE_WOKWI
#include <PZEM004Tv30.h>
#endif

namespace vse {

#ifndef VSE_WOKWI

namespace {
HardwareSerial pzem_serial(1);
PZEM004Tv30* pzem = nullptr;
}  // namespace

void Sensor::begin() {
  pzem = new PZEM004Tv30(pzem_serial, PIN_PZEM_RX, PIN_PZEM_TX);
  last_ms_ = millis();
}

Measure Sensor::read(bool relay_on) {
  (void)relay_on;  // le PZEM mesure ce qui passe réellement (0 W relais ouvert)
  Measure measure = {false, 0, 0, 0, 0};
  float voltage = pzem->voltage();
  float current = pzem->current();
  float power = pzem->power();
  float energy = pzem->energy();  // index interne du PZEM (kWh, résolution 1 Wh)
  if (isnan(voltage) || isnan(current) || isnan(power) || isnan(energy)) return measure;
  measure.ok = true;
  measure.voltage_v = voltage;
  measure.current_a = current;
  // Bornes et cohérence exigées par le serveur (P <= U·I, facteur de puissance <= 1).
  measure.power_w = min(power, voltage * current);
  if (last_energy_kwh_ >= 0 && energy >= last_energy_kwh_) {
    measure.delta_kwh = energy - last_energy_kwh_;
  }  // sinon : premier relevé, ou index du PZEM remis à zéro (rien n'est débité)
  last_energy_kwh_ = energy;
  last_ms_ = millis();
  return measure;
}

#else  // Wokwi : pas de PZEM, la charge de la maison se règle au potentiomètre (0 à 3 kW).

void Sensor::begin() {
  pinMode(PIN_LOAD_POT, INPUT);
  last_ms_ = millis();
}

Measure Sensor::read(bool relay_on) {
  uint32_t now = millis();
  float elapsed_h = (now - last_ms_) / 3600000.0f;
  last_ms_ = now;
  Measure measure = {true, 0, 0, 0, 0};
  measure.voltage_v = 220.0f + random(-40, 41) / 10.0f;
  if (relay_on) {
    measure.power_w = analogRead(PIN_LOAD_POT) * 3000.0f / 4095.0f;
    measure.current_a = measure.power_w / measure.voltage_v;
    measure.delta_kwh = measure.power_w * elapsed_h * WOKWI_TIME_FACTOR / 1000.0f;  // voir config.h
  }
  return measure;
}

#endif

}  // namespace vse
