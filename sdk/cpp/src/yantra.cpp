#include "yantra/yantra.hpp"

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <map>
#include <mutex>
#include <numbers>
#include <thread>

namespace yantra {
namespace {
using namespace std::chrono_literals;

std::string env(const char* name, const std::string& otherwise = "") {
  const char* v = std::getenv(name);
  return v && *v ? v : otherwise;
}
std::string home() { return env("YANTRA_HOME", env("HOME", ".") + "/.yantra"); }

template <class T>
[[noreturn]] void raise(const std::string& code, const std::string& message, const json& details) { throw T(code, message, details); }
using Raise = void (*)(const std::string&, const std::string&, const json&);
const std::map<std::string_view, Raise>& classes() {
  static const std::map<std::string_view, Raise> known{
#include "error_codes.inc"
  };
  return known;
}
[[noreturn]] void throw_code(const std::string& code, const std::string& message, const json& details) {
  if (auto it = classes().find(code); it != classes().end()) it->second(code, message, details);
  throw Error(code, message, details);
}

struct Unit { std::string_view dimension; double factor; };
Unit unit_of(std::string_view name) {
  constexpr double deg = std::numbers::pi / 180;
  static const std::map<std::string_view, Unit> units{{"m", {"length", 1}}, {"cm", {"length", 0.01}}, {"mm", {"length", 0.001}}, {"rad", {"angle", 1}}, {"deg", {"angle", deg}},
    {"m/s", {"speed", 1}}, {"mm/s", {"speed", 0.001}}, {"rad/s", {"turn rate", 1}}, {"deg/s", {"turn rate", deg}}, {"s", {"time", 1}}, {"ms", {"time", 0.001}}};
  auto it = units.find(name);
  return it == units.end() ? Unit{"", 0} : it->second;
}
bool finished(const std::string& state) { return state == "completed" || state == "failed" || state == "cancelled" || state == "faulted"; }
std::int64_t now_ms() { return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count(); }
}  // namespace

json quantity(const json& value, std::string_view unit, std::string_view frame) {
  json q{{"value", value}, {"unit", unit}};
  if (!frame.empty()) q["frame"] = frame;
  return q;
}

json convert(const json& q, std::string_view unit) {
  const std::string from = q.at("unit");
  const Unit a = unit_of(from), b = unit_of(unit);
  if (from == unit) return q;
  if (a.dimension.empty() || a.dimension != b.dimension) throw InvalidArguments("UNIT_MISMATCH", "Cannot convert " + from + " to " + std::string(unit) + ".");
  const auto one = [&](double v) { return std::round(v * a.factor / b.factor * 1e12) / 1e12; };
  json out = q;
  out["unit"] = unit;
  if (q.at("value").is_array()) for (auto& v : out["value"]) v = one(v.get<double>());
  else out["value"] = one(q.at("value").get<double>());
  return out;
}

// --- Connection: one thread reads, another calls the listeners, so that listeners may make calls. ---

struct Subscription::Core {
  int fd = -1;
  std::mutex lock;
  std::condition_variable news;
  int next = 1;
  bool closed = false;
  std::map<int, std::promise<json>> pending;
  std::map<int, std::shared_ptr<Listener>> listeners;
  std::map<int, std::vector<json>> early;  // events that came before the call that asked for them returned
  std::deque<std::pair<std::shared_ptr<Listener>, json>> events;
  std::thread reader, caller;
  json session;

  ~Core() {
    if (fd >= 0) ::close(fd);
  }

  std::future<json> submit(const std::string& method, json params) {
    std::lock_guard hold(lock);
    if (closed) throw ConnectionFailed("RUNTIME_STOPPED", "The connection to the runtime is closed.");
    const int id = next++;
    auto future = pending[id].get_future();
    const std::string line = json{{"jsonrpc", "2.0"}, {"id", id}, {"method", method}, {"params", std::move(params)}}.dump() + "\n";
    for (std::size_t sent = 0; sent < line.size();) {
      const auto n = ::send(fd, line.data() + sent, line.size() - sent, 0);
      if (n < 0 && errno == EINTR) continue;
      if (n <= 0) {
        pending.erase(id);
        throw ConnectionFailed("RUNTIME_STOPPED", "The runtime closed the connection.");
      }
      sent += static_cast<std::size_t>(n);
    }
    return future;
  }

