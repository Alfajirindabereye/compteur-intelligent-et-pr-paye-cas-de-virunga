// SHA-256 et HMAC-SHA256 portables (FIPS 180-4, RFC 2104).
//
// Même code sur l'ESP32 et sur le PC (tests natifs) : les signatures et les codes de recharge
// sont vérifiés contre l'implémentation Python du serveur (hashlib / hmac).
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace vse {

class Sha256 {
 public:
  static const size_t kDigestSize = 32;
  static const size_t kBlockSize = 64;

  Sha256();
  void update(const uint8_t* data, size_t length);
  void update(const char* text);
  void finish(uint8_t digest[kDigestSize]);

 private:
  void compress(const uint8_t block[kBlockSize]);
  uint32_t state_[8];
  uint64_t total_;
  uint8_t buffer_[kBlockSize];
  size_t used_;
};

// HMAC-SHA256 incrémental : la signature d'un corps HTTP se calcule au fil de l'écriture.
class HmacSha256 {
 public:
  HmacSha256(const uint8_t* key, size_t key_length);
  void update(const uint8_t* data, size_t length);
  void update(const char* text);
  void finish(uint8_t mac[Sha256::kDigestSize]);

 private:
  Sha256 inner_;
  uint8_t outer_key_[Sha256::kBlockSize];
};

void hmac_sha256(const uint8_t* key, size_t key_length, const uint8_t* data, size_t length,
                 uint8_t mac[Sha256::kDigestSize]);

// 64 caractères hexadécimaux minuscules + zéro final (format de X-Virunga-Signature).
void to_hex(const uint8_t* data, size_t length, char* out);

// Comparaison en temps constant (pas de fuite par la durée).
bool equal_constant_time(const uint8_t* a, const uint8_t* b, size_t length);

}  // namespace vse
