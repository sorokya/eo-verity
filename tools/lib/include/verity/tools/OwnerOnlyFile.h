// Files only their owner may read: the secrets and reports verity-dbtool writes (a generated database password; an
// import report, which names accounts). On POSIX the file is made with mode 0600. On Windows, where a mode means
// nothing, it is made with a protected DACL (no inherited entries) that allows the current user alone.
#pragma once

#include <string>

namespace verity::tools {

// Writes `bytes` to `path` as a file only the current user can read or write. With `mustBeNew`, a file that is there
// is an error and is left as it is; without it, one that is there is replaced (deleted, then made anew, so it never
// keeps an old file's access rules). Throws std::runtime_error.
void WriteOwnerOnlyFile(const std::string& path, const std::string& bytes, bool mustBeNew);

// True when `path` is readable by its owner alone: POSIX, no group or other bits; Windows, a protected DACL whose
// every allowing entry is the current user's.
bool IsOwnerOnlyFile(const std::string& path);

} // namespace verity::tools
