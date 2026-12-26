// JSON-RPC 2.0 server on a Unix socket. Each connection opens a session with a token, and every
// method names the permission it needs.
#pragma once
#include <memory>
#include <optional>

#include "../permissions/permissions.hpp"
#include "channel.hpp"

namespace yantra {
class Server {
 public:
  struct Session {
    uint64_t id = 0;
    std::shared_ptr<LineChannel> channel;
    std::optional<Principal> who;
    std::vector<Loop::Fn> cleanup;
    std::map<int64_t, Loop::Fn> streams;  // event subscriptions and telemetry watches
    int64_t next_stream = 1;
    void notify(const std::string& method, const json& params, bool droppable);
  };
  struct Call {
    Session& session;
    Principal who;  // may be narrower than the session when an administrator acts for someone
    json params;
    template <class T> T need(const char* key) const {
      if (!params.contains(key)) throw Error("INVALID_REQUEST", std::string(key) + " is required.");
      return params.at(key).get<T>();
    }
    template <class T> T get(const char* key, T fallback) const {
      return params.contains(key) && !params[key].is_null() ? params.at(key).get<T>() : fallback;
    }
  };
  using Respond = std::function<void(const json& result, const Error* error)>;
  using Handler = std::function<void(Call& call, Respond respond)>;
  using Authenticate = std::function<std::optional<Principal>(const std::string& token)>;

  Server(Loop& loop, std::string path, Authenticate authenticate);
  ~Server();
  /// An empty permission means any open session may call it.
  void method(const std::string& name, const std::string& permission, Handler handler);
  /// For methods that answer immediately.
  void simple(const std::string& name, const std::string& permission, std::function<json(Call&)> fn);
  json methods() const;

 private:
  void accept();
  void receive(uint64_t id, std::string_view line);
  void answer(uint64_t id, const json& request, const json& result, const Error* error);
  Loop& loop_;
  std::string path_;
  Authenticate authenticate_;
  int fd_ = -1;
  uint64_t file_ = 0;  // which file at path_ is ours
  uint64_t next_ = 1;
  std::map<uint64_t, Session> sessions_;
  std::map<std::string, std::pair<std::string, Handler>> methods_;
};
}  // namespace yantra
