// Store & forward : vide la file des mesures vers le serveur (portage de Forwarder, Python).
//
// - Une mesure récente seule part sur /api/iot/telemetry ; un arriéré part par lots sur
//   /api/iot/telemetry/batch, dans l'ordre chronologique, avec l'heure d'origine des mesures.
// - Lots courts (kBatchGsm mesures, ≈ 10 Ko) : une requête GSM 2G lente ou coupée ne perd que
//   ce lot, qui sera renvoyé (le serveur reconnaît les doublons par message_id).
// - Erreur réseau, 5xx, 401/403/404/408/429 : rien n'est effacé, nouvel essai plus tard
//   (attente doublée à chaque échec, plafonnée à 5 min, avec gigue).
// - 400 « trop ancien / dans le futur » : horloge recalée sur server_time, mesures en attente
//   ré-horodatées puis renvoyées. Autre 400 ou 409 (déjà reçue) : la mesure est écartée.
#pragma once
#include <stddef.h>
#include <stdint.h>

#include "vse_journal.h"
#include "vse_protocole.h"

namespace vse {

const int kBatchGsm = 25;                       // ≈ 10 Ko de JSON par requête
const uint32_t kBackoffMaxMs = 300000;           // 5 min
const int64_t kLiveWindowMs = 8LL * 60 * 1000;  // au-delà, la mesure passe par un lot

// Horloge du compteur : millisecondes depuis le démarrage + décalage appris du serveur.
class Clock {
 public:
  Clock() : offset_ms_(0), known_(false) {}
  int64_t now_ms(uint64_t uptime_ms) const { return (int64_t)uptime_ms + offset_ms_; }
  bool known() const { return known_; }
  // Heure sûre (réseau mobile, NTP) ou heure du serveur. Rend le décalage appliqué (ms).
  int64_t set(int64_t true_ms, uint64_t uptime_ms);

 private:
  int64_t offset_ms_;
  bool known_;
};

struct HttpResult {
  int status;          // 0 : pas de réponse (réseau, délai, TLS)
  const char* body;    // corps de la réponse (zéro final), valable jusqu'à l'appel suivant
  size_t length;
};

class Transport {
 public:
  virtual ~Transport() {}
  virtual HttpResult post(const char* path, const char* body, size_t length, const char* signature) = 0;
};

class ReplySink {
 public:
  virtual ~ReplySink() {}
  virtual void on_reply(const Reply& reply) = 0;  // crédits, relais, accusés
};

struct FlushReport {
  bool ok;              // file vidée (ou plus rien à envoyer)
  int sent;             // mesures confirmées
  int discarded;        // mesures écartées par le serveur (invalides ou déjà reçues)
  int last_status;      // dernier statut HTTP (0 : réseau)
  int64_t clock_shift;  // recalage d'horloge appliqué (ms)
};

class Forwarder {
 public:
  Forwarder(Journal* journal, Clock* clock, const char* meter_id, const char* hmac_key, char* buffer,
            size_t buffer_size, int batch_size = kBatchGsm);
  bool ready(uint64_t uptime_ms) const { return uptime_ms >= next_attempt_ms_; }
  uint32_t failures() const { return failures_; }
  FlushReport flush(Transport* transport, ReplySink* sink, const MeterState* state, uint64_t uptime_ms,
                    uint32_t random_value);

 private:
  int64_t resync(const Reply& reply, uint64_t uptime_ms);
  void failed(uint64_t uptime_ms, uint32_t random_value);
  Journal* journal_;
  Clock* clock_;
  const char* meter_id_;
  const char* hmac_key_;
  char* buffer_;
  size_t buffer_size_;
  int batch_size_;
  uint32_t failures_;
  uint64_t next_attempt_ms_;
  uint32_t base_delay_ms_;

 public:
  void set_base_delay(uint32_t milliseconds) { base_delay_ms_ = milliseconds; }
};

bool should_retry(int status);

}  // namespace vse
