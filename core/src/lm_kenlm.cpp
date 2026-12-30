#include "lm_kenlm.hpp"

#include "lm/config.hh"
#include "lm/model.hh"
#include "lm/virtual_interface.hh"
#include "util/mmap.hh"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <exception>
#include <vector>

namespace keymonk {

namespace {

constexpr const char* kBenchVocab[] = {
    "the", "of", "and", "to", "a", "in", "is", "it", "you", "that",
    "he", "was", "for", "on", "are", "with", "as", "I", "his", "they",
    "be", "at", "one", "have", "this", "from", "or", "had", "by", "hot",
    "but", "some", "what", "there", "we", "can", "out", "other", "were", "all",
    "your", "when", "up", "use", "word", "how", "said", "an", "each", "she",
    "which", "do", "their", "time", "if", "will", "way", "about", "many", "then",
    "them", "would", "write", "like", "so", "these", "her", "long", "make", "thing",
    "see", "him", "two", "has", "look", "more", "day", "could", "go", "come",
    "did", "my", "sound", "no", "most", "number", "who", "over", "know", "water",
    "than", "call", "first", "people", "may", "down", "side", "been", "now", "find",
    "hello", "tomorrow", "minimum", "going", "want", "need", "good", "right", "think", "work",
    "de", "que", "nao", "uma", "para", "com", "und", "der", "die", "das"
};
constexpr size_t kBenchVocabCount = sizeof(kBenchVocab) / sizeof(kBenchVocab[0]);

inline void copy_err(char* dst, size_t cap, const char* msg) {
    if (!dst || cap == 0) return;
    if (!msg) {
        dst[0] = '\0';
        return;
    }
    std::snprintf(dst, cap, "%s", msg);
}

} // namespace

KenLMManager::KenLMManager() = default;
KenLMManager::~KenLMManager() = default;

bool KenLMManager::load_lazy(
    int32_t slot,
    const char* path,
    double* out_load_ms,
    std::string* out_err
) {
    if (out_load_ms) *out_load_ms = 0.0;
    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) {
        if (out_err) *out_err = "invalid KenLM slot index";
        return false;
    }
    if (!path || !*path) {
        if (out_err) *out_err = "empty KenLM path";
        return false;
    }

    unload(slot);

    const auto t0 = std::chrono::steady_clock::now();
    try {
        lm::ngram::Config config;
        config.load_method = util::LAZY;
        config.show_progress = false;
        config.messages = nullptr;
        config.arpa_complain = lm::ngram::Config::NONE;

        std::unique_ptr<lm::base::Model> loaded(lm::ngram::LoadVirtual(path, config));
        const auto t1 = std::chrono::steady_clock::now();
        const double ms = std::chrono::duration<double, std::milli>(t1 - t0).count();

        slots_[static_cast<size_t>(slot)].model = std::move(loaded);
        slots_[static_cast<size_t>(slot)].load_ms = ms;
        if (out_load_ms) *out_load_ms = ms;
        if (out_err) out_err->clear();
        return true;
    } catch (const std::exception& e) {
        if (out_err) *out_err = e.what();
        return false;
    } catch (...) {
        if (out_err) *out_err = "unknown exception loading KenLM";
        return false;
    }
}

void KenLMManager::unload(int32_t slot) {
    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) return;
    slots_[static_cast<size_t>(slot)].model.reset();
    slots_[static_cast<size_t>(slot)].load_ms = 0.0;
}

bool KenLMManager::is_loaded(int32_t slot) const {
    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) return false;
    return slots_[static_cast<size_t>(slot)].model != nullptr;
}

const lm::base::Model* KenLMManager::model(int32_t slot) const {
    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) return nullptr;
    return slots_[static_cast<size_t>(slot)].model.get();
}

