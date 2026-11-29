#include "security/ImportedPassword.h"

#include <sodium.h>

#include <array>
#include <cctype>

namespace verity::security {

std::string Sha256Hex(const std::string& bytes)
{
    static const char* const hex = "0123456789abcdef";
    std::array<unsigned char, crypto_hash_sha256_BYTES> digest{};
    crypto_hash_sha256(digest.data(), reinterpret_cast<const unsigned char*>(bytes.data()), bytes.size());
    std::string out;
    out.reserve(digest.size() * 2);
    for (const unsigned char b : digest) {
        out += hex[b >> 4U];
        out += hex[b & 0x0FU];
    }
    return out;
}

bool IsSha256Hex(const std::string& value)
{
    if (value.size() != 64) {
        return false;
    }
    for (const char c : value) {
        if (std::isxdigit(static_cast<unsigned char>(c)) == 0) {
            return false;
        }
    }
    return true;
}

namespace {

std::string lower(std::string s)
{
    for (char& c : s) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

} // namespace

std::string WrapEoservSha256(const std::string& sha256Hex, const PasswordPolicy& policy)
{
    return Hash(lower(sha256Hex), policy);
}

bool VerifyImported(const std::string& scheme, const std::string& salt, const std::string& stored,
                    const std::string& account, const std::string& typed)
{
    if (scheme == kSchemeEoservSha256) {
        // EOSERV World::LoginCheck: sha256(PasswordSalt + username + password), the username in lower case.
        return Verify(stored, Sha256Hex(salt + lower(account) + typed));
    }
    return false;
}

} // namespace verity::security
