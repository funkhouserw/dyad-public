#ifndef KEYMONK_TRIE_FORMAT_H
#define KEYMONK_TRIE_FORMAT_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Binary layout of lexicon_<lang>.trie (little-endian, 16-byte aligned structs):
 *   [KmTrieHeader]                  (24 bytes, padded to 32 bytes for alignment)
 *   [KmTrieNode * num_nodes]        (16 bytes each)
 *   [KmWordEntry * num_words]       (16 bytes each)
 *   [char surface_blob[surface_bytes]]  (NFC UTF-8, not necessarily NUL-terminated)
 *
 * Edge key_id:
 *   0..25  -> 'a'..'z' (26-key QWERTY 100% of the time across EN, PT, DE)
 *   255    -> root node
 *
 * Children of each node are stored contiguously at
 *   nodes[node.first_child_idx .. node.first_child_idx + node.child_count - 1]
 * sorted strictly ascending by key_id.
 */

#define KM_TRIE_MAGIC 0x52544D4Bu /* "KMTR" little-endian */
#define KM_TRIE_VERSION 1u
#define KM_TRIE_NO_WORD (-1)
#define KM_TRIE_NO_HOMOGRAPH 0xFFFFFFFFu
#define KM_TRIE_KEY_ROOT 255u

/* KmWordEntry.flags bits */
#define KM_WORD_FLAG_CONTRACTION_OR_DIACRITIC (1u << 0)
#define KM_WORD_FLAG_SHORTHAND                (1u << 1)
#define KM_WORD_FLAG_CAPITALIZED              (1u << 2)

typedef struct KmTrieHeader {
    uint32_t magic;
    uint32_t version;
    uint32_t num_nodes;
    uint32_t num_words;
    uint32_t surface_bytes;
    uint32_t reserved0;
    uint32_t reserved1;
    uint32_t reserved2;
} KmTrieHeader;

typedef struct KmTrieNode {
    uint32_t first_child_idx;
    uint16_t child_count;
    uint8_t  key_id;
    uint8_t  flags;
    int32_t  word_id;                  /* head of homograph chain, or -1 */
    float    max_subtree_unigram_logp; /* max unigram_logp over subtree */
} KmTrieNode;

typedef struct KmWordEntry {
    uint32_t surface_offset;
    uint16_t surface_len;
    uint16_t flags;
    float    unigram_logp;
    uint32_t next_homograph_word_id;   /* KM_TRIE_NO_HOMOGRAPH if last */
} KmWordEntry;

#ifdef __cplusplus
static_assert(sizeof(KmTrieHeader) == 32, "KmTrieHeader must be 32 bytes");
static_assert(sizeof(KmTrieNode) == 16, "KmTrieNode must be 16 bytes");
static_assert(sizeof(KmWordEntry) == 16, "KmWordEntry must be 16 bytes");
}
#endif

#endif /* KEYMONK_TRIE_FORMAT_H */
