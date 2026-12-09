/* Test sur PC de la puce Wokwi « PZEM-004T » (firmware/wokwi/pzem-004t.chip.c).
 *
 * Remplace l'API Wokwi par un faux simulateur (broches, curseur, temps, liaison série), envoie la
 * requête Modbus exacte de la bibliothèque PZEM004Tv30 et décode la réponse avec ses formules :
 * somme des appareils, rôle du relais, P <= U·I, index d'énergie, CRC.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "wokwi-api.h"

/* --- Faux simulateur ----------------------------------------------------------------------- */
#define MAX_PINS 16
static const char* pin_names[MAX_PINS];
static uint32_t pin_values[MAX_PINS];
static int pin_count = 0;
static float extra_amps = 0;
static uint64_t now_nanos = 0;
static uart_config_t uart_config;
static timer_config_t timer_config;
static uint8_t sent[64];
static int sent_length = 0;

pin_t pin_init(const char* name, uint32_t mode) {
  pin_names[pin_count] = name;
  pin_values[pin_count] = mode == INPUT_PULLUP || mode == OUTPUT_HIGH;
  return pin_count++;
}
static pin_t pin_named(const char* name) {
  for (int i = 0; i < pin_count; ++i)
    if (strcmp(pin_names[i], name) == 0) return i;
  fprintf(stderr, "broche inconnue %s\n", name);
  exit(2);
}
uint32_t pin_read(pin_t pin) { return pin_values[pin]; }
void pin_write(pin_t pin, uint32_t value) { pin_values[pin] = value; }
/* Attributs de la puce : « charge_a » (curseur, piloté par le test via extra_amps) et
   « profil » (0 réel, 1 lent, 2 démo, 3 rapide ; piloté via profile_value). Chacun garde
   son identifiant : sans cela, le dernier attribut déclaré écraserait le curseur. */
static float profile_value = -1.0f;
static float profile_default = -1.0f;
uint32_t attr_init_float(const char* name, float default_value) {
  if (strcmp(name, "charge_a") == 0) {
    extra_amps = default_value;
    return 1;
  }
  if (strcmp(name, "profil") == 0) {
    profile_default = profile_value = default_value;
    return 2;
  }
  fprintf(stderr, "attribut inconnu %s\n", name);
  exit(2);
}
float attr_read_float(uint32_t attr_id) {
  return attr_id == 1 ? extra_amps : profile_value;
}
uart_dev_t uart_init(const uart_config_t* config) {
  uart_config = *config;
  return 1;
}
bool uart_write(uart_dev_t uart, uint8_t* buffer, uint32_t count) {
  (void)uart;
  memcpy(sent, buffer, count);
  sent_length = (int)count;
  return true;
}
timer_t timer_init(const timer_config_t* config) {
  timer_config = *config;
  return 1;
}
void timer_start(timer_t timer, uint32_t micros, bool repeat) {
  (void)timer;
  (void)micros;
  (void)repeat;
}
uint64_t get_sim_nanos(void) { return now_nanos; }

#include "pzem-004t.chip.c"

