// An arm of YantraStack behind ros2_control.
//
// The state comes from the telemetry of the runtime. Commands become set-points of `arm.follow_joints`, so the
// device checks each of them for limits and collisions, and stops by itself when they stop coming. The arm
// belongs to ROS only while a controller has claimed it; other programs can use it the rest of the time.
//
// This is not a servo loop. The device closes that loop itself, much faster than a controller here could.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <deque>
#include <future>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <hardware_interface/system_interface.hpp>
#include <pluginlib/class_list_macros.hpp>
#include <rclcpp/rclcpp.hpp>
#include <yantra/yantra.hpp>

namespace yantra_hardware {
using hardware_interface::CallbackReturn;
using hardware_interface::return_type;
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Names = std::vector<std::string>;
using yantra::json;

constexpr const char* kFollow = "arm.follow_joints";
constexpr auto kStale = 500ms;  // without news for this long, the state is unknown

struct Joint {
  std::string name, position, velocity;  // the last two are the names of its interfaces
  std::string unit;                      // rad or m
  bool gripper = false;                  // opening between the fingers = offset + scale * joint
  double offset = 0, scale = 1;
};

class YantraArm : public hardware_interface::SystemInterface {
 public:
  CallbackReturn on_init(const hardware_interface::HardwareComponentInterfaceParams& params) override {
    if (SystemInterface::on_init(params) != CallbackReturn::SUCCESS) return CallbackReturn::ERROR;
    const auto& given = info_.hardware_parameters;
    device_ = given.contains("device") ? given.at("device") : "";
    hardware_ = given.contains("hardware") && given.at("hardware") == "true";
    if (device_.empty()) return refuse("the parameter device is missing");
    for (const auto& j : info_.joints) {
      if (j.command_interfaces.size() != 1 || j.command_interfaces[0].name != "position") return refuse(j.name + " needs exactly one command interface, position");
      Joint joint{j.name, j.name + "/position", j.name + "/velocity", "m"};
      if (j.parameters.contains("gripper_scale")) {
        joint.gripper = true;
        joint.offset = std::stod(j.parameters.at("gripper_offset"));
        joint.scale = std::stod(j.parameters.at("gripper_scale"));
        if (joint.scale == 0) return refuse(j.name + ": gripper_scale must not be zero");
      } else if (j.parameters.contains("unit") && (j.parameters.at("unit") == "rad" || j.parameters.at("unit") == "m")) {
        joint.unit = j.parameters.at("unit");
      } else {
        return refuse(j.name + " needs a parameter unit, rad or m");
      }
      joints_.push_back(joint);
    }
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_configure(const rclcpp_lifecycle::State&) override {
    try {
      robot_ = yantra::Robot::connect(device_);
      if (!robot_->simulated() && !hardware_) return refuse(device_ + " is physical hardware. Set the parameter hardware to true to move it");
      const json wanted = robot_->describe(kFollow).at("steering").at("params");
      for (const auto& [name, param] : wanted.items())
        if (param.value("required", false) && std::none_of(joints_.begin(), joints_.end(), [&](const Joint& j) { return j.name == name; }))
          return refuse(device_ + " has a joint " + name + " that the robot description does not mention");
      for (const Joint& j : joints_) {
        const std::string name = j.gripper ? "gripper" : j.name;
        if (!wanted.contains(name)) return refuse(device_ + " has nothing called " + name);
        if (wanted[name].at("unit") != j.unit) return refuse(name + " is in " + wanted[name].at("unit").get<std::string>() + " on the device, and in " + j.unit + " in the robot description");
        if (auto limits = info_.limits.find(j.name); !j.gripper && limits != info_.limits.end() && limits->second.has_position_limits &&
            (limits->second.min_position < wanted[name].at("min").get<double>() - 0.001 || limits->second.max_position > wanted[name].at("max").get<double>() + 0.001))
          RCLCPP_WARN(get_logger(), "The description lets %s move further than %s allows. Such commands will be refused.", j.name.c_str(), device_.c_str());
      }
      latest_ = {};
      watch_ = robot_->watch([this](const json& channels) { hear(channels); }, 60);
    } catch (const yantra::Error& e) {
      return refuse(std::string(e.what()) + " [" + e.code + "]");
    } catch (const json::exception& e) {
      return refuse(device_ + " describes itself in an unexpected way: " + e.what());
    }
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_activate(const rclcpp_lifecycle::State&) override {
    for (auto end = Clock::now() + 5s; !news(); std::this_thread::sleep_for(10ms))
      if (Clock::now() > end) return refuse("no state arrived from " + device_ + complaint());
    copy_state();
    hold();
    claimed_ = 0;
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_deactivate(const rclcpp_lifecycle::State&) override { return end(); }
  CallbackReturn on_cleanup(const rclcpp_lifecycle::State&) override { return let_go(); }
  CallbackReturn on_shutdown(const rclcpp_lifecycle::State&) override { return let_go(); }
  CallbackReturn on_error(const rclcpp_lifecycle::State&) override { return let_go(); }

  // Runs beside the control loop, so it may wait for the device. The loop leaves the task alone until something is claimed.
  return_type prepare_command_mode_switch(const Names& start, const Names&) override {
    if (!ours(start) || claimed_ > 0) return return_type::OK;
    end();
    try {
      copy_state();
      hold();
      yantra::TaskOptions options;
      options.timeout = 24h;
      options.on_busy = "reject";
      options.while_connected = true;
      task_ = robot_->task(kFollow, {{"linger", yantra::quantity(1, "s")}}, options);
      task_->start(robot_->simulated());
    } catch (const yantra::Error& e) {
      task_.reset();
      RCLCPP_ERROR(get_logger(), "%s does not follow: %s [%s]", device_.c_str(), e.what(), e.code.c_str());
      return return_type::ERROR;
    }
    return return_type::OK;
  }

  return_type perform_command_mode_switch(const Names& start, const Names& stop) override {
    claimed_ += ours(start) - ours(stop);
    return return_type::OK;  // without set-points the device stops, and then ends the task by itself
  }

  return_type read(const rclcpp::Time&, const rclcpp::Duration&) override {
    if (copy_state()) return return_type::OK;
    RCLCPP_ERROR(get_logger(), "No state from %s for more than 0.5 s%s", device_.c_str(), complaint().c_str());
    return return_type::ERROR;
  }

  return_type write(const rclcpp::Time&, const rclcpp::Duration&) override {
    if (claimed_ <= 0 || !task_) return return_type::OK;
    try {
      while (!answers_.empty() && answers_.front().wait_for(0s) == std::future_status::ready) {
        auto answer = std::move(answers_.front());
        answers_.pop_front();
        answer.get();
      }
    } catch (const yantra::Error& e) {
      if (e.code == "STALE_COMMAND") {
        RCLCPP_WARN(get_logger(), "A set-point reached %s too late: %s", device_.c_str(), e.what());
      } else {
        RCLCPP_ERROR(get_logger(), "%s stopped following: %s", device_.c_str(), why(e).c_str());
        return return_type::ERROR;
      }
    }
    if (answers_.size() > 50) {
      RCLCPP_ERROR(get_logger(), "The runtime does not answer any more.");
      return return_type::ERROR;
    }
    json points = json::object();
    for (const Joint& j : joints_) {
      const double q = get_command<double>(j.position);
      if (!std::isfinite(q)) return return_type::OK;  // a controller has not written its first command yet
      points[j.gripper ? "gripper" : j.name] = yantra::quantity(j.gripper ? j.offset + j.scale * q : q, j.unit);
    }
    try {
      answers_.push_back(task_->steer_async(std::move(points)));
    } catch (const yantra::Error& e) {
      RCLCPP_ERROR(get_logger(), "%s cannot be reached: %s", device_.c_str(), e.what());
      return return_type::ERROR;
    }
    return return_type::OK;
  }

  ~YantraArm() override { let_go(); }

 private:
  struct State {
    std::vector<double> position, velocity;
    Clock::time_point at;
    std::string problem;
  };

  CallbackReturn refuse(const std::string& why) const {
    RCLCPP_ERROR(get_logger(), "%s.", why.c_str());
    return CallbackReturn::ERROR;
  }

  int ours(const Names& interfaces) const {
    return static_cast<int>(std::count_if(interfaces.begin(), interfaces.end(), [&](auto& i) { return std::any_of(joints_.begin(), joints_.end(), [&](auto& j) { return j.position == i; }); }));
  }

  /// A new state from the runtime, on the thread of the SDK.
  void hear(const json& channels) {
    State next;
    next.at = Clock::now();
    try {
      const json speeds = channels.value("joint_speeds", json::object());
      for (std::size_t i = 0; i < joints_.size(); ++i) {
        const Joint& j = joints_[i];
        const json& q = j.gripper ? channels.at("tool").at("gripper") : channels.at("joints").at(j.name);
        if (q.at("unit") != j.unit) throw yantra::Error("UNIT_MISMATCH", j.name + " is reported in " + q.at("unit").get<std::string>());
        next.position.push_back(j.gripper ? (q.at("value").get<double>() - j.offset) / j.scale : q.at("value").get<double>());
        if (!j.gripper && speeds.contains(j.name) && speeds[j.name].at("unit") == j.unit + "/s") {
          next.velocity.push_back(speeds[j.name].at("value"));
        } else {  // from two positions
          const double dt = std::chrono::duration<double>(next.at - before_.at).count();
          next.velocity.push_back(before_.position.empty() || dt <= 0 ? 0 : (next.position[i] - before_.position[i]) / dt);
        }
      }
      before_ = next;
    } catch (const std::exception& e) {
      const std::scoped_lock lock(mutex_);
      latest_.problem = e.what();
      return;
    }
    const std::scoped_lock lock(mutex_);
    latest_ = std::move(next);
  }

  bool news() {
    const std::scoped_lock lock(mutex_);
    return !latest_.position.empty() && Clock::now() - latest_.at < kStale;
  }
  std::string complaint() {
    const std::scoped_lock lock(mutex_);
    return latest_.problem.empty() ? "" : ": " + latest_.problem;
  }

  bool copy_state() {
    const std::scoped_lock lock(mutex_);
    if (latest_.position.empty() || Clock::now() - latest_.at > kStale) return false;
    for (std::size_t i = 0; i < joints_.size(); ++i) {
      set_state(joints_[i].position, latest_.position[i]);
      set_state(joints_[i].velocity, latest_.velocity[i]);
    }
    return true;
  }

  /// Until a controller says otherwise, every joint stays where it is.
  void hold() {
    for (const Joint& j : joints_) set_command(j.position, get_state<double>(j.position));
  }

  /// Why the device ended the task, in its own words.
  std::string why(const yantra::Error& e) {
    try {
      const json task = robot_->runtime().call("tasks.get", {{"task", task_->id()}}, 300ms);
      if (task.at("error").is_object()) return task["error"].at("message").get<std::string>() + " [" + task["error"].at("code").get<std::string>() + "]";
      if (!task.at("transitions").empty()) return "the task was " + task.at("state").get<std::string>() + ", " + task["transitions"].back().at("reason").get<std::string>();
    } catch (const std::exception&) {
    }
    return std::string(e.what()) + " [" + e.code + "]";
  }

  CallbackReturn end() {
    claimed_ = 0;
    answers_.clear();
    if (auto task = std::exchange(task_, std::nullopt)) {
      try {
        task->cancel();
        (void)task->wait();
      } catch (const yantra::Error&) {  // it has already ended, or the runtime has
      }
    }
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn let_go() {
    end();
    watch_.close();
    robot_.reset();
    return CallbackReturn::SUCCESS;
  }

  std::string device_;
  bool hardware_ = false;
  std::vector<Joint> joints_;
  std::optional<yantra::Robot> robot_;
  std::optional<yantra::Task> task_;
  std::deque<std::future<json>> answers_;
  std::atomic<int> claimed_ = 0;  // command interfaces that controllers hold at the moment
  std::mutex mutex_;
  State latest_, before_;
  yantra::Subscription watch_;
};
}  // namespace yantra_hardware

PLUGINLIB_EXPORT_CLASS(yantra_hardware::YantraArm, hardware_interface::SystemInterface)
