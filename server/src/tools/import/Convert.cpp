#include "tools/import/Convert.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <ctime>
#include <exception>

namespace verity::import::detail {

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

std::string nameKey(const std::string& s)
{
    std::string k = lower(s);
    while (!k.empty() && k.back() == ' ') {
        k.pop_back();
    }
    return k;
}

long long toInt(const Value& v, long long otherwise)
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

long long unixTimeOf(const std::string& datetime)
{
    const std::string s = trim(datetime);
    int y = 0;
    int mo = 0;
    int d = 0;
    int h = 0;
    int mi = 0;
    int se = 0;
    auto digits = [&](std::size_t at, std::size_t n, int& out) {
        if (s.size() < at + n) {
            return false;
        }
        out = 0;
        for (std::size_t i = at; i < at + n; ++i) {
            if (std::isdigit(static_cast<unsigned char>(s[i])) == 0) {
                return false;
            }
            out = (out * 10) + (s[i] - '0');
        }
        return true;
    };
    if (!digits(0, 4, y) || s.size() < 10 || s[4] != '-' || s[7] != '-' || !digits(5, 2, mo) || !digits(8, 2, d) ||
        mo < 1 || mo > 12 || d < 1 || d > 31) {
        return 0;
    }
    if (s.size() >= 19 && (s[10] == ' ' || s[10] == 'T') && s[13] == ':' && s[16] == ':') {
        if (!digits(11, 2, h) || !digits(14, 2, mi) || !digits(17, 2, se)) {
            return 0;
        }
    }
    // days from 1970-01-01 in the proleptic Gregorian calendar (H. Hinnant's days_from_civil)
    const int yy = y - (mo <= 2 ? 1 : 0);
    const int era = (yy >= 0 ? yy : yy - 399) / 400;
    const int yoe = yy - (era * 400);
    const int doy = ((153 * (mo + (mo > 2 ? -3 : 9))) + 2) / 5 + d - 1;
    const int doe = (yoe * 365) + (yoe / 4) - (yoe / 100) + doy;
    const long long days = (static_cast<long long>(era) * 146097) + doe - 719468;
    return (days * 86400) + (h * 3600LL) + (mi * 60LL) + se;
}

// ---- text: Windows-1252, the client's code page (3.1) -------------------------------------------------------------

namespace {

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

} // namespace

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

// ---- the base ----------------------------------------------------------------------------------------------------

std::string ConverterBase::clientText(const Value& v, const std::string& table, const std::string& key,
                                      const std::string& field)
{
    std::string s = toText(v);
    if (utf8_) {
        bool unmappable = false;
        s = fromUtf8(s, unmappable);
        if (unmappable) {
            issue("text_unmappable", table, key, field, "a character with no Windows-1252 form became '?'");
        }
    }
    return s;
}

std::string ConverterBase::fit(const std::string& s, std::size_t width, const std::string& table,
                               const std::string& key, const std::string& field)
{
    if (s.size() <= width) {
        return s;
    }
    issue("text_truncated", table, key, field,
          std::to_string(s.size()) + " characters; the original's column holds " + std::to_string(width));
    return s.substr(0, width);
}

long long ConverterBase::clamp(long long v, long long low, long long high, const std::string& table,
                               const std::string& key, const std::string& field, const char* code)
{
    if (v >= low && v <= high) {
        return v;
    }
    const long long used = v < low ? low : high;
    issue(code, table, key, field, "source value " + std::to_string(v) + ", value used " + std::to_string(used));
    return used;
}

void ConverterBase::issue(const std::string& code, const std::string& table, const std::string& key,
                          const std::string& field, const std::string& detail, Entries lost)
{
    report_.add(Issue{code, table, key, field, detail, std::move(lost)});
}

std::vector<const Row*> ConverterBase::ordered(const Table& t, std::initializer_list<const char*> by) const
{
    struct Part {
        bool isNumber = false; // numbers sort before text, and NULL sorts as empty text
        long long n = 0;
        std::string s;
        bool operator<(const Part& o) const
        {
            if (isNumber != o.isNumber) {
                return isNumber;
            }
            return isNumber ? n < o.n : s < o.s;
        }
    };
    std::vector<std::pair<std::vector<Part>, const Row*>> keyed;
    keyed.reserve(t.rows.size());
    for (const Row& r : t.rows) {
        std::vector<Part> parts;
        for (const char* column : by) {
            const Value v = get(t, r, column);
            Part part;
            const std::string raw = toText(v);
            const bool digits = !raw.empty() && raw.size() < 19 &&
                                std::all_of(
                                    raw.begin() + (raw[0] == '-' && raw.size() > 1 ? 1 : 0), raw.end(),
                                    [](unsigned char c) { return std::isdigit(c) != 0; });
            if (v && digits) {
                part.isNumber = true;
                part.n = toInt(v);
            } else {
                bool unmappable = false;
                part.s = nameKey(utf8_ ? fromUtf8(raw, unmappable) : raw);
            }
            parts.push_back(std::move(part));
        }
        keyed.emplace_back(std::move(parts), &r);
    }
    std::stable_sort(keyed.begin(), keyed.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
    std::vector<const Row*> rows;
    rows.reserve(keyed.size());
    for (const auto& [parts, row] : keyed) {
        rows.push_back(row);
    }
    return rows;
}

void ConverterBase::checkId(long long id, const char* pub, const std::string& key, const std::string& field)
{
    const auto it = options_.world.pubCounts.find(pub);
    if (id > 0 && it != options_.world.pubCounts.end() && id > it->second) {
        issue("item_unknown", "characters", key, field,
              "id " + std::to_string(id) + " is past the " + std::to_string(it->second) + " records of the " + pub +
                  " pub: kept");
    }
}

std::pair<std::string, std::string> ConverterBase::blob(const Entries& entries, const std::string& key,
                                                        const char* field)
{
    Entries lost;
    auto columns = OriginalBlob(entries, lost);
    if (!lost.empty()) {
        issue("blob_overflow", "characters", key, field,
              std::to_string(entries.size()) + " entries; " + std::to_string(lost.size()) +
                  " did not fit the original's two 255-byte columns",
              lost);
    }
    return columns;
}

namespace {

// The original's quest counters per quest (Playerquest.h).
constexpr std::size_t kQuestCounters = 5;
// questcache is one 255-byte column (Players.cpp's save); questblob two.
constexpr std::size_t kColumnBytes = 255;

} // namespace

ConverterBase::QuestColumns ConverterBase::quests(const std::vector<QuestProgress>& progress, const std::string& key,
                                                  const char* field)
{
    std::vector<std::string> active;
    std::vector<long long> ended;
    for (const QuestProgress& p : progress) {
        const std::string where = "quest " + std::to_string(p.questId);
        const auto q = options_.world.questMap.find(p.questId);
        if (q == options_.world.questMap.end()) {
            issue("quest_progress_dropped", "characters", key, field,
                  where + " was not translated" + (options_.world.given ? "" : " (no world-map.json given)"));
            continue;
        }
        const WorldQuest& quest = q->second;
        if (p.kind == QuestProgress::Kind::Restarts) {
            continue;
        }
        if (p.kind == QuestProgress::Kind::Ended) {
            if (std::find(ended.begin(), ended.end(), quest.id) == ended.end()) {
                ended.push_back(quest.id);
            }
            continue;
        }
        if (p.stateName.empty()) {
            issue("quest_progress_dropped", "characters", key, field, where + ": " + p.unnamed);
            continue;
        }
        const auto index = quest.states.find(p.stateName);
        if (index == quest.states.end()) {
            issue("quest_progress_dropped", "characters", key, field,
                  where + ": its state " + p.stateName + " is not in the translated quest");
            continue;
        }
        std::array<long long, kQuestCounters> counters{};
        counters.fill(0);
        const auto slot = quest.counters.find(p.stateName);
        if (slot != quest.counters.end() && slot->second >= 0 && slot->second < static_cast<int>(kQuestCounters) &&
            p.npcKills >= 0) {
            counters[static_cast<std::size_t>(slot->second)] = p.npcKills;
        } else if (p.npcKills != 0) {
            issue("quest_counter_reset", "characters", key, field,
                  where + ": its NPC kill counts start at 0: the state " + p.stateName +
                      " has no single KilledNpcs counter to hold them");
        }
        if (p.playerKills != 0) {
            issue("quest_counter_reset", "characters", key, field,
                  where + ": its player kill count " + std::to_string(p.playerKills) + " starts at 0");
        }
        if (!p.otherProgress.empty()) {
            std::string list;
            for (const std::string& other : p.otherProgress) {
                list += (list.empty() ? "" : ", ") + other;
            }
            issue("quest_counter_reset", "characters", key, field,
                  where + ": the original keeps no " + list + ": it starts at 0");
        }
        std::string entry =
            std::to_string(quest.id) + ":" + std::to_string(index->second) + ":" + std::to_string(quest.version) + ":";
        for (const long long c : counters) {
            entry += std::to_string(c) + ":";
        }
        active.push_back(entry);
    }
    QuestColumns out;
    Entries lost;
    for (const std::string& entry : active) {
        if (out.cache.size() + entry.size() + 3 > kColumnBytes) {
            lost.emplace_back(std::stoll(entry.substr(0, entry.find(':'))), 0);
            continue;
        }
        out.cache += entry;
    }
    out.cache += "EOF";
    if (!lost.empty()) {
        issue("blob_overflow", "characters", key, field,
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
        issue("blob_overflow", "characters", key, field,
              std::to_string(ended.size()) + " ended quests; " + std::to_string(lostEnded.size()) +
                  " did not fit the original's two 255-byte questblob columns",
              lostEnded);
    }
    out.history1 = history.substr(0, std::min(history.size(), kColumnBytes));
    out.history2 = history.size() > kColumnBytes ? history.substr(kColumnBytes) : std::string();
    return out;
}

void ConverterBase::reportBaseStats(std::size_t written)
{
    // hp_max, mp_max and sp_max are in no source's table: they are replayed from the level (LevelBase), and the
    // original drew one of each level's points with random(2), so they are an estimate.
    if (written > 0) {
        issue("base_stats_estimated", "characters", "", "level",
              "hp_max, mp_max and sp_max of " + std::to_string(written) +
                  " character(s) are replayed from the level: from hp 10, tp 10, sp 20 at level 0, each level adds "
                  "hp 2 + r + level/10, tp 2 + r and sp 1 + level/20, with r = 1 on even levels (the original drew "
                  "r with random(2)), each at most 64000; a character's real values may differ by a few points");
    }
}

void ConverterBase::notCarriedTables(const std::set<std::string>& read)
{
    for (const auto& [name, table] : source_.tables) {
        if (read.count(name) != 0 || table.rows.empty()) {
            continue;
        }
        issue("table_not_carried", "", "table=" + name, "",
              std::to_string(table.rows.size()) + " rows: the original has no such table");
    }
}

} // namespace verity::import::detail
