#include "vse_journal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(ARDUINO) || defined(__unix__) || defined(__APPLE__)
#include <unistd.h>
#define VSE_HAS_FSYNC 1
#endif

namespace vse {

namespace {

const uint32_t kStateMagic = 0x56534531;  // « VSE1 »
const uint32_t kStateVersion = 1;
const uint32_t kCompactAfter = 512;        // enregistrements confirmés avant compactage

void sync_file(FILE* file) {
  fflush(file);
#ifdef VSE_HAS_FSYNC
  fsync(fileno(file));
#endif
}

// Remplace `path` par le contenu écrit dans `path`.tmp (jamais de fichier à moitié écrit).
bool replace_file(const char* path, const char* temporary) {
  remove(path);  // certains systèmes de fichiers refusent de renommer par-dessus un fichier
  return rename(temporary, path) == 0;
}

}  // namespace

uint32_t crc32(const void* data, size_t length, uint32_t crc) {
  const uint8_t* bytes = static_cast<const uint8_t*>(data);
  crc = ~crc;
  for (size_t i = 0; i < length; ++i) {
    crc ^= bytes[i];
    for (int bit = 0; bit < 8; ++bit) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}

Journal::Journal(const char* path, uint32_t capacity)
    : capacity_(capacity ? capacity : 1), head_(0), count_(0), dropped_(0) {
  snprintf(path_, sizeof(path_), "%s", path);
  snprintf(pointer_path_, sizeof(pointer_path_), "%s.ptr", path);
}

Journal::~Journal() { free(memory_); }

bool Journal::use_memory(uint32_t capacity) {
  free(memory_);
  capacity_ = capacity ? capacity : 1;
  memory_ = static_cast<Reading*>(calloc(capacity_, sizeof(Reading)));
  memory_start_ = 0;
  head_ = 0;
  count_ = 0;
  return memory_ != nullptr;
}

bool Journal::save_head() const {
  char temporary[80];
  snprintf(temporary, sizeof(temporary), "%s.tmp", pointer_path_);
  FILE* file = fopen(temporary, "wb");
  if (!file) return false;
  bool ok = fwrite(&head_, sizeof(head_), 1, file) == 1;
  sync_file(file);
  fclose(file);
  return ok && replace_file(pointer_path_, temporary);
}

bool Journal::open() {
  head_ = 0;
  count_ = 0;
  FILE* pointer = fopen(pointer_path_, "rb");
  if (pointer) {
    if (fread(&head_, sizeof(head_), 1, pointer) != 1) head_ = 0;
    fclose(pointer);
  }
  FILE* file = fopen(path_, "rb");
  if (!file) {
    head_ = 0;
    return save_head();
  }
  // Vérifie chaque enregistrement en attente : un enregistrement tronqué ou altéré (coupure
  // pendant l'écriture) impose de réécrire un fichier propre.
  uint32_t total = 0;
  bool damaged = false;
  Slot slot;
  while (true) {
    size_t read = fread(&slot, 1, sizeof(slot), file);
    if (read == 0) break;
    if (read != sizeof(slot) || crc32(&slot.reading, sizeof(slot.reading)) != slot.crc) {
      damaged = true;
      break;
    }
    ++total;
  }
  fclose(file);
  if (head_ > total) head_ = total;
  count_ = total - head_;
  if (damaged || head_ > 0) return rewrite(0, false, false);
  if (count_ > capacity_) return rewrite(0, false, false);
  return true;
}

bool Journal::append(const Reading& reading) {
  if (memory_) {
    if (count_ == capacity_) {  // file pleine : la plus ancienne est abandonnée
      memory_start_ = (memory_start_ + 1) % capacity_;
      --count_;
      ++dropped_;
    }
    memory_[(memory_start_ + count_) % capacity_] = reading;
    ++count_;
    return true;
  }
  Slot slot;
  slot.reading = reading;
  slot.crc = crc32(&slot.reading, sizeof(slot.reading));
  FILE* file = fopen(path_, "ab");
  if (!file) return false;
  bool ok = fwrite(&slot, sizeof(slot), 1, file) == 1;
  sync_file(file);
  fclose(file);
  if (!ok) return false;
  ++count_;
  if (count_ > capacity_) {  // mémoire pleine : la plus ancienne est abandonnée
    ++head_;
    --count_;
    ++dropped_;
    if (head_ >= kCompactAfter) return rewrite(0, false, false);
    return save_head();
  }
  return true;
}

bool Journal::peek(uint32_t index, Reading* out) const {
  if (index >= count_) return false;
  if (memory_) {
    *out = memory_[(memory_start_ + index) % capacity_];
    return true;
  }
  FILE* file = fopen(path_, "rb");
  if (!file) return false;
  Slot slot;
  bool ok = fseek(file, (long)((head_ + index) * sizeof(Slot)), SEEK_SET) == 0 &&
            fread(&slot, sizeof(slot), 1, file) == 1 && crc32(&slot.reading, sizeof(slot.reading)) == slot.crc;
  fclose(file);
  if (ok) *out = slot.reading;
  return ok;
}

bool Journal::drop(uint32_t count) {
  if (count > count_) count = count_;
  if (memory_) {
    memory_start_ = (memory_start_ + count) % capacity_;
    count_ -= count;
    return true;
  }
  head_ += count;
  count_ -= count;
  if (count_ == 0 || head_ >= kCompactAfter) return rewrite(0, false, false);
  return save_head();
}

bool Journal::shift_time(int64_t delta_ms, bool only_provisional) {
  if (memory_) {
    for (uint32_t i = 0; i < count_; ++i) {
      Reading& reading = memory_[(memory_start_ + i) % capacity_];
      if (only_provisional && !(reading.flags & kFlagProvisional)) continue;
      reading.timestamp_ms += delta_ms;
      reading.flags &= (uint8_t)~kFlagProvisional;
    }
    return true;
  }
  return rewrite(delta_ms, true, only_provisional);
}

bool Journal::rewrite(int64_t delta_ms, bool shift, bool only_provisional) {
  char temporary[72];
  snprintf(temporary, sizeof(temporary), "%s.tmp", path_);
  FILE* source = fopen(path_, "rb");
  FILE* target = fopen(temporary, "wb");
  if (!target) {
    if (source) fclose(source);
    return false;
  }
  // Au-delà de la capacité (fichier relu après un changement de réglage) : les plus anciennes partent.
  uint32_t skip = count_ > capacity_ ? count_ - capacity_ : 0;
  dropped_ += skip;
  uint32_t kept = 0;
  if (source) {
    Slot slot;
    fseek(source, (long)((head_ + skip) * sizeof(Slot)), SEEK_SET);
    for (uint32_t i = skip; i < count_; ++i) {
      if (fread(&slot, sizeof(slot), 1, source) != 1) break;
      if (crc32(&slot.reading, sizeof(slot.reading)) != slot.crc) break;
      if (shift && (!only_provisional || (slot.reading.flags & kFlagProvisional))) {
        slot.reading.timestamp_ms += delta_ms;
        slot.reading.flags &= (uint8_t)~kFlagProvisional;
        slot.crc = crc32(&slot.reading, sizeof(slot.reading));
      }
      if (fwrite(&slot, sizeof(slot), 1, target) != 1) break;
      ++kept;
    }
    fclose(source);
  }
  sync_file(target);
  fclose(target);
  if (!replace_file(path_, temporary)) return false;
  head_ = 0;
  count_ = kept;
  return save_head();
}

MeterState::MeterState()
    : balance_kwh(0),
      energy_kwh(0),
      relay_on(false),
      cut_reason(kCutNone),
      applied_credit_count(0),
      pending_keypad_count(0),
      executed_command_count(0),
      keypad_failures(0) {
  memset(applied_credits, 0, sizeof(applied_credits));
  memset(pending_keypad, 0, sizeof(pending_keypad));
  memset(executed_commands, 0, sizeof(executed_commands));
}

bool load_state(const char* path, MeterState* state) {
  FILE* file = fopen(path, "rb");
  if (!file) return false;
  uint32_t header[2] = {0, 0}, crc = 0;
  MeterState loaded;
  bool ok = fread(header, sizeof(header), 1, file) == 1 && fread(&loaded, sizeof(loaded), 1, file) == 1 &&
            fread(&crc, sizeof(crc), 1, file) == 1;
  fclose(file);
  if (!ok || header[0] != kStateMagic || header[1] != kStateVersion) return false;
  if (crc32(&loaded, sizeof(loaded)) != crc) return false;
  *state = loaded;
  return true;
}

bool save_state(const char* path, const MeterState& state) {
  char temporary[80];
  snprintf(temporary, sizeof(temporary), "%s.tmp", path);
  FILE* file = fopen(temporary, "wb");
  if (!file) return false;
  uint32_t header[2] = {kStateMagic, kStateVersion};
  uint32_t crc = crc32(&state, sizeof(state));
  bool ok = fwrite(header, sizeof(header), 1, file) == 1 && fwrite(&state, sizeof(state), 1, file) == 1 &&
            fwrite(&crc, sizeof(crc), 1, file) == 1;
  sync_file(file);
  fclose(file);
  return ok && replace_file(path, temporary);
}

bool contains(const uint32_t* values, uint16_t count, uint32_t value) {
  for (uint16_t i = 0; i < count; ++i) {
    if (values[i] == value) return true;
  }
  return false;
}

bool add_unique(uint32_t* values, uint16_t* count, uint16_t capacity, uint32_t value) {
  if (contains(values, *count, value)) return true;
  if (*count >= capacity) return false;
  values[(*count)++] = value;
  return true;
}

void remove_value(uint32_t* values, uint16_t* count, uint32_t value) {
  for (uint16_t i = 0; i < *count; ++i) {
    if (values[i] == value) {
      values[i] = values[--(*count)];
      return;
    }
  }
}

void remember_command(MeterState* state, const char* command_id) {
  for (uint16_t i = 0; i < state->executed_command_count; ++i) {
    if (strncmp(state->executed_commands[i], command_id, kCommandIdLength) == 0) return;
  }
  if (state->executed_command_count == kMaxCommands) {  // les 5 dernières suffisent
    memmove(state->executed_commands[0], state->executed_commands[1], sizeof(state->executed_commands[0]) * (kMaxCommands - 1));
    --state->executed_command_count;
  }
  snprintf(state->executed_commands[state->executed_command_count++], kCommandIdLength + 1, "%s", command_id);
}

}  // namespace vse
