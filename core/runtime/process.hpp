// Child processes: drivers, applications and helpers. Each runs in its own process group with a
// minimal environment, so it can be stopped together with anything it started.
#pragma once
#include <sys/types.h>

#include <map>

#include "loop.hpp"

namespace yantra {
struct SpawnSpec {
  std::vector<std::string> argv;
  std::string cwd;
  std::map<std::string, std::string> env;  // added to a minimal base environment
  int64_t open_files = 256, cpu_seconds = 0;
};
struct Child { pid_t pid = 0; int in = -1, out = -1, err = -1; };
struct Usage { int64_t memory_bytes = 0; double cpu_seconds = 0; };

class Processes {
 public:
  using Exit = std::function<void(int status)>;
  explicit Processes(Loop& loop);
  Child spawn(const SpawnSpec& spec, Exit on_exit);
  /// Asks the group to stop, then forces it after `grace`.
  void stop(pid_t pid, milliseconds grace);
  void stop_all();
  static Usage usage(pid_t pid, bool with_children = true);
  static json describe_exit(int status);

 private:
  void reap();
  Loop& loop_;
  std::map<pid_t, Exit> children_;
};

/// Wraps a command so it can only reach the runtime socket and its own data folder.
struct SandboxSpec {
  std::string home, socket, data_dir, user_home;
  std::vector<std::string> readable;
  bool network = false;
};
/// Returns an empty list when this system offers no supported sandbox.
std::vector<std::string> sandboxed(const SandboxSpec& spec, const std::vector<std::string>& argv);
/// What keeps applications apart on this system, or "none" and the reason.
struct Sandbox { std::string kind, problem; };
Sandbox sandbox();
}  // namespace yantra
