// The runtime's local journal (SQLite). It works offline and is the record of what was asked of
// each machine, so a task is not started unless it can be written down first.
#pragma once
#include <functional>
#include <vector>

#include "base.hpp"

struct sqlite3;
namespace yantra {
class Storage {
 public:
  explicit Storage(const std::string& path);
  ~Storage();
  Storage(const Storage&) = delete;
  Storage& operator=(const Storage&) = delete;
  /// Runs one statement. JSON objects and arrays are bound as text.
  std::vector<json> query(const std::string& sql, const std::vector<json>& params = {});
  void transaction(const std::function<void()>& work);
  int schema_version();

 private:
  void migrate();
  sqlite3* db_ = nullptr;
};
}  // namespace yantra
