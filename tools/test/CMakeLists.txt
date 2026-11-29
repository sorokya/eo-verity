# verity-test: the developer suite, both halves with one summary (Suite.h). Like verity-doctor, whose checks its
# preflight runs, it uses only verity_toollib_core, so the bootstrap preset builds it.
add_library(verity_suite STATIC Suite.cpp ServerHalf.cpp ClientHalf.cpp)
target_include_directories(verity_suite PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(verity_suite PUBLIC verity_doctor)
verity_strict_warnings(verity_suite)
verity_semantics(verity_suite)

add_executable(verity-test main.cpp)
target_link_libraries(verity-test PRIVATE verity_suite)
verity_strict_warnings(verity-test)
verity_semantics(verity-test)
verity_bootstrap_output(verity-test)
verity_add_icon(verity-test "${PROJECT_SOURCE_DIR}/branding/icons/verity-server/verity-server.ico"
    DESCRIPTION "EO Verity developer suite")
