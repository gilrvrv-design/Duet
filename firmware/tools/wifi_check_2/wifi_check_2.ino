// wifi_check_2: lists the Wi-Fi networks the board can see, then tries to join one.
// Changed from wifi_check: the name and password come from home_wifi.h, and a failed
// join prints the reason the Wi-Fi gives. Serial Monitor at 115200.
// The board only joins 2.4 GHz networks with WPA2 (or WPA2/WPA3 mixed).

#include <WiFi.h>
#include <home_wifi.h>

volatile int lastReason = 0;  // why the last join attempt failed

const char* security(wifi_auth_mode_t mode) {
  switch (mode) {
    case WIFI_AUTH_OPEN: return "open";
    case WIFI_AUTH_WPA2_PSK: return "WPA2";
    case WIFI_AUTH_WPA_WPA2_PSK: return "WPA/WPA2";
    case WIFI_AUTH_WPA2_WPA3_PSK: return "WPA2/WPA3";
    case WIFI_AUTH_WPA3_PSK: return "WPA3 only: the board cannot join";
    case WIFI_AUTH_WPA2_ENTERPRISE: return "enterprise: the board cannot join";
    default: return "other";
  }
}

const char* meaning(int reason) {
  switch (reason) {
    case WIFI_REASON_NO_AP_FOUND: return "network not found";
    case WIFI_REASON_AUTH_FAIL:
    case WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT:
    case WIFI_REASON_HANDSHAKE_TIMEOUT: return "wrong password";
    case WIFI_REASON_ASSOC_FAIL: return "the router refused the board";
    case WIFI_REASON_BEACON_TIMEOUT: return "signal lost";
    default: return "other";
  }
}

void setup() {
  Serial.begin(115200);
  WiFi.onEvent([](arduino_event_id_t, arduino_event_info_t info) {
    lastReason = info.wifi_sta_disconnected.reason;
  }, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.mode(WIFI_STA);
  int found = WiFi.scanNetworks();
  Serial.printf("wifi_check_2: the board sees %d networks\n", found);
  bool listed = false;
  for (int i = 0; i < found; i++) {
    Serial.printf("  \"%s\"  signal %d  %s\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i),
                  security(WiFi.encryptionType(i)));
    listed = listed || WiFi.SSID(i) == WIFI_NAME;
  }
  if (!listed) {
    Serial.printf("\"%s\" is not in the list: wrong name, or a 5 GHz network\n", WIFI_NAME);
    return;
  }
  Serial.printf("Joining \"%s\" with a password of %d characters\n", WIFI_NAME,
                (int)strlen(WIFI_PASSWORD));
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) delay(500);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("Joined. Address %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.printf("Did not join: %s (reason %d)\n", meaning(lastReason), lastReason);
  }
}

void loop() {}
