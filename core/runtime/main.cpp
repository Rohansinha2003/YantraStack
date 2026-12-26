// yantrad: the YantraStack runtime service.
#include <cstdlib>
#include <iostream>

#include "runtime.hpp"

int main(int argc, char** argv) {
  yantra::Options options;
  if (const char* home = std::getenv("YANTRA_HOME")) options.home = home;
  else if (const char* user = std::getenv("HOME")) options.home = std::string(user) + "/.yantra";
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto value = [&]() -> std::string {
      if (++i >= argc) {
        std::cerr << a << " needs a value\n";
        std::exit(2);
      }
      return argv[i];
    };
    if (a == "--home") options.home = value();
    else if (a == "--drivers") options.driver_paths.push_back(value());
    else if (a == "--foreground") options.foreground = true;
    else if (a == "--version") return std::cout << "yantrad " << yantra::kVersion << "\n", 0;
    else return std::cerr << "usage: yantrad [--home DIR] [--drivers DIR]... [--foreground] [--version]\n", a == "--help" ? 0 : 2;
  }
  try {
    yantra::Runtime runtime(options);
    runtime.run();
    return 0;
  } catch (const yantra::Error& e) {
    std::cerr << e.to_json().dump() << "\n";
    return e.code == "ALREADY_RUNNING" ? 3 : 1;
  } catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
  }
}
