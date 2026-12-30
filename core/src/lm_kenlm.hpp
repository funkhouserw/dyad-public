#ifndef KEYMONK_LM_KENLM_HPP
#define KEYMONK_LM_KENLM_HPP

#include "../include/keymonk_c.h"

#include <array>
#include <cstdint>
#include <memory>
#include <string>

namespace lm {
namespace base {
class Model;
} // namespace base
} // namespace lm

namespace keymonk {

class KenLMManager {
public:
    KenLMManager();
    ~KenLMManager();

    KenLMManager(const KenLMManager&) = delete;
    KenLMManager& operator=(const KenLMManager&) = delete;

    // Explicitly enforces config.load_method = util::LAZY (zero malloc+read on Darwin/iOS).
    bool load_lazy(
        int32_t slot,
        const char* path,
        double* out_load_ms,
        std::string* out_err
    );

    void unload(int32_t slot);
    bool is_loaded(int32_t slot) const;

    bool bench(
        int32_t slot,
        int32_t num_queries,
        km_kenlm_bench_result_t* out_res
    ) const;

    // Returns natural-log P(word | prev2, prev1). Returns false if slot unloaded or word is <unk>.
    bool score_word_ln(
        int32_t slot,
        const char* prev2,
        const char* prev1,
        const char* word,
        float* out_ln_prob
    ) const;

    const lm::base::Model* model(int32_t slot) const;

private:
    struct Slot {
        std::unique_ptr<lm::base::Model> model;
        double load_ms = 0.0;
    };

    std::array<Slot, KM_MAX_KENLM_SLOTS> slots_;
};

} // namespace keymonk

#endif // KEYMONK_LM_KENLM_HPP
