#include "log.hpp"

#include <filesystem>
#include <iostream>

namespace yantra {
namespace {
constexpr size_t kRotateBytes = 5u << 20;
constexpr int kKeep = 3;
int rank(const std::string& level) {
  return level == "debug" ? 0 : level == "info" ? 1 : level == "warning" ? 2 : 3;
}
}  // namespace
Log& Log::get() {
  static Log log;
  return log;
}
void Log::open(const std::string& path, bool echo) {
  path_ = path;
  echo_ = echo;
  file_.open(path, std::ios::app);
  std::error_code ec;
  auto size = std::filesystem::file_size(path, ec);
  written_ = ec ? 0 : size;
}
void Log::set_level(const std::string& level) { threshold_ = rank(level); }
void Log::write(const char* level, const std::string& component, const std::string& message, json fields) {
  if (rank(level) < threshold_) return;
  json entry{{"ts", iso_time(now_ms())}, {"level", level}, {"component", component}, {"message", message}};
  if (!fields.empty()) entry["fields"] = std::move(fields);
  std::string line = entry.dump(-1, ' ', false, json::error_handler_t::replace);
  if (file_.is_open()) {
    file_ << line << '\n' << std::flush;
    written_ += line.size() + 1;
    if (written_ > kRotateBytes) rotate();
  }
  if (echo_) std::cerr << line << '\n';
  recent_.push_back(std::move(entry));
  if (recent_.size() > 2000) recent_.pop_front();
}
void Log::rotate() {
  file_.close();
  std::error_code ec;
  for (int i = kKeep - 1; i >= 1; --i)
    std::filesystem::rename(path_ + "." + std::to_string(i), path_ + "." + std::to_string(i + 1), ec);
  std::filesystem::rename(path_, path_ + ".1", ec);
  file_.open(path_, std::ios::trunc);
  written_ = 0;
}
json Log::tail(size_t limit, const std::string& component, const std::string& level) const {
  json out = json::array();
  for (auto it = recent_.rbegin(); it != recent_.rend() && out.size() < limit; ++it) {
    if (!component.empty() && !glob_match(component, (*it)["component"].get<std::string>())) continue;
    if (!level.empty() && rank((*it)["level"]) < rank(level)) continue;
    out.push_back(*it);
  }
  std::reverse(out.begin(), out.end());
  return out;
}
}  // namespace yantra
