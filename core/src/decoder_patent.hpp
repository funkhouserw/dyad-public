#ifndef KEYMONK_DECODER_PATENT_HPP
#define KEYMONK_DECODER_PATENT_HPP

#include "../include/keymonk_c.h"
#include "preprocess.hpp"
#include "trie.hpp"

#include <array>
#include <cstdint>
#include <vector>

namespace keymonk {

class PatentDecoder {
public:
    bool set_layout(const km_key_rect_t* keys, int32_t key_count);
    bool has_layout() const { return has_layout_; }
    float key_w() const { return median_w_; }
    float key_h() const { return median_h_; }

    int32_t decode(
        const Trie& trie,
        const km_point_t* points,
        int32_t point_count,
        km_candidate_t* out_candidates,
        int32_t max_candidates
    ) const;

private:
    struct KeyGeom {
        bool  valid = false;
        float cx = 0.0f;
        float cy = 0.0f;
        float w = 0.0f;
        float h = 0.0f;
    };

    std::array<KeyGeom, 26> keys_{};
    bool  has_layout_ = false;
    float median_w_ = 35.0f;
    float median_h_ = 46.0f;
};

} // namespace keymonk

#endif // KEYMONK_DECODER_PATENT_HPP