  void read() {
    std::string buffer;
    char part[65536];
    for (;;) {
      const auto n = ::recv(fd, part, sizeof part, 0);
      if (n < 0 && errno == EINTR) continue;
      if (n <= 0) break;
      buffer.append(part, static_cast<std::size_t>(n));
      std::size_t start = 0;
      for (std::size_t end; (end = buffer.find('\n', start)) != std::string::npos; start = end + 1) {
        const json m = json::parse(buffer.begin() + static_cast<std::ptrdiff_t>(start), buffer.begin() + static_cast<std::ptrdiff_t>(end), nullptr, false);
        if (m.is_object()) receive(m);
      }
      buffer.erase(0, start);
    }
    std::lock_guard hold(lock);
    closed = true;
    for (auto& [id, p] : pending) p.set_exception(std::make_exception_ptr(ConnectionFailed("RUNTIME_STOPPED", "The runtime stopped.")));
    pending.clear();
    news.notify_all();
  }

  void receive(const json& m) {
    std::lock_guard hold(lock);
    if (m.contains("method")) {
      const json& params = m.at("params");
      const int stream = params.at("stream");
      if (auto it = listeners.find(stream); it != listeners.end()) {
        events.emplace_back(it->second, params);
        news.notify_all();
      } else if (auto& waiting = early[stream]; waiting.size() < 100) {
        waiting.push_back(params);
      }
      return;
    }
    const auto it = pending.find(m.value("id", 0));
    if (it == pending.end()) return;
    if (m.contains("error")) {
      const json& e = m.at("error");
      const json data = e.value("data", json::object());
      try {
        throw_code(data.value("code", "INTERNAL"), e.value("message", ""), data.value("details", json::object()));
      } catch (...) {
        it->second.set_exception(std::current_exception());
      }
    } else {
      it->second.set_value(m.at("result"));
    }
    pending.erase(it);
  }

