#include "security/ImportedPassword.h"

#include "security/Password.h"

extern "C" {
#include "crypt_blowfish.h"
}

#include <sodium.h>

#include <array>
#include <cctype>
#include <cstring>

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

bool IsBcrypt(const std::string& value)
{
    // $2?$NN$ and 53 characters of bcrypt's base64 (22 of salt, 31 of hash): 60 in all.
    if (value.size() != 60 || value.compare(0, 2, "$2") != 0 || value[3] != '$' || value[6] != '$') {
        return false;
    }
    if (value[2] != 'a' && value[2] != 'b' && value[2] != 'y') {
        return false;
    }
    if (std::isdigit(static_cast<unsigned char>(value[4])) == 0 ||
        std::isdigit(static_cast<unsigned char>(value[5])) == 0) {
        return false;
    }
    const int cost = ((value[4] - '0') * 10) + (value[5] - '0');
    if (cost < 4 || cost > 31) {
        return false;
    }
    for (std::size_t i = 7; i < value.size(); ++i) {
        const char c = value[i];
        if (std::isalnum(static_cast<unsigned char>(c)) == 0 && c != '.' && c != '/') {
            return false;
        }
    }
    return true;
}

bool BcryptCarries(const std::string& salt, const std::string& name)
{
    return salt.size() + name.size() < kBcryptInputBytes;
}

bool VerifyBcrypt(const std::string& stored, const std::string& input)
{
    if (!IsBcrypt(stored)) {
        return false;
    }
    // libbcrypt's bcrypt_checkpw: crypt_blowfish over the input as a C string, compared with the stored value. The
    // input is read up to its first NUL, as the source server read it.
    std::array<char, 64> out{};
    if (_crypt_blowfish_rn(input.c_str(), stored.c_str(), out.data(), static_cast<int>(out.size())) == nullptr) {
        return false;
    }
    const std::string made(out.data(), ::strnlen(out.data(), out.size()));
    const bool same = ConstantTimeEquals(made, stored);
    sodium_memzero(out.data(), out.size());
    return same;
}

bool IsArgon2idPhc(const std::string& value)
{
    // $argon2id$v=19$m=M,t=T,p=P$salt$hash: libsodium reads version 19 only, and checks the parameters itself.
    static const std::string prefix = "$argon2id$v=19$m=";
    if (value.compare(0, prefix.size(), prefix) != 0) {
        return false;
    }
    std::size_t dollars = 0;
    for (const char c : value) {
        dollars += c == '$' ? 1U : 0U;
    }
    return dollars == 5 && value.back() != '$';
}

bool VerifyImported(const std::string& scheme, const std::string& salt, const std::string& stored,
                    const std::string& account, const std::string& typed)
{
    if (scheme == kSchemeEoservSha256) {
        // EOSERV World::LoginCheck: sha256(PasswordSalt + username + password), the username in lower case.
        return Verify(stored, Sha256Hex(salt + lower(account) + typed));
    }
    if (scheme == kSchemeEtheosBcrypt) {
        // etheos LoginManager::CheckLoginAsync: bcrypt over Hasher::SaltPassword(PasswordSalt, username, password),
        // the username in lower case as the login handler passes it.
        return VerifyBcrypt(stored, salt + lower(account) + typed);
    }
    if (scheme == kSchemeReoservArgon2id) {
        // REOSERV validate_password: Argon2id over username + password, the username as REOSERV stored it (`salt`).
        return IsArgon2idPhc(stored) && Verify(stored, salt + typed);
    }
    return false;
}

} // namespace verity::security
