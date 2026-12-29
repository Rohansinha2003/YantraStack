// Newline-delimited messages over non-blocking descriptors, with bounded buffers on both sides,
// and a JSON-RPC 2.0 caller on top of it.
#pragma once
#include <memory>
#include <optional>
#include <string_view>

#include "loop.hpp"

namespace yantra {
class LineChannel : public std::enable_shared_from_this<LineChannel> {
 public:
  static constexpr size_t kMaxLine = 8u << 20, kMaxPending = 32u << 20;
  static std::shared_ptr<LineChannel> open(Loop& loop, int in, int out);
  ~LineChannel();
  void send(const std::string& line);
  void close(const std::string& reason);
  bool closed() const { return in_ < 0; }
  size_t pending() const { return outbox_.size() - sent_; }
  /// Bytes in use for it, including what has already been written.
  size_t held() const { return outbox_.capacity(); }
  std::function<void(std::string_view)> on_line;
  std::function<void(const std::string& reason)> on_close;

 private:
  LineChannel(Loop& loop, int in, int out) : loop_(loop), in_(in), out_(out) {}
  void readable();
  void writable();
  void update();
  Loop& loop_;
  int in_, out_;
  std::string inbox_, outbox_;
  size_t sent_ = 0;
};

/// Client side of JSON-RPC, used to talk to driver processes.
class RpcPeer {
 public:
  using Reply = std::function<void(const json& result, const Error* error)>;
  RpcPeer(Loop& loop, std::shared_ptr<LineChannel> channel);
  ~RpcPeer();
  void call(const std::string& method, json params, milliseconds timeout, Reply reply);
  /// For values that are soon replaced by newer ones. A peer that does not keep up misses some.
  void notify(const std::string& method, const json& params);
  void close(const std::string& reason) { channel_->close(reason); }
  std::function<void(const std::string& method, const json& params)> on_notify;
  std::function<void(const std::string& reason)> on_close;

 private:
  struct Pending { Reply reply; uint64_t timer; };
  void receive(std::string_view line);
  void fail_all(const Error& error);
  Loop& loop_;
  std::shared_ptr<LineChannel> channel_;
  std::map<int64_t, Pending> pending_;
  int64_t next_id_ = 1;
  std::shared_ptr<bool> alive_ = std::make_shared<bool>(true);
};
}  // namespace yantra
