// verity-worldtool's file formats (server/src/tools/world): the original's numbers, the client pubs and their parts,
// the server pubs as the loaders read them. The cases of tests/tools/test_worldtool.py's NumberTest, PubTest (the
// ones that need no import run) and ServerPubTest, and the edges of the Python helpers the port reproduces.
#include "tools/world/Number.h"
#include "tools/world/Pubs.h"
#include "tools/world/Python.h"
#include "tools/world/ServerPubs.h"

#include <gtest/gtest.h>

#include <algorithm>
#include <filesystem>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace w = verity::tools::world;
namespace py = verity::tools::world::py;

namespace {

std::string bytes(std::initializer_list<int> values)
{
    std::string out;
    for (const int value : values) {
        out += static_cast<char>(value);
    }
    return out;
}

// import_fixtures/world.py record(): the name (and shout), then the fixed bytes, every field 0 except `fields`.
using Fields = std::map<std::size_t, std::pair<std::int64_t, int>>; // offset -> (value, width)

std::string record(const w::PubKind& kind, const std::string& name, const Fields& fields = {},
                   const std::string& shout = "")
{
    std::string fixed;
    for (std::size_t i = 0; i < kind.fixed; ++i) {
        fixed += w::EncodeNumber(0, 1);
    }
    for (const auto& [offset, field] : fields) {
        fixed.replace(offset, static_cast<std::size_t>(field.second), w::EncodeNumber(field.first, field.second));
    }
    const std::string length = w::EncodeNumber(static_cast<std::int64_t>(name.size()), 1);
    if (kind.twoNames) {
        return length + w::EncodeNumber(static_cast<std::int64_t>(shout.size()), 1) + name + shout + fixed;
    }
    return length + name + fixed;
}

std::string header(const w::PubKind& kind, std::int64_t count)
{
    return kind.Magic() + w::EncodeNumber(7, 2) + w::EncodeNumber(9, 2) + w::EncodeNumber(count, 2) +
           w::EncodeNumber(1, 1);
}

// world.py write_pub(): one file, or parts of `perFile` records, each with the same header.
void writePub(const std::filesystem::path& folder, const std::string& fileName, const w::PubKind& kind,
              const std::vector<std::string>& records, std::size_t perFile = 0)
{
    std::filesystem::create_directories(folder);
    const std::string head = header(kind, static_cast<std::int64_t>(records.size()));
    const std::size_t per = perFile == 0 ? std::max<std::size_t>(records.size(), 1) : perFile;
    const std::size_t at = fileName.find("001");
    int number = 1;
    for (std::size_t start = 0; start < std::max<std::size_t>(records.size(), 1); start += per, ++number) {
        std::string name = fileName;
        if (number > 1) {
            std::string digits = std::to_string(number);
            digits.insert(0, 3 - digits.size(), '0');
            name = fileName.substr(0, at) + digits + fileName.substr(at + 3);
        }
        std::string data = head;
        for (std::size_t i = start; i < std::min(start + per, records.size()); ++i) {
            data += records[i];
        }
        py::WriteFile(py::Utf8(folder / name), data);
    }
}

class TempFolder : public ::testing::Test {
protected:
    void SetUp() override
    {
        const auto* info = ::testing::UnitTest::GetInstance()->current_test_info();
        root_ = std::filesystem::temp_directory_path() /
                (std::string("verity-world-formats-") + info->test_suite_name() + "-" + info->name());
        std::filesystem::remove_all(root_);
        std::filesystem::create_directories(root_);
    }
    void TearDown() override
    {
        std::error_code error;
        std::filesystem::remove_all(root_, error);
    }
    std::filesystem::path root_;
};

const w::PubKind& eif = w::PubKindNamed("eif");
const w::PubKind& ecf = w::PubKindNamed("ecf");

} // namespace

// NumberTest

TEST(WorldNumber, RoundTripAndLimits)
{
    for (int width = 1; width <= 4; ++width) {
        for (const std::int64_t value : {std::int64_t{0}, std::int64_t{1}, std::int64_t{252}, std::int64_t{253},
                                         w::MaxNumber(width)}) {
            if (value <= w::MaxNumber(width)) {
                EXPECT_EQ(w::DecodeNumber(w::EncodeNumber(value, width)), value);
            }
        }
    }
    EXPECT_EQ(w::EncodeNumber(0, 2), bytes({1, 254}));
    EXPECT_EQ(w::EncodeNumber(253, 2), bytes({1, 2}));
    EXPECT_EQ(w::MaxNumber(1), 252);
    EXPECT_EQ(w::MaxNumber(2), 64008);
    EXPECT_EQ(w::MaxNumber(3), 16194276);
    EXPECT_THROW(w::EncodeNumber(253, 1), w::NumberRangeError);
    EXPECT_THROW(w::EncodeNumber(-1, 2), w::NumberRangeError);
    try {
        w::EncodeNumber(253, 1);
    } catch (const w::NumberRangeError& error) {
        EXPECT_STREQ(error.what(), "253 does not fit 1 byte(s)");
    }
}

