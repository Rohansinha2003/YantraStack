#include "base.hpp"

#include <cstdio>
#include <ctime>
#include <random>

namespace yantra {
int64_t now_ms() {
  return std::chrono::duration_cast<milliseconds>(std::chrono::system_clock::now().time_since_epoch()).count();
}

std::string iso_time(int64_t ms) {
  std::time_t s = static_cast<std::time_t>(ms / 1000);
  std::tm tm{};
  gmtime_r(&s, &tm);
  char date[32], out[48];
  std::strftime(date, sizeof date, "%Y-%m-%dT%H:%M:%S", &tm);
  std::snprintf(out, sizeof out, "%s.%03dZ", date, static_cast<int>(ms % 1000));
  return out;
}

namespace {
uint64_t random_u64() {
  static std::random_device device;  // arc4random / getrandom on supported platforms
  return (static_cast<uint64_t>(device()) << 32) | device();
}
}  // namespace

std::string make_id(const std::string& prefix) {
  static constexpr char kAlphabet[] = "0123456789abcdefghjkmnpqrstvwxyz";
  static uint64_t last_ms = 0, sequence = 0;
  uint64_t t = static_cast<uint64_t>(now_ms());
  sequence = t == last_ms ? sequence + 1 : 0;  // keeps IDs made in the same millisecond ordered
  last_ms = t;
  uint64_t tail = ((sequence & 0xffff) << 44) | (random_u64() >> 20);
  std::string id(22, '0');
  for (int i = 9; i >= 0; --i, t >>= 5) id[static_cast<size_t>(i)] = kAlphabet[t & 31];
  for (int i = 21; i >= 10; --i, tail >>= 5) id[static_cast<size_t>(i)] = kAlphabet[tail & 31];
  return prefix + "_" + id;
}

std::string random_token() {
  std::string out;
  char part[17];
  for (int i = 0; i < 4; ++i) {
    std::snprintf(part, sizeof part, "%016llx", static_cast<unsigned long long>(random_u64()));
    out += part;
  }
  return out;
}

bool glob_match(const std::string& pattern, const std::string& text) {
  size_t p = 0, t = 0, star = std::string::npos, mark = 0;
  while (t < text.size()) {
    if (p < pattern.size() && pattern[p] == '*') {
      star = p++;
      mark = t;
    } else if (p < pattern.size() && pattern[p] == text[t]) {
      ++p, ++t;
    } else if (star != std::string::npos) {
      p = star + 1;
      t = ++mark;
    } else {
      return false;
    }
  }
  while (p < pattern.size() && pattern[p] == '*') ++p;
  return p == pattern.size();
}
}  // namespace yantra
