// Codes de recharge de 20 chiffres, vérifiés par le compteur SEUL, sans réseau.
//
// Portage exact de backend/energy/keypad_token.py (même principe que la norme STS) :
//
//   séquence (18 bits) | énergie en Wh (21 bits) | code d'authentification (25 bits)
//
// bloc de 64 bits chiffré par un réseau de Feistel à 4 tours (HMAC-SHA256 comme fonction de
// tour), écrit en décimal sur 20 chiffres. La clé est propre au compteur : un code fait pour
// un autre compteur est refusé.
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace vse {

const int kCodeDigits = 20;
const uint32_t kMaxSequence = (1u << 18) - 1;  // 262 143
const uint32_t kMaxEnergyWh = (1u << 21) - 1;  // 2 097,151 kWh

enum class CodeStatus {
  kOk,
  kWrongLength,    // pas exactement 20 chiffres
  kInvalid,        // falsifié, mal tapé ou destiné à un autre compteur
};

struct DecodedCode {
  uint32_t sequence;
  uint32_t energy_wh;
};

// `text` : chiffres, espaces et tirets tolérés. `key` : 32 octets (VSE_KEYPAD_KEY).
CodeStatus decode_code(const uint8_t key[32], const char* text, DecodedCode* out);

// Fabrique un code (tests et outils seulement : le compteur ne fait que vérifier).
// `out` : 21 caractères au moins. Faux si séquence ou énergie hors limites.
bool encode_code(const uint8_t key[32], uint32_t sequence, uint32_t energy_wh, char* out);

// Anti-rejeu local : séquences déjà créditées (au clavier ou par le réseau).
//
// Fenêtre glissante de 1024 séquences au-dessus de `base` : un code plus ancien que la fenêtre
// est refusé comme « déjà utilisé ou trop ancien » (même règle que les compteurs STS). Tient
// dans 132 octets, gardés en mémoire non volatile avec l'état du compteur.
class SequenceLedger {
 public:
  static const uint32_t kWindow = 1024;

  SequenceLedger();
  bool is_used(uint32_t sequence) const;
  void mark_used(uint32_t sequence);
  uint32_t base() const { return base_; }

 private:
  bool bit_at(uint32_t offset) const;
  void set_bit(uint32_t offset, bool value);
  uint32_t base_;                  // séquences <= base : toutes considérées comme utilisées
  uint8_t bits_[kWindow / 8];      // séquence base + 1 + i utilisée si bit i
};

}  // namespace vse
