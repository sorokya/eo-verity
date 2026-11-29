#include "tools/world/Number.h"

namespace verity::tools::world {

std::int64_t MaxNumber(int width)
{
    std::int64_t limit = 1;
    for (int i = 0; i < width; ++i) {
        limit *= kNumberBase;
    }
    return limit - 1;
}

std::string EncodeNumber(std::int64_t value, int width)
{
    if (value < 0 || value > MaxNumber(width)) {
        throw NumberRangeError(std::to_string(value) + " does not fit " + std::to_string(width) + " byte(s)");
    }
    std::string out;
    for (int i = 0; i < width; ++i) {
        if (value > 0 || i == 0) {
            out += static_cast<char>(value % kNumberBase + 1);
            value /= kNumberBase;
        } else {
            out += static_cast<char>(kNumberEmpty);
        }
    }
    return out;
}

std::int64_t DecodeNumber(std::string_view data)
{
    std::int64_t value = 0;
    std::int64_t scale = 1;
    for (const char byte : data) {
        const auto digit = static_cast<unsigned char>(byte);
        if (digit == kNumberEmpty || digit == 0) {
            break;
        }
        value += (digit - 1) * scale;
        scale *= kNumberBase;
    }
    return value;
}

} // namespace verity::tools::world
