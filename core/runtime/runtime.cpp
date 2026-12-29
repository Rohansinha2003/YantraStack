#include "runtime.hpp"

#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <csignal>
#include <filesystem>
#include <fstream>

#include "../logging/log.hpp"

namespace yantra {
namespace fs = std::filesystem;

Runtime::Runtime(const Options& options) : options_(options) {
  const std::string home = options_.home;
  for (const char* d : {"", "/run", "/logs", "/logs/apps", "/crash", "/apps", "/app-data", "/drivers", "/keys"}) {
    fs::create_directories(home + d);
    ::chmod((home + d).c_str(), 0700);
  }
  lock_ = ::open((home + "/run/yantrad.lock").c_str(), O_CREAT | O_RDWR | O_CLOEXEC, 0600);
  if (lock_ < 0 || ::flock(lock_, LOCK_EX | LOCK_NB) != 0) throw Error("ALREADY_RUNNING", "Another yantrad is using " + home + ".");
  // Before anybody can find this process, so that a stop during the start is carried out as soon as it is complete.
  for (int s : {SIGTERM, SIGINT}) loop_.on_signal(s, [this] { loop_.stop(); });
  Log::get().open(home + "/logs/yantrad.log", options_.foreground);
  config_.load(home + "/config.json");
  Log::get().set_level(config_.text("runtime.log_level"));
  storage_ = std::make_unique<Storage>(home + "/journal.db");
  if (auto last = storage_->query("SELECT max(id) AS id FROM events")[0]["id"]; last.is_number()) bus_.continue_from(last);

  bus_.subscribe("*", [this](const Event& e) {
    if (e.topic == "task.progress") return;
    try {
      storage_->query("INSERT INTO events(id,at,topic,severity,source,data) VALUES(?,?,?,?,?,?)", {e.id, e.at, e.topic, e.severity, e.source, e.data});
      storage_ok_ = true;
    } catch (const Error& error) {
      storage_ok_ = false;
      log_error("storage", "Could not record an event", {{"topic", e.topic}, {"error", error.to_json()}});
    }
  });

  token_ = random_token();
  {
    const std::string path = home + "/run/admin.token";
    int fd = ::open(path.c_str(), O_CREAT | O_TRUNC | O_WRONLY | O_CLOEXEC, 0600);
    if (fd < 0 || ::write(fd, token_.data(), token_.size()) != static_cast<ssize_t>(token_.size())) throw Error("STORAGE_UNAVAILABLE", "Cannot write " + path + ".");
    ::fchmod(fd, 0600);
    ::close(fd);
  }
  std::ofstream(home + "/run/yantrad.pid") << ::getpid();

  auto paths = options_.driver_paths;
  paths.push_back(home + "/drivers");
  devices_ = std::make_unique<DeviceManager>(loop_, bus_, *storage_, config_, processes_, paths);
  scheduler_ = std::make_unique<Scheduler>(loop_, bus_, resources_, *devices_, *this, milliseconds(config_.integer("runtime.cancel_grace_ms")));
  devices_->attach(*scheduler_);
  const std::string socket = fs::canonical(home).string() + "/run/yantrad.sock";
  apps_ = std::make_unique<AppManager>(loop_, bus_, *storage_, config_, processes_, *scheduler_, *devices_, fs::canonical(home).string(), socket);
  recover();
  server_ = std::make_unique<Server>(loop_, home + "/run/yantrad.sock", [this](const std::string& token) -> std::optional<Principal> {
    if (token == token_) return principal_for_role("admin", "admin");
    return apps_->principal(token);
  });
  system_methods();
  device_methods();
  task_methods();
  app_methods();

  devices_->scan_drivers();
  devices_->load();
  probe_python();
  if (config_.flag("runtime.discovery")) watch_ports();
  prune();
  loop_.every(std::chrono::duration_cast<milliseconds>(std::chrono::hours(1)), [this] { prune(); });
  loop_.every(milliseconds(1000), [this] {
    if (home_lost_ || home_is_there()) return;
    home_lost_ = true;
    log_error("runtime", "The home folder was moved or deleted. Stopping.", {{"home", options_.home}});
    loop_.stop();
  });
}
Runtime::~Runtime() {
  if (server_) {
    if (devices_) devices_->shutdown();
    server_.reset();
    processes_.stop_all();
    if (!home_lost_)
      for (const char* f : {"/run/admin.token", "/run/yantrad.pid"}) ::unlink((options_.home + f).c_str());
    log_info("runtime", "Stopped");
  }
  if (lock_ >= 0) ::close(lock_);
}
void Runtime::run() {
  bus_.publish("system.started", "info", "runtime", {{"version", kVersion}, {"pid", ::getpid()}});
  log_info("runtime", "Ready", {{"version", kVersion}, {"home", options_.home}});
  service_.ready("Version " + std::string(kVersion));
  loop_.run();
  service_.stopping();
  bus_.publish("system.stopping", "info", "runtime", json::object());
  if (home_lost_) throw Error("HOME_LOST", "The home folder " + options_.home + " was moved or deleted while the runtime was using it.");
}
/// Without its folder nobody can reach this runtime any more, while it would still hold every device.
bool Runtime::home_is_there() const {
  struct stat mine{}, there{};
  return ::fstat(lock_, &mine) == 0 && ::stat((options_.home + "/run/yantrad.lock").c_str(), &there) == 0 && mine.st_dev == there.st_dev && mine.st_ino == there.st_ino;
}

/// After a crash or power loss the journal may say a task is running. Its real outcome is
/// unknown, so it is marked faulted for a person to check. Nothing is ever started again.
void Runtime::recover() {
  int64_t now = now_ms();
  for (auto& row : storage_->query("SELECT id,state,device FROM tasks WHERE state IN ('created','validating','queued','running','paused')")) {
    bool moving = row["state"] == "running" || row["state"] == "paused";
    std::string to = moving ? "faulted" : "cancelled";
    Error e("RUNTIME_RESTARTED", moving ? "The runtime stopped while this task was running. Check the machine before using it again." : "The runtime stopped before this task started.");
    storage_->transaction([&] {
      storage_->query("UPDATE tasks SET state=?, error=?, finished_at=? WHERE id=?", {to, e.to_json(), now, row["id"]});
      storage_->query("INSERT INTO task_transitions SELECT ?, coalesce(max(seq),0)+1, ?, ?, ?, ? FROM task_transitions WHERE task=?", {row["id"], row["state"], to, e.code, now, row["id"]});
    });
    bus_.publish("task.recovered", moving ? "error" : "warning", row["device"], {{"task", row["id"]}, {"from", row["state"]}, {"to", to}});
  }
  storage_->query("UPDATE app_runs SET finished_at=?, outcome='runtime_restarted' WHERE finished_at IS NULL", {now});
}
void Runtime::prune() {
  try {
    storage_->query("DELETE FROM events WHERE id <= (SELECT max(id) FROM events) - ?", {config_.integer("runtime.event_retention")});
    storage_->query("DELETE FROM tasks WHERE finished_at < ?", {now_ms() - config_.integer("runtime.task_retention_days") * 86400000});
  } catch (const Error& e) {
    log_warn("storage", "Could not remove old records", e.to_json());
  }
}
void Runtime::save(const Task& t, State from, const std::string& reason) {
  storage_->transaction([&] {
    storage_->query("INSERT INTO tasks(id,device,capability,owner,state,args,plan,result,error,stage,progress,priority,timeout_ms,simulated,created_at,started_at,finished_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET state=excluded.state, plan=excluded.plan, result=excluded.result, error=excluded.error, stage=excluded.stage, progress=excluded.progress, started_at=excluded.started_at, finished_at=excluded.finished_at",
                    {t.id, t.device, t.capability, t.owner, name(t.state), t.args, t.plan, t.result, t.error, t.stage, t.progress, t.priority, t.timeout_ms, t.simulated, t.created_at,
                     t.started_at ? json(t.started_at) : json(), t.finished_at ? json(t.finished_at) : json()});
    storage_->query("INSERT INTO task_transitions VALUES(?,?,?,?,?,?)", {t.id, t.transitions, t.transitions ? name(from) : "", name(t.state), reason, now_ms()});
  });
}
void Runtime::audit(const std::string& actor, const std::string& action, const std::string& target, const std::string& outcome, const json& details) {
  storage_->query("INSERT INTO audit(at,actor,action,target,outcome,details) VALUES(?,?,?,?,?,?)", {now_ms(), actor, action, target, outcome, details});
}

// --- Helpers written in Python --------------------------------------------------------------

void Runtime::probe_python() {
  SpawnSpec spec;
  spec.argv = {config_.text("runtime.python"), "-c",
               "import json,sys\ntry:\n import yantrastack as y;from yantrastack.paths import for_apps;print(json.dumps({'ok':True,'version':sys.version.split()[0],'sdk':y.__version__,'paths':for_apps()}))\n"
               "except ImportError as e:print(json.dumps({'ok':False,'message':'The yantrastack package is not installed for '+sys.executable+': '+str(e)}))"};
  if (spec.argv[0].find('/') == std::string::npos) spec.argv.insert(spec.argv.begin(), "/usr/bin/env");
  try {
    Child c = processes_.spawn(spec, [this](int) { loop_.after(milliseconds(20), [this] { python_checked(); }); });
    ::close(c.in);
    ::close(c.err);
    auto out = LineChannel::open(loop_, c.out, c.out);
    out->on_line = [this](std::string_view line) {
      json r = json::parse(line, nullptr, false);
      if (!r.is_object()) return;
      python_ = r;
      std::vector<std::string> readable;
      for (auto& p : r.value("paths", json::array())) {
        std::error_code ec;
        readable.push_back(p);
        if (auto real = fs::canonical(p.get<std::string>(), ec); !ec) readable.push_back(real.string());
      }
      apps_->set_readable(readable);
      python_checked();
    };
    helpers_.push_back(out);
  } catch (const Error& e) {
    python_ = {{"ok", false}, {"message", e.what()}};
    python_checked();
  }
}
/// The sandbox needs to know where Python lives, so applications wait for this.
void Runtime::python_checked() {
  python_checked_ = true;
  for (auto& go : std::exchange(waiting_for_python_, {})) go();
}
void Runtime::watch_ports() {
  SpawnSpec spec;
  spec.argv = {config_.text("runtime.python"), "-m", "yantrastack.discovery", "--watch"};
  if (spec.argv[0].find('/') == std::string::npos) spec.argv.insert(spec.argv.begin(), "/usr/bin/env");
  try {
    Child c = processes_.spawn(spec, [](int status) { log_warn("discovery", "The port watcher stopped", Processes::describe_exit(status)); });
    ::close(c.err);
    auto channel = LineChannel::open(loop_, c.out, c.in);  // closing its input tells it to stop
    channel->on_line = [this](std::string_view line) {
      json r = json::parse(line, nullptr, false);
      if (!r.is_object() || !r.contains("ports")) return;
      bool first = ports_.empty() && r["ports"].empty();
      ports_ = r["ports"];
      if (!first) bus_.publish("discovery.changed", "info", "discovery", {{"ports", ports_}});
    };
    helpers_.push_back(channel);
  } catch (const Error& e) {
    log_warn("discovery", "Cannot watch for USB devices", e.to_json());
  }
}

// --- Methods --------------------------------------------------------------------------------

json Runtime::status() {
  auto u = Processes::usage(::getpid(), false);  // drivers and applications are reported one by one
  json devices = devices_->list(), armed = json::array();
  int online = 0;
  for (auto& d : devices) {
    online += d["link"] == "online";
    if (!d["armed_until"].is_null()) armed.push_back(d["id"]);
  }
  return {{"version", kVersion}, {"pid", ::getpid()}, {"started_at", started_}, {"uptime_s", (now_ms() - started_) / 1000}, {"memory_bytes", u.memory_bytes},
          {"cpu_seconds", u.cpu_seconds}, {"devices", {{"total", devices.size()}, {"online", online}}}, {"tasks", {{"active", scheduler_->active().size()}}},
          {"apps", {{"running", apps_->running()}}}, {"storage", {{"ok", storage_ok_}}},
          {"safety", {{"physical_motion_allowed", config_.flag("safety.allow_physical_motion")}, {"armed", armed}}}};
}
json Runtime::doctor() {
  json checks = json::array();
  auto add = [&](const char* name, const char* level, const std::string& message) { checks.push_back({{"check", name}, {"result", level}, {"message", message}}); };
  try {
    storage_->query("SELECT 1");
    add("storage", "ok", "The local journal is readable (schema " + std::to_string(storage_->schema_version()) + ").");
  } catch (const Error& e) {
    add("storage", "fail", e.what());
  }
  add("python", python_.value("ok", false) ? "ok" : "fail", python_.value("ok", false) ? "Python " + python_.value("version", "") + " with yantrastack " + python_.value("sdk", "") : python_.value("message", ""));
  const Sandbox box = sandbox();
  add("sandbox", box.problem.empty() ? "ok" : "warn", box.problem.empty() ? "Applications run in " + box.kind + "." : "Applications will not start. " + box.problem);
  json drivers = devices_->drivers();
  int bad = 0;
  for (auto& d : drivers)
    if (!d["compatible"].get<bool>()) add("driver", "warn", d["name"].get<std::string>() + ": " + d["problems"][0].get<std::string>()), ++bad;
  add("drivers", drivers.empty() ? "warn" : "ok", std::to_string(drivers.size() - static_cast<size_t>(bad)) + " usable drivers.");
  for (auto& d : devices_->list())
    if (!d["fault"].is_null()) add("device", "warn", d["id"].get<std::string>() + ": " + d["fault"]["message"].get<std::string>());
  add("motion", "ok", config_.flag("safety.allow_physical_motion") ? "Physical motion is allowed for commissioned, armed devices." : "Physical motion is off.");
  return checks;
}

void Runtime::system_methods() {
  auto& s = *server_;
  s.simple("session.whoami", "", [](Server::Call& c) { return json{{"name", c.who.name}, {"role", c.who.role}, {"grants", c.who.grants}}; });
  s.simple("system.status", "system.read", [this](Server::Call&) { return status(); });
  s.simple("system.methods", "system.read", [this](Server::Call&) { return server_->methods(); });
  s.simple("system.doctor", "system.read", [this](Server::Call&) { return doctor(); });
  s.simple("system.stop", "system.admin", [this](Server::Call& c) {
    audit(c.who.name, "system.stop", "runtime", "ok");
    loop_.after(milliseconds(50), [this] { loop_.stop(); });
    return json{{"stopping", true}};
  });
  s.simple("config.list", "config.read", [this](Server::Call&) { return config_.describe(); });
  s.simple("config.set", "config.write", [this](Server::Call& c) {
    const std::string key = c.need<std::string>("key");
    json before = config_.get(key);
    config_.set(key, c.need<json>("value"));
    audit(c.who.name, "config.set", key, "ok", {{"from", before}, {"to", config_.get(key)}});
    Log::get().set_level(config_.text("runtime.log_level"));
    scheduler_->set_cancel_grace(milliseconds(config_.integer("runtime.cancel_grace_ms")));
    if (!config_.flag("safety.allow_physical_motion"))
      for (auto& d : devices_->list()) devices_->disarm(d["id"], "physical motion was turned off");
    bus_.publish("config.changed", "info", "config", {{"key", key}, {"by", c.who.name}});
    return json{{"key", key}, {"value", config_.get(key)}};
  });
  s.simple("logs.tail", "logs.read", [](Server::Call& c) { return Log::get().tail(static_cast<size_t>(std::clamp<int64_t>(c.get<int64_t>("limit", 200), 1, 2000)), c.get<std::string>("component", ""), c.get<std::string>("level", "")); });
  s.simple("audit.list", "audit.read", [this](Server::Call& c) {
    json out = json::array();
    for (auto& r : storage_->query("SELECT * FROM audit WHERE id < ? ORDER BY id DESC LIMIT ?", {c.get<int64_t>("before", INT64_MAX), std::clamp<int64_t>(c.get<int64_t>("limit", 100), 1, 1000)})) {
      r["details"] = json::parse(r["details"].get<std::string>());
      out.push_back(r);
    }
    return out;
  });
  // Whoever may read tasks may also follow them.
  auto check_topic = [](const Server::Call& c, const std::string& topic) {
    if (topic.rfind("task.", 0) != 0 || !c.who.allows("tasks.read")) c.who.require("events.read");
  };
  s.simple("events.recent", "", [this, check_topic](Server::Call& c) {
    json out = json::array();
    std::string topic = c.get<std::string>("topic", "*");
    check_topic(c, topic);
    std::replace(topic.begin(), topic.end(), '*', '%');
    for (auto& r : storage_->query("SELECT * FROM events WHERE topic LIKE ? AND id < ? ORDER BY id DESC LIMIT ?", {topic, c.get<int64_t>("before", INT64_MAX), std::clamp<int64_t>(c.get<int64_t>("limit", 100), 1, 1000)})) {
      r["data"] = json::parse(r["data"].get<std::string>());
      out.push_back(r);
    }
    return out;
  });
  s.simple("events.subscribe", "", [this, check_topic](Server::Call& c) {
    const std::string topic = c.get<std::string>("topic", "*");
    check_topic(c, topic);
    int64_t stream = c.session.next_stream++;
    Server::Session* session = &c.session;  // std::map nodes are stable, and the stream ends with the session
    uint64_t sub = bus_.subscribe(topic, [session, stream](const Event& e) {
      json p = e.to_json();
      p["stream"] = stream;
      session->notify("event", p, e.topic == "task.progress");
    });
    session->streams[stream] = [this, sub] { bus_.unsubscribe(sub); };
    return json{{"stream", stream}};
  });
  s.simple("streams.close", "", [](Server::Call& c) {
    auto node = c.session.streams.extract(c.need<int64_t>("stream"));
    if (!node.empty()) node.mapped()();
    return json{{"closed", !node.empty()}};
  });
}

void Runtime::device_methods() {
  auto& s = *server_;
  s.simple("drivers.list", "drivers.read", [this](Server::Call&) { return devices_->drivers(); });
  s.simple("drivers.get", "drivers.read", [this](Server::Call& c) { return devices_->driver(c.need<std::string>("name")); });
  s.simple("drivers.rescan", "devices.manage", [this](Server::Call&) { devices_->scan_drivers(); return devices_->drivers(); });
  s.simple("devices.list", "devices.read", [this](Server::Call&) { return devices_->list(); });
  s.simple("devices.get", "devices.read", [this](Server::Call& c) { return devices_->get(c.need<std::string>("device")); });
  s.simple("devices.discover", "devices.read", [this](Server::Call&) {
    json out = json::array();
    json drivers = devices_->drivers(), devices = devices_->list();
    for (json port : ports_) {
      json matches = json::array();
      for (auto& d : drivers) {
        for (auto& u : d.value("usb", json::array()))
          if (port.value("vid", "?") == u.value("vid", "") && port.value("pid", "?") == u.value("pid", "")) matches.push_back({{"driver", d["name"]}, {"name", u.value("name", d["name"])}});
        for (auto& kind : d.value("finds", json::array()))
          if (kind == port.value("kind", "serial")) matches.push_back({{"driver", d["name"]}, {"name", port.value("product", d["name"].get<std::string>())}});
      }
      port["matches"] = matches;
      port["device"] = nullptr;
      for (auto& d : devices)
        if (d["config"].value("port", "") == port.value("path", "?")) port["device"] = d["id"];
      out.push_back(port);
    }
    return out;
  });
  s.simple("devices.add", "devices.manage", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("device");
    devices_->add(id, c.need<std::string>("driver"), c.get<json>("config", json::object()), c.get<bool>("auto_connect", true));
    audit(c.who.name, "devices.add", id, "ok");
    return devices_->get(id);
  });
  s.simple("devices.remove", "devices.manage", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("device");
    devices_->remove(id);
    audit(c.who.name, "devices.remove", id, "ok");
    return json{{"removed", id}};
  });
  s.method("devices.connect", "devices.control", [this](Server::Call& c, Server::Respond r) { devices_->connect(c.need<std::string>("device"), r); });
  s.simple("devices.disconnect", "devices.control", [this](Server::Call& c) {
    devices_->disconnect(c.need<std::string>("device"), "requested by " + c.who.name);
    return devices_->get(c.need<std::string>("device"));
  });
  s.method("devices.read", "devices.read", [this](Server::Call& c, Server::Respond r) { devices_->ask(c.need<std::string>("device"), "read_state", {{"channels", c.get<json>("channels", nullptr)}}, r); });
  s.method("devices.query", "devices.read", [this](Server::Call& c, Server::Respond r) {
    devices_->ask(c.need<std::string>("device"), "query", {{"name", c.need<std::string>("name")}, {"params", c.get<json>("params", json::object())}}, r);
  });
  s.simple("devices.watch", "devices.read", [this](Server::Call& c) {
    int64_t stream = c.session.next_stream++;
    Server::Session* session = &c.session;
    uint64_t w = devices_->watch(c.need<std::string>("device"), c.get<double>("hz", 5), [session, stream](const json& message) {
      json p = message;
      p["stream"] = stream;
      session->notify("telemetry", p, true);
    });
    session->streams[stream] = [this, w] { devices_->unwatch(w); };
    return json{{"stream", stream}};
  });
  auto guarded = [this](const Server::Call& c, const char* action, const std::string& id, const std::function<json()>& work) {
    try {
      json out = work();
      audit(c.who.name, action, id, "ok");
      return out;
    } catch (const Error& e) {
      audit(c.who.name, action, id, e.code);
      throw;
    }
  };
  s.simple("devices.commission", "devices.commission", [this, guarded](Server::Call& c) {
    const std::string id = c.need<std::string>("device");
    return guarded(c, "devices.commission", id, [&] { devices_->commission(id, c.need<json>("record"), c.who.name); return devices_->get(id); });
  });
  s.simple("devices.arm", "devices.arm", [this, guarded](Server::Call& c) {
    const std::string id = c.need<std::string>("device");
    return guarded(c, "devices.arm", id, [&] { return devices_->arm(id, c.get<int64_t>("ttl_s", 60), c.who.name); });
  });
  s.simple("devices.disarm", "devices.control", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("device");
    devices_->disarm(id, "requested by " + c.who.name);
    audit(c.who.name, "devices.disarm", id, "ok");
    return devices_->get(id);
  });
  s.simple("resources.list", "devices.read", [this](Server::Call&) { return resources_.to_json(now_ms()); });
  s.simple("resources.lease", "resources.lease", [this](Server::Call& c) {
    const std::string resource = c.need<std::string>("resource");
    devices_->get(resource.substr(0, resource.find('/')));
    int64_t ttl = std::clamp<int64_t>(c.get<int64_t>("ttl_s", 60), 1, 3600);
    resources_.lease(resource, c.who.name, ttl * 1000, now_ms());
    loop_.after(milliseconds(ttl * 1000 + 10), [this] { scheduler_->pump(); });
    return json{{"resource", resource}, {"owner", c.who.name}, {"ttl_s", ttl}};
  });
  s.simple("resources.release", "resources.lease", [this](Server::Call& c) {
    bool released = resources_.unlease(c.need<std::string>("resource"), c.who.name);
    scheduler_->pump();
    return json{{"released", released}};
  });
}

