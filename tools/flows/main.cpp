// verity-flow: the live flows verity-check runs against a built server with --root (Flow.h). One flow per run:
//
//   verity-flow FLOW [options]      verity-flow FLOW --help lists the flow's options
//
// Each flow starts its own servers on 127.0.0.1 (never port 8078 or a live play server's port), prints its result,
// and exits 0, 1 when the result is not the expected one or the flow failed, 2 for a command line it does not take.
#include "AccountFlow.h"
#include "DbtoolFlow.h"
#include "Flow.h"
#include "ImportSource.h"

#include "verity/tools/ToolMain.h"

#include <cstdio>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

using verity::flows::FlowCommand;

void Print(const std::string& text, std::FILE* to)
{
    std::fwrite(text.data(), 1, text.size(), to);
    std::fflush(to);
}

const std::vector<FlowCommand>& Flows()
{
    namespace account = verity::flows::account;
    static const std::vector<FlowCommand> flows{
        {"account", "create, log in and change a password; the stored bytes against the recording",
         account::AccountFlow},
        {"dbtool", "verity-dbtool's export, import and the EOSERV, etheos and REOSERV imports, on live accounts",
         verity::flows::dbtool::DbtoolFlow},
        {"import-source", "write the import tests' EOSERV and etheos source databases (run from the repository)",
         verity::flows::importsource::ImportSourceCommand},
    };
    return flows;
}

std::string Usage()
{
    std::string text = "usage: verity-flow FLOW [options]   (verity-flow FLOW --help: its options)\n\nflows:\n";
    for (const FlowCommand& flow : Flows()) {
        text += "  " + flow.name + std::string(flow.name.size() < 10 ? 10 - flow.name.size() : 1, ' ') + flow.summary +
                "\n";
    }
    return text;
}

int Run(int argc, char** argv)
{
    const std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty() || args[0] == "--help" || args[0] == "-h") {
        Print(Usage(), args.empty() ? stderr : stdout);
        return args.empty() ? 2 : 0;
    }
    for (const FlowCommand& flow : Flows()) {
        if (flow.name == args[0]) {
            try {
                return flow.run({args.begin() + 1, args.end()});
            } catch (const std::invalid_argument& e) {
                throw verity::tools::ExitError(flow.name + ": " + e.what(), 2);
            }
        }
    }
    Print(Usage(), stderr);
    throw verity::tools::ExitError("no flow " + args[0], 2);
}

} // namespace

int main(int argc, char** argv)
{
    return verity::tools::ToolMain("verity-flow", [&] { return Run(argc, argv); }, verity::tools::ExitLine::None);
}
