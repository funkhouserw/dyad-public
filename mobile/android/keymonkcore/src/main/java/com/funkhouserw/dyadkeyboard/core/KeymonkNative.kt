package com.funkhouserw.dyadkeyboard.core

object KeymonkNative {
    const val KM_MAX_KENLM_SLOTS = 2

    const val KM_EVENT_DOWN = 0
    const val KM_EVENT_MOVE = 1
    const val KM_EVENT_UP = 2
    const val KM_EVENT_CANCEL = 3

    const val KM_CAND_FLAG_LITERAL = 1 shl 0
    const val KM_CAND_FLAG_SHORTHAND = 1 shl 1
    const val KM_CAND_FLAG_CAPITALIZED = 1 shl 2

    init {
        System.loadLibrary("keymonk_jni")
    }

    @JvmStatic
    external fun nativeCreate(): Long

    @JvmStatic
    external fun nativeDestroy(handle: Long)

    @JvmStatic
    external fun nativeSetLayout(
        handle: Long,
        keyIds: ByteArray,
        xs: FloatArray,
        ys: FloatArray,
        ws: FloatArray,
        hs: FloatArray
    ): Int

    @JvmStatic
    external fun nativeLoadTrie(handle: Long, path: String): Int

    @JvmStatic
    external fun nativeTrieWordCount(handle: Long): Int

    @JvmStatic
    external fun nativeLoadKenlmLazy(handle: Long, slot: Int, path: String): Double

    @JvmStatic
    external fun nativeUnloadKenlm(handle: Long, slot: Int)

    @JvmStatic
    external fun nativeKenlmLoaded(handle: Long, slot: Int): Int

    @JvmStatic
    external fun nativeDecodeBaselineA(
        handle: Long,
        tMs: DoubleArray,
        xs: FloatArray,
        ys: FloatArray,
        sizes: FloatArray,
        pointerIds: IntArray,
        types: IntArray,
        maxCandidates: Int
    ): String

    @JvmStatic
    external fun nativeDecodeSoft(
        handle: Long,
        tMs: DoubleArray,
        xs: FloatArray,
        ys: FloatArray,
        sizes: FloatArray,
        pointerIds: IntArray,
        types: IntArray,
        maxCandidates: Int
    ): String

    @JvmStatic
    external fun nativeDecodeSoftWithContext(
        handle: Long,
        tMs: DoubleArray,
        xs: FloatArray,
        ys: FloatArray,
        sizes: FloatArray,
        pointerIds: IntArray,
        types: IntArray,
        prev1: String?,
        prev2: String?,
        maxCandidates: Int
    ): String

    @JvmStatic
    external fun nativeRecordUserWord(handle: Long, word: String, prev1: String?): Int

    @JvmStatic
    external fun nativeForgetUserWord(handle: Long, word: String): Int

    @JvmStatic
    external fun nativeLoadPersonalLm(handle: Long, path: String): Int

    @JvmStatic
    external fun nativeSavePersonalLm(handle: Long, path: String): Int

    @JvmStatic
    external fun nativeClearPersonalLm(handle: Long)

    @JvmStatic
    external fun nativeSetCalibration(
        handle: Long,
        dxNorm: FloatArray?,
        dyNorm: FloatArray?,
        sigmaXScale: Float,
        sigmaYScale: Float
    ): Int

    /**
     * Adds calibration measurements from one prompted sample into the running per-key sums
     * (arrays of 26, updated in place). Returns measurements added, 0 if unusable, -1 on bad input.
     */
    @JvmStatic
    external fun nativeCalibrationAccumulate(
        keyIds: ByteArray,
        keyXs: FloatArray,
        keyYs: FloatArray,
        keyWs: FloatArray,
        keyHs: FloatArray,
        tMs: DoubleArray,
        xs: FloatArray,
        ys: FloatArray,
        pointerIds: IntArray,
        types: IntArray,
        prompt: String,
        gapMs: Float,
        sumDx: DoubleArray,
        sumDy: DoubleArray,
        counts: IntArray
    ): Int

    /** Solves per-key offsets (arrays of 26) from the running sums. Returns 1 on success. */
    @JvmStatic
    external fun nativeCalibrationSolve(
        sumDx: DoubleArray,
        sumDy: DoubleArray,
        counts: IntArray,
        k0: Float,
        offsetScale: Float,
        outDx: FloatArray,
        outDy: FloatArray
    ): Int
}
