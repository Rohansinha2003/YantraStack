// Yantra Micro Protocol 1, device side. Fixed memory, no blocking calls, no dynamic allocation.
//
//   host   -> board   >7 READ temp*5F21
//   board  -> host    <7 OK temp 355 adc*9A01
//   board  -> host    !HB 12000*77C3            (sent by itself)
//
// The number links a reply to its request. The CRC-16 covers everything before '*'. A line that
// is too long, damaged or unknown is refused and counted. There is deliberately no command that
// drives an output pin other than the board's own LED.
#pragma once
#include <stdint.h>

#define YMP_FIRMWARE "0.3.0"
#define YMP_LINE 72  // longest line in either direction, including the line ending

namespace ymp {
struct Stats { uint16_t received, damaged, overflowed, refused; };
void begin();
void poll();  // call from the main loop, as often as possible
bool linked();
const Stats& stats();
uint16_t crc16(const char* data, uint8_t length);
}  // namespace ymp

// Each board provides these. None of them may block for more than a few milliseconds, except
// hal_sample, which may take up to 30 ms.
uint32_t hal_millis();
int hal_read();  // next received byte, or -1
void hal_write(const char* data, uint8_t length);
void hal_led(bool on);
void hal_watchdog_feed();
const char* hal_board();
const char* hal_channels();  // comma separated, for example "temp,vcc"
bool hal_sample(const char* channel, int32_t* value, const char** unit);
int8_t hal_digital(uint8_t pin);  // 0 or 1, or -1 when the pin is not offered
uint32_t hal_free_memory();
const char* hal_reset_reason();
void hal_uid(char* out, uint8_t size);     // "none" when the board has not been given one
bool hal_store_uid(const char* uid);       // false when the ID is fixed in hardware
