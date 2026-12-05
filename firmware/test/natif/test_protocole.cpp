// Tests natifs (sur PC) du protocole, des règles du compteur et du store & forward.
//
// Écrit aussi les trames de référence (test/natif/trames/) : corps JSON EXACTS produits par le
// firmware et leur signature. Le serveur les rejoue dans backend/energy/tests_firmware.py : la
// preuve, octet pour octet, que ce que signe l'ESP32 est accepté par Django.
//
//   python test/natif/lancer.py
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <string>
#include <vector>

#include "vecteurs.h"
#include "vse_envoi.h"
#include "vse_logique.h"
#include "vse_protocole.h"

static int failures = 0;
static int checks = 0;

#define CHECK(condition)                                                     \
  do {                                                                       \
    ++checks;                                                                \
    if (!(condition)) {                                                      \
      ++failures;                                                            \
      fprintf(stderr, "ÉCHEC %s:%d : %s\n", __FILE__, __LINE__, #condition); \
    }                                                                        \
  } while (0)

static const char kMeter[] = "VSE-TEST-001";
static const char kHmacKey[] = "cle-iot-de-test-du-firmware-0123456789";
static const int64_t kNoon = 1796472000000LL;  // 2026-12-05T12:00:00Z

static vse::Reading make_reading(uint8_t number, int64_t when_ms, double balance, bool relay) {
  vse::Reading reading = {};
  for (int i = 0; i < 16; ++i) reading.message_id[i] = (uint8_t)(number * 16 + i);
  reading.message_id[6] = (reading.message_id[6] & 0x0f) | 0x40;
  reading.message_id[8] = (reading.message_id[8] & 0x3f) | 0x80;
  reading.timestamp_ms = when_ms;
  reading.voltage_v = 221.4f;
  reading.current_a = relay ? 2.25f : 0.0f;
  reading.power_w = relay ? 480.0f : 0.0f;
  reading.energy_kwh = 1043.25 + number * 0.002;
  reading.balance_kwh = balance;
  reading.relay_on = relay;
  reading.signal_percent = 64;
  return reading;
}

static void test_timestamps() {
  char text[vse::kTimestampSize];
  vse::format_timestamp(kNoon + 250, text);
  CHECK(strcmp(text, "2026-12-05T12:00:00.250+00:00") == 0);
  int64_t value = 0;
  CHECK(vse::parse_timestamp(text, &value) && value == kNoon + 250);
  // Forme du serveur Django (microsecondes, fuseau) et forme « Z ».
  CHECK(vse::parse_timestamp("2026-12-05T14:00:00.123456+02:00", &value) && value == kNoon + 123);
  CHECK(vse::parse_timestamp("2026-12-05T12:00:00Z", &value) && value == kNoon);
  CHECK(vse::parse_timestamp("2026-12-05T11:30:00-00:30", &value) && value == kNoon);
  CHECK(!vse::parse_timestamp("2026-12-05T12:00:00", &value));  // sans fuseau : refusée
  CHECK(!vse::parse_timestamp("05/12/2026", &value));
  vse::format_timestamp(951782400000LL, text);  // 29 février 2000
  CHECK(strncmp(text, "2000-02-29T00:00:00", 19) == 0);
  uint8_t id[16];
  for (int i = 0; i < 16; ++i) id[i] = (uint8_t)i;
  char uuid[37];
  vse::format_uuid(id, uuid);
  CHECK(strcmp(uuid, "00010203-0405-0607-0809-0a0b0c0d0e0f") == 0);
}

static bool write_file(const std::string& path, const char* data, size_t length) {
  FILE* file = fopen(path.c_str(), "wb");
  if (!file) return false;
  bool ok = fwrite(data, 1, length, file) == length;
  return fclose(file) == 0 && ok;
}

static void test_frames(const char* frames_dir) {
  vse::MeterState state;
  vse::add_unique(state.applied_credits, &state.applied_credit_count, vse::kMaxCredits, 7);
  vse::add_unique(state.pending_keypad, &state.pending_keypad_count, vse::kMaxPendingKeypad, 42);
  vse::Uplink uplink = {kMeter, &state};
  char body[8192];
  char signature[65];

  vse::Reading live = make_reading(1, kNoon, 12.5, true);
  live.flags |= vse::kFlagTamper;
  size_t length = vse::build_single(uplink, live, body, sizeof(body));
  CHECK(length > 0 && length == strlen(body));
  CHECK(strstr(body, "\"message_id\":\"10111213-1415-4617-9819-1a1b1c1d1e1f\"") != nullptr);
  CHECK(strstr(body, "\"device_timestamp\":\"2026-12-05T12:00:00.000+00:00\"") != nullptr);
  CHECK(strstr(body, "\"credit_acks\":[7]") && strstr(body, "\"keypad_tokens\":[42]") && strstr(body, "\"tamper\":true"));
  CHECK(strstr(body, "\"relay_status\":true") && strstr(body, "\"balance_kwh\":12.5"));
  CHECK(vse::build_single(uplink, live, body, 64) == 0);  // tampon trop petit : rien de tronqué
  length = vse::build_single(uplink, live, body, sizeof(body));
  vse::sign(kHmacKey, body, length, signature);
  CHECK(strlen(signature) == 64);
  if (frames_dir) {
    std::string base = std::string(frames_dir) + "/";
    CHECK(write_file(base + "mesure.json", body, length));
    CHECK(write_file(base + "mesure.sig", signature, 64));
  }

  // Lot après une coupure réseau : 3 mesures d'il y a une heure, accusés sur la dernière seulement.
  vse::Reading backlog[3];
  for (int i = 0; i < 3; ++i) backlog[i] = make_reading((uint8_t)(2 + i), kNoon - 3600000 + i * 15000, 13.0 - i * 0.01, true);
  length = vse::build_batch(uplink, backlog, 3, body, sizeof(body));
  CHECK(length > 0);
  CHECK(strncmp(body, "{\"meter_id\":\"VSE-TEST-001\",\"records\":[", 38) == 0);
  const char* first_ack = strstr(body, "credit_acks");
  CHECK(first_ack != nullptr && strstr(first_ack + 1, "credit_acks") == nullptr);  // une seule fois
  CHECK(first_ack > strstr(body, "\"device_timestamp\":\"2026-12-05T11:00:30"));      // sur la dernière
  vse::sign(kHmacKey, body, length, signature);
  if (frames_dir) {
    std::string base = std::string(frames_dir) + "/";
    CHECK(write_file(base + "lot.json", body, length));
    CHECK(write_file(base + "lot.sig", signature, 64));
  }
  // Un lot de 25 mesures (taille GSM) tient dans le tampon d'envoi du compteur (12 Ko).
  vse::Reading full[vse::kBatchGsm];
  for (int i = 0; i < vse::kBatchGsm; ++i) full[i] = make_reading((uint8_t)i, kNoon - 600000 + i * 15000, 10.0, true);
  static char big[12288];
  length = vse::build_batch(uplink, full, vse::kBatchGsm, big, sizeof(big));
  CHECK(length > 0 && length < sizeof(big));
  printf("  lot GSM de %d mesures : %u octets\n", vse::kBatchGsm, (unsigned)length);
}

static void test_reply_parsing() {
  // Réponse réelle du serveur (ingestion.device_reply), microsecondes et fuseau compris.
  const char* text =
      "{\"accepted\":true,\"server_time\":\"2026-12-05T12:00:01.500000+00:00\",\"alerts\":[],"
      "\"credits\":[{\"id\":12,\"energy_kwh\":5.0},{\"id\":13,\"energy_kwh\":2.5,\"token_sequence\":42}],"
      "\"relay_command\":{\"command_id\":\"6f1c2e8a-0d5b-4c41-9a51-3d2b7e9f0a11\",\"desired_state\":\"OFF\","
      "\"reason\":\"Coupure demandée\"},\"keypad_acks\":[42,43]}";
  vse::Reply reply;
  CHECK(vse::parse_reply(text, strlen(text), &reply));
  CHECK(reply.accepted && reply.has_server_time && reply.server_time_ms == kNoon + 1500);
  CHECK(reply.credits_listed && reply.credit_count == 2);
  CHECK(reply.credits[0].id == 12 && reply.credits[0].energy_kwh == 5.0 && reply.credits[0].token_sequence == 0);
  CHECK(reply.credits[1].token_sequence == 42);
  CHECK(reply.has_relay_command && !reply.relay_on && reply.command_from_subscriber && reply.isolation);
  CHECK(strcmp(reply.command_id, "6f1c2e8a-0d5b-4c41-9a51-3d2b7e9f0a11") == 0);
  CHECK(reply.keypad_ack_count == 2 && reply.keypad_acks[1] == 43);

  const char* rule = "{\"accepted\":true,\"credits\":[],\"relay_command\":{\"command_id\":\"auto-17\","
                     "\"desired_state\":\"OFF\",\"reason\":\"isolement_abonne\"}}";
  CHECK(vse::parse_reply(rule, strlen(rule), &reply));
  CHECK(!reply.command_from_subscriber && reply.isolation && reply.credits_listed && reply.credit_count == 0);

  // Réponse réelle du serveur à une mesure mal datée (vérifiée par tests_firmware.py).
  const char* refused = "{\"accepted\":false,\"errors\":{\"non_field_errors\":[\"Message trop ancien "
                        "(plus de 10 minutes).\"]},\"server_time\":\"2026-12-05T12:00:00+00:00\"}";
  CHECK(vse::parse_reply(refused, strlen(refused), &reply));
  CHECK(!reply.accepted && reply.clock_rejected && !reply.credits_listed);

  const char* batch = "{\"accepted\":true,\"stored\":3,\"duplicate\":1,\"rejected\":1,\"credits\":[]}";
  CHECK(vse::parse_reply(batch, strlen(batch), &reply) && reply.stored == 3 && reply.duplicate == 1 && reply.rejected == 1);
  CHECK(!vse::parse_reply("<html>502</html>", 16, &reply));
}

static void test_keypad_rules() {
  vse::MeterState state;
  state.relay_on = false;
  state.cut_reason = vse::kCutCredit;
  // Code valide : crédité tout de suite, courant rétabli (coupure due au solde).
  vse::KeypadResult result = vse::enter_code(&state, KEY, CODES[2].code);
  CHECK(result.outcome == vse::KeypadOutcome::kCredited && result.sequence == 42);
  CHECK(state.balance_kwh > 12.344 && state.balance_kwh < 12.346 && state.relay_on);
  CHECK(state.pending_keypad_count == 1 && state.pending_keypad[0] == 42);
  // Le même code une seconde fois : refusé, solde inchangé.
  CHECK(vse::enter_code(&state, KEY, CODES[2].code).outcome == vse::KeypadOutcome::kAlreadyUsed);
  CHECK(state.balance_kwh < 12.346);
  // Faute de frappe (longueur) : pas comptée comme un essai faux.
  CHECK(vse::enter_code(&state, KEY, "123").outcome == vse::KeypadOutcome::kWrongLength);
  CHECK(state.keypad_failures == 0);
  // Code d'un autre compteur : faux ; 5 codes faux bloquent le clavier.
  for (int i = 0; i < 4; ++i) CHECK(vse::enter_code(&state, KEY, CODE_OTHER_METER).outcome == vse::KeypadOutcome::kInvalid);
  CHECK(vse::enter_code(&state, KEY, CODE_OTHER_METER).outcome == vse::KeypadOutcome::kLocked);
  CHECK(vse::enter_code(&state, KEY, CODES[5].code).outcome == vse::KeypadOutcome::kLocked);  // même un bon code
  state.keypad_failures = 0;  // fin du blocage (15 min, gérée par compteur_vse.ino)
  CHECK(vse::enter_code(&state, KEY, CODES[5].code).outcome == vse::KeypadOutcome::kCredited);

  // Isolement demandé par l'abonné : un code crédite, mais ne rétablit pas le courant.
  vse::MeterState isolated;
  isolated.balance_kwh = 3;
  isolated.relay_on = false;
  isolated.cut_reason = vse::kCutRemote;
  CHECK(vse::enter_code(&isolated, KEY, CODES[3].code).outcome == vse::KeypadOutcome::kCredited);
  CHECK(!isolated.relay_on && isolated.balance_kwh > 3.249);
}

static void test_consumption() {
  vse::MeterState state;
  state.balance_kwh = 0.010;
  state.relay_on = true;
  CHECK(!vse::consume(&state, 0.004));
  CHECK(state.balance_kwh > 0.0059 && state.balance_kwh < 0.0061 && state.relay_on);
  CHECK(vse::consume(&state, 0.008));  // solde épuisé : coupure locale, même sans réseau
  CHECK(state.balance_kwh == 0 && !state.relay_on && state.cut_reason == vse::kCutCredit);
  CHECK(!vse::consume(&state, 0.001));  // déjà coupé : pas de nouvel événement, solde jamais négatif
  CHECK(state.balance_kwh == 0);
  CHECK(state.energy_kwh > 0.0129 && state.energy_kwh < 0.0131);
}

static vse::Reply reply_from(const char* text) {
  vse::Reply reply;
  vse::parse_reply(text, strlen(text), &reply);
  return reply;
}

static void test_server_replies() {
  vse::MeterState state;
  state.relay_on = false;
  state.cut_reason = vse::kCutCredit;
  // Recharge en ligne : intégrée, courant rétabli.
  vse::ReplyEffects effects = vse::apply_reply(&state, reply_from("{\"credits\":[{\"id\":5,\"energy_kwh\":10.0}]}"));
  CHECK(effects.credited_kwh == 10.0 && state.balance_kwh == 10.0 && state.relay_on && effects.relay_changed);
  CHECK(state.applied_credit_count == 1 && state.applied_credits[0] == 5);
  // Le serveur la propose encore (accusé pas encore reçu) : jamais ajoutée deux fois.
  effects = vse::apply_reply(&state, reply_from("{\"credits\":[{\"id\":5,\"energy_kwh\":10.0}]}"));
  CHECK(effects.credited_kwh == 0 && state.balance_kwh == 10.0);
  // Plus proposée : accusé confirmé, l'identifiant n'est plus renvoyé.
  vse::apply_reply(&state, reply_from("{\"credits\":[]}"));
  CHECK(state.applied_credit_count == 0);

  // Code de secours déjà tapé au clavier, puis le même paiement arrive par le réseau.
  CHECK(vse::enter_code(&state, KEY, CODES[2].code).outcome == vse::KeypadOutcome::kCredited);
  double after_keypad = state.balance_kwh;
  effects = vse::apply_reply(&state, reply_from("{\"credits\":[{\"id\":6,\"energy_kwh\":12.345,\"token_sequence\":42}],"
                                                "\"keypad_acks\":[42]}"));
  CHECK(effects.credited_kwh == 0 && effects.ignored_credits == 1 && state.balance_kwh == after_keypad);
  CHECK(effects.keypad_confirmed == 1 && state.pending_keypad_count == 0);
  CHECK(state.applied_credit_count == 1);  // accusé quand même : le serveur arrête de le proposer
  // Ordre inverse : crédit réseau d'abord, puis le code de secours au clavier est refusé.
  vse::apply_reply(&state, reply_from("{\"credits\":[{\"id\":8,\"energy_kwh\":1.5,\"token_sequence\":77}]}"));
  CHECK(vse::enter_code(&state, KEY, CODES[5].code).outcome == vse::KeypadOutcome::kAlreadyUsed);

  // Coupure demandée par l'abonné : exécutée, accusée, jamais levée par un crédit.
  effects = vse::apply_reply(&state, reply_from("{\"relay_command\":{\"command_id\":\"c-1\",\"desired_state\":\"OFF\"}}"));
  CHECK(!state.relay_on && state.cut_reason == vse::kCutRemote && effects.relay_changed);
  CHECK(state.executed_command_count == 1 && strcmp(state.executed_commands[0], "c-1") == 0);
  vse::apply_reply(&state, reply_from("{\"credits\":[{\"id\":9,\"energy_kwh\":4.0}]}"));
  CHECK(!state.relay_on);
  // Rétablissement par le serveur.
  vse::apply_reply(&state, reply_from("{\"relay_command\":{\"command_id\":\"c-2\",\"desired_state\":\"ON\"}}"));
  CHECK(state.relay_on && state.cut_reason == vse::kCutNone);

  // Ordre de rétablissement sans crédit local : refusé, jamais de courant à crédit.
  vse::MeterState empty;
  empty.relay_on = false;
  empty.cut_reason = vse::kCutCredit;
  vse::apply_reply(&empty, reply_from("{\"relay_command\":{\"command_id\":\"c-3\",\"desired_state\":\"ON\"}}"));
  CHECK(!empty.relay_on && empty.executed_command_count == 0);
}

// --- Store & forward avec un faux réseau ----------------------------------------------------
struct Exchange {
  std::string path, body, signature;
};

class FakeServer : public vse::Transport {
 public:
  std::vector<Exchange> exchanges;
  std::vector<std::pair<int, std::string>> script;  // réponses à rendre, dans l'ordre
  std::string last;
  vse::HttpResult post(const char* path, const char* body, size_t length, const char* signature) override {
    exchanges.push_back({path, std::string(body, length), signature});
    std::pair<int, std::string> next = {0, ""};
    if (!script.empty()) {
      next = script.front();
      script.erase(script.begin());
    }
    last = next.second;
    return {next.first, last.c_str(), last.size()};
  }
};

class Sink : public vse::ReplySink {
 public:
  vse::MeterState* state;
  int calls = 0;
  void on_reply(const vse::Reply& reply) override {
    ++calls;
    vse::apply_reply(state, reply);
  }
};

static int count_records(const std::string& body) {
  int count = 0;
  for (size_t at = body.find("message_id"); at != std::string::npos; at = body.find("message_id", at + 1)) ++count;
  return count;
}

static void test_forwarder() {
  const char* path = "file_envoi_test.bin";
  remove(path);
  remove((std::string(path) + ".ptr").c_str());
  vse::Journal journal(path, 200);
  CHECK(journal.open());
  vse::Clock clock;
  CHECK(clock.set(kNoon, 0) == kNoon);  // heure connue au démarrage (uptime 0)
  vse::MeterState state;
  Sink sink;
  sink.state = &state;
  static char buffer[12288];
  vse::Forwarder forwarder(&journal, &clock, kMeter, kHmacKey, buffer, sizeof(buffer));
  FakeServer server;
  const std::string ok = "{\"accepted\":true,\"server_time\":\"2026-12-05T12:00:30+00:00\",\"credits\":[]}";

  // Mesure récente seule : /telemetry, signée, effacée après 202.
  journal.append(make_reading(1, kNoon + 30000, 5, true));
  server.script = {{202, ok}};
  vse::FlushReport report = forwarder.flush(&server, &sink, &state, 30000, 7);
  CHECK(report.ok && report.sent == 1 && journal.size() == 0 && sink.calls == 1);
  CHECK(server.exchanges.size() == 1 && server.exchanges[0].path == "/api/iot/telemetry");
  char expected[65];
  vse::sign(kHmacKey, server.exchanges[0].body.c_str(), server.exchanges[0].body.size(), expected);
  CHECK(server.exchanges[0].signature == expected);

  // Coupure réseau : rien n'est perdu, nouvel essai plus tard (attente croissante).
  journal.append(make_reading(2, kNoon + 45000, 5, true));
  server.script = {{0, ""}};
  report = forwarder.flush(&server, &sink, &state, 45000, 0);
  CHECK(!report.ok && journal.size() == 1 && forwarder.failures() == 1 && !forwarder.ready(45000));
  CHECK(forwarder.ready(45000 + 5000));  // 5 s (gigue minimale 80 %)
  server.script = {{503, "{\"detail\":\"Base indisponible.\"}"}};
  forwarder.flush(&server, &sink, &state, 51000, 40);
  CHECK(forwarder.failures() == 2 && journal.size() == 1 && !forwarder.ready(51000 + 11000));

  // 60 mesures accumulées : envoyées par lots de 25 au plus, dans l'ordre.
  for (int i = 0; i < 59; ++i) journal.append(make_reading((uint8_t)(3 + i), kNoon + 60000 + i * 15000, 5, true));
  server.exchanges.clear();
  const std::string batch_ok = "{\"accepted\":true,\"stored\":25,\"duplicate\":0,\"rejected\":0,\"credits\":[]}";
  server.script = {{202, batch_ok}, {202, batch_ok}, {202, "{\"accepted\":true,\"stored\":10,\"duplicate\":0,\"rejected\":0,\"credits\":[]}"}};
  report = forwarder.flush(&server, &sink, &state, 2000000, 1);
  CHECK(report.ok && journal.size() == 0 && report.sent == 60 && forwarder.failures() == 0);
  CHECK(server.exchanges.size() == 3);
  for (const Exchange& exchange : server.exchanges) CHECK(exchange.path == "/api/iot/telemetry/batch");
  CHECK(count_records(server.exchanges[0].body) == 25 && count_records(server.exchanges[2].body) == 10);

  // Horloge dérivée de 20 min : refus « trop ancien », recalage sur server_time, renvoi.
  vse::Clock late;
  late.set(kNoon - 1200000, 0);
  vse::Forwarder drifting(&journal, &late, kMeter, kHmacKey, buffer, sizeof(buffer));
  journal.append(make_reading(70, kNoon - 1200000, 5, true));
  server.exchanges.clear();
  server.script = {{400, "{\"accepted\":false,\"errors\":{\"non_field_errors\":[\"Message trop ancien "
                         "(plus de 10 minutes).\"]},\"server_time\":\"2026-12-05T12:00:00+00:00\"}"},
                   {202, "{\"accepted\":true,\"credits\":[]}"}};
  report = drifting.flush(&server, &sink, &state, 0, 3);
  CHECK(report.ok && journal.size() == 0 && server.exchanges.size() == 2);
  CHECK(report.clock_shift == 1200000 && late.now_ms(0) == kNoon);
  CHECK(server.exchanges[1].body.find("2026-12-05T12:00:00.000+00:00") != std::string::npos);  // ré-horodatée

  // 409 (déjà reçue, réponse perdue) ou 400 sans rapport avec l'heure : la mesure est écartée.
  journal.append(make_reading(71, kNoon + 1000, 5, true));
  server.script = {{409, "{\"detail\":\"Message déjà reçu.\"}"}};
  report = forwarder.flush(&server, &sink, &state, 5000, 3);  // 4 s après la mesure : envoi seul
  CHECK(report.ok && report.discarded == 1 && journal.size() == 0);

  // Démarrage sans heure : la première mesure part seule, son refus apporte l'heure, puis elle
  // repart avec la bonne date ; celles d'avant la coupure de courant gardent leur heure.
  vse::Clock boot;
  vse::Forwarder starting(&journal, &boot, kMeter, kHmacKey, buffer, sizeof(buffer));
  vse::Reading old = make_reading(80, kNoon - 3600000, 5, true);  // datée avant le redémarrage
  vse::Reading fresh = make_reading(81, 2000, 5, true);           // 2 s après le démarrage, heure inconnue
  fresh.flags |= vse::kFlagProvisional;
  journal.append(old);
  journal.append(fresh);
  server.exchanges.clear();
  server.script = {{202, "{\"accepted\":true,\"stored\":1,\"duplicate\":0,\"rejected\":0,\"credits\":[],"
                         "\"server_time\":\"2026-12-05T12:00:05+00:00\"}"},
                   {202, ok}};
  report = starting.flush(&server, &sink, &state, 5000, 3);
  CHECK(report.ok && journal.size() == 0 && server.exchanges.size() == 2 && boot.known());
  CHECK(server.exchanges[0].path == "/api/iot/telemetry/batch" && count_records(server.exchanges[0].body) == 1);
  CHECK(server.exchanges[0].body.find("2026-12-05T11:00:00") != std::string::npos);
  CHECK(server.exchanges[1].body.find("2026-12-05T12:00:02.000") != std::string::npos);  // 12:00:05 - 3 s
  remove(path);
  remove((std::string(path) + ".ptr").c_str());
}

int main(int argc, char** argv) {
  const char* frames_dir = argc > 1 ? argv[1] : nullptr;
  test_timestamps();
  test_frames(frames_dir);
  test_reply_parsing();
  test_keypad_rules();
  test_consumption();
  test_server_replies();
  test_forwarder();
  printf("%d vérifications, %d échec(s)\n", checks, failures);
  return failures == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}
