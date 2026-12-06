// The xylophone demo (pio run -e xylophone-demo): the carriage homes, then plays the
// short song in demo_song.h, alone. For showing and debugging the xylophone only: no
// Wi-Fi, no Hub, no stored songs. The demo itself is in the core (duet::XylophoneDemo,
// which the native tests run on a simulated carriage); this file gives it the hardware.
//
// Start or stop it with the play button, or from the Serial Monitor (115200 baud):
//   p  play the song, or stop it        h  home only
// Every step and every fault is printed there.
#include <Arduino.h>
#include <esp_timer.h>

#include "xylophone_pins.h"  // from boards/<name>/, chosen by the PlatformIO environment
#include "demo_song.h"
#include "esp32_carriage.h"
#include "play_button.h"
#include "duet_xylophone_demo.hpp"

namespace {

int64_t now_us() { return esp_timer_get_time(); }

class SerialLog : public duet::DemoLog {
 public:
  void line(const char* text) override { Serial.printf("demo: %s\n", text); }
};

Esp32Carriage<duet::CarriageHal> hal;
PlayButton button;
SerialLog serial_log;
const duet::Config config = demo_config();
duet::XylophoneDemo demo(hal, serial_log, config, DEMO_SONG);

}  // namespace

void setup() {
  Serial.begin(115200);
  hal.begin_carriage();
  button.begin();
  serial_log.line("the xylophone demo. Play button or p: play / stop. h: home.");
}

void loop() {
  int64_t now = now_us();
  int key = Serial.read();
  if (key == 'p' || button.pressed()) demo.toggle(now);
  if (key == 'h') demo.home_only(now);
  demo.poll(now);
}
