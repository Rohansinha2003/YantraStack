// Who may do what. A grant is "area.action", optionally narrowed with ":target", for example
// "tasks.run:arm.*@sim-*" (these capabilities, on these devices).
#pragma once
#include <map>
#include <vector>

#include "../runtime/base.hpp"

namespace yantra {
struct Principal {
  std::string name;  // "admin", "app:pick-and-place", "user:asha"
  std::string role;
  std::vector<std::string> grants;

  bool allows(const std::string& action, const std::string& target = "") const {
    for (auto& g : grants) {
      auto colon = g.find(':');
      if (!glob_match(g.substr(0, colon), action)) continue;
      if (colon == std::string::npos) return true;
      std::string pattern = g.substr(colon + 1);
      if (target.find('@') != std::string::npos && pattern.find('@') == std::string::npos) pattern += "@*";
      if (!target.empty() && glob_match(pattern, target)) return true;
    }
    return false;
  }
  void require(const std::string& action, const std::string& target = "") const {
    if (allows(action, target)) return;
    throw Error("PERMISSION_DENIED", name + " may not use " + action + (target.empty() ? "" : " on " + target) + ".",
                {{"permission", action}, {"target", target}});
  }
};
inline const std::map<std::string, std::vector<std::string>>& role_grants() {
  static const std::map<std::string, std::vector<std::string>> roles = {
      {"admin", {"*"}},
      {"operator", {"*.read", "devices.control", "devices.arm", "tasks.run", "tasks.cancel", "apps.control", "resources.lease"}},
      {"viewer", {"*.read"}},
  };
  return roles;
}
inline Principal principal_for_role(const std::string& name, const std::string& role) {
  auto it = role_grants().find(role);
  if (it == role_grants().end()) throw Error("INVALID_ROLE", "There is no role called " + role + ".");
  return {name, role, it->second};
}
}  // namespace yantra
