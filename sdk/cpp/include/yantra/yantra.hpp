// YantraStack for C++20: run the same robot application on different machines.
//
//   auto robot = yantra::Robot::connect("sim-arm-01");
//   auto task = robot.task("arm.pick_and_place", {{"object_id", "orange_block"}, {"destination", "shelf_2"}});
//   if (task.plan().valid) auto result = task.run({.simulation = true});
//
// Talks to yantrad on this computer. A Runtime may be used from several threads. Listeners are called on
// one background thread, in order, and may call the runtime themselves.
#pragma once

#include <array>
#include <chrono>
#include <functional>
#include <future>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#include <nlohmann.hpp>

namespace yantra {
using json = nlohmann::json;
using Listener = std::function<void(const json&)>;

// --- Errors. Match on the class or on `code`, never on the text. ---

struct Error : std::runtime_error {
  Error(std::string code, const std::string& message, json details = json::object()) : std::runtime_error(message), code(std::move(code)), details(std::move(details)) {}
  std::string code;
  json details;
};
struct ConnectionFailed : Error { using Error::Error; };   // the runtime cannot be reached
struct PermissionDenied : Error { using Error::Error; };   // this session may not do that
struct InvalidArguments : Error { using Error::Error; };   // missing, out of range, or in the wrong unit or frame
struct DeviceUnavailable : Error { using Error::Error; };  // unknown, offline or faulted
struct ResourceBusy : Error { using Error::Error; };       // another task or application owns the machine
struct SafetyRefused : Error { using Error::Error; };      // physical motion is not allowed right now
struct TaskRefused : Error { using Error::Error; };        // the device cannot do this, for example out of reach

// --- Quantities carry their unit, and positions their frame. Nothing is converted on its own. ---

json quantity(const json& value, std::string_view unit, std::string_view frame = "");
inline json metres(const json& value, std::string_view frame = "") { return quantity(value, "m", frame); }
inline json millimetres(const json& value, std::string_view frame = "") { return quantity(value, "mm", frame); }
inline json radians(const json& value) { return quantity(value, "rad"); }
inline json degrees(const json& value) { return quantity(value, "deg"); }
json convert(const json& quantity, std::string_view unit);  // on purpose, for example convert(millimetres(300), "m")

// --- The connection ---

class Runtime;

/// Ends its stream when it is destroyed.
class Subscription {
 public:
  Subscription() = default;
  Subscription(Subscription&&) noexcept = default;
  Subscription& operator=(Subscription&& other) noexcept;
  ~Subscription() { close(); }
  void close() noexcept;

 private:
  friend class Runtime;
  struct Core;
  Subscription(std::weak_ptr<Core> core, int stream) : core_(std::move(core)), stream_(stream) {}
  std::weak_ptr<Core> core_;
  int stream_ = 0;
};

class Runtime {
 public:
  struct Options {
    std::string socket;  // default: $YANTRA_SOCKET, or run/yantrad.sock in $YANTRA_HOME or ~/.yantra
    std::string token;   // default: $YANTRA_TOKEN, or the administrator token of this computer
  };
  Runtime() : Runtime(Options{}) {}
  explicit Runtime(const Options& options);
  ~Runtime();
  Runtime(const Runtime&) = delete;
  Runtime& operator=(const Runtime&) = delete;

  json call(const std::string& method, json params = json::object(), std::chrono::milliseconds timeout = std::chrono::seconds(60));
  std::future<json> submit(const std::string& method, json params = json::object());
  /// Called for every event whose topic matches, for example "task.*".
  [[nodiscard]] Subscription on(const std::string& topic, Listener listener);
  /// Called with the state of a device, up to `hz` times a second.
  [[nodiscard]] Subscription watch(const std::string& device, Listener listener, double hz = 5);
  [[nodiscard]] const json& session() const;
  [[nodiscard]] bool closed() const;

