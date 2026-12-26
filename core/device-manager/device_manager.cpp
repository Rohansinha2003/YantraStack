#include "device_manager.hpp"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <regex>

#include "../logging/log.hpp"
#include "capability.hpp"

namespace yantra {
namespace fs = std::filesystem;
namespace {
const std::regex kName("[a-z0-9][a-z0-9-]{1,62}");
std::string platform() {
#ifdef __APPLE__
  std::string os = "macos";
#else
  std::string os = "linux";
#endif
#if defined(__aarch64__)
  return os + "-arm64";
#else
  return os + "-x86_64";
#endif
}
bool version_at_least(const std::string& have, const std::string& want) {
  int a[3] = {}, b[3] = {};
  std::sscanf(have.c_str(), "%d.%d.%d", &a[0], &a[1], &a[2]);
  if (std::sscanf(want.c_str(), "%d.%d.%d", &b[0], &b[1], &b[2]) < 1) return false;
  return !std::lexicographical_compare(a, a + 3, b, b + 3);
}
std::vector<std::string> check_manifest(const json& m, const fs::path& dir) {
  std::vector<std::string> bad;
  auto text = [&](const char* key) { return m.contains(key) && m[key].is_string() ? m[key].get<std::string>() : ""; };
  if (text("schema") != "yantra.driver/v1") bad.push_back("schema must be yantra.driver/v1");
  if (!std::regex_match(text("name"), kName)) bad.push_back("name must use lower-case letters, digits and hyphens");
  if (!version_at_least(text("version"), "0.0.0")) bad.push_back("version must look like 1.2.3");
  if (m.value("protocol", json()) != kDriverProtocol) bad.push_back("this runtime speaks driver protocol " + std::to_string(kDriverProtocol));
  if (!version_at_least(kVersion, m.contains("min_runtime") ? text("min_runtime") : "0.0.0")) bad.push_back("needs YantraStack " + text("min_runtime") + " or newer");
  if (text("runtime") != "python" && text("runtime") != "native") bad.push_back("runtime must be python or native");
  if (!m.contains("simulated") || !m["simulated"].is_boolean()) bad.push_back("simulated must be true or false");
  if (!m.contains("capabilities") || !m["capabilities"].is_array()) bad.push_back("capabilities must be a list");
  fs::path entry = text("entrypoint");
  bool inside = !entry.empty() && entry.is_relative() && std::none_of(entry.begin(), entry.end(), [](const fs::path& p) { return p == ".."; });
  if (!inside || !fs::is_regular_file(dir / entry)) bad.push_back("entrypoint must be a file inside the driver folder");
  const json platforms = m.value("platforms", json::array({"any"}));
  if (!platforms.is_array() || std::none_of(platforms.begin(), platforms.end(), [](const json& p) { return p == "any" || p == platform(); }))
    bad.push_back("does not support " + platform());
  return bad;
}
}  // namespace

const char* DeviceManager::text(Status s) {
  switch (s) {
    case Status::Offline: return "offline";
    case Status::Starting: return "starting";
    case Status::Online: return "online";
    case Status::Lost: return "lost";
    default: return "faulted";
  }
}

DeviceManager::DeviceManager(Loop& loop, EventBus& bus, Storage& storage, Config& config, Processes& processes, std::vector<std::string> paths)
    : loop_(loop), bus_(bus), storage_(storage), config_(config), processes_(processes), paths_(std::move(paths)) {
  loop_.every(milliseconds(config_.integer("runtime.heartbeat_ms")), [this] { heartbeat(); });
}

void DeviceManager::scan_drivers() {
  drivers_.clear();
  auto paths = paths_;
  for (auto& p : config_.get("runtime.driver_paths")) paths.push_back(p);
  for (auto& root : paths) {
    std::error_code ec;
    for (fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, ec), end; !ec && it != end; it.increment(ec)) {
      if (it.depth() > 3) it.disable_recursion_pending();
      if (it->path().filename() != "driver.json") continue;
      std::ifstream in(it->path());
      json m = json::parse(in, nullptr, false);
      fs::path dir = it->path().parent_path();
      if (!m.is_object()) {
        log_warn("devices", "Ignoring an unreadable driver manifest", {{"path", it->path().string()}});
        continue;
      }
      std::string name = m.contains("name") && m["name"].is_string() ? m["name"].get<std::string>() : dir.filename().string();
      if (drivers_.contains(name)) {
        log_warn("devices", "Two drivers share a name; using the first", {{"driver", name}, {"ignored", dir.string()}});
        continue;
      }
      drivers_[name] = {m, dir.string(), check_manifest(m, dir)};
    }
  }
}
json DeviceManager::driver(const std::string& name) const {
  auto it = drivers_.find(name);
  if (it == drivers_.end()) throw Error("UNKNOWN_DRIVER", "There is no driver called " + name + ".");
  json out = it->second.manifest;
  out["path"] = it->second.path;
  out["compatible"] = it->second.problems.empty();
  out["problems"] = it->second.problems;
  json users = json::array();
  for (auto& [id, d] : devices_)
    if (d.driver == name) users.push_back(id);
  out["devices"] = users;
  return out;
}
json DeviceManager::drivers() const {
  json out = json::array();
  for (auto& [name, d] : drivers_) out.push_back(driver(name));
  return out;
}

