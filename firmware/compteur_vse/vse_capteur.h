// Mesure électrique : PZEM-004T v3 (compteur réel) ou charge simulée par un potentiomètre (Wokwi).
#pragma once
#include <Arduino.h>

namespace vse {

struct Measure {
  bool ok;              // faux : capteur muet (câble, alimentation du PZEM)
  float voltage_v;
  float current_a;
  float power_w;
  double delta_kwh;     // énergie consommée depuis la mesure précédente
};

class Sensor {
 public:
  void begin();
  Measure read(bool relay_on);

 private:
  double last_energy_kwh_ = -1;  // index interne du PZEM à la mesure précédente
  uint32_t last_ms_ = 0;
};

}  // namespace vse
