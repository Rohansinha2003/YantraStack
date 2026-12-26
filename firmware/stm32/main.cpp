// Yantra Micro for the ST Nucleo F401RE, using the serial port of its built-in ST-LINK.
#if defined(ARDUINO_ARCH_STM32)
#include <Arduino.h>
#include <IWatchdog.h>

#include "stm32yyxx_ll_adc.h"
#include "ymp.h"

extern "C" char* sbrk(int);

namespace {
const char* reset_reason = "power";

const char* read_reset_reason() {
  const char* why = "external";
  if (__HAL_RCC_GET_FLAG(RCC_FLAG_IWDGRST) || __HAL_RCC_GET_FLAG(RCC_FLAG_WWDGRST)) why = "watchdog";
  else if (__HAL_RCC_GET_FLAG(RCC_FLAG_PORRST)) why = "power";
  else if (__HAL_RCC_GET_FLAG(RCC_FLAG_BORRST)) why = "brownout";
  else if (__HAL_RCC_GET_FLAG(RCC_FLAG_SFTRST)) why = "software";
  __HAL_RCC_CLEAR_RESET_FLAGS();
  return why;
}
/// The supply in millivolts, from the internal reference and its factory calibration.
int32_t supply() { return __LL_ADC_CALC_VREFANALOG_VOLTAGE(analogRead(AVREF), LL_ADC_RESOLUTION_12B); }
}  // namespace

uint32_t hal_millis() { return millis(); }
int hal_read() { return Serial.read(); }
void hal_write(const char* data, uint8_t length) { Serial.write(reinterpret_cast<const uint8_t*>(data), length); }
void hal_led(bool on) { digitalWrite(LED_BUILTIN, on ? HIGH : LOW); }
void hal_watchdog_feed() { IWatchdog.reload(); }
const char* hal_board() { return "stm32f401"; }
const char* hal_channels() { return "temp,vcc"; }
bool hal_sample(const char* channel, int32_t* value, const char** unit) {
  if (!strcmp(channel, "vcc")) {
    *value = supply();
    *unit = "mV";
    return true;
  }
  if (!strcmp(channel, "temp")) {  // two calibration points are stored in the chip
    *value = __LL_ADC_CALC_TEMPERATURE(supply(), analogRead(ATEMP), LL_ADC_RESOLUTION_12B) * 1000;
    *unit = "mdegC";
    return true;
  }
  return false;
}
int8_t hal_digital(uint8_t pin) {  // numbered as on the Arduino header; 0 and 1 are the serial link, 13 is the LED
  if (pin < 2 || pin > 12) return -1;
  pinMode(pin, INPUT_PULLUP);
  return digitalRead(pin) == HIGH;
}
uint32_t hal_free_memory() {
  extern char _end;  // end of the static data
  char* top = reinterpret_cast<char*>(__get_MSP());
  char* heap = sbrk(0);
  return static_cast<uint32_t>(top - (heap > &_end ? heap : &_end));
}
const char* hal_reset_reason() { return reset_reason; }
void hal_uid(char* out, uint8_t size) {  // the 96-bit factory number, folded to 64 bits
  snprintf(out, size, "%08lx%08lx", static_cast<unsigned long>(HAL_GetUIDw0() ^ HAL_GetUIDw2()), static_cast<unsigned long>(HAL_GetUIDw1()));
}
bool hal_store_uid(const char*) { return false; }  // fixed in hardware

void setup() {
  reset_reason = read_reset_reason();
  pinMode(LED_BUILTIN, OUTPUT);
  analogReadResolution(12);
  Serial.begin(115200);
  ymp::begin();
  IWatchdog.begin(2000000);  // microseconds: restart if the loop stops for two seconds
}
void loop() { ymp::poll(); }
#endif
