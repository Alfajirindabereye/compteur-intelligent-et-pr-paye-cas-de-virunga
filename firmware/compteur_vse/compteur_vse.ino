// Compteur prépayé Virunga Smart Energy — firmware ESP32 (Arduino).
//
// Même protocole que le simulateur du serveur (backend/energy/management/commands/simulate_meter.py) :
// mesures signées HMAC-SHA256, crédits accusés, ordres de relais accusés, store & forward,
// codes de recharge de 20 chiffres vérifiés hors réseau. Contrat : firmware/PROTOCOLE.md.
//
// Deux tâches :
//   - cœur 1 (loop) : mesure, débit du solde, coupure locale, clavier, écran, LED, buzzer ;
//   - cœur 0 (reseau) : connexion GSM / Wi-Fi, heure, envoi des mesures, réponses du serveur.
// L'état du compteur et la file des mesures sont partagés sous un verrou, rendu pendant
// l'attente réseau : le clavier reste réactif même quand une requête 2G prend 10 secondes.
#include "config.h"

#include <LittleFS.h>
#include <esp_random.h>
#include <esp_idf_version.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>
#include <sys/time.h>

#include "vse_capteur.h"
#include "vse_envoi.h"
#include "vse_journal.h"
#include "vse_logique.h"
#include "vse_materiel.h"
#include "vse_protocole.h"
#include "vse_reseau.h"

using namespace vse;


const char kJournalPath[] = "/littlefs/mesures.bin";
const char kStatePath[] = "/littlefs/etat.bin";
// Seuils d'alerte du crédit, en % de la dernière recharge : les mêmes que le serveur.
const int kCreditThresholds[] = {15, 10, 5, 3, 1};

SemaphoreHandle_t data_lock;
void lock_data() { xSemaphoreTake(data_lock, portMAX_DELAY); }
void unlock_data() { xSemaphoreGive(data_lock); }

Hardware hardware;
Sensor sensor;
Network network;
Journal journal(kJournalPath, JOURNAL_CAPACITY);
MeterState state;
Clock meter_clock;
char body_buffer[12288];
Forwarder forwarder(&journal, &meter_clock, VSE_METER_ID, VSE_HMAC_KEY, body_buffer, sizeof(body_buffer));

// Échanges entre les deux tâches (protégés par le verrou). Un seul fichier .ino : variables globales.
bool flush_requested = true;
double credit_event_kwh = 0;
bool relay_event = false;
int signal_percent = 0;
bool network_ok = false;
float last_power_w = 0, last_voltage_v = 0;
bool state_dirty = false;
uint32_t last_save_ms = 0;
// Crédit en % de la dernière recharge (le « plein » du cycle), pour les alertes à l'écran.
double credit_peak_kwh = 0;
int last_threshold = 101;  // dernier seuil annoncé dans ce cycle

void new_credit_cycle() {  // verrou tenu
  credit_peak_kwh = state.balance_kwh;
  last_threshold = 101;
}

int credit_percent() {  // verrou tenu ; -1 si aucune recharge connue
  if (credit_peak_kwh <= 0) return -1;
  return (int)(state.balance_kwh * 100.0 / credit_peak_kwh + 0.5);
}

uint64_t uptime_ms() { return (uint64_t)(esp_timer_get_time() / 1000); }

void set_system_time(int64_t epoch_ms) {
  timeval now = {(time_t)(epoch_ms / 1000), (suseconds_t)((epoch_ms % 1000) * 1000)};
  settimeofday(&now, nullptr);  // mbedTLS vérifie les dates du certificat avec cette heure
}

// Faux si LittleFS ne fonctionne pas (partition absente, flash en défaut) : la file des mesures
// et l'état restent alors en RAM, le compteur continue de mesurer, couper et envoyer.
bool flash_ok = false;

void switch_to_ram(const char* reason) {  // verrou tenu, ou avant le démarrage des tâches
  flash_ok = false;
  if (!journal.use_memory(RAM_JOURNAL_CAPACITY)) Serial.println("[FLASH] mémoire RAM insuffisante");
  Serial.printf("[FLASH] %s : mesures et état gardés en RAM (%lu mesures au plus)\n", reason,
                (unsigned long)RAM_JOURNAL_CAPACITY);
}

void save_now() {
  state_dirty = false;
  last_save_ms = millis();
  if (!flash_ok) return;  // mode RAM : l'état vit en mémoire
  if (!save_state(kStatePath, state)) {
    switch_to_ram("écriture de l'état impossible");
  }
}

void new_message_id(uint8_t id[16]) {
  esp_fill_random(id, 16);
  id[6] = (id[6] & 0x0f) | 0x40;  // UUID version 4
  id[8] = (id[8] & 0x3f) | 0x80;  // variante RFC 4122
}