json Runtime::task_row(const json& row) const {
  json out = row;
  for (const char* key : {"args", "plan", "result", "error"}) out[key] = row[key].is_string() ? json::parse(row[key].get<std::string>()) : json();
  out["simulated"] = row["simulated"] != 0;
  return out;
}
json Runtime::task(const std::string& id) {
  if (const Task* t = scheduler_->find(id)) return t->to_json();
  auto rows = storage_->query("SELECT * FROM tasks WHERE id=?", {id});
  if (rows.empty()) throw Error("UNKNOWN_TASK", "There is no task called " + id + ".");
  return task_row(rows[0]);
}
/// Applications may only steer their own tasks.
void Runtime::own(const Server::Call& c, const std::string& id) {
  const Task* t = scheduler_->find(id);
  if (!t) {
    json done = task(id);
    throw Error("TASK_NOT_ACTIVE", "Task " + id + " has already " + (done["state"] == "completed" ? "completed." : "ended (" + done["state"].get<std::string>() + ")."));
  }
  if (c.who.role == "app" && t->owner != c.who.name) throw Error("PERMISSION_DENIED", "This task belongs to " + t->owner + ".");
}

/// How long ago a command was given. One from the future comes from another clock, so its age is unknown.
int64_t Runtime::age_of(int64_t issued_at) const {
  const int64_t age = now_ms() - issued_at;
  if (age < -1000) throw Error("STALE_COMMAND", "This command is dated " + std::to_string(-age) + " ms in the future, so nobody can tell how old it is. Set the clocks of both computers.");
  return std::max<int64_t>(age, 0);
}

