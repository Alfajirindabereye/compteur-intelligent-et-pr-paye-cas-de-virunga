// Client TLS 1.2 de la cible Wokwi (simulation dans le navigateur), au-dessus du WiFiClient.
//
// Pourquoi pas WiFiClientSecure : dans Wokwi, le processeur est émulé et la cryptographie sur
// courbes elliptiques est très lente. Avec les suites par défaut (ECDHE-ECDSA), l'ESP32 simulé
// doit faire 4 à 5 calculs sur courbe (vérification de la chaîne, échange de clés, signature) :
// la négociation dure si longtemps que Cloudflare ferme la connexion (« SSL - The connection
// indicated an EOF »). WiFiClientSecure ne permet pas de choisir les suites.
//
// Ce client propose d'abord les suites à échange de clés RSA (TLS_RSA_WITH_AES_128_*) : le
// serveur présente alors son certificat RSA (chaîne WR1 -> GTS Root R1) et l'ESP32 ne fait que
// des opérations RSA à clé publique, beaucoup plus légères. Le certificat est toujours vérifié
// (autorités de certificats.h), le nom du serveur est envoyé (SNI) et contrôlé. Si ces suites
// échouent, la tentative suivante reprend les suites par défaut de mbedTLS.
//
// Le vrai compteur n'utilise pas ce fichier : il garde SSLClient avec les suites par défaut
// (ECDHE, confidentialité persistante), en moins d'une seconde de calcul sur un vrai ESP32.
#pragma once
#include "config.h"

#ifdef VSE_WOKWI
#include <Arduino.h>
#include <Client.h>
#include <WiFi.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>

namespace vse {

// Résolution DNS sûre entre tâches (getaddrinfo, verrou TCP/IP pris par lwIP) : à utiliser
// à la place de WiFi.hostByName(), y compris pour le client HTTP sans TLS.
bool resolve_ipv4(const char* host, IPAddress* out);

class WokwiTls : public Client {
 public:
  WokwiTls();
  ~WokwiTls() override;
  void setCACert(const char* pem) { ca_pem_ = pem; }
  // Dernière erreur, en clair (vide si aucune).
  const char* last_error() const { return error_; }

  int connect(IPAddress ip, uint16_t port) override;
  int connect(const char* host, uint16_t port) override;
  size_t write(uint8_t value) override { return write(&value, 1); }
  size_t write(const uint8_t* buffer, size_t size) override;
  int available() override;
  int read() override;
  int read(uint8_t* buffer, size_t size) override;
  int peek() override { return -1; }  // inutilisé par vse_reseau
  void flush() override {}
  void stop() override;
  uint8_t connected() override;
  operator bool() override { return connected(); }

  // Transport TCP, appelé par mbedTLS (public pour les fonctions de rappel C).
  WiFiClient tcp;

 private:
  bool handshake(const char* host, uint16_t port, bool rsa_only);
  bool fill();  // vrai si des octets déchiffrés attendent dans rx_
  void release();
  void remember(int code, const char* where);
  const char* ca_pem_ = nullptr;
  bool ca_loaded_ = false;
  bool open_ = false;
  bool setup_ = false;
  bool rsa_only_ = true;  // bascule sur les suites par défaut après un échec
  mbedtls_x509_crt ca_;
  mbedtls_ssl_config conf_;
  mbedtls_ssl_context ssl_;
  char error_[128] = "";
  int last_code_ = 0;     // dernier code mbedTLS (0 : erreur DNS, TCP ou délai)
  uint8_t rx_[512];       // octets déjà déchiffrés, pas encore lus
  size_t rx_start_ = 0;
  size_t rx_end_ = 0;
};

}  // namespace vse
#endif
