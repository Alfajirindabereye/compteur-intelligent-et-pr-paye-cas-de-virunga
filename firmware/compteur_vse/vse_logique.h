// Règles du compteur, indépendantes du matériel (testées sur PC) :
//
// - le compteur est l'AUTORITÉ de son solde local : la consommation mesurée le débite, il coupe
//   seul le courant à 0 kWh, même sans réseau ;
// - un code de 20 chiffres valide crédite le solde tout de suite, hors réseau, une seule fois ;
// - un crédit envoyé par le serveur est intégré une seule fois par identifiant, puis accusé ;
// - un crédit et un code de 20 chiffres qui portent la même séquence ne sont jamais comptés
//   deux fois (code de secours d'un paiement en ligne) ;
// - rétablissement local après un crédit seulement si la coupure venait du solde épuisé ; un
//   isolement demandé par l'abonné n'est levé que par le serveur.
#pragma once
#include <stdint.h>

#include "vse_journal.h"
#include "vse_protocole.h"

namespace vse {

const uint16_t kMaxKeypadFailures = 5;              // puis clavier bloqué
const uint32_t kKeypadLockMs = 15UL * 60UL * 1000UL;  // 15 minutes, comme le serveur

enum class KeypadOutcome {
  kCredited,
  kWrongLength,   // pas 20 chiffres : simple faute de saisie, non comptée
  kInvalid,       // code faux : compté (blocage après 5)
  kAlreadyUsed,   // déjà crédité, au clavier ou par le réseau
  kLocked,        // trop de codes faux
  kFull,          // trop de codes en attente d'accusé du serveur (réseau absent longtemps)
};

struct KeypadResult {
  KeypadOutcome outcome;
  uint32_t sequence;
  double energy_kwh;
  int remaining_attempts;
};

KeypadResult enter_code(MeterState* state, const uint8_t key[32], const char* digits);

// Énergie consommée depuis la mesure précédente. Vrai si le relais vient d'être coupé.
bool consume(MeterState* state, double delta_kwh);

struct ReplyEffects {
  double credited_kwh;    // ajouté au solde par cette réponse
  int ignored_credits;    // déjà reçus par un code de 20 chiffres : accusés sans être ajoutés
  bool relay_changed;
  int keypad_confirmed;   // codes du clavier dont le serveur accuse réception
};

ReplyEffects apply_reply(MeterState* state, const Reply& reply);

}  // namespace vse
