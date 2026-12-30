#include <jni.h>
#include <android/log.h>

#include "keymonk_c.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <string>
#include <vector>

namespace {

constexpr const char* kLogTag = "KeymonkJNI";

inline km_engine_t* as_engine(jlong handle) {
    return reinterpret_cast<km_engine_t*>(static_cast<uintptr_t>(handle));
}

void append_json_escaped(std::string& out, const char* s) {
    if (!s) return;
    for (const unsigned char* p = reinterpret_cast<const unsigned char*>(s); *p; ++p) {
        unsigned char c = *p;
        switch (c) {
            case '"':  out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(c));
                }
                break;
        }
    }
}

void append_double(std::string& out, double v) {
    char buf[48];
    if (!std::isfinite(v)) {
        out += "0.0";
        return;
    }
    std::snprintf(buf, sizeof(buf), "%.6f", v);
    out += buf;
}

} // namespace

extern "C" {

JNIEXPORT jlong JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeCreate(
    JNIEnv* /*env*/,
    jclass /*clazz*/
) {
    km_engine_t* engine = km_engine_create();
    return static_cast<jlong>(reinterpret_cast<uintptr_t>(engine));
}

JNIEXPORT void JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeDestroy(
    JNIEnv* /*env*/,
    jclass /*clazz*/,
    jlong handle
) {
    km_engine_destroy(as_engine(handle));
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeSetLayout(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jbyteArray keyIds,
    jfloatArray xs,
    jfloatArray ys,
    jfloatArray ws,
    jfloatArray hs
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !keyIds || !xs || !ys || !ws || !hs) return 0;

    const jsize n = env->GetArrayLength(keyIds);
    if (n <= 0 ||
        env->GetArrayLength(xs) != n ||
        env->GetArrayLength(ys) != n ||
        env->GetArrayLength(ws) != n ||
        env->GetArrayLength(hs) != n) {
        return 0;
    }

    std::vector<jbyte> id_buf(static_cast<size_t>(n));
    std::vector<jfloat> x_buf(static_cast<size_t>(n));
    std::vector<jfloat> y_buf(static_cast<size_t>(n));
    std::vector<jfloat> w_buf(static_cast<size_t>(n));
    std::vector<jfloat> h_buf(static_cast<size_t>(n));

    env->GetByteArrayRegion(keyIds, 0, n, id_buf.data());
    env->GetFloatArrayRegion(xs, 0, n, x_buf.data());
    env->GetFloatArrayRegion(ys, 0, n, y_buf.data());
    env->GetFloatArrayRegion(ws, 0, n, w_buf.data());
    env->GetFloatArrayRegion(hs, 0, n, h_buf.data());

    std::vector<km_key_rect_t> rects(static_cast<size_t>(n));
    for (jsize i = 0; i < n; ++i) {
        size_t idx = static_cast<size_t>(i);
        rects[idx].key_id = static_cast<uint8_t>(id_buf[idx]);
        rects[idx].x = x_buf[idx];
        rects[idx].y = y_buf[idx];
        rects[idx].w = w_buf[idx];
        rects[idx].h = h_buf[idx];
    }

    return km_engine_set_layout(engine, rects.data(), static_cast<int32_t>(n));
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeLoadTrie(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jstring path
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !path) return 0;

    const char* c_path = env->GetStringUTFChars(path, nullptr);
    if (!c_path) return 0;
    const int32_t ok = km_engine_load_trie(engine, c_path);
    env->ReleaseStringUTFChars(path, c_path);
    return ok;
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeTrieWordCount(
    JNIEnv* /*env*/,
    jclass /*clazz*/,
    jlong handle
) {
    return km_engine_trie_word_count(as_engine(handle));
}

JNIEXPORT jdouble JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeLoadKenlmLazy(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jint slot,
    jstring path
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !path) return -1.0;

    const char* c_path = env->GetStringUTFChars(path, nullptr);
    if (!c_path) return -1.0;

    double load_ms = 0.0;
    char err_buf[256] = {0};
    const int32_t ok = km_engine_load_kenlm_lazy(
        engine,
        static_cast<int32_t>(slot),
        c_path,
        &load_ms,
        err_buf,
        static_cast<int32_t>(sizeof(err_buf))
    );
    env->ReleaseStringUTFChars(path, c_path);

    if (ok != 1) {
        __android_log_print(ANDROID_LOG_ERROR, kLogTag, "KenLM load failed (slot=%d): %s", slot, err_buf);
        return -1.0;
    }
    return load_ms >= 0.0 ? load_ms : 0.0;
}

JNIEXPORT void JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeUnloadKenlm(
    JNIEnv* /*env*/,
    jclass /*clazz*/,
    jlong handle,
    jint slot
) {
    km_engine_unload_kenlm(as_engine(handle), static_cast<int32_t>(slot));
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeKenlmLoaded(
    JNIEnv* /*env*/,
    jclass /*clazz*/,
    jlong handle,
    jint slot
) {
    return km_engine_kenlm_loaded(as_engine(handle), static_cast<int32_t>(slot));
}

JNIEXPORT jstring JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeDecodeBaselineA(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jdoubleArray tMs,
    jfloatArray xs,
    jfloatArray ys,
    jfloatArray sizes,
    jintArray pointerIds,
    jintArray types,
    jint maxCandidates
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !tMs || !xs || !ys || !sizes || !pointerIds || !types || maxCandidates <= 0) {
        return env->NewStringUTF("[]");
    }

    const jsize n = env->GetArrayLength(tMs);
    if (n <= 0 ||
        env->GetArrayLength(xs) != n ||
        env->GetArrayLength(ys) != n ||
        env->GetArrayLength(sizes) != n ||
        env->GetArrayLength(pointerIds) != n ||
        env->GetArrayLength(types) != n) {
        return env->NewStringUTF("[]");
    }

    std::vector<jdouble> t_buf(static_cast<size_t>(n));
    std::vector<jfloat> x_buf(static_cast<size_t>(n));
    std::vector<jfloat> y_buf(static_cast<size_t>(n));
    std::vector<jfloat> s_buf(static_cast<size_t>(n));
    std::vector<jint> pid_buf(static_cast<size_t>(n));
    std::vector<jint> type_buf(static_cast<size_t>(n));

    env->GetDoubleArrayRegion(tMs, 0, n, t_buf.data());
    env->GetFloatArrayRegion(xs, 0, n, x_buf.data());
    env->GetFloatArrayRegion(ys, 0, n, y_buf.data());
    env->GetFloatArrayRegion(sizes, 0, n, s_buf.data());
    env->GetIntArrayRegion(pointerIds, 0, n, pid_buf.data());
    env->GetIntArrayRegion(types, 0, n, type_buf.data());

    std::vector<km_point_t> pts(static_cast<size_t>(n));
    for (jsize i = 0; i < n; ++i) {
        size_t idx = static_cast<size_t>(i);
        pts[idx].t_ms = t_buf[idx];
        pts[idx].x = x_buf[idx];
        pts[idx].y = y_buf[idx];
        pts[idx].size = s_buf[idx];
        pts[idx].pointer_id = pid_buf[idx];
        pts[idx].type = type_buf[idx];
    }

    const int32_t cap = std::min<int32_t>(static_cast<int32_t>(maxCandidates), 32);
    std::vector<km_candidate_t> cands(static_cast<size_t>(cap));
    const int32_t count = km_engine_decode_baseline_a(
        engine,
        pts.data(),
        static_cast<int32_t>(n),
        cands.data(),
        cap
    );

    std::string json = "[";
    for (int32_t i = 0; i < count; ++i) {
        if (i > 0) json.push_back(',');
        const km_candidate_t& c = cands[static_cast<size_t>(i)];
        json += "{\"text\":\"";
        append_json_escaped(json, c.text);
        json += "\",\"score\":";
        append_double(json, static_cast<double>(c.score));
        json += ",\"flags\":";
        json += std::to_string(c.flags);
        json += "}";
    }
    json.push_back(']');

    return env->NewStringUTF(json.c_str());
}

JNIEXPORT jstring JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeDecodeSoft(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jdoubleArray tMs,
    jfloatArray xs,
    jfloatArray ys,
    jfloatArray sizes,
    jintArray pointerIds,
    jintArray types,
    jint maxCandidates
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !tMs || !xs || !ys || !sizes || !pointerIds || !types || maxCandidates <= 0) {
        return env->NewStringUTF("[]");
    }

    const jsize n = env->GetArrayLength(tMs);
    if (n <= 0 ||
        env->GetArrayLength(xs) != n ||
        env->GetArrayLength(ys) != n ||
        env->GetArrayLength(sizes) != n ||
        env->GetArrayLength(pointerIds) != n ||
        env->GetArrayLength(types) != n) {
        return env->NewStringUTF("[]");
    }

    std::vector<jdouble> t_buf(static_cast<size_t>(n));
    std::vector<jfloat> x_buf(static_cast<size_t>(n));
    std::vector<jfloat> y_buf(static_cast<size_t>(n));
    std::vector<jfloat> s_buf(static_cast<size_t>(n));
    std::vector<jint> pid_buf(static_cast<size_t>(n));
    std::vector<jint> type_buf(static_cast<size_t>(n));

    env->GetDoubleArrayRegion(tMs, 0, n, t_buf.data());
    env->GetFloatArrayRegion(xs, 0, n, x_buf.data());
    env->GetFloatArrayRegion(ys, 0, n, y_buf.data());
    env->GetFloatArrayRegion(sizes, 0, n, s_buf.data());
    env->GetIntArrayRegion(pointerIds, 0, n, pid_buf.data());
    env->GetIntArrayRegion(types, 0, n, type_buf.data());

    std::vector<km_point_t> pts(static_cast<size_t>(n));
    for (jsize i = 0; i < n; ++i) {
        size_t idx = static_cast<size_t>(i);
        pts[idx].t_ms = t_buf[idx];
        pts[idx].x = x_buf[idx];
        pts[idx].y = y_buf[idx];
        pts[idx].size = s_buf[idx];
        pts[idx].pointer_id = pid_buf[idx];
        pts[idx].type = type_buf[idx];
    }

    const int32_t cap = std::min<int32_t>(static_cast<int32_t>(maxCandidates), 32);
    std::vector<km_candidate_t> cands(static_cast<size_t>(cap));
    const int32_t count = km_engine_decode_soft(
        engine,
        pts.data(),
        static_cast<int32_t>(n),
        cands.data(),
        cap
    );

    std::string json = "[";
    for (int32_t i = 0; i < count; ++i) {
        if (i > 0) json.push_back(',');
        const km_candidate_t& c = cands[static_cast<size_t>(i)];
        json += "{\"text\":\"";
        append_json_escaped(json, c.text);
        json += "\",\"score\":";
        append_double(json, static_cast<double>(c.score));
        json += ",\"flags\":";
        json += std::to_string(c.flags);
        json += "}";
    }
    json.push_back(']');

    return env->NewStringUTF(json.c_str());
}