/* --- Côté firmware : requête et décodage de la bibliothèque PZEM004Tv30 ------------------------ */
static int failures = 0, checks = 0;
#define CHECK(condition)                                                     \
  do {                                                                       \
    ++checks;                                                                \
    if (!(condition)) {                                                      \
      ++failures;                                                            \
      fprintf(stderr, "ÉCHEC %s:%d : %s\n", __FILE__, __LINE__, #condition); \
    }                                                                        \
  } while (0)

typedef struct {
  bool answered;
  float voltage, current, power, energy_kwh, pf;
} reading_t;

static void send_bytes(const uint8_t* bytes, int length) {
  sent_length = 0;
  now_nanos += 10000000ULL; /* silence de 10 ms avant la trame */
  for (int i = 0; i < length; ++i) {
    now_nanos += 1000000ULL; /* 1 ms par octet à 9600 bauds */
    uart_config.rx_data(uart_config.user_data, bytes[i]);
  }
}

static reading_t read_values(void) {
  uint8_t request[8] = {0xF8, 0x04, 0x00, 0x00, 0x00, 0x0A};
  uint16_t crc = crc16(request, 6);
  request[6] = crc & 0xFF;
  request[7] = crc >> 8;
  send_bytes(request, 8);
  reading_t value = {0};
  if (sent_length != 25 || crc16(sent, 23) != (sent[23] | sent[24] << 8)) return value;
  const uint8_t* r = sent;
  value.answered = true;
  value.voltage = ((uint32_t)r[3] << 8 | r[4]) / 10.0f;
  value.current = ((uint32_t)r[5] << 8 | r[6] | (uint32_t)r[7] << 24 | (uint32_t)r[8] << 16) / 1000.0f;
  value.power = ((uint32_t)r[9] << 8 | r[10] | (uint32_t)r[11] << 24 | (uint32_t)r[12] << 16) / 10.0f;
  value.energy_kwh = ((uint32_t)r[13] << 8 | r[14] | (uint32_t)r[15] << 24 | (uint32_t)r[16] << 16) / 1000.0f;
  value.pf = ((uint32_t)r[19] << 8 | r[20]) / 100.0f;
  return value;
}

static void run_seconds(double seconds) { /* temps simulé, tic de 100 ms comme dans Wokwi */
  for (int i = 0; i < (int)(seconds * 10); ++i) {
    now_nanos += 100000000ULL;
    timer_config.callback(timer_config.user_data);
  }
}

int main(void) {
  chip_init();
  pin_t relay = pin_named("RELAIS");
  pin_t lamp = pin_named("INTER_LAMPE"), tv = pin_named("INTER_TV"), iron = pin_named("INTER_FER");
  pin_t led_lamp = pin_named("LED_LAMPE"), led_iron = pin_named("LED_FER");

  /* Profil Démo (1 kWh/min) par défaut ; les contrôles « temps réel » passent en profil Réel. */
  CHECK(profile_default == 2.0f);
  profile_value = 0;

  /* Relais ouvert : appareils allumés mais rien ne passe, LED éteintes. */
  pin_values[lamp] = pin_values[tv] = pin_values[iron] = HIGH;
  reading_t value = read_values();
  CHECK(value.answered && value.voltage > 218 && value.voltage < 222);
  CHECK(value.power == 0 && value.current == 0);
  CHECK(pin_values[led_lamp] == LOW);

  /* Relais fermé : 100 + 150 + 2000 W, les LED s'allument. */
  pin_values[relay] = HIGH;
  value = read_values();
  CHECK(fabsf(value.power - 2250.0f) < 0.5f);
  CHECK(value.power <= value.voltage * value.current + 0.05f); /* règle du serveur P <= U·I */
  CHECK(fabsf(value.pf - 1.0f) < 0.001f);
  CHECK(pin_values[led_lamp] == HIGH && pin_values[led_iron] == HIGH);

  /* Curseur à 20 A : + 20 A sous la tension du réseau (≈ 6,65 kW au total). */
  extra_amps = 20.0f;
  value = read_values();
  CHECK(value.power > 6600 && value.power < 6700);
  CHECK(value.current > 30.0f && value.current < 30.5f && value.power <= value.voltage * value.current + 0.05f);

  /* Seulement la lampe pendant une heure simulée : l'index avance de 100 Wh, en temps réel. */
  extra_amps = 0;
  pin_values[tv] = pin_values[iron] = LOW;
  float start = read_values().energy_kwh;
  run_seconds(3600);
  float used = read_values().energy_kwh - start;
  CHECK(used > 0.0985f && used < 0.1015f);

  /* Relais coupé : l'index ne bouge plus. */
  pin_values[relay] = LOW;
  run_seconds(1);
  float frozen = read_values().energy_kwh;
  run_seconds(600);
  CHECK(read_values().energy_kwh == frozen);

  /* --- Profils accélérés : seul l'index d'énergie va plus vite ------------------------------- */
  pin_values[relay] = HIGH;
  pin_values[lamp] = pin_values[tv] = pin_values[iron] = HIGH; /* 2,25 kW */
  {
    /* Démo : ≈ 1 kWh par minute, lu toutes les 5 s comme sur Wokwi ; P <= U·I reste vrai. */
    profile_value = 2;
    float before = read_values().energy_kwh;
    float max_step = 0;
    for (int i = 0; i < 12; ++i) {
      float previous = read_values().energy_kwh;
      run_seconds(5);
      reading_t r = read_values();
      if (r.energy_kwh - previous > max_step) max_step = r.energy_kwh - previous;
      CHECK(r.power <= r.voltage * r.current + 0.05f);
      CHECK(fabsf(r.power - 2250.0f) < 0.5f); /* la puissance affichée reste réelle */
    }
    float minute = read_values().energy_kwh - before;
    CHECK(minute > 0.97f && minute < 1.03f);
    CHECK(max_step <= 0.251f);

    /* Même débit avec la lampe seule (100 W, facteur plafonné à ×600) … */
    pin_values[tv] = pin_values[iron] = LOW;
    before = read_values().energy_kwh;
    for (int i = 0; i < 12; ++i) { run_seconds(5); read_values(); }
    minute = read_values().energy_kwh - before;
    CHECK(minute > 0.97f && minute < 1.03f);

    /* … et avec le curseur à 20 A : pas de chute brutale du solde. */
    extra_amps = 20.0f;
    before = read_values().energy_kwh;
    for (int i = 0; i < 12; ++i) { run_seconds(5); read_values(); }
    minute = read_values().energy_kwh - before;
    CHECK(minute > 0.97f && minute < 1.03f);
    extra_amps = 0;

    /* Lent : 0,5 kWh par minute. */
    profile_value = 1;
    before = read_values().energy_kwh;
    for (int i = 0; i < 12; ++i) { run_seconds(5); read_values(); }
    minute = read_values().energy_kwh - before;
    CHECK(minute > 0.48f && minute < 0.52f);

    /* Rapide (2 kWh/min) lu toutes les 15 s (GSM) : jamais plus de 0,25 kWh par mesure. */
    profile_value = 3;
    read_values();
    for (int i = 0; i < 4; ++i) {
      float previous = read_values().energy_kwh;
      run_seconds(15);
      float step = read_values().energy_kwh - previous;
      CHECK(step <= 0.251f && step > 0.24f);
    }

    /* Rien d'allumé (P = 0) : rien ne s'use, quel que soit le profil. */
    profile_value = 2;
    pin_values[lamp] = LOW;
    float idle = read_values().energy_kwh;
    run_seconds(120);
    CHECK(read_values().energy_kwh == idle);
  }

  /* Trame abîmée (CRC faux) : aucune réponse, comme le vrai module. */
  uint8_t bad[8] = {0xF8, 0x04, 0x00, 0x00, 0x00, 0x0A, 0x00, 0x00};
  send_bytes(bad, 8);
  CHECK(sent_length == 0);

  printf("Puce PZEM-004T (Wokwi) : %d vérifications, %d échec(s)\n", checks, failures);
  return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
