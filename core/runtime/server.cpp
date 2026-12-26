#include "server.hpp"

#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <cstring>

#include "../logging/log.hpp"

namespace yantra {
void Server::Session::notify(const std::string& method, const json& params, bool droppable) {
  if (droppable && channel->pending() > (1u << 20)) return;  // a slow reader misses telemetry, not events
  channel->send(json{{"jsonrpc", "2.0"}, {"method", method}, {"params", params}}.dump(-1, ' ', false, json::error_handler_t::replace));
}

Server::Server(Loop& loop, std::string path, Authenticate authenticate) : loop_(loop), path_(std::move(path)), authenticate_(std::move(authenticate)) {
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  if (path_.size() >= sizeof address.sun_path) throw Error("PATH_TOO_LONG", "The socket path is too long for this system: " + path_);
  std::memcpy(address.sun_path, path_.c_str(), path_.size() + 1);
  ::unlink(path_.c_str());
  fd_ = ::socket(AF_UNIX, SOCK_STREAM, 0);
  mode_t before = ::umask(0177);
  bool ok = fd_ >= 0 && ::bind(fd_, reinterpret_cast<sockaddr*>(&address), sizeof address) == 0 && ::listen(fd_, 32) == 0;
  ::umask(before);
  if (!ok) throw Error("SYSTEM", "Cannot listen on " + path_ + ": " + std::strerror(errno));
  if (struct stat file{}; ::stat(path_.c_str(), &file) == 0) file_ = file.st_ino;
  ::fcntl(fd_, F_SETFL, O_NONBLOCK);
  ::fcntl(fd_, F_SETFD, FD_CLOEXEC);
  loop_.watch(fd_, POLLIN, [this](short) { accept(); });
}
Server::~Server() {
  loop_.unwatch(fd_);
  ::close(fd_);
  if (struct stat file{}; ::stat(path_.c_str(), &file) == 0 && file.st_ino == file_) ::unlink(path_.c_str());
  auto sessions = std::exchange(sessions_, {});
  for (auto& [id, s] : sessions) {
    s.channel->on_close = nullptr;
    for (auto& fn : s.cleanup) fn();
    for (auto& [n, fn] : s.streams) fn();
  }
}
void Server::method(const std::string& name, const std::string& permission, Handler handler) { methods_[name] = {permission, std::move(handler)}; }
void Server::simple(const std::string& name, const std::string& permission, std::function<json(Call&)> fn) {
  method(name, permission, [fn = std::move(fn)](Call& call, Respond respond) { respond(fn(call), nullptr); });
}
json Server::methods() const {
  json out = json::array();
  for (auto& [name, m] : methods_) out.push_back({{"method", name}, {"permission", m.first}});
  return out;
}

void Server::accept() {
  int fd = ::accept(fd_, nullptr, nullptr);
  if (fd < 0) return;
  if (sessions_.size() >= 128) {
    ::close(fd);
    return;
  }
  uint64_t id = next_++;
  Session& s = sessions_[id];
  s.id = id;
  s.channel = LineChannel::open(loop_, fd, fd);
  s.channel->on_line = [this, id](std::string_view line) { receive(id, line); };
  s.channel->on_close = [this, id](const std::string&) {
    auto node = sessions_.extract(id);
    if (node.empty()) return;
    for (auto& [n, fn] : node.mapped().streams) fn();
    for (auto& fn : node.mapped().cleanup) fn();
  };
  loop_.after(milliseconds(10000), [this, id] {
    if (auto it = sessions_.find(id); it != sessions_.end() && !it->second.who) it->second.channel->close("not authenticated");
  });
}

void Server::answer(uint64_t id, const json& request, const json& result, const Error* error) {
  auto it = sessions_.find(id);
  if (it == sessions_.end() || request.is_null()) return;
  json reply{{"jsonrpc", "2.0"}, {"id", request}};
  if (error) reply["error"] = {{"code", -32000}, {"message", error->what()}, {"data", {{"code", error->code}, {"details", error->details}}}};
  else reply["result"] = result;
  it->second.channel->send(reply.dump(-1, ' ', false, json::error_handler_t::replace));
}

void Server::receive(uint64_t id, std::string_view line) {
  json m = json::parse(line, nullptr, false);
  json request;
  auto fail = [&](const Error& e) { answer(id, request.is_null() ? json(0) : request, nullptr, &e); };
  if (!m.is_object() || !m.contains("method") || !m["method"].is_string()) return fail(Error("INVALID_REQUEST", "Expected a JSON-RPC 2.0 request."));
  request = m.value("id", json());
  const std::string name = m["method"];
  json params = m.value("params", json::object());
  if (!params.is_object()) return fail(Error("INVALID_REQUEST", "params must be an object."));
  Session& s = sessions_.at(id);
  try {
    if (name == "session.open") {
      auto who = authenticate_(params.value("token", ""));
      if (!who) throw Error("UNAUTHENTICATED", "The access token is not valid.");
      s.who = who;
      return answer(id, request, {{"name", who->name}, {"role", who->role}, {"version", kVersion}}, nullptr);
    }
    if (!s.who) throw Error("UNAUTHENTICATED", "Open a session first.");
    auto it = methods_.find(name);
    if (it == methods_.end()) throw Error("UNKNOWN_METHOD", "There is no method called " + name + ".");
    Principal who = *s.who;
    if (auto as = params.find("_as"); as != params.end()) {
      if (who.role != "admin") throw Error("PERMISSION_DENIED", "Only an administrator session can act for someone else.");
      who = principal_for_role(as->at("actor"), as->at("role"));
      params.erase("_as");
    }
    if (!it->second.first.empty()) who.require(it->second.first);
    Call call{s, std::move(who), std::move(params)};
    auto handler = it->second.second;
    handler(call, [this, id, request](const json& result, const Error* error) { answer(id, request, result, error); });
  } catch (const Error& e) {
    fail(e);
  } catch (const json::exception& e) {
    fail(Error("INVALID_REQUEST", std::string("The request has a field of the wrong type: ") + e.what()));
  } catch (const std::exception& e) {
    log_error("rpc", "Unexpected error", {{"method", name}, {"what", e.what()}});
    fail(Error("INTERNAL", "Unexpected runtime error."));
  }
}
}  // namespace yantra
