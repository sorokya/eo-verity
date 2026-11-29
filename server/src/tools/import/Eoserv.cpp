#include "tools/import/Eoserv.h"

#include "db/PasswordStore.h"
#include "security/ImportedPassword.h"
#include "tools/import/Json.h"

#include <algorithm>
#include <cctype>
#include <ctime>
#include <fstream>
#include <set>
#include <sstream>
#include <stdexcept>

namespace verity::import {

namespace {

// ---- values ------------------------------------------------------------------------------------------------------

std::string lower(std::string s)
{
    for (char& c : s) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

std::string trim(const std::string& s)
{
    const std::size_t a = s.find_first_not_of(" \t\r\n");
    if (a == std::string::npos) {
        return "";
    }
    return s.substr(a, s.find_last_not_of(" \t\r\n") - a + 1);
}

// The original's _ci comparison key (SCHEMA.md): case and trailing spaces ignored.
std::string nameKey(const std::string& s)
{
    std::string k = lower(s);
    while (!k.empty() && k.back() == ' ') {
        k.pop_back();
    }
    return k;
}

long long toInt(const Value& v, long long otherwise = 0)
{
    if (!v || v->empty()) {
        return otherwise;
    }
    try {
        std::size_t used = 0;
        const long long n = std::stoll(*v, &used);
        return n;
    } catch (const std::exception&) {
        return otherwise;
    }
}

std::string toText(const Value& v)
{
    return v ? *v : std::string();
}

Value text(const std::string& s)
{
    return Value(s);
}

Value number(long long n)
{
    return Value(std::to_string(n));
}

// A Unix time as the DATE the original writes ("YYYY-MM-DD", UTC).
Value date(long long unixTime)
{
    if (unixTime <= 0) {
        return std::nullopt;
    }
    const auto t = static_cast<std::time_t>(unixTime);
    std::tm tm{};
#if defined(_WIN32)
    gmtime_s(&tm, &t);
#else
    gmtime_r(&t, &tm);
#endif
    char buf[16];
    std::strftime(buf, sizeof buf, "%Y-%m-%d", &tm);
    return Value(std::string(buf));
}

// ---- text: Windows-1252, the client's code page (3.1) -------------------------------------------------------------

// The Windows-1252 byte of a code point, or -1.
int cp1252Of(unsigned code)
{
    if (code < 0x80 || (code >= 0xA0 && code <= 0xFF)) {
        return static_cast<int>(code);
    }
    static const std::pair<unsigned, int> specials[] = {
        {0x20AC, 0x80}, {0x201A, 0x82}, {0x0192, 0x83}, {0x201E, 0x84}, {0x2026, 0x85}, {0x2020, 0x86}, {0x2021, 0x87},
        {0x02C6, 0x88}, {0x2030, 0x89}, {0x0160, 0x8A}, {0x2039, 0x8B}, {0x0152, 0x8C}, {0x017D, 0x8E}, {0x2018, 0x91},
        {0x2019, 0x92}, {0x201C, 0x93}, {0x201D, 0x94}, {0x2022, 0x95}, {0x2013, 0x96}, {0x2014, 0x97}, {0x02DC, 0x98},
        {0x2122, 0x99}, {0x0161, 0x9A}, {0x203A, 0x9B}, {0x0153, 0x9C}, {0x017E, 0x9E}, {0x0178, 0x9F}};
    for (const auto& [u, b] : specials) {
        if (u == code) {
            return b;
        }
    }
    return -1;
}

// UTF-8 to Windows-1252; a character with no Windows-1252 form (or a broken sequence) becomes '?'.
std::string fromUtf8(const std::string& s, bool& unmappable)
{
    std::string out;
    std::size_t i = 0;
    while (i < s.size()) {
        const auto b = static_cast<unsigned char>(s[i]);
        unsigned code = 0;
        std::size_t len = 0;
        if (b < 0x80) {
            code = b;
            len = 1;
        } else if ((b & 0xE0U) == 0xC0U) {
            code = b & 0x1FU;
            len = 2;
        } else if ((b & 0xF0U) == 0xE0U) {
            code = b & 0x0FU;
            len = 3;
        } else if ((b & 0xF8U) == 0xF0U) {
            code = b & 0x07U;
            len = 4;
        }
        bool ok = len > 0 && i + len <= s.size();
        for (std::size_t k = 1; ok && k < len; ++k) {
            const auto c = static_cast<unsigned char>(s[i + k]);
            ok = (c & 0xC0U) == 0x80U;
            code = (code << 6U) | (c & 0x3FU);
        }
        const int mapped = ok ? cp1252Of(code) : -1;
        if (mapped < 0) {
            out += '?';
            unmappable = true;
            i += ok ? len : 1;
            continue;
        }
        out += static_cast<char>(mapped);
        i += len;
    }
    return out;
}

// ---- the conversion ----------------------------------------------------------------------------------------------

class Converter {
public:
    Converter(const Source& source, const Options& options, Report& report)
        : source_(source), options_(options), report_(report)
    {
    }

    Converted run()
    {
        guilds();
        accounts();
        bans();
        characters();
        notCarriedTables();
        return std::move(out_);
    }

private:
    // A source text in the client's code page; `table`/`key`/`field` name it in an issue.
    std::string clientText(const Value& v, const std::string& table, const std::string& key, const std::string& field)
    {
        std::string s = toText(v);
        if (source_.textEncoding == "utf-8") {
            bool unmappable = false;
            s = fromUtf8(s, unmappable);
            if (unmappable) {
                issue("text_unmappable", table, key, field, "a character with no Windows-1252 form became '?'");
            }
        }
        return s;
    }

    // `s` held to the original's column width; a longer value is cut and reported.
    std::string fit(const std::string& s, std::size_t width, const std::string& table, const std::string& key,
                    const std::string& field)
    {
        if (s.size() <= width) {
            return s;
        }
        issue("text_truncated", table, key, field,
              std::to_string(s.size()) + " characters; the original's column holds " + std::to_string(width));
        return s.substr(0, width);
    }

    long long clamp(long long v, long long low, long long high, const std::string& table, const std::string& key,
                    const std::string& field, const char* code = "value_clamped")
    {
        if (v >= low && v <= high) {
            return v;
        }
        const long long used = v < low ? low : high;
        issue(code, table, key, field, "source value " + std::to_string(v) + ", value used " + std::to_string(used));
        return used;
    }

    void issue(const std::string& code, const std::string& table, const std::string& key, const std::string& field,
               const std::string& detail, std::vector<std::pair<long long, long long>> lost = {})
    {
        report_.add(Issue{code, table, key, field, detail, std::move(lost)});
    }

    static Value get(const Table& t, const Row& r, const char* column)
    {
        return t.has(column) ? r[t.index(column)] : std::nullopt;
    }

    // -- guilds (1.4)
    void guilds()
    {
        Count& count = report_.counts["guilds"];
        const Table* t = source_.table("guilds");
        if (t == nullptr) {
            return;
        }
        long long ident = 0;
        for (const auto& r : t->rows) {
            ++count.read;
            const std::string tag = trim(toText(get(*t, r, "tag")));
            const std::string key = "tag=" + tag;
            std::string name = clientText(get(*t, r, "name"), "guilds", key, "name");
            guildNames_[nameKey(tag)] = fit(name, 24, "guilds", key, "name");
            TargetRow row;
            row.emplace_back("ident", number(++ident));
            row.emplace_back("tag", text(fit(tag, 3, "guilds", key, "tag")));
            row.emplace_back("name", text(guildNames_[nameKey(tag)]));
            row.emplace_back("description",
                             text(fit(clientText(get(*t, r, "description"), "guilds", key, "description"), 240,
                                      "guilds", key, "description")));
            row.emplace_back("money", number(clamp(toInt(get(*t, r, "bank")), 0, 2147483647, "guilds", key, "bank")));
            row.emplace_back("signup", date(toInt(get(*t, r, "created"))));
            // EOSERV src/guild.cpp: "r1,r2,...,r9," (the ranks after the founder's)
            std::vector<std::string> ranks;
            std::istringstream parts(clientText(get(*t, r, "ranks"), "guilds", key, "ranks"));
            std::string rank;
            while (std::getline(parts, rank, ',')) {
                ranks.push_back(rank);
            }
            for (int i = 0; i < 9; ++i) {
                const std::string column = "rank" + std::to_string(i + 1);
                const std::string value =
                    static_cast<std::size_t>(i) < ranks.size() ? ranks[static_cast<std::size_t>(i)] : std::string();
                row.emplace_back(column, text(fit(value, 16, "guilds", key, column)));
            }
            out_.guilds.push_back(std::move(row));
            ++count.written;
        }
    }

    // -- accounts (1.2) and their passwords (2.3)
    void accounts()
    {
        Count& count = report_.counts["accounts"];
        const Table* t = source_.table("accounts");
        if (t == nullptr) {
            return;
        }
        std::map<std::string, std::string> seen; // key -> the first name with it
        long long ident = 0;
        for (const auto& r : t->rows) {
            ++count.read;
            const std::string username = toText(get(*t, r, "username"));
            const std::string key = "name=" + username;
            const std::string account =
                OriginalSanitize(clientText(get(*t, r, "username"), "accounts", key, "username"));
            const std::string k = nameKey(account);
            if (account.empty() || seen.count(k) != 0) {
                issue("duplicate_name", "accounts", key, "username",
                      account.empty() ? "the name is empty once the original's rule is applied"
                                      : "the same name as " + seen[k] + " once case and trailing spaces are ignored");
                ++count.skipped;
                continue;
            }
            seen[k] = username;
            ++ident;
            accountIdent_[k] = ident;
            accountCreated_[ident] = toInt(get(*t, r, "created"));
            TargetRow row;
            row.emplace_back("ident", number(ident));
            row.emplace_back("account", text(fit(account, 16, "accounts", key, "username")));
            row.emplace_back("password", text(""));
            row.emplace_back("realname",
                             text(fit(OriginalSanitize(clientText(get(*t, r, "fullname"), "accounts", key, "fullname")),
                                      64, "accounts", key, "fullname")));
            row.emplace_back("location",
                             text(fit(OriginalSanitize(clientText(get(*t, r, "location"), "accounts", key, "location")),
                                      64, "accounts", key, "location")));
            row.emplace_back("email",
                             text(fit(OriginalSanitize(clientText(get(*t, r, "email"), "accounts", key, "email")), 64,
                                      "accounts", key, "email")));
            row.emplace_back("type", text(""));
            row.emplace_back("signup", date(toInt(get(*t, r, "created"))));
            row.emplace_back("lastvisit", date(toInt(get(*t, r, "lastused"))));
            row.emplace_back("serial_c",
                             text(fit(OriginalSanitize(clientText(get(*t, r, "computer"), "accounts", key, "computer")),
                                      32, "accounts", key, "computer")));
            const std::string hdid = trim(toText(get(*t, r, "hdid")));
            row.emplace_back("serial_h", text(fit(hdid, 32, "accounts", key, "hdid")));
            accountsByHdid_[hdid].push_back(account);
            std::string ip = trim(toText(get(*t, r, "lastip")));
            if (ip.empty()) {
                ip = trim(toText(get(*t, r, "regip")));
            }
            row.emplace_back("ipaddress", text(fit(ip, 15, "accounts", key, "lastip")));
            row.emplace_back("banned", number(0));
            out_.accounts.push_back(std::move(row));
            ++count.written;
            password(ident, account, key, *t, r);
        }
    }

    void password(long long ident, const std::string& account, const std::string& key, const Table& t, const Row& r)
    {
        const std::string stored = trim(toText(get(t, r, "password")));
        const long long version = t.has("password_version") ? toInt(get(t, r, "password_version"), 1) : 1;
        // etheos HashFunc: 1 is SHA-256 (EOSERV's only kind), 2 is bcrypt.
        constexpr long long kSha256 = 1;
        constexpr long long kBcrypt = 2;
        std::string why;
        if (options_.seoseCompat) {
            why = "the source server hashed Seose-transformed passwords (SeoseCompat = yes), which is not carried";
        } else if (version == kSha256) {
            if (!security::IsSha256Hex(stored)) {
                why = "the stored value is not a SHA-256 hex digest";
            }
        } else if (version == kBcrypt) {
            if (!security::IsBcrypt(stored)) {
                why = "the stored value is not a bcrypt hash ($2a$, $2b$ or $2y$)";
            } else if (!security::BcryptCarries(options_.salt, account)) {
                why = "PasswordSalt and the account name fill the 72 bytes bcrypt reads, so the source server accepted "
                      "any password for this account";
            }
        } else {
            why = "etheos password_version " + std::to_string(version) + " is not a kind etheos makes";
        }
        if (!why.empty()) {
            issue("password_reset_required", "accounts", key, "password",
                  why + "; set a password with verity-dbtool set-password");
            ++report_.passwords["reset_required"];
            return;
        }
        ImportedPassword p;
        p.ident = ident;
        p.salt = options_.salt;
        if (version == kBcrypt) {
            // Slow and salted already: kept as it is (security/ImportedPassword.h).
            p.scheme = security::kSchemeEtheosBcrypt;
            p.stored = stored;
        } else {
            p.scheme = security::kSchemeEoservSha256;
            p.stored = options_.wrapPasswords ? security::WrapEoservSha256(stored, options_.policy) : std::string();
        }
        ++report_.passwords[p.scheme];
        out_.passwords.push_back(std::move(p));
    }

    // -- bans (1.6)
    void bans()
    {
        Count& count = report_.counts["bans"];
        const Table* t = source_.table("bans");
        if (t == nullptr) {
            return;
        }
        long long ident = 0;
        for (const auto& r : t->rows) {
            ++count.read;
            const Value ipValue = get(*t, r, "ip");
            const Value hdidValue = get(*t, r, "hdid");
            const std::string username = trim(toText(get(*t, r, "username")));
            const std::string setter = trim(toText(get(*t, r, "setter")));
            const long long expires = toInt(get(*t, r, "expires"));
            const bool hasIp = ipValue && !ipValue->empty() && toInt(ipValue) != 0;
            const bool hasHdid = hdidValue && !hdidValue->empty() && toInt(hdidValue) != 0;
            std::string key = username.empty() ? std::string() : "username=" + username;
            if (hasIp) {
                key += std::string(key.empty() ? "" : " ") + "ip=" + dotted(toInt(ipValue));
            }
            if (hasHdid) {
                key += std::string(key.empty() ? "" : " ") + "hdid=" + trim(*hdidValue);
            }
            if (expires != 0) {
                if (expires <= options_.now) {
                    issue("ban_expired_skipped", "bans", key, "expires", "ran out before the import");
                } else {
                    issue("ban_timed_not_carried", "bans", key, "expires",
                          "runs until Unix time " + std::to_string(expires) +
                              "; the original's ban rows have no end date (ban again by hand if wanted)");
                }
                ++count.skipped;
                continue;
            }
            bool carried = false;
            if (!username.empty()) {
                const auto at = accountIdent_.find(nameKey(OriginalSanitize(username)));
                if (at != accountIdent_.end()) {
                    bannedAccounts_.insert(at->second);
                    carried = true;
                }
            }
            if (hasIp) {
                TargetRow row;
                row.emplace_back("ident", number(++ident));
                row.emplace_back("bandate", date(options_.now));
                row.emplace_back("permanent", number(1));
                row.emplace_back("executor", text(fit(OriginalSanitize(setter), 16, "bans", key, "setter")));
                row.emplace_back("ipaddress", text(dotted(toInt(ipValue))));
                row.emplace_back("serial_h", text(hasHdid ? fit(trim(*hdidValue), 32, "bans", key, "hdid") : ""));
                row.emplace_back("reason", text(""));
                out_.banlist.push_back(std::move(row));
                carried = true;
            } else if (hasHdid) {
                const std::string hdid = trim(*hdidValue);
                std::string detail = "hdid " + hdid + ", set by " +
                                     (setter.empty() ? std::string("(nobody named)") : setter) +
                                     ": the original's ban rows need an ip; accounts made from that hdid: ";
                const auto& matching = accountsByHdid_[hdid];
                if (matching.empty()) {
                    detail += "none";
                }
                for (std::size_t i = 0; i < matching.size(); ++i) {
                    detail += (i > 0 ? ", " : "") + matching[i];
                }
                issue("ban_hdid_not_carried", "bans", key, "hdid", detail);
            }
            if (carried) {
                ++count.written;
            } else {
                ++count.skipped;
            }
        }
        for (auto& row : out_.accounts) {
            if (bannedAccounts_.count(std::stoll(*row[0].second)) != 0) {
                for (auto& [column, value] : row) {
                    if (column == "banned") {
                        value = number(1);
                    }
                }
            }
        }
    }

    // EOSERV packs an ip with its first part in the high byte (src/socket.cpp).
    static std::string dotted(long long packed)
    {
        const auto u = static_cast<std::uint32_t>(packed);
        return std::to_string((u >> 24U) & 0xFFU) + "." + std::to_string((u >> 16U) & 0xFFU) + "." +
               std::to_string((u >> 8U) & 0xFFU) + "." + std::to_string(u & 0xFFU);
    }

    // -- characters (1.3)
    void characters()
    {
        Count& count = report_.counts["characters"];
        const Table* t = source_.table("characters");
        if (t == nullptr) {
            return;
        }
        std::map<std::string, std::string> seen;
        std::map<long long, int> perAccount;
        long long ident = 0;
        for (const auto& r : t->rows) {
            ++count.read;
            const std::string sourceName = toText(get(*t, r, "name"));
            const std::string key = "name=" + sourceName;
            const std::string name = OriginalSanitize(clientText(get(*t, r, "name"), "characters", key, "name"));
            const std::string k = nameKey(name);
            const Value accountValue = get(*t, r, "account");
            const auto owner =
                accountValue ? accountIdent_.find(nameKey(OriginalSanitize(*accountValue))) : accountIdent_.end();
            if (owner == accountIdent_.end()) {
                issue("character_orphaned", "characters", key, "account",
                      accountValue ? "its account " + *accountValue + " is not in accounts" : "its account is NULL");
                ++count.skipped;
                continue;
            }
            if (name.empty() || seen.count(k) != 0) {
                issue("duplicate_name", "characters", key, "name",
                      name.empty() ? "the name is empty once the original's rule is applied"
                                   : "the same name as " + seen[k] + " once case and trailing spaces are ignored");
                ++count.skipped;
                continue;
            }
            seen[k] = sourceName;
            if (name.size() > 12) {
                issue("name_too_long_for_client", "characters", key, "name",
                      std::to_string(name.size()) + " letters: a 0.0.28 player types at most 12");
            }
            if (++perAccount[owner->second] == 4) {
                issue("over_slot_limit", "characters", key, "account",
                      "the account's fourth character or later: the original lists the three highest");
            }
            TargetRow row;
            row.emplace_back("ident", number(++ident));
            row.emplace_back("ident_account", number(owner->second));
            character(*t, r, key, row);
            row.emplace_back("name", text(fit(name, 16, "characters", key, "name")));
            row.emplace_back("signup", date(accountCreated_[owner->second]));
            row.emplace_back("online", number(0));
            out_.characters.push_back(std::move(row));
            ++count.written;
        }
        // hp_max, mp_max and sp_max are not in EOSERV's table: they are replayed from the level (LevelBase), and the
        // original drew one of each level's points with random(2), so they are an estimate.
        if (count.written > 0) {
            issue("base_stats_estimated", "characters", "", "level",
                  "hp_max, mp_max and sp_max of " + std::to_string(count.written) +
                      " character(s) are replayed from the level: from hp 10, tp 10, sp 20 at level 0, each level adds "
                      "hp 2 + r + level/10, tp 2 + r and sp 1 + level/20, with r = 1 on even levels (the original drew "
                      "r with random(2)), each at most 64000; a character's real values may differ by a few points");
        }
    }

    void character(const Table& t, const Row& r, const std::string& key, TargetRow& row)
    {
        const char* table = "characters";
        auto put = [&](const char* column, Value v) { row.emplace_back(column, std::move(v)); };
        auto intOf = [&](const char* column) { return toInt(get(t, r, column)); };
        // guild (1.3, 1.4)
        const std::string tag = trim(toText(get(t, r, "guild")));
        std::string guildName;
        long long rank = 0;
        std::string rankName;
        std::string guildTag;
        if (!tag.empty()) {
            const auto g = guildNames_.find(nameKey(tag));
            if (g == guildNames_.end()) {
                issue("guild_missing", table, key, "guild", "the guild " + tag + " is not in guilds: left out");
            } else {
                guildTag = tag;
                guildName = g->second;
                rank = intOf("guild_rank");
                if (rank == 0) {
                    rank = 1; // EOSERV's founder is rank 0, the original's leader rank 1
                }
                rank = clamp(rank, 1, 9, table, key, "guild_rank");
                rankName = fit(clientText(get(t, r, "guild_rank_string"), table, key, "guild_rank_string"), 16, table,
                               key, "guild_rank_string");
            }
        }
        put("ident_guild", text(guildTag));
        put("ident_rank", number(rank));
        long long cls = intOf("class");
        if (cls == 0) {
            cls = 1;
            issue("defaulted", table, key, "class", "class 0 (none) becomes 1, the class the original creates with");
        }
        put("ident_class", number(clamp(cls, 0, 2147483647, table, key, "class")));
        put("privilege", number(clamp(intOf("admin"), 0, 4, table, key, "admin")));
        put("citizenship", number(home(t, r, key)));
        put("partner", text(fit(OriginalSanitize(trim(toText(get(t, r, "partner")))), 16, table, key, "partner")));
        put("title", text(fit(clientText(get(t, r, "title"), table, key, "title"), 16, table, key, "title")));
        put("guild", text(guildName));
        put("rank", text(rankName));
        put("experience", number(clamp(intOf("exp"), 0, 2147483647, table, key, "exp")));
        const long long level = clamp(intOf("level"), 0, 250, table, key, "level", "level_clamped");
        put("level", number(level));
        put("gender", number(clamp(intOf("gender"), 0, 1, table, key, "gender")));
        put("hairmodal", number(intOf("hairstyle")));
        put("haircolor", number(intOf("haircolor")));
        put("skincolor", number(intOf("race")));
        put("nav_map", number(intOf("map")));
        put("nav_x", number(intOf("x")));
        put("nav_y", number(intOf("y")));
        put("nav_direction", number(clamp(intOf("direction"), 0, 3, table, key, "direction")));
        const BaseStats base = LevelBase(static_cast<int>(level));
        put("hp_max", number(base.hp));
        put("hp_now", number(clamp(intOf("hp"), 0, 64000, table, key, "hp")));
        put("mp_max", number(base.tp));
        put("mp_now", number(clamp(intOf("tp"), 0, 64000, table, key, "tp")));
        put("sp_max", number(base.sp));
        put("clientusge", number(clamp(intOf("usage"), 0, 2147483647, table, key, "usage")));
        put("money_bank", number(clamp(intOf("goldbank"), 0, 2147483647, table, key, "goldbank")));
        put("locker_bank", number(clamp(intOf("bankmax"), 0, 127, table, key, "bankmax")));
        // EOSERV karma 0 to 2000 (1000 neutral); the original keeps -1000 to 1000 and sends karma + 1000
        put("alignment_good", number(clamp(intOf("karma") - 1000, -1000, 1000, table, key, "karma")));
        put("alignment_evil", number(0));
        put("stat_points", number(clamp(intOf("statpoints"), 0, 64000, table, key, "statpoints")));
        put("skill_points", number(clamp(intOf("skillpoints"), 0, 64000, table, key, "skillpoints")));
        put("stat_strenght", number(clamp(intOf("str"), 0, 64000, table, key, "str")));
        put("stat_wisdom", number(clamp(intOf("wis"), 0, 64000, table, key, "wis")));
        put("stat_intelligence", number(clamp(intOf("int"), 0, 64000, table, key, "int")));
        put("stat_agility", number(clamp(intOf("agi"), 0, 64000, table, key, "agi")));
        put("stat_constitution", number(clamp(intOf("con"), 0, 64000, table, key, "con")));
        put("stat_charisma", number(clamp(intOf("cha"), 0, 64000, table, key, "cha")));
        paperdoll(t, r, key, row);
        const auto inventory = list(t, r, key, "inventory", true, "eif");
        std::vector<std::pair<long long, long long>> lost;
        auto [inv1, inv2] = OriginalBlob(inventory, lost);
        if (!lost.empty()) {
            issue("blob_overflow", table, key, "inventory", overflow(inventory.size(), lost.size()), lost);
        }
        put("invblob", text(inv1));
        put("invblob2", text(inv2));
        const auto bank = list(t, r, key, "bank", false, "eif");
        lost.clear();
        auto [bank1, bank2] = OriginalBlob(bank, lost);
        if (!lost.empty()) {
            issue("blob_overflow", table, key, "bank", overflow(bank.size(), lost.size()), lost);
        }
        put("invblob3", text(bank1));
        put("invblob4", text(bank2));
        const auto spells = list(t, r, key, "spells", false, "esf");
        lost.clear();
        auto [skill1, skill2] = OriginalBlob(spells, lost);
        if (!lost.empty()) {
            issue("blob_overflow", table, key, "spells", overflow(spells.size(), lost.size()), lost);
        }
        put("skillblob", text(skill1));
        put("skillblob2", text(skill2));
        put("skillblob3", text(""));
        // quest progress comes with the translated quests (D3); without them it is dropped
        if (!trim(toText(get(t, r, "quest"))).empty()) {
            issue("quest_progress_dropped", table, key, "quest",
                  options_.world.quests == 0 ? "no translated quests (world-map.json has none)"
                                             : "quest progress is carried from a later step");
        }
        put("questblob", text("EOF"));
        put("questblob2", text(""));
        put("questcache", text("EOF"));
        put("sitting", number(clamp(intOf("sitting"), 0, 2, table, key, "sitting")));
        // what the original has no place for (13)
        if (!trim(toText(get(t, r, "fiance"))).empty()) {
            issue("field_dropped", table, key, "fiance", "the original has no fiance");
        }
        if (intOf("hidden") != 0) {
            issue("field_dropped", table, key, "hidden", "the original has no hidden flag");
        }
        if (intOf("nointeract") != 0) {
            issue("field_dropped", table, key, "nointeract", "the original has no no-interact flag");
        }
        if (!trim(toText(get(t, r, "vars"))).empty()) {
            issue("field_dropped", table, key, "vars", "the original has no quest variables");
        }
    }

    static std::string overflow(std::size_t entries, std::size_t lostCount)
    {
        return std::to_string(entries) + " entries; " + std::to_string(lostCount) +
               " did not fit the original's two 255-byte columns";
    }

    long long home(const Table& t, const Row& r, const std::string& key)
    {
        const std::string name = lower(trim(toText(get(t, r, "home"))));
        if (name.empty()) {
            return options_.world.defaultHome;
        }
        const auto it = options_.world.homes.find(name);
        if (it == options_.world.homes.end()) {
            issue("home_unknown", "characters", key, "home",
                  "the home " + name + " is not in world-map.json" + (options_.world.given ? "" : " (none given)") +
                      ": the default inn " + std::to_string(options_.world.defaultHome));
            return options_.world.defaultHome;
        }
        return clamp(it->second, 0, 127, "characters", key, "home");
    }

    void paperdoll(const Table& t, const Row& r, const std::string& key, TargetRow& row)
    {
        // EOSERV Character::EquipLocation order; the accessory is the original's eq_pants (Packets.cpp character load)
        static const char* const columns[15] = {"eq_boots",    "eq_pants",    "eq_gloves",  "eq_belt",
                                                "eq_armor",    "eq_necklage", "eq_hat",     "eq_shield",
                                                "eq_weapon",   "eq_ring_l",   "eq_ring_r",  "eq_armlet_l",
                                                "eq_armlet_r", "eq_bracer_l", "eq_bracer_r"};
        long long ids[15] = {};
        std::istringstream parts(toText(get(t, r, "paperdoll")));
        std::string part;
        std::size_t i = 0;
        while (i < 15 && std::getline(parts, part, ',')) {
            const long long id = toInt(Value(trim(part)));
            // EOSERV DollUnserialize discards an id outside 0..65535 and moves on
            ids[i] = id >= 0 && id <= 65535 ? id : 0;
            ++i;
        }
        for (std::size_t k = 0; k < 15; ++k) {
            checkId(ids[k], "eif", key, "paperdoll");
            row.emplace_back(columns[k], number(ids[k]));
        }
    }

    void checkId(long long id, const char* pub, const std::string& key, const std::string& field)
    {
        const auto it = options_.world.pubCounts.find(pub);
        if (id > 0 && it != options_.world.pubCounts.end() && id > it->second) {
            issue("item_unknown", "characters", key, field,
                  "id " + std::to_string(id) + " is past the " + std::to_string(it->second) + " records of the " + pub +
                      " pub: kept");
        }
    }

    // EOSERV ItemUnserialize / SpellUnserialize: "id,n;" each; an entry EOSERV itself discards (an id outside
    // 1..65535, an amount under 1) is left out the same way.
    std::vector<std::pair<long long, long long>> list(const Table& t, const Row& r, const std::string& key,
                                                      const char* field, bool inventory, const char* pub)
    {
        std::vector<std::pair<long long, long long>> entries;
        std::istringstream parts(toText(get(t, r, field)));
        std::string part;
        while (std::getline(parts, part, ';')) {
            const std::size_t comma = part.find(',');
            if (comma == std::string::npos) {
                continue;
            }
            const long long id = toInt(Value(trim(part.substr(0, comma))));
            long long n = toInt(Value(trim(part.substr(comma + 1))));
            if (id < 1 || id > 65535 || n < 1) {
                continue;
            }
            checkId(id, pub, key, field);
            if (inventory && id == 1 && n > 2000000) {
                // the original's load holds a stack of gold to 2000000 (Packets.cpp, the welcome's inventory)
                n = clamp(n, 1, 2000000, "characters", key, std::string(field) + " gold");
            }
            n = clamp(n, 1, 2147483647, "characters", key, field);
            entries.emplace_back(id, n);
        }
        return entries;
    }

    void notCarriedTables()
    {
        static const std::set<std::string> read = {"accounts", "characters", "guilds", "bans"};
        for (const auto& [name, table] : source_.tables) {
            if (read.count(name) != 0 || table.rows.empty()) {
                continue;
            }
            issue("table_not_carried", "", "table=" + name, "",
                  std::to_string(table.rows.size()) + " rows: the original has no such table");
        }
    }

    const Source& source_;
    const Options& options_;
    Report& report_;
    Converted out_;
    std::map<std::string, std::string> guildNames_; // tag key -> the name written
    std::map<std::string, long long> accountIdent_; // name key -> ident
    std::map<long long, long long> accountCreated_; // ident -> created
    std::map<std::string, std::vector<std::string>> accountsByHdid_;
    std::set<long long> bannedAccounts_;
};

} // namespace

// ---- public ------------------------------------------------------------------------------------------------------

WorldMap ReadWorldMap(const std::string& path)
{
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        throw SourceError("cannot read the world map " + path);
    }
    std::ostringstream s;
    s << in.rdbuf();
    JsonValue doc;
    try {
        doc = ParseJson(s.str());
    } catch (const JsonError& e) {
        throw SourceError(path + ": " + e.what());
    }
    const JsonValue* format = doc.find("format");
    if (format == nullptr || format->kind != JsonValue::Kind::Number || format->number != 1) {
        throw SourceError(path + ": not a world-map.json of format 1 (14.1)");
    }
    WorldMap map;
    map.given = true;
    if (const JsonValue* d = doc.find("default_home"); d != nullptr && d->kind == JsonValue::Kind::Number) {
        map.defaultHome = static_cast<int>(d->number);
    }
    if (const JsonValue* homes = doc.find("homes"); homes != nullptr && homes->kind == JsonValue::Kind::Object) {
        for (const auto& [name, index] : homes->members) {
            if (index.kind != JsonValue::Kind::Number) {
                throw SourceError(path + ": homes." + name + " is not a number");
            }
            map.homes[lower(name)] = static_cast<int>(index.number);
        }
    }
    if (const JsonValue* quests = doc.find("quests"); quests != nullptr && quests->kind == JsonValue::Kind::Object) {
        map.quests = quests->members.size();
    }
    if (const JsonValue* pubs = doc.find("pub_counts"); pubs != nullptr && pubs->kind == JsonValue::Kind::Object) {
        for (const auto& [kind, n] : pubs->members) {
            if (n.kind == JsonValue::Kind::Number) {
                map.pubCounts[kind] = n.number;
            }
        }
    }
    return map;
}

bool DetectSchema(const Source& source, const std::string& requestedKind, Report& report)
{
    const Table* accounts = source.table("accounts");
    const Table* characters = source.table("characters");
    if (source.table("account") != nullptr ||
        (accounts != nullptr && (accounts->has("password_hash") || accounts->has("name")))) {
        report.sourceKind = "reoserv";
        report.note = "this is a REOSERV database: its import comes in a later step (D2)";
        return false;
    }
    if (accounts == nullptr || characters == nullptr) {
        report.add(Issue{"schema_unknown",
                         "",
                         "",
                         "",
                         "no accounts and characters tables: not an EOSERV or etheos "
                         "database",
                         {}});
        return false;
    }
    for (const char* column :
         {"username", "password", "fullname", "location", "email", "computer", "hdid", "regip", "created"}) {
        if (!accounts->has(column)) {
            report.add(Issue{
                "schema_unknown", "accounts", "", column, "the accounts table has no " + std::string(column), {}});
            return false;
        }
    }
    for (const char* column :
         {"name",       "account",     "title",  "home",    "admin",     "class",     "gender", "race",
          "hairstyle",  "haircolor",   "map",    "x",       "y",         "direction", "level",  "exp",
          "hp",         "tp",          "str",    "int",     "wis",       "agi",       "con",    "cha",
          "statpoints", "skillpoints", "karma",  "sitting", "bankmax",   "goldbank",  "usage",  "inventory",
          "bank",       "paperdoll",   "spells", "guild",   "guild_rank"}) {
        if (!characters->has(column)) {
            report.add(Issue{
                "schema_unknown", "characters", "", column, "the characters table has no " + std::string(column), {}});
            return false;
        }
    }
    const bool etheos = accounts->has("password_version");
    const std::string kind = etheos ? "etheos" : "eoserv";
    if (!requestedKind.empty() && requestedKind != kind) {
        report.sourceKind = kind;
        report.note = "--source " + requestedKind + " was given, but this is an " + kind + " database";
        return false;
    }
    report.sourceKind = kind;
    if (etheos) {
        report.sourceSchema = "etheos-0.7.1";
    } else if (characters->has("hidden")) {
        report.sourceSchema = "eoserv-0.7.0";
    } else if (characters->has("quest")) {
        report.sourceSchema = "eoserv-0.5.3";
    } else {
        report.sourceSchema = "eoserv-0.5.2";
    }
    return true;
}

Converted Convert(const Source& source, const Options& options, Report& report)
{
    return Converter(source, options, report).run();
}

std::string Fingerprint(const Source& source, const std::string& options)
{
    std::string all;
    for (const auto& [name, table] : source.tables) {
        all += "T" + std::to_string(name.size()) + ":" + name;
        for (const auto& c : table.columns) {
            all += "C" + std::to_string(c.size()) + ":" + c;
        }
        for (const auto& row : table.rows) {
            all += "R";
            for (const auto& v : row) {
                all += v ? "V" + std::to_string(v->size()) + ":" + *v : std::string("N");
            }
        }
    }
    all += "O" + options;
    return "sha256:" + security::Sha256Hex(all);
}

std::string OriginalSanitize(const std::string& text)
{
    static const std::string removed = "'%[*](,)&{#}\":;=/\\";
    std::string out;
    for (const char c : text) {
        const auto u = static_cast<unsigned char>(c);
        if (removed.find(c) != std::string::npos || u == 0xC8 || u == 0xFF) {
            continue;
        }
        out += static_cast<char>(std::tolower(u));
    }
    return out;
}

BaseStats LevelBase(int level)
{
    BaseStats b{10, 10, 20};
    for (int l = 1; l <= level; ++l) {
        const int randomPart = l % 2 == 0 ? 1 : 0; // random(2), 0 or 1: 1 on every second level
        b.hp = std::min(64000, b.hp + 2 + randomPart + l / 10);
        b.tp = std::min(64000, b.tp + 2 + randomPart);
        b.sp = std::min(64000, b.sp + 1 + l / 20);
    }
    return b;
}

std::pair<std::string, std::string> OriginalBlob(const std::vector<std::pair<long long, long long>>& entries,
                                                 std::vector<std::pair<long long, long long>>& lost)
{
    std::string blob;
    std::size_t kept = 0;
    for (; kept < entries.size(); ++kept) {
        const std::string entry =
            std::to_string(entries[kept].first) + ":" + std::to_string(entries[kept].second) + ":";
        if (blob.size() + entry.size() + 3 > 510) {
            break;
        }
        blob += entry;
    }
    for (std::size_t i = kept; i < entries.size(); ++i) {
        lost.push_back(entries[i]);
    }
    blob += "EOF";
    if (blob.size() <= 255) {
        return {blob, ""};
    }
    return {blob.substr(0, 255), blob.substr(255)};
}

void WriteConverted(db::Connection& target, const Converted& rows)
{
    auto insert = [&](const char* table, const std::vector<TargetRow>& list) {
        for (const auto& row : list) {
            std::string columns;
            std::string values;
            for (const auto& [column, value] : row) {
                columns += (columns.empty() ? "" : ",") + column;
                values += (values.empty() ? "" : ",") + db::MysqlLiteral(value, db::FieldKind::Text);
            }
            target.exec(std::string("INSERT INTO ") + table + " (" + columns + ") VALUES (" + values + ")");
        }
    };
    insert("endl_guilds", rows.guilds);
    insert("endl_accounts", rows.accounts);
    insert("endl_characters", rows.characters);
    insert("endl_banlist", rows.banlist);
    for (const auto& p : rows.passwords) {
        target.exec("INSERT INTO endl_import_passwords (ident_account, scheme, salt, stored) VALUES (" +
                    std::to_string(p.ident) + "," + db::MysqlLiteral(p.scheme, db::FieldKind::Text) + "," +
                    db::MysqlLiteral(p.salt, db::FieldKind::Text) + "," +
                    db::MysqlLiteral(p.stored, db::FieldKind::Text) + ")");
    }
}

} // namespace verity::import