JNIEXPORT jstring JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeDecodeSoftWithContext(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jdoubleArray tMs,
    jfloatArray xs,
    jfloatArray ys,
    jfloatArray sizes,
    jintArray pointerIds,
    jintArray types,
    jstring prev1,
    jstring prev2,
    jint maxCandidates
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !tMs || !xs || !ys || !sizes || !pointerIds || !types || maxCandidates <= 0) {
        return env->NewStringUTF("[]");
    }

    const jsize n = env->GetArrayLength(tMs);
    if (n <= 0 ||
        env->GetArrayLength(xs) != n ||
        env->GetArrayLength(ys) != n ||
        env->GetArrayLength(sizes) != n ||
        env->GetArrayLength(pointerIds) != n ||
        env->GetArrayLength(types) != n) {
        return env->NewStringUTF("[]");
    }

    std::vector<jdouble> t_buf(static_cast<size_t>(n));
    std::vector<jfloat> x_buf(static_cast<size_t>(n));
    std::vector<jfloat> y_buf(static_cast<size_t>(n));
    std::vector<jfloat> s_buf(static_cast<size_t>(n));
    std::vector<jint> pid_buf(static_cast<size_t>(n));
    std::vector<jint> type_buf(static_cast<size_t>(n));

    env->GetDoubleArrayRegion(tMs, 0, n, t_buf.data());
    env->GetFloatArrayRegion(xs, 0, n, x_buf.data());
    env->GetFloatArrayRegion(ys, 0, n, y_buf.data());
    env->GetFloatArrayRegion(sizes, 0, n, s_buf.data());
    env->GetIntArrayRegion(pointerIds, 0, n, pid_buf.data());
    env->GetIntArrayRegion(types, 0, n, type_buf.data());

    std::vector<km_point_t> pts(static_cast<size_t>(n));
    for (jsize i = 0; i < n; ++i) {
        size_t idx = static_cast<size_t>(i);
        pts[idx].t_ms = t_buf[idx];
        pts[idx].x = x_buf[idx];
        pts[idx].y = y_buf[idx];
        pts[idx].size = s_buf[idx];
        pts[idx].pointer_id = pid_buf[idx];
        pts[idx].type = type_buf[idx];
    }

    const char* c_p1 = prev1 ? env->GetStringUTFChars(prev1, nullptr) : nullptr;
    const char* c_p2 = prev2 ? env->GetStringUTFChars(prev2, nullptr) : nullptr;

    const int32_t cap = std::min<int32_t>(static_cast<int32_t>(maxCandidates), 32);
    std::vector<km_candidate_t> cands(static_cast<size_t>(cap));
    const int32_t count = km_engine_decode_soft_with_context(
        engine,
        pts.data(),
        static_cast<int32_t>(n),
        c_p1,
        c_p2,
        cands.data(),
        cap
    );

    if (c_p1) env->ReleaseStringUTFChars(prev1, c_p1);
    if (c_p2) env->ReleaseStringUTFChars(prev2, c_p2);

    std::string json = "[";
    for (int32_t i = 0; i < count; ++i) {
        if (i > 0) json.push_back(',');
        const km_candidate_t& c = cands[static_cast<size_t>(i)];
        json += "{\"text\":\"";
        append_json_escaped(json, c.text);
        json += "\",\"score\":";
        append_double(json, static_cast<double>(c.score));
        json += ",\"flags\":";
        json += std::to_string(c.flags);
        json += "}";
    }
    json.push_back(']');

    return env->NewStringUTF(json.c_str());
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeRecordUserWord(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jstring word,
    jstring prev1
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !word) return 0;
    const char* c_w = env->GetStringUTFChars(word, nullptr);
    const char* c_p1 = prev1 ? env->GetStringUTFChars(prev1, nullptr) : nullptr;
    const int32_t ok = km_engine_record_user_word(engine, c_w, c_p1);
    if (c_w) env->ReleaseStringUTFChars(word, c_w);
    if (c_p1) env->ReleaseStringUTFChars(prev1, c_p1);
    return ok;
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeForgetUserWord(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jstring word
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !word) return 0;
    const char* c_w = env->GetStringUTFChars(word, nullptr);
    const int32_t ok = km_engine_forget_user_word(engine, c_w);
    if (c_w) env->ReleaseStringUTFChars(word, c_w);
    return ok;
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeLoadPersonalLm(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jstring path
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !path) return 0;
    const char* c_path = env->GetStringUTFChars(path, nullptr);
    const int32_t ok = km_engine_load_personal_lm(engine, c_path);
    if (c_path) env->ReleaseStringUTFChars(path, c_path);
    return ok;
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeSavePersonalLm(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jstring path
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine || !path) return 0;
    const char* c_path = env->GetStringUTFChars(path, nullptr);
    const int32_t ok = km_engine_save_personal_lm(engine, c_path);
    if (c_path) env->ReleaseStringUTFChars(path, c_path);
    return ok;
}