DeviceManager::Device& DeviceManager::need(const std::string& id) {
  auto it = devices_.find(id);
  if (it == devices_.end()) throw Error("UNKNOWN_DEVICE", "There is no device called " + id + ".");
  return it->second;
}
const DeviceManager::Device& DeviceManager::need(const std::string& id) const { return const_cast<DeviceManager*>(this)->need(id); }
DeviceManager::Device* DeviceManager::current(const std::string& id, uint64_t generation) {
  auto it = devices_.find(id);
  return it != devices_.end() && it->second.generation == generation ? &it->second : nullptr;
}

void DeviceManager::load() {
  for (auto& row : storage_.query("SELECT * FROM devices ORDER BY id")) {
    Device d;
    d.id = row["id"];
    d.driver = row["driver"];
    d.config = json::parse(row["config"].get<std::string>());
    d.auto_connect = row["auto_connect"] != 0;
    if (row["commissioning"].is_string()) d.commissioning = json::parse(row["commissioning"].get<std::string>());
    devices_[d.id] = std::move(d);
  }
  for (auto& [id, d] : devices_)
    if (d.auto_connect) connect(id, [](const json&, const Error*) {});
}
void DeviceManager::add(const std::string& id, const std::string& driver_name, const json& config, bool auto_connect) {
  if (!std::regex_match(id, kName)) throw Error("INVALID_ID", "Device IDs use 2 to 63 lower-case letters, digits and hyphens.");
  if (devices_.contains(id)) throw Error("DEVICE_EXISTS", "There is already a device called " + id + ".");
  json m = driver(driver_name);
  if (!m["compatible"]) throw Error("INCOMPATIBLE_DRIVER", driver_name + ": " + m["problems"][0].get<std::string>() + ".", {{"problems", m["problems"]}});
  if (auto issues = check_arguments({{"name", driver_name + " configuration"}, {"params", m.value("config", json::object())}}, config); !issues.empty())
    throw Error(issues[0].code, issues[0].message, {{"issues", issues_to_json(issues)}});
  storage_.query("INSERT INTO devices(id,driver,config,auto_connect,created_at) VALUES(?,?,?,?,?)", {id, driver_name, config, auto_connect, now_ms()});
  Device d;
  d.id = id;
  d.driver = driver_name;
  d.config = config;
  d.auto_connect = auto_connect;
  devices_[id] = std::move(d);
  changed(devices_[id]);
}
void DeviceManager::remove(const std::string& id) {
  disconnect(id, "removed");
  storage_.query("DELETE FROM devices WHERE id=?", {id});
  devices_.erase(id);
  bus_.publish("device.removed", "info", id, {{"device", id}});
}