 private:
  Subscription listen(int stream, Listener listener);
  void shut() noexcept;
  std::shared_ptr<Subscription::Core> core_;
};

// --- Robots and tasks ---

struct Plan {
  bool valid = false;
  std::optional<double> duration_s;
  std::string basis;  // identifies the scene and calibration the plan relies on
  json issues = json::array();
  json data;
  [[nodiscard]] std::string reason() const;
};

struct Result {
  std::string task, state;  // completed, failed, cancelled or faulted
  bool simulated = true;
  std::optional<double> duration_s;
  json data, error;
  [[nodiscard]] bool ok() const { return state == "completed"; }
  /// Throws the error of a task that did not complete.
  const Result& raise() const;
};

struct RunOptions {
  bool simulation = true;  // hardware has to be confirmed with false; a mismatch is refused
  std::function<void(double progress, const std::string& stage)> on_progress = {};
};

struct TaskOptions {
  std::chrono::milliseconds timeout = std::chrono::seconds(60);
  std::string on_busy = "queue";  // or "reject"
  bool while_connected = false;   // cancelled when this program ends or its connection breaks
};

class Robot;

/// One operation on one robot. Nothing is sent until it is planned or run.
class Task {
 public:
  Plan plan();                                 // checks without moving anything, and leaves no trace
  Result run(const RunOptions& options = {});  // starts and waits; refusals throw, a failed run is returned
  Task& start(bool simulation = true);
  Result wait();
  /// Updates what a running task aims for, for capabilities with `steering`. Repeat it several times a
  /// second, even when nothing changes: the device stops as soon as the updates stop.
  void steer(json set_points);
  /// The same without waiting. The future holds the refusal, if there is one.
  std::future<json> steer_async(json set_points);
  void cancel();  // a controlled stop, not an emergency stop
  void pause();
  void resume();
  [[nodiscard]] const std::string& id() const { return id_; }

 private:
  friend class Robot;
  Task(std::shared_ptr<Runtime> runtime, std::string device, bool simulated, std::string capability, json args, TaskOptions options);
  const std::string& create();
  std::shared_ptr<Runtime> runtime_;
  std::string device_, capability_;
  bool simulated_;
  json args_;
  TaskOptions options_;
  std::string id_, basis_;
};

/// Any device: an arm, a mobile base, or a board with one sensor.
class Robot {
 public:
  static Robot connect(const std::string& device, std::shared_ptr<Runtime> runtime = nullptr);
  /// Registered devices, and boards and cameras that are not in use yet.
  static json discover(Runtime& runtime);

  [[nodiscard]] std::string id() const { return info_.at("id"); }
  [[nodiscard]] bool simulated() const { return info_.at("simulated"); }
  [[nodiscard]] std::vector<std::string> interfaces() const { return info_.at("interfaces"); }
  [[nodiscard]] std::vector<std::string> capabilities() const;
  [[nodiscard]] json describe(const std::string& capability) const;
  [[nodiscard]] Task task(const std::string& capability, json args = json::object(), TaskOptions options = {}) const;
  json status();                                               // connection, health, fault and arming
  [[nodiscard]] json read(const std::vector<std::string>& channels = {}) const;  // current state
  [[nodiscard]] json query(const std::string& what, json params = json::object()) const;
  [[nodiscard]] Subscription watch(Listener listener, double hz = 5) const;
  void lease(int ttl_s = 60) const;  // keeps other applications off this robot between tasks
  void release() const;
  [[nodiscard]] Runtime& runtime() const { return *runtime_; }

 private:
  Robot(std::shared_ptr<Runtime> runtime, json info) : runtime_(std::move(runtime)), info_(std::move(info)) {}
  std::shared_ptr<Runtime> runtime_;
  json info_;
};

/// What an installed application gets from the runtime: its arguments, robot, folder and the wish to stop.
class App {
 public:
  App();
  [[nodiscard]] const std::string& name() const { return name_; }
  [[nodiscard]] const json& args() const { return args_; }
  [[nodiscard]] const std::string& data_dir() const { return data_dir_; }
  [[nodiscard]] Robot robot();
  void log(const std::string& message, json fields = json::object()) const;
  /// Waits, and returns false as soon as the application is asked to stop.
  [[nodiscard]] bool sleep(std::chrono::milliseconds time) const;
  [[nodiscard]] static bool stopping();

 private:
  std::string name_, data_dir_;
  json args_;
  std::shared_ptr<Runtime> runtime_;
};
}  // namespace yantra
