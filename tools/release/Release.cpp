#include "Release.h"

#include "Fonts.h"

#include "verity/tools/Fingerprint.h"
#include "verity/tools/Json.h"
#include "verity/tools/Text.h"
#include "verity/tools/TextLines.h"

#include <algorithm>
#include <cstdio>
#include <set>
#include <sstream>

namespace verity::release {

namespace {

using tools::ReadFile;
using tools::Sha256Hex;
using tools::WriteFile;
using Names = std::vector<std::string>;

#ifdef _WIN32
constexpr bool kWindows = true;
#else
constexpr bool kWindows = false;
#endif

Names Joined(std::initializer_list<Names> lists)
{
    Names out;
    for (const Names& list : lists) {
        out.insert(out.end(), list.begin(), list.end());
    }
    return out;
}

// dict.update: `more` into `files`, its files replacing any of the same path.
void Update(Files& files, Files more)
{
    for (auto& [path, data] : more) {
        files[path] = std::move(data);
    }
}

Names Under(const std::string& folder, const Names& names)
{
    Names out;
    for (const std::string& name : names) {
        out.push_back(folder + "/" + name);
    }
    return out;
}

// Nothing licensed or private ever goes in a package, wherever it sits. Extensions: the 0.0.28 data files (graphics,
// maps, pub files, quests, sounds, music), fonts, sound banks, databases, certificates and keys, debug files.
const std::set<std::string> kDeniedSuffixes = {
    ".egf",     ".emf", ".eif", ".enf", ".esf", ".ecf", ".edf", ".eqf", ".ems", ".mid",  ".midi",  ".wav", ".mp3",
    ".ogg",     ".dls", ".sf2", ".sf3", ".ttf", ".otf", ".ttc", ".fon", ".fnt", ".woff", ".woff2", ".bmp", ".sqlite",
    ".sqlite3", ".db",  ".pem", ".key", ".crt", ".p12", ".pfx", ".pdb", ".ilk", ".idb",  ".map",   ".pw",
};
// Folder names the game data and the asset step use, and the TDx library's.
const std::set<std::string> kDeniedFolders = {"assets", "gfx",    "sfx",  "mfx",   "jbox", "maps",    "pub",  "quests",
                                              "help",   "screen", "data", "music", "egf",  "startup", "logs", "tdx"};
// File names, matched without case: the music bank and anything derived from it, the TDx library, a live server
// config (it can hold a database password), environment files.
const Names kDeniedNames = {"*gm.dls*", "gm-*",     "tdx*",       "verity.ini", "server.ini",
                            ".env*",    "*.sqlite", "*.sqlite-*", "*.db-*"};
// Text that has no business in a package.
const Names kDeniedText = {"PRIVATE KEY-----"};
// The root files copied into every package when they exist (the licence and the notices).
const Names kRootNotices = {"LICENSE*", "NOTICE*", "THIRD_PARTY_NOTICES*", "COPYING*"};

const Names kCommonAllowed = {kManifest,  "QUICKSTART.md", "CHANGELOG.md",         "VERSION",
                              "LICENSE*", "NOTICE*",       "THIRD_PARTY_NOTICES*", "COPYING*"};
// The licence and the third-party notices at the repository's root: a package without them is not packed.
const Names kCommonRequired = {kManifest, "QUICKSTART.md", "CHANGELOG.md",
                               "VERSION", "LICENSE",       "THIRD_PARTY_NOTICES.md"};
const Names kServerExtras = {"config/verity.example.ini", "sql/schema.sqlite.sql", "sql/schema.mysql.sql"};
// The Wine face's corresponding source (LGPL 2.1 section 4) and the conversion programs (Fonts.h).
const Names kFontSource = Under("fonts/source", {"README.txt", "ms_sans_serif.sfd", "debian-fstype.patch", "genttf.ff",
                                                 "sfnt2fon.c", "sfnt2fon-Makefile.in", "Wine-LICENSE", "Wine-AUTHORS",
                                                 "verity-Fonts.cpp", "verity-FontGen.cpp"});
const Names kToolsFiles =
    Joined({Names{"assets.py", "soundfont.py", "startup-assets.json", "LICENSE-GeneralUser-GS.txt", "fonts/README.txt",
                  "fonts/LICENSE-Wine-fonts.txt", "fonts/LICENSE-Liberation.txt"},
            kFontSource});
const Names kWebSite = {"site/index.html",         "site/verity_client.js", "site/verity_client.wasm",
                        "site/verity-loader.js",   "site/verity-build.js",  "site/verity-site.json",
                        "site/verity-version.json"};
// 1.1.0 (docs/VERSIONS_PLAN.md): the 0.3 graphics updates' module, 0.3.29K's start-up list, and the presets.
const Names kToolsSince1_1 = {"egfpatch.py", "startup-assets-0.3.29k.json"};
// 1.3.0: the world tool (docs/server/EOSERV_IMPORT.md 8.1), its package of modules beside it.
const Names kWorldModules = {"__init__.py", "eo.py",        "eoserv.py",       "eoserv_config.py",
                             "eqf.py",      "owneronly.py", "pubs.py",         "quests.py",
                             "report.py",   "reoserv.py",   "reoserv_json.py", "serverpubs.py"};
const Names kToolsSince1_3 = Joined({Names{"verity_worldtool.py"}, Names(Under("worldimport", kWorldModules))});
// 1.3.0: the migration guide (docs/MIGRATING_FROM_EOSERV.md), in the tools package and in both server packages: an
// operator moving a server starts from either.
const Names kGuideSince1_3 = {kGuide};
// 1.3.0: the Compose stack that runs a release's Linux programs (docs/server/DOCKER.md), copied unchanged from
// server/docker/ into the Linux tarball. The one list to change. compose.release.yml builds with the package folder as
// its context, so the folder's .dockerignore keeps docker/secrets/ out of the build.
const std::vector<std::pair<std::string, std::string>> kDockerLayout = {
    {".dockerignore", "release-root.dockerignore"},
    {"docker/compose.yml", "compose.yml"},
    {"docker/compose.release.yml", "compose.release.yml"},
    {"docker/Dockerfile.release", "Dockerfile.release"},
    {"docker/Dockerfile.release.dockerignore", "Dockerfile.release.dockerignore"},
};
Names DockerSince1_3()
{
    Names out;
    for (const auto& entry : kDockerLayout) {
        out.push_back(entry.first);
    }
    return out;
}
// 1.1.0: the 0.3.29K client's page beside the 0.0.28 one (VERSIONS_PLAN 4.3), a whole page of its own: one page serves
// one client (3.3), and each page's verity-version.json is its own build's.
const Names kWebSite0329k =
    Under(kSite0329k, {"index.html", "verity_client-0.3.29k.js", "verity_client-0.3.29k.wasm", "verity-loader.js",
                       "verity-build.js", "verity-site.json", "verity-version.json"});
// 1.3.0: each page's icons and web app manifest (branding/README.md), as client/web holds them.
const Names kPageIcons = {"verity.webmanifest",
                          "icons/favicon.svg",
                          "icons/favicon-16.png",
                          "icons/favicon-32.png",
                          "icons/apple-touch-icon-180.png",
                          "icons/icon-192.png",
                          "icons/icon-512.png",
                          "icons/icon-maskable-512.png"};
const Names kWebIconsSince1_3 = Joined({Names(Under("site", kPageIcons)), Names(Under(kSite0329k, kPageIcons))});
const Names kPresetVersions = {"0.0.28", "0.3.29k", "0.3.29k-extended"};
// 1.2.0: the 0.3.29K client with its fixes on and the server's 0.3 extras (presets/0.3.29k-extended/README.txt).
const std::set<std::string> kPresetsSince1_2 = {"0.3.29k-extended"};
const Names kPresetSite = {"setup.ini", "verity-site.json"};
const Names kPresetServer = {"verity.ini.fragment"};
// Each preset's README (what the preset is and how to use it) goes in every package that ships the preset.
constexpr const char* kPresetReadme = "README.txt";

Names PresetPaths(bool since1_2, const Names& names)
{
    Names out;
    for (const std::string& version : kPresetVersions) {
        if (kPresetsSince1_2.contains(version) != since1_2) {
            continue;
        }
        for (const std::string& name : names) {
            out.push_back("presets/" + version + "/" + name);
        }
    }
    return out;
}

const Names kServerPresetNames = Joined({kPresetServer, Names{kPresetReadme}});
const Names kWebPresets = PresetPaths(false, kPresetSite);
const Names kServerPresets = PresetPaths(false, kServerPresetNames);
const Names kWebPresets1_2 = PresetPaths(true, kPresetSite);
const Names kServerPresets1_2 = PresetPaths(true, kServerPresetNames);

std::vector<Package> MakePackages()
{
    const Names docker = DockerSince1_3();
    const Names serverAllowed = {"presets/*/verity.ini.fragment", "presets/*/README.txt", kGuide};
    std::vector<Package> packages;
    packages.push_back(
        {"windows",
         "server-windows-x64",
         "zip",
         Joined({kCommonAllowed, kServerExtras, Names{"verity-server.exe", "verity-dbtool.exe"}, serverAllowed}),
         Joined({kCommonRequired, kServerExtras, Names{"verity-server.exe", "verity-dbtool.exe"}}),
         {{"1.1.0", kServerPresets}, {"1.2.0", kServerPresets1_2}, {"1.3.0", kGuideSince1_3}}});
    packages.push_back(
        {"linux",
         "server-linux-x64",
         "tar.gz",
         Joined({kCommonAllowed, kServerExtras, Names{"verity-server", "verity-dbtool"}, serverAllowed, docker}),
         Joined({kCommonRequired, kServerExtras, Names{"verity-server", "verity-dbtool"}}),
         {{"1.1.0", kServerPresets}, {"1.2.0", kServerPresets1_2}, {"1.3.0", Joined({kGuideSince1_3, docker})}}});
    const std::string site0329kScripts = std::string(kSite0329k) + "/verity-*.js";
    packages.push_back(
        {"web",
         "web",
         "zip",
         Joined({kCommonAllowed, kWebSite, kWebSite0329k, kWebIconsSince1_3,
                 Names{"site/verity-*.js", site0329kScripts, "examples/setup.ini", "presets/*/setup.ini",
                       "presets/*/verity-site.json", "presets/*/README.txt"}}),
         Joined({kCommonRequired, kWebSite, Names{"examples/setup.ini"}}),
         {{"1.1.0", Joined({kWebPresets, kWebSite0329k})}, {"1.2.0", kWebPresets1_2}, {"1.3.0", kWebIconsSince1_3}}});
    packages.push_back(
        {"tools",
         "tools",
         "zip",
         Joined({kCommonAllowed, kToolsFiles, kToolsSince1_1, kToolsSince1_3, kGuideSince1_3,
                 Names{"fonts/MS_Sans_Serif-*.eofont", "fonts/Arial-*.eofont"}}),
         Joined({kCommonRequired, kToolsFiles, Names{"fonts/MS_Sans_Serif-8.eofont", "fonts/Arial-7.eofont"}}),
         {{"1.1.0", kToolsSince1_1}, {"1.3.0", Joined({kToolsSince1_3, kGuideSince1_3})}}});
    return packages;
}

bool AtLeast(const std::string& version, const std::string& since)
{
    return VersionKey(version) >= VersionKey(since);
}

// The path's parts, as PurePosixPath gives them: no empty or "." parts.
Names PartsOf(const std::string& path)
{
    Names parts;
    std::size_t at = 0;
    if (!path.empty() && path[0] == '/') {
        parts.emplace_back("/");
    }
    while (at <= path.size()) {
        const std::size_t slash = std::min(path.find('/', at), path.size());
        const std::string part = path.substr(at, slash - at);
        if (!part.empty() && part != ".") {
            parts.push_back(part);
        }
        at = slash + 1;
    }
    return parts;
}

// The names in `folder` matching `pattern`, sorted, as pathlib's glob finds them (without case on Windows).
Names Glob(const fs::path& folder, const std::string& pattern)
{
    Names out;
    std::error_code error;
    if (!fs::is_directory(folder, error)) {
        return out;
    }
    for (const auto& entry : fs::directory_iterator(folder, error)) {
        const std::string name = reinterpret_cast<const char*>(entry.path().filename().u8string().c_str());
        const bool matches =
            kWindows ? NameMatches(tools::Lower(name), tools::Lower(pattern)) : NameMatches(name, pattern);
        if (matches) {
            out.push_back(name);
        }
    }
    std::sort(out.begin(), out.end());
    return out;
}

// A path for a message, with the system's separators (a name joined with '/' shows '\' on Windows, as pathlib shows
// it).
std::string PathText(const fs::path& path)
{
    const std::u8string text = fs::path(path).make_preferred().u8string();
    return std::string(text.begin(), text.end());
}

std::string Read(const fs::path& path)
{
    std::error_code error;
    if (!fs::is_regular_file(path, error)) {
        throw ReleaseError(PathText(path) + ": not built (run without --no-build)");
    }
    return ReadFile(path);
}

// Python's repr of a JSON member read back, for a message: a string in quotes, a missing one as None.
std::string ReprOf(const tools::JsonValue* value)
{
    if (value == nullptr) {
        return "None";
    }
    if (value->kind == tools::JsonValue::Kind::String) {
        return "'" + value->text + "'";
    }
    return tools::WriteJson(*value);
}

tools::JsonValue ReadJson(const std::string& text)
{
    tools::JsonReading reading;
    reading.wholeNumbersOnly = false;
    reading.repeatedMembers = true;
    return tools::ParseJson(text, reading);
}

void Say(const std::function<void(const std::string&)>& say, const std::string& line)
{
    if (say) {
        say(line);
    }
}

void Run(const Layout& layout, const std::vector<std::string>& command, const tools::Environment& env,
         const std::function<void(const std::string&)>& say)
{
    Say(say, "$ " + tools::ShownCommand(command));
    tools::RunOptions options;
    options.folder = layout.repo;
    options.environment = &env;
    options.out = [](std::string_view piece) {
        std::fwrite(piece.data(), 1, piece.size(), stdout);
        std::fflush(stdout);
    };
    int code = 0;
    try {
        code = tools::RunProcess(command, options);
    } catch (const std::runtime_error& e) {
        throw ReleaseError(e.what());
    }
    if (code != 0) {
        throw ReleaseError("failed (" + std::to_string(code) + "): " + tools::ShownCommand(command));
    }
}

std::string PythonFor(const tools::Environment& env)
{
    const auto python = tools::FindPython(env);
    if (!python) {
        throw ReleaseError("no Python on PATH for client/tools/build.py (set VERITY_PYTHON)");
    }
    return PathText(*python);
}

void BuildWindows(const Layout& layout, const std::function<void(const std::string&)>& say)
{
    tools::Environment env;
    try {
        env = tools::WithMsvcEnvironment(tools::CurrentEnvironment());
    } catch (const std::runtime_error& e) {
        throw ReleaseError(e.what());
    }
    Run(layout, {"cmake", "--preset", "windows-clang-release"}, env, say);
    Run(layout, {"cmake", "--build", "--preset", "windows-clang-release", "--target", "verity-server", "verity-dbtool"},
        env, say);
}

void BuildWeb(const Layout& layout, const std::function<void(const std::string&)>& say)
{
    const tools::Environment env = tools::CurrentEnvironment();
    for (const char* client : {"0.0.28", "0.3.29k"}) {
        Run(layout,
            {PythonFor(env), "-I", PathText(layout.repo / "client" / "tools" / "build.py"), "web", "--config",
             "Release", "--operator", "--client", client},
            env, say);
    }
}

void BuildFontgen(const Layout& layout, const std::function<void(const std::string&)>& say)
{
    const tools::Environment env = tools::CurrentEnvironment();
    Run(layout,
        {PythonFor(env), "-I", PathText(layout.repo / "client" / "tools" / "build.py"), "native", "--config", "Release",
         "--target", "verity_fontgen"},
        env, say);
}

void BuildLinux(const Layout& layout, const std::function<void(const std::string&)>& say)
{
    const tools::Environment env = tools::CurrentEnvironment();
    if (!tools::FindProgram("docker", env)) {
        throw ReleaseError("docker not found: install Docker for the Linux package, or pass --no-linux");
    }
    fs::remove_all(layout.linuxBuild);
    Run(layout,
        {"docker", "build", "-f", "server/docker/Dockerfile", "--build-arg", "JOBS=2", "--target", "release-bin",
         "--output", "type=local,dest=" + PathText(layout.linuxBuild), "."},
        env, say);
}

void CheckWindowsVersion(const Layout& layout, const std::string& version)
{
    for (const std::string exe : {"verity-server.exe", "verity-dbtool.exe"}) {
        const std::string program = exe.substr(0, exe.size() - 4);
        tools::ProcessOutput result;
        try {
            result = tools::CaptureProcess({PathText(layout.windowsBuild / exe), "--version"});
        } catch (const std::runtime_error& e) {
            throw ReleaseError(e.what());
        }
        const std::string printed = tools::StripBlanks(result.output);
        if (printed != program + " " + version) {
            throw ReleaseError(exe + " --version printed '" + printed + "', not " + program + " " + version +
                               ": rebuild it");
        }
    }
}

void CheckLinuxVersion(const Layout& layout, const std::string& version)
{
    for (const std::string name : {"verity-server", "verity-dbtool"}) {
        if (Read(layout.linuxBuild / name).find(version + std::string(1, '\0')) == std::string::npos) {
            throw ReleaseError(name + " (Linux) does not carry the version " + version + ": rebuild it");
        }
    }
}

// The faces drawn afresh into out/release-fonts (Fonts.h), as the tools package's fonts/.
Files DrawFonts(const Layout& layout, const std::function<void(const std::string&)>& say)
{
    fonts::Make(layout.freeFonts, layout.fontgen, layout.repo, [](std::string_view piece) {
        std::fwrite(piece.data(), 1, piece.size(), stdout);
        std::fflush(stdout);
    });
    Files files;
    std::size_t faces = 0;
    for (const auto& entry : fs::recursive_directory_iterator(layout.freeFonts)) {
        if (entry.is_regular_file()) {
            const std::u8string relative = entry.path().lexically_relative(layout.freeFonts).generic_u8string();
            files["fonts/" + std::string(relative.begin(), relative.end())] = ReadFile(entry.path());
            if (entry.path().parent_path() == layout.freeFonts && entry.path().extension() == ".eofont") {
                ++faces;
            }
        }
    }
    Say(say, "fonts: " + std::to_string(faces) + " faces in " + PathText(layout.freeFonts));
    return files;
}

// A pin of client/tools/soundfont.py: the string a line `NAME = "..."` (or f"...", whose {OTHER} is another pin)
// gives it.
std::string PinOf(const std::string& source, const std::string& name, int depth = 0)
{
    for (const std::string& line : tools::SplitLines(source)) {
        if (line.rfind(name + " = ", 0) != 0) {
            continue;
        }
        std::string value = line.substr(name.size() + 3);
        const bool formatted = !value.empty() && value[0] == 'f';
        if (formatted) {
            value.erase(0, 1);
        }
        if (value.size() < 2 || value.front() != '"' || value.back() != '"') {
            break;
        }
        value = value.substr(1, value.size() - 2);
        if (formatted && depth < 4) {
            for (std::size_t open = value.find('{'); open != std::string::npos; open = value.find('{', open)) {
                const std::size_t close = value.find('}', open);
                if (close == std::string::npos) {
                    break;
                }
                const std::string other = PinOf(source, value.substr(open + 1, close - open - 1), depth + 1);
                value.replace(open, close - open + 1, other);
                open += other.size();
            }
        }
        return value;
    }
    throw ReleaseError("client/tools/soundfont.py: no " + name + " pin");
}

} // namespace

std::vector<std::string> Package::RequiredFor(const std::optional<std::string>& version) const
{
    std::vector<std::string> files = required;
    for (const Since& since : requiredSince) {
        if (!version || AtLeast(*version, since.version)) {
            files.insert(files.end(), since.files.begin(), since.files.end());
        }
    }
    return files;
}

const std::vector<Package>& Packages()
{
    static const std::vector<Package> packages = MakePackages();
    return packages;
}

const Package& PackageOf(const std::string& key)
{
    for (const Package& package : Packages()) {
        if (package.key == key) {
            return package;
        }
    }
    throw std::out_of_range("no package " + key);
}

const std::vector<std::string>& ServerPresets()
{
    return kServerPresets;
}
const std::vector<std::string>& ServerPresets1_2()
{
    return kServerPresets1_2;
}
const std::vector<std::string>& WebPresets()
{
    return kWebPresets;
}
const std::vector<std::string>& WebPresets1_2()
{
    return kWebPresets1_2;
}
const std::vector<std::string>& WebSite()
{
    return kWebSite;
}
const std::vector<std::string>& WebSite0329k()
{
    return kWebSite0329k;
}
const std::vector<std::string>& PageIcons()
{
    return kPageIcons;
}
const std::vector<std::string>& ToolsFiles()
{
    return kToolsFiles;
}
const std::vector<std::string>& ToolsSince1_1()
{
    return kToolsSince1_1;
}
const std::vector<std::string>& ToolsSince1_3()
{
    return kToolsSince1_3;
}
const std::vector<std::string>& WorldModules()
{
    return kWorldModules;
}
const std::vector<std::string>& PresetVersions()
{
    return kPresetVersions;
}
const std::vector<std::pair<std::string, std::string>>& DockerLayout()
{
    return kDockerLayout;
}

Layout::Layout(fs::path root)
    : repo(std::move(root)), windowsBuild(repo / "build" / "windows-clang-release" / "server"),
      webBuild(repo / "build" / "client-web-release-operator"),
      webBuild0329k(repo / "build" / "client-web-release-operator-0.3.29k"),
      linuxBuild(repo / "out" / "release-linux-bin"),
      fontgen(repo / "build" / "client-native-release" / "verity_fontgen.exe"),
      freeFonts(repo / "out" / "release-fonts"), cache(repo / "out" / "release-cache"),
      dockerSource(repo / "server" / "docker"), presets(repo / "presets")
{
}

std::vector<int> VersionKey(const std::string& version)
{
    std::vector<int> key;
    std::size_t at = 0;
    while (true) {
        const std::size_t dot = std::min(version.find('.', at), version.size());
        const std::string part = version.substr(at, dot - at);
        if (part.empty() || part.size() > 9 || part.find_first_not_of("0123456789") != std::string::npos) {
            throw ReleaseError("'" + version + "' is not a version of numbers");
        }
        key.push_back(std::stoi(part));
        if (dot == version.size()) {
            return key;
        }
        at = dot + 1;
    }
}

bool NameMatches(const std::string& name, const std::string& pattern)
{
    // Backtracking over the last '*': each other item matches one character.
    std::size_t n = 0;
    std::size_t p = 0;
    std::size_t starAt = std::string::npos;
    std::size_t resumeAt = 0;
    auto oneMatches = [&](std::size_t& at, char ch) {
        // at: the item's start in the pattern; moved past it. A '[' with no closing ']' is a plain '['.
        const auto c = static_cast<unsigned char>(ch);
        auto patternAt = [&](std::size_t i) { return static_cast<unsigned char>(pattern[i]); };
        if (pattern[at] == '?') {
            ++at;
            return true;
        }
        if (pattern[at] == '[') {
            std::size_t end = at + 1;
            if (end < pattern.size() && pattern[end] == '!') {
                ++end;
            }
            if (end < pattern.size() && pattern[end] == ']') {
                ++end;
            }
            end = pattern.find(']', end);
            if (end != std::string::npos) {
                std::size_t i = at + 1;
                const bool negated = pattern[i] == '!';
                if (negated) {
                    ++i;
                }
                bool found = false;
                while (i < end) {
                    if (i + 2 < end && pattern[i + 1] == '-') {
                        found = found || (patternAt(i) <= c && c <= patternAt(i + 2));
                        i += 3;
                    } else {
                        found = found || patternAt(i) == c;
                        ++i;
                    }
                }
                at = end + 1;
                return found != negated;
            }
        }
        return patternAt(at++) == c;
    };
    while (n < name.size()) {
        if (p < pattern.size() && pattern[p] == '*') {
            starAt = ++p;
            resumeAt = n;
            continue;
        }
        std::size_t next = p;
        if (p < pattern.size() && oneMatches(next, name[n])) {
            p = next;
            ++n;
            continue;
        }
        if (starAt == std::string::npos) {
            return false;
        }
        p = starAt;
        n = ++resumeAt;
    }
    while (p < pattern.size() && pattern[p] == '*') {
        ++p;
    }
    return p == pattern.size();
}

std::string Version(const Layout& layout)
{
    const std::string text = tools::StripBlanks(ReadFile(layout.repo / "VERSION"));
    const Names parts = [&] {
        Names out;
        std::istringstream in(text);
        for (std::string part; std::getline(in, part, '.');) {
            out.push_back(part);
        }
        if (!text.empty() && text.back() == '.') {
            out.emplace_back();
        }
        return out;
    }();
    const bool numbers = std::all_of(parts.begin(), parts.end(), [](const std::string& part) {
        return !part.empty() && part.find_first_not_of("0123456789") == std::string::npos;
    });
    if (parts.size() != 3 || !numbers) {
        throw ReleaseError("VERSION is '" + text + "', not MAJOR.MINOR.PATCH");
    }
    return text;
}

std::string PackageStem(const std::string& version, const Package& package)
{
    return std::string(kProject) + "-" + version + "-" + package.name;
}

std::string PackageFile(const std::string& version, const Package& package)
{
    return PackageStem(version, package) + "." + package.archive;
}

std::optional<std::string> DeniedReason(const std::string& path, const std::string* data)
{
    const Names parts = PartsOf(path);
    const std::string base = parts.empty() ? std::string() : parts.back();
    const std::string name = tools::Lower(base);
    const std::size_t dot = base.rfind('.');
    const std::string suffix = dot != std::string::npos && dot > 0 && dot + 1 < base.size() ? base.substr(dot) : "";
    if (kDeniedSuffixes.contains(tools::Lower(suffix))) {
        return "its type (" + suffix + ") is game data, a font, a sound bank, a database, a key or a debug file";
    }
    for (std::size_t i = 0; i + 1 < parts.size(); ++i) {
        const std::string folder = tools::Lower(parts[i]);
        if (kDeniedFolders.contains(folder) || folder.rfind("tdx", 0) == 0) {
            return "it is under " + parts[i] + "/, a game data or library folder";
        }
    }
    for (const std::string& pattern : kDeniedNames) {
        if (NameMatches(name, pattern)) {
            return "its name matches " + pattern;
        }
    }
    if (data != nullptr) {
        for (const std::string& text : kDeniedText) {
            if (data->find(text) != std::string::npos) {
                return "it contains " + text;
            }
        }
    }
    return std::nullopt;
}

std::vector<std::string> CheckFiles(const Package& package, const Files& files,
                                    const std::optional<std::string>& version)
{
    std::vector<std::string> problems;
    for (const auto& [path, data] : files) {
        if (const auto reason = DeniedReason(path, &data)) {
            problems.push_back(path + ": denied: " + *reason);
        } else if (std::none_of(package.allowed.begin(), package.allowed.end(),
                                [&](const std::string& pattern) { return NameMatches(path, pattern); })) {
            problems.push_back(path + ": not on the " + package.name + " allow-list");
        }
    }
    for (const std::string& path : package.RequiredFor(version)) {
        if (!files.contains(path)) {
            problems.push_back(path + ": required and missing");
        }
    }
    return problems;
}

std::string ManifestText(const Files& files)
{
    std::string text;
    for (const auto& [path, data] : files) {
        if (path != kManifest) {
            text += (text.empty() ? "" : "\n") + Sha256Hex(data) + "  " + path;
        }
    }
    return text + "\n";
}

std::vector<std::string> CheckManifest(const Files& files)
{
    const auto manifest = files.find(kManifest);
    if (manifest == files.end()) {
        return {std::string(kManifest) + ": missing"};
    }
    std::map<std::string, std::string> listed;
    for (const std::string& line : tools::SplitLines(manifest->second)) {
        const std::size_t gap = line.find("  ");
        if (gap == std::string::npos) {
            listed[""] = line;
        } else {
            listed[line.substr(gap + 2)] = line.substr(0, gap);
        }
    }
    std::vector<std::string> problems;
    for (const auto& entry : files) {
        if (entry.first != kManifest && !listed.contains(entry.first)) {
            problems.push_back(entry.first + ": in the package, not in " + kManifest);
        }
    }
    for (const auto& entry : listed) {
        if (!files.contains(entry.first)) {
            problems.push_back(entry.first + ": in " + kManifest + ", not in the package");
        }
    }
    for (const auto& [path, digest] : listed) {
        const auto file = files.find(path);
        if (file != files.end() && Sha256Hex(file->second) != digest) {
            problems.push_back(path + ": its SHA-256 differs from " + kManifest);
        }
    }
    return problems;
}

std::vector<std::string> CheckFonts(const Files& files, const Files& drawn)
{
    std::vector<std::string> problems;
    for (const auto& [path, data] : files) {
        if (path.ends_with(".eofont")) {
            const auto face = drawn.find(path);
            if (face == drawn.end() || face->second != data) {
                problems.push_back(path + ": a font this run did not draw from the free fonts");
            }
        }
    }
    return problems;
}

std::int64_t SourceDate(const Layout& layout, const tools::Environment& env)
{
    constexpr std::int64_t kFirstZipTime = 315532800; // 1980-01-01, the earliest time a zip holds
    const auto epoch = env.find("SOURCE_DATE_EPOCH");
    if (epoch != env.end() && !epoch->second.empty()) {
        const std::string digits = tools::StripBlanks(epoch->second);
        const std::size_t first = !digits.empty() && (digits[0] == '-' || digits[0] == '+') ? 1 : 0;
        if (digits.size() == first || digits.size() > 18 ||
            digits.find_first_not_of("0123456789", first) != std::string::npos) {
            throw ReleaseError("SOURCE_DATE_EPOCH is '" + epoch->second + "', not a whole number of seconds");
        }
        return std::stoll(digits);
    }
    try {
        tools::RunOptions options;
        options.folder = layout.repo;
        const tools::ProcessOutput git = tools::CaptureProcess({"git", "log", "-1", "--format=%ct"}, options);
        const Names lines = tools::SplitLines(git.output);
        const std::string last = lines.empty() ? std::string() : tools::StripBlanks(lines.back());
        if (git.code == 0 && !last.empty() && last.size() <= 18 &&
            last.find_first_not_of("0123456789") == std::string::npos) {
            return std::stoll(last);
        }
    } catch (const std::runtime_error&) {
        // no git: the earliest time
    }
    return kFirstZipTime;
}

bool IsExecutable(const std::string& path)
{
    return path == "verity-server" || path == "verity-dbtool";
}

void WriteArchive(const fs::path& target, const std::string& stem, const std::string& kind, const Files& files,
                  std::int64_t when)
{
    WriteFile(target, kind == "zip" ? WriteZip(stem, files, when) : Gzip(WriteTar(stem, files, when, IsExecutable)));
}

void CheckEntry(const std::string& name, const std::string& stem)
{
    const Names parts = PartsOf(name);
    if (parts.empty() || parts[0] == "/" || std::find(parts.begin(), parts.end(), "..") != parts.end() ||
        parts[0] != stem) {
        throw ReleaseError(name + ": outside the package's folder " + stem + "/");
    }
}

Files ReadArchive(const fs::path& path, const std::string& stem)
{
    const std::string fileName = PathText(path.filename());
    std::vector<Entry> entries;
    try {
        const std::string bytes = ReadFile(path);
        entries = fileName.ends_with(".zip") ? ReadZip(bytes) : ReadTar(Gunzip(bytes));
    } catch (const std::runtime_error& e) {
        throw ReleaseError(fileName + ": " + e.what());
    }
    const bool zip = fileName.ends_with(".zip");
    for (const Entry& entry : entries) {
        CheckEntry(entry.name, stem);
        if (!zip && entry.kind != Entry::Kind::File && entry.kind != Entry::Kind::Folder) {
            throw ReleaseError(fileName + ": " + entry.name + " is not a plain file or folder");
        }
    }
    Files files;
    for (Entry& entry : entries) {
        if (entry.kind != Entry::Kind::File) {
            continue;
        }
        const Names parts = PartsOf(entry.name);
        std::string relative;
        for (std::size_t i = 1; i < parts.size(); ++i) {
            relative += (i > 1 ? "/" : "") + parts[i];
        }
        if (!relative.empty()) {
            files[relative] = std::move(entry.data);
        }
    }
    return files;
}

std::vector<std::string> Verify(const fs::path& path, const Package& package, const std::string& version)
{
    const std::string fileName = PathText(path.filename());
    const std::string expected = PackageFile(version, package);
    if (fileName != expected) {
        return {fileName + ": expected the name " + expected};
    }
    const Files files = ReadArchive(path, PackageStem(version, package));
    std::vector<std::string> problems = CheckFiles(package, files, version);
    for (std::string& problem : CheckManifest(files)) {
        problems.push_back(std::move(problem));
    }
    const auto stamped = files.find("VERSION");
    if (stamped == files.end() || tools::StripBlanks(stamped->second) != version) {
        problems.push_back("VERSION: not " + version);
    }
    for (std::string& problem : problems) {
        problem = fileName + ": " + problem;
    }
    return problems;
}

const Package& PackageFor(const fs::path& path, const std::string& version)
{
    const std::string fileName = PathText(path.filename());
    for (const Package& package : Packages()) {
        if (fileName == PackageFile(version, package)) {
            return package;
        }
    }
    throw ReleaseError(fileName + ": not a " + kProject + " " + version + " package name");
}

Files CommonFiles(const Layout& layout, const std::string& version, const fs::path& quickstart)
{
    Files files{{"QUICKSTART.md", Read(quickstart)},
                {"CHANGELOG.md", Read(layout.repo / "CHANGELOG.md")},
                {"VERSION", version + "\n"}};
    for (const std::string& pattern : kRootNotices) {
        for (const std::string& name : Glob(layout.repo, pattern)) {
            std::error_code error;
            if (fs::is_regular_file(layout.repo / name, error)) {
                files[name] = ReadFile(layout.repo / name);
            }
        }
    }
    return files;
}

bool ChangelogHas(const Layout& layout, const std::string& version)
{
    const Names lines = tools::SplitLines(ReadFile(layout.repo / "CHANGELOG.md"));
    return std::any_of(lines.begin(), lines.end(),
                       [&](const std::string& line) { return tools::StripBlanks(line) == "## " + version; });
}

Files PresetFiles(const Layout& layout, const std::vector<std::string>& names)
{
    Files files;
    for (const std::string& version : kPresetVersions) {
        for (const std::string& name : names) {
            const fs::path path = layout.presets / version / name;
            std::error_code error;
            if (fs::is_regular_file(path, error)) {
                files["presets/" + version + "/" + name] = ReadFile(path);
            }
        }
    }
    return files;
}

Files ServerFiles(const Layout& layout, const std::string& version, const std::map<std::string, fs::path>& binaries,
                  bool docker)
{
    Files files = CommonFiles(layout, version, layout.repo / "tools" / "release" / "server" / "QUICKSTART.md");
    if (docker && AtLeast(version, "1.3.0")) {
        for (const auto& [packed, name] : kDockerLayout) {
            const fs::path path = layout.dockerSource / name;
            std::error_code error;
            if (!fs::is_regular_file(path, error)) {
                throw ReleaseError(PathText(path) +
                                   ": missing (the Linux tarball's Docker files come from server/docker/)");
            }
            files[packed] = ReadFile(path);
        }
    }
    Update(files, PresetFiles(layout, kServerPresetNames));
    files[kGuide] = Read(layout.repo / "docs" / kGuide);
    files["config/verity.example.ini"] = Read(layout.repo / "server" / "config" / "verity.example.ini");
    for (const char* schema : {"schema.sqlite.sql", "schema.mysql.sql"}) {
        files[std::string("sql/") + schema] = Read(layout.repo / "server" / "sql" / schema);
    }
    for (const auto& [name, path] : binaries) {
        files[name] = Read(path);
    }
    return files;
}

Files SiteFiles(const std::string& version, const std::string& folder, const fs::path& build,
                const std::string& program, const std::string& client)
{
    Names names = {"index.html", program + ".js", program + ".wasm", "verity-site.json", "verity-version.json"};
    for (const std::string& script : Glob(build, "verity-*.js")) {
        names.push_back(script);
    }
    if (AtLeast(version, "1.3.0")) {
        names.insert(names.end(), kPageIcons.begin(), kPageIcons.end());
    }
    Files files;
    for (const std::string& name : names) {
        files[folder + "/" + name] = Read(build / name);
    }
    const tools::JsonValue stamped = ReadJson(files[folder + "/verity-version.json"]);
    const tools::JsonValue* stampedVersion = stamped.find("version");
    if (stampedVersion == nullptr || stampedVersion->kind != tools::JsonValue::Kind::String ||
        stampedVersion->text != version) {
        throw ReleaseError(folder + "'s verity-version.json says " + ReprOf(stampedVersion) + ", not " + version +
                           ": rebuild it");
    }
    if (files[folder + "/verity-build.js"].find("verityTestHooks = false") == std::string::npos) {
        throw ReleaseError(folder + " is not the operator release (verity-build.js keeps test hooks)");
    }
    const tools::JsonValue site = ReadJson(files[folder + "/verity-site.json"]);
    const tools::JsonValue* siteClient = site.find("client");
    const tools::JsonValue* clientVersion = siteClient != nullptr ? siteClient->find("version") : nullptr;
    const bool loads = clientVersion == nullptr
                           ? client == "0.0.28"
                           : clientVersion->kind == tools::JsonValue::Kind::String && clientVersion->text == client;
    if (!loads) {
        throw ReleaseError(folder + "'s verity-site.json does not load the " + client + " client");
    }
    return files;
}

Files WebFiles(const Layout& layout, const std::string& version)
{
    const fs::path web = layout.repo / "tools" / "release" / "web";
    Files files = CommonFiles(layout, version, web / "QUICKSTART.md");
    files["examples/setup.ini"] = Read(web / "setup.ini");
    Update(files, PresetFiles(layout, Joined({kPresetSite, Names{kPresetReadme}})));
    Update(files, SiteFiles(version, "site", layout.webBuild, "verity_client", "0.0.28"));
    Update(files, SiteFiles(version, kSite0329k, layout.webBuild0329k, "verity_client-0.3.29k", "0.3.29k"));
    return files;
}

Files ToolsPackageFiles(const Layout& layout, const std::string& version, const Files& fonts,
                        const std::string& licence)
{
    Files files = CommonFiles(layout, version, layout.repo / "tools" / "release" / "tools" / "QUICKSTART.md");
    const fs::path tools = layout.repo / "client" / "tools";
    for (const char* name :
         {"assets.py", "egfpatch.py", "soundfont.py", "startup-assets.json", "startup-assets-0.3.29k.json"}) {
        files[name] = Read(tools / name);
    }
    for (const std::string& name : kToolsSince1_3) {
        files[name] = Read(tools / name);
    }
    files[kGuide] = Read(layout.repo / "docs" / kGuide);
    files["LICENSE-GeneralUser-GS.txt"] = licence;
    for (const auto& [path, data] : fonts) {
        files[path] = data;
    }
    return files;
}

std::string MusicLicence(const Layout& layout)
{
    const std::string soundfont = ReadFile(layout.repo / "client" / "tools" / "soundfont.py");
    const std::string name = PinOf(soundfont, "LICENSE_NAME");
    const std::string url = PinOf(soundfont, "LICENSE_URL");
    const std::string sha256 = PinOf(soundfont, "LICENSE_SHA256");
    const fonts::Source source{url.c_str(), name.c_str(), sha256.c_str()};
    try {
        return fonts::Fetch(source, layout.cache);
    } catch (const std::runtime_error& e) {
        throw ReleaseError(e.what());
    }
}

fs::path Pack(const fs::path& out, const std::string& version, const std::string& key, Files files, std::int64_t when,
              const Files& drawn, const std::function<void(const std::string&)>& say)
{
    const Package& package = PackageOf(key);
    files.erase(kManifest);
    files[kManifest] = ManifestText(files);
    std::vector<std::string> problems = CheckFiles(package, files, version);
    for (std::string& problem : CheckFonts(files, drawn)) {
        problems.push_back(std::move(problem));
    }
    auto joined = [](const std::vector<std::string>& lines) {
        std::string text;
        for (const std::string& line : lines) {
            text += "\n  " + line;
        }
        return text;
    };
    if (!problems.empty()) {
        throw ReleaseError(package.name + ": refusing to pack:" + joined(problems));
    }
    const fs::path target = out / PackageFile(version, package);
    WriteArchive(target, PackageStem(version, package), package.archive, files, when);
    problems = Verify(target, package, version);
    if (!problems.empty()) {
        fs::remove(target);
        throw ReleaseError("the package failed its own check:" + joined(problems));
    }
    Say(say, "packed " + PathText(target.filename()) + ": " + std::to_string(files.size()) + " files, " +
                 std::to_string(fs::file_size(target)) + " bytes");
    return target;
}

void WriteSums(const fs::path& out, std::vector<fs::path> targets)
{
    std::sort(targets.begin(), targets.end());
    std::string text;
    for (const fs::path& target : targets) {
        text += (text.empty() ? "" : "\n") + Sha256Hex(ReadFile(target)) + "  " + PathText(target.filename());
    }
    WriteFile(out / "SHA256SUMS", text + "\n");
}

std::string Usage()
{
    return "usage: verity-release [--out DIR] [--no-build] [--no-linux] [--verify PACKAGE [PACKAGE ...]]\n"
           "       verity-release fonts OUT [--fontgen EXE]\n"
           "       verity-release font-compare ORIGINAL OTHER [--png FILE] [--json FILE]\n";
}

Options ParseOptions(const std::vector<std::string>& arguments)
{
    Options options;
    for (std::size_t i = 0; i < arguments.size(); ++i) {
        const std::string& argument = arguments[i];
        if (argument == "-h" || argument == "--help") {
            options.help = true;
        } else if (argument == "--no-build") {
            options.noBuild = true;
        } else if (argument == "--no-linux") {
            options.noLinux = true;
        } else if (argument == "--out" || argument.rfind("--out=", 0) == 0) {
            if (argument == "--out" && i + 1 == arguments.size()) {
                throw std::invalid_argument("--out: expected one argument");
            }
            options.out = fs::path(
                reinterpret_cast<const char8_t*>((argument == "--out" ? arguments[++i] : argument.substr(6)).c_str()));
        } else if (argument == "--verify") {
            options.verify.clear();
            while (i + 1 < arguments.size() && arguments[i + 1].rfind("-", 0) != 0) {
                options.verify.emplace_back(reinterpret_cast<const char8_t*>(arguments[++i].c_str()));
            }
            if (options.verify.empty()) {
                throw std::invalid_argument("--verify: expected at least one argument");
            }
        } else {
            throw std::invalid_argument("unrecognized arguments: " + argument);
        }
    }
    return options;
}

int Release(const Options& options, const Layout& layout, const std::function<void(const std::string&)>& say)
{
    const std::string version = Version(layout);
    if (!options.verify.empty()) {
        std::vector<std::string> problems;
        for (const fs::path& path : options.verify) {
            for (std::string& problem : Verify(path, PackageFor(path, version), version)) {
                problems.push_back(std::move(problem));
            }
        }
        for (const std::string& problem : problems) {
            Say(say, problem);
        }
        Say(say, problems.empty() ? "release: " + std::to_string(options.verify.size()) + " package(s) verified"
                                  : "release: verify FAILED");
        return problems.empty() ? 0 : 1;
    }
    if (!ChangelogHas(layout, version)) {
        throw ReleaseError("CHANGELOG.md has no '## " + version + "' entry");
    }
    if (!options.noBuild) {
        BuildWindows(layout, say);
        BuildWeb(layout, say);
        BuildFontgen(layout, say);
        if (!options.noLinux) {
            BuildLinux(layout, say);
        }
    }
    CheckWindowsVersion(layout, version);
    if (!options.noLinux) {
        CheckLinuxVersion(layout, version);
    }
    const std::int64_t when = SourceDate(layout, tools::CurrentEnvironment());
    const fs::path out = options.out.empty() ? layout.repo / "out" / "release" : options.out;
    fs::create_directories(out);
    for (const std::string& stale : Glob(out, std::string(kProject) + "-*")) {
        fs::remove(out / stale);
    }
    std::vector<fs::path> targets;
    targets.push_back(Pack(out, version, "windows",
                           ServerFiles(layout, version,
                                       {{"verity-server.exe", layout.windowsBuild / "verity-server.exe"},
                                        {"verity-dbtool.exe", layout.windowsBuild / "verity-dbtool.exe"}}),
                           when, {}, say));
    if (!options.noLinux) {
        targets.push_back(Pack(out, version, "linux",
                               ServerFiles(layout, version,
                                           {{"verity-server", layout.linuxBuild / "verity-server"},
                                            {"verity-dbtool", layout.linuxBuild / "verity-dbtool"}},
                                           true),
                               when, {}, say));
    }
    targets.push_back(Pack(out, version, "web", WebFiles(layout, version), when, {}, say));
    const Files drawn = DrawFonts(layout, say);
    targets.push_back(
        Pack(out, version, "tools", ToolsPackageFiles(layout, version, drawn, MusicLicence(layout)), when, drawn, say));
    WriteSums(out, targets);
    Say(say,
        "release: " + version + " in " + PathText(out) + (options.noLinux ? " (no Linux package: --no-linux)" : ""));
    return 0;
}

} // namespace verity::release
