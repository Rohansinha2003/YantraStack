// Moves tasks through their lifecycle, one owner per exclusive resource. Every transition is
// written to the journal before it takes effect.
#pragma once
#include <functional>
#include <map>

#include "../event-bus/event_bus.hpp"
#include "../resource-manager/resources.hpp"
#include "../runtime/loop.hpp"
#include "task.hpp"

namespace yantra {
/// What the scheduler needs from the device side. Calls answer later through `Done`.
class DevicePort {
 public:
  using Done = std::function<void(const json& result, const Error* error)>;
  virtual ~DevicePort() = default;
  virtual json capability(const std::string& device, const std::string& name) = 0;
  virtual bool simulated(const std::string& device) = 0;
  /// Throws when the task may not run right now, for example because the device is not armed.
  virtual void permit(const Task& task) = 0;
  virtual void validate(const Task& task, Done done) = 0;
  virtual void execute(const Task& task, Done accepted) = 0;
  virtual void signal(const Task& task, const std::string& what, Done done) = 0;
  /// Hands a running task new set-points, which are void after `life`.
  virtual void steer(const Task& task, const json& set_points, milliseconds life) = 0;
  /// Stops the driver when it can no longer be trusted to stop the task itself.
  virtual void abandon(const std::string& device, const std::string& code, const std::string& why) = 0;
  /// Control of a real machine was lost. It must not move again before a person has looked at it.
  virtual void distrust(const std::string& device, const std::string& code) = 0;
};
class Journal {
 public:
  virtual ~Journal() = default;
  virtual void save(const Task& task, State from, const std::string& reason) = 0;
};

class Scheduler {
 public:
  using Reply = std::function<void(const Task* task, const Error* error)>;
  struct Request {
    std::string device, capability, owner;
    json args;
    int64_t timeout_ms = 60000;
    int priority = 0;
    bool reject_if_busy = false;
  };
  Scheduler(Loop& loop, EventBus& bus, ResourceManager& resources, DevicePort& devices, Journal& journal, milliseconds cancel_grace)
      : loop_(loop), bus_(bus), resources_(resources), devices_(devices), journal_(journal), grace_(cancel_grace) {}

  /// Asks the device whether an operation is possible. Nothing moves, and nothing is recorded.
  void check(const Request& request, DevicePort::Done done) { devices_.validate(build(request), std::move(done)); }
  /// A task that nobody starts within `unstarted_life` is cancelled.
  const Task& create(const Request& request);
  void plan(const std::string& id, Reply reply);
  /// Replies once the task is queued, running or refused. `approved_basis` ties the start to the
  /// plan that was reviewed: if the scene or calibration has changed since, the start is refused.
  void start(const std::string& id, const std::string& approved_basis, Reply reply);
  void cancel(const std::string& id, const std::string& reason);
  void pause(const std::string& id, Reply reply) { hold(id, State::Paused, "pause", std::move(reply)); }
  void resume(const std::string& id, Reply reply) { hold(id, State::Running, "resume", std::move(reply)); }
  /// Updates what a running task aims for, for capabilities that declare `steering`. `age` is the
  /// time since the sender decided on it. Nothing is recorded, because the next update soon follows.
  void steer(const std::string& id, const json& set_points, milliseconds age);

  void on_progress(const std::string& id, double fraction, const std::string& stage);
  void on_done(const std::string& id, const json& outcome);
  void device_lost(const std::string& device, const std::string& code, const std::string& why);
  void owner_gone(const std::string& owner);

  const Task* find(const std::string& id) const;
  std::vector<const Task*> active() const;
  size_t unfinished() const { return tasks_.size(); }
  void when_finished(const std::string& id, std::function<void(const Task&)> fn);
  void set_cancel_grace(milliseconds grace) { grace_ = grace; }
  void set_unstarted_life(milliseconds life) { unstarted_life_ = life; }
  void pump();

 private:
  Task build(const Request& request);
  Task& need(const std::string& id);
  void move(Task& task, State to, const std::string& reason);
  void finish(Task& task, State to, const Error* error, const std::string& reason);
  void begin(Task& task);
  void hold(const std::string& id, State to, const std::string& what, Reply reply);
  void expire(const std::string& id);
  /// Ends several tasks without letting a freed resource start another one part-way through.
  void end_together(const std::vector<std::string>& ids, const std::function<void(Task&)>& end);
  Loop& loop_;
  EventBus& bus_;
  ResourceManager& resources_;
  DevicePort& devices_;
  Journal& journal_;
  milliseconds grace_, unstarted_life_ = std::chrono::minutes(10);
  std::map<std::string, Task> tasks_;  // unfinished tasks only
  std::map<std::string, std::vector<std::function<void(const Task&)>>> waiters_;
  bool pumping_ = false;
};
}  // namespace yantra
