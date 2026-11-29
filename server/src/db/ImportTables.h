// The two tables of verity-dbtool import-eoserv (docs/server/EOSERV_IMPORT.md 2.3, 8.4; SCHEMA.md): neither is the
// original's, and the original's units never read them.
//   endl_import_passwords  the carried passwords of imported accounts, until each account's first login
//                          (ADAPTATIONS.md A-IMPORTPW): verity-server reads it once at start-up, never again
//   endl_import_runs       which import filled the database (idempotency); only the import reads it
#pragma once

#include "db/Database.h"

#include <string>
#include <vector>

namespace verity::db {

inline constexpr const char* kImportPasswordsTable = "endl_import_passwords";
inline constexpr const char* kImportRunsTable = "endl_import_runs";

// Creates both tables when they are missing (the same DDL on SQLite and MySQL).
void CreateImportTables(Connection& c);
bool HasImportPasswordsTable(Connection& c);
bool HasImportRunsTable(Connection& c);

struct ImportedPasswordRow {
    long long ident = 0;
    std::string account;
    std::string scheme;
    std::string salt;
    std::string stored;
};

// What verity-server does at start-up under argon2id: deletes the rows of accounts that already have a
// password_hash (their first login is done), then returns the rest. Empty when the table is not there.
std::vector<ImportedPasswordRow> TakeImportedPasswords(Connection& c);

struct ImportRun {
    long long runId = 0;
    std::string source;
    std::string fingerprint; // hex, without "sha256:"
    std::string phase;       // "done"
};

// The finished runs recorded in endl_import_runs (none when the table is not there).
std::vector<ImportRun> ImportRuns(Connection& c);
void RecordImportRun(Connection& c, const std::string& source, const std::string& fingerprintHex, long long started,
                     long long finished);

} // namespace verity::db
