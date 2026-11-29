// The setlist in the ESP32's flash (LittleFS): plans that survive power-off. One file
// per slot: the title ({"title":".."}), then one JSON line per command. A new plan is
// written to a temporary file and renamed over the old one only when complete: a failed
// upload never damages the stored plan.
#pragma once
#include <Arduino.h>
#include <LittleFS.h>

#include "duet_json.hpp"
#include "duet_setlist.hpp"

class FlashSetlist : public duet::Setlist {
 public:
  bool begin_fs() { return LittleFS.begin(true); }  // formats the partition on first use

  bool begin(int slot, const std::string& title) override {
    if (slot < 0 || slot >= duet::kSetlistSlots) return false;
    abort();
    writing_ = slot;
    out_ = LittleFS.open(kTemp, "w");
    return out_ && append(("{\"title\":" + duet::json_string(title) + "}").c_str());
  }
  bool append(const char* line) override {
    if (!out_) return false;
    size_t n = strlen(line);
    return out_.write(reinterpret_cast<const uint8_t*>(line), n) == n && out_.write('\n') == 1;
  }
  bool finish() override {
    if (!out_) return false;
    out_.close();
    // One step: LittleFS renames over an existing file atomically, so a power cut
    // leaves either the old plan or the new one, never neither (lfs_rename).
    bool ok = LittleFS.rename(kTemp, path_of(writing_));
    writing_ = -1;
    return ok;
  }
  void abort() override {
    if (out_) out_.close();
    LittleFS.remove(kTemp);
    writing_ = -1;
  }
  bool has(int slot) const override {
    if (slot < 0 || slot >= duet::kSetlistSlots) return false;
    File f = LittleFS.open(path_of(slot), "r");
    return f && f.size() > 0;
  }
  bool remove(int slot) override { return LittleFS.remove(path_of(slot)); }
  std::string title(int slot) const override {
    File f = LittleFS.open(path_of(slot), "r");
    String first = f.readStringUntil('\n');
    std::string title;
    duet::string_field(first.c_str(), "title", title);
    return title;
  }
  bool open(int slot) override {
    if (in_) in_.close();
    in_ = LittleFS.open(path_of(slot), "r");
    if (in_) in_.readStringUntil('\n');  // the title
    return static_cast<bool>(in_);
  }
  bool next(char* buf, size_t size) override {
    if (!in_ || !in_.available()) return false;
    size_t n = in_.readBytesUntil('\n', buf, size - 1);
    buf[n] = '\0';
    return n > 0;
  }

 private:
  static constexpr const char* kTemp = "/song.tmp";
  static String path_of(int slot) { return String("/song") + slot + ".txt"; }

  int writing_ = -1;
  File out_;
  File in_;
};
