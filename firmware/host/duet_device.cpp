// The firmware as a Linux process: the same core, serial framing and stubbed hardware as
// the QEMU build, on a real-time clock, with the serial link carried over TCP. The Hub
// connects with tcp://127.0.0.1:<port>, exactly as to QEMU or a rig on a serial bridge.
//
//   duet_device [--port N] [--http-port N] [--clock-offset-us N] [--start-steps N]
//               [--carriage ID]  (the instrument its carriage plays; the rig's own if not given)
//
// Port 0 picks a free port. The first stdout line is "listening <port>" (the serial
// link), the second "http <port>" (the device API and web app, as on the ESP32). Lines starting
// with '#' report what the stubbed hardware did (duet_report_hal.hpp). One Hub at a time;
// the device keeps its state (and its stored songs) between connections, like a powered
// rig. A line "press" on stdin presses the play button.
//
// Wi-Fi settings are kept in RAM. With none saved the device reports its setup network,
// as an ESP32 does on first boot; saving a network stands for the restart that joins it,
// and saving the piano, or the bottles' places, for the restart that takes them up.
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <functional>
#include <string>
#include <vector>

#include "board.h"  // boards/native
#include "identity.h"
#include "rig.h"
#include "rig_instrument.h"
#include "duet_panel.hpp"
#include "duet_player.hpp"
#include "duet_instruments.hpp"
#include "duet_line_reader.hpp"
#include "duet_report_hal.hpp"
#include "http_server.hpp"
#ifdef DUET_ORCHESTRATOR_LITE
#include "rig_orchestrator.h"  // the optional Orchestrator Lite
#endif
#include "web_assets.h"  // generated from firmware/web/ (tools/embed_web.py)

namespace {

int64_t clock_offset_us = 987654321;  // the device clock is not the Hub's: sync must work
int client = -1;

int64_t now_us() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return ts.tv_sec * 1000000LL + ts.tv_nsec / 1000 + clock_offset_us;
}

void send_line(const char* line) {
  if (client < 0) return;
  std::string out = std::string(line) + "\n";
  if (send(client, out.data(), out.size(), 0) < 0) {
    close(client);
    client = -1;
  }
}

// What the stubbed hardware did: to the Hub's console, and to stdout, so it can be seen
// when no Hub is connected (playing from memory).
void report(const char* line) {
  std::printf("%s\n", line);
  std::fflush(stdout);
  send_line(line);
}

struct SocketSink : duet::Sink {
  void send(const char* json) override { send_line(json); }
};

struct Options {
  int port = 0;
  int http_port = 0;
  int32_t start_steps = SIM_START_STEPS;
  const char* carriage = nullptr;
};

Options options(int argc, char** argv) {
  Options o;
  for (int i = 1; i + 1 < argc; i += 2) {
    std::string flag = argv[i];
    if (flag == "--port") o.port = std::atoi(argv[i + 1]);
    else if (flag == "--http-port") o.http_port = std::atoi(argv[i + 1]);
    else if (flag == "--clock-offset-us") clock_offset_us = std::atoll(argv[i + 1]);
    else if (flag == "--start-steps") o.start_steps = std::atoi(argv[i + 1]);
    else if (flag == "--carriage") o.carriage = argv[i + 1];
  }
  return o;
}

// The device API and the web app, as the ESP32 serves them.
// `restart`: what a restart the answer asks for changes.
HttpReply serve(duet::Panel& panel, const std::function<void()>& restart, int64_t now,
                const std::string& method, const std::string& path, const std::string& query,
                const HttpServer::Headers& headers, const std::string& body) {
  auto header = [&headers](const char* name) {
    auto given = headers.find(name);
    return given == headers.end() ? std::string() : given->second;
  };
  const duet::Caller caller{header("x-duet-pin"), header("origin"), header("host")};
  switch (duet::route(method.c_str(), path.c_str())) {
    case duet::Route::Upload: {  // whole here; the ESP32 streams it
      duet::Response r = panel.begin_upload(path.c_str(), query_param(query, "title"), caller, now);
      if (r.status == 200) {
        panel.upload_data(body.data(), body.size());
        r = panel.end_upload();
      }
      return HttpReply{r.status, "application/json", r.body};
    }
    case duet::Route::Api: {
      duet::Response r = panel.handle(method.c_str(), path.c_str(), body.c_str(), caller, now);
      if (r.restart) restart();
      return HttpReply{r.status, "application/json", r.body};
    }
    case duet::Route::WebApp:
      break;
  }
  const duet::WebAsset* asset = duet::find_asset(duet::kWebAssets, path.c_str());
  if (asset == nullptr) return HttpReply{404, "text/plain", "not found"};
  return HttpReply{200, asset->type,
                   std::string(reinterpret_cast<const char*>(asset->gzip), asset->size), true};
}

void accept_hub(int server) {
  int fd = accept(server, nullptr, nullptr);
  if (client >= 0) {
    close(fd);  // one Hub at a time, like the rig
    return;
  }
  client = fd;
  int yes = 1;
  setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof yes);  // greets when asked
}

// All the Hub has sent, to its end if it hung up: a Hub that writes its last lines and
// hangs up is gone after one read, so a Hub connecting meanwhile is let in.
void read_hub(duet::LineReader& reader, duet::Player& player, int64_t now) {
  char buf[512];
  for (;;) {
    ssize_t n = recv(client, buf, sizeof buf, MSG_DONTWAIT);
    if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return;  // all read
    if (n <= 0) {
      close(client);
      client = -1;
      return;
    }
    for (ssize_t i = 0; i < n; ++i) reader.feed(buf[i], player, now);
  }
}

