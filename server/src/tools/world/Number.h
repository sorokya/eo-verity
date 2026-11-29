// The original's numbers in its files: base 253, each digit + 1, the unused digits 254 (EO_EncodeNumber), read back
// as DecodeNumber reads them (a 254, or a 0, ends the number).
#pragma once

#include <cstdint>
#include <stdexcept>
#include <string>
#include <string_view>

namespace verity::tools::world {

inline constexpr std::int64_t kNumberBase = 253;
inline constexpr unsigned char kNumberEmpty = 254;

// A value that does not fit its field: "{value} does not fit {width} byte(s)".
class NumberRangeError : public std::range_error {
public:
    using std::range_error::range_error;
};

// The largest value a field of `width` (1 to 4) bytes holds: every digit 252.
std::int64_t MaxNumber(int width);

// EO_EncodeNumber(value, width). Throws NumberRangeError when value is below 0 or over MaxNumber(width).
std::string EncodeNumber(std::int64_t value, int width);

// DecodeNumber: the digits in order; a 254 (or a 0) ends the number.
std::int64_t DecodeNumber(std::string_view data);

} // namespace verity::tools::world
