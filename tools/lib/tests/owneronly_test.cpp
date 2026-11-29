#include "verity/tools/OwnerOnlyFile.h"

#include "test_folder.h"

#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>

namespace {

namespace fs = std::filesystem;

// The check is real: a file made the ordinary way takes its folder's access rules (on Windows the temporary folder's
// inherited entries, SYSTEM and Administrators among them; on POSIX the umask's group and other bits) and is not
// owner-only; one WriteOwnerOnlyFile made is, also when it replaces an ordinary one.
TEST(OwnerOnlyFile, OnlyAFileItWroteIsOwnerOnly)
{
    const verity::tools::test::Folder dir;
    const fs::path plain = dir.write("plain.txt", "x\n");
#if !defined(_WIN32)
    fs::permissions(plain, fs::perms::group_read | fs::perms::others_read, fs::perm_options::add);
#endif
    EXPECT_FALSE(verity::tools::IsOwnerOnlyFile(plain.string()));
    verity::tools::WriteOwnerOnlyFile(plain.string(), "secret\n", false);
    EXPECT_TRUE(verity::tools::IsOwnerOnlyFile(plain.string()));
    std::ifstream in(plain);
    std::string line;
    std::getline(in, line);
    EXPECT_EQ(line, "secret");
    in.close();
    EXPECT_THROW(verity::tools::WriteOwnerOnlyFile(plain.string(), "other\n", true), std::runtime_error);
    EXPECT_FALSE(verity::tools::IsOwnerOnlyFile((dir.path() / "missing").string()));
}

} // namespace
