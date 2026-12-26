#include "service.hpp"

#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <cstdlib>
#include <cstring>

namespace yantra {
ServiceManager::ServiceManager(Loop& loop) : loop_(loop) {
  if (const char* path = std::getenv("NOTIFY_SOCKET")) socket_ = path;
  const char *limit = std::getenv("WATCHDOG_USEC"), *whom = std::getenv("WATCHDOG_PID");
  if (limit && (!whom || std::atoll(whom) == ::getpid())) watchdog_ = milliseconds(std::atoll(limit) / 1000);
  for (const char* name : {"NOTIFY_SOCKET", "WATCHDOG_USEC", "WATCHDOG_PID"}) ::unsetenv(name);
}
void ServiceManager::ready(const std::string& status) {
  send("READY=1\nSTATUS=" + status);
  if (socket_.empty() || watchdog_.count() < 3) return;
  loop_.every(watchdog_ / 3, [this] { send("WATCHDOG=1"); });
}
void ServiceManager::stopping() { send("STOPPING=1"); }

void ServiceManager::send(const std::string& message) const {
  sockaddr_un to{};
  if (socket_.empty() || socket_.size() >= sizeof to.sun_path) return;
  to.sun_family = AF_UNIX;
  std::memcpy(to.sun_path, socket_.data(), socket_.size());
  if (to.sun_path[0] == '@') to.sun_path[0] = '\0';  // Linux's abstract names
  int fd = ::socket(AF_UNIX, SOCK_DGRAM, 0);
  if (fd < 0) return;
  auto size = static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) + socket_.size() + (to.sun_path[0] ? 1 : 0));
  [[maybe_unused]] ssize_t n = ::sendto(fd, message.data(), message.size(), 0, reinterpret_cast<sockaddr*>(&to), size);
  ::close(fd);
}
}  // namespace yantra
