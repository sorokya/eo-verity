// The probe the formats parity harness drives (tests/tools/parity/formats_parity.py): world_formats_probe JOBS OUT
// runs each line of JOBS (a command, then its arguments, each "x" and its hex) through server/src/tools/world and
// writes what it gives to OUT, a block of lines for each job ending with ".". The harness runs the same jobs through
// the Python world tool's modules and requires the same blocks.
#include "tools/world/Number.h"
#include "tools/world/Pubs.h"
#include "tools/world/Python.h"
#include "tools/world/ServerPubs.h"

#include <cstdio>
#include <exception>
#include <stdexcept>
#include <sstream>
#include <string>
#include <vector>

namespace w = verity::tools::world;
namespace py = verity::tools::world::py;

namespace {

std::string hex(std::string_view data)
{
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (const char c : data) {
        const auto b = static_cast<unsigned char>(c);
        out += digits[b >> 4];
        out += digits[b & 15];
    }
    return out;
}

std::string unhex(const std::string& text)
{
    std::string out;
    for (std::size_t i = 0; i + 1 < text.size(); i += 2) {
        out += static_cast<char>(std::stoi(text.substr(i, 2), nullptr, 16));
    }
    return out;
}

std::string num(std::int64_t value)
{
    return std::to_string(value);
}

std::string place(const w::Place& p)
{
    return num(p.map) + " " + num(p.x) + " " + num(p.y);
}

void dumpShops(const std::vector<w::Shop>& shops, std::string& out)
{
    for (const w::Shop& s : shops) {
        out += "shop " + num(s.vendor) + " " + hex(s.name) + " " + num(s.minLevel) + " " + num(s.maxLevel) + " " +
               num(s.classReq) + "\n";
        for (const w::Trade& t : s.trades) {
            out += " trade " + num(t.item) + " " + num(t.buy) + " " + num(t.sell) + " " + num(t.maxAmount) + "\n";
        }
        for (const w::Craft& c : s.crafts) {
            out += " craft " + num(c.item);
            for (const auto& [item, amount] : c.ingredients) {
                out += " " + num(item) + " " + num(amount);
            }
            out += "\n";
        }
    }
}

void dumpMasters(const std::vector<w::Master>& masters, std::string& out)
{
    for (const w::Master& m : masters) {
        out += "master " + num(m.vendor) + " " + hex(m.name) + " " + num(m.minLevel) + " " + num(m.maxLevel) + " " +
               num(m.classReq) + "\n";
        for (const w::Skill& s : m.skills) {
            out += " skill " + num(s.spell) + " " + num(s.levelReq) + " " + num(s.classReq) + " " + num(s.price);
            for (const std::int64_t v : s.spellReqs) {
                out += " " + num(v);
            }
            for (const std::int64_t v : s.statReqs) {
                out += " " + num(v);
            }
            out += "\n";
        }
    }
}

void dumpInns(const std::vector<w::Inn>& inns, std::string& out)
{
    for (const w::Inn& i : inns) {
        out += "inn " + num(i.vendor) + " " + hex(i.name) + " " + place(i.spawn) + " " + place(i.sleep) + " " +
               num(i.alternateLevel) + " " + place(i.alternate);
        for (std::size_t k = 0; k < 3; ++k) {
            out += " " + hex(i.questions[k]) + "/" + hex(i.answers[k]);
        }
        out += "\n";
    }
}

void dumpDrops(const w::DropTable& drops, std::string& out)
{
    for (const w::NpcDrops& entry : drops) {
        out += "npc " + num(entry.npc) + "\n";
        for (const w::Drop& d : entry.drops) {
            out += " drop " + num(d.item) + " " + num(d.minAmount) + " " + num(d.maxAmount) + " " + num(d.rate) + "\n";
        }
    }
}

void dumpTalk(const std::vector<w::Talk>& talk, std::string& out)
{
    for (const w::Talk& t : talk) {
        out += "talk " + num(t.npc) + " " + num(t.rate);
        for (const std::string& m : t.messages) {
            out += " " + hex(m);
        }
        out += "\n";
    }
}

template <typename Read, typename Dump, typename Write>
void serverPub(const std::string& data, bool eolib, Read read, Dump dump, Write write, std::string& out)
{
    const auto value = read(data, eolib);
    if (!value) {
        out += "none\n";
        return;
    }
    dump(*value, out);
    try {
        out += "written " + hex(write(*value)) + "\n";
    } catch (const w::NumberRangeError& error) {
        out += std::string("ValueError: ") + error.what() + "\n";
    }
}

void dumpPub(const w::Pub& pub, std::string& out)
{
    out += "header " + hex(pub.header) + " count " + num(pub.Count()) + "\n";
    for (const std::string& part : pub.partsRead) {
        out += "read " + hex(part) + "\n";
    }
    for (std::size_t i = 0; i < pub.records.size(); ++i) {
        out += "record " + hex(pub.records[i]) + " name " + hex(pub.NameOf(i)) + " fixed " + hex(pub.FixedOf(i));
        if (std::string(pub.kind->name) == "enf") {
            out += " type " + num(pub.Field(i, w::kEnfType)) + " vendor " + num(pub.Field(i, w::kEnfVendor));
        }
        out += "\n";
    }
}

void run(const std::vector<std::string>& a, std::string& out)
{
    const std::string& cmd = a.at(0);
    if (cmd == "enc") {
        out += hex(w::EncodeNumber(std::stoll(a.at(1)), std::stoi(a.at(2)))) + "\n";
    } else if (cmd == "dec") {
        out += num(w::DecodeNumber(a.at(1))) + "\n";
    } else if (cmd == "size") {
        out += num(static_cast<std::int64_t>(w::PubRecordSize(w::PubKindNamed(a.at(1)), a.at(2),
                                                              static_cast<std::size_t>(std::stoll(a.at(3)))))) +
               "\n";
    } else if (cmd == "srcparts") {
        for (const std::string& path : w::PubSourceParts(a.at(1))) {
            out += hex(path) + "\n";
        }
    } else if (cmd == "pub") {
        const w::PubKind& kind = w::PubKindNamed(a.at(1));
        const w::Pub pub = w::ReadSourcePub(kind, a.at(2));
        dumpPub(pub, out);
        for (const std::string& part : w::SplitPub(pub)) {
            out += "split " + hex(part) + "\n";
        }
        if (a.size() > 3) {
            for (const auto& [name, size] : w::WritePubParts(pub, a.at(3))) {
                out += "wrote " + name + " " + num(static_cast<std::int64_t>(size)) + "\n";
            }
        }
    } else if (cmd == "setfield") {
        w::Pub pub = w::ReadSourcePub(w::PubKindNamed(a.at(1)), a.at(2));
        pub.SetField(static_cast<std::size_t>(std::stoll(a.at(3))),
                     w::PubField{static_cast<std::size_t>(std::stoll(a.at(4))),
                                 static_cast<std::size_t>(std::stoll(a.at(5)))},
                     std::stoll(a.at(6)));
        dumpPub(pub, out);
    } else if (cmd == "check") {
        for (const std::string& problem : w::CheckPubParts(a.at(1))) {
            out += hex(problem) + "\n";
        }
    } else if (cmd == "parts") {
        for (const std::string& path : w::PubPartFiles(w::PubKindNamed(a.at(1)), a.at(2))) {
            out += hex(path) + "\n";
        }
    } else if (cmd == "rmparts") {
        w::RemovePubParts(w::PubKindNamed(a.at(1)), a.at(2));
        for (const std::string& name : py::ListDirSorted(a.at(2))) {
            out += hex(name) + "\n";
        }
    } else if (cmd == "ispart") {
        out += std::string(w::IsPubPart(w::PubKindNamed(a.at(1)), a.at(2)) ? "True" : "False") + "\n";
    } else if (cmd == "srv") {
        const std::string data = py::ReadFile(a.at(2));
        const bool eolib = a.at(3) == "1";
        const std::string& kind = a.at(1);
        if (kind == "shops") {
            serverPub(data, eolib, w::ReadShops, dumpShops, w::WriteShops, out);
        } else if (kind == "masters") {
            serverPub(data, eolib, w::ReadMasters, dumpMasters, w::WriteMasters, out);
        } else if (kind == "inns") {
            serverPub(data, eolib, w::ReadInns, dumpInns, w::WriteInns, out);
        } else if (kind == "drops") {
            serverPub(data, eolib, w::ReadDrops, dumpDrops, w::WriteDrops, out);
        } else {
            serverPub(data, eolib, w::ReadTalk, dumpTalk, w::WriteTalk, out);
        }
    } else if (cmd == "join") {
        out += hex(py::Join(a.at(1), a.at(2))) + "\n";
    } else if (cmd == "split") {
        const auto [head, tail] = py::Split(a.at(1));
        out += hex(head) + " " + hex(tail) + "\n";
    } else if (cmd == "repr") {
        out += hex(py::Repr(a.at(1))) + "\n";
    } else if (cmd == "isdigit") {
        const std::u32string codes = py::CodePoints(a.at(1));
        out += std::string(codes.size() == 1 && py::IsDigit(codes[0]) ? "True" : "False") + "\n";
    } else {
        out += "unknown command\n";
    }
}

} // namespace

int main(int argc, char** argv)
{
    if (argc != 3) {
        std::fputs("usage: world_formats_probe JOBS OUT\n", stderr);
        return 2;
    }
    std::istringstream jobs(py::ReadFile(argv[1]));
    std::string out;
    std::string line;
    while (std::getline(jobs, line)) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (line.empty()) {
            continue;
        }
        std::vector<std::string> args;
        std::istringstream words(line);
        std::string word;
        while (words >> word) {
            args.push_back(unhex(word.substr(1))); // x, then the hex: an empty argument is "x"
        }
        try {
            run(args, out);
        } catch (const w::NumberRangeError& error) {
            out += std::string("ValueError: ") + error.what() + "\n";
        } catch (const w::PubError& error) {
            out += std::string("PubError: ") + error.what() + "\n";
        } catch (const py::OsError& error) {
            out += std::string("OSError: ") + error.what() + "\n";
        } catch (const std::out_of_range&) {
            out += "IndexError\n"; // a record past the end, as a Python list's index
        } catch (const std::exception& error) {
            out += std::string("C++ exception: ") + error.what() + "\n";
        }
        out += ".\n";
    }
    py::WriteFile(argv[2], out);
    return 0;
}
