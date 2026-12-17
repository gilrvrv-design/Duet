// wifi_check: lists the Wi-Fi networks the board can see, then tries to join one.
// Put the Wi-Fi's name and password below. Serial Monitor at 115200.
// The board only sees 2.4 GHz networks: a network missing from the list cannot be joined.

#include <WiFi.h>

const char WIFI_NAME[] = "your Wi-Fi name";
const char WIFI_PASSWORD[] = "your Wi-Fi password";

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  int found = WiFi.scanNetworks();
  Serial.printf("wifi_check: the board sees %d networks\n", found);
  bool listed = false;
  for (int i = 0; i < found; i++) {
    Serial.printf("  \"%s\"  signal %d\n", WiFi.SSID(i).c_str(), WiFi.RSSI(i));
    listed = listed || WiFi.SSID(i) == WIFI_NAME;
  }
  if (!listed) {
    Serial.printf("\"%s\" is not in the list: wrong name, or a 5 GHz network\n", WIFI_NAME);
    return;
  }
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) delay(500);
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("Joined. Address %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("The name is right but it did not join: most likely the password");
  }
}

void loop() {}
