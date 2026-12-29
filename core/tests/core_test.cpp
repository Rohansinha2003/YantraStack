#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <cstdlib>
#include <filesystem>
#include <set>

#include "../configuration/config.hpp"
#include "../device-manager/capability.hpp"
#include "../permissions/permissions.hpp"
#include "../runtime/channel.hpp"
#include "../runtime/service.hpp"
#include "../runtime/storage.hpp"
#include "../scheduler/scheduler.hpp"
#include "doctest.h"

using namespace yantra;
namespace {
std::string code_of(const std::function<void()>& fn) {
  try {
    fn();
  } catch (const Error& e) {
    return e.code;
  }
  return "";
}
const json kMove = json::parse(R"({"name":"arm.move","physical_motion":true,"exclusive":["motion"],"pausable":true,
  "params":{"target":{"type":"vector3","unit":"m","frame":"world","min":[-1,-1,0],"max":[1,1,1]},
            "speed":{"type":"number","unit":"1","min":0.1,"max":1},"name":{"type":"string","enum":["a","b"]}},
  "one_of":[["target","name"]]})");
const json kFollow = json::parse(R"({"name":"base.follow","physical_motion":true,"exclusive":["motion"],
  "steering":{"timeout_ms":200,"params":{"speed":{"type":"number","unit":"m/s","min":-1,"max":1,"required":true}}}})");
const json kGood = json::parse(R"({"target":{"value":[0.1,0.2,0.3],"unit":"m","frame":"world"}})");

struct FakeDevices : DevicePort {
  bool valid = true, allowed = true, confirm_cancel = true, accept = true, real = false;
  std::string basis = "scene-1", abandoned, distrusted;
  std::vector<std::string> executed, signals;
  Done held_validation;
  bool hold_validation = false;
  Scheduler* scheduler = nullptr;
  json capability(const std::string&, const std::string& n) override {
    if (n == "sensor.read") return {{"name", n}, {"physical_motion", false}};
    if (n == "base.follow") return kFollow;
    if (n != "arm.move") throw Error("UNSUPPORTED", "no such capability");
    return kMove;
  }
  bool simulated(const std::string&) override { return !real; }
  void permit(const Task&) override { if (!allowed) throw Error("NOT_ARMED", "not armed"); }
  void validate(const Task&, Done done) override {
    if (hold_validation) { held_validation = std::move(done); return; }
    if (valid) done({{"valid", true}, {"basis", basis}}, nullptr);
    else done({{"valid", false}, {"issues", {{{"code", "OUT_OF_REACH"}, {"message", "too far"}}}}}, nullptr);
  }
  void execute(const Task& t, Done done) override {
    executed.push_back(t.id);
    if (accept) return done({}, nullptr);
    Error e("CONNECTION_LOST", "gone");
    done(nullptr, &e);
  }
  void signal(const Task& t, const std::string& what, Done done) override {
    signals.push_back(what);
    done({}, nullptr);
    if (what == "cancel" && confirm_cancel) scheduler->on_done(t.id, {{"outcome", "cancelled"}});
  }
  std::vector<std::pair<json, int64_t>> steered;
  void steer(const Task&, const json& set_points, milliseconds life) override { steered.push_back({set_points, life.count()}); }
  void abandon(const std::string& d, const std::string&, const std::string&) override { abandoned = d; }
  void distrust(const std::string& d, const std::string&) override {
    distrusted = d;
    allowed = false;
  }
};
struct FakeJournal : Journal {
  bool broken = false;
  std::vector<std::string> states;
  std::map<std::string, State> last;
  std::map<std::string, json> error;
  void save(const Task& t, State, const std::string&) override {
    if (broken) throw Error("STORAGE_UNAVAILABLE", "disk full");
    states.push_back(name(t.state));
    last[t.id] = t.state;
    error[t.id] = t.error;
  }
};
struct Bench {
  Loop loop;
  EventBus bus;
  ResourceManager resources;
  FakeDevices devices;
  FakeJournal journal;
  Scheduler s{loop, bus, resources, devices, journal, milliseconds(30)};
  Bench() { devices.scheduler = &s; }
  std::string make(const std::string& owner = "a", int priority = 0, int64_t timeout = 1000, bool reject = false) {
    return s.create({"arm-1", "arm.move", owner, kGood, timeout, priority, reject}).id;
  }
  std::string start(const std::string& id, const std::string& basis = "") {
    std::string code;
    s.start(id, basis, [&](const Task*, const Error* e) { code = e ? e->code : ""; });
    return code;
  }
};
}  // namespace

