// Puce simulée Wokwi : PZEM-004T v3 (module de mesure de l'énergie) et les appareils de la maison.
//
// Répond au même protocole Modbus-RTU (9600 bauds) que le vrai module : le firmware lit cette puce
// avec la bibliothèque PZEM004Tv30, exactement comme sur le compteur réel.
//
// Charge mesurée, seulement quand le relais du compteur donne le courant (broche RELAIS à 1) :
//   ampoule 100 W + télévision 150 W + fer à repasser 2000 W (selon leurs interrupteurs)
//   + « charge supplémentaire » réglée au curseur (0 à 20 A, sous la tension du réseau).
// Chaque appareil allumé ET alimenté éclaire sa LED (broches LED_*).
//
// Mesures réalistes : tension 220 V ± 1,5 V, facteur de puissance 1 (P = U·I), index d'énergie
// intégré au fil du temps simulé, au wattheure près.
// Curseur « Profil de consommation » (démonstration des alertes de crédit) : seul l'INDEX d'énergie
// est accéléré ; la puissance, le courant et la tension affichés restent ceux des appareils
// (P <= U·I reste vrai, le serveur l'exige).
//   0 = Réel   : temps réel, comme le vrai PZEM ;
//   1 = Lent   : 0,5 kWh par minute ;
//   2 = Démo   : 1 kWh par minute (par défaut) ;
//   3 = Rapide : 2 kWh par minute.
// Facteur = débit visé × 60 / P (kW), plafonné à ×600 : le débit ne dépend plus des appareils
// allumés ni du curseur 0–20 A (plus de chute brutale du solde). P = 0 : rien ne s'use.
// Garde-fou : au plus 0,25 kWh entre deux lectures du compteur (une mesure de 15 s en GSM).
#include "wokwi-api.h"

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define REGISTER_COUNT 10
#define TICK_MICROS 100000  // intégration de l'énergie toutes les 100 ms

static const float kApplianceWatts[3] = {100.0f, 150.0f, 2000.0f};  // ampoule, télévision, fer

typedef struct {
  uart_dev_t uart;
  pin_t relay;
  pin_t switches[3];
  pin_t leds[3];
  uint32_t extra_amps;  // attribut du curseur « Charge supplémentaire (A) »
  uint32_t profile;     // attribut du curseur « Profil de consommation » (0 à 3)
  uint8_t request[8];
  uint8_t length;
  uint64_t last_byte_nanos;
  uint64_t last_tick_nanos;
  double energy_wh;  // index d'énergie (Wh)
  double read_wh;    // index rendu à la dernière lecture (garde-fou de 0,25 kWh par mesure)
  float voltage;
  float current;
  float power;
} chip_state_t;

#define MAX_SPEEDUP 600.0
#define MAX_WH_PER_READ 250.0

// Débit visé par profil, en kWh par minute (0 = temps réel).
static const double kProfileKwhPerMinute[4] = {0.0, 0.5, 1.0, 2.0};

static int profile_index(chip_state_t* chip) {
  int index = (int)lroundf(attr_read_float(chip->profile));
  if (index < 0) index = 0;
  if (index > 3) index = 3;
  return index;
}

// Facteur d'accélération de l'index pour une puissance donnée (W).
static double speedup_for(int profile, double watts) {
  if (watts <= 0) return 0;  // rien ne consomme : l'index ne bouge pas
  double target = kProfileKwhPerMinute[profile];
  if (target <= 0) return 1.0;  // profil Réel
  double factor = target * 60.0 / (watts / 1000.0);
  if (factor > MAX_SPEEDUP) factor = MAX_SPEEDUP;
  if (factor < 1.0) factor = 1.0;
  return factor;
}

static uint16_t crc16(const uint8_t* data, int length) {
  uint16_t crc = 0xFFFF;  // CRC Modbus (polynôme 0xA001)
  for (int i = 0; i < length; ++i) {
    crc ^= data[i];
    for (int bit = 0; bit < 8; ++bit) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
  }
  return crc;
}

static void send_frame(chip_state_t* chip, uint8_t* frame, int length) {
  uint16_t crc = crc16(frame, length);
  frame[length] = crc & 0xFF;
  frame[length + 1] = crc >> 8;
  uart_write(chip->uart, frame, length + 2);
}

// Mesure instantanée : somme des appareils allumés, seulement si le relais est fermé.
static void measure(chip_state_t* chip) {
  double seconds = get_sim_nanos() / 1e9;
  chip->voltage = 220.0f + 1.5f * (float)sin(seconds / 7.0);
  bool powered = pin_read(chip->relay) == HIGH;
  float watts = 0;
  for (int i = 0; i < 3; ++i) {
    bool on = powered && pin_read(chip->switches[i]) == HIGH;
    pin_write(chip->leds[i], on ? HIGH : LOW);
    if (on) watts += kApplianceWatts[i];
  }
  if (powered) watts += attr_read_float(chip->extra_amps) * chip->voltage;
  chip->power = watts;
  chip->current = watts / chip->voltage;
}

static void on_tick(void* user_data) {
  chip_state_t* chip = (chip_state_t*)user_data;
  uint64_t now = get_sim_nanos();
  double hours = (now - chip->last_tick_nanos) / 3.6e12;
  chip->last_tick_nanos = now;
  int profile = profile_index(chip);
  chip->energy_wh += chip->power * hours * speedup_for(profile, chip->power);
  // Profils accélérés : jamais plus de 0,25 kWh entre deux lectures (une alerte à la fois).
  if (profile > 0 && chip->energy_wh > chip->read_wh + MAX_WH_PER_READ)
    chip->energy_wh = chip->read_wh + MAX_WH_PER_READ;
  measure(chip);
}

