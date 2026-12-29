#include "config.hpp"

#include <unistd.h>

#include <filesystem>
#include <fstream>

namespace yantra {
namespace {
struct Setting {
  const char* key;
  json initial;
  double min, max;
  bool restart;
  const char* help;
};
const std::vector<Setting>& settings() {
  static const std::vector<Setting> all = {
      {"runtime.log_level", "info", 0, 0, false, "Smallest severity written to the log: debug, info, warning or error."},
      {"runtime.heartbeat_ms", 1000, 100, 60000, true, "How often each connected driver is asked for its status."},
      {"runtime.heartbeat_timeout_ms", 5000, 200, 120000, false, "A driver that stays silent this long is stopped and its device marked faulted."},
      {"runtime.cancel_grace_ms", 3000, 100, 60000, false, "How long a driver may take to confirm a cancellation before the task is marked faulted."},
      {"runtime.python", "python3", 0, 0, false, "Python interpreter used for Python drivers and applications."},
      {"runtime.driver_paths", json::array(), 0, 0, true, "Extra folders searched for driver packages."},
      {"runtime.discovery", true, 0, 0, true, "Watch for boards and cameras being plugged in or removed."},
      {"runtime.event_retention", 20000, 100, 5000000, false, "Number of system events kept on disk."},
      {"runtime.task_retention_days", 90, 1, 3650, false, "Finished tasks older than this are deleted."},
      {"safety.allow_physical_motion", false, 0, 0, false, "Allow commissioned physical devices to be armed. Off by default."},
      {"safety.arm_ttl_s", 300, 5, 3600, false, "Longest time a device stays armed before it must be armed again."},
      {"safety.max_command_age_ms", 5000, 100, 600000, false, "A start request older than this is refused as stale."},
      {"apps.allow_unsandboxed", false, 0, 0, false, "Run applications without operating-system isolation when no sandbox is available."},
  };
  return all;
}
const Setting& find(const std::string& key) {
  for (auto& s : settings())
    if (key == s.key) return s;
  throw Error("UNKNOWN_SETTING", "There is no setting called " + key + ".");
}
void check(const Setting& s, const json& v) {
  auto bad = [&](const std::string& why) { throw Error("INVALID_SETTING", std::string(s.key) + " " + why, {{"key", s.key}}); };
  if (s.initial.is_boolean() && !v.is_boolean()) bad("must be true or false.");
  if (s.initial.is_string() && (!v.is_string() || v.get<std::string>().empty())) bad("must be text.");
  if (s.initial.is_number() && !v.is_number_integer()) bad("must be a whole number.");
  if (s.initial.is_number() && (v.get<double>() < s.min || v.get<double>() > s.max))
    bad("must be between " + std::to_string(static_cast<int64_t>(s.min)) + " and " + std::to_string(static_cast<int64_t>(s.max)) + ".");
  if (s.initial.is_array()) {
    if (!v.is_array()) bad("must be a list.");
    for (auto& item : v)
      if (!item.is_string()) bad("must be a list of text values.");
  }
  if (std::string(s.key) == "runtime.log_level" && v != "debug" && v != "info" && v != "warning" && v != "error")
    bad("must be debug, info, warning or error.");
}
}  // namespace

void Config::load(const std::string& path) {
  path_ = path;
  values_ = json::object();
  std::ifstream in(path);
  if (!in) return;
  json file = json::parse(in, nullptr, false);
  if (!file.is_object()) throw Error("INVALID_CONFIG", path + " is not valid JSON.");
  for (auto& [key, value] : file.items()) {
    if (key == "schema") continue;
    check(find(key), value);
    values_[key] = value;
  }
}
const json& Config::get(const std::string& key) const {
  if (auto it = values_.find(key); it != values_.end()) return *it;
  return find(key).initial;
}
void Config::set(const std::string& key, const json& value) {
  check(find(key), value);
  json before = values_;
  values_[key] = value;
  try {
    save();
  } catch (...) {
    values_ = std::move(before);
    throw;
  }
}
void Config::save() const {
  if (path_.empty()) return;
  json out = values_;
  out["schema"] = "yantra.config/v1";
  std::string temporary = path_ + ".tmp";
  {
    std::ofstream file(temporary, std::ios::trunc);
    file << out.dump(2) << '\n';
    file.flush();
    if (!file) throw Error("STORAGE_UNAVAILABLE", "Cannot write " + temporary + ".");
  }
  std::error_code ec;
  std::filesystem::rename(temporary, path_, ec);
  if (ec) throw Error("STORAGE_UNAVAILABLE", "Cannot replace " + path_ + ": " + ec.message());
}
json Config::describe() const {
  json out = json::array();
  for (auto& s : settings()) {
    json item{{"key", s.key}, {"value", get(s.key)}, {"default", s.initial}, {"help", s.help}, {"restart_required", s.restart}};
    if (s.initial.is_number()) item["min"] = s.min, item["max"] = s.max;
    out.push_back(std::move(item));
  }
  return out;
}
}  // namespace yantra
