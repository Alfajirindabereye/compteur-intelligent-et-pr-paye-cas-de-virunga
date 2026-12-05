#include "vse_envoi.h"

#include <string.h>

namespace vse {

namespace {

const char kSinglePath[] = "/api/iot/telemetry";
const char kBatchPath[] = "/api/iot/telemetry/batch";

}  // namespace

int64_t Clock::set(int64_t true_ms, uint64_t uptime_ms) {
  int64_t delta = true_ms - now_ms(uptime_ms);
  if (known_ && delta > -2000 && delta < 2000) return 0;  // écart négligeable (temps de transmission)
  offset_ms_ += delta;
  known_ = true;
  return delta;
}

bool should_retry(int status) {
  // 5xx, 408, 429 : passagers. 401/403/404 : configuration (clé, compteur inconnu) — les
  // mesures sont gardées, elles seront acceptées une fois la configuration corrigée.
  return status == 0 || status >= 500 || status == 401 || status == 403 || status == 404 || status == 408 ||
         status == 429;
}

Forwarder::Forwarder(Journal* journal, Clock* clock, const char* meter_id, const char* hmac_key, char* buffer,
                     size_t buffer_size, int batch_size)
    : journal_(journal),
      clock_(clock),
      meter_id_(meter_id),
      hmac_key_(hmac_key),
      buffer_(buffer),
      buffer_size_(buffer_size),
      batch_size_(batch_size > 0 ? batch_size : 1),
      failures_(0),
      next_attempt_ms_(0),
      base_delay_ms_(5000) {}

int64_t Forwarder::resync(const Reply& reply, uint64_t uptime_ms) {
  if (!reply.has_server_time) return 0;
  bool was_known = clock_->known();
  int64_t delta = clock_->set(reply.server_time_ms, uptime_ms);
  // Premières mesures prises avant de connaître l'heure : remises à la bonne date.
  if (!was_known && delta != 0) journal_->shift_time(delta, true);
  return delta;
}

void Forwarder::failed(uint64_t uptime_ms, uint32_t random_value) {
  ++failures_;
  uint64_t delay = base_delay_ms_;
  for (uint32_t i = 1; i < failures_ && delay < kBackoffMaxMs; ++i) delay *= 2;
  if (delay > kBackoffMaxMs) delay = kBackoffMaxMs;
  // Gigue ±20 % : des centaines de compteurs ne reviennent pas tous à la même seconde.
  delay = delay * (80 + random_value % 41) / 100;
  next_attempt_ms_ = uptime_ms + delay;
}

FlushReport Forwarder::flush(Transport* transport, ReplySink* sink, const MeterState* state, uint64_t uptime_ms,
                             uint32_t random_value) {
  FlushReport report = {false, 0, 0, 0, 0};
  Uplink uplink = {meter_id_, state};
  bool restamped = false;
  static Reading chunk[kBatchGsm];
  while (journal_->size() > 0) {
    char signature[65];
    Reading first;
    if (!journal_->peek(0, &first)) break;
    int64_t now = clock_->now_ms(uptime_ms);
    // Heure inconnue (démarrage) et mesure prise depuis : envoyée seule, son refus « trop ancien »
    // apporte l'heure du serveur, puis elle repart avec la bonne date.
    bool unknown_time = !clock_->known() && (first.flags & kFlagProvisional);
    bool live = unknown_time || (journal_->size() == 1 && now - first.timestamp_ms <= kLiveWindowMs);
    if (live) {
      size_t length = build_single(uplink, first, buffer_, buffer_size_);
      if (length == 0) {  // ne devrait pas arriver : mesure écartée plutôt que de bloquer la file
        journal_->drop(1);
        ++report.discarded;
        continue;
      }
      sign(hmac_key_, buffer_, length, signature);
      HttpResult result = transport->post(kSinglePath, buffer_, length, signature);
      report.last_status = result.status;
      Reply reply;
      bool parsed = result.status && parse_reply(result.body, result.length, &reply);
      if (result.status == 202 && parsed) {
        journal_->drop(1);
        ++report.sent;
        report.clock_shift += resync(reply, uptime_ms);
        sink->on_reply(reply);
        continue;
      }
      if (result.status == 400 && parsed && reply.clock_rejected && reply.has_server_time && !restamped) {
        // Horloge dérivée : recalage, ré-horodatage, nouvel essai. Au démarrage (heure encore
        // inconnue), seules les mesures prises depuis sont décalées : celles d'avant la coupure
        // de courant portent déjà la bonne heure.
        bool was_known = clock_->known();
        int64_t delta = clock_->set(reply.server_time_ms, uptime_ms);
        journal_->shift_time(delta, !was_known);
        report.clock_shift += delta;
        restamped = true;
        continue;
      }
      if (result.status == 400 || result.status == 409) {  // invalide, ou déjà reçue (réponse perdue)
        journal_->drop(1);
        ++report.discarded;
        continue;
      }
      failed(uptime_ms, random_value);
      return report;
    }
    int count = 0;
    while (count < batch_size_ && count < kBatchGsm && journal_->peek(count, &chunk[count])) {
      // Heure inconnue : le lot s'arrête avant les mesures pas encore datées.
      if (!clock_->known() && (chunk[count].flags & kFlagProvisional)) break;
      ++count;
    }
    size_t length = build_batch(uplink, chunk, count, buffer_, buffer_size_);
    while (length == 0 && count > 1) {  // tampon trop petit : lot plus court
      count /= 2;
      length = build_batch(uplink, chunk, count, buffer_, buffer_size_);
    }
    if (length == 0) {
      journal_->drop(1);
      ++report.discarded;
      continue;
    }
    sign(hmac_key_, buffer_, length, signature);
    HttpResult result = transport->post(kBatchPath, buffer_, length, signature);
    report.last_status = result.status;
    Reply reply;
    bool parsed = result.status && parse_reply(result.body, result.length, &reply);
    if (result.status == 202 && parsed) {
      journal_->drop((uint32_t)count);
      report.sent += reply.stored + reply.duplicate;
      report.discarded += reply.rejected;
      report.clock_shift += resync(reply, uptime_ms);
      sink->on_reply(reply);
      continue;
    }
    if (result.status == 400) {  // lot mal formé : inutile de le renvoyer tel quel
      journal_->drop((uint32_t)count);
      report.discarded += count;
      continue;
    }
    failed(uptime_ms, random_value);
    return report;
  }
  failures_ = 0;
  next_attempt_ms_ = 0;
  report.ok = true;
  return report;
}

}  // namespace vse
