package com.funkhouserw.dyadkeyboard.store

import android.content.Context
import android.os.Build
import com.funkhouserw.dyadkeyboard.BuildConfig
import com.funkhouserw.dyadkeyboard.core.KeymonkNative
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.charset.StandardCharsets
import java.util.concurrent.CopyOnWriteArrayList

data class ActivePromptData(
    val sessionId: String,
    val promptId: String,
    val prompt: String,
    val category: String,
    val language: String,
    val inputMode: String = "two_thumb",
    val isTutor: Boolean,
    val recordIndex: Int
)

data class TouchEventRecord(
    val t: Double,
    val type: String,
    val pointerId: Int,
    val x: Float,
    val y: Float,
    val size: Float
)

data class LayoutKeyRect(
    val label: String,
    val x: Float,
    val y: Float,
    val w: Float,
    val h: Float
)

data class FinalizeResult(
    val saved: Boolean,
    val eventCount: Int,
    val path: String,
    /** Calibration measurements this prompt contributed (0 if none). */
    val calibrationAdded: Int = 0
)

/** Mean offset from a key's centre, in key widths/heights, over `n` practice touches. */
data class KeyOffset(val key: Char, val n: Int, val dx: Double, val dy: Double)

data class TrainingSummary(
    val measurements: Int,
    val prompts: Int,
    val words: Int,
    val activeMs: Double,
    val leftTouches: Int,
    val rightTouches: Int,
    val minMeasurements: Int,
    val trained: Boolean,
    val appliedMeasurements: Int,
    val canApply: Boolean,
    val canUndo: Boolean,
    val recordCount: Int,
    val exportBytes: Long,
    val keys: List<KeyOffset>
)

data class JsonlFileInfo(
    val name: String,
    val path: String,
    val sizeBytes: Long,
    val lineCount: Int
)

data class ShorthandConfigData(
    val shorthand: String,
    val expansions: String,
    val paramsVersion: Int
)

class LocalStore private constructor(private val appContext: Context) {

    interface Listener {
        fun onCollectionStateChanged()
    }

    val dataDir: File = File(appContext.filesDir, "keymonk").apply { mkdirs() }
    val assetsDir: File = File(appContext.filesDir, "keymonk_assets").apply { mkdirs() }

    private val lock = Any()
    private val listeners = CopyOnWriteArrayList<Listener>()

    private val activePromptFile = File(dataDir, "active_prompt.json")
    private val autoCommitFile = File(dataDir, "auto_commit_ms.cfg")
    private val handednessFile = File(dataDir, "handedness.cfg")
    private val hapticsEnabledFile = File(dataDir, "haptics_enabled.cfg")
    private val autoCapEnabledFile = File(dataDir, "auto_cap_enabled.cfg")
    private val doubleSpacePeriodFile = File(dataDir, "double_space_period.cfg")
    private val learnWordsFile = File(dataDir, "learn_words.cfg")
    private val keyboardHeightDpFile = File(dataDir, "keyboard_height_dp.cfg")
    private val activeLangFile = File(dataDir, "active_lang.cfg")
    private val assetsStampFile = File(assetsDir, "assets_stamp.txt")
    private val personalLmFile = File(dataDir, "personal_lm.tsv")
    private val userCalibrationFile = File(dataDir, "calibration_user.json")
    // Running totals from practice: per-key touch offsets plus counters for the Insights screen.
    private val calibrationStatsFile = File(dataDir, "calibration_stats.json")
    // What "Undo" restores: the calibration in use before the last "Apply training".
    private val previousCalibrationFile = File(dataDir, "calibration_prev.json")
    /** Every practice sentence the user has completed, one JSON record per line. */
    val practiceLogFile = File(dataDir, "practice.jsonl")
    private val calibrationLock = Any()
    private val shorthandFile = File(dataDir, "shorthand.txt")
    private val expansionsFile = File(dataDir, "expansions.tsv")
    private val paramsVersionFile = File(dataDir, "params.version")
    private val recentEmojisFile = File(dataDir, "recent_emojis.txt")

    private var activePrompt: ActivePromptData? = null
    private val pendingEvents = ArrayList<TouchEventRecord>(256)
    private var latestLayoutKeys: List<LayoutKeyRect> = emptyList()
    private var latestDeviceJson: JSONObject = defaultDeviceJson()

    init {
        ensureDefaultsSeeded()
        // Privacy: never resume stale collection state across process restarts/kills.
        synchronized(lock) {
            activePrompt = null
            if (activePromptFile.exists()) {
                activePromptFile.delete()
            }
        }
    }

    fun addListener(listener: Listener) {
        listeners.addIfAbsent(listener)
    }

    fun removeListener(listener: Listener) {
        listeners.remove(listener)
    }

    private fun notifyListeners() {
        for (l in listeners) {
            l.onCollectionStateChanged()
        }
    }

    private fun currentApkStamp(): String {
        return try {
            val info = appContext.packageManager.getPackageInfo(appContext.packageName, 0)
            "${info.lastUpdateTime}:${info.longVersionCode}"
        } catch (_: Exception) {
            "unknown"
        }
    }

