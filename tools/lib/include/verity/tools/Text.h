// Text as the host tools read it: a file's bytes, ASCII case and blanks, and the client's code page, Windows-1252
// (docs/server/EOSERV_IMPORT.md 3.1), against the UTF-8 newer servers keep.
#pragma once

#include <string>

namespace verity::tools {

// The bytes of the file at `path`; throws std::runtime_error("cannot read PATH") when it cannot be opened.
std::string ReadFile(const std::string& path);

// ASCII letters lowered; every other byte as it is.
std::string Lower(std::string s);
// Without the spaces, tabs, carriage returns and newlines at either end.
std::string Trim(const std::string& s);

// True when `bytes` has a byte above 0x7F and every such byte is part of a well-formed UTF-8 sequence: text that
// reads as UTF-8 and could not be plain ASCII.
bool ReadsAsUtf8(const std::string& bytes);

// The Windows-1252 byte of the code point `code`, or -1 when it has none.
int Cp1252Of(unsigned code);

// UTF-8 to Windows-1252: a character with no Windows-1252 form, or a broken sequence, becomes '?' and sets
// `unmappable`.
std::string Utf8ToCp1252(const std::string& s, bool& unmappable);

} // namespace verity::tools
