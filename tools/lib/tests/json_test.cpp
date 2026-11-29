#include "verity/tools/Json.h"

#include <gtest/gtest.h>

#include <string>

namespace {

using verity::tools::JsonError;
using verity::tools::JsonString;
using verity::tools::JsonValue;
using verity::tools::ParseJson;

TEST(Json, AnObjectWithEveryKindIsRead)
{
    const JsonValue v = ParseJson(R"({"n": -12, "s": "a\"b\u00e9", "t": true, "z": null, "list": [1, "x", {}]})");
    ASSERT_EQ(v.kind, JsonValue::Kind::Object);
    EXPECT_EQ(v.find("n")->number, -12);
    EXPECT_EQ(v.find("s")->text, "a\"b\xC3\xA9");
    EXPECT_TRUE(v.find("t")->boolean);
    EXPECT_EQ(v.find("z")->kind, JsonValue::Kind::Null);
    ASSERT_EQ(v.find("list")->items.size(), 3U);
    EXPECT_EQ(v.find("list")->items[2].kind, JsonValue::Kind::Object);
    EXPECT_EQ(v.find("missing"), nullptr);
}

TEST(Json, BrokenTextIsRefused)
{
    for (const char* bad : {"", "{", "{\"a\": }", "[1,]", "{\"a\": 1} x", "\"open"}) {
        EXPECT_THROW(ParseJson(bad), JsonError) << bad;
    }
}

// A report is always valid UTF-8: text that is not (a path in the command line's code page) is read as Windows-1252
TEST(Json, TextThatIsNotUtf8IsReadAsWindows1252)
{
    EXPECT_EQ(JsonString("j\xC3\xB6s\xC3\xA9"), "\"j\xC3\xB6s\xC3\xA9\"");
    EXPECT_EQ(JsonString("j\xF6s\xE9 \x80"), "\"j\xC3\xB6s\xC3\xA9 \xE2\x82\xAC\"");
}

TEST(Json, AStringIsQuotedAndEscaped)
{
    EXPECT_EQ(JsonString("plain"), "\"plain\"");
    EXPECT_EQ(JsonString("q\"b\\n\n"), "\"q\\\"b\\\\n\\n\"");
    EXPECT_EQ(JsonString(std::string("\x01", 1)), "\"\\u0001\"");
}

} // namespace
