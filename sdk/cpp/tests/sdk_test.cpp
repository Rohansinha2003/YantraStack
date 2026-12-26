// Runs against a private runtime that tests/integration/test_cpp_sdk.py starts, with the devices "arm", "slow" and "uno".
#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest.h>

#include <atomic>
#include <mutex>
#include <set>
#include <thread>
#include <yantra/yantra.hpp>

using namespace yantra;
using namespace std::chrono_literals;

namespace {
template <class T = Error>
std::string code_of(const std::function<void()>& fn) {
  try {
    fn();
  } catch (const Error& e) {
    return (dynamic_cast<const T*>(&e) ? "" : "other class: ") + e.code;
  }
  return "";
}
bool until(const std::function<bool()>& condition, std::chrono::milliseconds limit = 10s) {
  const auto end = std::chrono::steady_clock::now() + limit;
  while (!condition()) {
    if (std::chrono::steady_clock::now() > end) return false;
    std::this_thread::sleep_for(10ms);
  }
  return true;
}
}  // namespace

TEST_CASE("units are converted on purpose and never mixed") {
  CHECK(convert(millimetres({300, 0, 20}, "world"), "m") == json{{"value", {0.3, 0.0, 0.02}}, {"unit", "m"}, {"frame", "world"}});
  CHECK(convert(degrees(180), "rad")["value"].get<double>() == doctest::Approx(3.14159265358979));
  CHECK(code_of<InvalidArguments>([] { convert(degrees(1), "m"); }) == "UNIT_MISMATCH");
}

TEST_CASE("connect, plan and run") {
  auto robot = Robot::connect("arm");
  CHECK(robot.simulated());
  auto task = robot.task("arm.pick_and_place", {{"object_id", "orange_block"}, {"destination", "shelf_2"}});
  const auto plan = task.plan();
  REQUIRE_MESSAGE(plan.valid, plan.reason());
  CHECK(!plan.basis.empty());
  std::atomic<int> reports = 0;
  const auto result = task.run({.simulation = true, .on_progress = [&](double, const std::string&) { ++reports; }});
  CHECK(result.ok());
  CHECK(result.simulated);
  CHECK(until([&] { return reports > 1; }));
  CHECK(robot.read({"objects"})["objects"]["orange_block"]["at"] == "shelf_2");
  CHECK(task.id().empty());
  CHECK_NOTHROW(result.raise());
}

TEST_CASE("refusals are typed") {
  auto robot = Robot::connect("arm");
  CHECK(code_of<InvalidArguments>([&] { (void)robot.task("arm.fly"); }) == "UNSUPPORTED_CAPABILITY");
  CHECK(code_of<InvalidArguments>([&] { robot.task("arm.move_to", {{"target", millimetres({100, 0, 200}, "world")}}).plan(); }) == "UNIT_MISMATCH");
  CHECK(code_of<SafetyRefused>([&] { robot.task("arm.home").run({.simulation = false}); }) == "HARDWARE_NOT_CONFIRMED");
  CHECK(code_of<DeviceUnavailable>([] { Robot::connect("nothing"); }) == "UNKNOWN_DEVICE");
  const auto plan = robot.task("arm.pick_and_place", {{"object_id", "unicorn"}, {"destination", "shelf_1"}}).plan();
  CHECK(!plan.valid);
  CHECK(plan.issues[0]["code"] == "UNKNOWN_OBJECT");
  CHECK(code_of<ConnectionFailed>([] { Runtime r({.socket = "/nowhere/yantrad.sock", .token = "x"}); }) == "RUNTIME_UNREACHABLE");
}

TEST_CASE("a task can be stopped from a listener") {
  auto robot = Robot::connect("slow");
  auto task = robot.task("arm.pick_and_place", {{"object_id", "red_box"}, {"destination", "shelf_1"}});
  std::atomic<bool> asked = false;
  const auto result = task.run({.simulation = true, .on_progress = [&](double p, const std::string&) { if (p > 0.05 && !asked.exchange(true)) task.cancel(); }});
  CHECK(result.state == "cancelled");
  CHECK(code_of([&] { result.raise(); }) != "");
}

TEST_CASE("a running task follows set-points until they stop") {
  auto robot = Robot::connect("slow");
  const json start = robot.read({"joints"}).at("joints");
  const std::string first = start.begin().key();
  auto task = robot.task("arm.follow_joints", {{"linger", quantity(0.5, "s")}});
  CHECK(code_of<InvalidArguments>([&] { task.steer({}); }) == "TASK_NOT_ACTIVE");
  task.start();
  auto aim = [&](double turn) {
    json out;
    for (auto& [name, q] : start.items()) out[name] = quantity(q.at("value").get<double>() + (name == first ? turn : 0), q.at("unit").get<std::string>());
    return out;
  };
  std::vector<std::future<json>> replies;
  for (int i = 0; i <= 50; ++i) {
    replies.push_back(task.steer_async(aim(0.2 * i / 50)));
    std::this_thread::sleep_for(15ms);
  }
  for (auto& r : replies) CHECK_NOTHROW((void)r.get());
  json wrong = aim(0.2);
  wrong[first] = degrees(10);
  CHECK(code_of<InvalidArguments>([&] { task.steer(wrong); }) == "UNIT_MISMATCH");
  const auto result = task.wait();
  CHECK(result.ok());
  CHECK(result.data["updates"] == 51);
  CHECK(robot.read({"joints"})["joints"][first]["value"].get<double>() == doctest::Approx(start[first]["value"].get<double>() + 0.2).epsilon(0.02));
}

TEST_CASE("events, state and reservations") {
  auto runtime = std::make_shared<Runtime>();
  auto robot = Robot::connect("arm", runtime);
  std::mutex lock;
  std::set<std::string> topics;
  std::atomic<int> states = 0;
  auto events = runtime->on("task.*", [&](const json& e) { std::lock_guard hold(lock); topics.insert(e.at("topic")); });
  {
    auto watching = robot.watch([&](const json& channels) { if (channels.contains("tool")) ++states; }, 30);
    CHECK(until([&] { return states > 3; }));
  }
  robot.task("arm.home").run();
  CHECK(until([&] { std::lock_guard hold(lock); return topics.contains("task.state"); }));
  std::this_thread::sleep_for(100ms);
  const int before = states;
  std::this_thread::sleep_for(200ms);
  CHECK(states - before <= 1);
  robot.lease(5);
  auto other = Robot::connect("arm");
  CHECK(robot.query("locations").contains("shelf_1"));
  robot.release();
  CHECK(other.task("arm.home").run().ok());
}

TEST_CASE("calls from several threads") {
  Runtime runtime;
  std::atomic<int> good = 0;
  std::vector<std::thread> threads;
  for (int i = 0; i < 8; ++i)
    threads.emplace_back([&] { for (int k = 0; k < 50; ++k) good += runtime.call("system.status").contains("version"); });
  for (auto& t : threads) t.join();
  CHECK(good == 400);
  CHECK(Robot::discover(runtime).size() == 3);
  CHECK(code_of([&] { runtime.call("no.such.method"); }) != "");
}
