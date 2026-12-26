// Devices, their driver processes, and the rules for when a machine may move.
#pragma once
#include <memory>
#include <set>

#include "../configuration/config.hpp"
#include "../event-bus/event_bus.hpp"
#include "../runtime/channel.hpp"
#include "../runtime/process.hpp"
#include "../runtime/storage.hpp"
#include "../scheduler/scheduler.hpp"

namespace yantra {
class DeviceManager : public DevicePort {
 public:
  using Reply = Done;
  DeviceManager(Loop& loop, EventBus& bus, Storage& storage, Config& config, Processes& processes, std::vector<std::string> driver_paths);
  void attach(Scheduler& scheduler) { scheduler_ = &scheduler; }

  void scan_drivers();
  json drivers() const;
  json driver(const std::string& name) const;

  void load();
  void add(const std::string& id, const std::string& driver, const json& config, bool auto_connect);
  void remove(const std::string& id);
  json list() const;
  json get(const std::string& id) const;
  void connect(const std::string& id, Reply reply);
  void disconnect(const std::string& id, const std::string& reason);
  void ask(const std::string& id, const std::string& method, const json& params, Reply reply);  // read_state and query

  void commission(const std::string& id, const json& record, const std::string& actor);
  json arm(const std::string& id, int64_t ttl_s, const std::string& actor);
  void disarm(const std::string& id, const std::string& why);

  uint64_t watch(const std::string& id, double hz, std::function<void(const json&)> sink);
  void unwatch(uint64_t watcher);
  void shutdown();

  json capability(const std::string& device, const std::string& name) override;
  bool simulated(const std::string& device) override;
  void permit(const Task& task) override;
  void validate(const Task& task, Done done) override;
  void execute(const Task& task, Done accepted) override;
  void signal(const Task& task, const std::string& what, Done done) override;
  void steer(const Task& task, const json& set_points, milliseconds life) override;
  void abandon(const std::string& device, const std::string& code, const std::string& why) override;
  void distrust(const std::string& device, const std::string& code) override { disarm(device, "control was lost (" + code + ")"); }

 private:
  enum class Status { Offline, Starting, Online, Lost, Faulted };
  struct Driver { json manifest; std::string path; std::vector<std::string> problems; };
  struct Link { pid_t pid = 0; std::unique_ptr<RpcPeer> rpc; std::shared_ptr<LineChannel> errors; };
  struct Device {
    std::string id, driver;
    json config, descriptor = json::object(), status = json::object(), commissioning, fault;
    std::map<std::string, json> capabilities;
    bool auto_connect = true, checking = false;
    Status link = Status::Offline;
    std::shared_ptr<Link> process;
    int64_t last_seen = 0, online_since = 0, armed_until = 0;
    std::string armed_by;
    uint64_t generation = 0, retry = 0;
    int attempts = 0;
    std::vector<Reply> waiting;
  };
  struct Watcher { std::string device; milliseconds period; int64_t due; std::function<void(const json&)> sink; };
  struct Feed { uint64_t timer = 0; bool busy = false; milliseconds period{0}; };

  static const char* text(Status s);
  Device& need(const std::string& id);
  const Device& need(const std::string& id) const;
  Device* current(const std::string& id, uint64_t generation);
  void bring_up(Device& d);
  void step(Device& d, const std::string& method, json params, milliseconds limit, std::function<void(Device&, const json&)> next);
  void online(Device& d);
  void lose(Device& d, Status to, const std::string& code, const std::string& why);
  void drop_process(Device& d);
  void retry_later(Device& d);
  void heartbeat();
  void notified(const std::string& id, const std::string& method, const json& params);
  void motion_rules(const Device& d) const;
  void refresh_feed(const std::string& device);
  json describe(const Device& d) const;
  void changed(const Device& d, const char* severity = "info");

  Loop& loop_;
  EventBus& bus_;
  Storage& storage_;
  Config& config_;
  Processes& processes_;
  Scheduler* scheduler_ = nullptr;
  std::vector<std::string> paths_;
  std::map<std::string, Driver> drivers_;
  std::map<std::string, Device> devices_;
  std::map<uint64_t, Watcher> watchers_;
  std::map<std::string, Feed> feeds_;
  uint64_t next_watcher_ = 1;
  bool closing_ = false;
};
}  // namespace yantra
