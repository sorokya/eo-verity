#include "db/ImportTables.h"

#include "db/PasswordStore.h"

namespace verity::db {

namespace {

bool hasTable(Connection& c, const char* table)
{
    try {
        c.query(std::string("SELECT 1 FROM ") + table + " LIMIT 1");
        return true;
    } catch (const Error&) {
        return false;
    }
}

std::string text(const std::optional<std::string>& v)
{
    return v.value_or("");
}

} // namespace

void CreateImportTables(Connection& c)
{
    if (!HasImportPasswordsTable(c)) {
        c.exec("CREATE TABLE endl_import_passwords (ident_account INT NOT NULL PRIMARY KEY, scheme VARCHAR(16) NOT "
               "NULL, salt VARCHAR(255) NOT NULL DEFAULT '', stored VARCHAR(255) NOT NULL)");
    }
    if (!HasImportRunsTable(c)) {
        c.exec("CREATE TABLE endl_import_runs (run_id INTEGER PRIMARY KEY, source VARCHAR(16), fingerprint CHAR(64), "
               "phase VARCHAR(16), last_ident INT, started BIGINT, finished BIGINT)");
    }
}

bool HasImportPasswordsTable(Connection& c)
{
    return hasTable(c, kImportPasswordsTable);
}

bool HasImportRunsTable(Connection& c)
{
    return hasTable(c, kImportRunsTable);
}

std::vector<ImportedPasswordRow> TakeImportedPasswords(Connection& c)
{
    std::vector<ImportedPasswordRow> rows;
    if (!HasImportPasswordsTable(c) || !HasPasswordHashColumn(c)) {
        return rows;
    }
    c.exec("DELETE FROM endl_import_passwords WHERE ident_account IN (SELECT ident FROM endl_accounts WHERE "
           "password_hash IS NOT NULL AND password_hash <> '')");
    const auto r = c.query("SELECT p.ident_account, a.account, p.scheme, p.salt, p.stored FROM endl_import_passwords "
                           "p JOIN endl_accounts a ON a.ident = p.ident_account ORDER BY p.ident_account");
    for (const auto& row : r->rows) {
        ImportedPasswordRow p;
        p.ident = std::stoll(text(row[0]));
        p.account = text(row[1]);
        p.scheme = text(row[2]);
        p.salt = text(row[3]);
        p.stored = text(row[4]);
        rows.push_back(std::move(p));
    }
    return rows;
}

std::vector<ImportRun> ImportRuns(Connection& c)
{
    std::vector<ImportRun> runs;
    if (!HasImportRunsTable(c)) {
        return runs;
    }
    const auto r = c.query("SELECT run_id, source, fingerprint, phase FROM endl_import_runs ORDER BY run_id");
    for (const auto& row : r->rows) {
        runs.push_back(ImportRun{std::stoll(text(row[0])), text(row[1]), text(row[2]), text(row[3])});
    }
    return runs;
}

void RecordImportRun(Connection& c, const std::string& source, const std::string& fingerprintHex, long long started,
                     long long finished)
{
    c.exec("INSERT INTO endl_import_runs (source, fingerprint, phase, last_ident, started, finished) VALUES (" +
           MysqlLiteral(source, FieldKind::Text) + "," + MysqlLiteral(fingerprintHex, FieldKind::Text) + ",'done',0," +
           std::to_string(started) + "," + std::to_string(finished) + ")");
}

} // namespace verity::db
