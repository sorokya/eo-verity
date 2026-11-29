# The live flows' library: a minimal 0.0.28 client (EoClient.h) over TCP and WebSocket, and the sockets under it
# (Net.h), for the flows verity-check runs against a built server with --root.
add_library(verity_flowlib STATIC EoClient.cpp Net.cpp)
target_include_directories(verity_flowlib PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(verity_flowlib PUBLIC verity_toollib_core)
if(WIN32)
    target_link_libraries(verity_flowlib PRIVATE ws2_32)
endif()
verity_strict_warnings(verity_flowlib)
verity_semantics(verity_flowlib)
