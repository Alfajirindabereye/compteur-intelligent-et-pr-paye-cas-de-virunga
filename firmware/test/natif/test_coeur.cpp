// Tests natifs (sur PC) du cœur portable du firmware : cryptographie, codes de 20 chiffres,
// anti-rejeu, file de mesures en flash et état du compteur.
//
// Les vecteurs viennent du code Python du serveur (vecteurs.py -> vecteurs.h) : un écart d'un
// seul bit entre le firmware et le serveur fait échouer ces tests.
//
//   python test/natif/lancer.py          (compile avec Zig ou g++, puis exécute)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "vecteurs.h"
#include "vse_clavier_code.h"
#include "vse_journal.h"
#include "vse_sha256.h"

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

static void test_hmac() {
  for (const HmacVector& vector : HMACS) {
    uint8_t mac[32];
    char hex[65];
    vse::hmac_sha256((const uint8_t*)vector.key, strlen(vector.key), (const uint8_t*)vector.message,
                     strlen(vector.message), mac);
    vse::to_hex(mac, 32, hex);
    CHECK(strcmp(hex, vector.hex) == 0);
    // Calcul incrémental (corps écrit morceau par morceau) : même résultat.
    vse::HmacSha256 incremental((const uint8_t*)vector.key, strlen(vector.key));
    for (const char* cursor = vector.message; *cursor; ++cursor) incremental.update((const uint8_t*)cursor, 1);
    incremental.finish(mac);
    vse::to_hex(mac, 32, hex);
    CHECK(strcmp(hex, vector.hex) == 0);
  }
}

static void test_codes() {
  for (const CodeVector& vector : CODES) {
    vse::DecodedCode decoded = {0, 0};
    CHECK(vse::decode_code(KEY, vector.code, &decoded) == vse::CodeStatus::kOk);
    CHECK(decoded.sequence == vector.sequence);
    CHECK(decoded.energy_wh == vector.energy_wh);
    char again[21];
    CHECK(vse::encode_code(KEY, vector.sequence, vector.energy_wh, again));
    CHECK(strcmp(again, vector.code) == 0);  // même code que le serveur
  }
  vse::DecodedCode decoded;
  // Groupé par 4 comme sur le reçu : accepté.
  char grouped[40];
  const char* code = CODES[1].code;
  snprintf(grouped, sizeof(grouped), "%.4s %.4s-%.4s %.4s %.4s", code, code + 4, code + 8, code + 12, code + 16);
  CHECK(vse::decode_code(KEY, grouped, &decoded) == vse::CodeStatus::kOk);
  // Chaque faute de frappe d'un chiffre est refusée.
  int refused = 0;
  for (int position = 0; position < 20; ++position) {
    char typo[21];
    memcpy(typo, code, 21);
    typo[position] = (char)('0' + (typo[position] - '0' + 1) % 10);
    if (vse::decode_code(KEY, typo, &decoded) != vse::CodeStatus::kOk) ++refused;
  }
  CHECK(refused == 20);
  CHECK(vse::decode_code(KEY, CODE_OTHER_METER, &decoded) == vse::CodeStatus::kInvalid);
  CHECK(vse::decode_code(KEY, "1234", &decoded) == vse::CodeStatus::kWrongLength);
  CHECK(vse::decode_code(KEY, "99999999999999999999", &decoded) == vse::CodeStatus::kInvalid);  // >= 2^64
  CHECK(vse::decode_code(KEY, "1234567890123456789a", &decoded) == vse::CodeStatus::kInvalid);
}

static void test_ledger() {
  vse::SequenceLedger ledger;
  CHECK(!ledger.is_used(1));
  ledger.mark_used(3);
  ledger.mark_used(1);
  CHECK(ledger.is_used(1) && ledger.is_used(3) && !ledger.is_used(2));
  ledger.mark_used(5000);  // la fenêtre glisse
  CHECK(ledger.is_used(5000));
  CHECK(ledger.is_used(3));      // sous la fenêtre : considéré comme utilisé (trop ancien)
  CHECK(!ledger.is_used(4999));  // dans la fenêtre, jamais saisi
  CHECK(ledger.base() == 5000 - vse::SequenceLedger::kWindow);
}