JNIEXPORT void JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeClearPersonalLm(
    JNIEnv* /*env*/,
    jclass /*clazz*/,
    jlong handle
) {
    km_engine_clear_personal_lm(as_engine(handle));
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeSetCalibration(
    JNIEnv* env,
    jclass /*clazz*/,
    jlong handle,
    jfloatArray dxNorm,
    jfloatArray dyNorm,
    jfloat sigmaXScale,
    jfloat sigmaYScale
) {
    km_engine_t* engine = as_engine(handle);
    if (!engine) return 0;

    float dx_buf[26] = {0.0f};
    float dy_buf[26] = {0.0f};
    const float* dx_ptr = nullptr;
    const float* dy_ptr = nullptr;

    if (dxNorm != nullptr) {
        if (env->GetArrayLength(dxNorm) != 26) return 0;
        env->GetFloatArrayRegion(dxNorm, 0, 26, dx_buf);
        dx_ptr = dx_buf;
    }
    if (dyNorm != nullptr) {
        if (env->GetArrayLength(dyNorm) != 26) return 0;
        env->GetFloatArrayRegion(dyNorm, 0, 26, dy_buf);
        dy_ptr = dy_buf;
    }

    return km_engine_set_calibration(
        engine,
        dx_ptr,
        dy_ptr,
        static_cast<float>(sigmaXScale),
        static_cast<float>(sigmaYScale)
    );
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeCalibrationAccumulate(
    JNIEnv* env,
    jclass /*clazz*/,
    jbyteArray keyIds,
    jfloatArray keyXs,
    jfloatArray keyYs,
    jfloatArray keyWs,
    jfloatArray keyHs,
    jdoubleArray tMs,
    jfloatArray xs,
    jfloatArray ys,
    jintArray pointerIds,
    jintArray types,
    jstring prompt,
    jfloat gapMs,
    jdoubleArray sumDx,
    jdoubleArray sumDy,
    jintArray counts
) {
    if (!keyIds || !keyXs || !keyYs || !keyWs || !keyHs || !tMs || !xs || !ys || !pointerIds ||
        !types || !prompt || !sumDx || !sumDy || !counts) return -1;

    const jsize nk = env->GetArrayLength(keyIds);
    const jsize np = env->GetArrayLength(tMs);
    if (nk <= 0 || np <= 0 ||
        env->GetArrayLength(keyXs) != nk || env->GetArrayLength(keyYs) != nk ||
        env->GetArrayLength(keyWs) != nk || env->GetArrayLength(keyHs) != nk ||
        env->GetArrayLength(xs) != np || env->GetArrayLength(ys) != np ||
        env->GetArrayLength(pointerIds) != np || env->GetArrayLength(types) != np ||
        env->GetArrayLength(sumDx) != 26 || env->GetArrayLength(sumDy) != 26 ||
        env->GetArrayLength(counts) != 26) return -1;

    std::vector<jbyte> id_buf(static_cast<size_t>(nk));
    std::vector<jfloat> kx(static_cast<size_t>(nk)), ky(static_cast<size_t>(nk));
    std::vector<jfloat> kw(static_cast<size_t>(nk)), kh(static_cast<size_t>(nk));
    env->GetByteArrayRegion(keyIds, 0, nk, id_buf.data());
    env->GetFloatArrayRegion(keyXs, 0, nk, kx.data());
    env->GetFloatArrayRegion(keyYs, 0, nk, ky.data());
    env->GetFloatArrayRegion(keyWs, 0, nk, kw.data());
    env->GetFloatArrayRegion(keyHs, 0, nk, kh.data());
    std::vector<km_key_rect_t> rects(static_cast<size_t>(nk));
    for (jsize i = 0; i < nk; ++i) {
        rects[static_cast<size_t>(i)] = km_key_rect_t{
            static_cast<uint8_t>(id_buf[static_cast<size_t>(i)]),
            kx[static_cast<size_t>(i)], ky[static_cast<size_t>(i)],
            kw[static_cast<size_t>(i)], kh[static_cast<size_t>(i)]};
    }

    std::vector<jdouble> t_buf(static_cast<size_t>(np));
    std::vector<jfloat> x_buf(static_cast<size_t>(np)), y_buf(static_cast<size_t>(np));
    std::vector<jint> pid_buf(static_cast<size_t>(np)), type_buf(static_cast<size_t>(np));
    env->GetDoubleArrayRegion(tMs, 0, np, t_buf.data());
    env->GetFloatArrayRegion(xs, 0, np, x_buf.data());
    env->GetFloatArrayRegion(ys, 0, np, y_buf.data());
    env->GetIntArrayRegion(pointerIds, 0, np, pid_buf.data());
    env->GetIntArrayRegion(types, 0, np, type_buf.data());
    std::vector<km_point_t> pts(static_cast<size_t>(np));
    for (jsize i = 0; i < np; ++i) {
        const size_t k = static_cast<size_t>(i);
        pts[k] = km_point_t{t_buf[k], x_buf[k], y_buf[k], 0.0f, pid_buf[k], type_buf[k]};
    }

    jdouble sdx[26], sdy[26];
    jint cnt[26];
    env->GetDoubleArrayRegion(sumDx, 0, 26, sdx);
    env->GetDoubleArrayRegion(sumDy, 0, 26, sdy);
    env->GetIntArrayRegion(counts, 0, 26, cnt);
    int32_t n26[26];
    for (int i = 0; i < 26; ++i) n26[i] = cnt[i];

    const char* c_prompt = env->GetStringUTFChars(prompt, nullptr);
    if (!c_prompt) return -1;
    const int32_t added = km_calibration_accumulate(
        rects.data(), static_cast<int32_t>(nk), pts.data(), static_cast<int32_t>(np),
        c_prompt, static_cast<float>(gapMs), sdx, sdy, n26);
    env->ReleaseStringUTFChars(prompt, c_prompt);

    if (added > 0) {
        for (int i = 0; i < 26; ++i) cnt[i] = n26[i];
        env->SetDoubleArrayRegion(sumDx, 0, 26, sdx);
        env->SetDoubleArrayRegion(sumDy, 0, 26, sdy);
        env->SetIntArrayRegion(counts, 0, 26, cnt);
    }
    return added;
}

JNIEXPORT jint JNICALL
Java_com_funkhouserw_dyadkeyboard_core_KeymonkNative_nativeCalibrationSolve(
    JNIEnv* env,
    jclass /*clazz*/,
    jdoubleArray sumDx,
    jdoubleArray sumDy,
    jintArray counts,
    jfloat k0,
    jfloat offsetScale,
    jfloatArray outDx,
    jfloatArray outDy
) {
    if (!sumDx || !sumDy || !counts || !outDx || !outDy) return 0;
    if (env->GetArrayLength(sumDx) != 26 || env->GetArrayLength(sumDy) != 26 ||
        env->GetArrayLength(counts) != 26 || env->GetArrayLength(outDx) != 26 ||
        env->GetArrayLength(outDy) != 26) return 0;
    jdouble sdx[26], sdy[26];
    jint cnt[26];
    env->GetDoubleArrayRegion(sumDx, 0, 26, sdx);
    env->GetDoubleArrayRegion(sumDy, 0, 26, sdy);
    env->GetIntArrayRegion(counts, 0, 26, cnt);
    int32_t n26[26];
    for (int i = 0; i < 26; ++i) n26[i] = cnt[i];
    jfloat dx[26], dy[26];
    const int32_t ok = km_calibration_solve(
        sdx, sdy, n26, static_cast<float>(k0), static_cast<float>(offsetScale), dx, dy);
    if (ok == 1) {
        env->SetFloatArrayRegion(outDx, 0, 26, dx);
        env->SetFloatArrayRegion(outDy, 0, 26, dy);
    }
    return ok;
}

} // extern "C"
