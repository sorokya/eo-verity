#include "tools/world/Files.h"

#include "verity/tools/EoNumber.h"

#include <fstream>
#include <iterator>
#include <system_error>

namespace verity::tools::world {

namespace {

[[noreturn]] void fail(const std::filesystem::path& path, const char* what, const std::error_code& error)
{
    std::string text = Shown(path) + ": " + what;
    if (error) {
        text += " (" + error.message() + ")";
    }
    throw FileError(text);
}

} // namespace

std::string Shown(const std::filesystem::path& path)
{
    const std::u8string text = path.u8string();
    return std::string(text.begin(), text.end());
}

std::string ReadBytes(const std::filesystem::path& path)
{
    std::error_code error;
    if (std::filesystem::is_directory(path, error)) {
        fail(path, "cannot be read (a folder)", {});
    }
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        fail(path, std::filesystem::exists(path, error) ? "cannot be read" : "cannot be read (no such file)", error);
    }
    std::string data((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (in.bad()) {
        fail(path, "cannot be read", {});
    }
    return data;
}

void WriteBytes(const std::filesystem::path& path, std::string_view bytes)
{
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) {
        std::error_code error;
        const std::filesystem::path folder = path.parent_path().empty() ? "." : path.parent_path();
        const bool there = std::filesystem::is_directory(folder, error);
        fail(path, there ? "cannot be written" : "cannot be written (no such folder)", error);
    }
    out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
    out.close();
    if (!out) {
        fail(path, "cannot be written", {});
    }
}

std::string EncodeField(std::int64_t value, int width)
{
    if (value < 0) {
        throw std::out_of_range(std::to_string(value) + " does not fit " + std::to_string(width) + " byte(s)");
    }
    return EncodeEoNumber(static_cast<std::uint64_t>(value), width);
}

std::int64_t DecodeField(std::string_view bytes)
{
    return static_cast<std::int64_t>(DecodeEoNumber(bytes));
}

std::int64_t FieldMax(int width)
{
    return static_cast<std::int64_t>(EoNumberMax(width));
}

} // namespace verity::tools::world