TEST_CASE("ids are unique and sort by creation time") {
  std::vector<std::string> ids;
  for (int i = 0; i < 2000; ++i) ids.push_back(make_id("tsk"));
  CHECK(std::is_sorted(ids.begin(), ids.end()));
  CHECK(std::set<std::string>(ids.begin(), ids.end()).size() == ids.size());
}
TEST_CASE("a service manager hears when the runtime is ready, and that its loop still turns") {
  const std::string path = "/tmp/yn-" + std::to_string(::getpid());
  int fd = ::socket(AF_UNIX, SOCK_DGRAM, 0);
  sockaddr_un at{};
  at.sun_family = AF_UNIX;
  path.copy(at.sun_path, sizeof at.sun_path - 1);
  REQUIRE(::bind(fd, reinterpret_cast<sockaddr*>(&at), sizeof at) == 0);
  auto heard = [&]() -> std::string {
    char text[200];
    ssize_t n = ::recv(fd, text, sizeof text, MSG_DONTWAIT);
    return n > 0 ? std::string(text, static_cast<size_t>(n)) : "";
  };
  Loop loop;
  ServiceManager(loop).ready("without a service manager");
  CHECK(heard().empty());
  ::setenv("NOTIFY_SOCKET", path.c_str(), 1);
  ::setenv("WATCHDOG_USEC", "60000", 1);
  ServiceManager service(loop);
  CHECK(std::getenv("NOTIFY_SOCKET") == nullptr);  // drivers and applications must not speak for the runtime
  service.ready("Version 1");
  CHECK(heard() == "READY=1\nSTATUS=Version 1");
  loop.run_until([] { return false; }, milliseconds(100));
  CHECK(heard() == "WATCHDOG=1");
  while (!heard().empty()) {}
  service.stopping();
  CHECK(heard() == "STOPPING=1");
  ::close(fd);
  ::unlink(path.c_str());
}
TEST_CASE("only listed lifecycle transitions are possible") {
  CHECK(can_move(State::Created, State::Validating));
  CHECK_FALSE(can_move(State::Created, State::Running));
  CHECK_FALSE(can_move(State::Queued, State::Completed));
  for (State end : {State::Completed, State::Failed, State::Cancelled, State::Faulted})
    for (int to = 0; to < 9; ++to) CHECK_FALSE(can_move(end, static_cast<State>(to)));
}
TEST_CASE("arguments are checked and never converted") {
  auto first = [](json args) { auto i = check_arguments(kMove, args); return i.empty() ? std::string() : i[0].code; };
  auto target = [](json v, const char* unit, const char* frame) { return json{{"target", {{"value", v}, {"unit", unit}, {"frame", frame}}}}; };
  CHECK(first(kGood) == "");
  CHECK(first(target({100, 200, 300}, "mm", "world")) == "UNIT_MISMATCH");
  CHECK(first(target({0.1, 0.2, 0.3}, "m", "base")) == "FRAME_MISMATCH");
  CHECK(first({{"target", {0.1, 0.2, 0.3}}}) == "UNIT_REQUIRED");
  CHECK(first({{"target", {{"value", {0.1, 0.2, 0.3}}, {"unit", "m"}}}}) == "FRAME_MISMATCH");
  CHECK(first({{"target", {{"value", {0.1, 0.2, 0.3}}, {"unit", 5}, {"frame", 7}}}}) == "UNIT_MISMATCH");
  CHECK(first(target({0.1, 0.2, 9}, "m", "world")) == "OUT_OF_RANGE");
  CHECK(first(target({0.1, 0.2}, "m", "world")) == "TYPE_MISMATCH");
  CHECK(first(target({0.1, nullptr, 0.2}, "m", "world")) == "TYPE_MISMATCH");
  CHECK(first({{"name", "c"}}) == "NOT_ALLOWED");
  CHECK(first({{"name", "a"}, {"pwm", 255}}) == "UNKNOWN_PARAM");
  CHECK(first(json::object()) == "CHOOSE_ONE");
  CHECK(first({{"name", "a"}, {"target", kGood["target"]}}) == "CHOOSE_ONE");
}
TEST_CASE("a motion capability must name its exclusive resource and its units") {
  CHECK(check_capability(kMove).empty());
  CHECK(check_capability({{"name", "arm.move"}, {"physical_motion", true}}).size() == 1);
  CHECK(check_capability({{"name", "a.b"}, {"physical_motion", false}, {"params", {{"x", {{"type", "number"}}}}}}).size() == 1);
  CHECK(check_capability(kFollow).empty());
  CHECK(check_capability({{"name", "a.b"}, {"physical_motion", false}, {"steering", true}}).size() == 2);
  CHECK(check_capability({{"name", "a.b"}, {"physical_motion", false}, {"steering", {{"timeout_ms", 60000}, {"params", {{"x", {{"type", "number"}}}}}}}}).size() == 2);
}
TEST_CASE("a task runs to completion and every step is recorded") {
  Bench b;
  auto id = b.make();
  CHECK(b.start(id) == "");
  CHECK(b.s.find(id)->state == State::Running);
  b.s.on_progress(id, 0.5, "Lift");
  b.s.on_done(id, {{"outcome", "completed"}, {"result", {{"ok", true}}}});
  CHECK(b.s.find(id) == nullptr);
  CHECK(b.journal.states == std::vector<std::string>{"created", "validating", "queued", "running", "completed"});
}
TEST_CASE("one task at a time owns an exclusive resource") {
  Bench b;
  auto one = b.make("a"), two = b.make("b"), urgent = b.make("c", 5), picky = b.make("d", 0, 1000, true);
  b.start(one);
  b.start(two);
  b.start(urgent);
  CHECK(b.start(picky) == "RESOURCE_BUSY");
  CHECK(b.devices.executed == std::vector<std::string>{one});
  b.s.on_done(one, {{"outcome", "completed"}});
  CHECK(b.devices.executed == std::vector<std::string>{one, urgent});  // priority first
  b.s.on_done(urgent, {{"outcome", "failed"}, {"error", {{"code", "SLIPPED"}, {"message", "dropped"}}}});
  CHECK(b.devices.executed.back() == two);
  CHECK(b.journal.last[urgent] == State::Failed);
}
TEST_CASE("a lease keeps other owners out until it is released") {
  Bench b;
  b.resources.lease("arm-1/motion", "a", 10000, now_ms());
  CHECK(code_of([&] { b.resources.lease("arm-1/motion", "b", 1000, now_ms()); }) == "RESOURCE_LEASED");
  auto theirs = b.make("b"), mine = b.make("a");
  CHECK(code_of([&] { b.start(theirs); }) == "RESOURCE_LEASED");
  CHECK(b.start(mine) == "");
  b.s.owner_gone("a");
  CHECK(b.journal.last[mine] == State::Cancelled);
  CHECK(b.start(theirs) == "");
}
TEST_CASE("invalid, unarmed and stale plans are refused before anything runs") {
  Bench b;
  b.devices.valid = false;
  CHECK(b.start(b.make()) == "OUT_OF_REACH");
  b.devices.valid = true;
  b.devices.allowed = false;
  CHECK(b.start(b.make()) == "NOT_ARMED");
  b.devices.allowed = true;
  b.devices.basis = "scene-2";
  CHECK(b.start(b.make(), "scene-1") == "STALE_PLAN");
  CHECK(b.devices.executed.empty());
  CHECK(b.start(b.make(), "scene-2") == "");
}
TEST_CASE("a device that loses its permission while a task waits does not run it") {
  Bench b;
  auto one = b.make(), two = b.make();
  b.start(one);
  b.start(two);
  b.devices.allowed = false;
  b.s.on_done(one, {{"outcome", "completed"}});
  CHECK(b.devices.executed.size() == 1);
  CHECK(b.journal.last[two] == State::Failed);
}
TEST_CASE("cancel is only confirmed by the driver") {
  Bench b;
  auto id = b.make();
  b.start(id);
  b.s.cancel(id, "user");
  CHECK(b.journal.last[id] == State::Cancelled);
  b.devices.confirm_cancel = false;
  auto stuck = b.make();
  b.start(stuck);
  b.s.cancel(stuck, "user");
  CHECK(b.s.find(stuck)->state == State::Running);
  CHECK(b.loop.run_until([&] { return !b.s.find(stuck); }, milliseconds(1000)));
  CHECK(b.journal.last[stuck] == State::Faulted);
  CHECK(b.journal.error[stuck]["code"] == "CANCEL_UNCONFIRMED");
  CHECK(b.devices.abandoned == "arm-1");
}
TEST_CASE("after a fault a real machine does not move again by itself") {
  for (bool real : {false, true}) {
    Bench b;
    b.devices.real = real;
    auto one = b.make(), two = b.make();
    b.start(one);
    b.start(two);
    b.s.on_done(one, {{"outcome", "faulted"}, {"error", {{"code", "RUNAWAY"}, {"message", "too far"}}}});
    CHECK(b.journal.last[one] == State::Faulted);
    CHECK(b.devices.distrusted == (real ? "arm-1" : ""));
    CHECK(b.devices.executed.size() == (real ? 1 : 2));
    CHECK(b.journal.last[two] == (real ? State::Failed : State::Running));
  }
}
TEST_CASE("a task that overruns its time limit is stopped and failed") {
  Bench b;
  auto id = b.make("a", 0, 20);
  b.start(id);
  CHECK(b.loop.run_until([&] { return !b.s.find(id); }, milliseconds(1000)));
  CHECK(b.journal.last[id] == State::Failed);
  CHECK(b.journal.error[id]["code"] == "TIMEOUT");
}
TEST_CASE("pausing stops the clock") {
  Bench b;
  auto id = b.make("a", 0, 40);
  b.start(id);
  b.s.pause(id, [](const Task* t, const Error*) { CHECK(t->state == State::Paused); });
  CHECK_FALSE(b.loop.run_until([&] { return !b.s.find(id); }, milliseconds(80)));
  b.s.resume(id, [](const Task* t, const Error*) { CHECK(t->state == State::Running); });
  CHECK(b.loop.run_until([&] { return !b.s.find(id); }, milliseconds(1000)));
}
TEST_CASE("a running task can be steered with fresh and correct set-points only") {
  Bench b;
  const json ahead = {{"speed", {{"value", 0.5}, {"unit", "m/s"}}}};
  auto refusal = [&](const std::string& id, const json& to, int64_t age = 0) { return code_of([&] { b.s.steer(id, to, milliseconds(age)); }); };
  auto id = b.s.create({"rover-1", "base.follow", "a", json::object(), 1000, 0, false}).id;
  CHECK(refusal(id, ahead) == "TASK_NOT_ACTIVE");  // it has not been started
  CHECK(b.start(id) == "");
  CHECK(refusal(id, ahead, 50) == "");
  REQUIRE(b.devices.steered.size() == 1);
  CHECK(b.devices.steered[0].first == ahead);
  CHECK(b.devices.steered[0].second == 150);  // the driver learns how long it is still good for
  CHECK(refusal(id, ahead, 200) == "STALE_COMMAND");
  CHECK(refusal(id, {{"speed", 0.5}}) == "UNIT_REQUIRED");
  CHECK(refusal(id, {{"speed", {{"value", 0.5}, {"unit", "km/h"}}}}) == "UNIT_MISMATCH");
  CHECK(refusal(id, {{"speed", {{"value", 3}, {"unit", "m/s"}}}}) == "OUT_OF_RANGE");
  CHECK(refusal(id, json::object()) == "MISSING_PARAM");
  b.devices.allowed = false;
  CHECK(refusal(id, ahead) == "NOT_ARMED");
  b.devices.allowed = true;
  b.devices.confirm_cancel = false;
  b.s.cancel(id, "test");
  CHECK(refusal(id, ahead) == "TASK_NOT_ACTIVE");  // it is stopping
  CHECK(b.devices.steered.size() == 1);
  Bench other;
  auto move = other.make();
  CHECK(other.start(move) == "");
  CHECK(code_of([&] { other.s.steer(move, ahead, milliseconds(0)); }) == "NOT_STEERABLE");
}
TEST_CASE("losing the device faults running work and refuses waiting work") {
  Bench b;
  auto running = b.make(), waiting = b.make(), fresh = b.make();
  b.start(running);
  b.start(waiting);
  b.s.device_lost("arm-1", "CONNECTION_LOST", "unplugged");
  CHECK(b.journal.last[running] == State::Faulted);
  CHECK(b.journal.last[waiting] == State::Failed);
  CHECK(b.journal.last[fresh] == State::Cancelled);
  CHECK(b.devices.executed.size() == 1);
  CHECK(b.s.active().empty());
}
TEST_CASE("a check asks the device and records nothing") {
  Bench b;
  json plan;
  b.s.check({"arm-1", "arm.move", "a", kGood}, [&](const json& result, const Error*) { plan = result; });
  CHECK(plan["valid"] == true);
  CHECK(b.journal.states.empty());
  CHECK(b.devices.executed.empty());
  CHECK(b.s.unfinished() == 0);
  CHECK_THROWS_AS(b.s.check({"arm-1", "arm.move", "a", {{"pwm", 255}}}, [](const json&, const Error*) {}), Error);
}
TEST_CASE("a task that nobody starts ends by itself, and one that was started does not") {
  Bench b;
  b.s.set_unstarted_life(milliseconds(40));
  auto forgotten = b.make(), started = b.make("a", 0, 5000);
  CHECK(b.s.active().empty());  // neither is being worked on yet
  b.start(started);
  CHECK(b.s.active().size() == 1);
  CHECK(b.loop.run_until([&] { return !b.s.find(forgotten); }, milliseconds(1000)));
  CHECK(b.journal.last[forgotten] == State::Cancelled);
  CHECK(b.s.find(started)->state == State::Running);
}
TEST_CASE("an application that exits does not start its own queued work") {
  Bench b;
  auto running = b.make("app:x"), queued = b.make("app:x"), other = b.make("app:y");
  b.start(running);
  b.start(queued);
  b.start(other);
  b.s.owner_gone("app:x");
  CHECK(b.devices.executed == std::vector<std::string>{running, other});
  CHECK(b.journal.last[queued] == State::Cancelled);
}
TEST_CASE("nothing starts when it cannot be recorded") {
  Bench b;
  auto id = b.make();
  b.journal.broken = true;
  CHECK(code_of([&] { b.start(id); }) == "STORAGE_UNAVAILABLE");
  CHECK(code_of([&] { b.make(); }) == "STORAGE_UNAVAILABLE");
  CHECK(b.devices.executed.empty());
  b.journal.broken = false;
  CHECK(b.start(id) == "");
}
TEST_CASE("cancelling during validation is safe") {
  Bench b;
  b.devices.hold_validation = true;
  auto id = b.make();
  std::string code;
  b.s.start(id, "", [&](const Task*, const Error* e) { code = e ? e->code : "started"; });
  b.s.cancel(id, "user");
  b.devices.held_validation({{"valid", true}}, nullptr);
  CHECK(code == "TASK_CANCELLED");
  CHECK(b.devices.executed.empty());
}
TEST_CASE("roles and application grants") {
  Principal app{"app:x", "app", {"devices.read", "tasks.run:arm.*@sim-*"}};
  CHECK(app.allows("tasks.run", "arm.move@sim-arm-01"));
  CHECK_FALSE(app.allows("tasks.run", "arm.move@real-arm"));
  CHECK_FALSE(app.allows("tasks.run", "base.drive@sim-rover-01"));
  CHECK_FALSE(app.allows("tasks.run"));
  CHECK_FALSE(app.allows("config.write"));
  CHECK(principal_for_role("v", "viewer").allows("devices.read"));
  CHECK_FALSE(principal_for_role("v", "viewer").allows("tasks.run", "arm.move@x"));
  CHECK_FALSE(principal_for_role("o", "operator").allows("config.write"));
  CHECK(principal_for_role("a", "admin").allows("config.write"));
  CHECK(code_of([] { principal_for_role("a", "root"); }) == "INVALID_ROLE");
}
TEST_CASE("settings are typed, bounded and written atomically") {
  auto dir = std::filesystem::temp_directory_path() / ("yantra-config-" + std::to_string(::getpid()));
  std::filesystem::create_directories(dir);
  auto path = (dir / "config.json").string();
  Config c;
  c.load(path);
  CHECK_FALSE(c.flag("safety.allow_physical_motion"));
  CHECK(code_of([&] { c.set("safety.arm_ttl_s", 999999); }) == "INVALID_SETTING");
  CHECK(code_of([&] { c.set("safety.allow_physical_motion", "yes"); }) == "INVALID_SETTING");
  CHECK(code_of([&] { c.set("safety.nonsense", 1); }) == "UNKNOWN_SETTING");
  c.set("safety.arm_ttl_s", 60);
  Config again;
  again.load(path);
  CHECK(again.integer("safety.arm_ttl_s") == 60);
  std::filesystem::remove_all(dir);
}
TEST_CASE("storage migrates, enforces relations and rolls back") {
  auto path = (std::filesystem::temp_directory_path() / ("yantra-db-" + std::to_string(::getpid()) + ".db")).string();
  {
    Storage db(path);
    CHECK(db.schema_version() == 1);
    CHECK(code_of([&] { db.query("INSERT INTO task_transitions VALUES('missing',1,'a','b','r',1)"); }) == "STORAGE_UNAVAILABLE");
    CHECK(code_of([&] {
      db.transaction([&] {
        db.query("INSERT INTO devices(id,driver,created_at) VALUES('d','x',1)");
        throw Error("STOP", "x");
      });
    }) == "STOP");
    CHECK(db.query("SELECT * FROM devices").empty());
    db.query("PRAGMA user_version=99");
  }
  CHECK(code_of([&] { Storage db(path); }) == "STORAGE_TOO_NEW");
  for (auto suffix : {"", "-wal", "-shm"}) std::filesystem::remove(path + suffix);
}
TEST_CASE("the message channel survives split, joined and oversized input") {
  Loop loop;
  int a[2], b[2];
  REQUIRE(::pipe(a) == 0);
  REQUIRE(::pipe(b) == 0);
  auto channel = LineChannel::open(loop, a[0], b[1]);
  std::vector<std::string> lines;
  std::string closed;
  channel->on_line = [&](std::string_view l) { lines.emplace_back(l); };
  channel->on_close = [&](const std::string& why) { closed = why; };
  auto put = [&](const std::string& s) { REQUIRE(::write(a[1], s.data(), s.size()) == static_cast<ssize_t>(s.size())); };
  put("one\r\ntw");
  loop.run_until([&] { return lines.size() == 1; }, milliseconds(500));
  put("o\n\nthree\n");
  loop.run_until([&] { return lines.size() == 3; }, milliseconds(500));
  CHECK(lines == std::vector<std::string>{"one", "two", "three"});
  ::close(a[1]);
  loop.run_until([&] { return !closed.empty(); }, milliseconds(500));
  CHECK(closed == "peer closed");
  ::close(b[0]);
}
TEST_CASE("a reader that is always a little behind costs no more memory than what it has not read") {
  Loop loop;
  int a[2], b[2];
  REQUIRE(::pipe(a) == 0);
  REQUIRE(::pipe(b) == 0);
  auto channel = LineChannel::open(loop, a[0], b[1]);
  const std::string line(9999, 'x');
  std::string chunk(200000, 0);
  for (int i = 0; i < 100; ++i) channel->send(line);  // 1 MB, more than the pipe holds
  size_t most = 0, passed = 0;
  for (int i = 0; i < 3000; ++i) {  // 30 MB go through, and the buffer is never empty
    channel->send(line);
    for (size_t left = line.size() + 1; left;) {
      ssize_t n = ::read(b[0], chunk.data(), std::min(left, chunk.size()));
      REQUIRE(n > 0);
      left -= static_cast<size_t>(n), passed += static_cast<size_t>(n);
    }
    REQUIRE(channel->pending() > 0);
    most = std::max(most, channel->held());
  }
  CHECK(passed == 30000000);
  CHECK(most < 4000000);
  CHECK_FALSE(channel->closed());
  ::close(a[1]);
  ::close(b[0]);
}
TEST_CASE("wildcards") {
  CHECK(glob_match("task.*", "task.state"));
  CHECK(glob_match("*", ""));
  CHECK(glob_match("a*c*e", "abcde"));
  CHECK_FALSE(glob_match("task.*", "device.state"));
  CHECK_FALSE(glob_match("abc", "abcd"));
}