json DeviceManager::describe(const Device& d) const {
  auto it = drivers_.find(d.driver);
  json capabilities = json::array();
  for (auto& [name, c] : d.capabilities) capabilities.push_back(c);
  bool sim = it != drivers_.end() && it->second.manifest.value("simulated", false);
  bool armed = d.armed_until > now_ms();
  json out{{"id", d.id}, {"driver", d.driver}, {"driver_version", it == drivers_.end() ? json() : it->second.manifest.value("version", json())},
           {"interfaces", d.descriptor.contains("interfaces") ? d.descriptor["interfaces"] : it == drivers_.end() ? json::array() : it->second.manifest.value("interfaces", json::array())},
           {"simulated", sim}, {"link", text(d.link)}, {"descriptor", d.descriptor}, {"capabilities", capabilities}, {"status", d.status},
           {"config", d.config}, {"auto_connect", d.auto_connect}, {"commissioning", d.commissioning}, {"fault", d.fault},
           {"last_seen_at", d.last_seen ? json(d.last_seen) : json()}, {"armed_until", armed ? json(d.armed_until) : json()},
           {"armed_by", armed ? json(d.armed_by) : json()}};
  if (d.process) {
    auto u = Processes::usage(d.process->pid);
    out["process"] = {{"pid", d.process->pid}, {"memory_bytes", u.memory_bytes}, {"cpu_seconds", u.cpu_seconds}};
  }
  return out;
}
json DeviceManager::get(const std::string& id) const { return describe(need(id)); }
json DeviceManager::list() const {
  json out = json::array();
  for (auto& [id, d] : devices_) out.push_back(describe(d));
  return out;
}
void DeviceManager::changed(const Device& d, const char* severity) {
  bus_.publish("device.state", severity, d.id, {{"device", d.id}, {"link", text(d.link)}, {"fault", d.fault}});
}

void DeviceManager::connect(const std::string& id, Reply reply) {
  Device& d = need(id);
  if (d.link == Status::Online) return reply(describe(d), nullptr);
  d.waiting.push_back(std::move(reply));
  if (d.link == Status::Starting) return;
  loop_.cancel(d.retry);
  bring_up(d);
}

