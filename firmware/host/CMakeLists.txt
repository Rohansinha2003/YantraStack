add_executable(yantra-micro-host main.cpp ../shared/ymp.cpp)
target_compile_options(yantra-micro-host PRIVATE -Wall -Wextra)
install(TARGETS yantra-micro-host RUNTIME DESTINATION bin)