TEST(WorldNumber, DecodeStopsAt254And0)
{
    EXPECT_EQ(w::DecodeNumber(bytes({5, 254, 9})), 4);
    EXPECT_EQ(w::DecodeNumber(bytes({5, 0, 9})), 4);
    EXPECT_EQ(w::DecodeNumber(""), 0);
}

// PubTest

using WorldPub = TempFolder;

TEST_F(WorldPub, Classes250APart)
{
    const auto folder = root_ / "classes";
    std::vector<std::string> records;
    for (int i = 0; i < 600; ++i) {
        records.push_back(record(ecf, "C" + std::to_string(i)));
    }
    writePub(folder, "dat001.ecf", ecf, records);
    const w::Pub pub = w::ReadSourcePub(ecf, py::Utf8(folder / "dat001.ecf"));
    EXPECT_EQ(w::SplitPub(pub).size(), 3U);
    const auto out = root_ / "classes-out";
    std::filesystem::create_directories(out);
    const auto written = w::WritePubParts(pub, py::Utf8(out));
    ASSERT_EQ(written.size(), 3U);
    EXPECT_EQ(written[2].first, "dat003.ecf");
    EXPECT_TRUE(w::CheckPubParts(py::Utf8(out)).empty());
}

TEST_F(WorldPub, CheckPartsIsTheServersRule)
{
    const auto folder = root_ / "pub03";
    const std::string folderText = py::Utf8(folder);
    writePub(folder, "dat001.eif", eif, std::vector<std::string>(1000, record(eif, "x")));
    auto problems = w::CheckPubParts(folderText);
    ASSERT_EQ(problems.size(), 1U);
    EXPECT_NE(problems[0].find("1000 records, and the 0.0.28 client reads 900"), std::string::npos);
    writePub(folder, "dat001.eif", eif, std::vector<std::string>(800, record(eif, "x")), 400);
    problems = w::CheckPubParts(folderText);
    ASSERT_EQ(problems.size(), 1U);
    EXPECT_NE(problems[0].find("400 records"), std::string::npos); // a part before the last must be full
    std::string first = py::ReadFile(py::Utf8(folder / "dat001.eif"));
    first.replace(7, 2, w::EncodeNumber(900, 2)); // a count past what the parts hold
    py::WriteFile(py::Utf8(folder / "dat001.eif"), first);
    std::filesystem::remove(folder / "dat002.eif");
    problems = w::CheckPubParts(folderText);
    ASSERT_EQ(problems.size(), 1U);
    EXPECT_NE(problems[0].find("the header counts 900 records, the parts hold 400"), std::string::npos);
    std::string generic = folderText;
    std::replace(generic.begin(), generic.end(), '\\', '/');
    EXPECT_EQ(problems[0].rfind(generic + "/dat001.eif: ", 0), 0U) << problems[0];
}

TEST_F(WorldPub, SourceInPartsReadsUntilTheCount)
{
    const auto folder = root_ / "parts";
    std::vector<std::string> records;
    for (int i = 0; i < 12; ++i) {
        records.push_back(record(eif, "Item" + std::to_string(i), {{9, {i, 2}}}));
    }
    writePub(folder, "dat001.eif", eif, records, 5);
    std::string extra = py::ReadFile(py::Utf8(folder / "dat003.eif")) + "trailing bytes";
    py::WriteFile(py::Utf8(folder / "dat003.eif"), extra); // after the counted records: ignored, as EOSERV does
    const w::Pub pub = w::ReadSourcePub(eif, py::Utf8(folder / "dat001.eif"));
    EXPECT_EQ(pub.partsRead.size(), 3U);
    ASSERT_EQ(pub.records.size(), 12U);
    EXPECT_EQ(pub.NameOf(11), "Item11");
    EXPECT_EQ(pub.Field(7, w::PubField{9, 2}), 7);
    w::Pub changed = pub;
    changed.SetField(7, w::PubField{9, 2}, 300);
    EXPECT_EQ(changed.Field(7, w::PubField{9, 2}), 300);
    EXPECT_EQ(changed.records[7].size(), pub.records[7].size());
}

