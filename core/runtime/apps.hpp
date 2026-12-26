// Installed applications: starts them in a sandbox with a token limited to what their manifest
// asked for, watches their memory, and records how each run ended.
#pragma once
#include <deque>
#include <optional>

#include "../device-manager/device_manager.hpp"
#include "../permissions/permissions.hpp"

namespace yantra {
class AppManager {
 public:
  AppManager(Loop& loop, EventBus& bus, Storage& storage, Config& config, Processes& processes, Scheduler& scheduler,
             DeviceManager& devices, std::string home, std::string socket);
  void install(const json& record);
  void uninstall(const std::string& name);
  json list() const;
  json get(const std::string& name) const;
  json runs(const std::string& name, int64_t limit) const;
  json start(const std::string& name, const std::string& device, const json& args, const std::string& actor);
  void stop(const std::string& name, const std::string& why);
  std::optional<Principal> principal(const std::string& token) const;
  void set_readable(std::vector<std::string> paths) { readable_ = std::move(paths); }
  int running() const { return static_cast<int>(running_.size()); }

 private:
  struct Run {
    std::string id, app, version, token, device, stop_reason;
    Principal who;
    Child child;
    std::shared_ptr<LineChannel> out, err;
    std::deque<std::string> last_errors;
    int64_t started = 0, memory_limit = 0, peak_memory = 0;
  };
  void finished(const std::string& app, int status);
  void check_limits();
  json row(const json& r) const;
  Loop& loop_;
  EventBus& bus_;
  Storage& storage_;
  Config& config_;
  Processes& processes_;
  Scheduler& scheduler_;
  DeviceManager& devices_;
  std::string home_, socket_;
  std::vector<std::string> readable_;
  std::map<std::string, std::shared_ptr<Run>> running_;
};
}  // namespace yantra