    fun ensureAssetsCopied() {
        val assetNames = listOf(
            "lexicon_en.trie",
            "lexicon_pt.trie",
            "lexicon_de.trie",
            "lm_en.binary",
            "lm_pt.binary",
            "lm_de.binary",
            "calibration_default.json",
            "prompts_v1.json"
        )
        val stamp = currentApkStamp()
        val prevStamp = if (assetsStampFile.exists()) {
            try { assetsStampFile.readText(StandardCharsets.UTF_8).trim() } catch (_: Exception) { "" }
        } else {
            ""
        }
        val forceRefresh = (stamp != "unknown" && stamp != prevStamp)
        for (name in assetNames) {
            ensureAssetCopied(name, force = forceRefresh)
        }
        // Benchmark models shipped in early dev builds; remove stale copies (~35 MB) left in app storage.
        for (stale in listOf("lm_bench_15mb.binary", "lm_bench_a.binary", "lm_bench_b.binary")) {
            try { File(assetsDir, stale).delete() } catch (_: Exception) {}
        }
        if (forceRefresh) {
            atomicWriteString(assetsStampFile, stamp)
        }
    }

    fun ensureAssetCopied(assetName: String, force: Boolean = false): File? {
        val target = File(assetsDir, assetName)
        val expectedSize: Long? = try {
            appContext.assets.openFd(assetName).use { it.length }
        } catch (_: Exception) {
            null
        }
        if (!force && target.exists() && target.length() > 0L) {
            if (expectedSize == null || expectedSize <= 0L || target.length() == expectedSize) {
                return target
            }
        }
        return try {
            val tmp = File(assetsDir, "$assetName.tmp")
            appContext.assets.open(assetName).use { input ->
                FileOutputStream(tmp).use { output ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        output.write(buf, 0, n)
                    }
                    output.flush()
                    output.fd.sync()
                }
            }
            if (target.exists()) target.delete()
            if (!tmp.renameTo(target)) {
                tmp.copyTo(target, overwrite = true)
                tmp.delete()
            }
            target
        } catch (_: Exception) {
            null
        }
    }

    fun getActiveLanguage(): String = synchronized(lock) {
        if (!activeLangFile.exists()) return@synchronized "en"
        try {
            val raw = activeLangFile.readText(StandardCharsets.UTF_8).trim().lowercase()
            if (raw in SUPPORTED_LANGUAGES) raw else "en"
        } catch (_: Exception) {
            "en"
        }
    }

    fun setActiveLanguage(lang: String) {
        val clean = normalizeLanguage(lang)
        synchronized(lock) {
            atomicWriteString(activeLangFile, clean)
        }
        notifyListeners()
    }

    fun normalizeLanguage(raw: String?): String {
        val l = (raw ?: "").trim().lowercase()
        return when {
            l.startsWith("pt") -> "pt"
            l.startsWith("de") -> "de"
            else -> "en"
        }
    }

    fun getTriePath(lang: String = getActiveLanguage()): String? {
        val clean = normalizeLanguage(lang)
        return ensureAssetCopied("lexicon_$clean.trie")?.absolutePath
            ?: ensureAssetCopied("lexicon_en.trie")?.absolutePath
    }

    fun getLmPath(lang: String = getActiveLanguage()): String? {
        val clean = normalizeLanguage(lang)
        return ensureAssetCopied("lm_$clean.binary")?.absolutePath
    }

    fun getEnLmPath(): String? = getLmPath("en")

    // ---- Learned words -------------------------------------------------------------------
    // The keyboard counts the words the user enters (with the word before each) to rank its
    // suggestions. The user can switch this off, export the counts, or delete them.

    /** Bumped whenever learned words are deleted, so a running keyboard drops its copy. */
    @Volatile
    var learnedWordsEpoch: Int = 0
        private set

    fun isLearnWordsEnabled(): Boolean = synchronized(lock) {
        if (!learnWordsFile.exists()) return@synchronized true
        try {
            learnWordsFile.readText(StandardCharsets.UTF_8).trim() != "0"
        } catch (_: Exception) {
            true
        }
    }

    fun setLearnWordsEnabled(enabled: Boolean) {
        synchronized(lock) { atomicWriteString(learnWordsFile, if (enabled) "1" else "0") }
    }

    private fun learnedWordFiles(): List<File> =
        (dataDir.listFiles { _, name -> name.startsWith("personal_lm") && name.endsWith(".tsv") } ?: emptyArray())
            .sortedBy { it.name }

    /** Number of distinct words learned across languages. */
    fun learnedWordCount(): Int = synchronized(lock) {
        learnedWordFiles().filter { it.name != personalLmFile.name || learnedWordFiles().size == 1 }.sumOf { f ->
            try {
                f.useLines { lines -> lines.count { it.startsWith("U\t") } }
            } catch (_: Exception) {
                0
            }
        }
    }

    fun forgetLearnedWords() {
        synchronized(lock) {
            learnedWordFiles().forEach { it.delete() }
            learnedWordsEpoch++
        }
    }

    /** Writes every learned-word file into one export file and returns it, or null if empty. */
    fun buildLearnedWordsExport(): File? = synchronized(lock) {
        val files = learnedWordFiles().filter { it.name != personalLmFile.name || learnedWordFiles().size == 1 }
        if (files.isEmpty()) return@synchronized null
        val out = File(dataDir, "dyadkeyboard-learned-words.tsv")
        out.bufferedWriter(StandardCharsets.UTF_8).use { w ->
            w.write("# DyadKeyboard learned words. U = word and count; B = previous word, word and count.\n")
            for (f in files) {
                w.write("# ${f.name}\n")
                f.forEachLine(StandardCharsets.UTF_8) { line -> w.write(line); w.write("\n") }
            }
        }
        out
    }

    fun getPersonalLmPath(lang: String = getActiveLanguage()): String {
        val clean = normalizeLanguage(lang)
        val langFile = File(dataDir, "personal_lm_$clean.tsv")
        if (clean == "en" && !langFile.exists() && personalLmFile.exists()) {
            try {
                personalLmFile.copyTo(langFile, overwrite = false)
            } catch (_: Exception) {
            }
        }
        return langFile.absolutePath
    }

    /** Training the user applied, or null. It wins over the handedness presets. */
    fun getAppliedCalibrationPath(): String? =
        if (userCalibrationFile.exists() && userCalibrationFile.length() > 0L) userCalibrationFile.absolutePath else null

    fun getCalibrationPath(): String? =
        getAppliedCalibrationPath() ?: ensureAssetCopied("calibration_default.json")?.absolutePath


    fun getAutoCommitDelayMs(): Int = synchronized(lock) {
        if (!autoCommitFile.exists()) return@synchronized 20
        try {
            autoCommitFile.readText(StandardCharsets.UTF_8).trim().toIntOrNull() ?: 20
        } catch (_: Exception) {
            80
        }
    }

    fun setAutoCommitDelayMs(ms: Int) {
        synchronized(lock) {
            atomicWriteString(autoCommitFile, ms.toString())
        }
        notifyListeners()
    }

    fun getHandedness(): String = synchronized(lock) {
        if (!handednessFile.exists()) return@synchronized "left"
        try {
            val raw = handednessFile.readText(StandardCharsets.UTF_8).trim().lowercase()
            if (raw == "left" || raw == "right" || raw == "neutral") raw else "left"
        } catch (_: Exception) {
            "left"
        }
    }

    fun setHandedness(mode: String) {
        val clean = when (mode.trim().lowercase()) {
            "right" -> "right"
            "neutral" -> "neutral"
            else -> "left"
        }
        synchronized(lock) {
            atomicWriteString(handednessFile, clean)
        }
        notifyListeners()
    }

    fun isHapticsEnabled(): Boolean = synchronized(lock) {
        if (!hapticsEnabledFile.exists()) return@synchronized true
        try {
            hapticsEnabledFile.readText(StandardCharsets.UTF_8).trim() != "0"
        } catch (_: Exception) {
            true
        }
    }

    fun setHapticsEnabled(enabled: Boolean) {
        synchronized(lock) {
            atomicWriteString(hapticsEnabledFile, if (enabled) "1" else "0")
        }
        notifyListeners()
    }

    fun isAutoCapEnabled(): Boolean = synchronized(lock) {
        if (!autoCapEnabledFile.exists()) return@synchronized true
        try {
            autoCapEnabledFile.readText(StandardCharsets.UTF_8).trim() != "0"
        } catch (_: Exception) {
            true
        }
    }

    fun setAutoCapEnabled(enabled: Boolean) {
        synchronized(lock) {
            atomicWriteString(autoCapEnabledFile, if (enabled) "1" else "0")
        }
        notifyListeners()
    }

    fun isDoubleSpacePeriodEnabled(): Boolean = synchronized(lock) {
        if (!doubleSpacePeriodFile.exists()) return@synchronized true
        try {
            doubleSpacePeriodFile.readText(StandardCharsets.UTF_8).trim() != "0"
        } catch (_: Exception) {
            true
        }
    }

    fun setDoubleSpacePeriodEnabled(enabled: Boolean) {
        synchronized(lock) {
            atomicWriteString(doubleSpacePeriodFile, if (enabled) "1" else "0")
        }
        notifyListeners()
    }

    fun getKeyboardHeightDp(): Int = synchronized(lock) {
        if (!keyboardHeightDpFile.exists()) return@synchronized 236
        try {
            val raw = keyboardHeightDpFile.readText(StandardCharsets.UTF_8).trim().toIntOrNull() ?: 236
            when {
                raw <= 224 -> 212
                raw >= 248 -> 260
                else -> 236
            }
        } catch (_: Exception) {
            236
        }
    }

    fun setKeyboardHeightDp(heightDp: Int) {
        val clamped = when {
            heightDp <= 224 -> 212
            heightDp >= 248 -> 260
            else -> 236
        }
        synchronized(lock) {
            atomicWriteString(keyboardHeightDpFile, clamped.toString())
        }
        notifyListeners()
    }

    fun getExpansionsMap(): Map<String, String> = synchronized(lock) {
        if (!expansionsFile.exists()) return@synchronized emptyMap()
        val out = LinkedHashMap<String, String>()
        try {
            for (line in expansionsFile.readLines(StandardCharsets.UTF_8)) {
                val trimmed = line.trim()
                if (trimmed.isEmpty() || trimmed.startsWith("#")) continue
                val tab = trimmed.indexOf('\t')
                if (tab <= 0) continue
                val key = trimmed.substring(0, tab).trim().lowercase()
                val value = trimmed.substring(tab + 1).trim()
                if (key.isNotEmpty() && value.isNotEmpty()) out[key] = value
            }
        } catch (_: Exception) {
        }
        out
    }

    fun getShorthandWords(): Set<String> = synchronized(lock) {
        if (!shorthandFile.exists()) return@synchronized emptySet()
        val out = HashSet<String>()
        try {
            for (line in shorthandFile.readLines(StandardCharsets.UTF_8)) {
                val tok = line.trim()
                if (tok.isNotEmpty() && !tok.startsWith("#")) out.add(tok.lowercase())
            }
        } catch (_: Exception) {
        }
        out
    }

    fun loadPromptBundleJson(): String {
        val copied = ensureAssetCopied("prompts_v1.json")
        if (copied != null && copied.exists()) {
            return copied.readText(StandardCharsets.UTF_8)
        }
        return appContext.assets.open("prompts_v1.json").bufferedReader(StandardCharsets.UTF_8).use {
            it.readText()
        }
    }

    fun getActivePrompt(): ActivePromptData? = synchronized(lock) { activePrompt }

    fun isCollecting(): Boolean = synchronized(lock) { activePrompt != null }

    /**
     * Practice never shows decoded words: the point is where the thumbs land, and seeing a wrong
     * word invites corrections that would spoil the sample.
     */
    fun isBlindCollectMode(): Boolean = true

    fun deleteJsonlFile(fileName: String): Boolean {
        val target = resolveJsonlFile(fileName) ?: return false
        val deleted: Boolean
        synchronized(lock) {
            deleted = if (target.exists()) target.delete() else false
            val active = activePrompt
            if (active != null && "${sanitizeSessionId(active.sessionId)}.jsonl" == target.name) {
                pendingEvents.clear()
            }
        }
        if (deleted) {
            notifyListeners()
        }
        return deleted
    }

    fun clearAllJsonlFiles(): Int {
        var count = 0
        synchronized(lock) {
            val files = dataDir.listFiles { _, name -> name.endsWith(".jsonl") } ?: emptyArray()
            for (f in files) {
                if (f.delete()) count++
            }
            pendingEvents.clear()
        }
        notifyListeners()
        return count
    }

    fun pendingEventCount(): Int = synchronized(lock) { pendingEvents.size }

    fun beginPrompt(prompt: ActivePromptData) {
        synchronized(lock) {
            activePrompt = prompt
            pendingEvents.clear()
            writeActivePromptFileLocked(prompt)
        }
        notifyListeners()
    }

    fun setActivePromptFromJson(payloadJson: String) {
        val obj = JSONObject(payloadJson)
        val prompt = ActivePromptData(
            sessionId = obj.optString("sessionId", "session_default"),
            promptId = obj.optString("promptId", ""),
            prompt = obj.optString("prompt", ""),
            category = obj.optString("category", "general"),
            language = obj.optString("language", "en"),
            inputMode = obj.optString("inputMode", "two_thumb").let {
                if (it == "one_hand") "one_hand" else "two_thumb"
            },
            isTutor = obj.optBoolean("isTutor", false),
            recordIndex = obj.optInt("recordIndex", 0)
        )
        beginPrompt(prompt)
    }

    fun clearActivePrompt() {
        synchronized(lock) {
            activePrompt = null
            pendingEvents.clear()
            if (activePromptFile.exists()) {
                activePromptFile.delete()
            }
        }
        notifyListeners()
    }

    fun clearPending() {
        synchronized(lock) {
            pendingEvents.clear()
        }
        notifyListeners()
    }

    fun appendEvents(events: List<TouchEventRecord>) {
        if (events.isEmpty()) return
        val added: Boolean
        synchronized(lock) {
            if (activePrompt == null) return
            pendingEvents.addAll(events)
            added = true
        }
        if (added) {
            notifyListeners()
        }
    }

    fun setKeyboardLayoutSnapshot(
        keys: List<LayoutKeyRect>,
        screenW: Float,
        screenH: Float,
        dpr: Float
    ) {
        synchronized(lock) {
            latestLayoutKeys = keys.toList()
            latestDeviceJson = JSONObject().apply {
                put("model", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
                put("os_version", "Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
                put("screen_w", screenW.toDouble())
                put("screen_h", screenH.toDouble())
                put("dpr", dpr.toDouble())
            }
        }
    }

    fun finalizePrompt(flag: String): FinalizeResult {
        val cleanFlag = flag.trim().lowercase()
        val snapshotPrompt: ActivePromptData?
        val snapshotEvents: List<TouchEventRecord>
        val snapshotKeys: List<LayoutKeyRect>
        val snapshotDevice: JSONObject

        synchronized(lock) {
            snapshotPrompt = activePrompt
            if (cleanFlag == "redo") {
                pendingEvents.clear()
                return FinalizeResult(saved = false, eventCount = 0, path = "").also {
                    // Notify outside lock below
                }
            }
            snapshotEvents = pendingEvents.toList()
            snapshotKeys = latestLayoutKeys
            snapshotDevice = JSONObject(latestDeviceJson.toString())
            pendingEvents.clear()
        }

        if (cleanFlag == "redo") {
            notifyListeners()
            return FinalizeResult(saved = false, eventCount = 0, path = "")
        }

        if (snapshotPrompt == null) {
            return FinalizeResult(saved = false, eventCount = 0, path = "")
        }

        // Only a cleanly completed sentence is learned from or kept.
        if (cleanFlag != "ok" || snapshotEvents.isEmpty()) {
            notifyListeners()
            return FinalizeResult(saved = false, eventCount = snapshotEvents.size, path = "")
        }

        val calibrationAdded = updateCalibration(snapshotPrompt.prompt, snapshotKeys, snapshotEvents)

        // The practice log stays on the device; the user can export or delete it from Settings.
        val recordJson = buildSchemaV2Record(
            prompt = snapshotPrompt,
            device = snapshotDevice,
            layoutKeys = snapshotKeys,
            events = snapshotEvents,
            flag = cleanFlag
        )
        appendJsonlLine(practiceLogFile, recordJson)
        notifyListeners()
        return FinalizeResult(
            saved = true,
            eventCount = snapshotEvents.size,
            path = practiceLogFile.absolutePath,
            calibrationAdded = calibrationAdded
        )
    }

    // ---- On-device personal calibration -------------------------------------------------------

    private class CalibrationStats(
        val sumDx: DoubleArray = DoubleArray(26),
        val sumDy: DoubleArray = DoubleArray(26),
        val counts: IntArray = IntArray(26),
        var prompts: Int = 0,
        var words: Int = 0,
        var activeMs: Double = 0.0,
        var leftTouches: Int = 0,
        var rightTouches: Int = 0
    )

    private fun readCalibrationStatsLocked(): CalibrationStats {
        val stats = CalibrationStats()
        if (!calibrationStatsFile.exists()) return stats
        try {
            val obj = JSONObject(calibrationStatsFile.readText(StandardCharsets.UTF_8))
            val dx = obj.optJSONArray("sum_dx")
            val dy = obj.optJSONArray("sum_dy")
            val n = obj.optJSONArray("n")
            if (dx == null || dy == null || n == null || dx.length() != 26 || dy.length() != 26 || n.length() != 26) {
                return stats
            }
            for (i in 0 until 26) {
                stats.sumDx[i] = dx.optDouble(i, 0.0)
                stats.sumDy[i] = dy.optDouble(i, 0.0)
                stats.counts[i] = n.optInt(i, 0).coerceAtLeast(0)
            }
            stats.prompts = obj.optInt("prompts", 0)
            stats.words = obj.optInt("words", 0)
            stats.activeMs = obj.optDouble("active_ms", 0.0)
            stats.leftTouches = obj.optInt("left_touches", 0)
            stats.rightTouches = obj.optInt("right_touches", 0)
        } catch (_: Exception) {
            return CalibrationStats()
        }
        return stats
    }

    /**
     * Learns key offsets from one prompted sample: the core picks out the touches whose intended
     * key is unambiguous and adds them to the running sums. Returns measurements added.
     */
    private fun updateCalibration(
        prompt: String,
        layoutKeys: List<LayoutKeyRect>,
        events: List<TouchEventRecord>
    ): Int {
        if (events.isEmpty()) return 0
        val letters = layoutKeys.filter { it.label.length == 1 && it.label.lowercase()[0] in 'a'..'z' }
        if (letters.size != 26) return 0
        val typed = events.mapNotNull { ev ->
            val type = when (ev.type) {
                "down" -> 0
                "move" -> 1
                "up" -> 2
                "cancel" -> 3
                else -> return@mapNotNull null
            }
            ev to type
        }
        if (typed.isEmpty()) return 0

        return try {
            synchronized(calibrationLock) {
                val stats = readCalibrationStatsLocked()
                val added = KeymonkNative.nativeCalibrationAccumulate(
                    ByteArray(26) { (letters[it].label.lowercase()[0] - 'a').toByte() },
                    FloatArray(26) { letters[it].x },
                    FloatArray(26) { letters[it].y },
                    FloatArray(26) { letters[it].w },
                    FloatArray(26) { letters[it].h },
                    DoubleArray(typed.size) { typed[it].first.t },
                    FloatArray(typed.size) { typed[it].first.x },
                    FloatArray(typed.size) { typed[it].first.y },
                    IntArray(typed.size) { typed[it].first.pointerId },
                    IntArray(typed.size) { typed[it].second },
                    prompt,
                    CALIBRATION_WORD_GAP_MS,
                    stats.sumDx,
                    stats.sumDy,
                    stats.counts
                )
                if (added <= 0) return@synchronized 0
                stats.prompts += 1
                stats.words += prompt.trim().split(Regex("\\s+")).count { it.isNotEmpty() }
                stats.activeMs += (events.last().t - events.first().t).coerceAtLeast(0.0)
                val midX = letters.minOf { it.x } + (letters.maxOf { it.x + it.w } - letters.minOf { it.x }) / 2f
                for (ev in events) {
                    if (ev.type != "down") continue
                    if (ev.x < midX) stats.leftTouches += 1 else stats.rightTouches += 1
                }
                atomicWriteString(
                    calibrationStatsFile,
                    JSONObject().apply {
                        put("version", 1)
                        put("sum_dx", JSONArray().apply { stats.sumDx.forEach { put(it) } })
                        put("sum_dy", JSONArray().apply { stats.sumDy.forEach { put(it) } })
                        put("n", JSONArray().apply { stats.counts.forEach { put(it) } })
                        put("prompts", stats.prompts)
                        put("words", stats.words)
                        put("active_ms", stats.activeMs)
                        put("left_touches", stats.leftTouches)
                        put("right_touches", stats.rightTouches)
                    }.toString()
                )
                added
            }
        } catch (_: Throwable) {
            0
        }
    }

    private fun appliedMeasurementsLocked(): Int {
        if (!userCalibrationFile.exists() || userCalibrationFile.length() == 0L) return 0
        return try {
            JSONObject(userCalibrationFile.readText(StandardCharsets.UTF_8)).optInt("measurements", 0)
        } catch (_: Exception) {
            0
        }
    }

    private fun trainingSummaryLocked(): TrainingSummary {
        val stats = readCalibrationStatsLocked()
        val total = stats.counts.sum()
        val trained = userCalibrationFile.exists() && userCalibrationFile.length() > 0L
        val applied = appliedMeasurementsLocked()
        val records = if (practiceLogFile.exists()) {
            practiceLogFile.useLines(StandardCharsets.UTF_8) { lines -> lines.count { it.isNotBlank() } }
        } else 0
        return TrainingSummary(
            measurements = total,
            prompts = stats.prompts,
            words = stats.words,
            activeMs = stats.activeMs,
            leftTouches = stats.leftTouches,
            rightTouches = stats.rightTouches,
            minMeasurements = CALIBRATION_MIN_MEASUREMENTS,
            trained = trained,
            appliedMeasurements = applied,
            canApply = total >= CALIBRATION_MIN_MEASUREMENTS && (!trained || total != applied),
            canUndo = previousCalibrationFile.exists(),
            recordCount = records,
            exportBytes = if (practiceLogFile.exists()) practiceLogFile.length() else 0L,
            keys = List(26) { i ->
                val n = stats.counts[i]
                KeyOffset(
                    key = 'a' + i,
                    n = n,
                    dx = if (n > 0) stats.sumDx[i] / n else 0.0,
                    dy = if (n > 0) stats.sumDy[i] / n else 0.0
                )
            }
        )
    }

    fun getTrainingSummary(): TrainingSummary = synchronized(calibrationLock) { trainingSummaryLocked() }

    /**
     * Puts what has been learned from practice into use, remembering the calibration it replaces so
     * it can be undone. Throws if there is not enough practice to trust yet.
     */
    fun applyTraining(): TrainingSummary {
        val summary = synchronized(calibrationLock) {
            val stats = readCalibrationStatsLocked()
            check(stats.counts.sum() >= CALIBRATION_MIN_MEASUREMENTS) { "Not enough practice yet" }
            val dx = FloatArray(26)
            val dy = FloatArray(26)
            check(
                KeymonkNative.nativeCalibrationSolve(
                    stats.sumDx, stats.sumDy, stats.counts, CALIBRATION_K0, CALIBRATION_OFFSET_SCALE, dx, dy
                ) == 1
            ) { "Could not work out a calibration from this practice" }
            val previous = JSONObject()
            if (userCalibrationFile.exists() && userCalibrationFile.length() > 0L) {
                previous.put("calibration", JSONObject(userCalibrationFile.readText(StandardCharsets.UTF_8)))
            }
            atomicWriteString(previousCalibrationFile, previous.toString())
            atomicWriteString(
                userCalibrationFile,
                JSONObject().apply {
                    put("version", 1)
                    put("source", "on_device")
                    put("measurements", stats.counts.sum())
                    put("dx_norm", JSONArray().apply { dx.forEach { put(it.toDouble()) } })
                    put("dy_norm", JSONArray().apply { dy.forEach { put(it.toDouble()) } })
                    put("sigma_x_scale", CALIBRATION_SIGMA_X_SCALE.toDouble())
                    put("sigma_y_scale", CALIBRATION_SIGMA_Y_SCALE.toDouble())
                }.toString()
            )
            trainingSummaryLocked()
        }
        notifyListeners()
        return summary
    }

    /** Restores whatever was in use before the last [applyTraining]. */
    fun undoTraining(): TrainingSummary {
        val summary = synchronized(calibrationLock) {
            if (previousCalibrationFile.exists()) {
                val previous = try {
                    JSONObject(previousCalibrationFile.readText(StandardCharsets.UTF_8)).optJSONObject("calibration")
                } catch (_: Exception) {
                    null
                }
                if (previous != null) {
                    atomicWriteString(userCalibrationFile, previous.toString())
                } else {
                    userCalibrationFile.delete()
                }
                previousCalibrationFile.delete()
            }
            trainingSummaryLocked()
        }
        notifyListeners()
        return summary
    }

    /** Forgets everything learned on this device, including the saved practice sentences. */
    fun resetTraining(): TrainingSummary {
        val summary = synchronized(calibrationLock) {
            calibrationStatsFile.delete()
            userCalibrationFile.delete()
            previousCalibrationFile.delete()
            practiceLogFile.delete()
            trainingSummaryLocked()
        }
        notifyListeners()
        return summary
    }

    fun listJsonlFiles(): List<JsonlFileInfo> {
        val files = dataDir.listFiles { _, name -> name.endsWith(".jsonl") } ?: return emptyList()
        return files.sortedBy { it.name }.map { f ->
            val lines = f.bufferedReader(StandardCharsets.UTF_8).use { reader ->
                var c = 0
                while (true) {
                    val line = reader.readLine() ?: break
                    if (line.isNotBlank()) c++
                }
                c
            }
            JsonlFileInfo(
                name = f.name,
                path = f.absolutePath,
                sizeBytes = f.length(),
                lineCount = lines
            )
        }
    }

    fun readJsonlTail(fileName: String, limit: Int): List<String> {
        val target = resolveJsonlFile(fileName) ?: return emptyList()
        if (!target.exists() || limit <= 0) return emptyList()
        val ring = ArrayDeque<String>(limit.coerceAtMost(1024))
        target.bufferedReader(StandardCharsets.UTF_8).use { reader ->
            while (true) {
                val line = reader.readLine() ?: break
                if (line.isBlank()) continue
                if (ring.size >= limit) {
                    ring.removeFirst()
                }
                ring.addLast(line)
            }
        }
        return ring.toList()
    }

    fun resolveJsonlFile(fileName: String): File? {
        val base = File(fileName).name
        if (!base.endsWith(".jsonl") || base.contains("..")) return null
        val target = File(dataDir, base)
        return if (target.parentFile?.canonicalPath == dataDir.canonicalPath) target else null
    }

    fun readShorthandConfig(): ShorthandConfigData = synchronized(lock) {
        ensureDefaultsSeeded()
        val shorthand = if (shorthandFile.exists()) shorthandFile.readText(StandardCharsets.UTF_8) else ""
        val expansions = if (expansionsFile.exists()) expansionsFile.readText(StandardCharsets.UTF_8) else ""
        val ver = readParamsVersionLocked()
        ShorthandConfigData(shorthand = shorthand, expansions = expansions, paramsVersion = ver)
    }

    fun saveShorthandConfig(shorthand: String, expansions: String): Int {
        val nextVer: Int
        synchronized(lock) {
            atomicWriteString(shorthandFile, shorthand)
            atomicWriteString(expansionsFile, expansions)
            nextVer = readParamsVersionLocked() + 1
            atomicWriteString(paramsVersionFile, nextVer.toString())
        }
        notifyListeners()
        return nextVer
    }

    fun getParamsVersion(): Int = synchronized(lock) { readParamsVersionLocked() }

    fun getRecentEmojis(): List<String> = synchronized(lock) {
        val defaults = listOf(
            "😂", "❤️", "😭", "😍", "😊", "🙏", "🔥", "👍",
            "✨", "🎉", "😅", "🥺", "🤔", "😉", "👀", "💯"
        )
        if (!recentEmojisFile.exists()) return@synchronized defaults
        try {
            val loaded = recentEmojisFile.readLines(StandardCharsets.UTF_8)
                .map { it.trim() }
                .filter { it.isNotEmpty() }
                .distinct()
                .take(32)
            if (loaded.isEmpty()) defaults else loaded
        } catch (_: Exception) {
            defaults
        }
    }

    fun recordRecentEmoji(emoji: String) {
        val clean = emoji.trim()
        if (clean.isEmpty()) return
        synchronized(lock) {
            val current = getRecentEmojis()
            val updated = (listOf(clean) + current.filter { it != clean }).take(32)
            atomicWriteString(recentEmojisFile, updated.joinToString("\n"))
        }
    }

    private fun ensureDefaultsSeeded() {
        if (!shorthandFile.exists()) {
            atomicWriteString(shorthandFile, DefaultShorthand.DEFAULT_SHORTHAND_TEXT)
        }
        if (!expansionsFile.exists()) {
            atomicWriteString(expansionsFile, DefaultShorthand.DEFAULT_EXPANSIONS_TSV)
        }
        if (!paramsVersionFile.exists()) {
            atomicWriteString(paramsVersionFile, "1")
        }
    }

    private fun readParamsVersionLocked(): Int {
        return try {
            if (!paramsVersionFile.exists()) 1
            else paramsVersionFile.readText(StandardCharsets.UTF_8).trim().toIntOrNull() ?: 1
        } catch (_: Exception) {
            1
        }
    }

    private fun loadActivePromptFromDisk() {
        synchronized(lock) {
            if (!activePromptFile.exists()) return
            try {
                val obj = JSONObject(activePromptFile.readText(StandardCharsets.UTF_8))
                activePrompt = ActivePromptData(
                    sessionId = obj.optString("sessionId", "session_default"),
                    promptId = obj.optString("promptId", ""),
                    prompt = obj.optString("prompt", ""),
                    category = obj.optString("category", "general"),
                    language = obj.optString("language", "en"),
                    inputMode = obj.optString("inputMode", "two_thumb").let {
                        if (it == "one_hand") "one_hand" else "two_thumb"
                    },
                    isTutor = obj.optBoolean("isTutor", false),
                    recordIndex = obj.optInt("recordIndex", 0)
                )
            } catch (_: Exception) {
                activePrompt = null
            }
        }
    }

    private fun writeActivePromptFileLocked(prompt: ActivePromptData) {
        val obj = JSONObject().apply {
            put("sessionId", prompt.sessionId)
            put("promptId", prompt.promptId)
            put("prompt", prompt.prompt)
            put("category", prompt.category)
            put("language", prompt.language)
            put("inputMode", prompt.inputMode)
            put("isTutor", prompt.isTutor)
            put("recordIndex", prompt.recordIndex)
        }
        atomicWriteString(activePromptFile, obj.toString())
    }

    private fun buildSchemaV2Record(
        prompt: ActivePromptData,
        device: JSONObject,
        layoutKeys: List<LayoutKeyRect>,
        events: List<TouchEventRecord>,
        flag: String
    ): String {
        val root = JSONObject()
        root.put("schema_version", 2)
        root.put("session_id", prompt.sessionId)
        root.put("prompt_id", prompt.promptId)
        root.put("recorded_at_ms", System.currentTimeMillis())
        root.put("prompt", prompt.prompt)
        root.put("prompt_category", prompt.category)
        root.put("input_mode", prompt.inputMode)
        root.put("handedness", getHandedness())
        root.put("device", device)

        val keysArray = JSONArray()
        for (k in layoutKeys) {
            keysArray.put(JSONObject().apply {
                put("label", k.label)
                put("x", round2(k.x.toDouble()))
                put("y", round2(k.y.toDouble()))
                put("w", round2(k.w.toDouble()))
                put("h", round2(k.h.toDouble()))
            })
        }
        root.put("layout", JSONObject().put("keys", keysArray))

        val eventsArray = JSONArray()
        for (ev in events) {
            eventsArray.put(JSONObject().apply {
                put("t", round2(ev.t))
                put("type", ev.type)
                put("pointer_id", ev.pointerId)
                put("x", round2(ev.x.toDouble()))
                put("y", round2(ev.y.toDouble()))
                put("size", round4(ev.size.toDouble()))
            })
        }
        root.put("events", eventsArray)
        root.put("flag", flag)
        return root.toString()
    }

    private fun appendJsonlLine(target: File, jsonLine: String) {
        synchronized(lock) {
            val bytes = (jsonLine + "\n").toByteArray(StandardCharsets.UTF_8)
            FileOutputStream(target, true).use { fos ->
                fos.write(bytes)
                fos.flush()
                fos.fd.sync()
            }
        }
    }

    private fun atomicWriteString(target: File, content: String) {
        target.parentFile?.mkdirs()
        val tmp = File(target.parentFile, "${target.name}.tmp")
        val bytes = content.toByteArray(StandardCharsets.UTF_8)
        FileOutputStream(tmp).use { fos ->
            fos.write(bytes)
            fos.flush()
            fos.fd.sync()
        }
        if (!tmp.renameTo(target)) {
            target.writeBytes(bytes)
            tmp.delete()
        }
    }

    private fun sanitizeSessionId(raw: String): String {
        val cleaned = raw.replace(Regex("[^A-Za-z0-9_.-]"), "_")
        return if (cleaned.isEmpty()) "session_default" else cleaned
    }

    private fun defaultDeviceJson(): JSONObject {
        val dm = appContext.resources.displayMetrics
        val dpr = if (dm.density > 0f) dm.density else 1f
        return JSONObject().apply {
            put("model", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
            put("os_version", "Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
            put("screen_w", round2((dm.widthPixels / dpr).toDouble()))
            put("screen_h", round2((dm.heightPixels / dpr).toDouble()))
            put("dpr", round2(dpr.toDouble()))
        }
    }

    private fun round2(v: Double): Double = kotlin.math.round(v * 100.0) / 100.0
    private fun round4(v: Double): Double = kotlin.math.round(v * 10000.0) / 10000.0

    companion object {
        val SUPPORTED_LANGUAGES = setOf("en", "pt", "de")

        // On-device calibration. k0 / offset scale are the values cross-validated in
        // eval/fit_calibration.py; sigma scales match the keyboard's built-in defaults.
        private const val CALIBRATION_WORD_GAP_MS = 80f
        private const val CALIBRATION_K0 = 6f
        private const val CALIBRATION_OFFSET_SCALE = 0.75f
        private const val CALIBRATION_SIGMA_X_SCALE = 1.10f
        private const val CALIBRATION_SIGMA_Y_SCALE = 0.80f
        private const val CALIBRATION_MIN_MEASUREMENTS = 40

        @Volatile
        private var instance: LocalStore? = null

        fun getInstance(context: Context): LocalStore {
            return instance ?: synchronized(this) {
                instance ?: LocalStore(context.applicationContext).also { instance = it }
            }
        }
    }
}
