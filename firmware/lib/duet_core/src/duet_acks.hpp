// The answers the device has given, by seq (spec FR-D4): a command the Hub sends twice
// is answered the same way again and never run twice. The Hub's seqs count up for one
// connection and start again on the next, so the log is forgotten when a Hub connects.
#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace duet {

constexpr size_t kRememberedAcks = 32;  // more than the Hub ever has unacknowledged
constexpr size_t kMaxAckStatus = 48;    // "ok", or "error: " and the longest refusal

class AckLog {
 public:
  // An answer to seq (> 0; the device's own messages have seq 0 and are never acked).
  void record(int64_t seq, const char* status) {
    if (seq <= 0 || find(seq) != nullptr) return;
    Entry& e = entries_[next_];
    e.seq = seq;
    std::strncpy(e.status, status, kMaxAckStatus - 1);
    e.status[kMaxAckStatus - 1] = '\0';
    next_ = (next_ + 1) % kRememberedAcks;
  }
  // The answer already given to seq, or nullptr.
  const char* find(int64_t seq) const {
    for (const Entry& e : entries_)
      if (e.seq == seq && seq > 0) return e.status;
    return nullptr;
  }
  void forget() { entries_ = {}; }

 private:
  struct Entry {
    int64_t seq = 0;
    char status[kMaxAckStatus] = {};
  };
  std::array<Entry, kRememberedAcks> entries_{};
  size_t next_ = 0;
};

}  // namespace duet
