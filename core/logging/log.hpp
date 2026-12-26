// Structured JSON-lines log with size-based rotation and an in-memory tail for clients.
#pragma once
#include <deque>
#include <fstream>

#include "../runtime/base.hpp"

namespace yantra {
class Log {
 public:
  static Log& get();
  void open(const std::string& path, bool echo);
  void set_level(const std::string& level);
  void write(const char* level, const std::string& component, const std::string& message, json fields = json::object());
  json tail(size_t limit, const std::string& component = "", const std::string& level = "") const;

 private:
  void rotate();
  std::string path_;
  std::ofstream file_;
  bool echo_ = false;
  int threshold_ = 1;
  size_t written_ = 0;
  std::deque<json> recent_;
};
inline void log_debug(const std::string& c, const std::string& m, json f = json::object()) { Log::get().write("debug", c, m, std::move(f)); }
inline void log_info(const std::string& c, const std::string& m, json f = json::object()) { Log::get().write("info", c, m, std::move(f)); }
inline void log_warn(const std::string& c, const std::string& m, json f = json::object()) { Log::get().write("warning", c, m, std::move(f)); }
inline void log_error(const std::string& c, const std::string& m, json f = json::object()) { Log::get().write("error", c, m, std::move(f)); }
}  // namespace yantra
