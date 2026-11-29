#include "tools/world/Pubs.h"

#include "tools/world/Number.h"
#include "tools/world/Python.h"

#include <algorithm>

namespace verity::tools::world {

namespace {

const std::array<PubKind, 4> kKinds = {{
    {"eif", "dat", 58, 900, false},
    {"enf", "dtn", 39, 900, false},
    {"esf", "dsl", 51, 900, true},
    {"ecf", "dat", 14, 250, false},
}};

std::string threeDigits(int number)
{
    std::string text = std::to_string(number);
    return std::string(text.size() < 3 ? 3 - text.size() : 0, '0') + text;
}

std::int64_t decodeAt(std::string_view data, std::size_t at, std::size_t width)
{
    if (at >= data.size()) {
        return 0;
    }
    return DecodeNumber(data.substr(at, width));
}

// str.lower() as far as a part name's test can tell: the letters a part name holds are ASCII, U+0130 lowers to two
// code points (i and U+0307), U+212A to k; every other letter lowers to one code point that is neither ASCII nor a
// digit, so it is kept as it is.
std::u32string lowerForTest(std::string_view name)
{
    std::u32string out;
    for (const char32_t code : py::CodePoints(name)) {
        if (code >= U'A' && code <= U'Z') {
            out += static_cast<char32_t>(code + (U'a' - U'A'));
        } else if (code == 0x130) {
            out += U'i';
            out += static_cast<char32_t>(0x307);
        } else if (code == 0x212A) {
            out += U'k';
        } else {
            out += code;
        }
    }
    return out;
}

std::u32string ascii(std::string_view text)
{
    return std::u32string(text.begin(), text.end());
}

// _read: the file's bytes, or false when it cannot be read.
bool readQuietly(const std::string& path, std::string& data)
{
    try {
        data = py::ReadFile(path);
        return true;
    } catch (const py::OsError&) {
        return false;
    }
}

bool hasMagic(const PubKind& kind, const std::string& data)
{
    return data.size() >= kPubHeader && data.compare(0, 3, kind.Magic()) == 0;
}

std::string generic(std::string path)
{
    const std::string_view sep = py::Sep();
    if (sep != "/") {
        std::replace(path.begin(), path.end(), sep.front(), '/');
    }
    return path;
}

std::vector<std::string> checkKind(const std::string& folder, const PubKind& kind)
{
    const std::string first = py::Join(folder, kind.PartName(1));
    std::string data;
    if (!readQuietly(first, data) || !hasMagic(kind, data)) {
        return {};
    }
    const std::int64_t total = DecodeNumber(std::string_view(data).substr(7, 2));
    std::vector<std::pair<std::string, std::size_t>> parts;
    for (int part = 1;; ++part) {
        const std::string path = py::Join(folder, kind.PartName(part));
        if (part > 1 && (!readQuietly(path, data) || !hasMagic(kind, data))) {
            break;
        }
        std::size_t records = 0;
        std::size_t at = kPubHeader;
        while (at < data.size()) {
            const std::size_t size = PubRecordSize(kind, data, at);
            if (size == 0) {
                return {generic(path) + ": record " + std::to_string(records + 1) + " runs past the end of the file"};
            }
            at += size;
            ++records;
        }
        parts.emplace_back(path, records);
    }
    std::int64_t loaded = 0;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (loaded >= total) {
            break;
        }
        const auto& [path, records] = parts[i];
        const bool last = i + 1 == parts.size();
        if (records > kind.perPart || (!last && records != kind.perPart)) {
            const std::string per = std::to_string(kind.perPart);
            return {generic(path) + ": " + std::to_string(records) + " records, and the 0.0.28 client reads " + per +
                    " from each part but the last, up to " + per +
                    " from the last (a 0.3 Pub Studio file: save it with the 0.0.28 Pub Studio)"};
        }
        loaded += static_cast<std::int64_t>(records);
    }
    if (loaded < total) {
        return {generic(first) + ": the header counts " + std::to_string(total) + " records, the parts hold " +
                std::to_string(loaded)};
    }
    return {};
}

} // namespace

std::string PubKind::Magic() const
{
    std::string magic(name);
    for (char& c : magic) {
        c = static_cast<char>(c - 'a' + 'A');
    }
    return magic;
}

std::string PubKind::PartName(int part) const
{
    return std::string(prefix) + threeDigits(part) + "." + name;
}

const std::array<PubKind, 4>& PubKinds()
{
    return kKinds;
}

const PubKind& PubKindNamed(std::string_view name)
{
    for (const PubKind& kind : kKinds) {
        if (name == kind.name) {
            return kind;
        }
    }
    throw std::out_of_range("no pub kind " + std::string(name));
}

std::size_t PubRecordSize(const PubKind& kind, std::string_view data, std::size_t at)
{
    std::size_t size = 0;
    if (kind.twoNames) {
        if (at + 2 > data.size()) {
            return 0;
        }
        size = 2 + static_cast<std::size_t>(decodeAt(data, at, 1) + decodeAt(data, at + 1, 1)) + kind.fixed;
    } else {
        if (at + 1 > data.size()) {
            return 0;
        }
        size = 1 + static_cast<std::size_t>(decodeAt(data, at, 1)) + kind.fixed;
    }
    return at + size <= data.size() ? size : 0;
}

std::int64_t Pub::Count() const
{
    return decodeAt(header, 7, 2);
}

