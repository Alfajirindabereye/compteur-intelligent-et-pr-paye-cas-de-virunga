// Réglages du compteur : broches, rythmes, réseau. Les secrets (clés, serveur) sont dans
// config_compteur.h, produit par `manage.py firmware_config` (jamais versionné).
#pragma once

#if __has_include("config_compteur.h")
#include "config_compteur.h"
#else
#include "config_compteur.exemple.h"  // compile tel quel, mais refusé par le serveur
#endif

// --- Broches (ESP32 DevKit) ----------------------------------------------------------------
#define PIN_GSM_RX 16      // ESP32 reçoit  <- TX du SIM800L
#define PIN_GSM_TX 17      // ESP32 envoie  -> RX du SIM800L
#define PIN_PZEM_RX 35     // ESP32 reçoit  <- TX du PZEM-004T (35 : entrée seule, suffit)
#define PIN_PZEM_TX 23     // ESP32 envoie  -> RX du PZEM-004T
#define PIN_LCD_SDA 21
#define PIN_LCD_SCL 22
#define PIN_ROW_1 13       // clavier 4x4 : lignes
#define PIN_ROW_2 12       // (12 : broche de démarrage, ne pas appuyer sur le clavier à la mise sous tension)
#define PIN_ROW_3 14
#define PIN_ROW_4 27
#define PIN_COL_1 26       // clavier 4x4 : colonnes
#define PIN_COL_2 25
#define PIN_COL_3 33
#define PIN_COL_4 32
#define PIN_BUZZER 15
#define PIN_RELAY 4
#define PIN_LED_GREEN 18
#define PIN_LED_RED 19
#define PIN_TAMPER 5       // contact du capot : fermé = relié à la masse ; ouvert = HIGH (pull-up)
#define PIN_LOAD_POT 34    // Wokwi seulement : potentiomètre qui simule la charge de la maison

// Niveau qui ferme le relais : HIGH (Wokwi, modules à transistor) ; LOW pour la plupart des modules à optocoupleur.
#define RELAY_ACTIVE_LEVEL HIGH
#define LCD_I2C_ADDRESS 0x27
#define LCD_COLUMNS 20
#define LCD_ROWS 4

// --- Rythmes --------------------------------------------------------------------------------
// GSM : une mesure toutes les 15 s, envoyées par lots toutes les 60 s sur une connexion TLS
// gardée ouverte (une poignée de main TLS 2G coûte plusieurs secondes et ≈ 5 Ko). Un ordre de
// coupure / rétablissement est donc appliqué en moins d'une minute.
// Serveur : VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS (120 s par défaut) doit rester > UPLINK_INTERVAL.
#ifdef VSE_WOKWI
#define MEASURE_INTERVAL_MS 5000UL
#define UPLINK_INTERVAL_MS 5000UL
#else
#define MEASURE_INTERVAL_MS 15000UL
#define UPLINK_INTERVAL_MS 60000UL
#endif
// Wokwi : la consommation est accélérée (× 60 : une minute simulée débite une heure) pour voir le
// solde baisser et la coupure arriver en quelques minutes. 1 = temps réel.
#define WOKWI_TIME_FACTOR 60.0f
#define STATE_SAVE_INTERVAL_MS 60000UL   // solde écrit en flash au plus une fois par minute (usure)
#define JOURNAL_CAPACITY 15000UL         // mesures gardées sans réseau (≈ 62 h à 15 s ; 960 Ko)
#define HTTP_TIMEOUT_MS 30000UL          // GSM 2G : une réponse peut prendre plusieurs secondes
#define NETWORK_RETRY_MS 30000UL         // nouvelle tentative de connexion au réseau mobile

// --- Modem ----------------------------------------------------------------------------------
// SIM800L par défaut. SIM7600 / A7670 : remplacer par TINY_GSM_MODEM_SIM7600 (TLS du modem
// possible, mais le TLS fait par l'ESP32 reste le plus sûr et fonctionne avec les deux).
#define TINY_GSM_MODEM_SIM800
#define GSM_BAUD 9600
