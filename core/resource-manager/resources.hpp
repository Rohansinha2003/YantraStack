// Exclusive ownership of device resources such as "sim-arm-01/motion". A task holds a resource
// while it runs. An application may also lease one to keep others out between its tasks.
#pragma once
#include <map>
#include <optional>
#include <vector>

#include "../runtime/base.hpp"

namespace yantra {
class ResourceManager {
 public:
  struct Conflict { std::string resource, holder, kind; };  // kind: "task" or "lease"
  std::optional<Conflict> leased_by_other(const std::vector<std::string>& resources, const std::string& owner, int64_t now) const {
    for (auto& r : resources)
      if (auto it = leases_.find(r); it != leases_.end() && it->second.expires > now && it->second.owner != owner)
        return Conflict{r, it->second.owner, "lease"};
    return std::nullopt;
  }
  std::optional<Conflict> held(const std::vector<std::string>& resources) const {
    for (auto& r : resources)
      if (auto it = holds_.find(r); it != holds_.end()) return Conflict{r, it->second, "task"};
    return std::nullopt;
  }
  void hold(const std::vector<std::string>& resources, const std::string& task) {
    if (auto c = held(resources)) throw Error("RESOURCE_BUSY", c->resource + " is held by " + c->holder + ".");
    for (auto& r : resources) holds_[r] = task;
  }
  void release(const std::string& task) {
    std::erase_if(holds_, [&](auto& h) { return h.second == task; });
  }
  void lease(const std::string& resource, const std::string& owner, int64_t ttl_ms, int64_t now) {
    if (auto c = leased_by_other({resource}, owner, now))
      throw Error("RESOURCE_LEASED", resource + " is leased by " + c->holder + ".", {{"holder", c->holder}});
    leases_[resource] = {owner, now + ttl_ms};
  }
  bool unlease(const std::string& resource, const std::string& owner) {
    auto it = leases_.find(resource);
    if (it == leases_.end() || it->second.owner != owner) return false;
    leases_.erase(it);
    return true;
  }
  void owner_gone(const std::string& owner) {
    std::erase_if(leases_, [&](auto& l) { return l.second.owner == owner; });
  }
  json to_json(int64_t now) const {
    json out = json::array();
    for (auto& [r, task] : holds_) out.push_back({{"resource", r}, {"kind", "task"}, {"holder", task}});
    for (auto& [r, l] : leases_)
      if (l.expires > now) out.push_back({{"resource", r}, {"kind", "lease"}, {"holder", l.owner}, {"expires_at", l.expires}});
    return out;
  }

 private:
  struct Lease { std::string owner; int64_t expires; };
  std::map<std::string, std::string> holds_;
  std::map<std::string, Lease> leases_;
};
}  // namespace yantra
