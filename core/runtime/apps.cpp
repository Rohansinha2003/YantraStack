#include "apps.hpp"

#include <unistd.h>

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <regex>

#include "../logging/log.hpp"

namespace yantra {
namespace fs = std::filesystem;
namespace {
// Applications can never be granted administration, arming or configuration.
const std::vector<std::string> kGrantable = {"devices.read", "tasks.read", "tasks.run", "tasks.cancel", "events.read", "resources.lease", "network"};

/// What a person chose, and the defaults of the manifest for the rest. A misspelt name must not go unnoticed.
json arguments(const std::string& app, const json& declared, const json& given) {
  if (!given.is_object()) throw Error("INVALID_REQUEST", "Arguments must be an object.");
  json known = json::array(), out = given;
  for (auto& [name, spec] : declared.items()) known.push_back(name);
  for (auto& [name, value] : given.items()) {
    if (!declared.contains(name)) throw Error("UNKNOWN_PARAM", app + " has no argument " + name + (known.empty() ? "." : ". It knows " + known.dump() + "."), {{"known", known}});
    const json& spec = declared[name];
    const std::string type = spec.value("type", "string");
    const bool ok = type == "number" ? value.is_number() : type == "integer" ? value.is_number_integer() : type == "boolean" ? value.is_boolean() : value.is_string();
    if (!ok) throw Error("TYPE_MISMATCH", name + " must be of type " + type + ", not " + value.dump() + ".");
    if (spec.contains("enum") && std::find(spec["enum"].begin(), spec["enum"].end(), value) == spec["enum"].end())
      throw Error("NOT_ALLOWED", name + " must be one of " + spec["enum"].dump() + ".");
  }
  for (auto& [name, spec] : declared.items())
    if (!out.contains(name) && spec.contains("default")) out[name] = spec["default"];
  return out;
}
}  // namespace

AppManager::AppManager(Loop& loop, EventBus& bus, Storage& storage, Config& config, Processes& processes, Scheduler& scheduler,
                       DeviceManager& devices, std::string home, std::string socket)
    : loop_(loop), bus_(bus), storage_(storage), config_(config), processes_(processes), scheduler_(scheduler), devices_(devices),
      home_(std::move(home)), socket_(std::move(socket)) {
  loop_.every(milliseconds(1000), [this] { check_limits(); });
}

void AppManager::install(const json& r) {
  const std::string name = r.at("name"), version = r.at("version"), path = r.at("path");
  const json& m = r.at("manifest");
  if (!std::regex_match(name, std::regex("[a-z0-9][a-z0-9-]{1,62}"))) throw Error("INVALID_APP", "Application names use lower-case letters, digits and hyphens.");
  if (running_.contains(name)) throw Error("APP_RUNNING", name + " is running. Stop it first.");
  fs::path root = fs::weakly_canonical(path), entry = fs::weakly_canonical(root / m.at("entrypoint").get<std::string>());
  auto [end, unused] = std::mismatch(root.begin(), root.end(), entry.begin(), entry.end());
  if (end != root.end() || !fs::is_regular_file(entry)) throw Error("INVALID_APP", "The entry point must be a file inside the application folder.");
  if (m.value("runtime", "") != "python" && m.value("runtime", "") != "native") throw Error("INVALID_APP", "runtime must be python or native.");
  for (auto& p : m.value("permissions", json::array())) {
    const std::string text = p.get<std::string>(), action = text.substr(0, text.find(':'));
    if (std::find(kGrantable.begin(), kGrantable.end(), action) == kGrantable.end())
      throw Error("PERMISSION_NOT_GRANTABLE", "Applications cannot be given " + text + ".", {{"permission", text}});
  }
  storage_.query("INSERT INTO apps(name,version,path,manifest,installed_at) VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET version=excluded.version, path=excluded.path, manifest=excluded.manifest, installed_at=excluded.installed_at",
                 {name, version, root.string(), m, now_ms()});
  bus_.publish("app.installed", "info", "app:" + name, {{"app", name}, {"version", version}});
}
void AppManager::uninstall(const std::string& name) {
  get(name);
  if (running_.contains(name)) throw Error("APP_RUNNING", name + " is running. Stop it first.");
  storage_.query("DELETE FROM apps WHERE name=?", {name});
  bus_.publish("app.removed", "info", "app:" + name, {{"app", name}});
}
json AppManager::row(const json& r) const {
  json out{{"name", r["name"]}, {"version", r["version"]}, {"path", r["path"]}, {"manifest", json::parse(r["manifest"].get<std::string>())},
           {"installed_at", r["installed_at"]}, {"state", "stopped"}};
  if (auto it = running_.find(r["name"]); it != running_.end()) {
    const Run& run = *it->second;
    auto u = Processes::usage(run.child.pid);
    out["state"] = run.stop_reason.empty() ? "running" : "stopping";
    out["run"] = {{"id", run.id}, {"pid", run.child.pid}, {"device", run.device}, {"started_at", run.started}, {"memory_bytes", u.memory_bytes}, {"cpu_seconds", u.cpu_seconds}, {"memory_limit_bytes", run.memory_limit}};
  }
  return out;
}
json AppManager::list() const {
  json out = json::array();
  for (auto& r : storage_.query("SELECT * FROM apps ORDER BY name")) out.push_back(row(r));
  return out;
}
json AppManager::get(const std::string& name) const {
  auto rows = storage_.query("SELECT * FROM apps WHERE name=?", {name});
  if (rows.empty()) throw Error("UNKNOWN_APP", name + " is not installed.");
  return row(rows[0]);
}
json AppManager::runs(const std::string& name, int64_t limit) const {
  json out = json::array();
  for (auto& r : storage_.query("SELECT * FROM app_runs WHERE app=? ORDER BY started_at DESC, id DESC LIMIT ?", {name, limit})) {
    json item = r;
    if (item["details"].is_string()) item["details"] = json::parse(item["details"].get<std::string>());
    out.push_back(item);
  }
  return out;
}

json AppManager::start(const std::string& name, const std::string& device, const json& args, const std::string& actor) {
  json app = get(name);
  if (running_.contains(name)) throw Error("APP_RUNNING", name + " is already running.");
  const json m = app["manifest"];
  const json chosen = arguments(name, m.value("args", json::object()), args);
  const json requirements = m.value("requires", json::object());
  const json needs = requirements.value("capabilities", json::array()), kinds = requirements.value("interfaces", json::array());
  if ((!needs.empty() || !kinds.empty()) && device.empty())
    throw Error("DEVICE_REQUIRED", name + " needs a device" + (needs.empty() ? " of kind " + kinds.dump() : " that can do " + needs.dump()) + ".", {{"capabilities", needs}, {"interfaces", kinds}});
  if (!device.empty()) {
    const json target = devices_.get(device), offered = target["interfaces"];
    if (target["link"] != "online") throw Error("DEVICE_OFFLINE", device + " is not connected.", {{"link", target["link"]}});
    if (!kinds.empty() && std::none_of(kinds.begin(), kinds.end(), [&](const json& k) { return std::find(offered.begin(), offered.end(), k) != offered.end(); }))
      throw Error("INCOMPATIBLE_DEVICE", device + " cannot run " + name + ": it needs one of " + kinds.dump() + ".", {{"needs", kinds}, {"offers", offered}});
  }
  json missing = json::array();
  for (auto& c : needs) {
    try {
      devices_.capability(device, c);
    } catch (const Error& e) {
      if (e.code != "UNSUPPORTED_CAPABILITY") throw;
      missing.push_back(c);
    }
  }
  if (!missing.empty()) throw Error("INCOMPATIBLE_DEVICE", device + " cannot run " + name + ": it is missing " + missing.dump() + ".", {{"missing", missing}});

  auto run = std::make_shared<Run>();
  run->id = make_id("run");
  run->app = name;
  run->version = app["version"];
  run->device = device;
  run->token = random_token();
  run->started = now_ms();
  run->who = {"app:" + name, "app", {}};
  bool network = false;
  for (auto& p : m.value("permissions", json::array())) {
    std::string grant = p;
    if (grant == "network") network = true;
    // A run may only command the device it was started with.
    if (grant.rfind("tasks.run", 0) == 0 && !device.empty()) grant = (grant.find(':') == std::string::npos ? grant + ":*" : grant.substr(0, grant.find('@'))) + "@" + device;
    run->who.grants.push_back(grant);
  }
  const json resources = m.value("resources", json::object());
  run->memory_limit = resources.value("memory_mb", int64_t{256}) << 20;

  const std::string data = home_ + "/app-data/" + name;
  fs::create_directories(data);
  fs::create_directories(home_ + "/logs/apps");
  std::vector<std::string> argv;
  const std::string entry = app["path"].get<std::string>() + "/" + m["entrypoint"].get<std::string>();
  if (m["runtime"] == "python") argv = {config_.text("runtime.python"), "-u", entry};
  else argv = {entry};
  const char* user_home = std::getenv("HOME");
  SandboxSpec box{home_, socket_, data, user_home ? user_home : "/nonexistent", readable_, network};
  box.readable.push_back(app["path"]);
  auto wrapped = sandboxed(box, argv);
  if (wrapped.empty()) {
    if (!config_.flag("apps.allow_unsandboxed")) throw Error("NO_SANDBOX", "Applications only start in a sandbox. " + sandbox().problem);
    log_warn("apps", "Running without isolation", {{"app", name}});
    wrapped = argv;
  }
  SpawnSpec spec;
  spec.argv = wrapped;
  spec.cwd = data;
  spec.open_files = resources.value("open_files", int64_t{128});
  spec.cpu_seconds = resources.value("cpu_seconds", int64_t{0});
  spec.env = {{"YANTRA_SOCKET", socket_}, {"YANTRA_TOKEN", run->token}, {"YANTRA_APP", name}, {"YANTRA_DEVICE", device}, {"YANTRA_DATA_DIR", data},
              {"YANTRA_ARGS", chosen.dump()}, {"PYTHONDONTWRITEBYTECODE", "1"}, {"TMPDIR", data}};
  running_[name] = run;  // the token must be valid before the application can use it
  try {
    storage_.query("INSERT INTO app_runs(id,app,version,started_at) VALUES(?,?,?,?)", {run->id, name, run->version, run->started});
    run->child = processes_.spawn(spec, [this, name](int status) { finished(name, status); });
  } catch (...) {
    running_.erase(name);
    throw;
  }
  auto file = std::make_shared<std::ofstream>(home_ + "/logs/apps/" + name + ".log", std::ios::app);
  *file << iso_time(now_ms()) << " --- " << run->id << " started by " << actor << '\n' << std::flush;
  ::close(run->child.in);
  std::weak_ptr<Run> weak = run;
  auto reader = [weak, file](bool error) {
    return [weak, file, error](std::string_view line) {
      *file << iso_time(now_ms()) << (error ? " ! " : "   ") << line.substr(0, 4000) << '\n' << std::flush;
      if (auto r = weak.lock(); r && error) {
        r->last_errors.emplace_back(line.substr(0, 500));
        if (r->last_errors.size() > 60) r->last_errors.pop_front();
      }
    };
  };
  run->out = LineChannel::open(loop_, run->child.out, run->child.out);
  run->err = LineChannel::open(loop_, run->child.err, run->child.err);
  run->out->on_line = reader(false);
  run->err->on_line = reader(true);
  bus_.publish("app.state", "info", "app:" + name, {{"app", name}, {"state", "running"}, {"run", run->id}, {"device", device}});
  return get(name);
}

void AppManager::stop(const std::string& name, const std::string& why) {
  auto it = running_.find(name);
  if (it == running_.end()) throw Error("APP_NOT_RUNNING", name + " is not running.");
  if (it->second->stop_reason.empty()) it->second->stop_reason = why;
  processes_.stop(it->second->child.pid, milliseconds(5000));
}

void AppManager::finished(const std::string& name, int status) {
  auto node = running_.extract(name);
  if (node.empty()) return;
  auto run = node.mapped();
  json exit = Processes::describe_exit(status);
  std::string outcome = !run->stop_reason.empty() ? run->stop_reason : exit.contains("signal") ? "crashed" : exit["code"] == 0 ? "completed" : "failed";
  bool bad = outcome == "crashed" || outcome == "failed" || outcome == "memory_limit";
  // Let the last lines of output arrive before the record is written.
  loop_.after(milliseconds(50), [this, run, exit, outcome, bad, name] {
    json details{{"exit", exit}, {"peak_memory_bytes", run->peak_memory}, {"device", run->device}};
    if (bad) details["errors"] = run->last_errors;
    try {
      storage_.query("UPDATE app_runs SET finished_at=?, outcome=?, details=? WHERE id=?", {now_ms(), outcome, details, run->id});
    } catch (const Error& e) {
      log_error("apps", "Could not record a finished run", {{"app", name}, {"error", e.to_json()}});
    }
    if (bad) {
      fs::create_directories(home_ + "/crash");
      std::ofstream(home_ + "/crash/" + run->id + ".json") << json{{"app", name}, {"version", run->version}, {"run", run->id}, {"outcome", outcome}, {"details", details}, {"runtime", kVersion}}.dump(2) << '\n';
    }
    bus_.publish("app.state", bad ? "error" : "info", "app:" + name, {{"app", name}, {"state", outcome}, {"run", run->id}, {"exit", exit}});
  });
  scheduler_.owner_gone(run->who.name);
}

void AppManager::check_limits() {
  for (auto& [name, run] : running_) {
    int64_t used = Processes::usage(run->child.pid).memory_bytes;
    run->peak_memory = std::max(run->peak_memory, used);
    if (run->stop_reason.empty() && run->memory_limit && used > run->memory_limit) {
      log_warn("apps", "Memory limit exceeded", {{"app", name}, {"used", used}, {"limit", run->memory_limit}});
      stop(name, "memory_limit");
    }
  }
}
std::optional<Principal> AppManager::principal(const std::string& token) const {
  for (auto& [name, run] : running_)
    if (run->token == token) return run->who;
  return std::nullopt;
}
}  // namespace yantra
