#pragma once
// Small host-only substitute for the Arduino functions and ATmega328P ADC registers used in this example.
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

#define __AVR_ATmega328P__ 1
#define _BV(bit) (1 << (bit))
constexpr int REFS1 = 7, REFS0 = 6, MUX3 = 3, ADSC = 6;
static int ADMUX = 0, ADC = 0, conversions = 0;
// Conversions finish at once. The first is garbage, so the sketch must discard it.
struct FakeAdcControl {
    void operator|=(int bits) {
        assert(bits == _BV(ADSC));
        assert(ADMUX == (_BV(REFS1) | _BV(REFS0) | _BV(MUX3)));
        assert(elapsed > 0);
        ADC = conversions++ == 0 ? 1023 : 355;
    }
    operator int() const { return 0; }
};
static FakeAdcControl ADCSRA;

struct FakeSerial {
    std::string buffer;
    void begin(int baud) { assert(baud == 9600); }
    int available() const { return int(buffer.size()); }
    int read() { auto c = buffer.front(); buffer.erase(0, 1); return c; }
    void println(const char* text) {
        if (std::string(text) == "YS1 DONE") {
            assert(pulses == 3 && state == LOW && elapsed == 900);
        } else if (std::string(text).rfind("YS1 TEMP ", 0) == 0) {
            assert(pulses == 0 && state == LOW && conversions > 1);
        } else {
            assert(conversions == 0 && pulses == 0 && state == LOW && elapsed == 0);
        }
        pulses = elapsed = conversions = 0;
        std::cout << text << "\r\n" << std::flush;
    }
};
static FakeSerial Serial;