void DeviceManager::bring_up(Device& d) {
  d.link = Status::Starting;
  d.fault = nullptr;
  ++d.generation;
  changed(d);
  const std::string id = d.id;
  const uint64_t generation = d.generation;
  try {
    json m = driver(d.driver);
    if (!m["compatible"]) throw Error("INCOMPATIBLE_DRIVER", d.driver + ": " + m["problems"][0].get<std::string>() + ".");
    fs::path entry = fs::path(m["path"].get<std::string>()) / m["entrypoint"].get<std::string>();
    SpawnSpec spec;
    if (m["runtime"] == "python") spec.argv = {config_.text("runtime.python"), "-u", entry.string()};
    else spec.argv = {entry.string()};
    if (spec.argv[0].find('/') == std::string::npos) spec.argv.insert(spec.argv.begin(), "/usr/bin/env");
    spec.cwd = m["path"];
    spec.env = {{"YANTRA_DEVICE_ID", id}, {"YANTRA_PYTHON", config_.text("runtime.python")}, {"PYTHONDONTWRITEBYTECODE", "1"}};
    Child child = processes_.spawn(spec, [this, id, generation](int status) {
      const std::string how = Processes::describe_exit(status)["text"];
      if (status != 0) log_warn("devices", "A driver process " + how, {{"device", id}});
      Device* d = current(id, generation);
      if (d && d->link != Status::Offline) lose(*d, Status::Faulted, "DRIVER_EXITED", "The driver process " + how + ".");
    });
    auto link = std::make_shared<Link>();
    link->pid = child.pid;
    link->rpc = std::make_unique<RpcPeer>(loop_, LineChannel::open(loop_, child.out, child.in));
    link->rpc->on_notify = [this, id, generation](const std::string& method, const json& params) {
      if (current(id, generation)) notified(id, method, params);
    };
    link->rpc->on_close = [this, id, generation](const std::string& reason) {
      Device* d = current(id, generation);
      if (d && d->link != Status::Offline) lose(*d, Status::Faulted, "DRIVER_EXITED", "The driver stopped talking to the runtime (" + reason + ").");
    };
    // The driver's stderr is its log. The duplicate descriptor keeps the channel read-only.
    link->errors = LineChannel::open(loop_, child.err, child.err);
    link->errors->on_line = [id](std::string_view line) { log_info("driver:" + id, std::string(line.substr(0, 2000))); };
    d.process = link;
  } catch (const Error& e) {
    return lose(d, Status::Faulted, e.code, e.what());
  }
  step(d, "initialize", {{"protocol", kDriverProtocol}, {"device_id", id}, {"config", d.config}}, milliseconds(30000), [this](Device& d, const json& r) {
    d.descriptor = r.value("descriptor", json::object());
    step(d, "connect", json::object(), milliseconds(30000), [this](Device& d, const json& r) {
      if (r.is_object() && r.contains("descriptor")) d.descriptor.merge_patch(r["descriptor"]);
      step(d, "discover_capabilities", json::object(), milliseconds(10000), [this](Device& d, const json& r) {
        const json manifest = drivers_.at(d.driver).manifest;
        std::vector<std::string> missing;
        for (const char* key : {"manufacturer", "model", "hardware_revision", "firmware_version", "protocol", "frames", "units", "limits", "calibration"})
          if (!d.descriptor.contains(key)) missing.push_back(key);
        if (!missing.empty()) return lose(d, Status::Faulted, "INVALID_DESCRIPTOR", "The driver did not report " + json(missing).dump() + ".");
        if (d.descriptor.value("simulated", json()) != manifest["simulated"])
          return lose(d, Status::Faulted, "INVALID_DESCRIPTOR", "The driver and its manifest disagree about whether this device is simulated.");
        // One driver can serve devices that differ, such as computers with and without a battery.
        const json& kinds = manifest["interfaces"];
        for (auto& i : d.descriptor.value("interfaces", json::array()))
          if (std::find(kinds.begin(), kinds.end(), i) == kinds.end())
            return lose(d, Status::Faulted, "UNDECLARED_INTERFACE", "The driver reports the interface " + i.dump() + ", which its manifest does not declare.");
        d.capabilities.clear();
        for (auto& c : r.value("capabilities", json::array())) {
          if (auto bad = check_capability(c); !bad.empty()) return lose(d, Status::Faulted, "INVALID_CAPABILITY", bad[0]);
          const std::string n = c["name"];
          auto& declared = manifest["capabilities"];
          if (std::none_of(declared.begin(), declared.end(), [&](const json& p) { return p.is_string() && glob_match(p, n); }))
            return lose(d, Status::Faulted, "UNDECLARED_CAPABILITY", "The driver offers " + n + ", which its manifest does not declare.");
          d.capabilities[n] = c;
        }
        step(d, "get_status", json::object(), milliseconds(10000), [this](Device& d, const json& r) {
          d.status = r;
          online(d);
        });
      });
    });
  });
}

void DeviceManager::step(Device& d, const std::string& method, json params, milliseconds limit, std::function<void(Device&, const json&)> next) {
  const std::string id = d.id;
  const uint64_t generation = d.generation;
  d.process->rpc->call(method, std::move(params), limit, [this, id, generation, next](const json& result, const Error* error) {
    Device* d = current(id, generation);
    if (!d || d->link != Status::Starting) return;
    if (error) return lose(*d, Status::Faulted, error->code, error->what());
    next(*d, result);
  });
}
void DeviceManager::online(Device& d) {
  d.link = Status::Online;
  d.last_seen = d.online_since = now_ms();
  d.fault = nullptr;
  changed(d);
  log_info("devices", "Device online", {{"device", d.id}, {"model", d.descriptor["model"]}});
  json view = describe(d);
  for (auto& reply : std::exchange(d.waiting, {})) reply(view, nullptr);
}

