# verity-worldtool's tests (server/src/tools/world): GoogleTest suites. tests/tools/test_worldtool.py runs the built
# program on the fixture worlds.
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
