# The host tools: verity_toollib, the library verity-dbtool, verity-worldtool and the developer tools share, and the
# tools built on it. Windows, Linux and macOS (macOS: the presets are there; not verified on the project's machines).
add_subdirectory(lib)

# The developer tools (each folder's CMakeLists.txt says what it is), ported from the Python they replace.
add_subdirectory(schema)
add_subdirectory(inventory)
add_subdirectory(ledger)
add_subdirectory(check)
add_subdirectory(coverage)

if(VERITY_BUILD_TESTS)
    find_package(GTest CONFIG REQUIRED)
    include(GoogleTest)
    add_executable(devtools_tests
        schema/tests/schema_test.cpp
        inventory/tests/inventory_test.cpp
        ledger/tests/ledger_test.cpp
        check/tests/check_test.cpp
        coverage/tests/coverage_test.cpp)
    target_include_directories(devtools_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/lib/tests")
    target_link_libraries(devtools_tests PRIVATE verity_gen_schema verity_inventory verity_ledger verity_check
        verity_replay_coverage GTest::gtest GTest::gtest_main)
    verity_strict_warnings(devtools_tests)
    verity_semantics(devtools_tests)
    gtest_discover_tests(devtools_tests DISCOVERY_TIMEOUT 60)
endif()