void DeviceManager::drop_process(Device& d) {
  ++d.generation;  // late callbacks from the old driver are ignored
  d.checking = false;
  if (!d.process) return;
  auto old = std::exchange(d.process, nullptr);
  processes_.stop(old->pid, milliseconds(1500));
  loop_.after(milliseconds(0), [old] {});  // destroyed outside its own callback
}
void DeviceManager::lose(Device& d, Status to, const std::string& code, const std::string& why) {
  d.link = to;
  d.fault = {{"code", code}, {"message", why}, {"at", now_ms()}};
  d.armed_until = 0;
  drop_process(d);
  changed(d, "error");
  log_error("devices", "Device lost", {{"device", d.id}, {"code", code}, {"reason", why}});
  Error e(code, why);
  const std::string id = d.id;
  for (auto& reply : std::exchange(d.waiting, {})) reply(nullptr, &e);
  if (scheduler_) scheduler_->device_lost(id, code, why);
  if (auto it = devices_.find(id); it != devices_.end() && it->second.auto_connect && !closing_) retry_later(it->second);
}
void DeviceManager::retry_later(Device& d) {
  // Reconnects the device only. Tasks that were interrupted are never started again.
  if (d.online_since && now_ms() - d.online_since > 60000) d.attempts = 0;
  if (++d.attempts > 6) return log_warn("devices", "Giving up on reconnecting", {{"device", d.id}});
  const std::string id = d.id;
  const uint64_t generation = d.generation;
  d.retry = loop_.after(milliseconds(1000LL << d.attempts), [this, id, generation] {
    if (Device* d = current(id, generation); d && d->link != Status::Online && !closing_) bring_up(*d);
  });
}
void DeviceManager::disconnect(const std::string& id, const std::string& reason) {
  Device& d = need(id);
  loop_.cancel(d.retry);
  d.attempts = 0;
  bool was = d.link != Status::Offline;
  if (d.process) d.process->rpc->call("shutdown", json::object(), milliseconds(1000), [](const json&, const Error*) {});
  d.link = Status::Offline;
  d.armed_until = 0;
  d.fault = nullptr;
  drop_process(d);
  Error e("DISCONNECTED", "The device was disconnected (" + reason + ").");
  for (auto& reply : std::exchange(d.waiting, {})) reply(nullptr, &e);
  if (was) {
    changed(d);
    if (scheduler_) scheduler_->device_lost(id, e.code, e.what());
  }
}
void DeviceManager::shutdown() {
  closing_ = true;
  for (auto& [id, d] : devices_) disconnect(id, "the runtime is stopping");
}

void DeviceManager::heartbeat() {
  for (auto& [id, d] : devices_) {
    if (d.armed_until && d.armed_until <= now_ms()) disarm(id, "the arming period ended");
    if (d.link != Status::Online || d.checking) continue;
    d.checking = true;
    const uint64_t generation = d.generation;
    d.process->rpc->call("get_status", json::object(), milliseconds(config_.integer("runtime.heartbeat_timeout_ms")),
                         [this, id = id, generation](const json& result, const Error* error) {
                           Device* d = current(id, generation);
                           if (!d) return;
                           d->checking = false;
                           if (error) return lose(*d, Status::Faulted, error->code, error->what());
                           const std::string before = d->status.value("health", "");
                           d->last_seen = now_ms();
                           d->status = result;
                           if (result.value("connection", "ok") == "lost") return lose(*d, Status::Lost, "CONNECTION_LOST", result.value("message", "The device stopped responding."));
                           if (result.value("health", "") != before) changed(*d, result.value("health", "ok") == "ok" ? "info" : "warning");
                         });
  }
}
void DeviceManager::notified(const std::string& id, const std::string& method, const json& p) {
  Device& d = need(id);
  d.last_seen = now_ms();
  if (method == "progress") scheduler_->on_progress(p.value("task", ""), p.value("fraction", 0.0), p.value("stage", ""));
  else if (method == "done") {
    const Task* t = scheduler_->find(p.value("task", ""));
    if (t && t->device == id) scheduler_->on_done(t->id, p);  // a driver may only finish its own tasks
  } else if (method == "connection" && p.value("state", "") == "lost") lose(d, Status::Lost, "CONNECTION_LOST", p.value("reason", "The device was disconnected."));
  else if (method == "event") bus_.publish("device.event", p.value("severity", "info"), id, {{"device", id}, {"name", p.value("name", "")}, {"data", p.value("data", json())}});
  else if (method == "log") log_info("driver:" + id, p.value("message", ""));
}