bool KenLMManager::bench(
    int32_t slot,
    int32_t num_queries,
    km_kenlm_bench_result_t* out_res
) const {
    if (!out_res) return false;
    std::memset(out_res, 0, sizeof(*out_res));

    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) {
        copy_err(out_res->error, sizeof(out_res->error), "invalid KenLM slot index");
        return false;
    }
    const Slot& s = slots_[static_cast<size_t>(slot)];
    if (!s.model) {
        copy_err(out_res->error, sizeof(out_res->error), "KenLM slot not loaded");
        return false;
    }
    if (num_queries <= 0) {
        copy_err(out_res->error, sizeof(out_res->error), "num_queries must be > 0");
        return false;
    }

    const lm::base::Model& lm_model = *s.model;
    const lm::base::Vocabulary& vocab = lm_model.BaseVocabulary();
    const size_t state_size = lm_model.StateSize();

    std::vector<uint8_t> state_a(state_size, 0);
    std::vector<uint8_t> state_b(state_size, 0);
    void* cur_state = state_a.data();
    void* next_state = state_b.data();

    lm_model.BeginSentenceWrite(cur_state);

    // Deterministic LCG across kBenchVocab so benchmark is reproducible and touches real n-grams.
    uint64_t rng = 0x9E3779B97F4A7C15ULL;
    double sum = 0.0;

    const auto t0 = std::chrono::steady_clock::now();
    for (int32_t i = 0; i < num_queries; ++i) {
        if ((i & 3) == 0) {
            lm_model.BeginSentenceWrite(cur_state);
        }
        rng = rng * 6364136223846793005ULL + 1442695040888963407ULL;
        const size_t idx = static_cast<size_t>((rng >> 32) % kBenchVocabCount);
        const lm::WordIndex wid = vocab.Index(kBenchVocab[idx]);
        const float lp = lm_model.BaseScore(cur_state, wid, next_state);
        sum += static_cast<double>(lp);
        std::swap(cur_state, next_state);
    }
    const auto t1 = std::chrono::steady_clock::now();

    out_res->ok = 1;
    out_res->queries_run = num_queries;
    out_res->load_ms = s.load_ms;
    out_res->query_total_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
    out_res->sum_score = sum;
    return true;
}

bool KenLMManager::score_word_ln(
    int32_t slot,
    const char* prev2,
    const char* prev1,
    const char* word,
    float* out_ln_prob
) const {
    if (!out_ln_prob || !word || !*word) return false;
    if (slot < 0 || slot >= KM_MAX_KENLM_SLOTS) return false;
    const Slot& s = slots_[static_cast<size_t>(slot)];
    if (!s.model) return false;

    const lm::base::Model& lm_model = *s.model;
    const lm::base::Vocabulary& vocab = lm_model.BaseVocabulary();
    const lm::WordIndex unk_id = vocab.NotFound();

    auto lookup_wid = [&](const char* tok) -> lm::WordIndex {
        if (!tok || !*tok) return unk_id;
        lm::WordIndex wid = vocab.Index(tok);
        if (wid != unk_id) return wid;
        std::string lower;
        bool has_upper = false;
        for (const unsigned char* p = reinterpret_cast<const unsigned char*>(tok); *p; ++p) {
            if (*p >= 'A' && *p <= 'Z') {
                has_upper = true;
                lower.push_back(static_cast<char>(*p - 'A' + 'a'));
            } else {
                lower.push_back(static_cast<char>(*p));
            }
        }
        if (has_upper) {
            return vocab.Index(lower);
        }
        return unk_id;
    };

    // Only apply n-gram context scoring when left context actually exists.
    // For isolated words (no prev1), let the caller use the cleaner wordfreq trie unigram.
    if (!prev1 || !*prev1) {
        return false;
    }

    const lm::WordIndex target_wid = lookup_wid(word);
    if (target_wid == unk_id) return false;

    const size_t state_size = lm_model.StateSize();
    // KENLM_MAX_ORDER=3 states are tiny (<= 64 bytes); stack buffer avoids heap allocation per candidate.
    alignas(16) uint8_t buf_a[128]{};
    alignas(16) uint8_t buf_b[128]{};
    std::vector<uint8_t> heap_a, heap_b;
    void* cur_state = buf_a;
    void* next_state = buf_b;
    if (state_size > sizeof(buf_a)) {
        heap_a.assign(state_size, 0);
        heap_b.assign(state_size, 0);
        cur_state = heap_a.data();
        next_state = heap_b.data();
    }

    lm_model.NullContextWrite(cur_state);
    if (prev2 && *prev2) {
        const lm::WordIndex w2 = lookup_wid(prev2);
        lm_model.BaseScore(cur_state, w2, next_state);
        std::swap(cur_state, next_state);
    }
    const lm::WordIndex w1 = lookup_wid(prev1);
    lm_model.BaseScore(cur_state, w1, next_state);
    std::swap(cur_state, next_state);

    const float log10_p = lm_model.BaseScore(cur_state, target_wid, next_state);
    constexpr float kLn10 = 2.302585092994046f;
    *out_ln_prob = log10_p * kLn10;
    return true;
}

} // namespace keymonk
