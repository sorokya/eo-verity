#include "verity/tools/Fingerprint.h"

#include <sodium.h>

#include <stdexcept>

namespace verity::tools {

struct Sha256::State {
    crypto_hash_sha256_state hash{};
    bool done = false;
};

Sha256::Sha256() : state_(std::make_unique<State>())
{
    if (sodium_init() < 0) {
        throw std::runtime_error("libsodium cannot start");
    }
    crypto_hash_sha256_init(&state_->hash);
}

Sha256::~Sha256() = default;

void Sha256::update(std::string_view bytes)
{
    if (state_->done) {
        throw std::logic_error("Sha256::update after hex()");
    }
    crypto_hash_sha256_update(&state_->hash, reinterpret_cast<const unsigned char*>(bytes.data()), bytes.size());
}

std::string Sha256::hex()
{
    if (state_->done) {
        throw std::logic_error("Sha256::hex called twice");
    }
    state_->done = true;
    unsigned char digest[crypto_hash_sha256_BYTES];
    crypto_hash_sha256_final(&state_->hash, digest);
    static const char digits[] = "0123456789abcdef";
    std::string out;
    out.reserve(2 * sizeof digest);
    for (const unsigned char b : digest) {
        out += digits[b >> 4U];
        out += digits[b & 0x0FU];
    }
    return out;
}

std::string Sha256Hex(std::string_view bytes)
{
    Sha256 sha;
    sha.update(bytes);
    return sha.hex();
}

void Fingerprint::field(char tag, std::string_view text)
{
    const std::string head = std::string(1, tag) + std::to_string(text.size()) + ":";
    sha_.update(head);
    sha_.update(text);
}

void Fingerprint::value(const std::optional<std::string>& v)
{
    if (v) {
        field('V', *v);
    } else {
        sha_.update("N");
    }
}

std::string Fingerprint::finish(std::string_view options)
{
    sha_.update("O");
    sha_.update(options);
    return "sha256:" + sha_.hex();
}

} // namespace verity::tools
