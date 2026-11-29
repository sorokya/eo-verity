// Files only their owner may read: the secrets, reports and databases verity-dbtool writes (a generated database
// password; an import report, which names accounts; a backup, a staging or a scratch database, which hold accounts,
// password values and e-mail addresses). On POSIX the file is made with mode 0600. On Windows, where a mode means
// nothing, it is made with a protected DACL (no inherited entries) that allows the current user alone. Either way it
// is owner-only from the moment it exists, before a byte is in it.
#pragma once

#include <string>

namespace verity::tools {

// Writes `bytes` to `path` as a file only the current user can read or write. With `mustBeNew`, a file that is there
// is an error and is left as it is; without it, one that is there is replaced (deleted, then made anew, so it never
// keeps an old file's access rules). A write that fails deletes the file it made, so no part of it stays. Throws
// std::runtime_error.
void WriteOwnerOnlyFile(const std::string& path, const std::string& bytes, bool mustBeNew);

// Makes `path` a new, empty file only the current user can read or write, for a program that then fills it (SQLite,
// VACUUM INTO, a stream: none of them changes an existing file's access rules). A file that is there is an error.
void CreateOwnerOnlyFile(const std::string& path);

// True when `path` is readable by its owner alone: POSIX, no group or other bits; Windows, a protected DACL whose
// every allowing entry is the current user's.
bool IsOwnerOnlyFile(const std::string& path);

} // namespace verity::tools
