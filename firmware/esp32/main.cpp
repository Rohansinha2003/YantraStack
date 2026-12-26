// Yantra Micro for the ESP32 (ESP32-DevKitC and compatible boards).
// The protocol runs in its own FreeRTOS task, watched by the task watchdog, so it keeps
// answering even if somebody adds slow work to loop().
#if defined(ESP32)
#include <Arduino.h>
#include <esp_system.h>
#include <esp_task_wdt.h>

#include "ymp.h"

#ifndef LED_BUILTIN
#define LED_BUILTIN 2  // the blue LED of most DevKit boards
#endif

uint32_t hal_millis() { return millis(); }
int hal_read() { return Serial.read(); }
void hal_write(const char* data, uint8_t length) { Serial.write(reinterpret_cast<const uint8_t*>(data), length); }
void hal_led(bool on) { digitalWrite(LED_BUILTIN, on ? HIGH : LOW); }
void hal_watchdog_feed() { esp_task_wdt_reset(); }
const char* hal_board() { return "esp32"; }
const char* hal_channels() { return "temp"; }
bool hal_sample(const char* channel, int32_t* value, const char** unit) {
  if (strcmp(channel, "temp")) return false;
  *value = static_cast<int32_t>(temperatureRead() * 1000);  // inside the chip, not calibrated by the maker
  *unit = "mdegC";
  return true;
}
int8_t hal_digital(uint8_t pin) {
  // Left out: 0, 2, 5, 12 and 15 select the boot mode, 1 and 3 are the serial link, 6 to 11 are the flash.
  switch (pin) {
    case 4: case 13: case 14: case 16: case 17: case 18: case 19: case 21: case 22: case 23: case 25: case 26: case 27: case 32: case 33:
      pinMode(pin, INPUT_PULLUP);
      return digitalRead(pin) == HIGH;
    default:
      return -1;
  }
}
uint32_t hal_free_memory() { return ESP.getFreeHeap(); }
const char* hal_reset_reason() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "watchdog";
    case ESP_RST_PANIC: return "fault";
    case ESP_RST_SW: return "software";
    default: return "external";
  }
}
void hal_uid(char* out, uint8_t size) {  // the factory MAC address
  uint64_t mac = ESP.getEfuseMac();
  snprintf(out, size, "%04x%08x", static_cast<unsigned>((mac >> 32) & 0xFFFF), static_cast<unsigned>(mac));
}
bool hal_store_uid(const char*) { return false; }  // fixed in hardware

static void protocol(void*) {
  esp_task_wdt_add(nullptr);
  ymp::begin();
  for (;;) {
    ymp::poll();
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.begin(115200);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  const esp_task_wdt_config_t config = {.timeout_ms = 2000, .idle_core_mask = 0, .trigger_panic = true};
  if (esp_task_wdt_init(&config) == ESP_ERR_INVALID_STATE) esp_task_wdt_reconfigure(&config);
#else
  esp_task_wdt_init(2, true);  // restart the chip if the protocol stops for two seconds
#endif
  xTaskCreatePinnedToCore(protocol, "yantra", 4096, nullptr, 2, nullptr, 1);
}
void loop() { vTaskDelay(portMAX_DELAY); }
#endif
