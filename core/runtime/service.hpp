// What a service manager such as systemd wants to know: that the runtime is ready, alive, or stopping.
#pragma once
#include <string>

#include "loop.hpp"

namespace yantra {
class ServiceManager {
 public:
  explicit ServiceManager(Loop& loop);
  /// Ready to take work. From now on the watchdog of the service manager is fed from the event loop, so a runtime
  /// that hangs is noticed and restarted. Without a service manager this does nothing.
  void ready(const std::string& status);
  void stopping();

 private:
  void send(const std::string& message) const;
  Loop& loop_;
  std::string socket_;
  milliseconds watchdog_{0};
};
}  // namespace yantra