class Replies : public ReplySink {
 public:
  void on_reply(const Reply& reply) override {  // appelé par la tâche réseau, verrou tenu
    ReplyEffects effects = apply_reply(&state, reply);
    credit_event_kwh += effects.credited_kwh;
    if (effects.credited_kwh > 0) new_credit_cycle();
    if (effects.relay_changed) {
      hardware.set_relay(state.relay_on);
      relay_event = true;
    }
    save_now();  // crédit, relais et accusés : écrits tout de suite (coupure de courant)
  }
};
Replies replies;

void network_task(void*) {
  Serial.printf("[RESEAU] tâche réseau démarrée (cœur %d, mémoire libre %lu octets)\n", (int)xPortGetCoreID(),
                (unsigned long)ESP.getFreeHeap());
  network.set_unlock_hooks(unlock_data, lock_data);
  network.begin();
  Serial.println("[RESEAU] réseau initialisé, boucle d'envoi lancée");
  uint32_t last_uplink = 0;
  for (;;) {
    lock_data();
    bool due = flush_requested || millis() - last_uplink >= UPLINK_INTERVAL_MS;
    flush_requested = false;
    unlock_data();
    if (due) {
      last_uplink = millis();
      bool connected = network.ensure_connected();
      int signal = network.signal_percent();
      if (connected && !meter_clock.known()) {
        int64_t true_time = network.network_time_ms();
        if (true_time) {
          lock_data();
          int64_t delta = meter_clock.set(true_time, uptime_ms());
          journal.shift_time(delta, true);  // mesures prises avant de connaître l'heure
          unlock_data();
          set_system_time(true_time);
          Serial.println("[HORLOGE] heure connue (réseau)");
        }
      }
      lock_data();
      signal_percent = signal;
      network_ok = connected;
      if (connected && forwarder.ready(uptime_ms())) {
        FlushReport report = forwarder.flush(&network, &replies, &state, uptime_ms(), esp_random());
        if (report.sent) Serial.printf("[ENVOI] %lu mesure(s) acceptée(s) par le serveur\n", (unsigned long)report.sent);
        if (report.discarded) Serial.printf("[ENVOI] %lu mesure(s) refusée(s) par le serveur (HTTP %d)\n",
                                            (unsigned long)report.discarded, report.last_status);
        if (!report.ok) Serial.printf("[ENVOI] échec (HTTP %d), %lu mesure(s) gardée(s)\n", report.last_status,
                                      (unsigned long)journal.size());
        if (report.clock_shift) Serial.printf("[HORLOGE] recalée de %lld ms\n", (long long)report.clock_shift);
      }
      int64_t now = meter_clock.known() ? meter_clock.now_ms(uptime_ms()) : 0;
      unlock_data();
      if (now) set_system_time(now);
    }
    vTaskDelay(pdMS_TO_TICKS(200));
  }
}

// --- Saisie d'un code de recharge -------------------------------------------------------------
char entry[24];
size_t entry_length = 0;
bool entering = false;
uint32_t locked_since = 0;
Screen screen = Screen::kHome;
uint32_t screen_until = 0;

void handle_code() {
  lock_data();
  KeypadResult result = enter_code(&state, VSE_KEYPAD_KEY, entry);
  if (result.outcome == KeypadOutcome::kCredited) {
    hardware.set_relay(state.relay_on);
    new_credit_cycle();
    save_now();
    flush_requested = true;  // le serveur est prévenu sans attendre le prochain envoi
  } else if (result.outcome == KeypadOutcome::kInvalid || result.outcome == KeypadOutcome::kLocked) {
    save_now();  // le nombre d'essais faux survit à un redémarrage
  }
  unlock_data();
  char text[24];
  switch (result.outcome) {
    case KeypadOutcome::kCredited:
      snprintf(text, sizeof(text), "+%.3f kWh", result.energy_kwh);
      hardware.flash_message("Recharge OK", text, 4000);
      hardware.beep_ok();
      break;
    case KeypadOutcome::kWrongLength:
      hardware.flash_message("Le code compte", "20 chiffres", 3000);
      hardware.beep_error();
      break;
    case KeypadOutcome::kInvalid:
      snprintf(text, sizeof(text), "Reste %d essai(s)", result.remaining_attempts);
      hardware.flash_message("Code invalide", text, 4000);
      hardware.beep_error();
      break;
    case KeypadOutcome::kAlreadyUsed:
      hardware.flash_message("Code deja servi", "Aucun credit", 4000);
      hardware.beep_error();
      break;
    case KeypadOutcome::kLocked:
      locked_since = millis();
      hardware.flash_message("Clavier bloque", "15 minutes", 5000);
      hardware.beep_alarm();
      break;
    case KeypadOutcome::kFull:
      hardware.flash_message("Reseau absent", "Reessayez +tard", 4000);
      hardware.beep_error();
      break;
  }
  entering = false;
  entry_length = 0;
  entry[0] = '\0';
}

