// Prints every sensor of a device once a second. Also works as an installed application (runtime: native).
#include <yantra/yantra.hpp>

int main(int argc, char** argv) try {
  yantra::App app;
  const int readings = app.args().value("readings", argc > 2 ? std::atoi(argv[2]) : 0);  // 0: until it is stopped
  auto robot = argc > 1 ? yantra::Robot::connect(argv[1]) : app.robot();
  for (int i = 0; readings == 0 || i < readings; ++i) {
    const auto state = robot.read({"sensors"});  // keep it: a loop over a part of a temporary would read freed memory
    for (const auto& [name, s] : state.at("sensors").items())
      app.log(name + ": " + s.at("value").dump() + " " + s.value("unit", "") + " (" + s.value("quality", "") + ")");
    if (i + 1 != readings && !app.sleep(std::chrono::seconds(1))) break;
  }
} catch (const yantra::Error& e) {
  std::fprintf(stderr, "Error: %s [%s]\n", e.what(), e.code.c_str());
  return 1;
}
