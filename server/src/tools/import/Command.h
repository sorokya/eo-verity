// The import commands of verity-dbtool (docs/server/EOSERV_IMPORT.md 8 and 9): setup, import-eoserv and
// set-password. Each returns its exit code (8.6) and never prompts.
#pragma once

#include <iosfwd>
#include <string>
#include <vector>

namespace verity::import {

// Everything the commands need from the outside, so the tests can give their own.
struct Context {
    std::string version;      // VERITY_VERSION
    std::string sqliteSchema; // server/sql/schema.sqlite.sql
    std::ostream* out = nullptr;
    std::ostream* err = nullptr;
    std::istream* in = nullptr; // set-password's stdin
};

// verity-dbtool import-eoserv ... (args without the command name)
int ImportEoserv(const std::vector<std::string>& args, const Context& context);

// verity-dbtool setup --sqlite PATH [--check]: a new database as init makes it, with the import tables; a database
// that is there already is checked and left as it is (exit 0 when it is ready, 4 when it is not).
int Setup(const std::vector<std::string>& args, const Context& context);

// verity-dbtool set-password (<db.sqlite> | --config FILE) <account>: the account's password_hash from a password
// read from stdin (its first line) or from the file VERITY_SET_PASSWORD_FILE names; never from an argument. The
// password takes the original's rule (lower case, 21 characters dropped), as every argon2id password does. Its
// carried password, if any, goes.
int SetPassword(const std::vector<std::string>& args, const Context& context);

// ban-account and unban-account: endl_accounts.banned = 1 or 0, the original's permanent account ban (the login
// refuses banned > 0). Refused while the target shows a running server (a character online).
int BanAccount(const std::vector<std::string>& args, const Context& context, bool ban);

} // namespace verity::import
