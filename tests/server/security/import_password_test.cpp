// ADAPTATIONS.md A-IMPORTPW, docs/server/EOSERV_IMPORT.md 2.3: the EOSERV SHA-256 value, wrapped in Argon2id at
// import, and its check against the password as typed.
#include "security/ImportedPassword.h"
#include "security/Password.h"

#include <gtest/gtest.h>

#include <cctype>
#include <string>

namespace {

using verity::security::PasswordPolicy;
using verity::security::Scheme;
namespace security = verity::security;

PasswordPolicy fast()
{
    PasswordPolicy p;
    p.scheme = Scheme::Argon2id;
    p.memoryKib = 8192;
    p.iterations = 1;
    return p;
}

// What EOSERV stores for `password` (World::LoginCheck: sha256(PasswordSalt + username + password)).
std::string eoservValue(const std::string& salt, const std::string& username, const std::string& password)
{
    return security::Sha256Hex(salt + username + password);
}

TEST(ImportedPassword, Sha256HexIsTheStandardDigestInLowerCase)
{
    // FIPS 180-2's test vectors
    EXPECT_EQ(security::Sha256Hex(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    EXPECT_EQ(security::Sha256Hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
}

TEST(ImportedPassword, OnlyAHexDigestIsTakenAsAnEoservValue)
{
    EXPECT_TRUE(security::IsSha256Hex(security::Sha256Hex("x")));
    EXPECT_TRUE(security::IsSha256Hex("BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD"));
    EXPECT_FALSE(security::IsSha256Hex("abc"));
    EXPECT_FALSE(security::IsSha256Hex(std::string(64, 'g')));
}

TEST(ImportedPassword, TheWrappedValueHoldsNoFastHash)
{
    const std::string value = eoservValue("ChangeMe", "alice", "Secret#1");
    const std::string wrapped = security::WrapEoservSha256(value, fast());
    EXPECT_EQ(wrapped.rfind("$argon2id$", 0), 0U);
    EXPECT_EQ(wrapped.find(value), std::string::npos);
}

TEST(ImportedPassword, TheTypedPasswordIsCheckedAsTypedWithTheSaltAndTheLowerCaseName)
{
    const std::string stored = security::WrapEoservSha256(eoservValue("pepper", "alice", "Secret#1"), fast());
    EXPECT_TRUE(security::VerifyImported("eoserv-sha256", "pepper", stored, "alice", "Secret#1"));
    EXPECT_TRUE(security::VerifyImported("eoserv-sha256", "pepper", stored, "ALICE", "Secret#1"));
    // EOSERV passwords are case-sensitive and keep every character: the original's sanitised form is not the one
    EXPECT_FALSE(security::VerifyImported("eoserv-sha256", "pepper", stored, "alice", "secret1"));
    EXPECT_FALSE(security::VerifyImported("eoserv-sha256", "pepper", stored, "alice", "secret#1"));
    EXPECT_FALSE(security::VerifyImported("eoserv-sha256", "other", stored, "alice", "Secret#1"));
    EXPECT_FALSE(security::VerifyImported("eoserv-sha256", "pepper", stored, "bob", "Secret#1"));
}

TEST(ImportedPassword, AnUpperCaseStoredDigestWrapsLikeItsLowerCase)
{
    std::string value = eoservValue("s", "alice", "pw1234");
    for (char& c : value) {
        c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    }
    const std::string stored = security::WrapEoservSha256(value, fast());
    EXPECT_TRUE(security::VerifyImported("eoserv-sha256", "s", stored, "alice", "pw1234"));
}

TEST(ImportedPassword, AnUnknownSchemeNeverMatches)
{
    const std::string stored = security::WrapEoservSha256(eoservValue("s", "a", "b"), fast());
    EXPECT_FALSE(security::VerifyImported("etheos-bcrypt", "s", stored, "a", "b"));
    EXPECT_FALSE(security::VerifyImported("", "s", stored, "a", "b"));
}

} // namespace
