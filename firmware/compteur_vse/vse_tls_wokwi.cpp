#include "vse_tls_wokwi.h"

#ifdef VSE_WOKWI
#include <esp_random.h>
#include <lwip/netdb.h>
#include <mbedtls/error.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/version.h>
#include <string.h>

namespace vse {
namespace {

const uint32_t kHandshakeTimeoutMs = 60000;  // Wokwi : l'émulation peut être lente
const uint32_t kWriteTimeoutMs = 20000;

// Suites à échange de clés RSA : seulement des opérations RSA à clé publique côté ESP32.
const int kRsaSuites[] = {
    MBEDTLS_TLS_RSA_WITH_AES_128_GCM_SHA256,
    MBEDTLS_TLS_RSA_WITH_AES_128_CBC_SHA256,
    MBEDTLS_TLS_RSA_WITH_AES_128_CBC_SHA,
    0,
};

int random_bytes(void*, unsigned char* out, size_t length) {
  esp_fill_random(out, length);  // générateur matériel de l'ESP32
  return 0;
}

int send_cb(void* context, const unsigned char* buffer, size_t length) {
  WiFiClient* tcp = static_cast<WiFiClient*>(context);
  if (!tcp->connected()) return MBEDTLS_ERR_NET_CONN_RESET;
  size_t written = tcp->write(buffer, length);
  return written > 0 ? (int)written : MBEDTLS_ERR_SSL_WANT_WRITE;
}

int recv_cb(void* context, unsigned char* buffer, size_t length) {
  WiFiClient* tcp = static_cast<WiFiClient*>(context);
  int available = tcp->available();
  if (available <= 0) return tcp->connected() ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_NET_CONN_RESET;
  int got = tcp->read(buffer, length < (size_t)available ? length : (size_t)available);
  return got > 0 ? got : MBEDTLS_ERR_SSL_WANT_READ;
}

bool retry(int code) { return code == MBEDTLS_ERR_SSL_WANT_READ || code == MBEDTLS_ERR_SSL_WANT_WRITE; }

// Coupure du réseau pendant la négociation (pas un refus du serveur) : on réessaie tout de
// suite avec les MÊMES suites ; passer aux suites lentes (ECDHE) n'aiderait pas.
bool network_cut(int code) {
  return code == MBEDTLS_ERR_NET_CONN_RESET || code == MBEDTLS_ERR_NET_RECV_FAILED ||
         code == MBEDTLS_ERR_NET_SEND_FAILED || code == MBEDTLS_ERR_SSL_CONN_EOF;
}

// Libellés en clair : la version de mbedTLS de wokwi.com n'a pas les textes d'erreur.
const char* known_error(int code) {
  switch (code) {
    case MBEDTLS_ERR_NET_CONN_RESET: return "connexion coupée par l'autre bout (reset)";
    case MBEDTLS_ERR_NET_RECV_FAILED: return "réception TCP en échec";
    case MBEDTLS_ERR_NET_SEND_FAILED: return "envoi TCP en échec";
    case MBEDTLS_ERR_SSL_CONN_EOF: return "connexion fermée par l'autre bout (EOF)";
    case MBEDTLS_ERR_SSL_FATAL_ALERT_MESSAGE: return "le serveur a refusé la négociation (alerte TLS)";
    case MBEDTLS_ERR_X509_CERT_VERIFY_FAILED: return "certificat du serveur refusé";
    default: return nullptr;
  }
}

// Résolution DNS par getaddrinfo() : passe par l'API socket de lwIP, qui prend le verrou du
// cœur TCP/IP. WiFi.hostByName() appelait dns_gethostbyname() directement et, sur ESP-IDF 5
// (contrôle du verrou actif), faisait planter l'ESP32 (« assert failed … :1278 »).
bool resolve_ipv4(const char* host, IPAddress* out) {
  addrinfo hints = {};
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;
  addrinfo* found = nullptr;
  if (getaddrinfo(host, nullptr, &hints, &found) != 0 || found == nullptr) return false;
  const sockaddr_in* address = reinterpret_cast<const sockaddr_in*>(found->ai_addr);
  *out = IPAddress((uint32_t)address->sin_addr.s_addr);
  freeaddrinfo(found);
  return true;
}

}  // namespace

WokwiTls::WokwiTls() { mbedtls_x509_crt_init(&ca_); }

WokwiTls::~WokwiTls() {
  stop();
  mbedtls_x509_crt_free(&ca_);
}

void WokwiTls::remember(int code, const char* where) {
  last_code_ = code;
  char text[96] = "";
  const char* known = known_error(code);
  if (known) {
    snprintf(text, sizeof(text), "%s", known);
  } else {
    mbedtls_strerror(code, text, sizeof(text));
  }
  snprintf(error_, sizeof(error_), "%s : %s (-0x%04X)", where, text[0] ? text : "erreur", (unsigned)-code);
}

void WokwiTls::release() {
  if (setup_) {
    mbedtls_ssl_free(&ssl_);
    mbedtls_ssl_config_free(&conf_);
    setup_ = false;
  }
  open_ = false;
}

int WokwiTls::connect(IPAddress, uint16_t) {
  snprintf(error_, sizeof(error_), "adresse IP sans nom : TLS impossible (SNI et certificat)");
  return 0;
}

int WokwiTls::connect(const char* host, uint16_t port) {
  bool rsa_only = rsa_only_;
  for (int attempt = 1; attempt <= 2; ++attempt) {
    stop();
    error_[0] = '\0';
    last_code_ = 0;
    uint32_t started = millis();
    bool ok = handshake(host, port, rsa_only);
    Serial.printf("[TLS] négociation %s en %.1f s (%s)\n", ok ? "réussie" : "échouée",
                  (millis() - started) / 1000.0, rsa_only ? "suites RSA, calcul léger" : "suites par défaut");
    if (ok) {
      Serial.printf("[TLS] suite : %s\n", mbedtls_ssl_get_ciphersuite(&ssl_));
      return 1;
    }
    Serial.printf("[TLS] %s\n", error_);
    stop();
    if (!network_cut(last_code_) || attempt == 2) break;
    Serial.println("[TLS] coupure réseau pendant la négociation : nouvel essai immédiat");
  }
  // Seul un REFUS du serveur (alerte TLS) fait changer de suites pour la tentative suivante ;
  // une coupure réseau, un délai ou un échec DNS / TCP gardent les suites RSA légères.
  if (last_code_ == MBEDTLS_ERR_SSL_FATAL_ALERT_MESSAGE) rsa_only_ = !rsa_only;
  return 0;
}

bool WokwiTls::handshake(const char* host, uint16_t port, bool rsa_only) {
  if (!ca_loaded_) {
    if (!ca_pem_) {
      snprintf(error_, sizeof(error_), "aucune autorité de certification chargée");
      return false;
    }
    int code = mbedtls_x509_crt_parse(&ca_, reinterpret_cast<const unsigned char*>(ca_pem_), strlen(ca_pem_) + 1);
    if (code < 0) {
      remember(code, "certificats racine illisibles");
      return false;
    }
    ca_loaded_ = true;
  }
  // DNS puis TCP, séparés : le message dit laquelle des deux étapes échoue.
  IPAddress address;
  uint32_t step = millis();
  if (!resolve_ipv4(host, &address)) {
    snprintf(error_, sizeof(error_), "résolution DNS de %s impossible", host);
    return false;
  }
  Serial.printf("[TLS] %s = %s (DNS %.1f s)\n", host, address.toString().c_str(), (millis() - step) / 1000.0);
  step = millis();
  if (!tcp.connect(address, port)) {
    snprintf(error_, sizeof(error_), "connexion TCP à %s:%u impossible (%.1f s)", address.toString().c_str(),
             (unsigned)port, (millis() - step) / 1000.0);
    return false;
  }
  mbedtls_ssl_init(&ssl_);
  mbedtls_ssl_config_init(&conf_);
  setup_ = true;
  int code = mbedtls_ssl_config_defaults(&conf_, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM,
                                         MBEDTLS_SSL_PRESET_DEFAULT);
  if (code != 0) {
    remember(code, "configuration TLS");
    return false;
  }
#if MBEDTLS_VERSION_NUMBER >= 0x03020000
  mbedtls_ssl_conf_max_tls_version(&conf_, MBEDTLS_SSL_VERSION_TLS1_2);  // suites ci-dessus : TLS 1.2
#else
  mbedtls_ssl_conf_max_version(&conf_, MBEDTLS_SSL_MAJOR_VERSION_3, MBEDTLS_SSL_MINOR_VERSION_3);
#endif
  mbedtls_ssl_conf_authmode(&conf_, MBEDTLS_SSL_VERIFY_REQUIRED);  // certificat toujours vérifié
  mbedtls_ssl_conf_ca_chain(&conf_, &ca_, nullptr);
  mbedtls_ssl_conf_rng(&conf_, random_bytes, nullptr);
  if (rsa_only) mbedtls_ssl_conf_ciphersuites(&conf_, kRsaSuites);
  code = mbedtls_ssl_setup(&ssl_, &conf_);
  if (code == 0) code = mbedtls_ssl_set_hostname(&ssl_, host);  // SNI + contrôle du nom
  if (code != 0) {
    remember(code, "préparation TLS");
    return false;
  }
  mbedtls_ssl_set_bio(&ssl_, &tcp, send_cb, recv_cb, nullptr);
  uint32_t deadline = millis() + kHandshakeTimeoutMs;
  while ((code = mbedtls_ssl_handshake(&ssl_)) != 0) {
    if (!retry(code)) {
      remember(code, "négociation");
      uint32_t flags = mbedtls_ssl_get_verify_result(&ssl_);
      if (flags != 0 && flags != (uint32_t)-1) {
        char reason[96] = "";
        mbedtls_x509_crt_verify_info(reason, sizeof(reason), "", flags);
        strncat(error_, " ; certificat : ", sizeof(error_) - strlen(error_) - 1);
        strncat(error_, reason, sizeof(error_) - strlen(error_) - 1);
      }
      return false;
    }
    if ((int32_t)(deadline - millis()) <= 0) {
      snprintf(error_, sizeof(error_), "négociation trop longue (plus de %lu s)",
               (unsigned long)(kHandshakeTimeoutMs / 1000));
      return false;
    }
    delay(2);  // rend la main (Wi-Fi, autres tâches)
  }
  open_ = true;
  return true;
}

size_t WokwiTls::write(const uint8_t* buffer, size_t size) {
  if (!open_) return 0;
  size_t sent = 0;
  uint32_t deadline = millis() + kWriteTimeoutMs;
  while (sent < size) {
    int code = mbedtls_ssl_write(&ssl_, buffer + sent, size - sent);
    if (code > 0) {
      sent += (size_t)code;
      continue;
    }
    if (!retry(code) || (int32_t)(deadline - millis()) <= 0) {
      remember(code, "envoi");
      stop();
      return sent;
    }
    delay(2);
  }
  return sent;
}

// Données déchiffrées gardées dans rx_ : available() ne fait jamais de lecture « à vide »
// (mbedtls_ssl_read(…, NULL, 0)), cas limite fragile avec les tampons dynamiques d'ESP-IDF.
bool WokwiTls::fill() {
  if (rx_start_ < rx_end_) return true;
  if (!open_) return false;
  rx_start_ = rx_end_ = 0;
  if (mbedtls_ssl_get_bytes_avail(&ssl_) == 0 && tcp.available() <= 0) return false;
  int code = mbedtls_ssl_read(&ssl_, rx_, sizeof(rx_));
  if (code > 0) {
    rx_end_ = (size_t)code;
    return true;
  }
  if (retry(code)) return false;  // enregistrement incomplet : la suite arrive
  if (code != MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY && code != 0) remember(code, "réception");
  open_ = false;  // fin de connexion (close_notify) ou erreur
  return false;
}

int WokwiTls::available() {
  fill();
  return (int)(rx_end_ - rx_start_);
}

int WokwiTls::read(uint8_t* buffer, size_t size) {
  if (size == 0 || !fill()) return -1;
  size_t count = rx_end_ - rx_start_;
  if (count > size) count = size;
  memcpy(buffer, rx_ + rx_start_, count);
  rx_start_ += count;
  return (int)count;
}

int WokwiTls::read() {
  uint8_t value;
  return read(&value, 1) == 1 ? value : -1;
}

uint8_t WokwiTls::connected() {
  if (rx_start_ < rx_end_) return 1;  // reste à lire, même si l'autre bout a fermé
  if (!open_) return 0;
  return tcp.connected() || mbedtls_ssl_get_bytes_avail(&ssl_) > 0;
}

void WokwiTls::stop() {
  if (open_) mbedtls_ssl_close_notify(&ssl_);
  release();
  tcp.stop();
  rx_start_ = rx_end_ = 0;
}

}  // namespace vse
#endif
