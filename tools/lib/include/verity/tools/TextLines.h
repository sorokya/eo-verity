// Text read as lines, the way the developer tools have always read the archive and the repository's own files: a
// file's line breaks normalised (CRLF and CR to LF), then lines, blanks and word characters as Python's str sees them.
// The archive's source is Latin-1, one byte per character, so a byte is a character there; the repository's
// documents are UTF-8.
#pragma once

#include <filesystem>
#include <string>
#include <string_view>
#include <vector>

namespace verity::tools {

// `text` with every CRLF and every lone CR as LF.
std::string UnixNewlines(std::string_view text);

// The bytes of the file at `path` with UnixNewlines; throws as ReadFile does.
std::string ReadTextFile(const std::filesystem::path& path);

// A blank of Latin-1 text: tab, LF, VT, FF, CR, 0x1C to 0x1F, space, NEL (0x85) and the no-break space (0xA0).
bool IsLatin1Space(unsigned char c);

// A word character of Latin-1 text: '_' and the letters and digits of Latin-1, ASCII's and the accented letters, the
// ordinals, the superscripts, the fractions and the micro sign.
bool IsLatin1Word(unsigned char c);

// An ASCII digit; the only decimal digits Latin-1 has.
bool IsDigit(unsigned char c);

// `text` without the Latin-1 blanks at either end.
std::string StripLatin1(std::string_view text);

// `text` with every run of Latin-1 blanks as one space.
std::string CollapseLatin1Blanks(std::string_view text);

// The lines of Latin-1 text, without their breaks: a break is LF, CR, CRLF, VT, FF, 0x1C, 0x1D, 0x1E or NEL. A
// break at the very end starts no further line; empty text has none.
std::vector<std::string> SplitLinesLatin1(std::string_view text);

// The same for UTF-8 text, where NEL is U+0085 (C2 85) and U+2028 and U+2029 break lines too.
std::vector<std::string> SplitLinesUtf8(std::string_view text);

} // namespace verity::tools
