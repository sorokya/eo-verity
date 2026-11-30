#include "verity/tools/Text.h"

#include "test_folder.h"

#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>

namespace {

using namespace verity::tools;

TEST(Text, LowerUpperAndTrimTouchOnlyAscii)
{
    EXPECT_EQ(Lower("AbC\xC9"), "abc\xC9");
    EXPECT_EQ(Upper("aBc\xE9"), "ABC\xE9");
    EXPECT_EQ(Trim(" \t a b \r\n"), "a b");
    EXPECT_EQ(Trim(" \t\r\n"), "");
}

TEST(Text, ReadFileGivesTheBytes)
{
    const test::Folder f;
    const auto file = f.write("a.bin", std::string("x\r\n\0y", 5));
    EXPECT_EQ(ReadFile(file.string()), std::string("x\r\n\0y", 5));
    EXPECT_THROW(ReadFile((f.path() / "missing").string()), std::runtime_error);
    EXPECT_THROW(ReadFile(f.path()), std::runtime_error); // a folder is not a file
    const auto written = f.path() / "w.bin";
    WriteFile(written, std::string("a\r\n\0b", 5));
    EXPECT_EQ(ReadFile(written), std::string("a\r\n\0b", 5));
}

// A path and its UTF-8 text, both ways, whatever the narrow encoding: a name no code page holds survives.
TEST(Text, PathsFromAndToUtf8)
{
    const std::string utf8 = "\xD0\xA1\xD0\xB5\xD1\x80\xD0\xB2\xD0\xB5\xD1\x80 \xE4\xB8\xAD"; // Сервер 中
    const std::filesystem::path path = PathFromUtf8(utf8);
    EXPECT_EQ(path, std::filesystem::path(u8"Сервер 中"));
    EXPECT_EQ(PathToUtf8(path / "a"), utf8 + (std::filesystem::path::preferred_separator == '\\' ? "\\a" : "/a"));
    const test::Folder f;
    WriteFile(f.path() / PathFromUtf8(utf8 + ".txt"), "x");
    EXPECT_EQ(ReadFile(f.path() / path.filename().concat(".txt")), "x");
}

// A name that came as UTF-8 (a JSON or TOML value) is read by its path, which holds it whatever the narrow encoding
TEST(Text, ReadFileTakesAPathOfAnyName)
{
    const test::Folder f;
    const std::string utf8 = "caf\xC3\xA9";
    const std::filesystem::path folder = f.path() / std::filesystem::path(std::u8string(utf8.begin(), utf8.end()));
    std::filesystem::create_directories(folder);
    std::ofstream(folder / "a.txt", std::ios::binary) << "here";
    EXPECT_EQ(ReadFile(folder / "a.txt"), "here");
    EXPECT_THROW(ReadFile(folder / "missing"), std::runtime_error);
}

TEST(Text, ReadsAsUtf8WantsWideWellFormedText)
{
    EXPECT_FALSE(ReadsAsUtf8("plain ascii"));
    EXPECT_TRUE(ReadsAsUtf8("j\xC3\xB6s\xC3\xA9"));
    EXPECT_FALSE(ReadsAsUtf8("j\xF6s\xE9"));
    EXPECT_FALSE(ReadsAsUtf8("\xC0\x80")); // overlong
    EXPECT_FALSE(ReadsAsUtf8("\xE2\x82")); // cut short
}

TEST(Text, Cp1252AndLatin1ToUtf8KeepEveryByte)
{
    EXPECT_EQ(Cp1252ToUtf8("j\xF6s\xE9 \x80\x99"), "j\xC3\xB6s\xC3\xA9 \xE2\x82\xAC\xE2\x84\xA2");
    EXPECT_EQ(Cp1252ToUtf8("\x81\x9D"), "\xC2\x81\xC2\x9D"); // undefined in the code page: kept, as Windows does
    EXPECT_EQ(Latin1ToUtf8("\x80\xFF"), "\xC2\x80\xC3\xBF");
    bool unmappable = false;
    EXPECT_EQ(Utf8ToLatin1("j\xC3\xB6s\xC3\xA9", unmappable), "j\xF6s\xE9");
    EXPECT_FALSE(unmappable);
    EXPECT_EQ(Utf8ToLatin1("\xE2\x82\xAC!", unmappable), "?!");
    EXPECT_TRUE(unmappable);
    EXPECT_TRUE(IsUtf8("plain"));
    EXPECT_TRUE(IsUtf8("j\xC3\xB6s\xC3\xA9"));
    EXPECT_FALSE(IsUtf8("j\xF6s\xE9"));
    EXPECT_FALSE(IsUtf8("\xED\xA0\x80")); // a surrogate
    EXPECT_EQ(AsUtf8("j\xC3\xB6s\xC3\xA9"), "j\xC3\xB6s\xC3\xA9");
    EXPECT_EQ(AsUtf8("j\xF6s\xE9"), "j\xC3\xB6s\xC3\xA9");
}

TEST(Text, Utf8ToCp1252MapsWhatTheCodePageHas)
{
    bool unmappable = false;
    EXPECT_EQ(Utf8ToCp1252("j\xC3\xB6s\xC3\xA9 \xE2\x82\xAC", unmappable), "j\xF6s\xE9 \x80");
    EXPECT_FALSE(unmappable);
    EXPECT_EQ(Utf8ToCp1252("\xE4\xB8\xAD!", unmappable), "?!");
    EXPECT_TRUE(unmappable);
    unmappable = false;
    EXPECT_EQ(Utf8ToCp1252("a\xFF"
                           "b",
                           unmappable),
              "a?b");
    EXPECT_TRUE(unmappable);
    EXPECT_EQ(Cp1252Of(0x2122), 0x99);
    EXPECT_EQ(Cp1252Of(0x81), -1);
}

} // namespace
