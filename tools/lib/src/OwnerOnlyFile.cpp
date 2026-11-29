#include "verity/tools/OwnerOnlyFile.h"

#include <algorithm>
#include <filesystem>
#include <stdexcept>
#include <vector>

#if defined(_WIN32)
#include <windows.h>

#include <aclapi.h>
#else
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

namespace verity::tools {

namespace fs = std::filesystem;

#if defined(_WIN32)
namespace {

// The current user's SID, in a buffer the caller keeps.
std::vector<unsigned char> currentUser()
{
    HANDLE token = nullptr;
    if (OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token) == 0) {
        throw std::runtime_error("cannot read the current user's token");
    }
    DWORD size = 0;
    GetTokenInformation(token, TokenUser, nullptr, 0, &size);
    std::vector<unsigned char> buffer(size);
    const BOOL ok = GetTokenInformation(token, TokenUser, buffer.data(), size, &size);
    CloseHandle(token);
    if (ok == 0) {
        throw std::runtime_error("cannot read the current user's token");
    }
    return buffer;
}

PSID sidOf(std::vector<unsigned char>& user)
{
    return reinterpret_cast<TOKEN_USER*>(user.data())->User.Sid;
}

// A new file at `where`, owner-only from its creation (CREATE_NEW: never one that is there), open for writing.
HANDLE createOwnerOnly(const fs::path& where, const std::string& path)
{
    std::vector<unsigned char> user = currentUser();
    PSID sid = sidOf(user);
    // one entry: the current user, every right; protected, so the folder's inherited entries do not apply
    const DWORD aclSize = static_cast<DWORD>(sizeof(ACL) + sizeof(ACCESS_ALLOWED_ACE) + GetLengthSid(sid));
    std::vector<unsigned char> aclBuffer(aclSize);
    auto* acl = reinterpret_cast<PACL>(aclBuffer.data());
    SECURITY_DESCRIPTOR descriptor{};
    if (InitializeAcl(acl, aclSize, ACL_REVISION) == 0 ||
        AddAccessAllowedAce(acl, ACL_REVISION, FILE_ALL_ACCESS, sid) == 0 ||
        InitializeSecurityDescriptor(&descriptor, SECURITY_DESCRIPTOR_REVISION) == 0 ||
        SetSecurityDescriptorDacl(&descriptor, TRUE, acl, FALSE) == 0 ||
        SetSecurityDescriptorControl(&descriptor, SE_DACL_PROTECTED, SE_DACL_PROTECTED) == 0) {
        throw std::runtime_error("cannot make an owner-only access list for " + path);
    }
    SECURITY_ATTRIBUTES attributes{sizeof(SECURITY_ATTRIBUTES), &descriptor, FALSE};
    HANDLE file =
        CreateFileW(where.wstring().c_str(), GENERIC_WRITE, 0, &attributes, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        std::error_code ec;
        throw std::runtime_error(fs::exists(where, ec) ? path + " exists already" : "cannot create " + path);
    }
    return file;
}

} // namespace

void WriteOwnerOnlyFile(const std::string& path, const std::string& bytes, bool mustBeNew)
{
    const fs::path where(path);
    std::error_code ec;
    if (fs::exists(where, ec)) {
        if (mustBeNew) {
            throw std::runtime_error(path + " exists already");
        }
        fs::remove(where);
    }
    HANDLE file = createOwnerOnly(where, path);
    std::size_t done = 0;
    bool ok = true;
    while (ok && done < bytes.size()) {
        DWORD wrote = 0;
        const auto chunk = static_cast<DWORD>(std::min<std::size_t>(bytes.size() - done, 1U << 20U));
        ok = WriteFile(file, bytes.data() + done, chunk, &wrote, nullptr) != 0;
        done += wrote;
    }
    ok = CloseHandle(file) != 0 && ok;
    if (!ok) {
        fs::remove(where, ec); // the file this call made: no part of it stays
        throw std::runtime_error("cannot write " + path);
    }
}

void CreateOwnerOnlyFile(const std::string& path)
{
    CloseHandle(createOwnerOnly(fs::path(path), path));
}

bool IsOwnerOnlyFile(const std::string& path)
{
    PACL dacl = nullptr;
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    const std::wstring wide = fs::path(path).wstring();
    if (GetNamedSecurityInfoW(wide.c_str(), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, nullptr, nullptr, &dacl, nullptr,
                              &descriptor) != ERROR_SUCCESS) {
        return false;
    }
    std::vector<unsigned char> user = currentUser();
    PSID sid = sidOf(user);
    SECURITY_DESCRIPTOR_CONTROL control = 0;
    DWORD revision = 0;
    bool only = dacl != nullptr && GetSecurityDescriptorControl(descriptor, &control, &revision) != 0 &&
                (control & SE_DACL_PROTECTED) != 0 && dacl->AceCount > 0;
    for (DWORD i = 0; only && i < dacl->AceCount; ++i) {
        void* ace = nullptr;
        if (GetAce(dacl, i, &ace) == 0) {
            only = false;
            break;
        }
        const auto* header = static_cast<ACE_HEADER*>(ace);
        if (header->AceType == ACCESS_ALLOWED_ACE_TYPE) {
            auto* allowed = static_cast<ACCESS_ALLOWED_ACE*>(ace);
            only = EqualSid(reinterpret_cast<PSID>(&allowed->SidStart), sid) != 0;
        }
    }
    LocalFree(descriptor);
    return only;
}

#else

namespace {

// A new file at `path`, mode 0600 from its creation (O_EXCL: never one that is there), open for writing.
int createOwnerOnly(const std::string& path)
{
    const int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, S_IRUSR | S_IWUSR);
    if (fd < 0) {
        throw std::runtime_error(fs::exists(path) ? path + " exists already" : "cannot create " + path);
    }
    if (::fchmod(fd, S_IRUSR | S_IWUSR) != 0) { // the umask can only narrow it; set it exactly
        ::close(fd);
        ::unlink(path.c_str());
        throw std::runtime_error("cannot make " + path + " owner-only");
    }
    return fd;
}

} // namespace

void WriteOwnerOnlyFile(const std::string& path, const std::string& bytes, bool mustBeNew)
{
    if (!mustBeNew) {
        std::error_code ignored;
        fs::remove(path, ignored);
    }
    const int fd = createOwnerOnly(path);
    bool ok = true;
    std::size_t done = 0;
    while (ok && done < bytes.size()) {
        const ssize_t wrote = ::write(fd, bytes.data() + done, bytes.size() - done);
        ok = wrote > 0;
        done += ok ? static_cast<std::size_t>(wrote) : 0;
    }
    ok = (::close(fd) == 0) && ok;
    if (!ok) {
        ::unlink(path.c_str()); // the file this call made: no part of it stays
        throw std::runtime_error("cannot write " + path);
    }
}

void CreateOwnerOnlyFile(const std::string& path)
{
    if (::close(createOwnerOnly(path)) != 0) {
        ::unlink(path.c_str());
        throw std::runtime_error("cannot create " + path);
    }
}

bool IsOwnerOnlyFile(const std::string& path)
{
    struct stat st{};
    return ::stat(path.c_str(), &st) == 0 && (st.st_mode & (S_IRWXG | S_IRWXO)) == 0;
}

#endif

} // namespace verity::tools
