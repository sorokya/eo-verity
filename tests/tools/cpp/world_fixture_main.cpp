// verity-worldfixture: the world fixtures (world_fixture.h) as folders, for a run of verity-worldtool by hand and for
// the migration sandbox (tests/migration/).
//
//   verity-worldfixture OUT [WORLD...]   writes each WORLD into OUT/WORLD; with none, all five
//
// The worlds: base (the stand-in 0.0.28 GameServer folder), eoserv, etheos, reoserv (binary pubs) and reoserv-json
// (its pubs as JSON).
#include "world_fixture.h"

#include <algorithm>
#include <array>
#include <exception>
#include <filesystem>
#include <iostream>
#include <string>
#include <string_view>
#include <vector>

namespace fs = std::filesystem;
namespace fx = verity::worldfixture;

namespace {

constexpr std::array<std::string_view, 5> kWorlds = {"base", "eoserv", "etheos", "reoserv", "reoserv-json"};

void Make(const fs::path& out, std::string_view world)
{
    const fs::path folder = out / world;
    if (world == "base") {
        fx::MakeBase(folder);
    } else if (world == "eoserv" || world == "etheos") {
        fx::MakeEoserv(folder, world);
    } else {
        fx::MakeReoserv(folder, world == "reoserv-json");
    }
}

int Usage()
{
    std::cerr << "usage: verity-worldfixture OUT [WORLD...]\n"
                 "  writes each WORLD (base, eoserv, etheos, reoserv, reoserv-json; with none, all five) into "
                 "OUT/WORLD\n";
    return 2;
}

} // namespace

int main(int argc, char** argv)
{
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty() || args[0].starts_with("-")) {
        return Usage();
    }
    std::vector<std::string_view> worlds(args.begin() + 1, args.end());
    for (const std::string_view world : worlds) {
        if (std::find(kWorlds.begin(), kWorlds.end(), world) == kWorlds.end()) {
            return Usage();
        }
    }
    if (worlds.empty()) {
        worlds.assign(kWorlds.begin(), kWorlds.end());
    }
    try {
        for (const std::string_view world : worlds) {
            Make(fs::path(args[0]), world);
        }
    } catch (const std::exception& error) {
        std::cerr << "verity-worldfixture: " << error.what() << "\n";
        return 1;
    }
    return 0;
}
