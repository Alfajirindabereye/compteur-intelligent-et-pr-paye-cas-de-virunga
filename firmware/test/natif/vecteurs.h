// Vecteurs produits par backend/energy/keypad_token.py et hashlib (scripts : test/natif/vecteurs.py).
#pragma once
#include <stdint.h>
static const uint8_t KEY[32] = {0x8b, 0xcf, 0xd3, 0x34, 0x8b, 0x7f, 0x34, 0x9e, 0xc3, 0xe6, 0x3b, 0xe8, 0x95, 0xa8, 0xc7, 0x82, 0xf3, 0x3b, 0xc3, 0xb7, 0xe0, 0xe9, 0x2e, 0xc1, 0x22, 0x85, 0x41, 0xb6, 0xfc, 0x21, 0xb1, 0x4b};
struct CodeVector { const char* code; uint32_t sequence; uint32_t energy_wh; };
static const CodeVector CODES[] = {
  {"15298567720440567605", 1, 1},
  {"00778281743256612985", 1, 5000},
  {"14734766175190274000", 42, 12345},
  {"04502798781292298219", 1000, 250},
  {"11955002480942362885", 262143, 2097151},
  {"14662346425125503027", 77, 1500},
};
static const char* CODE_OTHER_METER = "08185822531371681339";
struct HmacVector { const char* key; const char* message; const char* hex; };
static const HmacVector HMACS[] = {
  {"key", "The quick brown fox jumps over the lazy dog", "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"},
  {"cle-commune-0123456789cle-commune-0123456789cle-commune-0123456789cle-commune-0123456789", "{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}{\"meter_id\":\"VSE-1\",\"records\":[]}", "9e86f72d946670104eb33520759339c4088768798e4da6e5c505a71b7daa0fa2"},
  {"", "", "b613679a0814d9ec772f95d778c35fc5ff1697c493715653c6c712144292c5ad"},
};
