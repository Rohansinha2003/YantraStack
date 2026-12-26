#include "ymp.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef __AVR__
#include <avr/pgmspace.h>  // keep text in flash: the Uno has 2 KB of RAM
#else
#define PSTR(s) (s)
#define snprintf_P snprintf
#define strcmp_P strcmp
#endif

namespace ymp {
namespace {
char line[YMP_LINE];
uint8_t used;
bool overflow;
Stats counters;
uint32_t heartbeat_ms, last_heartbeat, link_ms, last_heard;
bool link_up;
uint8_t blink;  // remaining half-periods of the identify pattern
uint32_t blink_at;
const uint16_t kBlinkMs = 150;

void send(char* text, int length) {
  if (length < 0) return;
  if (length > YMP_LINE - 7) length = YMP_LINE - 7;
  int n = snprintf_P(text + length, 7, PSTR("*%04X\n"), crc16(text, (uint8_t)length));
  hal_write(text, (uint8_t)(length + n));
}
#define REPLY(format, ...)                                                 \
  do {                                                                     \
    char out_[YMP_LINE];                                                   \
    send(out_, snprintf_P(out_, sizeof out_ - 6, PSTR(format), __VA_ARGS__)); \
  } while (0)

bool parse_u32(const char* text, uint32_t limit, uint32_t* out) {
  if (!text || !*text) return false;
  uint32_t v = 0;
  for (; *text; ++text) {
    if (*text < '0' || *text > '9' || v > (limit - (uint32_t)(*text - '0')) / 10) return false;
    v = v * 10 + (uint32_t)(*text - '0');
  }
  *out = v;
  return true;
}
bool valid_uid(const char* s) {
  uint8_t n = 0;
  for (; s && s[n]; ++n)
    if (!((s[n] >= '0' && s[n] <= '9') || (s[n] >= 'a' && s[n] <= 'z') || s[n] == '-')) return false;
  return n >= 4 && n <= 16;
}

void refuse(unsigned seq, const char* why) {
  counters.refused++;
  REPLY("<%u ERR %s", seq, why);
}

void command(unsigned seq, char* name, char* arg) {
  uint32_t number = 0;
  if (!strcmp_P(name, PSTR("PING"))) {
    REPLY("<%u OK", seq);
  } else if (!strcmp_P(name, PSTR("HELLO"))) {
    char uid[17];
    hal_uid(uid, sizeof uid);
    link_up = true;
    REPLY("<%u OK ymp=1 fw=" YMP_FIRMWARE " board=%s uid=%s", seq, hal_board(), uid);
  } else if (!strcmp_P(name, PSTR("CAPS"))) {
    REPLY("<%u OK led,din,%s", seq, hal_channels());
  } else if (!strcmp_P(name, PSTR("READ"))) {
    int32_t value = 0;
    const char* unit = "";
    if (!arg || !hal_sample(arg, &value, &unit)) return refuse(seq, "UNKNOWN_CHANNEL");
    REPLY("<%u OK %s %ld %s", seq, arg, (long)value, unit);
  } else if (!strcmp_P(name, PSTR("DIN"))) {
    int8_t level = parse_u32(arg, 99, &number) ? hal_digital((uint8_t)number) : -1;
    if (level < 0) return refuse(seq, "PIN_NOT_OFFERED");
    REPLY("<%u OK %u %d", seq, (unsigned)number, level);
  } else if (!strcmp_P(name, PSTR("IDENT"))) {
    if (blink) return refuse(seq, "BUSY");
    blink = 6;
    blink_at = hal_millis();
    REPLY("<%u OK", seq);
  } else if (!strcmp_P(name, PSTR("STOP"))) {
    blink = 0;
    hal_led(false);
    REPLY("<%u OK", seq);
  } else if (!strcmp_P(name, PSTR("STAT"))) {
    REPLY("<%u OK up=%lu free=%lu rx=%u bad=%u rst=%s", seq, (unsigned long)hal_millis(), (unsigned long)hal_free_memory(), counters.received,
          (unsigned)(counters.damaged + counters.overflowed), hal_reset_reason());
  } else if (!strcmp_P(name, PSTR("BEAT"))) {  // heartbeat period in ms, 0 turns it off
    if (!parse_u32(arg, 60000, &number) || (number && number < 100)) return refuse(seq, "BAD_ARGUMENT");
    heartbeat_ms = number;
    last_heartbeat = hal_millis();
    REPLY("<%u OK", seq);
  } else if (!strcmp_P(name, PSTR("LINK"))) {  // go idle when the host is silent this long, 0 turns it off
    if (!parse_u32(arg, 600000, &number) || (number && number < 200)) return refuse(seq, "BAD_ARGUMENT");
    link_ms = number;
    REPLY("<%u OK", seq);
  } else if (!strcmp_P(name, PSTR("SETID"))) {
    if (!valid_uid(arg) || !hal_store_uid(arg)) return refuse(seq, "ID_NOT_STORED");
    REPLY("<%u OK", seq);
  } else {
    refuse(seq, "UNKNOWN_COMMAND");
  }
}

void receive() {
  char* star = strrchr(line, '*');
  if (line[0] != '>' || !star || strlen(star) != 5) {
    counters.damaged++;
    return;
  }
  char* end = nullptr;
  uint16_t given = (uint16_t)strtoul(star + 1, &end, 16);
  if (*end || given != crc16(line, (uint8_t)(star - line))) {
    counters.damaged++;
    REPLY("!BAD %u", counters.damaged);
    return;
  }
  *star = 0;
  char* name = strchr(line, ' ');
  uint32_t seq = 0;
  if (!name) {
    counters.damaged++;
    return;
  }
  *name++ = 0;
  if (!parse_u32(line + 1, 65535, &seq)) {
    counters.damaged++;
    return;
  }
  char* arg = strchr(name, ' ');
  if (arg) *arg++ = 0;
  counters.received++;
  last_heard = hal_millis();
  command((unsigned)seq, name, arg);
}
}  // namespace

uint16_t crc16(const char* data, uint8_t length) {  // CRC-16/CCITT-FALSE
  uint16_t crc = 0xFFFF;
  while (length--) {
    crc ^= (uint16_t)((uint8_t)*data++) << 8;
    for (uint8_t i = 0; i < 8; ++i) crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
  }
  return crc;
}
bool linked() { return link_up; }
const Stats& stats() { return counters; }

void begin() {
  used = 0;
  overflow = link_up = false;
  heartbeat_ms = link_ms = 0;
  blink = 0;
  counters = Stats();
  hal_led(false);
}

void poll() {
  hal_watchdog_feed();
  for (uint8_t budget = 64; budget; --budget) {  // bounded, so a flood cannot starve the rest
    int c = hal_read();
    if (c < 0) break;
    if (c == '\n') {
      line[used] = 0;
      if (overflow) counters.overflowed++;
      else if (used) receive();
      used = 0;
      overflow = false;
    } else if (c == '\r') {
      continue;
    } else if (c < 32 || c > 126 || used >= sizeof line - 1) {
      overflow = true;
    } else if (!overflow) {
      line[used++] = (char)c;
    }
  }
  uint32_t now = hal_millis();
  if (blink && (int32_t)(now - blink_at) >= 0) {
    hal_led(blink % 2 == 0);
    blink_at += kBlinkMs;
    if (--blink == 0) REPLY("!DONE %s", "ident");
  }
  if (link_up && link_ms && now - last_heard > link_ms) {  // the host went away: stop everything
    link_up = false;
    heartbeat_ms = 0;
    blink = 0;
    hal_led(false);
    REPLY("!IDLE %lu", (unsigned long)link_ms);
  }
  if (heartbeat_ms && now - last_heartbeat >= heartbeat_ms) {
    last_heartbeat += heartbeat_ms;
    REPLY("!HB %lu", (unsigned long)now);
  }
}
}  // namespace ymp
