// A task is one requested operation on one device, and the only way anything is executed.
#pragma once
#include <array>
#include <optional>
#include <string_view>
#include <vector>

#include "../runtime/base.hpp"

namespace yantra {
enum class State { Created, Validating, Queued, Running, Paused, Completed, Failed, Cancelled, Faulted };
inline constexpr std::array<std::string_view, 9> kStateNames = {
    "created", "validating", "queued", "running", "paused", "completed", "failed", "cancelled", "faulted"};
inline std::string name(State s) { return std::string(kStateNames[static_cast<size_t>(s)]); }
inline bool terminal(State s) { return s >= State::Completed; }
/// Somebody started it, and it has not ended.
inline bool active(State s) { return s > State::Created && !terminal(s); }
/// Failed: the job was refused or did not succeed, and the machine is in a known state.
/// Faulted: contact or control was lost, so the machine's real state must be checked.
bool can_move(State from, State to);

struct Task {
  std::string id, device, capability, owner, stage;
  json args, plan, result, error;
  State state = State::Created;
  int priority = 0;
  int64_t timeout_ms = 60000, created_at = 0, started_at = 0, finished_at = 0;
  double progress = 0;
  bool simulated = true, physical_motion = false, pausable = false, reject_if_busy = false, cancel_requested = false;
  std::string cancel_reason;
  std::vector<std::string> resources;
  int transitions = 0;
  uint64_t timer = 0;
  json to_json() const;
};
}  // namespace yantra
