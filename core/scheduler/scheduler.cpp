#include "scheduler.hpp"

#include <algorithm>

#include "../device-manager/capability.hpp"
#include "../logging/log.hpp"

namespace yantra {
bool can_move(State from, State to) {
  using S = State;
  switch (from) {
    case S::Created: return to == S::Validating || to == S::Cancelled;
    case S::Validating: return to == S::Queued || to == S::Failed || to == S::Cancelled || to == S::Faulted;
    case S::Queued: return to == S::Running || to == S::Failed || to == S::Cancelled || to == S::Faulted;
    case S::Running: return to == S::Paused || terminal(to);
    case S::Paused: return to == S::Running || to == S::Failed || to == S::Cancelled || to == S::Faulted;
    default: return false;
  }
}
json Task::to_json() const {
  auto at = [](int64_t ms) { return ms ? json(ms) : json(); };
  return {{"id", id}, {"device", device}, {"capability", capability}, {"owner", owner}, {"state", name(state)}, {"stage", stage},
          {"progress", progress}, {"args", args}, {"plan", plan}, {"result", result}, {"error", error}, {"priority", priority},
          {"timeout_ms", timeout_ms}, {"simulated", simulated}, {"resources", resources}, {"created_at", created_at},
          {"started_at", at(started_at)}, {"finished_at", at(finished_at)}};
}

const Task* Scheduler::find(const std::string& id) const {
  auto it = tasks_.find(id);
  return it == tasks_.end() ? nullptr : &it->second;
}
Task& Scheduler::need(const std::string& id) {
  auto it = tasks_.find(id);
  if (it == tasks_.end()) throw Error("TASK_NOT_ACTIVE", "Task " + id + " does not exist or has already finished.");
  return it->second;
}
std::vector<const Task*> Scheduler::active() const {
  std::vector<const Task*> out;
  for (auto& [id, t] : tasks_)
    if (yantra::active(t.state)) out.push_back(&t);
  return out;
}

Task Scheduler::build(const Request& r) {
  json capability = devices_.capability(r.device, r.capability);
  if (auto issues = check_arguments(capability, r.args); !issues.empty())
    throw Error(issues[0].code, issues[0].message, {{"issues", issues_to_json(issues)}});
  if (r.timeout_ms < 1 || r.timeout_ms > 24 * 3600 * 1000) throw Error("OUT_OF_RANGE", "timeout_ms must be between 1 ms and 24 hours.");
  Task t;
  t.device = r.device;
  t.capability = r.capability;
  t.owner = r.owner;
  t.args = r.args;
  t.priority = r.priority;
  t.timeout_ms = r.timeout_ms;
  t.reject_if_busy = r.reject_if_busy;
  t.simulated = devices_.simulated(r.device);
  t.physical_motion = capability.value("physical_motion", true);
  t.pausable = capability.value("pausable", false);
  t.resources = exclusive_resources(r.device, capability);
  return t;
}
const Task& Scheduler::create(const Request& r) {
  Task t = build(r);
  if (tasks_.size() >= 1000) throw Error("TOO_MANY_TASKS", "There are already 1000 unfinished tasks.");
  t.id = make_id("tsk");
  t.created_at = now_ms();
  journal_.save(t, State::Created, "created");
  auto& stored = tasks_.emplace(t.id, std::move(t)).first->second;
  stored.timer = loop_.after(unstarted_life_, [this, id = stored.id] {
    if (auto it = tasks_.find(id); it != tasks_.end() && it->second.state == State::Created) cancel(id, "nobody started it");
  });
  bus_.publish("task.state", "info", stored.device, {{"task", stored.id}, {"capability", stored.capability}, {"device", stored.device}, {"from", nullptr}, {"to", "created"}});
  return stored;
}

void Scheduler::move(Task& t, State to, const std::string& reason) {
  if (!can_move(t.state, to)) throw Error("INVALID_TRANSITION", "A " + name(t.state) + " task cannot become " + name(to) + ".");
  Task next = t;
  next.state = to;
  next.transitions++;
  if (to == State::Running && !next.started_at) next.started_at = now_ms();
  if (terminal(to)) next.finished_at = now_ms();
  journal_.save(next, t.state, reason);  // throws if it cannot be recorded, leaving `t` unchanged
  State from = std::exchange(t, std::move(next)).state;
  const char* severity = to == State::Faulted ? "error" : to == State::Failed ? "warning" : "info";
  bus_.publish("task.state", severity, t.device,
               {{"task", t.id}, {"capability", t.capability}, {"device", t.device}, {"from", name(from)}, {"to", name(to)}, {"reason", reason}, {"error", t.error}});
}

void Scheduler::finish(Task& t, State to, const Error* error, const std::string& reason) {
  if (error) t.error = error->to_json();
  loop_.cancel(t.timer);
  try {
    move(t, to, reason);
  } catch (const Error& e) {
    // The machine has already stopped, so memory must not claim otherwise. Startup recovery
    // will mark the unfinished journal row as faulted.
    log_error("scheduler", "Could not record the end of a task", {{"task", t.id}, {"error", e.to_json()}});
    t.state = to;
    t.finished_at = now_ms();
  }
  resources_.release(t.id);
  Task done = std::move(t);
  tasks_.erase(done.id);
  if (to == State::Faulted && done.physical_motion && !done.simulated) devices_.distrust(done.device, reason);
  if (auto node = waiters_.extract(done.id); !node.empty())
    for (auto& fn : node.mapped()) fn(done);
  pump();
}

void Scheduler::plan(const std::string& id, Reply reply) {
  Task& t = need(id);
  if (t.state != State::Created) throw Error("INVALID_TRANSITION", "Only a new task can be planned.");
  devices_.validate(t, [this, id, reply](const json& result, const Error* error) {
    auto it = tasks_.find(id);
    if (it == tasks_.end()) {
      Error gone("TASK_NOT_ACTIVE", "The task was cancelled while it was being planned.");
      return reply(nullptr, error ? error : &gone);  // a lost device ends its tasks, and is the real reason
    }
    if (error) return reply(nullptr, error);
    it->second.plan = result;
    reply(&it->second, nullptr);
  });
}

void Scheduler::start(const std::string& id, const std::string& approved_basis, Reply reply) {
  Task& t = need(id);
  if (auto c = resources_.leased_by_other(t.resources, t.owner, now_ms()))
    throw Error("RESOURCE_LEASED", c->resource + " is leased by " + c->holder + ".", {{"holder", c->holder}});
  move(t, State::Validating, "start requested");
  loop_.cancel(std::exchange(t.timer, 0));
  devices_.validate(t, [this, id, approved_basis, reply](const json& result, const Error* error) {
    auto it = tasks_.find(id);
    if (it == tasks_.end()) {
      Error gone("TASK_CANCELLED", "The task was cancelled during validation.");
      return reply(nullptr, error ? error : &gone);
    }
    Task& t = it->second;
    if (t.state != State::Validating) return reply(&t, nullptr);
    auto refuse = [&](const Error& e) {
      t.error = e.to_json();
      Task copy = t;
      finish(t, State::Failed, &e, e.code);
      copy.state = State::Failed;
      reply(&copy, &e);
    };
    try {
      if (error) return refuse(*error);
      t.plan = result;
      if (!result.value("valid", false)) {
        const json first = result.value("issues", json::array()).empty() ? json::object() : result["issues"][0];
        return refuse(Error(first.value("code", "INVALID_PLAN"), first.value("message", "The device rejected this command."), {{"issues", result.value("issues", json::array())}}));
      }
      if (!approved_basis.empty() && result.value("basis", "") != approved_basis)
        return refuse(Error("STALE_PLAN", "The scene, tool or calibration changed after this plan was reviewed. Plan it again."));
      devices_.permit(t);
      if (t.reject_if_busy)
        if (auto c = resources_.held(t.resources)) return refuse(Error("RESOURCE_BUSY", c->resource + " is in use by " + c->holder + ".", {{"holder", c->holder}}));
      move(t, State::Queued, "validated");
    } catch (const Error& e) {
      return refuse(e);
    }
    pump();
    auto now = tasks_.find(id);
    if (now != tasks_.end()) return reply(&now->second, nullptr);
    Error ended("TASK_ENDED", "The task ended before it could start. Read the task for the reason.");
    reply(nullptr, &ended);
  });
}

void Scheduler::pump() {
  if (pumping_) return;
  pumping_ = true;
  for (bool again = true; again;) {
    again = false;
    std::vector<Task*> queued;
    for (auto& [id, t] : tasks_)
      if (t.state == State::Queued) queued.push_back(&t);
    std::stable_sort(queued.begin(), queued.end(), [](Task* a, Task* b) { return a->priority > b->priority; });  // the map is in creation order
    std::vector<std::string> spoken_for;
    for (Task* t : queued) {
      bool blocked = resources_.held(t->resources) || resources_.leased_by_other(t->resources, t->owner, now_ms()) ||
                     std::any_of(t->resources.begin(), t->resources.end(), [&](auto& r) { return std::count(spoken_for.begin(), spoken_for.end(), r) > 0; });
      if (blocked) {
        spoken_for.insert(spoken_for.end(), t->resources.begin(), t->resources.end());
        continue;
      }
      begin(*t);
      again = true;  // the task list may have changed
      break;
    }
  }
  pumping_ = false;
}

void Scheduler::begin(Task& t) {
  const std::string id = t.id;
  try {
    devices_.permit(t);  // the device may have been disarmed or lost while the task was queued
    resources_.hold(t.resources, id);
    move(t, State::Running, "resources available");
  } catch (const Error& e) {
    resources_.release(id);
    return finish(t, State::Failed, &e, e.code);
  }
  t.timer = loop_.after(milliseconds(t.timeout_ms), [this, id] { expire(id); });
  devices_.execute(t, [this, id](const json&, const Error* error) {
    if (!error) return;
    if (auto it = tasks_.find(id); it != tasks_.end() && !terminal(it->second.state)) {
      bool lost = error->code == "CONNECTION_LOST" || error->code == "DRIVER_EXITED" || error->code == "DRIVER_TIMEOUT";
      finish(it->second, lost ? State::Faulted : State::Failed, error, error->code);
    }
  });
}

void Scheduler::expire(const std::string& id) {
  auto it = tasks_.find(id);
  if (it == tasks_.end()) return;
  it->second.error = Error("TIMEOUT", "The task did not finish within " + std::to_string(it->second.timeout_ms) + " ms.").to_json();
  cancel(id, "timed out");
}

void Scheduler::cancel(const std::string& id, const std::string& reason) {
  Task& t = need(id);
  if (t.state != State::Running && t.state != State::Paused) return finish(t, State::Cancelled, nullptr, reason);
  if (t.cancel_requested) return;
  t.cancel_requested = true;
  t.cancel_reason = reason;
  loop_.cancel(t.timer);
  // Cancelled is only reported once the driver confirms that it stopped.
  t.timer = loop_.after(grace_, [this, id] {
    auto it = tasks_.find(id);
    if (it == tasks_.end()) return;
    std::string device = it->second.device;
    Error e("CANCEL_UNCONFIRMED", "The driver did not confirm that it stopped. Check the machine before using it again.");
    finish(it->second, State::Faulted, &e, e.code);
    devices_.abandon(device, e.code, e.what());
  });
  bus_.publish("task.cancelling", "info", t.device, {{"task", id}, {"reason", reason}});
  devices_.signal(t, "cancel", [](const json&, const Error*) {});
}

void Scheduler::hold(const std::string& id, State to, const std::string& what, Reply reply) {
  Task& t = need(id);
  if (!t.pausable) throw Error("NOT_PAUSABLE", t.capability + " cannot be paused on this device.");
  if (!can_move(t.state, to) || t.cancel_requested) throw Error("INVALID_TRANSITION", "A " + name(t.state) + " task cannot " + what + ".");
  if (to == State::Running) devices_.permit(t);
  devices_.signal(t, what, [this, id, to, what, reply](const json&, const Error* error) {
    if (error) return reply(nullptr, error);
    auto it = tasks_.find(id);
    if (it == tasks_.end() || !can_move(it->second.state, to)) {
      Error e("TASK_NOT_ACTIVE", "The task finished before it could " + what + ".");
      return reply(nullptr, &e);
    }
    Task& t = it->second;
    try {
      move(t, to, what + "d");
    } catch (const Error& e) {
      return reply(nullptr, &e);
    }
    loop_.cancel(t.timer);  // time spent paused does not count towards the timeout
    if (to == State::Running) t.timer = loop_.after(milliseconds(t.timeout_ms), [this, id] { expire(id); });
    reply(&t, nullptr);
  });
}

void Scheduler::steer(const std::string& id, const json& set_points, milliseconds age) {
  Task& t = need(id);
  const json capability = devices_.capability(t.device, t.capability);
  if (!capability.contains("steering")) throw Error("NOT_STEERABLE", t.capability + " cannot be steered while it runs.");
  const json& steering = capability["steering"];
  if (t.state != State::Running || t.cancel_requested) throw Error("TASK_NOT_ACTIVE", "Only a running task can be steered. This one is " + (t.cancel_requested ? "stopping" : name(t.state)) + ".");
  const milliseconds life = milliseconds(steering["timeout_ms"].get<int64_t>()) - age;
  if (life.count() <= 0) throw Error("STALE_COMMAND", "These set-points are " + std::to_string(age.count()) + " ms old. The limit is " + steering["timeout_ms"].dump() + " ms.");
  if (auto issues = check_arguments({{"name", t.capability}, {"params", steering["params"]}, {"one_of", steering.value("one_of", json::array())}}, set_points); !issues.empty())
    throw Error(issues[0].code, issues[0].message, {{"issues", issues_to_json(issues)}});
  devices_.permit(t);
  devices_.steer(t, set_points, life);
}

void Scheduler::on_progress(const std::string& id, double fraction, const std::string& stage) {
  auto it = tasks_.find(id);
  if (it == tasks_.end()) return;
  it->second.progress = std::clamp(fraction, 0.0, 1.0);
  it->second.stage = stage;
  bus_.publish("task.progress", "info", it->second.device, {{"task", id}, {"progress", it->second.progress}, {"stage", stage}});
}

void Scheduler::on_done(const std::string& id, const json& outcome) {
  auto it = tasks_.find(id);
  if (it == tasks_.end()) return;
  Task& t = it->second;
  const std::string how = outcome.value("outcome", "faulted");
  t.result = outcome.value("result", json());
  const json e = outcome.value("error", json::object());
  bool timed_out = t.error.is_object() && t.error.value("code", "") == "TIMEOUT";
  Error error(e.is_object() ? e.value("code", "TASK_FAILED") : "TASK_FAILED", e.is_object() ? e.value("message", "The device could not complete the task.") : "",
              e.is_object() ? e.value("details", json::object()) : json::object());
  if (how == "completed") {
    t.progress = 1;
    t.error = nullptr;
    finish(t, State::Completed, nullptr, "completed");
  } else if (how == "cancelled" && timed_out) {
    finish(t, State::Failed, nullptr, "TIMEOUT");
  } else if (how == "cancelled") {
    finish(t, State::Cancelled, nullptr, t.cancel_requested ? t.cancel_reason : "stopped by the device");
  } else {
    finish(t, how == "failed" ? State::Failed : State::Faulted, &error, error.code);
  }
}

void Scheduler::end_together(const std::vector<std::string>& ids, const std::function<void(Task&)>& end) {
  bool outer = std::exchange(pumping_, true);
  for (auto& id : ids)
    if (auto it = tasks_.find(id); it != tasks_.end()) end(it->second);
  pumping_ = outer;
  pump();
}

void Scheduler::device_lost(const std::string& device, const std::string& code, const std::string& why) {
  std::vector<std::string> affected;
  for (auto& [id, t] : tasks_)
    if (t.device == device) affected.push_back(id);
  Error e(code, why);
  end_together(affected, [&](Task& t) {
    bool moving = t.state == State::Running || t.state == State::Paused;
    finish(t, t.state == State::Created ? State::Cancelled : moving ? State::Faulted : State::Failed, &e, code);
  });
}
void Scheduler::owner_gone(const std::string& owner) {
  resources_.owner_gone(owner);
  std::vector<std::string> affected;
  for (auto& [id, t] : tasks_)
    if (t.owner == owner) affected.push_back(id);
  end_together(affected, [&](Task& t) { cancel(t.id, "the application that started it has exited"); });
}
void Scheduler::when_finished(const std::string& id, std::function<void(const Task&)> fn) {
  need(id);
  waiters_[id].push_back(std::move(fn));
}
}  // namespace yantra
