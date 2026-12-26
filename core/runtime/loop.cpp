#include "loop.hpp"

#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <csignal>
#include <utility>

namespace yantra {
namespace {
int signal_pipe[2] = {-1, -1};
void forward_signal(int s) {
  int saved = errno;
  auto byte = static_cast<unsigned char>(s);
  [[maybe_unused]] ssize_t n = ::write(signal_pipe[1], &byte, 1);
  errno = saved;
}
}  // namespace

Loop::Loop() {
  if (signal_pipe[0] < 0) {
    if (::pipe(signal_pipe) != 0) throw Error("SYSTEM", "Cannot create the signal pipe.");
    for (int fd : signal_pipe) {
      ::fcntl(fd, F_SETFL, O_NONBLOCK);
      ::fcntl(fd, F_SETFD, FD_CLOEXEC);
    }
  }
  std::signal(SIGPIPE, SIG_IGN);
  watch(signal_pipe[0], POLLIN, [this](short) {
    unsigned char s;
    while (::read(signal_pipe[0], &s, 1) == 1)
      if (auto it = signals_.find(s); it != signals_.end()) it->second();
  });
}
Loop::~Loop() {
  for (auto& [s, fn] : signals_) std::signal(s, SIG_DFL);
  // Callbacks may own objects that cancel timers or unwatch descriptors as they are destroyed,
  // so release them while the tables still exist.
  auto timers = std::exchange(timers_, {});
  auto watches = std::exchange(watches_, {});
  timers.clear();
  watches.clear();
}

void Loop::on_signal(int s, Fn fn) {
  signals_[s] = std::move(fn);
  struct sigaction action {};
  action.sa_handler = forward_signal;
  action.sa_flags = SA_RESTART;
  sigaction(s, &action, nullptr);
}

void Loop::watch(int fd, short events, FdFn fn) { watches_[fd] = {events, std::move(fn)}; }
void Loop::set_events(int fd, short events) {
  if (auto it = watches_.find(fd); it != watches_.end()) it->second.events = events;
}
void Loop::unwatch(int fd) { watches_.erase(fd); }

uint64_t Loop::after(milliseconds delay, Fn fn) {
  uint64_t id = next_timer_++;
  Time at = std::chrono::steady_clock::now() + delay;
  timers_[{at, id}] = {std::move(fn), milliseconds(0)};
  deadlines_[id] = at;
  return id;
}
uint64_t Loop::every(milliseconds period, Fn fn) {
  uint64_t id = after(period, std::move(fn));
  timers_[{deadlines_[id], id}].period = std::max(period, milliseconds(1));
  return id;
}
void Loop::cancel(uint64_t id) {
  if (auto it = deadlines_.find(id); it != deadlines_.end()) {
    timers_.erase({it->second, id});
    deadlines_.erase(it);
  }
}

void Loop::step(milliseconds max_wait) {
  auto now = std::chrono::steady_clock::now();
  milliseconds wait = max_wait;
  if (!timers_.empty())
    wait = std::clamp(std::chrono::ceil<milliseconds>(timers_.begin()->first.first - now), milliseconds(0), max_wait);
  std::vector<pollfd> fds;
  fds.reserve(watches_.size());
  for (auto& [fd, w] : watches_) fds.push_back({fd, w.events, 0});
  int ready = ::poll(fds.data(), static_cast<nfds_t>(fds.size()), static_cast<int>(wait.count()));
  if (ready > 0) {
    for (auto& p : fds) {
      if (!p.revents) continue;
      auto it = watches_.find(p.fd);
      if (it == watches_.end()) continue;  // removed by an earlier handler
      auto fn = it->second.fn;             // copy: the handler may unwatch itself
      fn(p.revents);
    }
  }
  now = std::chrono::steady_clock::now();
  while (!timers_.empty() && timers_.begin()->first.first <= now) {
    auto node = timers_.extract(timers_.begin());
    uint64_t id = node.key().second;
    auto fn = node.mapped().fn;
    if (node.mapped().period.count() > 0) {
      Time next = std::max(node.key().first + node.mapped().period, now);  // do not replay missed ticks
      deadlines_[id] = next;
      node.key().first = next;
      timers_.insert(std::move(node));
    } else {
      deadlines_.erase(id);
    }
    fn();
  }
}

void Loop::run() {
  running_ = true;
  while (running_) step(milliseconds(1000));
}
bool Loop::run_until(const std::function<bool()>& done, milliseconds limit) {
  auto end = std::chrono::steady_clock::now() + limit;
  while (!done()) {
    if (std::chrono::steady_clock::now() >= end) return false;
    step(milliseconds(10));
  }
  return true;
}
}  // namespace yantra
