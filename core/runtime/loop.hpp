// Single-threaded event loop: file descriptors, timers and signals. All runtime state is only
// touched from this thread, so the daemon needs no locks.
#pragma once
#include <functional>
#include <map>
#include <vector>

#include "base.hpp"

namespace yantra {
class Loop {
 public:
  using Fn = std::function<void()>;
  using FdFn = std::function<void(short revents)>;
  Loop();
  ~Loop();
  Loop(const Loop&) = delete;
  Loop& operator=(const Loop&) = delete;

  void watch(int fd, short events, FdFn fn);
  void set_events(int fd, short events);
  void unwatch(int fd);
  uint64_t after(milliseconds delay, Fn fn);
  uint64_t every(milliseconds period, Fn fn);
  void cancel(uint64_t timer);
  void on_signal(int signal, Fn fn);
  void run();
  void stop() { running_ = false; }
  /// Runs until the predicate holds or the deadline passes. Used by unit tests.
  bool run_until(const std::function<bool()>& done, milliseconds limit);

 private:
  using Time = std::chrono::steady_clock::time_point;
  struct Watch { short events; FdFn fn; };
  struct Timer { Fn fn; milliseconds period; };
  void step(milliseconds max_wait);
  std::map<int, Watch> watches_;
  std::map<std::pair<Time, uint64_t>, Timer> timers_;
  std::map<uint64_t, Time> deadlines_;
  std::map<int, Fn> signals_;
  uint64_t next_timer_ = 1;
  bool running_ = false;
};
}  // namespace yantra