  void deliver() {
    std::unique_lock hold(lock);
    for (;;) {
      news.wait(hold, [&] { return closed || !events.empty(); });
      if (events.empty()) return;
      auto [listener, message] = std::move(events.front());
      events.pop_front();
      hold.unlock();
      try {
        (*listener)(message);
      } catch (const std::exception& e) {  // a faulty listener must not stop the others
        std::fprintf(stderr, "yantra: an event listener failed: %s\n", e.what());
      }
      hold.lock();
    }
  }
};

Subscription& Subscription::operator=(Subscription&& other) noexcept {
  if (this != &other) {
    close();
    core_ = std::exchange(other.core_, {});
    stream_ = std::exchange(other.stream_, 0);
  }
  return *this;
}

void Subscription::close() noexcept {
  const auto core = std::exchange(core_, {}).lock();
  if (!core || !stream_) return;
  try {
    {
      std::lock_guard hold(core->lock);
      core->listeners.erase(stream_);
    }
    core->submit("streams.close", {{"stream", stream_}});  // the reply is not needed
  } catch (...) {}
}

Runtime::Runtime(const Options& options) : core_(std::make_shared<Subscription::Core>()) {
  const std::string path = !options.socket.empty() ? options.socket : env("YANTRA_SOCKET", home() + "/run/yantrad.sock");
  std::string token = !options.token.empty() ? options.token : env("YANTRA_TOKEN");
  if (token.empty()) {
    std::ifstream file(home() + "/run/admin.token");
    if (!(file >> token)) throw ConnectionFailed("RUNTIME_UNREACHABLE", "The runtime is not running. Start it with: yantra start");
  }
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  if (path.size() >= sizeof address.sun_path) throw ConnectionFailed("RUNTIME_UNREACHABLE", "The path of the socket is too long: " + path);
  std::copy(path.begin(), path.end(), address.sun_path);
  core_->fd = ::socket(AF_UNIX, SOCK_STREAM, 0);
#ifdef SO_NOSIGPIPE
  const int on = 1;
  ::setsockopt(core_->fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
#else
  std::signal(SIGPIPE, SIG_IGN);
#endif
  if (core_->fd < 0 || ::connect(core_->fd, reinterpret_cast<const sockaddr*>(&address), sizeof address) != 0)
    throw ConnectionFailed("RUNTIME_UNREACHABLE", "Cannot reach the runtime at " + path + ": " + std::strerror(errno));
  core_->reader = std::thread([core = core_] { core->read(); });
  core_->caller = std::thread([core = core_] { core->deliver(); });
  try {
    core_->session = call("session.open", {{"token", token}}, 10s);
  } catch (...) {
    shut();
    throw;
  }
}

Runtime::~Runtime() { shut(); }

void Runtime::shut() noexcept {
  ::shutdown(core_->fd, SHUT_RDWR);
  for (auto* t : {&core_->reader, &core_->caller})
    if (t->joinable()) t->get_id() == std::this_thread::get_id() ? t->detach() : t->join();  // a listener may end its own connection
}

std::future<json> Runtime::submit(const std::string& method, json params) { return core_->submit(method, std::move(params)); }

json Runtime::call(const std::string& method, json params, std::chrono::milliseconds timeout) {
  auto reply = submit(method, std::move(params));
  if (reply.wait_for(timeout) != std::future_status::ready) throw ConnectionFailed("RUNTIME_TIMEOUT", "The runtime did not answer " + method + " in time.");
  return reply.get();
}

Subscription Runtime::listen(int stream, Listener listener) {
  std::lock_guard hold(core_->lock);
  auto shared = std::make_shared<Listener>(std::move(listener));
  core_->listeners[stream] = shared;
  if (auto it = core_->early.find(stream); it != core_->early.end()) {
    for (auto& m : it->second) core_->events.emplace_back(shared, std::move(m));
    core_->early.erase(it);
    core_->news.notify_all();
  }
  return {core_, stream};
}

Subscription Runtime::on(const std::string& topic, Listener listener) { return listen(call("events.subscribe", {{"topic", topic}}).at("stream"), std::move(listener)); }
Subscription Runtime::watch(const std::string& device, Listener listener, double hz) { return listen(call("devices.watch", {{"device", device}, {"hz", hz}}).at("stream"), std::move(listener)); }
const json& Runtime::session() const { return core_->session; }
bool Runtime::closed() const {
  std::lock_guard hold(core_->lock);
  return core_->closed;
}

// --- Tasks ---

std::string Plan::reason() const {
  std::string out;
  for (const auto& i : issues) out += (out.empty() ? "" : " ") + i.value("message", "");
  return out;
}

const Result& Result::raise() const {
  if (ok()) return *this;
  if (error.is_object()) throw_code(error.value("code", "FAILED"), error.value("message", ""), error.value("details", json::object()));
  throw Error(state == "cancelled" ? "CANCELLED" : "FAILED", "The task was " + state + ".");
}

Task::Task(std::shared_ptr<Runtime> runtime, std::string device, bool simulated, std::string capability, json args, TaskOptions options)
    : runtime_(std::move(runtime)), device_(std::move(device)), capability_(std::move(capability)), simulated_(simulated), args_(std::move(args)), options_(std::move(options)) {}

const std::string& Task::create() {
  if (id_.empty())
    id_ = runtime_->call("tasks.create", {{"device", device_}, {"capability", capability_}, {"args", args_}, {"timeout_ms", options_.timeout.count()}, {"on_busy", options_.on_busy}, {"while_connected", options_.while_connected}}).at("id");
  return id_;
}

Plan Task::plan() {
  const json p = runtime_->call("tasks.check", {{"device", device_}, {"capability", capability_}, {"args", args_}});
  Plan out;
  out.data = p;
  if (!p.is_object()) return out;
  out.valid = p.value("valid", false);
  out.basis = p.value("basis", "");
  out.issues = p.value("issues", json::array());
  if (const auto it = p.find("duration_s"); it != p.end() && it->is_number()) out.duration_s = it->get<double>();
  basis_ = out.basis;
  return out;
}

Task& Task::start(bool simulation) {
  if (simulation != simulated_)
    throw SafetyRefused("HARDWARE_NOT_CONFIRMED", simulated_ ? device_ + " is simulated, but simulation = false was requested." : device_ + " is physical hardware. Pass simulation = false to run on it.");
  runtime_->call("tasks.start", {{"task", create()}, {"basis", basis_}, {"issued_at", now_ms()}});
  return *this;
}

Result Task::wait() {
  for (;;) {
    const json t = runtime_->call("tasks.wait", {{"task", create()}, {"timeout_ms", 30000}}, 40s);
    const std::string state = t.at("state");
    if (!finished(state)) continue;
    Result r{t.at("id"), state, t.at("simulated"), std::nullopt, t.value("result", json()), t.value("error", json())};
    if (t.value("started_at", json()).is_number() && t.value("finished_at", json()).is_number()) r.duration_s = (t["finished_at"].get<double>() - t["started_at"].get<double>()) / 1000;
    id_.clear();  // the next run is a new task; it never resumes this one
    basis_.clear();
    return r;
  }
}

Result Task::run(const RunOptions& options) {
  Subscription progress;
  if (options.on_progress)
    progress = runtime_->on("task.progress", [id = create(), report = options.on_progress](const json& e) {
      const json& d = e.at("data");
      if (d.value("task", "") == id) report(d.value("progress", 0.0), d.value("stage", ""));
    });
  return start(options.simulation).wait();
}

std::future<json> Task::steer_async(json set_points) {
  if (id_.empty()) throw InvalidArguments("TASK_NOT_ACTIVE", "Only a running task can be steered. Start it first.");
  return runtime_->submit("tasks.steer", {{"task", id_}, {"set_points", std::move(set_points)}, {"issued_at", now_ms()}});
}
void Task::steer(json set_points) {
  auto reply = steer_async(std::move(set_points));
  if (reply.wait_for(5s) != std::future_status::ready) throw ConnectionFailed("RUNTIME_TIMEOUT", "The runtime did not answer tasks.steer in time.");
  (void)reply.get();
}
void Task::cancel() { runtime_->call("tasks.cancel", {{"task", create()}}); }
void Task::pause() { runtime_->call("tasks.pause", {{"task", create()}}); }
void Task::resume() { runtime_->call("tasks.resume", {{"task", create()}}); }

// --- Robots ---

Robot Robot::connect(const std::string& device, std::shared_ptr<Runtime> runtime) {
  if (!runtime) runtime = std::make_shared<Runtime>();
  json info = runtime->call("devices.get", {{"device", device}});
  if (info.at("link") != "online" && runtime->session().value("role", "") != "app") info = runtime->call("devices.connect", {{"device", device}}, 90s);
  return {std::move(runtime), std::move(info)};
}

json Robot::discover(Runtime& runtime) {
  json out = json::array();
  for (const auto& d : runtime.call("devices.list")) out.push_back({{"id", d["id"]}, {"driver", d["driver"]}, {"link", d["link"]}, {"simulated", d["simulated"]}});
  for (auto& p : runtime.call("devices.discover"))
    if (p.value("device", json()).is_null()) {
      p["id"] = nullptr;
      out.push_back(p);
    }
  return out;
}

std::vector<std::string> Robot::capabilities() const {
  std::vector<std::string> out;
  for (const auto& c : info_.at("capabilities")) out.push_back(c.at("name"));
  return out;
}

json Robot::describe(const std::string& capability) const {
  for (const auto& c : info_.at("capabilities"))
    if (c.at("name") == capability) return c;
  throw InvalidArguments("UNSUPPORTED_CAPABILITY", id() + " cannot do " + capability + ".");
}

Task Robot::task(const std::string& capability, json args, TaskOptions options) const {
  (void)describe(capability);  // refuses unknown names
  return {runtime_, id(), simulated(), capability, std::move(args), std::move(options)};
}

json Robot::status() {
  info_ = runtime_->call("devices.get", {{"device", id()}});
  json out;
  for (const char* key : {"id", "link", "simulated", "fault", "armed_until", "status"}) out[key] = info_.value(key, json());
  return out;
}

json Robot::read(const std::vector<std::string>& channels) const {
  json params{{"device", id()}};
  if (!channels.empty()) params["channels"] = channels;
  return runtime_->call("devices.read", params).at("channels");
}

json Robot::query(const std::string& what, json params) const { return runtime_->call("devices.query", {{"device", id()}, {"name", what}, {"params", std::move(params)}}); }
Subscription Robot::watch(Listener listener, double hz) const {
  return runtime_->watch(id(), [listener = std::move(listener)](const json& m) { listener(m.at("state").at("channels")); }, hz);
}
void Robot::lease(int ttl_s) const { runtime_->call("resources.lease", {{"resource", id() + "/motion"}, {"ttl_s", ttl_s}}); }
void Robot::release() const { runtime_->call("resources.release", {{"resource", id() + "/motion"}}); }

// --- Applications ---

namespace {
volatile std::sig_atomic_t asked_to_stop = 0;
}

App::App() : name_(env("YANTRA_APP", "local")), data_dir_(env("YANTRA_DATA_DIR", ".")), args_(json::parse(env("YANTRA_ARGS", "{}"))) {
  std::signal(SIGTERM, [](int) { asked_to_stop = 1; });
}

Robot App::robot() {
  const std::string device = env("YANTRA_DEVICE", args_.value("device", ""));
  if (device.empty()) throw InvalidArguments("MISSING_PARAM", "This application needs a device. Start it with --device.");
  if (!runtime_) runtime_ = std::make_shared<Runtime>();
  return Robot::connect(device, runtime_);
}

void App::log(const std::string& message, json fields) const {
  if (fields.empty()) std::printf("%s\n", message.c_str());
  else {
    fields["message"] = message;
    std::printf("%s\n", fields.dump().c_str());
  }
  std::fflush(stdout);
}

bool App::stopping() { return asked_to_stop != 0; }

bool App::sleep(std::chrono::milliseconds time) const {
  const auto end = std::chrono::steady_clock::now() + time;
  while (!stopping() && std::chrono::steady_clock::now() < end) std::this_thread::sleep_for(std::min<std::chrono::steady_clock::duration>(20ms, end - std::chrono::steady_clock::now()));
  return !stopping();
}
}  // namespace yantra
