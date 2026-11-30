// verity-worldtool's command line, driven by the parity harness (tests/tools/parity/import_parity.py): --version
// VERSION first (the version the Python tool reads from VERSION), then the tool's own arguments (Cli.h). Its output is
// written as bytes (UTF-8, '\n').
#include "tools/world/Cli.h"

#include <exception>
#include <iostream>
#include <string>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main(int argc, char** argv)
{
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
#endif
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.size() < 2 || args[0] != "--version") {
        std::cerr << "world_import_probe: --version VERSION, then verity-worldtool's arguments\nexit 2\n";
        return 2;
    }
    try {
        const int code = verity::tools::world::WorldTool({args.begin() + 2, args.end()}, args[1], std::cout, std::cerr);
        std::cout.flush();
        return code;
    } catch (const std::exception& error) {
        std::cout.flush();
        std::cerr << "verity-worldtool: " << error.what() << "\nexit 1\n";
        return 1;
    }
}