// stdin: a line "press" presses the play button.
struct Console {
  bool open = true;
  std::string line;

  void read(duet::Player& player, int64_t now) {
    char c;
    if (::read(STDIN_FILENO, &c, 1) != 1) {
      open = false;  // end of input: no more button presses
    } else if (c != '\n') {
      line += c;
    } else {
      if (line == "press") player.button(now);
      line.clear();
    }
  }
};

// The board's identity, the instrument its carriage plays here (--carriage) named in it: the
// Hub plays it as no other.
duet::Identity simulated_identity() {
  duet::Identity identity = IDENTITY;
  identity.profile = RIG_INSTRUMENT.id;
  return identity;
}

// The firmware's objects, wired as the ESP32's sketch wires them: the stubbed hardware,
// the instruments and their player, its setlist and settings in RAM, and the device API
// (with the optional Orchestrator Lite).
struct Device {
  duet::ReportingHal hal{report};
  SocketSink sink;
  duet::MemorySettingsStore settings{PIANO};  // nothing saved yet
  duet::Config config = configured(settings);
  duet::Instruments instruments{hal, sink, BOARD_CHANNELS, config};
  duet::MemorySetlist setlist;
  duet::Player player{instruments, setlist, sink, simulated_identity()};
  duet::Panel panel{player, settings};
#ifdef DUET_ORCHESTRATOR_LITE
  duet::KeyboardInstrument piano_keys = duet::piano_keyboard(config.piano);
  duet::OrchestratorLite orchestrator = rig_orchestrator(player, piano_keys);
#endif

  Device() {
    static duet::Hearing ears(RIG_INSTRUMENT);  // what the simulated microphone hears
    instruments.install_ears(ears);
    panel.set_network(duet::Network::Setup);  // nothing saved yet
    if (instruments.finds_bottles()) hal.bottles = standing_bottles();
#ifdef DUET_ORCHESTRATOR_LITE
    panel.install_orchestrator(orchestrator);
#endif
  }

  // As if restarted: joined the saved network, the strip and its keys as saved.
  void restart() {
    panel.set_network(duet::Network::Station);
    instruments.set_piano(settings.load().piano);
    rig_carriage.place(settings.load().bottles);
#ifdef DUET_ORCHESTRATOR_LITE
    piano_keys = duet::piano_keyboard(settings.load().piano);
#endif
  }

  // The simulated rail's bottles: each a little further along than the file has it, as on
  // a real rig, and still over the striker there.
  static std::vector<int32_t> standing_bottles() {
    std::vector<int32_t> middles;
    for (size_t i = 0; i < RIG_INSTRUMENT.note_count; ++i)
      middles.push_back(RIG_INSTRUMENT.notes[i].steps + 400);  // 5 mm
    return middles;
  }

  static duet::Config configured(duet::MemorySettingsStore& saved) {
    duet::Config config = rig_config();
    config.piano = saved.load().piano;
    return config;
  }
};

// The device's loop: the Hub's link, the console and the web server, each read when it
// has something, and the player polled at least every 0.1 ms. It never returns.
[[noreturn]] void run(Device& device, int server, HttpServer& http) {
  duet::LineReader reader;
  Console console;
  for (;;) {
    fd_set fds;
    FD_ZERO(&fds);
    FD_SET(server, &fds);
    if (console.open) FD_SET(STDIN_FILENO, &fds);
    if (client >= 0) FD_SET(client, &fds);
    int top = std::max({server, client, http.watch(fds)});
    timeval wait{0, 100};  // poll the instruments at least every 0.1 ms
    select(top + 1, &fds, nullptr, nullptr, &wait);
    device.hal.now_us = now_us();

    // The Hub's link before a new Hub: one that hung up as another connected is gone
    // by the time the new one is let in (else it would be turned away as a second Hub).
    if (client >= 0 && FD_ISSET(client, &fds)) read_hub(reader, device.player, device.hal.now_us);
    if (FD_ISSET(server, &fds)) accept_hub(server);
    if (console.open && FD_ISSET(STDIN_FILENO, &fds)) console.read(device.player, device.hal.now_us);
    http.serve(fds);
    device.player.poll(device.hal.now_us);
  }
}

}  // namespace

int main(int argc, char** argv) {
  const Options opts = options(argc, argv);
  if (opts.carriage && !play_as(opts.carriage)) {
    std::fprintf(stderr, "no carriage instrument %s\n", opts.carriage);
    return 1;
  }
  std::signal(SIGPIPE, SIG_IGN);
  Device device;
  HttpServer http([&](const std::string& method, const std::string& path,
                      const std::string& query, const HttpServer::Headers& headers,
                      const std::string& body) {
    return serve(device.panel, [&device] { device.restart(); }, device.hal.now_us, method, path,
                 query, headers, body);
  });
  device.hal.now_us = now_us();
  Listener serial = listen_loopback(opts.port, 1, "duet_device");
  std::printf("listening %d\n", serial.port);
  device.panel.set_link("tcp://127.0.0.1:" + std::to_string(serial.port));
  std::printf("http %d\n", http.listen_on(opts.http_port));
  std::fflush(stdout);
  device.hal.set_position(opts.start_steps);  // reported: after the two lines that come first
  run(device, serial.fd, http);
}
