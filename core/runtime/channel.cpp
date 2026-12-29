#include "channel.hpp"

#include <fcntl.h>
#include <poll.h>
#include <unistd.h>

#include <cerrno>
#include <cstring>

namespace yantra {
std::shared_ptr<LineChannel> LineChannel::open(Loop& loop, int in, int out) {
  std::shared_ptr<LineChannel> c(new LineChannel(loop, in, out));
  for (int fd : {in, out}) {
    ::fcntl(fd, F_SETFL, ::fcntl(fd, F_GETFL) | O_NONBLOCK);
    ::fcntl(fd, F_SETFD, FD_CLOEXEC);
  }
  std::weak_ptr<LineChannel> weak = c;
  loop.watch(in, POLLIN, [weak, in, out](short r) {
    auto self = weak.lock();
    if (!self) return;
    if (in == out && (r & POLLOUT)) self->writable();
    if (!self->closed() && (r & (POLLIN | POLLHUP | POLLERR))) self->readable();
  });
  if (out != in)
    loop.watch(out, 0, [weak](short) {
      if (auto self = weak.lock()) self->writable();
    });
  return c;
}
LineChannel::~LineChannel() {
  on_close = nullptr;
  close("destroyed");
}

void LineChannel::close(const std::string& reason) {
  if (in_ < 0) return;
  auto keep = weak_from_this().lock();
  loop_.unwatch(in_);
  ::close(in_);
  if (out_ != in_ && out_ >= 0) {
    loop_.unwatch(out_);
    ::close(out_);
  }
  in_ = out_ = -1;
  if (auto fn = std::exchange(on_close, nullptr)) fn(reason);
}

void LineChannel::send(const std::string& line) {
  if (closed()) return;
  if (pending() + line.size() > kMaxPending) return close("peer is not reading");
  if (sent_ > 65536 && sent_ > pending()) outbox_.erase(0, sent_), sent_ = 0;  // a reader who never quite catches up never empties it
  outbox_.append(line).push_back('\n');
  writable();
}
void LineChannel::update() {
  if (closed()) return;
  short want = pending() ? POLLOUT : 0;
  if (in_ == out_) loop_.set_events(in_, static_cast<short>(POLLIN | want));
  else loop_.set_events(out_, want);
}
void LineChannel::writable() {
  while (!closed() && pending()) {
    ssize_t n = ::write(out_, outbox_.data() + sent_, pending());
    if (n > 0) {
      sent_ += static_cast<size_t>(n);
    } else if (n < 0 && errno == EINTR) {
      continue;
    } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
      break;
    } else {
      return close(std::string("write failed: ") + std::strerror(errno));
    }
  }
  if (!pending()) {
    if (outbox_.capacity() > (1u << 20)) outbox_ = {};
    else outbox_.clear();
    sent_ = 0;
  }
  update();
}
void LineChannel::readable() {
  auto keep = shared_from_this();
  char chunk[65536];
  ssize_t n = ::read(in_, chunk, sizeof chunk);
  if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
  if (n <= 0) return close(n == 0 ? "peer closed" : std::string("read failed: ") + std::strerror(errno));
  size_t scan = inbox_.size();
  inbox_.append(chunk, static_cast<size_t>(n));
  size_t start = 0;
  for (size_t at; !closed() && (at = inbox_.find('\n', std::max(scan, start))) != std::string::npos;) {
    std::string_view line(inbox_.data() + start, at - start);
    if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
    start = at + 1;
    if (!line.empty() && on_line) on_line(line);
  }
  if (closed()) return;
  inbox_.erase(0, start);
  if (inbox_.size() > kMaxLine) close("message too long");
}

RpcPeer::RpcPeer(Loop& loop, std::shared_ptr<LineChannel> channel) : loop_(loop), channel_(std::move(channel)) {
  channel_->on_line = [this](std::string_view line) { receive(line); };
  channel_->on_close = [this](const std::string& reason) {
    // The owner hears first, so a crash is reported once and under one code.
    std::weak_ptr<bool> alive = alive_;
    if (on_close) on_close(reason);
    if (!alive.expired()) fail_all(Error("DRIVER_EXITED", "The driver stopped talking to the runtime (" + reason + ")."));
  };
}
RpcPeer::~RpcPeer() {
  for (auto& [id, p] : pending_) loop_.cancel(p.timer);
  channel_->on_line = nullptr;
  channel_->on_close = nullptr;
  channel_->close("closed");
}
void RpcPeer::call(const std::string& method, json params, milliseconds timeout, Reply reply) {
  if (channel_->closed()) {
    Error e("DRIVER_EXITED", "The driver is not running.");
    return reply(nullptr, &e);
  }
  int64_t id = next_id_++;
  uint64_t timer = loop_.after(timeout, [this, id, method, timeout] {
    auto node = pending_.extract(id);
    if (node.empty()) return;
    Error e("DRIVER_TIMEOUT", "The driver did not answer " + method + " within " + std::to_string(timeout.count()) + " ms.");
    node.mapped().reply(nullptr, &e);
  });
  pending_[id] = {std::move(reply), timer};
  channel_->send(json{{"jsonrpc", "2.0"}, {"id", id}, {"method", method}, {"params", std::move(params)}}.dump());
}
void RpcPeer::notify(const std::string& method, const json& params) {
  if (!channel_->closed() && channel_->pending() < 65536) channel_->send(json{{"jsonrpc", "2.0"}, {"method", method}, {"params", params}}.dump());
}
void RpcPeer::receive(std::string_view line) {
  json m = json::parse(line, nullptr, false);
  if (!m.is_object()) return channel_->close("driver sent malformed JSON");
  if (m.contains("method") && m["method"].is_string()) {
    if (on_notify) on_notify(m["method"], m.value("params", json::object()));
    return;
  }
  if (!m.contains("id") || !m["id"].is_number_integer()) return;
  auto node = pending_.extract(m["id"].get<int64_t>());
  if (node.empty()) return;  // answered after its timeout
  loop_.cancel(node.mapped().timer);
  if (m.contains("error") && m["error"].is_object()) {
    const json& e = m["error"];
    const json data = e.value("data", json::object());
    Error error(data.is_object() ? data.value("code", "DRIVER_ERROR") : "DRIVER_ERROR",
                e.value("message", "The driver reported an error."),
                data.is_object() ? data.value("details", json::object()) : json::object());
    node.mapped().reply(nullptr, &error);
  } else {
    node.mapped().reply(m.value("result", json()), nullptr);
  }
}
void RpcPeer::fail_all(const Error& error) {
  auto pending = std::exchange(pending_, {});
  for (auto& [id, p] : pending) {
    loop_.cancel(p.timer);
    p.reply(nullptr, &error);
  }
}
}  // namespace yantra
