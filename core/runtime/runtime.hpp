// Wires the modules together and defines the runtime's public methods.
#pragma once
#include "apps.hpp"
#include "server.hpp"
#include "service.hpp"

namespace yantra {
struct Options {
  std::string home;
  std::vector<std::string> driver_paths;
  bool foreground = false;
};
class Runtime : public Journal {
 public:
  explicit Runtime(const Options& options);
  ~Runtime() override;
  void run();
  void save(const Task& task, State from, const std::string& reason) override;

 private:
  void recover();
  void prune();
  bool home_is_there() const;
  void probe_python();
  void python_checked();
  void watch_ports();
  void audit(const std::string& actor, const std::string& action, const std::string& target, const std::string& outcome, const json& details = json::object());
  void system_methods();
  void device_methods();
  void task_methods();
  void app_methods();
  json status();
  json doctor();
  json task_row(const json& row) const;
  json task(const std::string& id);
  void own(const Server::Call& call, const std::string& task_id);
  int64_t age_of(int64_t issued_at) const;

  Options options_;
  std::string token_;
  int64_t started_ = now_ms();
  int lock_ = -1;
  bool storage_ok_ = true, home_lost_ = false;
  Loop loop_;
  ServiceManager service_{loop_};
  EventBus bus_;
  Config config_;
  std::unique_ptr<Storage> storage_;
  Processes processes_{loop_};
  ResourceManager resources_;
  std::unique_ptr<DeviceManager> devices_;
  std::unique_ptr<Scheduler> scheduler_;
  std::unique_ptr<AppManager> apps_;
  std::unique_ptr<Server> server_;
  json python_ = {{"ok", false}, {"message", "not checked yet"}}, ports_ = json::array();
  bool python_checked_ = false;
  std::vector<std::function<void()>> waiting_for_python_;  // applications started before the check finished
  std::vector<std::shared_ptr<LineChannel>> helpers_;
  std::map<uint64_t, std::set<std::string>> tied_;  // tasks that end with the session that started them
};
}  // namespace yantra
