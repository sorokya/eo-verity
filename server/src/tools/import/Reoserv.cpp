// verity-dbtool import-eoserv --source reoserv (docs/server/EOSERV_IMPORT.md 1.1 to 1.7, 2, 3, 6.3, 7.2): a REOSERV
// database (data/migrations 0001 to 0003: normalised tables, numeric ids, UTF-8 text) into the original's rows.
// REOSERV's ids are kept as the original's idents; its text is encoded to Windows-1252.
#include "security/ImportedPassword.h"
#include "tools/import/Convert.h"
#include "tools/import/Eoserv.h"
#include "tools/import/Json.h"

#include <algorithm>
#include <array>
#include <map>
#include <set>

namespace verity::import {

namespace detail {

namespace {

const char* const kAccountColumns[] = {"id",       "name",     "password_hash", "email",     "real_name",
                                       "location", "computer", "hdid",          "created_at"};
const char* const kCharacterColumns[] = {
    "id",           "account_id", "name",    "map",          "x",          "y",           "direction",
    "sitting",      "hidden",     "title",   "home",         "fiance",     "partner",     "admin_level",
    "class",        "gender",     "race",    "hair_style",   "hair_color", "bank_level",  "gold_bank",
    "guild_id",     "guild_rank", "level",   "experience",   "hp",         "tp",          "strength",
    "intelligence", "wisdom",     "agility", "constitution", "charisma",   "stat_points", "skill_points",
    "karma",        "usage",      "boots",   "accessory",    "gloves",     "belt",        "armor",
    "necklace",     "hat",        "shield",  "weapon",       "ring",       "ring2",       "armlet",
    "armlet2",      "bracer",     "bracer2", "created_at"};

} // namespace

bool DetectReoserv(const Source& source, const std::string& requestedKind, Report& report)
{
    report.sourceKind = "reoserv";
    const Table* accounts = source.table("accounts");
    const Table* characters = source.table("characters");
    if (accounts == nullptr && source.table("account") != nullptr) {
        report.note = "this is a legacy REOSERV database (its Account, Character ... tables): start REOSERV once so "
                      "that its own migrations bring it up to date, then import it";
        return false;
    }
    if (!requestedKind.empty() && requestedKind != "reoserv") {
        report.note = "--source " + requestedKind + " was given, but this is a reoserv database";
        return false;
    }
    if (accounts == nullptr || characters == nullptr) {
        report.add(
            Issue{"schema_unknown", "", "", "", "no accounts and characters tables: not a REOSERV database", {}});
        return false;
    }
    for (const char* column : kAccountColumns) {
        if (!accounts->has(column)) {
            report.add(Issue{
                "schema_unknown", "accounts", "", column, "the accounts table has no " + std::string(column), {}});
            return false;
        }
    }
    for (const char* column : kCharacterColumns) {
        if (!characters->has(column)) {
            report.add(Issue{
                "schema_unknown", "characters", "", column, "the characters table has no " + std::string(column), {}});
            return false;
        }
    }
    // REOSERV's migrations table names each one it applied (src/db/migrations.rs); the newest names the schema.
    report.sourceSchema = "reoserv";
    if (const Table* migrations = source.table("migrations");
        migrations != nullptr && migrations->has("migration_name")) {
        std::string newest;
        for (const auto& row : migrations->rows) {
            newest = std::max(newest, toText(row[migrations->index("migration_name")]));
        }
        if (!newest.empty()) {
            report.sourceSchema = "reoserv-" + newest;
        }
    }
    return true;
}

namespace {

// The original's quest counters per quest (Playerquest.h).
constexpr int kQuestCounters = 5;
// questcache is one 255-byte column (Players.cpp's save); questblob two.
constexpr std::size_t kColumnBytes = 255;

class ReoservConverter : ConverterBase {
public:
    ReoservConverter(const Source& source, const Options& options, Report& report)
        : ConverterBase(source, options, report, true) // REOSERV's text is always UTF-8 (3.1)
    {
    }

    Converted run()
    {
        guilds();
        accounts();
        bans();
        children();
        characters();
        // account_sessions, history, character_auto_pickup and board_posts have no place in the original (1.7)
        notCarriedTables({"accounts", "characters", "guilds", "guild_ranks", "bans", "character_inventory",
                          "character_bank", "character_spells", "character_quest_progress", "migrations"});
        return std::move(out_);
    }

private:
    struct Guild {
        std::string tag;
        std::string name;
    };