void DeviceManager::ask(const std::string& id, const std::string& method, const json& params, Reply reply) {
  Device& d = need(id);
  if (d.link != Status::Online) throw Error("DEVICE_OFFLINE", id + " is not connected.", {{"link", text(d.link)}});
  d.process->rpc->call(method, params, milliseconds(10000), std::move(reply));
}

// --- Safety ---------------------------------------------------------------------------------

void DeviceManager::motion_rules(const Device& d) const {
  if (!config_.flag("safety.allow_physical_motion")) throw Error("PHYSICAL_MOTION_DISABLED", "Physical motion is turned off in the settings (safety.allow_physical_motion).");
  if (!d.commissioning.is_object()) throw Error("NOT_COMMISSIONED", d.id + " has not been commissioned.");
  const json calibration = d.descriptor.value("calibration", json::object());
  if (calibration.value("status", "") != "calibrated") throw Error("NOT_CALIBRATED", d.id + " is not calibrated.");
  if (calibration.value("revision", "") != d.commissioning.value("calibration_revision", ""))
    throw Error("CALIBRATION_CHANGED", "The calibration of " + d.id + " changed after it was commissioned.");
}
void DeviceManager::commission(const std::string& id, const json& r, const std::string& actor) {
  Device& d = need(id);
  if (simulated(id)) throw Error("NOT_NEEDED", "Simulated devices are not commissioned.");
  for (const char* key : {"emergency_stop_tested", "limits_reviewed", "risk_assessment_done"})
    if (r.value(key, json()) != true) throw Error("COMMISSIONING_INCOMPLETE", std::string("Commissioning needs ") + key + " to be confirmed as true.");
  if (r.value("approved_by", "").empty()) throw Error("COMMISSIONING_INCOMPLETE", "Commissioning needs the name of the person who approved it.");
  json record = r;
  record["recorded_by"] = actor;
  record["at"] = now_ms();
  record["calibration_revision"] = d.descriptor.value("calibration", json::object()).value("revision", "");
  storage_.query("UPDATE devices SET commissioning=? WHERE id=?", {record, id});
  d.commissioning = record;
  changed(d, "warning");
}
json DeviceManager::arm(const std::string& id, int64_t ttl_s, const std::string& actor) {
  Device& d = need(id);
  if (simulated(id)) throw Error("NOT_NEEDED", id + " is simulated and does not need arming.");
  if (d.link != Status::Online) throw Error("DEVICE_OFFLINE", id + " is not connected.");
  motion_rules(d);
  ttl_s = std::min(ttl_s > 0 ? ttl_s : 60, config_.integer("safety.arm_ttl_s"));
  d.armed_until = now_ms() + ttl_s * 1000;
  d.armed_by = actor;
  bus_.publish("device.armed", "warning", id, {{"device", id}, {"by", actor}, {"until", d.armed_until}});
  return {{"device", id}, {"armed_until", d.armed_until}};
}
void DeviceManager::disarm(const std::string& id, const std::string& why) {
  Device& d = need(id);
  if (!d.armed_until) return;
  d.armed_until = 0;
  bus_.publish("device.disarmed", "info", id, {{"device", id}, {"reason", why}});
  if (scheduler_)
    for (const Task* t : scheduler_->active())
      if (t->device == id && t->physical_motion && (t->state == State::Running || t->state == State::Paused)) {
        scheduler_->cancel(t->id, "the device was disarmed");
        break;  // motion is exclusive, so at most one task is moving
      }
}
void DeviceManager::permit(const Task& t) {
  const Device& d = need(t.device);
  if (d.link != Status::Online) throw Error("DEVICE_OFFLINE", t.device + " is not connected.", {{"link", text(d.link)}});
  if (!t.physical_motion || t.simulated) return;
  motion_rules(d);
  if (d.armed_until <= now_ms()) throw Error("NOT_ARMED", t.device + " is not armed.");
}

// --- Scheduler port -------------------------------------------------------------------------

