#include "storage.hpp"

#include <sqlite3.h>

namespace yantra {
namespace {
// Each entry upgrades the schema by one version. Never edit an entry that has shipped.
const char* const kMigrations[] = {
    R"sql(
CREATE TABLE devices(
  id TEXT PRIMARY KEY, driver TEXT NOT NULL, config TEXT NOT NULL DEFAULT '{}', auto_connect INTEGER NOT NULL DEFAULT 1,
  commissioning TEXT, created_at INTEGER NOT NULL);
CREATE TABLE tasks(
  id TEXT PRIMARY KEY, device TEXT NOT NULL, capability TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL,
  args TEXT NOT NULL, plan TEXT, result TEXT, error TEXT, stage TEXT NOT NULL DEFAULT '', progress REAL NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0, timeout_ms INTEGER NOT NULL, simulated INTEGER NOT NULL,
  created_at INTEGER NOT NULL, started_at INTEGER, finished_at INTEGER);
CREATE INDEX tasks_by_time ON tasks(created_at DESC);
CREATE INDEX tasks_by_state ON tasks(state);
CREATE INDEX tasks_by_device ON tasks(device, created_at DESC);
CREATE TABLE task_transitions(
  task TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, seq INTEGER NOT NULL, from_state TEXT NOT NULL, to_state TEXT NOT NULL,
  reason TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(task, seq)) WITHOUT ROWID;
CREATE TABLE events(id INTEGER PRIMARY KEY, at INTEGER NOT NULL, topic TEXT NOT NULL, severity TEXT NOT NULL, source TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX events_by_topic ON events(topic, id DESC);
CREATE TABLE audit(id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
  outcome TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE apps(
  name TEXT PRIMARY KEY, version TEXT NOT NULL, path TEXT NOT NULL, manifest TEXT NOT NULL, installed_at INTEGER NOT NULL);
CREATE TABLE app_runs(
  id TEXT PRIMARY KEY, app TEXT NOT NULL, version TEXT NOT NULL, started_at INTEGER NOT NULL, finished_at INTEGER, outcome TEXT, details TEXT);
CREATE INDEX app_runs_by_app ON app_runs(app, started_at DESC);
)sql",
};
}  // namespace

Storage::Storage(const std::string& path) {
  if (sqlite3_open_v2(path.c_str(), &db_, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, nullptr) != SQLITE_OK) {
    std::string why = sqlite3_errmsg(db_);
    sqlite3_close(db_);
    throw Error("STORAGE_UNAVAILABLE", "Cannot open " + path + ": " + why);
  }
  sqlite3_busy_timeout(db_, 250);
  query("PRAGMA journal_mode=WAL");
  query("PRAGMA synchronous=FULL");  // a running task must survive power loss as "running"
  query("PRAGMA foreign_keys=ON");
  migrate();
}
Storage::~Storage() { sqlite3_close(db_); }

std::vector<json> Storage::query(const std::string& sql, const std::vector<json>& params) {
  auto fail = [&]() -> Error { return Error("STORAGE_UNAVAILABLE", std::string("Local database error: ") + sqlite3_errmsg(db_)); };
  sqlite3_stmt* s = nullptr;
  if (sqlite3_prepare_v2(db_, sql.c_str(), -1, &s, nullptr) != SQLITE_OK) throw fail();
  struct Finalizer { sqlite3_stmt* s; ~Finalizer() { sqlite3_finalize(s); } } finalizer{s};
  for (size_t i = 0; i < params.size(); ++i) {
    const json& p = params[i];
    int n = static_cast<int>(i) + 1;
    if (p.is_null()) sqlite3_bind_null(s, n);
    else if (p.is_boolean()) sqlite3_bind_int(s, n, p.get<bool>());
    else if (p.is_number_integer()) sqlite3_bind_int64(s, n, p.get<int64_t>());
    else if (p.is_number()) sqlite3_bind_double(s, n, p.get<double>());
    else {
      std::string text = p.is_string() ? p.get<std::string>() : p.dump(-1, ' ', false, json::error_handler_t::replace);
      sqlite3_bind_text(s, n, text.c_str(), static_cast<int>(text.size()), SQLITE_TRANSIENT);
    }
  }
  std::vector<json> rows;
  int rc;
  while ((rc = sqlite3_step(s)) == SQLITE_ROW) {
    json row = json::object();
    for (int c = 0; c < sqlite3_column_count(s); ++c) {
      const char* name = sqlite3_column_name(s, c);
      switch (sqlite3_column_type(s, c)) {
        case SQLITE_INTEGER: row[name] = static_cast<int64_t>(sqlite3_column_int64(s, c)); break;
        case SQLITE_FLOAT: row[name] = sqlite3_column_double(s, c); break;
        case SQLITE_NULL: row[name] = nullptr; break;
        default: row[name] = std::string(reinterpret_cast<const char*>(sqlite3_column_text(s, c)), static_cast<size_t>(sqlite3_column_bytes(s, c)));
      }
    }
    rows.push_back(std::move(row));
  }
  if (rc != SQLITE_DONE) throw fail();
  return rows;
}
void Storage::transaction(const std::function<void()>& work) {
  query("BEGIN IMMEDIATE");
  try {
    work();
    query("COMMIT");
  } catch (...) {
    sqlite3_exec(db_, "ROLLBACK", nullptr, nullptr, nullptr);
    throw;
  }
}
int Storage::schema_version() { return query("PRAGMA user_version")[0]["user_version"].get<int>(); }
void Storage::migrate() {
  const int latest = static_cast<int>(std::size(kMigrations));
  int version = schema_version();
  if (version > latest)
    throw Error("STORAGE_TOO_NEW", "This database was written by a newer YantraStack (schema " + std::to_string(version) + ").");
  for (; version < latest; ++version)
    transaction([&] {
      char* message = nullptr;
      if (sqlite3_exec(db_, kMigrations[version], nullptr, nullptr, &message) != SQLITE_OK) {
        std::string why = message ? message : "unknown error";
        sqlite3_free(message);
        throw Error("STORAGE_UNAVAILABLE", "Migration failed: " + why);
      }
      query("PRAGMA user_version=" + std::to_string(version + 1));
    });
}
}  // namespace yantra
