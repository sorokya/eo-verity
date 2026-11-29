# verity-worldtool's code (docs/server/EOSERV_IMPORT.md): the world's files as the original reads them, in a
# library the tests link too.
add_library(verity_world STATIC
    Files.cpp
    Pubs.cpp
    ServerPubs.cpp
    Report.cpp
    EoservSettings.cpp
    Eoserv.cpp
    Eqf.cpp
    Quests.cpp
    ReoservJson.cpp
    Reoserv.cpp
    ImportRun.cpp)
target_include_directories(verity_world PUBLIC "${PROJECT_SOURCE_DIR}/server/src")
target_link_libraries(verity_world PUBLIC verity_toollib)
verity_strict_warnings(verity_world)
verity_semantics(verity_world)
