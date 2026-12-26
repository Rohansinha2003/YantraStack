// The same firmware core running on a computer behind a pseudo-terminal. It stands in for a real
// board, so the serial path can be tested end to end. Lines on standard input inject faults:
// "hang", "garbage", "unplug", "temp N".
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <string>

#include "../shared/ymp.h"

static int port = -1;
static bool hung = false, led = false;
static int temperature = 355;
static std::string uid = "none", inbox;
static size_t taken = 0;

uint32_t hal_millis() {
  static const auto start = std::chrono::steady_clock::now();
  return static_cast<uint32_t>(std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start).count());
}
int hal_read() { return taken < inbox.size() ? static_cast<unsigned char>(inbox[taken++]) : -1; }
void hal_write(const char* data, uint8_t length) { [[maybe_unused]] ssize_t n = ::write(port, data, length); }
void hal_led(bool on) { led = on; }
void hal_watchdog_feed() {}
const char* hal_board() { return "virtual-uno"; }
const char* hal_channels() { return "temp,vcc"; }
bool hal_sample(const char* channel, int32_t* value, const char** unit) {
  *unit = "adc";
  if (!strcmp(channel, "temp")) *value = temperature + static_cast<int32_t>(hal_millis() / 700 % 3) - 1;  // one count of noise
  else if (!strcmp(channel, "vcc")) *value = 225;
  else return false;
  return true;
}
int8_t hal_digital(uint8_t pin) { return pin >= 2 && pin <= 12 ? 1 : -1; }  // pulled up, nothing connected
uint32_t hal_free_memory() { return 0; }  // not meaningful here; measured on real builds
const char* hal_reset_reason() { return "power"; }
void hal_uid(char* out, uint8_t size) { snprintf(out, size, "%s", uid.c_str()); }
bool hal_store_uid(const char* value) { uid = value; return true; }

int main(int argc, char** argv) {
  if (argc > 1) uid = argv[1];
  port = ::posix_openpt(O_RDWR | O_NOCTTY);
  if (port < 0 || ::grantpt(port) || ::unlockpt(port)) return perror("pseudo-terminal"), 1;
  const char* path = ::ptsname(port);
  int keep = ::open(path, O_RDWR | O_NOCTTY);  // keeps the port open between clients
  termios raw{};
  ::tcgetattr(keep, &raw);
  ::cfmakeraw(&raw);
  ::tcsetattr(keep, TCSANOW, &raw);
  printf("%s\n", path);
  fflush(stdout);
  ymp::begin();
  std::string control;
  for (;;) {
    pollfd fds[2] = {{port, POLLIN, 0}, {0, POLLIN, 0}};
    ::poll(fds, 2, 5);
    if (fds[0].revents & POLLIN) {
      char chunk[256];
      ssize_t n = ::read(port, chunk, sizeof chunk);
      if (n > 0 && !hung) inbox.append(chunk, static_cast<size_t>(n));
    }
    if (fds[1].revents & (POLLIN | POLLHUP)) {
      char chunk[256];
      ssize_t n = ::read(0, chunk, sizeof chunk);
      if (n <= 0) return 0;
      control.append(chunk, static_cast<size_t>(n));
      for (size_t at; (at = control.find('\n')) != std::string::npos; control.erase(0, at + 1)) {
        std::string c = control.substr(0, at);
        if (c == "hang") hung = true;
        else if (c == "garbage") hal_write("\x01\x02<<<noise*ZZZZ\n", 17);
        else if (c == "unplug") return 0;
        else if (c.rfind("temp ", 0) == 0) temperature = atoi(c.c_str() + 5);
      }
    }
    if (!hung) ymp::poll();
    if (taken == inbox.size()) inbox.clear(), taken = 0;
  }
}
