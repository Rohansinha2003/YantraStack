#include "../../firmware/YantraIdentify/YantraIdentify.ino"
int main() {
    setup();
    char c;
    while (std::cin.get(c)) {
        Serial.buffer.push_back(c);
        loop();
    }
}
