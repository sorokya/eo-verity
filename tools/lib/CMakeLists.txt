# verity_toollib (namespace verity::tools): what the host tools share. The issue codes and the accepted losses
# (docs/server/accept-loss.schema.json), the report's JSON envelope (docs/server/import-report.schema.json), JSON,
# owner-only files, the tools' main and its exit line, text and the client's code page, the source servers' settings
# (EOSERV's INI; REOSERV's TOML, through toml++), the original's numbers (base 253), SHA-256 and the fingerprint. It
# uses no server or client code, so tools of both sides link it.
find_package(unofficial-sodium CONFIG REQUIRED)
find_package(tomlplusplus CONFIG REQUIRED)

add_library(verity_toollib STATIC
    src/Config.cpp
    src/Diff.cpp
    src/EoNumber.cpp
    src/EoPacket.cpp
    src/Fingerprint.cpp
    src/Issues.cpp
    src/Json.cpp
    src/OwnerOnlyFile.cpp
    src/Process.cpp
    src/ReportEnvelope.cpp
    src/Terminal.cpp
    src/Text.cpp
    src/TextLines.cpp
    src/ToolMain.cpp)
target_include_directories(verity_toollib PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include")
target_link_libraries(verity_toollib PRIVATE unofficial-sodium::sodium tomlplusplus::tomlplusplus)
if(WIN32)
    target_link_libraries(verity_toollib PRIVATE advapi32)
endif()
verity_strict_warnings(verity_toollib)
verity_semantics(verity_toollib)

# Reproducible Windows builds: the libraries found above, by a path relative to the build folder
# (cmake/VerityReproducible.cmake).
verity_reproducible_imports()

if(VERITY_BUILD_TESTS)
    find_package(GTest CONFIG REQUIRED)
    include(GoogleTest)
    add_executable(toollib_tests
        tests/config_test.cpp
        tests/diff_test.cpp
        tests/eonumber_test.cpp
        tests/eopacket_test.cpp
        tests/fingerprint_test.cpp
        tests/issues_test.cpp
        tests/json_test.cpp
        tests/owneronly_test.cpp
        tests/process_test.cpp
        tests/report_test.cpp
        tests/text_test.cpp
        tests/textlines_test.cpp
        tests/toolmain_test.cpp)
    target_link_libraries(toollib_tests PRIVATE verity_toollib GTest::gtest GTest::gtest_main)
    # process_test runs CMake's command mode as its child
    target_compile_definitions(toollib_tests PRIVATE VERITY_CMAKE_COMMAND="${CMAKE_COMMAND}")
    verity_strict_warnings(toollib_tests)
    verity_semantics(toollib_tests)
    gtest_discover_tests(toollib_tests DISCOVERY_TIMEOUT 60)
endif()