void Runtime::task_methods() {
  auto& s = *server_;
  auto request = [](Server::Call& c) {
    Scheduler::Request r;
    r.device = c.need<std::string>("device");
    r.capability = c.need<std::string>("capability");
    r.args = c.get<json>("args", json::object());
    r.owner = c.who.name;
    r.timeout_ms = c.get<int64_t>("timeout_ms", 60000);
    r.priority = static_cast<int>(std::clamp<int64_t>(c.get<int64_t>("priority", 0), -10, c.who.role == "app" ? 0 : 10));
    r.reject_if_busy = c.get<std::string>("on_busy", "queue") == "reject";
    c.who.require("tasks.run", r.capability + "@" + r.device);
    return r;
  };
  auto create = [this, request](Server::Call& c) {
    const std::string id = scheduler_->create(request(c)).id;
    if (c.get<bool>("while_connected", false)) {  // for programs that steer or watch over what they started
      auto [it, first] = tied_.try_emplace(c.session.id);
      if (first)
        c.session.cleanup.push_back([this, session = c.session.id] {
          const auto tied = tied_.extract(session);
          for (auto& task : tied.mapped())
            if (scheduler_->find(task)) scheduler_->cancel(task, "the program that started it has gone");
        });
      std::erase_if(it->second, [this](const std::string& task) { return !scheduler_->find(task); });
      it->second.insert(id);
    }
    return id;
  };
  auto start = [this](const Server::Call& c, const std::string& id, Server::Respond respond) {
    own(c, id);
    const Task* t = scheduler_->find(id);
    c.who.require("tasks.run", t->capability + "@" + t->device);
    int64_t issued = c.get<int64_t>("issued_at", 0), limit = config_.integer("safety.max_command_age_ms");
    if (!issued && t->physical_motion && !t->simulated) throw Error("INVALID_REQUEST", "Starting a physical task needs issued_at.");
    if (issued && age_of(issued) > limit) throw Error("STALE_COMMAND", "This start request is " + std::to_string(age_of(issued)) + " ms old. The limit is " + std::to_string(limit) + " ms.");
    scheduler_->start(id, c.get<std::string>("basis", ""), [this, id, respond](const Task*, const Error* error) {
      if (error && error->code != "TASK_ENDED") {
        Error e(error->code, error->what(), error->details);
        if (e.details.is_object()) e.details["task"] = id;
        return respond(nullptr, &e);
      }
      respond(task(id), nullptr);
    });
  };
  s.method("tasks.check", "", [this, request](Server::Call& c, Server::Respond r) { scheduler_->check(request(c), r); });
  s.method("tasks.create", "", [this, create](Server::Call& c, Server::Respond r) { r(task(create(c)), nullptr); });
  s.method("tasks.plan", "", [this](Server::Call& c, Server::Respond r) {
    const std::string id = c.need<std::string>("task");
    own(c, id);
    scheduler_->plan(id, [this, id, r](const Task*, const Error* e) { e ? r(nullptr, e) : r(task(id), nullptr); });
  });
  s.method("tasks.start", "", [start](Server::Call& c, Server::Respond r) { start(c, c.need<std::string>("task"), r); });
  s.method("tasks.run", "", [create, start](Server::Call& c, Server::Respond r) { start(c, create(c), r); });
  s.simple("tasks.steer", "", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("task");
    own(c, id);
    const Task* t = scheduler_->find(id);
    c.who.require("tasks.run", t->capability + "@" + t->device);
    scheduler_->steer(id, c.need<json>("set_points"), milliseconds(age_of(c.need<int64_t>("issued_at"))));
    return json::object();
  });
  s.simple("tasks.cancel", "", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("task");
    own(c, id);
    if (c.who.role != "app") c.who.require("tasks.cancel");
    scheduler_->cancel(id, c.get<std::string>("reason", "requested by " + c.who.name));
    return task(id);
  });
  for (const char* what : {"pause", "resume"})
    s.method(std::string("tasks.") + what, "", [this, pause = std::string(what) == "pause"](Server::Call& c, Server::Respond r) {
      const std::string id = c.need<std::string>("task");
      own(c, id);
      if (c.who.role != "app") c.who.require("tasks.cancel");
      auto reply = [this, id, r](const Task*, const Error* e) { e ? r(nullptr, e) : r(task(id), nullptr); };
      pause ? scheduler_->pause(id, reply) : scheduler_->resume(id, reply);
    });
  s.simple("tasks.get", "tasks.read", [this](Server::Call& c) {
    const std::string id = c.need<std::string>("task");
    json out = task(id);
    out["transitions"] = storage_->query("SELECT seq,from_state,to_state,reason,at FROM task_transitions WHERE task=? ORDER BY seq", {id});
    return out;
  });
  s.simple("tasks.list", "tasks.read", [this](Server::Call& c) {
    std::string where = "1=1";
    std::vector<json> params;
    for (const char* key : {"device", "state", "owner"})
      if (auto v = c.get<std::string>(key, ""); !v.empty()) where += std::string(" AND ") + key + "=?", params.push_back(v);
    if (c.get<bool>("active", false)) where += " AND state IN ('validating','queued','running','paused')";
    if (auto before = c.get<std::string>("before", ""); !before.empty()) where += " AND id < ?", params.push_back(before);
    params.push_back(std::clamp<int64_t>(c.get<int64_t>("limit", 50), 1, 500));
    json out = json::array();
    for (auto& row : storage_->query("SELECT * FROM tasks WHERE " + where + " ORDER BY id DESC LIMIT ?", params)) {
      const Task* live = scheduler_->find(row["id"]);  // progress is only kept in memory while running
      out.push_back(live ? live->to_json() : task_row(row));
    }
    return out;
  });
  s.method("tasks.wait", "tasks.read", [this](Server::Call& c, Server::Respond r) {
    const std::string id = c.need<std::string>("task");
    if (!scheduler_->find(id)) return r(task(id), nullptr);
    auto answered = std::make_shared<bool>(false);
    uint64_t timer = loop_.after(milliseconds(std::clamp<int64_t>(c.get<int64_t>("timeout_ms", 60000), 1, 3600000)), [this, id, r, answered] {
      if (std::exchange(*answered, true)) return;
      r(task(id), nullptr);
    });
    scheduler_->when_finished(id, [this, r, answered, timer](const Task& t) {
      if (std::exchange(*answered, true)) return;
      loop_.cancel(timer);
      r(t.to_json(), nullptr);
    });
  });
}