TEST_F(WorldPub, UnreadableSources)
{
    const auto folder = root_ / "bad";
    std::filesystem::create_directories(folder);
    py::WriteFile(py::Utf8(folder / "dat001.eif"), "EIFshort");
    try {
        w::ReadSourcePub(eif, py::Utf8(folder / "dat001.eif"));
        FAIL() << "read";
    } catch (const w::PubError& error) {
        EXPECT_EQ(std::string(error.what()), py::Utf8(folder / "dat001.eif") + ": not an EIF file (no EIF header)");
    }
    writePub(folder, "dat001.eif", eif, {record(eif, "x"), record(eif, "y")});
    std::string data = py::ReadFile(py::Utf8(folder / "dat001.eif"));
    py::WriteFile(py::Utf8(folder / "dat001.eif"), data.substr(0, data.size() - 20));
    try {
        w::ReadSourcePub(eif, py::Utf8(folder / "dat001.eif"));
        FAIL() << "read";
    } catch (const w::PubError& error) {
        EXPECT_NE(std::string(error.what()).find(": record 2 runs past the end of the file"), std::string::npos);
    }
    try {
        w::ReadSourcePub(eif, py::Utf8(folder / "missing001.eif"));
        FAIL() << "read";
    } catch (const py::OsError& error) {
        EXPECT_EQ(error.Number(), 2);
        EXPECT_EQ(std::string(error.what()).rfind("[Errno 2] No such file or directory: '", 0), 0U) << error.what();
    }
}

TEST_F(WorldPub, PartFilesAnyCaseAndOnlyParts)
{
    for (const char* name : {"dat001.eif", "DAT002.EIF", "dat01.eif", "dat001.eifx", "databc.eif", "dtn001.enf"}) {
        py::WriteFile(py::Utf8(root_ / name), "x");
    }
    const auto files = w::PubPartFiles(eif, py::Utf8(root_));
    ASSERT_EQ(files.size(), 2U);
    EXPECT_EQ(py::Split(files[0]).second, "DAT002.EIF"); // sorted by code point: upper case first
    EXPECT_EQ(py::Split(files[1]).second, "dat001.eif");
    w::RemovePubParts(eif, py::Utf8(root_));
    EXPECT_TRUE(w::PubPartFiles(eif, py::Utf8(root_)).empty());
    EXPECT_EQ(w::PubPartFiles(w::PubKindNamed("enf"), py::Utf8(root_)).size(), 1U);
    EXPECT_TRUE(w::PubPartFiles(eif, py::Utf8(root_ / "none")).empty());
    EXPECT_TRUE(w::IsPubPart(eif, "dat00\xC2\xB2.eif")); // str.isdigit() takes a superscript two
    EXPECT_FALSE(w::IsPubPart(eif, "dat001.e\xC4\xB0" "f")); // U+0130 lowers to two code points
}

// ServerPubTest

TEST(WorldServerPub, EachFileReadsBackAsWritten)
{
    const std::vector<w::Shop> shops = {
        w::Shop{1, "", 0, 0, 0, {}, {}},
        w::Shop{2, "Potions", 1, 2, 3, {w::Trade{2, 100, 50, 4}}, {w::Craft{4, {{{2, 5}, {3, 1}, {0, 0}, {0, 0}}}}}}};
    EXPECT_EQ(w::ReadShops(w::WriteShops(shops)), shops);
    const std::vector<w::Master> masters = {
        w::Master{1, "M", 0, 0, 0, {w::Skill{3, 5, 2, 2000, {7, 0, 0, 0}, {0, 12, 4, 0, 0, 0}}}}};
    EXPECT_EQ(w::ReadMasters(w::WriteMasters(masters)), masters);
    std::vector<w::Inn> inns(2);
    inns[0] = w::Inn{0, "Home", {1, 2, 3}, {1, 2, 3}, 10, {4, 5, 6}, {}, {}};
    inns[1] = w::Inn{2, "Aeven", {2, 5, 6}, {2, 7, 7}, 0, {}, {"Q1", "", "Q3"}, {"A1", "", "A3"}};
    EXPECT_EQ(w::ReadInns(w::WriteInns(inns)), inns);
    const w::DropTable drops = {{3, {w::Drop{1, 1, 10, 63000}}}, {9, {w::Drop{2, 1, 1, 10}, w::Drop{4, 2, 3, 5}}}};
    EXPECT_EQ(w::ReadDrops(w::WriteDrops(drops)), drops);
    const std::vector<w::Talk> talk = {w::Talk{8, 90, {"Beh", "Behhh"}}};
    EXPECT_EQ(w::ReadTalk(w::WriteTalk(talk)), talk);
}

