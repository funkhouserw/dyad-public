#include "trie.hpp"

#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace keymonk {

namespace {
void set_err(std::string* out_err, const std::string& msg) {
    if (out_err) *out_err = msg;
}
} // namespace

Trie::~Trie() {
    unload();
}

Trie::Trie(Trie&& other) noexcept
    : mapped_(other.mapped_),
      mapped_size_(other.mapped_size_),
      header_(other.header_),
      nodes_(other.nodes_),
      words_(other.words_),
      surface_(other.surface_),
      num_nodes_(other.num_nodes_),
      num_words_(other.num_words_),
      surface_bytes_(other.surface_bytes_) {
    other.mapped_ = nullptr;
    other.mapped_size_ = 0;
    other.header_ = nullptr;
    other.nodes_ = nullptr;
    other.words_ = nullptr;
    other.surface_ = nullptr;
    other.num_nodes_ = 0;
    other.num_words_ = 0;
    other.surface_bytes_ = 0;
}

Trie& Trie::operator=(Trie&& other) noexcept {
    if (this != &other) {
        unload();
        mapped_ = other.mapped_;
        mapped_size_ = other.mapped_size_;
        header_ = other.header_;
        nodes_ = other.nodes_;
        words_ = other.words_;
        surface_ = other.surface_;
        num_nodes_ = other.num_nodes_;
        num_words_ = other.num_words_;
        surface_bytes_ = other.surface_bytes_;

        other.mapped_ = nullptr;
        other.mapped_size_ = 0;
        other.header_ = nullptr;
        other.nodes_ = nullptr;
        other.words_ = nullptr;
        other.surface_ = nullptr;
        other.num_nodes_ = 0;
        other.num_words_ = 0;
        other.surface_bytes_ = 0;
    }
    return *this;
}

void Trie::unload() {
    if (mapped_ != nullptr) {
        munmap(mapped_, mapped_size_);
    }
    mapped_ = nullptr;
    mapped_size_ = 0;
    header_ = nullptr;
    nodes_ = nullptr;
    words_ = nullptr;
    surface_ = nullptr;
    num_nodes_ = 0;
    num_words_ = 0;
    surface_bytes_ = 0;
}

bool Trie::load(const char* path, std::string* out_err) {
    if (!path || !*path) {
        set_err(out_err, "empty trie path");
        return false;
    }

    int fd = open(path, O_RDONLY);
    if (fd < 0) {
        set_err(out_err, std::string("open failed: ") + std::strerror(errno));
        return false;
    }

    struct stat st {};
    if (fstat(fd, &st) != 0) {
        int e = errno;
        close(fd);
        set_err(out_err, std::string("fstat failed: ") + std::strerror(e));
        return false;
    }

    if (st.st_size < static_cast<off_t>(sizeof(KmTrieHeader))) {
        close(fd);
        set_err(out_err, "trie file smaller than header");
        return false;
    }

    size_t file_size = static_cast<size_t>(st.st_size);
    void* mem = mmap(nullptr, file_size, PROT_READ, MAP_PRIVATE, fd, 0);
    int mmap_err = errno;
    close(fd); // Mapping remains valid after fd close.

    if (mem == MAP_FAILED) {
        set_err(out_err, std::string("mmap failed: ") + std::strerror(mmap_err));
        return false;
    }

    const auto* hdr = reinterpret_cast<const KmTrieHeader*>(mem);
    if (hdr->magic != KM_TRIE_MAGIC) {
        munmap(mem, file_size);
        set_err(out_err, "invalid trie magic");
        return false;
    }
    if (hdr->version != KM_TRIE_VERSION) {
        munmap(mem, file_size);
        set_err(out_err, "unsupported trie version");
        return false;
    }
    if (hdr->num_nodes == 0) {
        munmap(mem, file_size);
        set_err(out_err, "trie has zero nodes");
        return false;
    }

    uint64_t nodes_bytes = static_cast<uint64_t>(hdr->num_nodes) * sizeof(KmTrieNode);
    uint64_t words_bytes = static_cast<uint64_t>(hdr->num_words) * sizeof(KmWordEntry);
    uint64_t total_needed = sizeof(KmTrieHeader) + nodes_bytes + words_bytes + hdr->surface_bytes;
    if (total_needed > static_cast<uint64_t>(file_size)) {
        munmap(mem, file_size);
        set_err(out_err, "trie file truncated relative to header counts");
        return false;
    }

    const uint8_t* base = reinterpret_cast<const uint8_t*>(mem);
    const auto* nodes_ptr = reinterpret_cast<const KmTrieNode*>(base + sizeof(KmTrieHeader));
    const auto* words_ptr = reinterpret_cast<const KmWordEntry*>(base + sizeof(KmTrieHeader) + nodes_bytes);
    const char* surf_ptr = reinterpret_cast<const char*>(base + sizeof(KmTrieHeader) + nodes_bytes + words_bytes);

    if (nodes_ptr[0].key_id != KM_TRIE_KEY_ROOT) {
        munmap(mem, file_size);
        set_err(out_err, "trie root node key_id != KM_TRIE_KEY_ROOT");
        return false;
    }
    if (static_cast<uint64_t>(nodes_ptr[0].first_child_idx) + nodes_ptr[0].child_count > hdr->num_nodes) {
        munmap(mem, file_size);
        set_err(out_err, "trie root child range out of bounds");
        return false;
    }

    // Atomic swap: only release the previously loaded mapping after all validation succeeds.
    unload();
    mapped_ = mem;
    mapped_size_ = file_size;
    header_ = hdr;
    nodes_ = nodes_ptr;
    words_ = words_ptr;
    surface_ = surf_ptr;
    num_nodes_ = hdr->num_nodes;
    num_words_ = hdr->num_words;
    surface_bytes_ = hdr->surface_bytes;
    return true;
}

const KmTrieNode* Trie::find_child(uint32_t node_idx, uint8_t key_id, uint32_t* out_child_idx) const {
    if (!is_loaded() || node_idx >= num_nodes_) return nullptr;
    const KmTrieNode& node = nodes_[node_idx];
    uint64_t begin_idx = node.first_child_idx;
    uint64_t end_idx = begin_idx + node.child_count;
    if (end_idx > num_nodes_) return nullptr;

    uint32_t lo = static_cast<uint32_t>(begin_idx);
    uint32_t hi = static_cast<uint32_t>(end_idx);
    while (lo < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        uint8_t mid_key = nodes_[mid].key_id;
        if (mid_key < key_id) {
            lo = mid + 1;
        } else if (mid_key > key_id) {
            hi = mid;
        } else {
            if (out_child_idx) *out_child_idx = mid;
            return &nodes_[mid];
        }
    }
    return nullptr;
}

uint32_t Trie::find_prefix(std::string_view folded_ascii) const {
    if (!is_loaded() || num_nodes_ == 0) return UINT32_MAX;
    uint32_t cur = 0;
    for (char ch : folded_ascii) {
        if (ch < 'a' || ch > 'z') return UINT32_MAX;
        uint8_t kid = static_cast<uint8_t>(ch - 'a');
        uint32_t child_idx = 0;
        if (!find_child(cur, kid, &child_idx)) return UINT32_MAX;
        cur = child_idx;
    }
    return cur;
}

std::string_view Trie::word_surface(const KmWordEntry& entry) const {
    if (!is_loaded()) return {};
    uint64_t end_off = static_cast<uint64_t>(entry.surface_offset) + entry.surface_len;
    if (end_off > surface_bytes_) return {};
    return std::string_view(surface_ + entry.surface_offset, entry.surface_len);
}

} // namespace keymonk
