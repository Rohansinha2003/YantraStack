// Yantra Micro for the Arduino Uno R3, Nano (ATmega328P) and Mega 2560.
// A bare board is enough. Nothing here drives a pin other than the built-in LED.
#if defined(__AVR__)
#include <Arduino.h>
#include <EEPROM.h>
#include <avr/wdt.h>

#include "ymp.h"

namespace {
// Optiboot clears MCUSR and passes its value in r2. Save both before the C runtime starts.
uint8_t reset_flags __attribute__((section(".noinit")));
}  // namespace
void save_reset_flags() __attribute__((naked, used, section(".init0")));
void save_reset_flags() { __asm__ __volatile__("sts %0, r2\n" : "=m"(reset_flags) :); }

static uint16_t convert(uint8_t admux) {
  ADMUX = admux;
  delay(10);  // let the reference settle
  ADCSRA |= _BV(ADSC);
  while (ADCSRA & _BV(ADSC)) {}  // the first result after switching is discarded
  uint32_t sum = 0;
  for (uint8_t i = 0; i < 16; ++i) {
    ADCSRA |= _BV(ADSC);
    while (ADCSRA & _BV(ADSC)) {}
    sum += ADC;
  }
  return (uint16_t)((sum + 8) / 16);
}

uint32_t hal_millis() { return millis(); }
int hal_read() { return Serial.read(); }
void hal_write(const char* data, uint8_t length) { Serial.write((const uint8_t*)data, length); }
void hal_led(bool on) { digitalWrite(LED_BUILTIN, on ? HIGH : LOW); }
void hal_watchdog_feed() { wdt_reset(); }
#if defined(__AVR_ATmega2560__)
const char* hal_board() { return "mega2560"; }
const char* hal_channels() { return "vcc"; }  // this chip has no internal temperature sensor
static const uint8_t kBandgap = 0x1E;
#else
const char* hal_board() { return "atmega328p"; }
const char* hal_channels() { return "temp,vcc"; }
static const uint8_t kBandgap = 0x0E;
#endif
bool hal_sample(const char* channel, int32_t* value, const char** unit) {
  *unit = "adc";
#if defined(__AVR_ATmega328P__)
  if (!strcmp_P(channel, PSTR("temp"))) {
    *value = convert(_BV(REFS1) | _BV(REFS0) | _BV(MUX3));  // sensor channel, 1.1 V reference
    return true;
  }
#endif
  if (!strcmp_P(channel, PSTR("vcc"))) {
    *value = convert(_BV(REFS0) | kBandgap);  // the 1.1 V bandgap, measured against AVcc
    return true;
  }
  return false;
}
int8_t hal_digital(uint8_t pin) {
  if (pin < 2 || pin > 12) return -1;  // 0 and 1 carry the serial link, 13 is the LED
  pinMode(pin, INPUT_PULLUP);
  return digitalRead(pin) == HIGH;
}
uint32_t hal_free_memory() {
  extern int __heap_start, *__brkval;
  int top;
  return (uint32_t)((int)&top - (__brkval ? (int)__brkval : (int)&__heap_start));
}
const char* hal_reset_reason() {
  if (reset_flags & _BV(WDRF)) return "watchdog";
  if (reset_flags & _BV(BORF)) return "brownout";
  if (reset_flags & _BV(EXTRF)) return "external";
  return "power";
}
void hal_uid(char* out, uint8_t size) {  // stored in EEPROM as a marker byte followed by text
  uint8_t n = 0;
  if (EEPROM.read(0) == 0xA5)
    for (; n < size - 1; ++n) {
      char c = (char)EEPROM.read(1 + n);
      if (!c) break;
      out[n] = c;
    }
  out[n] = 0;
  if (!n) strcpy_P(out, PSTR("none"));
}
bool hal_store_uid(const char* uid) {
  uint8_t n = 0;
  for (; uid[n]; ++n) EEPROM.update(1 + n, uid[n]);
  EEPROM.update(1 + n, 0);
  EEPROM.update(0, 0xA5);
  return true;
}

void setup() {
  if (MCUSR) reset_flags = MCUSR;
  MCUSR = 0;
  wdt_disable();
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.begin(115200);
  ymp::begin();
  wdt_enable(WDTO_2S);  // the board restarts if the loop ever stops
}
void loop() { ymp::poll(); }
#endif
