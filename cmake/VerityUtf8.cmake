# A host tool whose code page is UTF-8 on Windows.
#
#   verity_utf8_code_page(<target>)
#
# The tools take their arguments as main's narrow argv and pass them on as std::string: to std::filesystem::path, to
# SQLite (whose names are UTF-8), to tools::RunProcess (which reads them as UTF-8). Under the system's ANSI code page
# (Windows-1252 on most western systems) a name it cannot spell, such as a folder named in Cyrillic or Chinese, reaches
# the program as '?' and every one of those steps fails. The manifest's activeCodePage makes the program's code page
# UTF-8 whatever the system's (Windows 10 1903 and later; an older Windows ignores it): argv, path(std::string),
# path::string() and the C runtime's file names are then UTF-8, as they are on Linux and macOS. The console's code page
# is not changed. Elsewhere it does nothing.
#
# For MSVC-like toolchains (cl, clang-cl) CMake merges a .manifest source into the program's manifest (mt).
function(verity_utf8_code_page target)
    if(NOT WIN32 OR NOT MSVC)
        return()
    endif()
    if(NOT TARGET ${target})
        message(FATAL_ERROR "verity_utf8_code_page: no target ${target}")
    endif()
    target_sources(${target} PRIVATE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/verity-utf8.manifest")
endfunction()
