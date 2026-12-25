// Arduino Uno R3, bare board only. Communicates over USB serial, blinks
// LED_BUILTIN (D13 on Uno) and reads the chip's internal temperature sensor.
// Keep D13, AREF and all external circuitry disconnected.
#include <Arduino.h>
#include <stdio.h>
#include <string.h>

#if !defined(__AVR_ATmega328P__)
#error "This sketch reads the ATmega328P temperature sensor. Select Arduino Uno (R3)."
#endif

static char line[32];
static unsigned int used = 0;
static bool discard = false;

// The Arduino core has already enabled the ADC at 125 kHz.
static unsigned int convert() {
  ADCSRA |= _BV(ADSC);
  while (ADCSRA & _BV(ADSC)) {}
  return ADC;
}

// Average of 16 raw 10-bit samples. The host converts to degrees.
static unsigned int readTemperatureRaw() {
  ADMUX = _BV(REFS1) | _BV(REFS0) | _BV(MUX3);  // 1.1 V reference, channel 8
  delay(20);  // Let the reference settle.
  convert();  // The first sample after switching reference is unreliable.
  unsigned int sum = 0;
  for (int i = 0; i < 16; ++i) sum += convert();
  return (sum + 8) / 16;
}

static void dispatch() {
  if (strcmp(line, "YS1 HELLO") == 0) {
    Serial.println("YS1 READY LED");
  } else if (strcmp(line, "YS1 IDENTIFY") == 0) {
    for (int i = 0; i < 3; ++i) {
      digitalWrite(LED_BUILTIN, HIGH);
      delay(150);
      digitalWrite(LED_BUILTIN, LOW);
      delay(150);
    }
    Serial.println("YS1 DONE");
  } else if (strcmp(line, "YS1 TEMP") == 0) {
    char out[16];
    snprintf(out, sizeof(out), "YS1 TEMP %u", readTemperatureRaw());
    Serial.println(out);
  } else {
    Serial.println("YS1 ERROR");
  }
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, LOW);
  Serial.begin(9600);
}

void loop() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c == '\n') {
      line[used] = 0;
      if (!discard) dispatch();
      else Serial.println("YS1 ERROR");
      used = 0;
      discard = false;
    } else if (c < 32 || c > 126 || used >= sizeof(line) - 1) {
      discard = true;
    } else if (!discard) {
      line[used++] = (char)c;
    }
  }
}
