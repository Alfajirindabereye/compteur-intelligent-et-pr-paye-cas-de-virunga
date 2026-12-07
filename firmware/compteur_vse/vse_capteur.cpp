#include "vse_capteur.h"

#include <PZEM004Tv30.h>
#include <esp_log.h>

#include "config.h"

namespace vse {

// Même code sur le compteur réel et dans Wokwi : dans Wokwi, la puce simulée « PZEM-004T »
// (firmware/wokwi/pzem-004t.chip.c) répond au même protocole Modbus que le vrai module.
namespace {
HardwareSerial pzem_serial(1);
PZEM004Tv30* pzem = nullptr;
}  // namespace

void Sensor::begin() {
  // Le pilote UART d'ESP-IDF (uart_set_pin) demande toujours un pull-up sur la broche RX. GPIO 35
  // est une entrée seule, sans pull-up interne : ESP-IDF affiche alors « gpio_pullup_en(85): GPIO
  // number error (input-only pad) », sans conséquence (le PZEM pilote lui-même sa ligne TX). Ce
  // message est masqué pendant l'ouverture du port seulement ; toute autre erreur GPIO reste visible.
  esp_log_level_t gpio_level = esp_log_level_get("gpio");
  esp_log_level_set("gpio", ESP_LOG_NONE);
  pzem = new PZEM004Tv30(pzem_serial, PIN_PZEM_RX, PIN_PZEM_TX);
  esp_log_level_set("gpio", gpio_level);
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

}  // namespace vse