void handle_key(char key) {
  hardware.beep_key();
  if (locked_since) {
    hardware.flash_message("Clavier bloque", "Patientez", 2000);
    return;
  }
  if (key >= '0' && key <= '9') {
    if (entry_length < 20) {
      entry[entry_length++] = key;
      entry[entry_length] = '\0';
    }
    entering = true;
  } else if (key == '*' && entering) {
    if (entry_length) entry[--entry_length] = '\0';
    if (!entry_length) entering = false;
  } else if (key == '#' && entering) {
    handle_code();
  } else if (key == 'C') {
    entering = false;
    entry_length = 0;
    entry[0] = '\0';
  } else if (key == 'A' || key == 'B') {
    screen = key == 'A' ? Screen::kDetails : Screen::kNetwork;
    screen_until = millis() + 8000;
  }
}

// --- Mesure -----------------------------------------------------------------------------------
uint32_t last_measure = 0;
bool tamper_reported = false;

void take_measure(bool tamper) {
  Measure measure = sensor.read(state.relay_on);
  lock_data();
  bool cut = measure.ok && consume(&state, measure.delta_kwh);
  if (cut) {
    hardware.set_relay(false);
    save_now();
  } else {
    state_dirty = state_dirty || measure.delta_kwh > 0;
  }
  Reading reading = {};
  new_message_id(reading.message_id);
  reading.timestamp_ms = meter_clock.now_ms(uptime_ms());
  if (!meter_clock.known()) reading.flags |= kFlagProvisional;
  if (tamper) reading.flags |= kFlagTamper;
  reading.voltage_v = measure.ok ? measure.voltage_v : 0;  // capteur muet : mesure nulle, valide
  reading.current_a = measure.ok ? measure.current_a : 0;
  reading.power_w = measure.ok ? measure.power_w : 0;
  reading.energy_kwh = state.energy_kwh;
  reading.balance_kwh = state.balance_kwh;
  reading.relay_on = state.relay_on;
  reading.signal_percent = (uint8_t)signal_percent;
  if (!journal.append(reading)) {
    if (!journal.in_memory()) switch_to_ram("écriture d'une mesure impossible");
    if (!journal.append(reading)) Serial.println("[FLASH] mesure non enregistrée");
  }
  last_power_w = reading.power_w;
  last_voltage_v = reading.voltage_v;
  // Seuil de crédit franchi (15, 10, 5, 3, 1 %) : annoncé une fois par cycle de recharge.
  int percent = credit_percent();
  int crossed = 0;
  for (int threshold : kCreditThresholds) {
    if (percent >= 0 && percent <= threshold && threshold < last_threshold) crossed = threshold;
  }
  if (crossed) last_threshold = crossed;
#ifdef VSE_WOKWI
  flush_requested = true;  // Wokwi : chaque mesure part aussitôt (simulation lente, pas d'attente en plus)
#endif
  unlock_data();
  if (!measure.ok) hardware.flash_message("PZEM muet", "Verif. cablage", 3000);
  if (cut) {
    hardware.flash_message("Credit epuise", "Courant coupe", 6000);
    hardware.beep_alarm();
  } else if (crossed) {
    char text[24];
    snprintf(text, sizeof(text), "Credit a %d%%", percent);
    hardware.flash_message(text, "Rechargez vite", 5000);
    hardware.beep_alarm();
  }
}


#ifdef VSE_WOKWI
// Wokwi simule le chiffrement très lentement : la poignée de main TLS occupe le cœur 0 plus de
// 5 s sans rendre la main ; si la tâche IDLE0 est surveillée, le chien de garde redémarre l'ESP32
// en boucle. Pour la simulation seulement : délai porté à 60 s et tâches IDLE plus surveillées.
// Sur ESP-IDF 5 (Arduino 3.x, wokwi.com), il faut reconfigurer le chien de garde : il retire alors
// aussi le crochet de la tâche IDLE. disableCore0WDT() ne retire que la tâche, et le crochet qui
// reste appelle esp_task_wdt_reset() à chaque tour d'IDLE0 (« task not found » en boucle, la
// simulation s'effondre). Le vrai compteur n'appelle pas cette fonction : surveillance d'origine.
void configure_wokwi_watchdog() {
#if ESP_IDF_VERSION_MAJOR >= 5
  Serial.println("[DEMARRAGE] chien de garde Wokwi : reconfiguration (ESP-IDF 5)...");
  esp_task_wdt_config_t config = {};
  config.timeout_ms = 60000;
  config.idle_core_mask = 0;  // aucune tâche IDLE surveillée
  config.trigger_panic = true;
  esp_err_t error = esp_task_wdt_reconfigure(&config);
  if (error == ESP_ERR_INVALID_STATE) error = esp_task_wdt_init(&config);  // pas encore démarré
  if (error != ESP_OK) {
    Serial.printf("[DEMARRAGE] chien de garde non reconfiguré (%d)\n", (int)error);
  } else {
    Serial.println("[DEMARRAGE] chien de garde Wokwi : 60 s, tâches IDLE non surveillées");
  }
#else
  // ESP-IDF 4 : retirer la tâche IDLE0 suffit (le crochet restant ne signale rien).
  disableCore0WDT();
#endif
}
#endif

