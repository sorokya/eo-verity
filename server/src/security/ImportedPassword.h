// Passwords carried from another server (ADAPTATIONS.md A-IMPORTPW, docs/server/EOSERV_IMPORT.md 2.3): the value
// verity-dbtool import-eoserv keeps in endl_import_passwords, and its check at the player's next login against the
// password as typed. Nothing here logs a password, a hash or a salt.
//
// eoserv-sha256: EOSERV and etheos (password_version 1) store hex(SHA-256(PasswordSalt + lower(username) +
//   password)). A bare SHA-256 is too fast to keep, so the import keeps Argon2id(that hex) instead; the check
//   rebuilds the hex from the typed password and verifies it against the Argon2id string.
#pragma once

#include "security/Password.h"

#include <string>

namespace verity::security {

inline constexpr const char* kSchemeEoservSha256 = "eoserv-sha256";

// The lower-case hex SHA-256 of `bytes`.
std::string Sha256Hex(const std::string& bytes);

// True when `value` is what EOSERV stores: 64 lower- or upper-case hex digits.
bool IsSha256Hex(const std::string& value);

// What the import stores for an EOSERV SHA-256 value: Argon2id of its lower-case hex, with `policy`'s parameters.
std::string WrapEoservSha256(const std::string& sha256Hex, const PasswordPolicy& policy);

// True when `typed` (the password as the player typed it, before the original's sanitising) is the one the source
// server stored. `account` is the account name (EOSERV hashes it in lower case). Unknown schemes are false.
bool VerifyImported(const std::string& scheme, const std::string& salt, const std::string& stored,
                    const std::string& account, const std::string& typed);

} // namespace verity::security
