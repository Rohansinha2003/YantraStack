// Shared vocabulary: JSON alias, structured errors, clocks and IDs.
#pragma once
#include <chrono>
#include <cstdint>
#include <stdexcept>
#include <string>

#include "nlohmann.hpp"

namespace yantra {
using json = nlohmann::json;
using std::chrono::milliseconds;

inline constexpr const char* kVersion = "0.3.0";
inline constexpr int kDriverProtocol = 1;

/// Every failure that crosses a module boundary carries a stable code that clients can match on.
struct Error : std::runtime_error {
  std::string code;
  json details;
  Error(std::string c, const std::string& message, json d = json::object())
      : std::runtime_error(message), code(std::move(c)), details(std::move(d)) {}
  json to_json() const { return {{"code", code}, {"message", what()}, {"details", details}}; }
};

int64_t now_ms();                               // wall clock, milliseconds since 1970
std::string iso_time(int64_t ms);               // 2026-01-31T12:00:00.000Z
std::string make_id(const std::string& prefix);  // time-ordered, e.g. tsk_01J...
std::string random_token();                     // 256 bits, hex
bool glob_match(const std::string& pattern, const std::string& text);  // supports '*'
}  // namespace yantra
