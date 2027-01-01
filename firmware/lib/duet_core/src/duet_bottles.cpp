#include "duet_bottles.hpp"

#include <cstdlib>

namespace duet {

namespace {
// How far apart the two runs may have one bottle, 10 mm: several readings' travel, and
// less than half the way between two bottles. Further: the carriage lost steps.
constexpr int32_t kRunsAgreeSteps = 800;
}  // namespace

void RailPass::reading(bool near, int32_t at) {
  if (near == last_near_ && near != over_) {  // since the reading before this one
    over_ = near;
    if (near) from_ = last_at_;
    else pass(last_at_);
  }
  last_near_ = near;
  last_at_ = at;
}

void RailPass::pass(int32_t until) {
  if (seen_.count < static_cast<int32_t>(kMaxBottles)) seen_.steps[seen_.count++] = (from_ + until) / 2;
}

BottlePlaces RailPass::end(int32_t at) {
  if (over_) pass(at);
  return seen_;
}

void BottleFinder::start(int32_t wanted) {
  *this = BottleFinder();
  wanted_ = wanted;
  state_ = State::Finding;
}

void BottleFinder::reading(bool near, int32_t at) {
  if (!finding() || leg_ == Leg::Homing) return;
  if (leg_ == Leg::Back && at > turned_at_) return;  // it takes a moment to turn
  pass_.reading(near, at);
}

std::optional<int32_t> BottleFinder::arrived(int32_t at, int32_t rail_end) {
  switch (leg_) {
    case Leg::Homing:
      leg_ = Leg::Out;
      return rail_end;
    case Leg::Out:
      out_ = pass_.end(at);
      pass_ = RailPass();
      turned_at_ = at;
      leg_ = Leg::Back;
      return 0;
    case Leg::Back:
      conclude(pass_.end(at));
  }
  return std::nullopt;
}

void BottleFinder::conclude(const BottlePlaces& back) {
  bool agree = back.count == out_.count;
  BottlePlaces both;
  both.count = out_.count;
  for (int32_t i = 0; agree && i < both.count; ++i) {
    int32_t again = back.steps[back.count - 1 - i];  // passed in the other order
    agree = std::abs(again - out_.steps[i]) <= kRunsAgreeSteps;
    both.steps[i] = (out_.steps[i] + again) / 2;
  }
  if (!agree) return stopped("the way out and the way back saw different bottles");
  found_ = both;
  state_ = State::Found;
}

void BottleFinder::stopped(const char* why) {
  if (!finding()) return;
  state_ = State::Failed;
  why_ = why;
}

}  // namespace duet