static void test_journal() {
  const char* path = "journal_test.bin";
  remove(path);
  {
    vse::Journal journal(path, 5);
    CHECK(journal.open());
    CHECK(journal.size() == 0);
    for (uint32_t i = 1; i <= 7; ++i) {
      vse::Reading reading = {};
      reading.timestamp_ms = 1000 * (int64_t)i;
      reading.power_w = (float)i;
      memset(reading.message_id, (int)i, sizeof(reading.message_id));
      CHECK(journal.append(reading));
    }
    CHECK(journal.size() == 5);     // capacité : les 2 plus anciennes abandonnées
    CHECK(journal.dropped() == 2);
    vse::Reading first;
    CHECK(journal.peek(0, &first) && first.power_w == 3.0f);
    CHECK(journal.drop(2));
    CHECK(journal.size() == 3);
  }
  {
    vse::Journal reopened(path, 5);  // après une coupure de courant
    CHECK(reopened.open());
    CHECK(reopened.size() == 3);
    vse::Reading first;
    CHECK(reopened.peek(0, &first) && first.power_w == 5.0f && first.message_id[0] == 5);
    CHECK(reopened.shift_time(-500));  // horloge recalée : mesures ré-horodatées
    CHECK(reopened.peek(0, &first) && first.timestamp_ms == 4500);
  }
  {
    // Dernière écriture tronquée (courant coupé pendant l'écriture) : ignorée, le reste est lu.
    FILE* file = fopen(path, "ab");
    fwrite("abc", 1, 3, file);
    fclose(file);
    vse::Journal damaged(path, 5);
    CHECK(damaged.open());
    CHECK(damaged.size() == 3);
  }
  remove(path);
  char pointer[64];
  snprintf(pointer, sizeof(pointer), "%s.ptr", path);
  remove(pointer);
}

// Secours sans système de fichiers (partition absente dans Wokwi) : file en RAM, même interface.
static void test_journal_in_memory() {
  vse::Journal journal("/dossier/inexistant/mesures.bin", 100);
  CHECK(!journal.open());  // pas de système de fichiers
  CHECK(journal.use_memory(3) && journal.in_memory() && journal.size() == 0);
  vse::Reading reading = {};
  for (int i = 0; i < 5; ++i) {  // 5 mesures pour 3 places : les 2 plus anciennes abandonnées
    reading.timestamp_ms = 1000 + i;
    reading.flags = i == 4 ? vse::kFlagProvisional : 0;
    CHECK(journal.append(reading));
  }
  CHECK(journal.size() == 3 && journal.dropped() == 2);
  vse::Reading out;
  CHECK(journal.peek(0, &out) && out.timestamp_ms == 1002);
  CHECK(journal.peek(2, &out) && out.timestamp_ms == 1004);
  CHECK(!journal.peek(3, &out));
  CHECK(journal.shift_time(500, true));  // seulement la mesure provisoire
  CHECK(journal.peek(0, &out) && out.timestamp_ms == 1002);
  CHECK(journal.peek(2, &out) && out.timestamp_ms == 1504 && !(out.flags & vse::kFlagProvisional));
  CHECK(journal.drop(2) && journal.size() == 1 && journal.peek(0, &out) && out.timestamp_ms == 1504);
  reading.timestamp_ms = 2000;
  CHECK(journal.append(reading) && journal.size() == 2);  // l'anneau repasse par le début
  CHECK(journal.peek(1, &out) && out.timestamp_ms == 2000);
  CHECK(journal.drop(10) && journal.size() == 0);
}

static void test_state() {
  const char* path = "etat_test.bin";
  remove(path);
  vse::MeterState state;
  CHECK(!vse::load_state(path, &state));  // premier démarrage
  state.balance_kwh = 12.5;
  state.energy_kwh = 1043.25;
  state.relay_on = true;
  state.ledger.mark_used(9);
  vse::add_unique(state.applied_credits, &state.applied_credit_count, vse::kMaxCredits, 41);
  vse::add_unique(state.pending_keypad, &state.pending_keypad_count, vse::kMaxPendingKeypad, 9);
  CHECK(vse::save_state(path, state));
  vse::MeterState loaded;
  CHECK(vse::load_state(path, &loaded));
  CHECK(loaded.balance_kwh == 12.5 && loaded.energy_kwh == 1043.25 && loaded.relay_on);
  CHECK(loaded.ledger.is_used(9) && !loaded.ledger.is_used(8));
  CHECK(loaded.applied_credit_count == 1 && loaded.applied_credits[0] == 41);
  CHECK(loaded.pending_keypad_count == 1 && loaded.pending_keypad[0] == 9);
  // Fichier altéré : refusé (somme de contrôle), jamais lu à moitié.
  FILE* file = fopen(path, "r+b");
  fseek(file, 12, SEEK_SET);
  fputc(0x5a, file);
  fclose(file);
  CHECK(!vse::load_state(path, &loaded));
  remove(path);
}

int main() {
  test_hmac();
  test_codes();
  test_ledger();
  test_journal();
  test_journal_in_memory();
  test_state();
  printf("%d vérifications, %d échec(s)\n", checks, failures);
  return failures == 0 ? EXIT_SUCCESS : EXIT_FAILURE;
}
