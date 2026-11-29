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
