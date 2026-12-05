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
  char padded[LCD_COLUMNS + 1];
  snprintf(padded, sizeof(padded), "%-20.20s", text);
  if (strcmp(padded, shown[row]) == 0) return;
  memcpy(shown[row], padded, sizeof(padded));
  lcd.setCursor(0, row);
  lcd.print(padded);
}

void Hardware::flash_message(const char* line1, const char* line2, uint32_t duration_ms) {
  line(0, "");
  line(1, line1);
  line(2, line2);
  line(3, "");
  message_until_ = millis() + duration_ms;
}

void Hardware::show_entry(const char* digits) {
  char text[24];
  line(0, "Code de recharge");
  snprintf(text, sizeof(text), "%u/20 chiffres", (unsigned)strlen(digits));
  line(1, text);
  line(2, digits);
  line(3, "#=valider *=effacer");
}

void Hardware::show(const Display& display, Screen screen, const char* meter_id) {
  if (message_active()) return;
  char text[32];
  if (screen == Screen::kDetails) {
    snprintf(text, sizeof(text), "%s", meter_id);
    line(0, text);
    snprintf(text, sizeof(text), "Index %10.3f kWh", display.energy_kwh);
    line(1, text);
    snprintf(text, sizeof(text), "%.1f V  %.0f W", display.voltage_v, display.power_w);
    line(2, text);
    snprintf(text, sizeof(text), "Version %s", kFirmwareVersion);
    line(3, text);
    return;
  }
  if (screen == Screen::kNetwork) {
    line(0, display.network_ok ? "Reseau : connecte" : "Reseau : absent");
    snprintf(text, sizeof(text), "Signal %d%%", display.signal_percent);
    line(1, text);
    snprintf(text, sizeof(text), "En attente : %lu", (unsigned long)display.queued);
    line(2, text);
    if (display.clock_known) {
      char stamp[kTimestampSize];
      format_timestamp(display.now_ms, stamp);  // « AAAA-MM-JJTHH:MM… » : HH:MM UTC
      snprintf(text, sizeof(text), "Heure UTC %.5s", stamp + 11);
    } else {
      snprintf(text, sizeof(text), "Heure : en attente");
    }
    line(3, text);
    return;
  }
  snprintf(text, sizeof(text), "Solde %9.3f kWh", display.balance_kwh);
  line(0, text);
  snprintf(text, sizeof(text), "%5.0f W   %5.1f V", display.power_w, display.voltage_v);
  line(1, text);
  if (display.relay_on) {
    snprintf(text, sizeof(text), "Courant : OUI");
  } else if (display.cut_reason == kCutRemote) {
    snprintf(text, sizeof(text), "Coupe a la demande");
  } else {
    snprintf(text, sizeof(text), "Coupe : rechargez");
  }
  line(2, text);
  if (display.tamper) {
    line(3, "! CAPOT OUVERT !");
  } else {
    snprintf(text, sizeof(text), "%s %3d%%  file %lu", display.network_ok ? "GSM" : "---", display.signal_percent,
             (unsigned long)display.queued);
    line(3, text);
  }
}

}  // namespace vse
