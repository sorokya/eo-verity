#include "tools/import/Boards.h"

namespace verity::import {

namespace {

constexpr char kBreak = static_cast<char>(255); // Constants.h EO_BREAK_BYTE

// The original's EncodeNumber (Constants.h DEFINE_ENCODE_NUMBER): base 253, each digit + 1, lowest first, padded
// with 254 to `width`; a number too big for `width` takes more bytes.
std::string encodeNumber(std::size_t value, std::size_t width)
{
    std::string out;
    do {
        out += static_cast<char>(value % 253 + 1);
        value /= 253;
    } while (value > 0);
    while (out.size() < width) {
        out += static_cast<char>(254);
    }
    return out;
}

// BuildBoardData
std::string boardData(const std::vector<BoardPost>& posts)
{
    std::string result = encodeNumber(posts.size(), 2) + kBreak;
    std::string text;
    for (const BoardPost& post : posts) {
        text += post.poster + post.subject + post.message;
        for (const std::string* part : {&post.poster, &post.subject, &post.message}) {
            result += encodeNumber(part->size(), 2) + kBreak;
        }
    }
    return result + text;
}

} // namespace

std::string BoardsFileBytes(const Boards& boards)
{
    std::string lengths;
    std::string contents;
    for (const auto& posts : boards) {
        const std::string data = boardData(posts);
        lengths += encodeNumber(data.size(), 4);
        contents += data;
    }
    return lengths + contents;
}

bool IsEmptyBoardsFile(const std::string& bytes)
{
    return bytes == BoardsFileBytes(Boards{});
}

} // namespace verity::import
