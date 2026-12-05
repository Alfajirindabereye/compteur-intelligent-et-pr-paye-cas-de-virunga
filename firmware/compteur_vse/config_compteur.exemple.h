// MODÈLE (versionné) de config_compteur.h. Le vrai fichier se génère sur le serveur :
//
//   python manage.py firmware_config --meter VSE-GOM-000101 --server https://compteur.exemple.cd
//
// Avec ce modèle, le firmware compile mais le serveur refuse ses mesures (clé fictive).
#pragma once
#include <stdint.h>

#define VSE_METER_ID "VSE-EXEMPLE-0001"
#define VSE_HMAC_KEY "cle-fictive-a-remplacer-par-firmware-config"
static const uint8_t VSE_KEYPAD_KEY[32] = {0};

#define VSE_SERVER_HOST "compteur.exemple.cd"
#define VSE_SERVER_PORT 443
#define VSE_USE_TLS 1

#define VSE_APN "internet"
#define VSE_APN_USER ""
#define VSE_APN_PASSWORD ""
