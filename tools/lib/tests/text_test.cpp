#include "verity/tools/Text.h"

#include "test_folder.h"

#include <gtest/gtest.h>

#include <stdexcept>
#include <string>

namespace {

using namespace verity::tools;

TEST(Text, LowerAndTrimTouchOnlyAscii)
{
    EXPECT_EQ(Lower("AbC\xC9"), "abc\xC9");
    EXPECT_EQ(Trim(" \t a b \r\n"), "a b");
    EXPECT_EQ(Trim(" \t\r\n"), "");
}

TEST(Text, ReadFileGivesTheBytes)
{
    const test::Folder f;
    const auto file = f.write("a.bin", std::string("x\r\n\0y", 5));
    EXPECT_EQ(ReadFile(file.string()), std::string("x\r\n\0y", 5));
    EXPECT_THROW(ReadFile((f.path() / "missing").string()), std::runtime_error);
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
