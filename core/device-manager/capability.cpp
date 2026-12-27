#include "capability.hpp"

#include <algorithm>
#include <array>
#include <cmath>

namespace yantra {
namespace {
constexpr std::array kTypes = {"number", "integer", "boolean", "string", "vector3", "numbers"};
bool numeric(const std::string& t) { return t == "number" || t == "integer" || t == "vector3" || t == "numbers"; }

std::string show(double v) { return v == std::floor(v) && std::abs(v) < 1e15 ? std::to_string(static_cast<int64_t>(v)) : json(v).dump(); }
std::string shown_unit(const json& spec) {  // "1" stands for a plain number, and nobody says "200 1"
  const std::string unit = spec.value("unit", "1");
  return unit == "1" ? "" : " " + unit;
}
void check_range(const json& spec, double v, size_t index, bool many, const std::string& name, std::vector<Issue>& out) {
  auto limit = [&](const char* key) -> const json* {
    auto it = spec.find(key);
    if (it == spec.end()) return nullptr;
    return it->is_array() ? (index < it->size() ? &(*it)[index] : nullptr) : &*it;
  };
  std::string at = many ? name + "[" + std::to_string(index) + "]" : name;
  std::string unit = shown_unit(spec);
  if (!std::isfinite(v)) return out.push_back({"TYPE_MISMATCH", at, at + " must be a finite number."});
  if (auto* lo = limit("min"); lo && v < lo->get<double>())
    out.push_back({"OUT_OF_RANGE", at, at + " is " + show(v) + unit + ", below the minimum of " + show(lo->get<double>()) + unit + "."});
  if (auto* hi = limit("max"); hi && v > hi->get<double>())
    out.push_back({"OUT_OF_RANGE", at, at + " is " + show(v) + unit + ", above the maximum of " + show(hi->get<double>()) + unit + "."});
}
}  // namespace

std::vector<std::string> check_capability(const json& c) {
  std::vector<std::string> bad;
  if (!c.is_object() || !c.contains("name") || !c["name"].is_string()) return {"A capability needs a name."};
  const std::string name = c["name"];
  if (std::count(name.begin(), name.end(), '.') < 1) bad.push_back(name + ": names look like group.action.");
  if (!c.contains("physical_motion") || !c["physical_motion"].is_boolean()) bad.push_back(name + ": physical_motion must be true or false.");
  if (c.value("physical_motion", false) && (!c.contains("exclusive") || c["exclusive"].empty()))
    bad.push_back(name + ": a capability that moves hardware must name the resource it needs exclusively.");
  auto check_params = [&](const json& params) {
    for (auto& [param, spec] : params.items()) {
      std::string type = spec.is_object() ? spec.value("type", "") : "";
      if (std::find(kTypes.begin(), kTypes.end(), type) == kTypes.end()) bad.push_back(name + "." + param + ": unknown type.");
      else if (numeric(type) && !spec.contains("unit")) bad.push_back(name + "." + param + ": numbers need a unit (use \"1\" for plain numbers).");
    }
  };
  const json params = c.value("params", json::object());  // named: items() must not outlive it
  check_params(params);
  if (c.contains("steering")) {
    const json steering = c["steering"].is_object() ? c["steering"] : json::object(), set_points = steering.value("params", json::object());
    const int64_t life = steering.contains("timeout_ms") && steering["timeout_ms"].is_number_integer() ? steering["timeout_ms"].get<int64_t>() : 0;
    if (set_points.empty()) bad.push_back(name + ": steering must name the parameters that can be updated.");
    if (life < 20 || life > 2000) bad.push_back(name + ": steering.timeout_ms must be 20 to 2000. The device stops when no update has come for that long.");
    check_params(set_points);
  }
  return bad;
}

std::vector<Issue> check_arguments(const json& capability, const json& args) {
  std::vector<Issue> out;
  if (!args.is_object()) return {{"TYPE_MISMATCH", "", "Arguments must be an object."}};
  const json params = capability.value("params", json::object());
  for (auto& [name, value] : args.items())
    if (!params.contains(name)) out.push_back({"UNKNOWN_PARAM", name, name + " is not a parameter of " + capability["name"].get<std::string>() + "."});
  for (auto& [name, spec] : params.items()) {
    if (!args.contains(name)) {
      if (spec.value("required", false)) out.push_back({"MISSING_PARAM", name, name + " is required."});
      continue;
    }
    const std::string type = spec["type"];
    const std::string unit = spec.value("unit", "");
    const json& given = args[name];
    const json* value = &given;
    if (numeric(type) && unit != "1") {
      // Physical quantities always travel with their unit, and positions with their frame.
      if (!given.is_object() || !given.contains("value") || !given.contains("unit")) {
        out.push_back({"UNIT_REQUIRED", name, name + " needs a value and a unit, for example {\"value\": ..., \"unit\": \"" + unit + "\"}."});
        continue;
      }
      if (given["unit"] != unit) {
        out.push_back({"UNIT_MISMATCH", name, name + " must be in " + unit + ", but was given in " + given["unit"].dump() + ". Convert it before sending."});
        continue;
      }
      if (spec.contains("frame") && (!given.contains("frame") || given["frame"] != spec["frame"])) {
        out.push_back({"FRAME_MISMATCH", name, name + " must be in the " + spec["frame"].get<std::string>() + " frame, but was given in " +
                                                    (given.contains("frame") ? given["frame"].dump() : "no frame") + "."});
        continue;
      }
      value = &given["value"];
    }
    bool ok = type == "number"    ? value->is_number()
              : type == "integer" ? value->is_number_integer()
              : type == "boolean" ? value->is_boolean()
              : type == "string"  ? value->is_string()
              : type == "vector3" ? value->is_array() && value->size() == 3
                                  : value->is_array();
    if (ok && value->is_array())
      ok = std::all_of(value->begin(), value->end(), [](const json& v) { return v.is_number(); });
    if (!ok) {
      out.push_back({"TYPE_MISMATCH", name, name + " must be of type " + type + "."});
      continue;
    }
    if (type == "numbers" && spec.contains("length") && value->size() != spec["length"].get<size_t>())
      out.push_back({"TYPE_MISMATCH", name, name + " needs " + spec["length"].dump() + " numbers."});
    if (type == "string") {
      if (value->get_ref<const std::string&>().size() > 512) out.push_back({"OUT_OF_RANGE", name, name + " is too long."});
      if (spec.contains("enum") && std::find(spec["enum"].begin(), spec["enum"].end(), *value) == spec["enum"].end())
        out.push_back({"NOT_ALLOWED", name, name + " must be one of " + spec["enum"].dump() + "."});
    } else if (value->is_array()) {
      for (size_t i = 0; i < value->size(); ++i) check_range(spec, (*value)[i].get<double>(), i, true, name, out);
    } else if (value->is_number()) {
      check_range(spec, value->get<double>(), 0, false, name, out);
    }
  }
  for (auto& group : capability.value("one_of", json::array())) {
    auto present = std::count_if(group.begin(), group.end(), [&](const json& n) { return args.contains(n.get<std::string>()); });
    if (present != 1) out.push_back({"CHOOSE_ONE", "", "Give exactly one of " + group.dump() + "."});
  }
  return out;
}

json issues_to_json(const std::vector<Issue>& issues) {
  json out = json::array();
  for (auto& i : issues) out.push_back({{"code", i.code}, {"field", i.field}, {"message", i.message}});
  return out;
}
std::vector<std::string> exclusive_resources(const std::string& device, const json& capability) {
  std::vector<std::string> out;
  for (auto& r : capability.value("exclusive", json::array())) out.push_back(device + "/" + r.get<std::string>());
  return out;
}
}  // namespace yantra
