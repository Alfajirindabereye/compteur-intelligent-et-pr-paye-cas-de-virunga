#include "vse_materiel.h"

#include <Keypad.h>
#include <LiquidCrystal_I2C.h>
#include <Wire.h>

#include "config.h"
#include "vse_journal.h"
#include "vse_protocole.h"

namespace vse {

namespace {

LiquidCrystal_I2C lcd(LCD_I2C_ADDRESS, LCD_COLUMNS, LCD_ROWS);

char kKeys[4][4] = {{'1', '2', '3', 'A'}, {'4', '5', '6', 'B'}, {'7', '8', '9', 'C'}, {'*', '0', '#', 'D'}};
byte kRows[4] = {PIN_ROW_1, PIN_ROW_2, PIN_ROW_3, PIN_ROW_4};
byte kColumns[4] = {PIN_COL_1, PIN_COL_2, PIN_COL_3, PIN_COL_4};
Keypad keypad(makeKeymap(kKeys), kRows, kColumns, 4, 4);

char shown[LCD_ROWS][LCD_COLUMNS + 1];  // ce qui est déjà à l'écran : on ne réécrit que ce qui change

}  // namespace

void Hardware::begin() {
  pinMode(PIN_RELAY, OUTPUT);
  digitalWrite(PIN_RELAY, !RELAY_ACTIVE_LEVEL);  // coupé tant que l'état n'est pas relu
  pinMode(PIN_LED_GREEN, OUTPUT);
  pinMode(PIN_LED_RED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_TAMPER, INPUT_PULLUP);
  Wire.begin(PIN_LCD_SDA, PIN_LCD_SCL);
  lcd.init();
  lcd.backlight();
  memset(shown, 0, sizeof(shown));
  keypad.setDebounceTime(30);
  tamper_state_ = tamper_candidate_ = digitalRead(PIN_TAMPER) == HIGH;
}

void Hardware::set_relay(bool on) { digitalWrite(PIN_RELAY, on ? RELAY_ACTIVE_LEVEL : !RELAY_ACTIVE_LEVEL); }

bool Hardware::tamper_open() {
  bool open = digitalRead(PIN_TAMPER) == HIGH;
  if (open != tamper_candidate_) {
    tamper_candidate_ = open;
    tamper_since_ = millis();
  } else if (open != tamper_state_ && millis() - tamper_since_ >= 200) {
    tamper_state_ = open;
  }
  return tamper_state_;
}

char Hardware::read_key() {
  char key = keypad.getKey();
  return key == NO_KEY ? 0 : key;
}

void Hardware::beep_key() { tone(PIN_BUZZER, 2400, 25); }
void Hardware::beep_ok() {
  tone(PIN_BUZZER, 1800, 90);
  delay(110);
  tone(PIN_BUZZER, 2600, 140);
}
void Hardware::beep_error() { tone(PIN_BUZZER, 400, 450); }
void Hardware::beep_alarm() {
  for (int i = 0; i < 3; ++i) {
    tone(PIN_BUZZER, 3000, 120);
    delay(200);
  }
}

void Hardware::update_leds(bool relay_on, bool alert, uint32_t now_ms) {
  // Vert : courant fourni. Rouge fixe : coupé. Rouge clignotant : alerte (capot, crédit faible).
  digitalWrite(PIN_LED_GREEN, relay_on ? HIGH : LOW);
  bool blink = (now_ms / 400) % 2 == 0;
  digitalWrite(PIN_LED_RED, (!relay_on || (alert && blink)) ? HIGH : LOW);
}

void Hardware::line(int row, const char* text) {
  if (row >= LCD_ROWS) return;
  char padded[LCD_COLUMNS + 1];
  snprintf(padded, sizeof(padded), "%-*.*s", LCD_COLUMNS, LCD_COLUMNS, text);
  if (strcmp(padded, shown[row]) == 0) return;
  memcpy(shown[row], padded, sizeof(padded));
  lcd.setCursor(0, row);
  lcd.print(padded);
}

void Hardware::flash_message(const char* line1, const char* line2, uint32_t duration_ms) {
  line(0, line1);
  line(1, line2);
  message_until_ = millis() + duration_ms;
}

void Hardware::show_entry(const char* digits) {
  // Ligne 1 : « Code 12/20 #=OK » ; ligne 2 : les 16 derniers chiffres tapés.
  char text[24];
  size_t length = strlen(digits);
  snprintf(text, sizeof(text), "Code %2u/20 #=OK", (unsigned)length);
  line(0, text);
  line(1, length > LCD_COLUMNS ? digits + (length - LCD_COLUMNS) : digits);
}

// Écran 16x2 :
//   accueil   « Solde   0.200kWh » / « 2250W 220.4V 15% » (ou l'état de coupure, ou le capot)
//   touche A  identifiant / index
//   touche B  réseau et signal / mesures en attente et heure UTC
void Hardware::show(const Display& display, Screen screen, const char* meter_id) {
  if (message_active()) return;
  char text[40];
  if (screen == Screen::kDetails) {
    line(0, meter_id);
    snprintf(text, sizeof(text), "Idx%9.3fkWh", display.energy_kwh);
    line(1, text);
    return;
  }
  if (screen == Screen::kNetwork) {
    snprintf(text, sizeof(text), "%s sig %d%%", display.network_ok ? "Reseau OK" : "Hors reseau", display.signal_percent);
    line(0, text);
    if (display.clock_known) {
      char stamp[kTimestampSize];
      format_timestamp(display.now_ms, stamp);  // « AAAA-MM-JJTHH:MM… » : HH:MM UTC
      snprintf(text, sizeof(text), "File %-4lu %.5s", (unsigned long)display.queued, stamp + 11);
    } else {
      snprintf(text, sizeof(text), "File %-4lu --:--", (unsigned long)display.queued);
    }
    line(1, text);
    return;
  }
  snprintf(text, sizeof(text), "Solde%8.3fkWh", display.balance_kwh);
  line(0, text);
  if (display.tamper) {
    line(1, "! CAPOT OUVERT !");
  } else if (!display.relay_on) {
    line(1, display.cut_reason == kCutRemote ? "COUPE (demande)" : "COUPE: rechargez");
  } else if (display.credit_percent >= 0 && display.credit_percent <= 15) {
    snprintf(text, sizeof(text), "%5.0fW credit%3d%%", display.power_w, display.credit_percent);
    line(1, text);
  } else {
    snprintf(text, sizeof(text), "%5.0fW %5.1fV %s", display.power_w, display.voltage_v, display.network_ok ? "ok" : "--");
    line(1, text);
  }
}

}  // namespace vse
