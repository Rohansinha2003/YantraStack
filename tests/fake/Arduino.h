#pragma once
// Small host-only substitute for the Arduino functions used in this LED example.
#include <cassert>
#include <iostream>
#include <string>

constexpr int LED_BUILTIN = 13, HIGH = 1, LOW = 0, OUTPUT = 1;
static int pulses = 0, state = LOW, elapsed = 0;
inline void pinMode(int pin, int mode) { assert(pin == LED_BUILTIN && mode == OUTPUT); }
inline void digitalWrite(int pin, int level) {
    assert(pin == LED_BUILTIN);
    if (level == HIGH) { assert(state == LOW); pulses++; }
    state = level;
}
inline void delay(int ms) { elapsed += ms; }

struct FakeSerial {
    std::string buffer;
    void begin(int baud) { assert(baud == 9600); }
    int available() const { return int(buffer.size()); }
    int read() { auto c = buffer.front(); buffer.erase(0, 1); return c; }
    void println(const char* text) {
        if (std::string(text) == "YS1 DONE") {
            assert(pulses == 3 && state == LOW && elapsed == 900);
        } else {
            assert(pulses == 0 && state == LOW && elapsed == 0);
        }
        pulses = elapsed = 0;
        std::cout << text << "\r\n" << std::flush;
    }
};
static FakeSerial Serial;