static void answer_measures(chip_state_t* chip, uint8_t address) {
  measure(chip);
  uint32_t voltage = (uint32_t)lroundf(chip->voltage * 10.0f);      // 0,1 V
  uint32_t current = (uint32_t)lroundf(chip->current * 1000.0f);    // 0,001 A
  uint32_t power = (uint32_t)lroundf(chip->power * 10.0f);          // 0,1 W
  uint32_t energy = (uint32_t)chip->energy_wh;                      // 1 Wh
  chip->read_wh = chip->energy_wh;
  // Le firmware vérifie P <= U·I : la puissance arrondie ne dépasse jamais le produit arrondi.
  uint64_t product_tenths = (uint64_t)voltage * current / 1000;     // (0,1 V × 0,001 A) -> 0,1 W
  if (power > product_tenths) power = (uint32_t)product_tenths;
  uint16_t registers[REGISTER_COUNT] = {
      (uint16_t)voltage,
      (uint16_t)(current & 0xFFFF), (uint16_t)(current >> 16),
      (uint16_t)(power & 0xFFFF), (uint16_t)(power >> 16),
      (uint16_t)(energy & 0xFFFF), (uint16_t)(energy >> 16),
      500,                                  // 50,0 Hz
      (uint16_t)(chip->power > 0 ? 100 : 0),  // facteur de puissance 1,00
      0,                                    // pas d'alarme de puissance
  };
  uint8_t frame[3 + 2 * REGISTER_COUNT + 2];
  frame[0] = address;
  frame[1] = 0x04;
  frame[2] = 2 * REGISTER_COUNT;
  for (int i = 0; i < REGISTER_COUNT; ++i) {
    frame[3 + 2 * i] = registers[i] >> 8;
    frame[4 + 2 * i] = registers[i] & 0xFF;
  }
  send_frame(chip, frame, 3 + 2 * REGISTER_COUNT);
}

static void handle_request(chip_state_t* chip) {
  uint8_t* request = chip->request;
  uint8_t function = request[1];
  if (function == 0x42 && chip->length == 4) {  // remise à zéro de l'index d'énergie
    if (crc16(request, 2) != (request[2] | request[3] << 8)) return;
    chip->energy_wh = 0;
    chip->read_wh = 0;
    uint8_t frame[4] = {request[0], 0x42};
    send_frame(chip, frame, 2);
  } else if (chip->length == 8) {
    if (crc16(request, 6) != (request[6] | request[7] << 8)) return;  // trame abîmée : pas de réponse
    if (function == 0x04) {
      answer_measures(chip, request[0]);
    } else if (function == 0x03 || function == 0x06) {  // réglages (adresse, alarme) : acceptés tels quels
      uint8_t frame[8];
      for (int i = 0; i < 6; ++i) frame[i] = request[i];
      if (function == 0x03) {  // lecture d'un registre de réglage : rend 0
        uint8_t answer[5] = {request[0], 0x03, 2, 0, 0};
        send_frame(chip, answer, 5);
        return;
      }
      send_frame(chip, frame, 6);
    }
  }
}

static void on_byte(void* user_data, uint8_t byte) {
  chip_state_t* chip = (chip_state_t*)user_data;
  uint64_t now = get_sim_nanos();
  // Modbus-RTU : un silence de plus de 3,5 caractères (≈ 4 ms à 9600 bauds) sépare les trames.
  if (now - chip->last_byte_nanos > 4000000ULL) chip->length = 0;
  chip->last_byte_nanos = now;
  if (chip->length < sizeof(chip->request)) chip->request[chip->length++] = byte;
  if ((chip->length == 4 && chip->request[1] == 0x42) || chip->length == 8) {
    handle_request(chip);
    chip->length = 0;
  }
}

void chip_init(void) {
  chip_state_t* chip = calloc(1, sizeof(chip_state_t));
  chip->relay = pin_init("RELAIS", INPUT_PULLDOWN);
  const char* switches[3] = {"INTER_LAMPE", "INTER_TV", "INTER_FER"};
  const char* leds[3] = {"LED_LAMPE", "LED_TV", "LED_FER"};
  for (int i = 0; i < 3; ++i) {
    chip->switches[i] = pin_init(switches[i], INPUT_PULLDOWN);
    chip->leds[i] = pin_init(leds[i], OUTPUT_LOW);
  }
  chip->extra_amps = attr_init_float("charge_a", 0.0f);
  chip->profile = attr_init_float("profil", 2.0f);  // Démo par défaut
  chip->last_tick_nanos = get_sim_nanos();
  const uart_config_t uart = {
      .tx = pin_init("TX", INPUT_PULLUP),
      .rx = pin_init("RX", INPUT),
      .baud_rate = 9600,
      .rx_data = on_byte,
      .user_data = chip,
  };
  chip->uart = uart_init(&uart);
  const timer_config_t timer = {
      .callback = on_tick,
      .user_data = chip,
  };
  timer_start(timer_init(&timer), TICK_MICROS, true);
  measure(chip);
  static const char* kProfileNames[4] = {"réel", "lent 0,5 kWh/min", "démo 1 kWh/min", "rapide 2 kWh/min"};
  printf("PZEM-004T simulé prêt (ampoule 100 W, télévision 150 W, fer 2000 W, curseur 0-20 A, "
         "profil %s)\n", kProfileNames[profile_index(chip)]);
}
