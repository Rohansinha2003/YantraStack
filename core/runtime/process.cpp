#include "process.hpp"

#include <fcntl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <sstream>
#ifdef __APPLE__
#include <libproc.h>
#include <mach/mach_time.h>
#endif

namespace yantra {
namespace {
#ifdef __linux__
std::string first_line(const std::string& path) {
  std::ifstream f(path);
  std::string line;
  std::getline(f, line);
  return line;
}
/// A process and everything below it.
std::vector<pid_t> tree(pid_t pid) {
  std::vector<pid_t> all{pid};
  for (size_t i = 0; i < all.size(); ++i) {
    std::error_code ec;
    for (auto& thread : std::filesystem::directory_iterator("/proc/" + std::to_string(all[i]) + "/task", ec)) {
      std::ifstream children(thread.path() / "children");
      for (pid_t child; children >> child;) all.push_back(child);
    }
  }
  return all;
}
#endif
/// Asks a process to finish. bubblewrap does not pass signals on, so the application inside gets it directly.
void ask_to_finish(pid_t pid) {
#ifdef __linux__
  if (first_line("/proc/" + std::to_string(pid) + "/comm") == "bwrap") {
    bool inside = false;
    for (pid_t p : tree(pid))
      if (first_line("/proc/" + std::to_string(p) + "/comm") != "bwrap") inside |= ::kill(p, SIGTERM) == 0;
    if (inside) return;
  }
#endif
  ::killpg(pid, SIGTERM);
}
}  // namespace

Processes::Processes(Loop& loop) : loop_(loop) {
  loop_.on_signal(SIGCHLD, [this] { reap(); });
}

Child Processes::spawn(const SpawnSpec& spec, Exit on_exit) {
  int in[2], out[2], err[2], status[2];
  for (int* p : {in, out, err, status}) {
    if (::pipe(p) != 0) throw Error("SYSTEM", "Cannot create a pipe: " + std::string(std::strerror(errno)));
    ::fcntl(p[0], F_SETFD, FD_CLOEXEC);
    ::fcntl(p[1], F_SETFD, FD_CLOEXEC);
  }
  std::map<std::string, std::string> env = {{"PATH", "/usr/bin:/bin:/usr/sbin:/sbin"}, {"LANG", "C.UTF-8"}};
  for (const char* key : {"HOME", "TMPDIR", "USER"})
    if (const char* v = std::getenv(key)) env[key] = v;
  for (auto& [k, v] : spec.env) env[k] = v;
  std::vector<std::string> pairs;
  for (auto& [k, v] : env) pairs.push_back(k + "=" + v);
  std::vector<char*> argv, envp;
  for (auto& a : spec.argv) argv.push_back(const_cast<char*>(a.c_str()));
  for (auto& e : pairs) envp.push_back(e.data());
  argv.push_back(nullptr);
  envp.push_back(nullptr);

  pid_t pid = ::fork();
  if (pid < 0) throw Error("SYSTEM", "Cannot start a process: " + std::string(std::strerror(errno)));
  if (pid == 0) {  // only async-signal-safe calls from here to exec
    ::setpgid(0, 0);
    ::signal(SIGPIPE, SIG_DFL);
    ::signal(SIGCHLD, SIG_DFL);
    ::signal(SIGTERM, SIG_DFL);
    ::signal(SIGINT, SIG_DFL);
    ::dup2(in[0], 0);
    ::dup2(out[1], 1);
    ::dup2(err[1], 2);
    rlimit files{static_cast<rlim_t>(spec.open_files), static_cast<rlim_t>(spec.open_files)};
    ::setrlimit(RLIMIT_NOFILE, &files);
    rlimit core{0, 0};
    ::setrlimit(RLIMIT_CORE, &core);
    if (spec.cpu_seconds > 0) {
      rlimit cpu{static_cast<rlim_t>(spec.cpu_seconds), static_cast<rlim_t>(spec.cpu_seconds + 5)};
      ::setrlimit(RLIMIT_CPU, &cpu);
    }
    if (spec.cwd.empty() || ::chdir(spec.cwd.c_str()) == 0) ::execve(argv[0], argv.data(), envp.data());
    int why = errno;
    [[maybe_unused]] ssize_t n = ::write(status[1], &why, sizeof why);
    ::_exit(127);
  }
  ::setpgid(pid, pid);
  for (int fd : {in[0], out[1], err[1], status[1]}) ::close(fd);
  int why = 0;
  ssize_t n;
  do n = ::read(status[0], &why, sizeof why);
  while (n < 0 && errno == EINTR);
  ::close(status[0]);
  if (n == sizeof why) {
    for (int fd : {in[1], out[0], err[0]}) ::close(fd);
    ::waitpid(pid, nullptr, 0);
    throw Error("START_FAILED", "Cannot start " + spec.argv[0] + ": " + std::strerror(why));
  }
  children_[pid] = std::move(on_exit);
  return {pid, in[1], out[0], err[0]};
}

void Processes::reap() {
  std::vector<pid_t> pids;
  for (auto& [pid, fn] : children_) pids.push_back(pid);
  for (pid_t pid : pids) {
    int status = 0;
    if (::waitpid(pid, &status, WNOHANG) != pid) continue;
    ::killpg(pid, SIGKILL);  // anything the child left behind
    auto node = children_.extract(pid);
    if (!node.empty() && node.mapped()) node.mapped()(status);
  }
}
void Processes::stop(pid_t pid, milliseconds grace) {
  if (!children_.contains(pid)) return;
  ask_to_finish(pid);
  loop_.after(grace, [this, pid] {
    if (children_.contains(pid)) ::killpg(pid, SIGKILL);
  });
}
void Processes::stop_all() {
  for (auto& [pid, fn] : children_) {
    fn = nullptr;
    ask_to_finish(pid);
  }
  for (int i = 0; i < 100 && !children_.empty(); ++i) {
    if (i == 60)
      for (auto& [pid, fn] : children_) ::killpg(pid, SIGKILL);
    ::usleep(20000);
    reap();
  }
}
json Processes::describe_exit(int status) {
  if (WIFSIGNALED(status)) return {{"signal", WTERMSIG(status)}, {"text", std::string("stopped by signal ") + std::to_string(WTERMSIG(status))}};
  return {{"code", WEXITSTATUS(status)}, {"text", "exited with code " + std::to_string(WEXITSTATUS(status))}};
}
Usage Processes::usage(pid_t pid, [[maybe_unused]] bool with_children) {
  Usage u;
#ifdef __APPLE__
  rusage_info_v2 info{};
  if (proc_pid_rusage(pid, RUSAGE_INFO_V2, reinterpret_cast<rusage_info_t*>(&info)) == 0) {
    static const mach_timebase_info_data_t base = [] { mach_timebase_info_data_t b; mach_timebase_info(&b); return b; }();
    u.memory_bytes = static_cast<int64_t>(info.ri_phys_footprint);
    u.cpu_seconds = static_cast<double>(info.ri_user_time + info.ri_system_time) * base.numer / base.denom / 1e9;
  }
#else
  for (pid_t p : with_children ? tree(pid) : std::vector<pid_t>{pid}) {  // an application has the processes of its sandbox above it
    const std::string proc = "/proc/" + std::to_string(p);
    std::ifstream statm(proc + "/statm");
    int64_t total = 0, resident = 0;
    if (statm >> total >> resident) u.memory_bytes += resident * ::sysconf(_SC_PAGESIZE);
    std::string all = first_line(proc + "/stat");
    auto at = all.rfind(')');
    if (at == std::string::npos) continue;
    std::istringstream rest(all.substr(at + 2));
    std::string skip;
    for (int i = 0; i < 11; ++i) rest >> skip;
    double ticks = 0;  // its own, and those of children that have ended
    for (int i = 0; i < (with_children ? 4 : 2); ++i)
      if (double t; rest >> t) ticks += t;
    u.cpu_seconds += ticks / static_cast<double>(::sysconf(_SC_CLK_TCK));
  }
#endif
  return u;
}

namespace {
#ifdef __APPLE__
constexpr const char* kSandbox = "/usr/bin/sandbox-exec";
#else
constexpr const char* kSandbox = "/usr/bin/bwrap";
#endif
}  // namespace
Sandbox sandbox() {
  static const Sandbox found = [] {
    if (!std::filesystem::exists(kSandbox)) return Sandbox{"none", std::string(kSandbox) + " is not installed."};
#ifdef __APPLE__
    return Sandbox{"macos-sandbox", ""};
#else
    // Whether the system allows it is only known by trying. Ubuntu 24.04 does not, unless a profile says so.
    int out[2];
    if (::pipe(out) != 0) return Sandbox{"none", std::strerror(errno)};
    pid_t pid = ::fork();
    if (pid == 0) {
      ::dup2(out[1], 2);
      ::close(out[0]);
      ::execl(kSandbox, kSandbox, "--unshare-user", "--disable-userns", "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev", "--", "/usr/bin/true", static_cast<char*>(nullptr));
      ::_exit(127);
    }
    ::close(out[1]);
    std::string said;
    char part[256];
    for (ssize_t n; (n = ::read(out[0], part, sizeof part)) > 0;) said.append(part, static_cast<size_t>(n));
    ::close(out[0]);
    int status = 0;
    if (pid > 0) ::waitpid(pid, &status, 0);
    if (pid > 0 && WIFEXITED(status) && WEXITSTATUS(status) == 0) return Sandbox{"bubblewrap", ""};
    while (!said.empty() && said.back() == '\n') said.pop_back();
    return Sandbox{"none", "This system does not let bubblewrap build a sandbox (" + said + "). On Ubuntu it needs an AppArmor profile. To add it in a source checkout, run: sudo scripts/linux-setup.sh"};
#endif
  }();
  return found;
}
std::vector<std::string> sandboxed(const SandboxSpec& s, const std::vector<std::string>& argv) {
  if (sandbox().kind == "none") return {};
  std::vector<std::string> out;
#ifdef __APPLE__
  auto quote = [](const std::string& p) {
    std::string q = "\"";
    for (char c : p) {
      if (c == '"' || c == '\\') q += '\\';
      q += c;
    }
    return q + "\"";
  };
  // Later rules win. Private files and everything writable are closed first, then the few paths
  // the application needs are opened, and the runtime's own secrets are closed last.
  std::ostringstream p;
  p << "(version 1)(allow default)(deny file-write*)(deny file-read* (subpath " << quote(s.user_home) << ") (subpath " << quote(s.home) << "))";
  if (!s.network) p << "(deny network*)";
  p << "(deny process-exec (subpath \"/usr/bin\") (subpath \"/bin\") (subpath \"/usr/sbin\") (subpath \"/sbin\"))";
  p << "(allow file-read-metadata)";
  for (auto& r : s.readable) p << "(allow file-read* (subpath " << quote(r) << "))";
  p << "(allow file-read* file-write* (subpath " << quote(s.data_dir) << "))";
  p << "(allow file-write* (literal \"/dev/null\"))";
  for (const char* d : {"/run/admin.token", "/journal.db", "/journal.db-wal", "/journal.db-shm", "/config.json"}) p << "(deny file-read* file-write* (literal " << quote(s.home + d) << "))";
  p << "(deny file-read* file-write* (subpath " << quote(s.home + "/keys") << "))";
  p << "(allow network-outbound (literal " << quote(s.socket) << "))";
  out = {kSandbox, "-p", p.str()};
#else
  // Only what is named here exists inside: libraries, but none of the programs of the system. Everything except the
  // data folder is read-only, so that a write elsewhere is refused instead of vanishing with the sandbox.
  out = {kSandbox, "--die-with-parent", "--unshare-user", "--disable-userns", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try", "--new-session",
         "--proc", "/proc", "--dev", "/dev", "--size", "16777216", "--tmpfs", "/dev/shm", "--remount-ro", "/dev"};
  if (!s.network) out.push_back("--unshare-net");
  std::vector<std::string> readable{"/usr/lib", "/usr/lib64", "/usr/local/lib", "/lib", "/lib64", "/usr/share/zoneinfo", "/etc/ld.so.cache", "/etc/localtime", "/sys/devices/system/cpu"};
  if (s.network) readable.insert(readable.end(), {"/etc/resolv.conf", "/etc/hosts", "/etc/nsswitch.conf", "/etc/ssl", "/usr/share/ca-certificates"});
  readable.insert(readable.end(), s.readable.begin(), s.readable.end());
  for (auto& r : readable) out.insert(out.end(), {"--ro-bind-try", r, r});
  out.insert(out.end(), {"--bind", s.data_dir, s.data_dir, "--bind", s.socket, s.socket, "--remount-ro", "/", "--"});
#endif
  out.insert(out.end(), argv.begin(), argv.end());
  return out;
}
}  // namespace yantra
