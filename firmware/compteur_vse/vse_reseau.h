// Liaison avec le serveur : GSM (SIM800L) sur le compteur réel, Wi-Fi dans Wokwi.
//
// TLS du SIM800L : son TLS intégré s'arrête à TLS 1.0, refusé par tout serveur HTTPS moderne
// (Caddy exige TLS 1.2 ou 1.3). Le modem ne sert donc qu'à transporter du TCP BRUT ; le TLS 1.2
// est fait par l'ESP32 lui-même (mbedTLS, bibliothèque SSLClient), avec vérification du
// certificat du serveur par l'autorité racine (certificats.h). Fonctionne avec n'importe quel
// modem 2G/4G, sans dépendre de son micrologiciel.
//
// Le certificat n'est vérifiable qu'avec la bonne date : l'heure est prise, dans l'ordre, au
// réseau mobile (NITZ), au NTP du modem, puis à l'en-tête Date d'une requête HTTP en clair sur
// le port 80 du serveur (Caddy y répond par une redirection datée).
#pragma once
#include <Arduino.h>

#include "vse_envoi.h"

namespace vse {

class Network : public Transport {
 public:
  void begin();
  // Connexion au réseau (non bloquante au-delà de quelques secondes). Vrai si prêt à envoyer.
  bool ensure_connected();
  bool connected() const { return connected_; }
  int signal_percent();
  // Heure UTC sûre si disponible (ms depuis 1970), sinon 0.
  int64_t network_time_ms();
  HttpResult post(const char* path, const char* body, size_t length, const char* signature) override;
  // Appelé autour des échanges réseau : rend le verrou des données le temps de l'attente.
  void set_unlock_hooks(void (*release)(), void (*acquire)()) {
    release_ = release;
    acquire_ = acquire;
  }

 private:
  bool open_connection();
  HttpResult exchange(const char* path, const char* body, size_t length, const char* signature);  // un essai
  bool connected_ = false;
  uint32_t last_attempt_ms_ = 0;
  uint32_t wifi_started_ms_ = 0;   // Wokwi : dernier WiFi.begin
  uint32_t last_report_ms_ = 0;    // Wokwi : dernier message d'attente du Wi-Fi
  void (*release_)() = nullptr;
  void (*acquire_)() = nullptr;
};

}  // namespace vse
