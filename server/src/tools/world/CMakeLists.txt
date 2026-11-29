# verity-worldtool's code (docs/server/EOSERV_IMPORT.md): the world's files as the original reads them, in a
# library the tests link too.
add_library(verity_world STATIC
    Number.cpp
    Pubs.cpp
    Python.cpp
    PythonTables.cpp
    ServerPubs.cpp)
target_include_directories(verity_world PUBLIC "${PROJECT_SOURCE_DIR}/server/src")
verity_strict_warnings(verity_world)
verity_semantics(verity_world)