    struct Progress {
        long long questId = 0;
        long long state = 0;
        std::string npcKills;
        long long playerKills = 0;
        bool done = false;
        long long completions = 0;
    };

    // -- guilds (1.4): guilds and guild_ranks
    void guilds()
    {
        Count& count = report_.counts["guilds"];
        const Table* t = source_.table("guilds");
        if (t == nullptr) {
            return;
        }
        std::map<long long, std::array<std::string, 9>> ranks;
        if (const Table* r = source_.table("guild_ranks"); r != nullptr) {
            for (const auto& row : r->rows) {
                const long long index = toInt(get(*r, row, "index"), -1);
                if (index >= 0 && index < 9) {
                    // REOSERV's index 0 is the leader's rank, the original's rank1 (create_guild_ranks.sql)
                    ranks[toInt(get(*r, row, "guild_id"))][static_cast<std::size_t>(index)] =
                        toText(get(*r, row, "rank"));
                }
            }
        }
        for (const auto& r : t->rows) {
            ++count.read;
            const long long id = toInt(get(*t, r, "id"));
            const std::string tag = trim(toText(get(*t, r, "tag")));
            const std::string key = "tag=" + tag;
            Guild& guild = guildById_[id];
            guild.tag = fit(tag, 3, "guilds", key, "tag");
            guild.name = fit(clientText(get(*t, r, "name"), "guilds", key, "name"), 24, "guilds", key, "name");
            TargetRow row;
            row.emplace_back("ident", number(id));
            row.emplace_back("tag", text(guild.tag));
            row.emplace_back("name", text(guild.name));
            row.emplace_back("description",
                             text(fit(clientText(get(*t, r, "description"), "guilds", key, "description"), 240,
                                      "guilds", key, "description")));
            row.emplace_back("money", number(clamp(toInt(get(*t, r, "bank")), 0, 2147483647, "guilds", key, "bank")));
            row.emplace_back("signup", date(unixTimeOf(toText(get(*t, r, "created_at")))));
            const auto& names = ranks[id];
            for (std::size_t i = 0; i < 9; ++i) {
                const std::string column = "rank" + std::to_string(i + 1);
                row.emplace_back(
                    column, text(fit(clientText(Value(names[i]), "guilds", key, column), 16, "guilds", key, column)));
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
        std::map<std::string, std::string> seen;
        for (const auto& r : t->rows) {
            ++count.read;
            const std::string sourceName = toText(get(*t, r, "name"));
            const std::string key = "name=" + sourceName;
            const long long id = toInt(get(*t, r, "id"));
            const std::string account = OriginalSanitize(clientText(get(*t, r, "name"), "accounts", key, "name"));
            const std::string k = nameKey(account);
            if (account.empty() || seen.count(k) != 0) {
                issue("duplicate_name", "accounts", key, "name",
                      account.empty() ? "the name is empty once the original's rule is applied"
                                      : "the same name as " + seen[k] + " once case and trailing spaces are ignored");
                ++count.skipped;
                continue;
            }
            seen[k] = sourceName;
            const long long created = unixTimeOf(toText(get(*t, r, "created_at")));
            accountName_[id] = account;
            TargetRow row;
            row.emplace_back("ident", number(id));
            row.emplace_back("account", text(fit(account, 16, "accounts", key, "name")));
            row.emplace_back("password", text(""));
            auto field = [&](const char* source, const char* column, std::size_t width) {
                row.emplace_back(column,
                                 text(fit(OriginalSanitize(clientText(get(*t, r, source), "accounts", key, source)),
                                          width, "accounts", key, source)));
            };
            field("real_name", "realname", 64);
            field("location", "location", 64);
            field("email", "email", 64);
            row.emplace_back("type", text(""));
            row.emplace_back("signup", date(created));
            // REOSERV keeps no last visit: its account's creation is the last one known
            row.emplace_back("lastvisit", date(created));
            field("computer", "serial_c", 32);
            row.emplace_back("serial_h", text(fit(trim(toText(get(*t, r, "hdid"))), 32, "accounts", key, "hdid")));
            // REOSERV keeps the address only in its history table, which is not carried (1.7)
            row.emplace_back("ipaddress", text(""));
            row.emplace_back("banned", number(0));
            out_.accounts.push_back(std::move(row));
            ++count.written;
            password(id, sourceName, key, toText(get(*t, r, "password_hash")));
        }
    }

    void password(long long ident, const std::string& sourceName, const std::string& key, const std::string& stored)
    {
        if (!security::IsArgon2idPhc(trim(stored))) {
            issue("password_reset_required", "accounts", key, "password_hash",
                  "the stored value is not an Argon2id PHC string; set a password with verity-dbtool set-password");
            ++report_.passwords["reset_required"];
            return;
        }
        ImportedPassword p;
        p.ident = ident;
        p.scheme = security::kSchemeReoservArgon2id;
        p.salt = sourceName; // REOSERV hashes the name it stored, as it is (password_hash.rs)
        p.stored = trim(stored);
        ++report_.passwords[p.scheme];
        out_.passwords.push_back(std::move(p));
    }

    // -- bans (1.6). REOSERV reads only the newest ban of an account or an address (get_account_ban_duration.sql,
    // get_ban_duration.sql: ORDER BY created_at DESC); a duration of NULL or 0 is permanent, any other is minutes
    // from created_at (account_banned.rs).
    void bans()
    {
        Count& count = report_.counts["bans"];
        const Table* t = source_.table("bans");
        if (t == nullptr) {
            return;
        }
        std::map<long long, std::size_t> newestByAccount;
        std::map<std::string, std::size_t> newestByIp;
        auto newer = [&](std::size_t a, std::size_t b) {
            return unixTimeOf(toText(get(*t, t->rows[a], "created_at"))) >=
                   unixTimeOf(toText(get(*t, t->rows[b], "created_at")));
        };
        for (std::size_t i = 0; i < t->rows.size(); ++i) {
            const Value account = get(*t, t->rows[i], "account_id");
            const std::string ip = trim(toText(get(*t, t->rows[i], "ip")));
            if (account && !account->empty()) {
                const auto at = newestByAccount.find(toInt(account));
                if (at == newestByAccount.end() || newer(i, at->second)) {
                    newestByAccount[toInt(account)] = i;
                }
            }
            if (!ip.empty()) {
                const auto at = newestByIp.find(ip);
                if (at == newestByIp.end() || newer(i, at->second)) {
                    newestByIp[ip] = i;
                }
            }
        }
        for (std::size_t i = 0; i < t->rows.size(); ++i) {
            const Row& r = t->rows[i];
            ++count.read;
            const Value accountValue = get(*t, r, "account_id");
            const bool hasAccount = accountValue && !accountValue->empty();
            const long long accountId = toInt(accountValue);
            const std::string ip = trim(toText(get(*t, r, "ip")));
            std::string key;
            if (hasAccount) {
                const auto name = accountName_.find(accountId);
                key = "account=" + (name != accountName_.end() ? name->second : "#" + std::to_string(accountId));
            }
            if (!ip.empty()) {
                key += std::string(key.empty() ? "" : " ") + "ip=" + ip;
            }
            const bool newestForAccount = hasAccount && newestByAccount[accountId] == i;
            const bool newestForIp = !ip.empty() && newestByIp[ip] == i;
            if (!newestForAccount && !newestForIp) {
                issue("ban_expired_skipped", "bans", key, "created_at",
                      "no longer in force: REOSERV reads only the newest ban of an account or an address");
                ++count.skipped;
                continue;
            }
            const long long minutes = toInt(get(*t, r, "duration"));
            if (minutes != 0) {
                const long long ends = unixTimeOf(toText(get(*t, r, "created_at"))) + (minutes * 60);
                if (ends <= options_.now) {
                    issue("ban_expired_skipped", "bans", key, "duration", "ran out before the import");
                } else {
                    issue("ban_timed_not_carried", "bans", key, "duration",
                          "runs until Unix time " + std::to_string(ends) +
                              "; the original's ban rows have no end date (ban again by hand if wanted)");
                }
                ++count.skipped;
                continue;
            }
            bool carried = false;
            if (newestForAccount && accountName_.count(accountId) != 0) {
                bannedAccounts_.insert(accountId);
                carried = true;
            }
            if (newestForIp) {
                TargetRow row;
                row.emplace_back("ident", number(static_cast<long long>(out_.banlist.size()) + 1));
                row.emplace_back("bandate", date(options_.now));
                row.emplace_back("permanent", number(1));
                row.emplace_back("executor", text("")); // REOSERV keeps no setter
                row.emplace_back("ipaddress", text(fit(ip, 15, "bans", key, "ip")));
                row.emplace_back("serial_h", text(""));
                row.emplace_back("reason", text(""));
                out_.banlist.push_back(std::move(row));
                carried = true;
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

    // -- the characters' lists: character_inventory, character_bank, character_spells, character_quest_progress
    void children()
    {
        auto entries = [&](const char* table, const char* idColumn, const char* amountColumn,
                           std::map<long long, std::vector<std::pair<long long, long long>>>& out) {
            const Table* t = source_.table(table);
            if (t == nullptr) {
                return;
            }
            for (const auto& r : t->rows) {
                out[toInt(get(*t, r, "character_id"))].emplace_back(toInt(get(*t, r, idColumn)),
                                                                    toInt(get(*t, r, amountColumn)));
            }
        };
        entries("character_inventory", "item_id", "quantity", inventory_);
        entries("character_bank", "item_id", "quantity", bank_);
        entries("character_spells", "spell_id", "level", spells_);
        if (const Table* t = source_.table("character_quest_progress"); t != nullptr) {
            for (const auto& r : t->rows) {
                Progress p;
                p.questId = toInt(get(*t, r, "quest_id"));
                p.state = toInt(get(*t, r, "state"));
                p.npcKills = toText(get(*t, r, "npc_kills"));
                p.playerKills = toInt(get(*t, r, "player_kills"));
                p.done = !trim(toText(get(*t, r, "done_at"))).empty();
                p.completions = toInt(get(*t, r, "completions"));
                quests_[toInt(get(*t, r, "character_id"))].push_back(std::move(p));
            }
        }
    }

    // -- characters (1.3)
    void characters()
    {
        Count& count = report_.counts["characters"];
        const Table* t = source_.table("characters");
        std::map<std::string, std::string> seen;
        std::map<long long, int> perAccount;
        for (const auto& r : t->rows) {
            ++count.read;
            const std::string sourceName = toText(get(*t, r, "name"));
            const std::string key = "name=" + sourceName;
            const long long id = toInt(get(*t, r, "id"));
            const std::string name = OriginalSanitize(clientText(get(*t, r, "name"), "characters", key, "name"));
            const std::string k = nameKey(name);
            const long long accountId = toInt(get(*t, r, "account_id"));
            if (accountName_.count(accountId) == 0) {
                issue("character_orphaned", "characters", key, "account_id",
                      "its account " + std::to_string(accountId) + " is not in accounts");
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
            if (++perAccount[accountId] == 4) {
                issue("over_slot_limit", "characters", key, "account_id",
                      "the account's fourth character or later: the original lists the three highest");
            }
            TargetRow row;
            row.emplace_back("ident", number(id));
            row.emplace_back("ident_account", number(accountId));
            character(*t, r, id, key, row);
            row.emplace_back("name", text(fit(name, 16, "characters", key, "name")));
            row.emplace_back("signup", date(unixTimeOf(toText(get(*t, r, "created_at")))));
            row.emplace_back("online", number(0));
            out_.characters.push_back(std::move(row));
            ++count.written;
        }
        reportBaseStats(count.written);
    }

    void character(const Table& t, const Row& r, long long id, const std::string& key, TargetRow& row)
    {
        const char* table = "characters";
        auto put = [&](const char* column, Value v) { row.emplace_back(column, std::move(v)); };
        auto intOf = [&](const char* column) { return toInt(get(t, r, column)); };
        auto stat = [&](const char* source, const char* column) {
            put(column, number(clamp(intOf(source), 0, 64000, table, key, source)));
        };
        // guild (1.3, 1.4)
        std::string guildTag;
        std::string guildName;
        std::string rankName;
        long long rank = 0;
        if (const Value guildId = get(t, r, "guild_id"); guildId && !guildId->empty()) {
            const auto g = guildById_.find(toInt(guildId));
            if (g == guildById_.end()) {
                issue("guild_missing", table, key, "guild_id", "the guild " + *guildId + " is not in guilds: left out");
            } else {
                guildTag = g->second.tag;
                guildName = g->second.name;
                // REOSERV's ranks are the original's: 1 the leader to 9 a new member (finish_guild_creation.rs)
                rank = clamp(intOf("guild_rank"), 1, 9, table, key, "guild_rank");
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
        put("privilege", number(clamp(intOf("admin_level"), 0, 4, table, key, "admin_level")));
        put("citizenship", number(home(t, r, key)));
        put("partner", text(fit(OriginalSanitize(trim(clientText(get(t, r, "partner"), table, key, "partner"))), 16,
                                table, key, "partner")));
        put("title", text(fit(clientText(get(t, r, "title"), table, key, "title"), 16, table, key, "title")));
        put("guild", text(guildName));
        put("rank", text(rankName));
        put("experience", number(clamp(intOf("experience"), 0, 2147483647, table, key, "experience")));
        const long long level = clamp(intOf("level"), 0, 250, table, key, "level", "level_clamped");
        put("level", number(level));
        put("gender", number(clamp(intOf("gender"), 0, 1, table, key, "gender")));
        put("hairmodal", number(intOf("hair_style")));
        put("haircolor", number(intOf("hair_color")));
        put("skincolor", number(intOf("race")));
        put("nav_map", number(intOf("map")));
        put("nav_x", number(intOf("x")));
        put("nav_y", number(intOf("y")));
        put("nav_direction", number(clamp(intOf("direction"), 0, 3, table, key, "direction")));
        const BaseStats base = LevelBase(static_cast<int>(level));
        put("hp_max", number(base.hp));
        stat("hp", "hp_now");
        put("mp_max", number(base.tp));
        stat("tp", "mp_now");
        put("sp_max", number(base.sp));
        put("clientusge", number(clamp(intOf("usage"), 0, 2147483647, table, key, "usage")));
        put("money_bank", number(clamp(intOf("gold_bank"), 0, 2147483647, table, key, "gold_bank")));
        put("locker_bank", number(clamp(intOf("bank_level"), 0, 127, table, key, "bank_level")));
        // REOSERV karma 0 to 2000 (1000 neutral), as EOSERV's; the original keeps -1000 to 1000
        put("alignment_good", number(clamp(intOf("karma") - 1000, -1000, 1000, table, key, "karma")));
        put("alignment_evil", number(0));
        stat("stat_points", "stat_points");
        stat("skill_points", "skill_points");
        stat("strength", "stat_strenght");
        stat("wisdom", "stat_wisdom");
        stat("intelligence", "stat_intelligence");
        stat("agility", "stat_agility");
        stat("constitution", "stat_constitution");
        stat("charisma", "stat_charisma");
        paperdoll(t, r, key, row);
        const auto [inv1, inv2] = blob(items(inventory_[id], key, "inventory", true), key, "inventory");
        put("invblob", text(inv1));
        put("invblob2", text(inv2));
        const auto [bank1, bank2] = blob(items(bank_[id], key, "bank", false), key, "bank");
        put("invblob3", text(bank1));
        put("invblob4", text(bank2));
        const auto [skill1, skill2] = blob(spells(spells_[id], key), key, "spells");
        put("skillblob", text(skill1));
        put("skillblob2", text(skill2));
        put("skillblob3", text(""));
        std::string cache;
        std::string history1;
        std::string history2;
        questProgress(quests_[id], key, cache, history1, history2);
        put("questblob", text(history1));
        put("questblob2", text(history2));
        put("questcache", text(cache));
        put("sitting", number(clamp(intOf("sitting"), 0, 2, table, key, "sitting")));
        if (!trim(toText(get(t, r, "fiance"))).empty()) {
            issue("field_dropped", table, key, "fiance", "the original has no fiance");
        }
        if (intOf("hidden") != 0) {
            issue("field_dropped", table, key, "hidden", "the original has no hidden flag");
        }
    }

    long long home(const Table& t, const Row& r, const std::string& key)
    {
        // an inn's name (get_spawn_coords.rs), which world-map.json maps to its index in din001.eid
        const std::string name = lower(trim(clientText(get(t, r, "home"), "characters", key, "home")));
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
        // REOSERV's columns in EOSERV's paperdoll order; the accessory is the original's eq_pants
        static const std::pair<const char*, const char*> slots[15] = {
            {"boots", "eq_boots"},      {"accessory", "eq_pants"}, {"gloves", "eq_gloves"},
            {"belt", "eq_belt"},        {"armor", "eq_armor"},     {"necklace", "eq_necklage"},
            {"hat", "eq_hat"},          {"shield", "eq_shield"},   {"weapon", "eq_weapon"},
            {"ring", "eq_ring_l"},      {"ring2", "eq_ring_r"},    {"armlet", "eq_armlet_l"},
            {"armlet2", "eq_armlet_r"}, {"bracer", "eq_bracer_l"}, {"bracer2", "eq_bracer_r"}};
        for (const auto& [source, column] : slots) {
            long long item = toInt(get(t, r, source));
            if (item < 0 || item > 65535) {
                item = clamp(item, 0, 65535, "characters", key, source);
            }
            checkId(item, "eif", key, source);
            row.emplace_back(column, number(item));
        }
    }

    // character_inventory and character_bank rows: an id outside 1..65535 or an amount under 1 is left out, as
    // EOSERV's lists leave it; gold in the inventory is held to the original's 2000000.
    Entries items(const Entries& rows, const std::string& key, const char* field, bool inventory)
    {
        Entries out;
        for (auto [item, amount] : rows) {
            if (item < 1 || item > 65535 || amount < 1) {
                continue;
            }
            checkId(item, "eif", key, field);
            if (inventory && item == 1 && amount > 2000000) {
                amount = clamp(amount, 1, 2000000, "characters", key, std::string(field) + " gold");
            }
            out.emplace_back(item, clamp(amount, 1, 2147483647, "characters", key, field));
        }
        return out;
    }

    // character_spells rows: a spell's level starts at 0 in REOSERV (create_spell.sql), and the original keeps any
    // skill id above 0 with its level (Players.cpp's save).
    Entries spells(const Entries& rows, const std::string& key)
    {
        Entries out;
        for (const auto& [spell, level] : rows) {
            if (spell < 1 || spell > 65535) {
                continue;
            }
            checkId(spell, "esf", key, "spells");
            out.emplace_back(spell, clamp(level, 0, 2147483647, "characters", key, "spells"));
        }
        return out;
    }

    // 6.3: REOSERV's character_quest_progress into the original's questcache (active quests:
    // "id:state:version:c1:...:c5:", then "EOF", one column) and questblob (ended quests: "id:", then "EOF", two
    // columns), through world-map.json's translated quests.
    //
    // REOSERV keeps a quest's row after it ends: End sets done_at and leaves the state; ResetDaily sets done_at,
    // counts a completion and goes back to state 0; Reset goes back to state 0 (src/character.rs). The original puts a
    // quest in its history only at End, and a quest in its history never starts again; ResetDaily and Reset drop the
    // quest, and talking to its NPC starts it at state 0 when it is neither active nor in the history (Packets.cpp,
    // the quest NPC's talk). So: done_at with state 0 after a completion (ResetDaily) is neither active nor in the
    // history, and the original starts it again; any other done_at is an ended quest, in the history; no done_at is
    // an active quest at its state.
    void questProgress(const std::vector<Progress>& rows, const std::string& key, std::string& cache,
                       std::string& history1, std::string& history2)
    {
        std::vector<std::string> active;
        std::vector<long long> ended;
        for (const Progress& p : rows) {
            const std::string where = "quest " + std::to_string(p.questId);
            const auto q = options_.world.questMap.find(p.questId);
            if (q == options_.world.questMap.end()) {
                issue("quest_progress_dropped", "characters", key, "quests",
                      where + " was not translated" + (options_.world.given ? "" : " (no world-map.json given)"));
                continue;
            }
            const WorldQuest& quest = q->second;
            if (p.done && p.state == 0 && p.completions > 0) {
                continue; // a daily quest done today: the original starts it again (above)
            }
            if (p.done) {
                if (std::find(ended.begin(), ended.end(), quest.id) == ended.end()) {
                    ended.push_back(quest.id);
                }
                continue;
            }
            if (!quest.hasSourceStates) {
                issue("quest_progress_dropped", "characters", key, "quests",
                      where + ": world-map.json gives no source_states, so REOSERV's state index " +
                          std::to_string(p.state) + " names no state");
                continue;
            }
            if (p.state < 0 || p.state >= static_cast<long long>(quest.sourceStates.size())) {
                issue("quest_progress_dropped", "characters", key, "quests",
                      where + ": state index " + std::to_string(p.state) + " is past the source quest's " +
                          std::to_string(quest.sourceStates.size()) + " states");
                continue;
            }
            const std::string& stateName = quest.sourceStates[static_cast<std::size_t>(p.state)];
            const auto index = quest.states.find(stateName);
            if (index == quest.states.end()) {
                issue("quest_progress_dropped", "characters", key, "quests",
                      where + ": its state " + stateName + " is not in the translated quest");
                continue;
            }
            std::array<long long, kQuestCounters> counters{};
            counters.fill(0);
            const long long kills = npcKills(p, key, where);
            const auto slot = quest.counters.find(stateName);
            if (slot != quest.counters.end() && slot->second >= 0 && slot->second < kQuestCounters && kills >= 0) {
                counters[static_cast<std::size_t>(slot->second)] = kills;
            } else if (kills != 0) {
                issue("quest_counter_reset", "characters", key, "quests",
                      where + ": its NPC kill counts start at 0: the state " + stateName +
                          " has no single KilledNpcs counter to hold them");
            }
            if (p.playerKills != 0) {
                issue("quest_counter_reset", "characters", key, "quests",
                      where + ": its player kill count " + std::to_string(p.playerKills) + " starts at 0");
            }
            std::string entry = std::to_string(quest.id) + ":" + std::to_string(index->second) + ":" +
                                std::to_string(quest.version) + ":";
            for (const long long c : counters) {
                entry += std::to_string(c) + ":";
            }
            active.push_back(entry);
        }
        Entries lost;
        cache.clear();
        for (const std::string& entry : active) {
            if (cache.size() + entry.size() + 3 > kColumnBytes) {
                lost.emplace_back(std::stoll(entry.substr(0, entry.find(':'))), 0);
                continue;
            }
            cache += entry;
        }
        cache += "EOF";
        if (!lost.empty()) {
            issue("blob_overflow", "characters", key, "quests",
                  std::to_string(active.size()) + " active quests; " + std::to_string(lost.size()) +
                      " did not fit the original's 255-byte questcache column",
                  lost);
        }
        std::string history;
        Entries lostEnded;
        for (const long long questId : ended) {
            const std::string entry = std::to_string(questId) + ":";
            if (history.size() + entry.size() + 3 > 2 * kColumnBytes) {
                lostEnded.emplace_back(questId, 0);
                continue;
            }
            history += entry;
        }
        history += "EOF";
        if (!lostEnded.empty()) {
            issue("blob_overflow", "characters", key, "quests",
                  std::to_string(ended.size()) + " ended quests; " + std::to_string(lostEnded.size()) +
                      " did not fit the original's two 255-byte questblob columns",
                  lostEnded);
        }
        history1 = history.substr(0, std::min(history.size(), kColumnBytes));
        history2 = history.size() > kColumnBytes ? history.substr(kColumnBytes) : std::string();
    }

    // The kills npc_kills holds ({"npc id": kills, ...}, update.rs) when it names one NPC; -1 for more than one, 0 for
    // none.
    long long npcKills(const Progress& p, const std::string& key, const std::string& where)
    {
        if (trim(p.npcKills).empty()) {
            return 0;
        }
        JsonValue kills;
        try {
            kills = ParseJson(p.npcKills);
        } catch (const JsonError&) {
            issue("quest_counter_reset", "characters", key, "quests",
                  where + ": its npc_kills is not JSON: counts start at 0");
            return 0;
        }
        if (kills.kind != JsonValue::Kind::Object || kills.members.empty()) {
            return 0;
        }
        if (kills.members.size() > 1) {
            return -1;
        }
        const JsonValue& n = kills.members.begin()->second;
        return n.kind == JsonValue::Kind::Number ? std::max<long long>(0, n.number) : 0;
    }

    std::map<long long, Guild> guildById_;
    std::map<long long, std::string> accountName_; // REOSERV account id -> the name written
    std::set<long long> bannedAccounts_;
    std::map<long long, Entries> inventory_;
    std::map<long long, Entries> bank_;
    std::map<long long, Entries> spells_;
    std::map<long long, std::vector<Progress>> quests_;
};

} // namespace

} // namespace detail

Converted ConvertReoserv(const Source& source, const Options& options, Report& report)
{
    return detail::ReoservConverter(source, options, report).run();
}

} // namespace verity::import
