#ifndef KEYMONK_PERSONAL_LM_HPP
#define KEYMONK_PERSONAL_LM_HPP

#include <cstdint>
#include <string>
#include <unordered_map>

namespace keymonk {

/*
 * Lightweight on-device personal unigram + bigram frequency table.
 * Persisted as an atomic TSV file (no external dependencies).
 */
class PersonalLM {
public:
    void clear();
    void record_word(const char* word, const char* prev1 = nullptr);
    bool forget_word(const char* word);
    float boost_for(const char* word, const char* prev1 = nullptr) const;

    bool load(const char* path);
    bool save(const char* path) const;

    size_t unigram_count() const { return unigrams_.size(); }
    size_t bigram_count() const { return bigrams_.size(); }

private:
    std::unordered_map<std::string, uint32_t> unigrams_;
    std::unordered_map<std::string, uint32_t> bigrams_;
};

} // namespace keymonk

#endif // KEYMONK_PERSONAL_LM_HPP
