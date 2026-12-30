#ifndef KEYMONK_TRIE_HPP
#define KEYMONK_TRIE_HPP

#include "../include/trie_format.h"

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace keymonk {

class Trie {
public:
    Trie() = default;
    ~Trie();

    Trie(const Trie&) = delete;
    Trie& operator=(const Trie&) = delete;
    Trie(Trie&& other) noexcept;
    Trie& operator=(Trie&& other) noexcept;

    bool load(const char* path, std::string* out_err = nullptr);
    void unload();

    bool is_loaded() const { return mapped_ != nullptr; }
    uint32_t num_nodes() const { return num_nodes_; }
    uint32_t num_words() const { return num_words_; }
    uint32_t surface_bytes() const { return surface_bytes_; }

    const KmTrieNode* root() const {
        return (is_loaded() && num_nodes_ > 0) ? &nodes_[0] : nullptr;
    }

    const KmTrieNode* node_at(uint32_t node_idx) const {
        return (is_loaded() && node_idx < num_nodes_) ? &nodes_[node_idx] : nullptr;
    }

    // Binary search over node's children sorted ascending by key_id.
    // Returns nullptr if not found or out of bounds; optionally writes child index.
    const KmTrieNode* find_child(uint32_t node_idx, uint8_t key_id, uint32_t* out_child_idx = nullptr) const;

    // Exact folded ASCII ('a'..'z') prefix traversal from root; returns node index or UINT32_MAX.
    uint32_t find_prefix(std::string_view folded_ascii) const;

    const KmWordEntry* word_at(uint32_t word_id) const {
        return (is_loaded() && word_id < num_words_) ? &words_[word_id] : nullptr;
    }

    std::string_view word_surface(const KmWordEntry& entry) const;

    template <typename Fn>
    void for_each_homograph(int32_t head_word_id, Fn&& fn) const {
        if (!is_loaded() || head_word_id < 0) return;
        uint32_t cur = static_cast<uint32_t>(head_word_id);
        uint32_t steps = 0;
        while (cur != KM_TRIE_NO_HOMOGRAPH && cur < num_words_ && steps < num_words_) {
            const KmWordEntry& entry = words_[cur];
            fn(cur, entry);
            cur = entry.next_homograph_word_id;
            ++steps;
        }
    }

private:
    void* mapped_ = nullptr;
    size_t mapped_size_ = 0;

    const KmTrieHeader* header_ = nullptr;
    const KmTrieNode* nodes_ = nullptr;
    const KmWordEntry* words_ = nullptr;
    const char* surface_ = nullptr;

    uint32_t num_nodes_ = 0;
    uint32_t num_words_ = 0;
    uint32_t surface_bytes_ = 0;
};

} // namespace keymonk

#endif // KEYMONK_TRIE_HPP
