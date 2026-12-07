// Mémoire non volatile du compteur : file des mesures (store & forward) et état local.
//
// Portage de backend/energy/device_storage.py (FlashQueue, DeviceState), en binaire compact :
// une mesure = 64 octets (contre ≈ 330 en JSON), soit ≈ 20 000 mesures dans 1,3 Mo de flash.
//
// - Écriture AVANT envoi : une coupure de courant pendant l'envoi ne perd aucune mesure.
// - Effacement par pointeur de lecture (fichier compacté de temps en temps : usure de la flash).
// - Capacité bornée : au-delà, les plus anciennes sont abandonnées et comptées.
// - Chaque enregistrement porte une somme de contrôle CRC-32 : une écriture interrompue par une
//   coupure de courant est détectée et écartée au redémarrage, jamais lue à moitié.
// - État écrit dans un fichier temporaire puis renommé : jamais de version à moitié écrite.
//
// Fonctions C standard (fopen…) : LittleFS sur l'ESP32 (chemin /littlefs/…), disque sur PC.
// Secours sans système de fichiers (partition absente, flash en défaut) : file en mémoire RAM
// (use_memory), mêmes fonctions ; les mesures sont envoyées normalement mais perdues si le
// courant est coupé avant leur envoi.
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "vse_clavier_code.h"

namespace vse {

const uint8_t kFlagTamper = 0x01;       // capot du boîtier ouvert pendant la mesure
const uint8_t kFlagProvisional = 0x02;  // horodatée avant que l'horloge soit connue

struct Reading {
  uint8_t message_id[16];  // UUID v4 : identifiant unique, gardé tel quel à chaque renvoi
  int64_t timestamp_ms;    // heure UTC du compteur (ms depuis 1970)
  float voltage_v;
  float current_a;
  float power_w;
  float reserved_float;
  double energy_kwh;       // énergie cumulée (index du compteur)
  double balance_kwh;      // solde local après cette mesure
  uint8_t relay_on;
  uint8_t signal_percent;
  uint8_t flags;
  uint8_t reserved[1];
};

uint32_t crc32(const void* data, size_t length, uint32_t crc = 0);

class Journal {
 public:
  Journal(const char* path, uint32_t capacity);
  ~Journal();
  Journal(const Journal&) = delete;
  Journal& operator=(const Journal&) = delete;
  bool open();
  // Bascule la file en mémoire RAM (`capacity` mesures, les plus anciennes abandonnées au-delà).
  bool use_memory(uint32_t capacity);
  bool in_memory() const { return memory_ != nullptr; }
  bool append(const Reading& reading);
  uint32_t size() const { return count_; }
  uint32_t dropped() const { return dropped_; }
  bool peek(uint32_t index, Reading* out) const;  // 0 = la plus ancienne en attente
  bool drop(uint32_t count);                      // mesures confirmées par le serveur
  // Décale l'heure des mesures en attente (horloge recalée). `only_provisional` : seulement
  // celles prises avant que l'horloge soit connue (drapeau kFlagProvisional, alors effacé).
  bool shift_time(int64_t delta_ms, bool only_provisional = false);

 private:
  struct Slot {
    Reading reading;
    uint32_t crc;
  };
  bool rewrite(int64_t delta_ms, bool shift, bool only_provisional);
  bool save_head() const;
  char path_[64];
  char pointer_path_[72];
  uint32_t capacity_;
  uint32_t head_;    // enregistrements du fichier déjà confirmés ou abandonnés
  uint32_t count_;   // enregistrements en attente
  uint32_t dropped_;
  Reading* memory_ = nullptr;  // file en RAM (secours), sinon nullptr
  uint32_t memory_start_ = 0;
};

const int kMaxCredits = 50;        // = max_length de credit_acks côté serveur
const int kMaxPendingKeypad = 20;  // = max_length de keypad_tokens
const int kMaxCommands = 5;
const int kCommandIdLength = 40;

enum CutReason : uint8_t {
  kCutNone = 0,
  kCutCredit = 1,   // solde épuisé : rétabli dès qu'un crédit arrive (clavier ou réseau)
  kCutRemote = 2,   // ordre du serveur (isolement demandé par l'abonné) : rétabli par le serveur
};

struct MeterState {
  MeterState();
  double balance_kwh;
  double energy_kwh;
  bool relay_on;
  uint8_t cut_reason;
  SequenceLedger ledger;  // codes déjà crédités (clavier ou réseau)
  // Crédits du serveur intégrés au solde et pas encore confirmés (accusés dans credit_acks).
  uint32_t applied_credits[kMaxCredits];
  uint16_t applied_credit_count;
  // Codes saisis au clavier, répétés dans keypad_tokens jusqu'à l'accusé du serveur.
  uint32_t pending_keypad[kMaxPendingKeypad];
  uint16_t pending_keypad_count;
  // Commandes de relais exécutées, accusées dans command_acks (les 5 dernières suffisent).
  char executed_commands[kMaxCommands][kCommandIdLength + 1];
  uint16_t executed_command_count;
  uint16_t keypad_failures;  // codes faux consécutifs (clavier bloqué après 5)
};

bool load_state(const char* path, MeterState* state);
bool save_state(const char* path, const MeterState& state);

bool contains(const uint32_t* values, uint16_t count, uint32_t value);
bool add_unique(uint32_t* values, uint16_t* count, uint16_t capacity, uint32_t value);
void remove_value(uint32_t* values, uint16_t* count, uint32_t value);
void remember_command(MeterState* state, const char* command_id);

}  // namespace vse