TEST(WorldServerPub, TheLoadersOwnEndRule)
{
    // The loaders stop when 9 bytes or fewer are left (Shopvalues.cpp: while (data.Length() > 9)), so a last shop
    // with no name and no trades is not loaded; the import never ends a file with one.
    const std::vector<w::Shop> shops = {w::Shop{1, "First", 0, 0, 0, {w::Trade{1, 1, 1, 1}}, {}},
                                        w::Shop{2, "", 0, 0, 0, {}, {}}};
    EXPECT_EQ(w::ReadShops(w::WriteShops(shops))->size(), 1U);
    EXPECT_FALSE(w::ReadShops("EIDxxxx").has_value());
}

TEST(WorldServerPub, DropsAreWrittenByNpcIdAndEmptyBodies)
{
    const w::DropTable drops = {{9, {w::Drop{2, 1, 1, 10}}}, {3, {w::Drop{1, 1, 10, 63000}}}};
    const auto back = w::ReadDrops(w::WriteDrops(drops));
    ASSERT_TRUE(back.has_value());
    ASSERT_EQ(back->size(), 2U);
    EXPECT_EQ((*back)[0].npc, 3);
    // An empty body: the original loads one record of zeros, eolib none.
    EXPECT_EQ(w::ReadTalk("ETF")->size(), 1U);
    EXPECT_TRUE(w::ReadTalk("ETF", true)->empty());
    EXPECT_TRUE(w::ReadDrops("EDF")->empty()); // a count of 0 adds no NPC
    EXPECT_THROW(w::WriteTalk({w::Talk{1, 253, {}}}), w::NumberRangeError);
}

// The Python helpers

TEST(WorldPython, JoinAndSplitAsOsPath)
{
#ifdef _WIN32
    EXPECT_EQ(py::Join("C:\\w", "pub"), "C:\\w\\pub");
    EXPECT_EQ(py::Join("C:\\w\\", "pub"), "C:\\w\\pub");
    EXPECT_EQ(py::Join("C:/w/", "pub"), "C:/w/pub");
    EXPECT_EQ(py::Join("C:", "pub"), "C:pub");
    EXPECT_EQ(py::Join("\\\\srv\\share", "pub"), "\\\\srv\\share\\pub");
    EXPECT_EQ(py::Split("C:\\w\\pub\\dat001.eif"),
              std::make_pair(std::string("C:\\w\\pub"), std::string("dat001.eif")));
    EXPECT_EQ(py::Split("C:\\dat001.eif"), std::make_pair(std::string("C:\\"), std::string("dat001.eif")));
    EXPECT_EQ(py::Split("w//x"), std::make_pair(std::string("w"), std::string("x")));
#else
    EXPECT_EQ(py::Join("/w", "pub"), "/w/pub");
    EXPECT_EQ(py::Join("/w/", "pub"), "/w/pub");
    EXPECT_EQ(py::Split("/w/pub/dat001.eif"), std::make_pair(std::string("/w/pub"), std::string("dat001.eif")));
    EXPECT_EQ(py::Split("/dat001.eif"), std::make_pair(std::string("/"), std::string("dat001.eif")));
#endif
    EXPECT_EQ(py::Join("", "pub"), "pub");
    EXPECT_EQ(py::Split("dat001.eif"), std::make_pair(std::string(""), std::string("dat001.eif")));
}

TEST(WorldPython, ReprAsPython)
{
    EXPECT_EQ(py::Repr("C:\\w"), "'C:\\\\w'");
    EXPECT_EQ(py::Repr("it's"), "\"it's\"");
    EXPECT_EQ(py::Repr("it's \"x\""), "'it\\'s \"x\"'");
    EXPECT_EQ(py::Repr("a\tb\n\x01\x7f"), "'a\\tb\\n\\x01\\x7f'");
    EXPECT_EQ(py::Repr("caf\xC3\xA9 \xE2\x98\x85"), "'caf\xC3\xA9 \xE2\x98\x85'");
    EXPECT_EQ(py::Repr("\xC2\xA0\xC2\xAD"), "'\\xa0\\xad'");
    EXPECT_EQ(py::Repr("\xE2\x80\xA8"), "'\\u2028'");
    EXPECT_EQ(py::Repr("\xFF"), "'\\udcff'");
}
