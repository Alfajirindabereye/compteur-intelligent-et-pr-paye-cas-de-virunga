#include "vse_clavier_code.h"

#include <string.h>

#include "vse_sha256.h"

namespace vse {

namespace {

const int kEnergyBits = 21;
const int kMacBits = 25;
const int kRounds = 4;

// HMAC(clé, étiquette + valeur sur 8 octets gros-boutiste) -> 8 premiers octets.
uint64_t prf(const uint8_t key[32], const uint8_t* label, size_t label_length, uint64_t value) {
  uint8_t message[16];
  memcpy(message, label, label_length);
  for (int i = 0; i < 8; ++i) message[label_length + i] = (uint8_t)(value >> (56 - 8 * i));
  uint8_t digest[Sha256::kDigestSize];
  hmac_sha256(key, 32, message, label_length + 8, digest);
  uint64_t result = 0;
  for (int i = 0; i < 8; ++i) result = (result << 8) | digest[i];
  return result;
}

uint32_t mac_of(const uint8_t key[32], uint64_t data) {
  static const uint8_t kLabel[] = {'m', 'a', 'c'};
  return (uint32_t)(prf(key, kLabel, sizeof(kLabel), data) >> (64 - kMacBits));
}

uint64_t feistel(const uint8_t key[32], uint64_t block, bool decrypt) {
  uint32_t left = (uint32_t)(block >> 32), right = (uint32_t)block;
  for (int step = 0; step < kRounds; ++step) {
    uint8_t round = (uint8_t)(decrypt ? kRounds - 1 - step : step);
    if (decrypt) {
      uint32_t previous_left = left;
      left = right ^ (uint32_t)prf(key, &round, 1, left);
      right = previous_left;
    } else {
      uint32_t previous_right = right;
      right = left ^ (uint32_t)prf(key, &round, 1, right);
      left = previous_right;
    }
  }
  return ((uint64_t)left << 32) | right;
}

}  // namespace

CodeStatus decode_code(const uint8_t key[32], const char* text, DecodedCode* out) {
  uint64_t number = 0;
  int digits = 0;
  bool overflow = false;
  for (const char* cursor = text; *cursor; ++cursor) {
    if (*cursor == ' ' || *cursor == '-') continue;
    if (*cursor < '0' || *cursor > '9') return CodeStatus::kInvalid;
    uint64_t digit = (uint64_t)(*cursor - '0');
    if (number > (UINT64_MAX - digit) / 10) overflow = true;  // >= 2^64 : aucun code valide
    number = number * 10 + digit;
    ++digits;
  }
  if (digits != kCodeDigits) return CodeStatus::kWrongLength;
  if (overflow) return CodeStatus::kInvalid;
  uint64_t block = feistel(key, number, true);
  uint64_t data = block >> kMacBits;
  uint32_t mac = (uint32_t)(block & ((1u << kMacBits) - 1));
  uint8_t expected[4], received[4];
  uint32_t computed = mac_of(key, data);
  for (int i = 0; i < 4; ++i) {
    expected[i] = (uint8_t)(computed >> (24 - 8 * i));
    received[i] = (uint8_t)(mac >> (24 - 8 * i));
  }
  if (!equal_constant_time(expected, received, 4)) return CodeStatus::kInvalid;
  uint32_t sequence = (uint32_t)(data >> kEnergyBits);
  uint32_t energy_wh = (uint32_t)(data & kMaxEnergyWh);
  if (sequence < 1 || energy_wh < 1) return CodeStatus::kInvalid;
  out->sequence = sequence;
  out->energy_wh = energy_wh;
  return CodeStatus::kOk;
}

bool encode_code(const uint8_t key[32], uint32_t sequence, uint32_t energy_wh, char* out) {
  if (sequence < 1 || sequence > kMaxSequence || energy_wh < 1 || energy_wh > kMaxEnergyWh) return false;
  uint64_t data = ((uint64_t)sequence << kEnergyBits) | energy_wh;
  uint64_t block = (data << kMacBits) | mac_of(key, data);
  uint64_t number = feistel(key, block, false);
  for (int i = kCodeDigits - 1; i >= 0; --i) {
    out[i] = (char)('0' + number % 10);
    number /= 10;
  }
  out[kCodeDigits] = '\0';
  return true;
}

SequenceLedger::SequenceLedger() : base_(0) { memset(bits_, 0, sizeof(bits_)); }

bool SequenceLedger::bit_at(uint32_t offset) const { return bits_[offset / 8] & (1u << (offset % 8)); }

void SequenceLedger::set_bit(uint32_t offset, bool value) {
  if (value) {
    bits_[offset / 8] |= (uint8_t)(1u << (offset % 8));
  } else {
    bits_[offset / 8] &= (uint8_t)~(1u << (offset % 8));
  }
}

bool SequenceLedger::is_used(uint32_t sequence) const {
  if (sequence <= base_) return true;
  uint32_t offset = sequence - base_ - 1;
  return offset < kWindow && bit_at(offset);
}

void SequenceLedger::mark_used(uint32_t sequence) {
  if (sequence <= base_) return;
  if (sequence - base_ > kWindow) {
    // Fenêtre trop basse : elle glisse pour que `sequence` en soit le dernier élément.
    uint32_t shift = sequence - base_ - kWindow;
    SequenceLedger moved;
    moved.base_ = base_ + shift;
    for (uint32_t offset = shift; offset < kWindow; ++offset) {
      if (bit_at(offset)) moved.set_bit(offset - shift, true);
    }
    *this = moved;
  }
  set_bit(sequence - base_ - 1, true);
}

}  // namespace vse
