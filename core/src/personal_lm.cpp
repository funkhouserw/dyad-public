#include "personal_lm.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <sstream>

namespace keymonk {

namespace {

constexpr float kMaxPersonalBoost = 3.5f;
constexpr float kUnigramBoostWeight = 0.35f;
constexpr float kBigramBoostWeight = 0.55f;

std::string to_lower_ascii(const char* s) {
    if (!s) return {};
    std::string out;
    for (const unsigned char* p = reinterpret_cast<const unsigned char*>(s); *p; ++p) {
        out.push_back(static_cast<char>(std::tolower(*p)));
    }
    return out;
}

std::string sanitize_token(const char* s) {
    if (!s) return {};
    std::string out;
    for (const unsigned char* p = reinterpret_cast<const unsigned char*>(s); *p; ++p) {
        if (*p == '\t' || *p == '\n' || *p == '\r') continue;
        out.push_back(static_cast<char>(*p));
    }
    return out;
}

} // namespace

void PersonalLM::clear() {
    unigrams_.clear();
    bigrams_.clear();
}

void PersonalLM::record_word(const char* word, const char* prev1) {
    const std::string w = sanitize_token(word);
    if (w.empty() || w.size() >= 64) return;
    ++unigrams_[w];

    if (prev1 && *prev1) {
        const std::string p = sanitize_token(to_lower_ascii(prev1).c_str());
        if (!p.empty() && p.size() < 64) {
            std::string key;
            key.reserve(p.size() + 1 + w.size());
            key.append(p);
            key.push_back('\t');
            key.append(w);
            ++bigrams_[std::move(key)];
        }
    }
}

bool PersonalLM::forget_word(const char* word) {
    const std::string w = sanitize_token(word);
    if (w.empty() || w.size() >= 64) return false;
    const std::string wl = to_lower_ascii(w.c_str());

    bool removed = false;
    removed |= (unigrams_.erase(w) > 0);
    if (wl != w) {
        removed |= (unigrams_.erase(wl) > 0);
    }

    for (auto it = bigrams_.begin(); it != bigrams_.end(); ) {
        const size_t sep = it->first.find('\t');
        if (sep != std::string::npos) {
            const std::string suffix = it->first.substr(sep + 1);
            if (suffix == w || suffix == wl || to_lower_ascii(suffix.c_str()) == wl) {
                it = bigrams_.erase(it);
                removed = true;
                continue;
            }
        }
        ++it;
    }
    return removed;
}

float PersonalLM::boost_for(const char* word, const char* prev1) const {
    if (!word || !*word) return 0.0f;
    uint32_t u = 0;
    auto uit = unigrams_.find(word);
    if (uit != unigrams_.end()) u = uit->second;

    uint32_t b = 0;
    if (prev1 && *prev1) {
        const std::string p = to_lower_ascii(prev1);
        std::string key;
        key.reserve(p.size() + 1 + std::char_traits<char>::length(word));
        key.append(p);
        key.push_back('\t');
        key.append(word);
        auto bit = bigrams_.find(key);
        if (bit != bigrams_.end()) b = bit->second;
    }

    if (u == 0 && b == 0) return 0.0f;
    const float boost = kUnigramBoostWeight * std::log1p(static_cast<float>(u))
                      + kBigramBoostWeight * std::log1p(static_cast<float>(b));
    return std::min(kMaxPersonalBoost, boost);
}

bool PersonalLM::load(const char* path) {
    if (!path || !*path) return false;
    std::ifstream in(path);
    if (!in.is_open()) return false;

    std::unordered_map<std::string, uint32_t> next_u;
    std::unordered_map<std::string, uint32_t> next_b;

    std::string line;
    while (std::getline(in, line)) {
        if (line.empty()) continue;
        if (line.size() > 2 && line[0] == 'U' && line[1] == '\t') {
            const size_t sep = line.rfind('\t');
            if (sep <= 2) continue;
            std::string w = line.substr(2, sep - 2);
            long cnt = std::strtol(line.c_str() + sep + 1, nullptr, 10);
            if (!w.empty() && cnt > 0) next_u[std::move(w)] = static_cast<uint32_t>(cnt);
        } else if (line.size() > 2 && line[0] == 'B' && line[1] == '\t') {
            const size_t sep = line.rfind('\t');
            if (sep <= 2) continue;
            std::string key = line.substr(2, sep - 2);
            long cnt = std::strtol(line.c_str() + sep + 1, nullptr, 10);
            if (key.find('\t') != std::string::npos && cnt > 0) {
                next_b[std::move(key)] = static_cast<uint32_t>(cnt);
            }
        }
    }

    unigrams_.swap(next_u);
    bigrams_.swap(next_b);
    return true;
}

bool PersonalLM::save(const char* path) const {
    if (!path || !*path) return false;
    const std::string tmp_path = std::string(path) + ".tmp";
    {
        std::ofstream out(tmp_path, std::ios::trunc);
        if (!out.is_open()) return false;
        for (const auto& kv : unigrams_) {
            out << "U\t" << kv.first << '\t' << kv.second << '\n';
        }
        for (const auto& kv : bigrams_) {
            out << "B\t" << kv.first << '\t' << kv.second << '\n';
        }
        out.flush();
        if (!out.good()) {
            std::remove(tmp_path.c_str());
            return false;
        }
    }
    if (std::rename(tmp_path.c_str(), path) != 0) {
        std::remove(tmp_path.c_str());
        return false;
    }
    return true;
}

} // namespace keymonk
