// What the Python world tool's library calls gave, for output identical to that tool's: its os.path joins and
// splits, its file reads and their OSError texts, repr() of a path, str.isdigit. Paths are UTF-8 strings, as the
// Python tool's were str.
#pragma once

#include <cstdint>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace verity::tools::world::py {

// An OSError's str(): "[Errno 2] No such file or directory: 'C:\\world\\pub\\dat001.eif'".
class OsError : public std::runtime_error {
public:
    OsError(int number, const std::string& text);
    int Number() const noexcept { return number_; }

private:
    int number_;
};

// os.sep: \ on Windows, / elsewhere.
std::string_view Sep();

// os.path.join(folder, name), for a `name` that is a relative path.
std::string Join(std::string_view folder, std::string_view name);

// os.path.split(path): the head (its trailing separators gone, unless it is all separators) and the last part.
std::pair<std::string, std::string> Split(std::string_view path);

// The path as the file system takes it.
std::filesystem::path FsPath(std::string_view utf8);
std::string Utf8(const std::filesystem::path& path);

bool IsFile(std::string_view path); // os.path.isfile
bool IsDir(std::string_view path);  // os.path.isdir

// os.listdir(folder), each name in UTF-8, sorted as Python sorts str (by code point, which is UTF-8's byte order).
// Throws OsError.
std::vector<std::string> ListDirSorted(std::string_view folder);

// open(path, "rb").read(). Throws OsError with Python's text: the C runtime's errno and its strerror, as CPython's.
std::string ReadFile(std::string_view path);

// open(path, "wb").write(bytes). Throws OsError.
void WriteFile(std::string_view path, std::string_view bytes);

// os.remove(path). Throws OsError.
void RemoveFile(std::string_view path);

// repr(text) of a str: the quotes Python picks, its escapes. Bytes that are not UTF-8 show as \udcXX, as a name the
// file system gave Python (surrogateescape) does.
std::string Repr(std::string_view utf8);

// The code points of `utf8`; a byte that does not start a valid sequence is U+DC00 + the byte (surrogateescape).
std::u32string CodePoints(std::string_view utf8);

// str.isdigit() of one code point (Unicode 15.0, Python 3.12).
bool IsDigit(char32_t code);

} // namespace verity::tools::world::py
