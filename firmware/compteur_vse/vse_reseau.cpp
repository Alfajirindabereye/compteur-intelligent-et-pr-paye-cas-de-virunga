#include "config.h"  // en premier : choix du modem pour TinyGSM

#include "vse_reseau.h"

#include "certificats.h"
#include "vse_protocole.h"

#ifdef VSE_WOKWI
#include <WiFi.h>
#include "vse_tls_wokwi.h"
#else
#include <SSLClient.h>
#include <TinyGsmClient.h>
#endif

namespace vse {

namespace {

const size_t kResponseCapacity = 8192;
char response[kResponseCapacity];

#ifdef VSE_WOKWI
WiFiClient plain_client;
WokwiTls secure_client;  // TLS allégé pour l'émulation (vse_tls_wokwi.h)
#else
HardwareSerial gsm_serial(2);
TinyGsm modem(gsm_serial);
TinyGsmClient tcp_client(modem, 0);    // socket 0 : échanges avec le serveur
TinyGsmClient clock_client(modem, 1);  // socket 1 : requête datée sur le port 80 (secours)
SSLClient secure_client(&tcp_client);
#endif

Client& server_client() {
#if VSE_USE_TLS
  return secure_client;
#elif defined(VSE_WOKWI)
  return plain_client;
#else
  return tcp_client;
#endif
}

// Ligne terminée par \n (sans \r), lue avant `deadline`. Faux si délai dépassé.
bool read_line(Client& client, char* out, size_t capacity, uint32_t deadline) {
  size_t used = 0;
  while ((int32_t)(deadline - millis()) > 0) {
    if (!client.available()) {
      if (!client.connected()) return false;
      delay(5);
      continue;
    }
    char character = (char)client.read();
    if (character == '\n') {
      out[used] = '\0';
      return true;
    }
    if (character != '\r' && used + 1 < capacity) out[used++] = character;
  }
  return false;
}

size_t read_exact(Client& client, char* out, size_t length, uint32_t deadline) {
  size_t got = 0;
  while (got < length && (int32_t)(deadline - millis()) > 0) {
    int available = client.available();
    if (available <= 0) {
      if (!client.connected()) break;
      delay(5);
      continue;
    }
    int read = client.read(reinterpret_cast<uint8_t*>(out + got), min((size_t)available, length - got));
    if (read > 0) got += (size_t)read;
  }
  return got;
}

#ifndef VSE_WOKWI
// « Date: Sat, 05 Dec 2026 14:00:00 GMT » -> ms depuis 1970 (0 si illisible).
int64_t parse_http_date(const char* value) {
  static const char* kMonths = "JanFebMarAprMayJunJulAugSepOctNovDec";
  int day, year, hour, minute, second;
  char month_name[4] = {0};
  if (sscanf(value, "%*3s, %d %3s %d %d:%d:%d", &day, month_name, &year, &hour, &minute, &second) != 6) return 0;
  const char* found = strstr(kMonths, month_name);
  if (!found || strlen(month_name) != 3) return 0;
  char iso[40];
  snprintf(iso, sizeof(iso), "%04d-%02d-%02dT%02d:%02d:%02dZ", year, (int)((found - kMonths) / 3 + 1), day, hour,
           minute, second);
  int64_t epoch = 0;
  return parse_timestamp(iso, &epoch) ? epoch : 0;
}
#endif

#ifdef VSE_WOKWI
// WiFi.begin une seule fois, puis attente SANS relance : la connexion émulée peut prendre
// plus de 30 s quand la simulation ralentit, et chaque relance la recommençait de zéro
// (« inactif » en boucle). Ce n'est qu'après 120 s sans succès : disconnect, puis begin.
const uint32_t kWifiTimeoutMs = 120000;
const uint32_t kWifiReportMs = 10000;  // message d'attente toutes les 10 s

const char* wifi_status_text(wl_status_t status) {
  switch (status) {
    case WL_IDLE_STATUS: return "inactif";
    case WL_NO_SSID_AVAIL: return "Wokwi-GUEST introuvable";
    case WL_SCAN_COMPLETED: return "recherche terminée";
    case WL_CONNECTED: return "connecté";
    case WL_CONNECT_FAILED: return "connexion refusée";
    case WL_CONNECTION_LOST: return "connexion perdue";
    case WL_DISCONNECTED: return "déconnecté";
    default: return "état inconnu";
  }
}

void start_wifi() {
  Serial.println("[RESEAU] WiFi.begin(\"Wokwi-GUEST\", canal 6)...");
  WiFi.begin("Wokwi-GUEST", "", 6);  // point d'accès du simulateur Wokwi
  Serial.printf("[RESEAU] WiFi.begin terminé, attente de la connexion (%lu s au plus)\n",
                (unsigned long)(kWifiTimeoutMs / 1000));
}
#endif

}  // namespace

void Network::begin() {
#ifdef VSE_WOKWI
  Serial.println("[RESEAU] préparation du Wi-Fi (mode station)");
  WiFi.mode(WIFI_STA);
  // Pas de veille du modem Wi-Fi : en veille, chaque réponse attend le prochain réveil de
  // l'antenne (latence, et connexions qui tombent sur l'émulateur). Reconnexion automatique
  // du pilote après une coupure, sans attendre la relance des 120 s.
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  start_wifi();
  wifi_started_ms_ = last_report_ms_ = millis();
  configTime(0, 0, "pool.ntp.org", "time.google.com");
#if VSE_USE_TLS
  secure_client.setCACert(VSE_CA_CERT);
  Serial.printf("[RESEAU] serveur https://%s:%d (TLS)\n", VSE_SERVER_HOST, VSE_SERVER_PORT);
#else
  Serial.printf("[RESEAU] serveur http://%s:%d (sans TLS)\n", VSE_SERVER_HOST, VSE_SERVER_PORT);
#endif
#else
  gsm_serial.begin(GSM_BAUD, SERIAL_8N1, PIN_GSM_RX, PIN_GSM_TX);
  delay(3000);  // démarrage du SIM800L
  modem.restart();
  modem.sendAT("+CLTS=1");  // heure du réseau mobile (NITZ) gardée par le modem
  modem.waitResponse();
  secure_client.setCACert(VSE_CA_CERT);
  secure_client.setHandshakeTimeout(30);  // TLS sur 2G : plusieurs secondes
#endif
}

bool Network::ensure_connected() {
#ifdef VSE_WOKWI
  wl_status_t status = WiFi.status();
  bool now_connected = status == WL_CONNECTED;
  if (now_connected != connected_) {  // changement d'état annoncé une fois (diagnostic Wokwi)
    if (now_connected) {
      Serial.printf("[RESEAU] Wi-Fi Wokwi-GUEST connecté en %.1f s, adresse %s\n",
                    (millis() - wifi_started_ms_) / 1000.0, WiFi.localIP().toString().c_str());
    } else {
      Serial.printf("[RESEAU] Wi-Fi perdu (%s)\n", wifi_status_text(status));
      wifi_started_ms_ = last_report_ms_ = millis();
    }
  }
  connected_ = now_connected;
  if (!connected_) {
    // Jamais d'attente muette : un message toutes les 10 s ; relance seulement après 120 s.
    uint32_t waited = millis() - wifi_started_ms_;
    if (waited >= kWifiTimeoutMs) {
      Serial.printf("[RESEAU] pas de Wi-Fi après %lu s (%s, code %d) : nouvel essai\n",
                    (unsigned long)(waited / 1000), wifi_status_text(status), (int)status);
      WiFi.disconnect();
      delay(1000);  // laisse le pilote Wi-Fi terminer la déconnexion avant le nouveau begin
      start_wifi();
      wifi_started_ms_ = last_report_ms_ = millis();
    } else if (millis() - last_report_ms_ >= kWifiReportMs) {
      last_report_ms_ = millis();
      Serial.printf("[RESEAU] attente du Wi-Fi : %lu s / %lu s (%s)\n", (unsigned long)(waited / 1000),
                    (unsigned long)(kWifiTimeoutMs / 1000), wifi_status_text(status));
    }
  }
  return connected_;
#else
  if (modem.isGprsConnected()) {
    connected_ = true;
    return true;
  }
  connected_ = false;
  if (last_attempt_ms_ && millis() - last_attempt_ms_ < NETWORK_RETRY_MS) return false;
  last_attempt_ms_ = millis();
  if (!modem.isNetworkConnected() && !modem.waitForNetwork(20000L)) return false;
  if (!modem.gprsConnect(VSE_APN, VSE_APN_USER, VSE_APN_PASSWORD)) return false;
  connected_ = true;
  return true;
#endif
}

int Network::signal_percent() {
#ifdef VSE_WOKWI
  if (WiFi.status() != WL_CONNECTED) return 0;
  return constrain(2 * (WiFi.RSSI() + 100), 0, 100);
#else
  int quality = modem.getSignalQuality();  // 0..31, 99 = inconnu
  return (quality <= 0 || quality == 99) ? 0 : min(100, quality * 100 / 31);
#endif
}

int64_t Network::network_time_ms() {
#ifdef VSE_WOKWI
  time_t now = time(nullptr);
  return now > 1700000000 ? (int64_t)now * 1000 : 0;  // NTP du Wi-Fi
#else
  int year, month, day, hour, minute, second;
  float zone = 0;
  for (int attempt = 0; attempt < 2; ++attempt) {
    if (modem.getNetworkTime(&year, &month, &day, &hour, &minute, &second, &zone) && year >= 2025) {
      // Heure locale du réseau + fuseau (quarts d'heure) -> UTC.
      int offset = (int)(zone * 60.0f);
      char iso[64];
      snprintf(iso, sizeof(iso), "%04d-%02d-%02dT%02d:%02d:%02d%c%02d:%02d", year, month, day, hour, minute, second,
               offset < 0 ? '-' : '+', abs(offset) / 60, abs(offset) % 60);
      int64_t epoch = 0;
      if (parse_timestamp(iso, &epoch)) return epoch;
    }
    if (attempt == 0 && !modem.NTPServerSync("pool.ntp.org", 0)) break;  // NTP par le modem, puis relecture
  }
  // Dernier recours : en-tête Date de la redirection HTTP de Caddy (port 80, en clair). Sert
  // seulement à dater la vérification du certificat ; l'heure fine vient ensuite du serveur.
  if (!clock_client.connect(VSE_SERVER_HOST, 80)) return 0;
  clock_client.printf("HEAD / HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n", VSE_SERVER_HOST);
  char line[128];
  int64_t found = 0;
  uint32_t deadline = millis() + 15000;
  while (read_line(clock_client, line, sizeof(line), deadline) && line[0]) {
    if (strncasecmp(line, "Date:", 5) == 0) found = parse_http_date(line + 5 + strspn(line + 5, " "));
  }
  clock_client.stop();
  return found;
#endif
}

bool Network::open_connection() {
  Client& client = server_client();
  if (client.connected()) {
#ifdef VSE_WOKWI
    Serial.println("[HTTP] connexion déjà ouverte réutilisée (keep-alive)");
#endif
    return true;
  }
  client.stop();
  // En TLS, mbedTLS vérifie les dates du certificat avec l'heure du système, réglée par
  // compteur_vse.ino dès que l'heure est connue (réseau mobile, NTP ou serveur).
#if defined(VSE_WOKWI) && !VSE_USE_TLS
  // Wokwi en HTTP simple (tunnel ngrok gratuit : il coupe toute négociation TLS de plus de
  // 2 s, et l'ESP32 émulé en met plus). DNS par getaddrinfo : WiFiClient::connect(nom)
  // passerait par hostByName, qui fait planter l'ESP32 sous ESP-IDF 5 (verrou lwIP).
  IPAddress address;
  uint32_t step = millis();
  if (!resolve_ipv4(VSE_SERVER_HOST, &address)) {
    Serial.printf("[RESEAU] résolution DNS de %s impossible\n", VSE_SERVER_HOST);
    return false;
  }
  Serial.printf("[HTTP] %s = %s (DNS %.1f s), connexion sans TLS (démonstration)\n", VSE_SERVER_HOST,
                address.toString().c_str(), (millis() - step) / 1000.0);
  if (plain_client.connect(address, VSE_SERVER_PORT) == 1) return true;
  Serial.printf("[RESEAU] connexion TCP à %s:%d impossible\n", address.toString().c_str(), VSE_SERVER_PORT);
  return false;
#else
  if (client.connect(VSE_SERVER_HOST, VSE_SERVER_PORT) == 1) return true;
#endif
#if defined(VSE_WOKWI) && VSE_USE_TLS
  const char* reason = secure_client.last_error();
  Serial.printf("[RESEAU] connexion à %s:%d impossible : %s\n", VSE_SERVER_HOST, VSE_SERVER_PORT,
                reason[0] ? reason : "pas de réponse");
#else
  Serial.printf("[RESEAU] connexion à %s:%d impossible\n", VSE_SERVER_HOST, VSE_SERVER_PORT);
#endif
  return false;
}

HttpResult Network::post(const char* path, const char* body, size_t length, const char* signature) {
  if (release_) release_();  // le clavier et la mesure continuent pendant l'échange
  // Connexion keep-alive réutilisée : le tunnel ou le serveur a pu la fermer pendant le
  // silence sans que le compteur le sache. Sans réponse, on réessaie AUSSITÔT sur une
  // connexion neuve, au lieu d'attendre l'envoi suivant (mesures en retard, « hors ligne »).
  bool reused = server_client().connected();
  HttpResult result = exchange(path, body, length, signature);
  if (result.status == 0 && reused) {
    Serial.println("[HTTP] connexion gardée ouverte devenue muette : nouvel essai sur une connexion neuve");
    result = exchange(path, body, length, signature);
  }
  if (acquire_) acquire_();
  return result;
}

HttpResult Network::exchange(const char* path, const char* body, size_t length, const char* signature) {
  HttpResult result = {0, response, 0};
  response[0] = '\0';
  Client& client = server_client();
  bool ok = open_connection();
  if (ok) {
    char head[384];
    int head_length = snprintf(head, sizeof(head),
                               "POST %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: compteur-vse/%s\r\n"
                               "Content-Type: application/json\r\nX-Virunga-Signature: %s\r\n"
                               "Content-Length: %u\r\nConnection: keep-alive\r\n\r\n",
                               path, VSE_SERVER_HOST, kFirmwareVersion, signature, (unsigned)length);
    size_t head_sent = client.write(reinterpret_cast<const uint8_t*>(head), head_length);
    ok = head_sent == (size_t)head_length;
    // Corps envoyé par morceaux : le tampon d'émission du modem est petit.
    size_t body_sent = 0;
    while (ok && body_sent < length) {
      size_t piece = min((size_t)1024, length - body_sent);
      size_t written = client.write(reinterpret_cast<const uint8_t*>(body + body_sent), piece);
      body_sent += written;
      ok = written == piece;
    }
    // Diagnostic : ce qui est vraiment parti (en-têtes + corps), pour savoir si la requête est complète.
    Serial.printf("[HTTP] POST %s : %u/%u octets envoyés (en-têtes %u/%d, corps %u/%u)%s\n", path,
                  (unsigned)(head_sent + body_sent), (unsigned)(head_length + length), (unsigned)head_sent,
                  head_length, (unsigned)body_sent, (unsigned)length, ok ? "" : " : ENVOI INCOMPLET");
#if defined(VSE_WOKWI) && VSE_USE_TLS
    if (!ok && secure_client.last_error()[0]) Serial.printf("[HTTP] cause : %s\n", secure_client.last_error());
#endif
  }
  uint32_t started = millis();
  uint32_t deadline = started + HTTP_TIMEOUT_MS;
  char line[192];
  bool got_line = ok && read_line(client, line, sizeof(line), deadline);
  if (got_line) Serial.printf("[HTTP] réponse en %.1f s : %s\n", (millis() - started) / 1000.0, line);
  if (got_line && sscanf(line, "HTTP/1.%*d %d", &result.status) == 1) {
    long content_length = -1;
    bool chunked = false, close_after = false;
    while (read_line(client, line, sizeof(line), deadline) && line[0]) {
      // En-têtes qui disent QUI répond : Cloudflare seul (Server: cloudflare, sans Allow) ou Django.
      static const char* const kShown[] = {"Server:", "CF-RAY:", "Content-Type:", "Content-Length:",
                                           "Transfer-Encoding:", "Connection:", "Allow:"};
      for (const char* name : kShown) {
        if (strncasecmp(line, name, strlen(name)) == 0) Serial.printf("[HTTP]   %s\n", line);
      }
      if (strncasecmp(line, "Content-Length:", 15) == 0) content_length = atol(line + 15);
      if (strncasecmp(line, "Transfer-Encoding:", 18) == 0 && strstr(line, "chunked")) chunked = true;
      if (strncasecmp(line, "Connection:", 11) == 0 && strstr(line, "close")) close_after = true;
    }
    if (chunked) {
      while (read_line(client, line, sizeof(line), deadline)) {
        size_t size = strtoul(line, nullptr, 16);
        if (size == 0) {
          read_line(client, line, sizeof(line), deadline);
          break;
        }
        size_t room = kResponseCapacity - 1 - result.length;
        size_t got = read_exact(client, response + result.length, min(size, room), deadline);
        result.length += got;
        if (got < size) {  // réponse trop longue : la suite est lue puis ignorée
          char skip[64];
          size_t rest = size - got;
          while (rest > 0) {
            size_t read = read_exact(client, skip, min(rest, sizeof(skip)), deadline);
            if (read == 0) break;
            rest -= read;
          }
        }
        read_line(client, line, sizeof(line), deadline);  // fin du morceau
      }
    } else if (content_length >= 0) {
      size_t wanted = min((size_t)content_length, kResponseCapacity - 1);
      result.length = read_exact(client, response, wanted, deadline);
      if ((long)result.length < content_length) close_after = true;
    } else {
      close_after = true;
    }
    response[result.length] = '\0';
    if (close_after) client.stop();
    // Refus du serveur : motif affiché (un 400 « trop ancien » au démarrage est normal : il donne l'heure).
    if (result.status >= 400) Serial.printf("[SERVEUR] HTTP %d : %.200s\n", result.status, response);
  } else {
    // Pas de réponse exploitable : la cause est affichée, puis la connexion repart de zéro.
    if (got_line) {
      Serial.println("[HTTP] première ligne illisible (pas « HTTP/1.x code »)");
    } else if (ok) {
      bool still_open = client.connected();
      Serial.printf("[HTTP] aucune réponse après %.1f s : %s\n", (millis() - started) / 1000.0,
                    still_open ? "délai dépassé, connexion encore ouverte" : "connexion fermée par l'autre bout");
#if defined(VSE_WOKWI) && VSE_USE_TLS
      if (secure_client.last_error()[0]) Serial.printf("[HTTP] cause : %s\n", secure_client.last_error());
#endif
    }
    result.status = 0;
    client.stop();
  }
  return result;
}

}  // namespace vse
