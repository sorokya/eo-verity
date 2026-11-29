#include "verity/tools/TextLines.h"

#include "test_folder.h"

#include <gtest/gtest.h>

#include <string>
#include <vector>

namespace {

using namespace verity::tools;
using Lines = std::vector<std::string>;

TEST(TextLines, LineBreaksBecomeLf)
{
    EXPECT_EQ(UnixNewlines("a\r\nb\rc\n\r\n"), "a\nb\nc\n\n");
    const test::Folder f;
    EXPECT_EQ(ReadTextFile(f.write("t.txt", "x\r\ny\r")), "x\ny\n");
}

TEST(TextLines, Latin1LinesBreakWhereStrSplitlinesDoes)
{
    EXPECT_EQ(SplitLinesLatin1(""), Lines{});
    EXPECT_EQ(SplitLinesLatin1("a\n"), Lines{"a"});
    EXPECT_EQ(SplitLinesLatin1("a\n\nb"), (Lines{"a", "", "b"}));
    EXPECT_EQ(SplitLinesLatin1("a\r\nb\rc\vd\fe\x1C"
                               "f\x1D"
                               "g\x1E"
                               "h\x85i\x1Fj"),
              (Lines{"a", "b", "c", "d", "e", "f", "g", "h", "i\x1Fj"}));
    EXPECT_EQ(SplitLinesUtf8("a\xC2\x85"
                             "b\xE2\x80\xA8"
                             "c\xE2\x80\xA9"
                             "d\x85"),
              (Lines{"a", "b", "c", "d\x85"}));
}

TEST(TextLines, BlanksAndWordCharactersAreLatin1s)
{
    EXPECT_EQ(StripLatin1("\xA0\x85 \t\x1F"
                          "a b\x1C\r\n"),
              "a b");
    EXPECT_EQ(CollapseLatin1Blanks("a \t\n b\xA0\xA0"
                                   "c"),
              "a b c");
    for (const int c : {0x5F, 0x30, 0x5A, 0x7A, 0xAA, 0xB2, 0xB5, 0xBC, 0xC0, 0xD6, 0xD8, 0xDF, 0xF6, 0xF8, 0xFF}) {
        EXPECT_TRUE(IsLatin1Word(static_cast<unsigned char>(c))) << c;
    }
    for (const int c : {0x20, 0x2D, 0x24, 0x7F, 0xA0, 0xA9, 0xB4, 0xB7, 0xBF, 0xD7, 0xF7}) {
        EXPECT_FALSE(IsLatin1Word(static_cast<unsigned char>(c))) << c;
    }
    EXPECT_TRUE(IsLatin1Space(0x85));
    EXPECT_FALSE(IsLatin1Space(0x84));
}

} // namespace