json DeviceManager::capability(const std::string& id, const std::string& name) {
  Device& d = need(id);
  if (d.link != Status::Online) throw Error("DEVICE_OFFLINE", id + " is not connected.", {{"link", text(d.link)}});
  auto it = d.capabilities.find(name);
  if (it == d.capabilities.end()) {
    json known = json::array();
    for (auto& [n, c] : d.capabilities) known.push_back(n);
    throw Error("UNSUPPORTED_CAPABILITY", id + " cannot do " + name + ".", {{"supported", known}});
  }
  return it->second;
}
bool DeviceManager::simulated(const std::string& id) {
  auto it = drivers_.find(need(id).driver);
  return it != drivers_.end() && it->second.manifest.value("simulated", false);
}
void DeviceManager::validate(const Task& t, Done done) {
  capability(t.device, t.capability);
  need(t.device).process->rpc->call("validate_command", {{"capability", t.capability}, {"args", t.args}}, milliseconds(30000), std::move(done));
}
void DeviceManager::execute(const Task& t, Done accepted) {
  need(t.device).process->rpc->call("execute", {{"task", t.id}, {"capability", t.capability}, {"args", t.args}, {"basis", t.plan.is_object() ? t.plan.value("basis", "") : ""}}, milliseconds(10000), std::move(accepted));
}
void DeviceManager::signal(const Task& t, const std::string& what, Done done) {
  Device& d = need(t.device);
  if (!d.process) {
    Error e("DEVICE_OFFLINE", t.device + " is not connected.");
    return done(nullptr, &e);
  }
  d.process->rpc->call(what, {{"task", t.id}}, milliseconds(5000), std::move(done));
}
void DeviceManager::steer(const Task& t, const json& set_points, milliseconds life) {
  if (Device& d = need(t.device); d.process) d.process->rpc->notify("steer", {{"task", t.id}, {"set_points", set_points}, {"life_ms", life.count()}});
}
void DeviceManager::abandon(const std::string& id, const std::string& code, const std::string& why) {
  if (auto it = devices_.find(id); it != devices_.end() && it->second.process) lose(it->second, Status::Faulted, code, why);
}

// --- Telemetry ------------------------------------------------------------------------------

uint64_t DeviceManager::watch(const std::string& id, double hz, std::function<void(const json&)> sink) {
  need(id);
  if (!(hz >= 0.1 && hz <= 60)) throw Error("OUT_OF_RANGE", "The telemetry rate must be between 0.1 and 60 Hz.");
  watchers_[next_watcher_] = {id, milliseconds(static_cast<int64_t>(1000 / hz)), 0, std::move(sink)};
  refresh_feed(id);
  return next_watcher_++;
}
void DeviceManager::unwatch(uint64_t watcher) {
  auto node = watchers_.extract(watcher);
  if (!node.empty()) refresh_feed(node.mapped().device);
}
void DeviceManager::refresh_feed(const std::string& id) {
  Feed& feed = feeds_[id];
  milliseconds fastest(0);
  for (auto& [w, watcher] : watchers_)
    if (watcher.device == id && (fastest.count() == 0 || watcher.period < fastest)) fastest = watcher.period;
  if (fastest == feed.period && feed.timer) return;
  loop_.cancel(feed.timer);
  if (fastest.count() == 0) {
    feeds_.erase(id);
    return;
  }
  feed.period = fastest;
  feed.timer = loop_.every(fastest, [this, id] {
    auto it = devices_.find(id);
    if (it == devices_.end() || it->second.link != Status::Online || feeds_[id].busy) return;  // skip, never queue up reads
    feeds_[id].busy = true;
    it->second.process->rpc->call("read_state", json::object(), milliseconds(5000), [this, id](const json& state, const Error* error) {
      if (auto f = feeds_.find(id); f != feeds_.end()) f->second.busy = false;
      if (error) return;
      int64_t now = now_ms();
      std::vector<std::function<void(const json&)>> sinks;
      for (auto& [w, watcher] : watchers_)
        if (watcher.device == id && watcher.due <= now) {
          watcher.due = now + watcher.period.count() - 5;
          sinks.push_back(watcher.sink);
        }
      json message{{"device", id}, {"at", now}, {"state", state}};
      for (auto& sink : sinks) sink(message);
    });
  });
}
}  // namespace yantra
