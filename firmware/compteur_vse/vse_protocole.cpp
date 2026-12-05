#include "vse_protocole.h"

#include <ArduinoJson.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "vse_sha256.h"

namespace vse {

namespace {

// Jours depuis 1970-01-01 <-> date civile (algorithme de H. Hinnant, sans table ni fuseau).
int64_t days_from_civil(int64_t year, unsigned month, unsigned day) {
  year -= month <= 2;
  const int64_t era = (year >= 0 ? year : year - 399) / 400;
  const unsigned year_of_era = (unsigned)(year - era * 400);
  const unsigned day_of_year = (153 * (month + (month > 2 ? -3 : 9)) + 2) / 5 + day - 1;
  const unsigned day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
  return era * 146097 + (int64_t)day_of_era - 719468;
}

void civil_from_days(int64_t days, int* year, unsigned* month, unsigned* day) {
  days += 719468;
  const int64_t era = (days >= 0 ? days : days - 146096) / 146097;
  const unsigned day_of_era = (unsigned)(days - era * 146097);
  const unsigned year_of_era = (day_of_era - day_of_era / 1460 + day_of_era / 36524 - day_of_era / 146096) / 365;
  const unsigned day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
  const unsigned month_index = (5 * day_of_year + 2) / 153;
  *day = day_of_year - (153 * month_index + 2) / 5 + 1;
  *month = month_index + (month_index < 10 ? 3 : -9);
  *year = (int)(year_of_era + era * 400 + (*month <= 2));
}

int read_number(const char*& cursor, int digits) {
  int value = 0;
  for (int i = 0; i < digits; ++i) {
    if (*cursor < '0' || *cursor > '9') return -1;
    value = value * 10 + (*cursor++ - '0');
  }
  return value;
}

double rounded(double value, int decimals) {
  double factor = pow(10.0, decimals);
  return round(value * factor) / factor;
}

void fill_reading(JsonObject record, const Uplink& uplink, const Reading& reading, bool with_acks) {
  char text[kTimestampSize];
  format_uuid(reading.message_id, text);
  record["message_id"] = text;
  record["meter_id"] = uplink.meter_id;
  format_timestamp(reading.timestamp_ms, text);
  record["device_timestamp"] = text;
  record["voltage"] = rounded(reading.voltage_v, 2);
  record["current"] = rounded(reading.current_a, 3);
  record["power"] = rounded(reading.power_w, 1);
  record["energy_consumed"] = rounded(reading.energy_kwh, 4);
  record["balance_kwh"] = rounded(reading.balance_kwh, 3);
  record["relay_status"] = reading.relay_on != 0;
  record["signal_strength"] = reading.signal_percent;
  record["device_status"] = "ONLINE";
  record["firmware_version"] = kFirmwareVersion;
  if (reading.flags & kFlagTamper) record["tamper"] = true;
  if (!with_acks || uplink.state == nullptr) return;
  const MeterState& state = *uplink.state;
  if (state.applied_credit_count) {
    JsonArray acks = record["credit_acks"].to<JsonArray>();
    for (uint16_t i = 0; i < state.applied_credit_count; ++i) acks.add(state.applied_credits[i]);
  }
  if (state.executed_command_count) {
    JsonArray acks = record["command_acks"].to<JsonArray>();
    for (uint16_t i = 0; i < state.executed_command_count; ++i) acks.add(state.executed_commands[i]);
  }
  if (state.pending_keypad_count) {
    JsonArray codes = record["keypad_tokens"].to<JsonArray>();
    for (uint16_t i = 0; i < state.pending_keypad_count; ++i) codes.add(state.pending_keypad[i]);
  }
}

size_t finish(JsonDocument& document, char* out, size_t capacity) {
  if (document.overflowed()) return 0;
  size_t needed = measureJson(document);
  if (needed + 1 > capacity) return 0;
  return serializeJson(document, out, capacity);
}

}  // namespace

void format_timestamp(int64_t epoch_ms, char out[kTimestampSize]) {
  int64_t seconds = epoch_ms >= 0 ? epoch_ms / 1000 : (epoch_ms - 999) / 1000;
  int millis = (int)(epoch_ms - seconds * 1000);
  int64_t days = seconds >= 0 ? seconds / 86400 : (seconds - 86399) / 86400;
  int second_of_day = (int)(seconds - days * 86400);
  int year;
  unsigned month, day;
  civil_from_days(days, &year, &month, &day);
  snprintf(out, kTimestampSize, "%04d-%02u-%02uT%02d:%02d:%02d.%03d+00:00", year, month, day, second_of_day / 3600,
           (second_of_day / 60) % 60, second_of_day % 60, millis);
}

bool parse_timestamp(const char* text, int64_t* epoch_ms) {
  const char* cursor = text;
  int year = read_number(cursor, 4);
  if (year < 0 || *cursor++ != '-') return false;
  int month = read_number(cursor, 2);
  if (month < 1 || month > 12 || *cursor++ != '-') return false;
  int day = read_number(cursor, 2);
  if (day < 1 || day > 31 || (*cursor != 'T' && *cursor != ' ')) return false;
  ++cursor;
  int hour = read_number(cursor, 2);
  if (hour < 0 || *cursor++ != ':') return false;
  int minute = read_number(cursor, 2);
  if (minute < 0 || *cursor++ != ':') return false;
  int second = read_number(cursor, 2);
  if (second < 0) return false;
  int millis = 0;
  if (*cursor == '.') {  // fraction : 1 à 9 chiffres, gardée à la milliseconde
    ++cursor;
    int scale = 100;
    while (*cursor >= '0' && *cursor <= '9') {
      millis += (*cursor - '0') * scale;
      scale /= 10;
      ++cursor;
    }
  }
  int offset_minutes = 0;
  if (*cursor == '+' || *cursor == '-') {
    int sign = *cursor++ == '-' ? -1 : 1;
    int offset_hours = read_number(cursor, 2);
    if (offset_hours < 0) return false;
    if (*cursor == ':') ++cursor;
    int offset_rest = read_number(cursor, 2);
    if (offset_rest < 0) return false;
    offset_minutes = sign * (offset_hours * 60 + offset_rest);
  } else if (*cursor == 'Z') {
    ++cursor;
  } else {
    return false;  // heure sans fuseau : ambiguë, refusée
  }
  int64_t seconds = days_from_civil(year, (unsigned)month, (unsigned)day) * 86400 + hour * 3600 + minute * 60 +
                    second - (int64_t)offset_minutes * 60;
  *epoch_ms = seconds * 1000 + millis;
  return true;
}

void format_uuid(const uint8_t id[16], char out[37]) {
  static const char kDigits[] = "0123456789abcdef";
  int position = 0;
  for (int i = 0; i < 16; ++i) {
    if (i == 4 || i == 6 || i == 8 || i == 10) out[position++] = '-';
    out[position++] = kDigits[id[i] >> 4];
    out[position++] = kDigits[id[i] & 0x0f];
  }
  out[position] = '\0';
}

size_t build_single(const Uplink& uplink, const Reading& reading, char* out, size_t capacity) {
  JsonDocument document;
  fill_reading(document.to<JsonObject>(), uplink, reading, true);
  return finish(document, out, capacity);
}

size_t build_batch(const Uplink& uplink, const Reading* readings, int count, char* out, size_t capacity) {
  JsonDocument document;
  document["meter_id"] = uplink.meter_id;
  JsonArray records = document["records"].to<JsonArray>();
  for (int i = 0; i < count; ++i) fill_reading(records.add<JsonObject>(), uplink, readings[i], i == count - 1);
  return finish(document, out, capacity);
}

void sign(const char* key, const char* body, size_t length, char out[65]) {
  uint8_t mac[Sha256::kDigestSize];
  hmac_sha256(reinterpret_cast<const uint8_t*>(key), strlen(key), reinterpret_cast<const uint8_t*>(body), length, mac);
  to_hex(mac, sizeof(mac), out);
}

bool parse_reply(const char* body, size_t length, Reply* reply) {
  memset(reply, 0, sizeof(*reply));
  JsonDocument document;
  if (deserializeJson(document, body, length)) return false;
  reply->parsed = true;
  reply->accepted = document["accepted"] | false;
  const char* server_time = document["server_time"];
  if (server_time && parse_timestamp(server_time, &reply->server_time_ms)) reply->has_server_time = true;
  // Mesure refusée pour son horodatage : le message d'erreur du serveur le dit.
  if (!reply->accepted && (strstr(body, "trop ancien") || strstr(body, "dans le futur"))) reply->clock_rejected = true;
  JsonArray credits = document["credits"];
  reply->credits_listed = !credits.isNull();
  for (JsonObject credit : credits) {
    if (reply->credit_count == kMaxReplyCredits) break;
    ReplyCredit& item = reply->credits[reply->credit_count++];
    item.id = credit["id"] | 0u;
    item.energy_kwh = credit["energy_kwh"] | 0.0;
    item.token_sequence = credit["token_sequence"] | 0u;
  }
  JsonObject command = document["relay_command"];
  if (!command.isNull()) {
    reply->has_relay_command = true;
    const char* state = command["desired_state"] | "";
    reply->relay_on = strcmp(state, "ON") == 0;
    snprintf(reply->command_id, sizeof(reply->command_id), "%s", (const char*)(command["command_id"] | ""));
    reply->command_from_subscriber = reply->command_id[0] && strncmp(reply->command_id, "auto-", 5) != 0;
    const char* reason = command["reason"] | "";
    reply->isolation = reply->command_from_subscriber || strcmp(reason, "isolement_abonne") == 0;
  }
  for (JsonVariant ack : document["keypad_acks"].as<JsonArray>()) {
    if (reply->keypad_ack_count == kMaxReplyAcks) break;
    reply->keypad_acks[reply->keypad_ack_count++] = ack.as<uint32_t>();
  }
  reply->stored = document["stored"] | 0;
  reply->duplicate = document["duplicate"] | 0;
  reply->rejected = document["rejected"] | 0;
  return true;
}

}  // namespace vse
