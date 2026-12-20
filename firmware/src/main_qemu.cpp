// The firmware for Espressif's QEMU ESP32 emulator (pio run -e qemu): the real core on
// the real chip's CPU, clock and serial port, with the simulated hardware of the native
// tests instead of motor, solenoid and LED drivers, which QEMU does not emulate.
//
// The Hub talks to it over the serial port, one JSON message per line, exactly as to the
// rig. Lines starting with '#' report what the simulated hardware did (duet_report_hal.hpp).
#include <Arduino.h>
#include <esp_timer.h>

#include "board.h"  // boards/qemu
#include "identity.h"
#include "rig.h"
#include "rig_instrument.h"
#include "duet_player.hpp"
#include "duet_instruments.hpp"
#include "duet_report_hal.hpp"
#include "serial_link.h"

namespace {

int64_t now_us() { return esp_timer_get_time(); }


class SerialSink : public duet::Sink {
 public:
  void send(const char* json) override { Serial.println(json); }
};

duet::ReportingHal hal([](const char* line) { Serial.println(line); });
SerialSink link;
duet::Instruments instruments(hal, link, BOARD_CHANNELS);
duet::MemorySetlist setlist;  // QEMU: songs in RAM; the rig keeps them in flash
duet::Player player(instruments, setlist, link, IDENTITY);

}  // namespace

void setup() {
  Serial.begin(115200);
  hal.now_us = now_us();
  // What the simulated microphone hears: on the heap, as on the piano's controller
  // (main.cpp), as the ears do not fit in static RAM beside the rest.
  instruments.install_ears(*new duet::Hearing(RIG_INSTRUMENT));
  hal.set_position(SIM_START_STEPS);  // the Hub asks for the greeting when it connects (greet)
  // In QEMU, a byte that arrives while the chip is still booting crashes the emulated
  // chip (a real one ignores it), so the test harness waits for this line first.
  Serial.println("# duet: ready");
}

void loop() {
  int64_t t = now_us();
  hal.now_us = t;
  read_serial(player, t);
  player.poll(t);
}