std::string Pub::NameOf(std::size_t index) const
{
    const std::string& record = records.at(index);
    const auto length = static_cast<std::size_t>(decodeAt(record, 0, 1));
    const std::size_t start = kind->twoNames ? 2 : 1;
    return start < record.size() ? record.substr(start, length) : std::string();
}

std::string Pub::FixedOf(std::size_t index) const
{
    const std::string& record = records.at(index);
    return record.substr(record.size() - kind->fixed);
}

std::int64_t Pub::Field(std::size_t index, PubField at) const
{
    return decodeAt(FixedOf(index), at.offset, at.width);
}

void Pub::SetField(std::size_t index, PubField at, std::int64_t value)
{
    std::string& record = records.at(index);
    const std::string bytes = EncodeNumber(value, static_cast<int>(at.width));
    record.replace(record.size() - kind->fixed + at.offset, at.width, bytes);
}

std::vector<std::string> PubSourceParts(const std::string& first)
{
    const auto [folder, base] = py::Split(first);
    const std::size_t at = base.find("001");
    std::vector<std::string> parts{first};
    if (at == std::string::npos) {
        return parts;
    }
    for (int number = 2; number < 1000; ++number) {
        const std::string path = py::Join(folder, base.substr(0, at) + threeDigits(number) + base.substr(at + 3));
        if (!py::IsFile(path)) {
            break;
        }
        parts.push_back(path);
    }
    return parts;
}

Pub ReadSourcePub(const PubKind& kind, const std::string& first)
{
    const std::vector<std::string> paths = PubSourceParts(first);
    Pub pub;
    pub.kind = &kind;
    bool haveHeader = false;
    for (const std::string& path : paths) {
        const std::string data = py::ReadFile(path);
        if (!hasMagic(kind, data)) {
            if (!haveHeader) {
                const std::string magic = kind.Magic();
                throw PubError(path + ": not an " + magic + " file (no " + magic + " header)");
            }
            break;
        }
        if (!haveHeader) {
            pub.header = data.substr(0, kPubHeader);
            haveHeader = true;
        }
        pub.partsRead.push_back(path);
        const auto total = static_cast<std::size_t>(pub.Count());
        std::size_t at = kPubHeader;
        while (pub.records.size() < total && at < data.size()) {
            const std::size_t size = PubRecordSize(kind, data, at);
            if (size == 0) {
                throw PubError(path + ": record " + std::to_string(pub.records.size() + 1) +
                               " runs past the end of the file");
            }
            pub.records.push_back(data.substr(at, size));
            at += size;
        }
        if (pub.records.size() >= total) {
            break;
        }
    }
    const auto total = static_cast<std::size_t>(pub.Count());
    if (pub.records.size() < total) {
        throw PubError(paths.front() + ": the header counts " + std::to_string(total) + " records, the files hold " +
                       std::to_string(pub.records.size()));
    }
    return pub;
}

std::vector<std::string> SplitPub(const Pub& pub)
{
    std::vector<std::string> parts;
    const std::size_t per = pub.kind->perPart;
    for (std::size_t start = 0; start < std::max<std::size_t>(pub.records.size(), 1); start += per) {
        std::string part = pub.header;
        for (std::size_t i = start; i < std::min(start + per, pub.records.size()); ++i) {
            part += pub.records[i];
        }
        parts.push_back(std::move(part));
    }
    return parts;
}

std::vector<std::pair<std::string, std::size_t>> WritePubParts(const Pub& pub, const std::string& folder)
{
    std::vector<std::pair<std::string, std::size_t>> written;
    int number = 1;
    for (const std::string& data : SplitPub(pub)) {
        const std::string name = pub.kind->PartName(number++);
        py::WriteFile(py::Join(folder, name), data);
        written.emplace_back(name, data.size() - kPubHeader);
    }
    return written;
}

bool IsPubPart(const PubKind& kind, std::string_view name)
{
    const std::u32string lower = lowerForTest(name);
    const std::u32string prefix = ascii(kind.prefix);
    const std::u32string suffix = U"." + ascii(kind.name);
    if (lower.size() != prefix.size() + 7 || lower.compare(0, prefix.size(), prefix) != 0 ||
        lower.compare(lower.size() - suffix.size(), suffix.size(), suffix) != 0) {
        return false;
    }
    for (std::size_t i = prefix.size(); i < prefix.size() + 3; ++i) {
        if (!py::IsDigit(lower[i])) {
            return false;
        }
    }
    return true;
}

std::vector<std::string> PubPartFiles(const PubKind& kind, const std::string& folder)
{
    std::vector<std::string> files;
    if (!py::IsDir(folder)) {
        return files;
    }
    for (const std::string& name : py::ListDirSorted(folder)) {
        if (IsPubPart(kind, name)) {
            files.push_back(py::Join(folder, name));
        }
    }
    return files;
}

void RemovePubParts(const PubKind& kind, const std::string& folder)
{
    for (const std::string& path : PubPartFiles(kind, folder)) {
        py::RemoveFile(path);
    }
}

std::vector<std::string> CheckPubParts(const std::string& folder)
{
    std::vector<std::string> problems;
    for (const PubKind& kind : kKinds) {
        for (std::string& problem : checkKind(folder, kind)) {
            problems.push_back(std::move(problem));
        }
    }
    return problems;
}

} // namespace verity::tools::world
