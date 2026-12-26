// Moves an object with any arm: pick_and_place sim-scara-01 orange_block shelf_2
#include <cstdio>
#include <yantra/yantra.hpp>

int main(int argc, char** argv) try {
  const auto arg = [&](int i, const char* otherwise) { return std::string(argc > i ? argv[i] : otherwise); };
  auto robot = yantra::Robot::connect(arg(1, "sim-arm-01"));
  auto task = robot.task("arm.pick_and_place", {{"object_id", arg(2, "orange_block")}, {"destination", arg(3, "shelf_2")}});
  const auto plan = task.plan();
  if (!plan.valid) {
    std::printf("%s cannot do this: %s\n", robot.id().c_str(), plan.reason().c_str());
    return 1;
  }
  const auto result = task.run({.simulation = true, .on_progress = [](double p, const std::string& stage) { std::printf("%3.0f %% %s\n", p * 100, stage.c_str()); }});
  std::printf("%s (simulation) in %.1f s\n", result.state.c_str(), result.duration_s.value_or(0));
  return result.ok() ? 0 : 1;
} catch (const yantra::Error& e) {
  std::fprintf(stderr, "Error: %s [%s]\n", e.what(), e.code.c_str());
  return 1;
}
