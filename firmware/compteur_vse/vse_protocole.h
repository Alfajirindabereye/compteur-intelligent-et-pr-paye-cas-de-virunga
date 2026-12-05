// Protocole compteur <-> serveur : le même que le simulateur Python (simulate_meter.py).
//
//   POST /api/iot/telemetry         une mesure (JSON), en-tête X-Virunga-Signature
//   POST /api/iot/telemetry/batch   {"meter_id": …, "records": [mesure, …]} après une coupure
//
// Signature : HMAC-SHA256, en hexadécimal, des OCTETS EXACTS du corps envoyé. Réponse : crédits
// à intégrer (une fois par identifiant), ordre de relais, accusés des codes saisis au clavier
// et heure du serveur (recalage de l'horloge). Contrat détaillé : firmware/PROTOCOLE.md.
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "vse_journal.h"

namespace vse {

const char kFirmwareVersion[] = "esp32-1.0.0";
const int kMaxReplyCredits = 10;
const int kMaxReplyAcks = 20;

// Heure UTC <-> texte ISO 8601 (« 2026-12-05T14:03:07.250+00:00 »), sans dépendre du système.
const size_t kTimestampSize = 48;  // « 2026-12-05T14:00:00.000+00:00 » (29) avec marge
void format_timestamp(int64_t epoch_ms, char out[kTimestampSize]);
bool parse_timestamp(const char* text, int64_t* epoch_ms);
void format_uuid(const uint8_t id[16], char out[37]);

struct Uplink {
  const char* meter_id;
  const MeterState* state;  // accusés à joindre (crédits, commandes, codes du clavier)
};

// Corps JSON d'une mesure seule. Rend la longueur écrite, 0 si `capacity` est insuffisante.
size_t build_single(const Uplink& uplink, const Reading& reading, char* out, size_t capacity);
// Corps JSON d'un lot (accusés joints à la mesure la plus récente seulement).
size_t build_batch(const Uplink& uplink, const Reading* readings, int count, char* out, size_t capacity);

// Signature hexadécimale (65 caractères avec le zéro final) du corps `body`.
void sign(const char* key, const char* body, size_t length, char out[65]);

struct ReplyCredit {
  uint32_t id;
  double energy_kwh;
  uint32_t token_sequence;  // 0 : aucun code de 20 chiffres équivalent
};

struct Reply {
  bool parsed;
  bool accepted;
  bool has_server_time;
  int64_t server_time_ms;
  bool clock_rejected;  // refus « trop ancien » / « dans le futur » : horloge à recaler
  ReplyCredit credits[kMaxReplyCredits];
  int credit_count;
  bool credits_listed;  // la réponse contenait la liste « credits » (même vide)
  bool has_relay_command;
  bool relay_on;
  char command_id[kCommandIdLength + 1];
  bool command_from_subscriber;  // commande de l'abonné (à accuser), pas la règle de solde
  bool isolation;                // coupure voulue par l'abonné : seul le serveur la lèvera
  uint32_t keypad_acks[kMaxReplyAcks];
  int keypad_ack_count;
  int stored, duplicate, rejected;  // lot : résultat par mesure
};

bool parse_reply(const char* body, size_t length, Reply* reply);

}  // namespace vse
