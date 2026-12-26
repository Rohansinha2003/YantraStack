// Typed runtime settings. Every key is declared once with its type, default and range, so an
// unknown key or a bad value is refused rather than ignored.
#pragma once
#include "../runtime/base.hpp"

namespace yantra {
class Config {
 public:
  /// Loads the file if it exists. Missing keys take their defaults.
  void load(const std::string& path);
  const json& get(const std::string& key) const;
  int64_t integer(const std::string& key) const { return get(key).get<int64_t>(); }
  bool flag(const std::string& key) const { return get(key).get<bool>(); }
  std::string text(const std::string& key) const { return get(key).get<std::string>(); }
  /// Validates, applies and atomically rewrites the file.
  void set(const std::string& key, const json& value);
  json describe() const;

 private:
  void save() const;
  std::string path_;
  json values_ = json::object();
};
}  // namespace yantra
