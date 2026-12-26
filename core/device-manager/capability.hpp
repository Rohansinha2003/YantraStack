// Capabilities are what a device says it can do. Arguments are checked against the declared
// parameters: units and frames must match exactly. Nothing is converted here.
#pragma once
#include <vector>

#include "../runtime/base.hpp"

namespace yantra {
struct Issue { std::string code, field, message; };
/// Problems in a capability declaration made by a driver. Empty when it is usable.
std::vector<std::string> check_capability(const json& capability);
/// Problems in a command's arguments. Empty when they satisfy the declaration.
std::vector<Issue> check_arguments(const json& capability, const json& args);
json issues_to_json(const std::vector<Issue>& issues);
/// Resource names used by the capability on this device. Empty for capabilities that share.
std::vector<std::string> exclusive_resources(const std::string& device, const json& capability);
}  // namespace yantra
