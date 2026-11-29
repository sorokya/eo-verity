// The import run, driven by the parity harness (tests/tools/parity/import_parity.py) with verity-worldtool import's
// arguments: --version VERSION, then import --source ... as the tool takes them. The report and the summary are
// written as the tool writes them, as bytes (UTF-8, '\n').
#include "tools/world/Files.h"
#include "tools/world/ImportRun.h"

#include <cstdio>
#include <exception>
#include <iostream>
#include <string>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

namespace world = verity::tools::world;

namespace {

int usage(const std::string& why)
{
    std::cerr << "world_import_probe: " << why << "\nexit 2\n";
    return 2;
}

} // namespace

int main(int argc, char** argv)
{
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
#endif
    std::vector<std::string> args(argv + 1, argv + argc);
    world::ImportArgs run;
    bool command = false;
    for (std::size_t i = 0; i < args.size(); ++i) {
        const std::string& a = args[i];
        const auto value = [&]() -> std::string {
            if (i + 1 >= args.size()) {
                throw std::invalid_argument(a + " needs a value");
            }
            return args[++i];
        };
        try {
            if (a == "import") {
                command = true;
            } else if (a == "--version") {
                run.version = value();
            } else if (a == "--source") {
                run.source = value();
            } else if (a == "--from") {
                run.from = world::PathFromUtf8(value());
            } else if (a == "--base") {
                run.base = world::PathFromUtf8(value());
            } else if (a == "--to") {
                run.to = world::PathFromUtf8(value());
            } else if (a == "--quests") {
                run.quests = value();
            } else if (a == "--write-config") {
                run.writeConfig = true;
            } else if (a == "--write-port") {
                run.writePort = true;
            } else if (a == "--check") {
                run.check = true;
            } else if (a == "--dry-run") {
                run.dryRun = true;
            } else if (a == "--report") {
                run.reportJson = value() == "json";
            } else if (a == "--report-file") {
                run.reportFile = world::PathFromUtf8(value());
            } else if (a == "--work-dir") {
                run.workDir = world::PathFromUtf8(value());
            } else if (a == "--accept-loss") {
                run.acceptLoss = true;
            } else {
                return usage("unknown argument " + a);
            }
        } catch (const std::invalid_argument& error) {
            return usage(error.what());
        }
    }
    if (!command) {
        return usage("no command");
    }
    try {
        const int code = world::RunImport(run, std::cout, std::cerr);
        std::cout.flush();
        return code;
    } catch (const std::exception& error) {
        std::cout.flush();
        std::cerr << "verity-worldtool: " << error.what() << "\nexit 1\n";
        return 1;
    }
}
