#include "verity/tools/Fingerprint.h"

#include <gtest/gtest.h>

#include <optional>
#include <stdexcept>
#include <string>

namespace {

using verity::tools::Fingerprint;
using verity::tools::Sha256;
using verity::tools::Sha256Hex;

TEST(Sha256, KnownDigests)
{
    EXPECT_EQ(Sha256Hex(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
    EXPECT_EQ(Sha256Hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
}

TEST(Sha256, PiecesHashAsTheWhole)
{
    Sha256 sha;
    sha.update("a");
    sha.update("");
    sha.update(std::string("b\0c", 3));
    EXPECT_EQ(sha.hex(), Sha256Hex(std::string("ab\0c", 4)));
    EXPECT_THROW(sha.update("more"), std::logic_error);
}

TEST(Fingerprint, EachPieceCarriesItsLength)
{
    Fingerprint f;
    f.table("accounts");
    f.column("username");
    f.column("password");
    f.row();
    f.value(std::string("alice"));
    f.value(std::nullopt);
    EXPECT_EQ(f.finish("kind=eoserv;"),
              "sha256:" + Sha256Hex("T8:accountsC8:usernameC8:passwordRV5:aliceNOkind=eoserv;"));
}

} // namespace
