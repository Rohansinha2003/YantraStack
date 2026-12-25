// Arduino Uno R3, bare board only. Communicates over USB serial and blinks
// LED_BUILTIN (D13 on Uno). Keep D13 and all external circuitry disconnected.
#include <Arduino.h>
#include <string.h>

static char line[32];
static unsigned int used = 0;
static bool discard = false;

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