void Runtime::app_methods() {
  auto& s = *server_;
  s.simple("apps.list", "apps.read", [this](Server::Call&) { return apps_->list(); });
  s.simple("apps.get", "apps.read", [this](Server::Call& c) {
    json out = apps_->get(c.need<std::string>("app"));
    out["runs"] = apps_->runs(out["name"], 20);
    return out;
  });
  s.simple("apps.install", "apps.manage", [this](Server::Call& c) {
    apps_->install(c.params);
    audit(c.who.name, "apps.install", c.need<std::string>("name"), "ok", {{"version", c.need<std::string>("version")}});
    return apps_->get(c.need<std::string>("name"));
  });
  s.simple("apps.uninstall", "apps.manage", [this](Server::Call& c) {
    apps_->uninstall(c.need<std::string>("app"));
    audit(c.who.name, "apps.uninstall", c.need<std::string>("app"), "ok");
    return json{{"removed", c.need<std::string>("app")}};
  });
  s.method("apps.start", "apps.control", [this](Server::Call& c, Server::Respond r) {
    auto go = [this, r, who = c.who.name, app = c.need<std::string>("app"), device = c.get<std::string>("device", ""), args = c.get<json>("args", json::object())] {
      try {
        json out = apps_->start(app, device, args, who);
        audit(who, "apps.start", app, "ok", {{"device", device}});
        r(out, nullptr);
      } catch (const Error& e) {
        r(nullptr, &e);
      } catch (const std::exception& e) {
        Error bad("INVALID_REQUEST", e.what());
        r(nullptr, &bad);
      }
    };
    if (python_checked_) go();
    else waiting_for_python_.push_back(go);
  });
  s.simple("apps.stop", "apps.control", [this](Server::Call& c) {
    apps_->stop(c.need<std::string>("app"), "stopped");
    return apps_->get(c.need<std::string>("app"));
  });
  s.simple("apps.logs", "logs.read", [this](Server::Call& c) {
    const std::string name = apps_->get(c.need<std::string>("app"))["name"];
    std::ifstream in(options_.home + "/logs/apps/" + name + ".log");
    std::deque<std::string> lines;
    for (std::string line; std::getline(in, line);) {
      lines.push_back(line);
      if (lines.size() > static_cast<size_t>(std::clamp<int64_t>(c.get<int64_t>("limit", 200), 1, 2000))) lines.pop_front();
    }
    return json(lines);
  });
}
}  // namespace yantra