void setup() {
  Serial.begin(115200);
  hardware.begin();
  data_lock = xSemaphoreCreateMutex();
  // begin(true) : si le montage échoue (partition vierge au premier démarrage, « mount failed
  // (-84) » dans la console), la partition est formatée puis remontée.
  flash_ok = LittleFS.begin(true);
  if (flash_ok) Serial.println("[FLASH] LittleFS prêt");
  if (!flash_ok) {
    switch_to_ram("LittleFS indisponible (partition « spiffs » absente ?)");
  } else if (!journal.open()) {
    switch_to_ram("file des mesures illisible");
  }
  if (!flash_ok || !load_state(kStatePath, &state)) {
    // Premier démarrage : solde nul, courant coupé ; les recharges déjà payées arrivent du
    // serveur dans « credits » à la première connexion.
    state = MeterState();
    state.relay_on = false;
    state.cut_reason = kCutCredit;
    save_now();
  }
  if (state.keypad_failures >= kMaxKeypadFailures) locked_since = millis();  // blocage gardé au redémarrage
  hardware.set_relay(state.relay_on);
  sensor.begin();
  new_credit_cycle();  // référence des seuils : le solde au démarrage
  hardware.flash_message("Virunga Smart", flash_ok ? "Energy" : "Energy (RAM)", 2500);
  Serial.printf("[DEMARRAGE] %s, solde %.3f kWh, %lu mesure(s) en attente\n", VSE_METER_ID, state.balance_kwh,
                (unsigned long)journal.size());
#ifdef VSE_WOKWI
  configure_wokwi_watchdog();
#endif
  Serial.println("[DEMARRAGE] lancement de la tâche réseau (cœur 0)...");
  if (xTaskCreatePinnedToCore(network_task, "reseau", 16384, nullptr, 1, nullptr, 0) != pdPASS) {
    Serial.printf("[DEMARRAGE] tâche réseau NON créée (mémoire libre %lu octets) : aucun envoi possible\n",
                  (unsigned long)ESP.getFreeHeap());
  }
}

void loop() {
  uint32_t now = millis();
  char key = hardware.read_key();
  if (key) handle_key(key);

  if (locked_since && now - locked_since >= kKeypadLockMs) {
    lock_data();
    state.keypad_failures = 0;
    save_now();
    unlock_data();
    locked_since = 0;
  }

  bool tamper = hardware.tamper_open();
  if (tamper && !tamper_reported) {
    hardware.flash_message("CAPOT OUVERT", "Fraude signalee", 5000);
    hardware.beep_alarm();
    lock_data();
    flush_requested = true;
    unlock_data();
  }
  tamper_reported = tamper;

  if (now - last_measure >= MEASURE_INTERVAL_MS || last_measure == 0) {
    last_measure = now;
    take_measure(tamper);
  }

  lock_data();
  if (state_dirty && now - last_save_ms >= STATE_SAVE_INTERVAL_MS) save_now();
  double credit = credit_event_kwh;
  bool relay_changed = relay_event;
  credit_event_kwh = 0;
  relay_event = false;
  Display display = {state.balance_kwh, state.energy_kwh, last_power_w, last_voltage_v, state.relay_on,
                     state.cut_reason, signal_percent, network_ok, journal.size(), tamper, meter_clock.known(),
                     meter_clock.known() ? meter_clock.now_ms(uptime_ms()) : 0, credit_percent()};
  unlock_data();

  if (credit > 0) {
    char text[24];
    snprintf(text, sizeof(text), "+%.3f kWh", credit);
    hardware.flash_message("Recharge recue", text, 5000);
    hardware.beep_ok();
  } else if (relay_changed) {
    hardware.flash_message(display.relay_on ? "Courant retabli" : "Courant coupe",
                           display.relay_on ? "Bonne journee" : "par le service", 4000);
  }
  if (screen != Screen::kHome && now >= screen_until) screen = Screen::kHome;
  if (entering) {
    if (!hardware.message_active()) hardware.show_entry(entry);
  } else {
    hardware.show(display, screen, VSE_METER_ID);
  }
  bool low_credit = display.credit_percent >= 0 && display.credit_percent <= 15;
  hardware.update_leds(display.relay_on, tamper || low_credit, now);
  delay(10);
}
