// Interface avec l'abonné et organes du compteur : écran LCD 16x2 (I2C), clavier 4x4,
// buzzer, LED verte / rouge, relais de coupure et contact d'ouverture du boîtier.
//
// Clavier :  0-9 saisir un code de recharge (20 chiffres)   # valider   * effacer un chiffre
//            A détails du compteur   B réseau   C annuler la saisie
#pragma once
#include <Arduino.h>

namespace vse {

enum class Screen { kHome, kDetails, kNetwork };

struct Display {
  double balance_kwh;
  double energy_kwh;
  float power_w;
  float voltage_v;
  bool relay_on;
  uint8_t cut_reason;
  int signal_percent;
  bool network_ok;
  uint32_t queued;
  bool tamper;
  bool clock_known;
  int64_t now_ms;
  int credit_percent;  // solde en % de la dernière recharge (-1 : inconnu)
};

class Hardware {
 public:
  void begin();
  void set_relay(bool on);
  bool tamper_open();               // anti-rebond 200 ms
  char read_key();                  // 0 si aucune touche
  void beep_key();
  void beep_ok();
  void beep_error();
  void beep_alarm();
  void update_leds(bool relay_on, bool alert, uint32_t now_ms);
  void show(const Display& display, Screen screen, const char* meter_id);
  void show_entry(const char* digits);  // saisie d'un code en cours
  // Message de 2 lignes (16 caractères) affiché `duration_ms` à la place de l'écran courant.
  void flash_message(const char* line1, const char* line2, uint32_t duration_ms);
  bool message_active() const { return millis() < message_until_; }

 private:
  void line(int row, const char* text);
  uint32_t message_until_ = 0;
  bool tamper_state_ = false;
  bool tamper_candidate_ = false;
  uint32_t tamper_since_ = 0;
};

}  // namespace vse
