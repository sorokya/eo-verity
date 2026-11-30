# verity-worldtool's tests (server/src/tools/world): GoogleTest suites, and the probe the parity harness drives
# (tests/tools/parity).
find_package(GTest CONFIG REQUIRED)
include(GoogleTest)

add_executable(worldtool_tests
    world_formats_test.cpp
    world_import_test.cpp
    world_quests_test.cpp
    world_reoserv_test.cpp
    world_cli_test.cpp)
target_link_libraries(worldtool_tests PRIVATE verity_world GTest::gtest GTest::gtest_main)
target_compile_definitions(worldtool_tests PRIVATE VERITY_SOURCE_DIR="${PROJECT_SOURCE_DIR}")
verity_strict_warnings(worldtool_tests)
verity_semantics(worldtool_tests)
gtest_discover_tests(worldtool_tests DISCOVERY_TIMEOUT 60)

add_executable(world_formats_probe world_formats_probe.cpp)
target_link_libraries(world_formats_probe PRIVATE verity_world)
verity_strict_warnings(world_formats_probe)
verity_semantics(world_formats_probe)

add_executable(world_import_probe world_import_probe.cpp)
target_link_libraries(world_import_probe PRIVATE verity_world)
verity_strict_warnings(world_import_probe)
verity_semantics(world_import_probe)
