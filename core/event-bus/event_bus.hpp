// In-process publish/subscribe. Topics are dotted names; subscriptions may use '*'.
#pragma once
#include <deque>
#include <functional>
#include <map>

#include "../runtime/base.hpp"

namespace yantra {
struct Event {
  int64_t id = 0, at = 0;
  std::string topic, severity, source;
  json data;
  json to_json() const {
    return {{"id", id}, {"at", at}, {"topic", topic}, {"severity", severity}, {"source", source}, {"data", data}};
  }
};
class EventBus {
 public:
  using Handler = std::function<void(const Event&)>;
  uint64_t subscribe(std::string pattern, Handler handler) {
    handlers_[++last_] = {std::move(pattern), std::move(handler)};
    return last_;
  }
  void unsubscribe(uint64_t id) { handlers_.erase(id); }
  void publish(const std::string& topic, const std::string& severity, const std::string& source, json data) {
    Event e{++events_, now_ms(), topic, severity, source, std::move(data)};
    // Iterate over IDs so a handler may add or remove subscriptions.
    std::vector<uint64_t> ids;
    for (auto& [id, h] : handlers_)
      if (glob_match(h.first, topic)) ids.push_back(id);
    for (uint64_t id : ids)
      if (auto it = handlers_.find(id); it != handlers_.end()) {
        auto fn = it->second.second;
        fn(e);
      }
  }
  void continue_from(int64_t last_event_id) { events_ = std::max(events_, last_event_id); }

 private:
  std::map<uint64_t, std::pair<std::string, Handler>> handlers_;
  uint64_t last_ = 0;
  int64_t events_ = 0;
};
}  // namespace yantra
