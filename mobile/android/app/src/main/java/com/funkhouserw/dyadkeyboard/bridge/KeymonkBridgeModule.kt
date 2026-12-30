package com.funkhouserw.dyadkeyboard.bridge

import android.content.Context
import android.content.Intent
import android.os.Debug
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.inputmethod.InputMethodManager
import androidx.core.content.FileProvider
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.funkhouserw.dyadkeyboard.core.KeymonkNative
import com.funkhouserw.dyadkeyboard.store.LocalStore
import org.json.JSONObject
import java.util.concurrent.Executors

class KeymonkBridgeModule(
    private val reactContext: ReactApplicationContext
) : ReactContextBaseJavaModule(reactContext) {

    private val localStore: LocalStore = LocalStore.getInstance(reactContext.applicationContext)
    private val executor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    private val nativeLock = Any()

    @Volatile
    private var cachedTrieWordCount: Int = -1

    override fun getName(): String = "KeymonkBridge"

    @ReactMethod
    fun getKeyboardStatus(promise: Promise) {
        executor.execute {
            try {
                val imm = reactContext.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
                val pkg = reactContext.packageName
                val enabled = imm.enabledInputMethodList.any { it.packageName == pkg }
                val defaultIme = Settings.Secure.getString(
                    reactContext.contentResolver,
                    Settings.Secure.DEFAULT_INPUT_METHOD
                ) ?: ""
                val selected = defaultIme.startsWith("$pkg/")

                val wordCount = queryTrieWordCount()

                val map = Arguments.createMap().apply {
                    putBoolean("enabled", enabled)
                    putBoolean("selected", selected)
                    putInt("trieWordCount", wordCount)
                    putString("dataDir", localStore.dataDir.absolutePath)
                    putString(
                        "adbPullHint",
                        "adb exec-out run-as $pkg tar cf - files/keymonk | tar xf -"
                    )
                }
                promise.resolve(map)
            } catch (e: Exception) {
                promise.reject("E_STATUS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun openKeyboardSettings(promise: Promise) {
        try {
            val intent = Intent(Settings.ACTION_INPUT_METHOD_SETTINGS).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            reactContext.startActivity(intent)
            promise.resolve(null)
        } catch (e: Exception) {
            promise.reject("E_SETTINGS", e.message, e)
        }
    }

    @ReactMethod
    fun showKeyboardPicker(promise: Promise) {
        mainHandler.post {
            try {
                val imm = reactContext.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
                imm.showInputMethodPicker()
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_PICKER", e.message, e)
            }
        }
    }

    @ReactMethod
    fun loadPromptBundle(promise: Promise) {
        executor.execute {
            try {
                val json = localStore.loadPromptBundleJson()
                promise.resolve(json)
            } catch (e: Exception) {
                promise.reject("E_PROMPT_BUNDLE", e.message, e)
            }
        }
    }

    @ReactMethod
    fun setActivePrompt(payloadJson: String, promise: Promise) {
        executor.execute {
            try {
                localStore.setActivePromptFromJson(payloadJson)
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_SET_PROMPT", e.message, e)
            }
        }
    }

    @ReactMethod
    fun clearActivePrompt(promise: Promise) {
        executor.execute {
            try {
                localStore.clearActivePrompt()
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_CLEAR_PROMPT", e.message, e)
            }
        }
    }

    @ReactMethod
    fun finalizePrompt(flag: String, promise: Promise) {
        executor.execute {
            try {
                val res = localStore.finalizePrompt(flag)
                val map = Arguments.createMap().apply {
                    putBoolean("saved", res.saved)
                    putInt("eventCount", res.eventCount)
                    putString("path", res.path)
                    putInt("calibrationAdded", res.calibrationAdded)
                }
                promise.resolve(map)
            } catch (e: Exception) {
                promise.reject("E_FINALIZE_PROMPT", e.message, e)
            }
        }
    }

    private fun summaryMap(t: com.funkhouserw.dyadkeyboard.store.TrainingSummary) = Arguments.createMap().apply {
        putInt("measurements", t.measurements)
        putInt("prompts", t.prompts)
        putInt("words", t.words)
        putDouble("activeMs", t.activeMs)
        putInt("leftTouches", t.leftTouches)
        putInt("rightTouches", t.rightTouches)
        putInt("minMeasurements", t.minMeasurements)
        putBoolean("trained", t.trained)
        putInt("appliedMeasurements", t.appliedMeasurements)
        putBoolean("canApply", t.canApply)
        putBoolean("canUndo", t.canUndo)
        putInt("recordCount", t.recordCount)
        putDouble("exportBytes", t.exportBytes.toDouble())
        putArray("keys", Arguments.createArray().apply {
            for (k in t.keys) {
                pushMap(Arguments.createMap().apply {
                    putString("key", k.key.toString())
                    putInt("n", k.n)
                    putDouble("dx", k.dx)
                    putDouble("dy", k.dy)
                })
            }
        })
    }

    @ReactMethod
    fun getTrainingSummary(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(summaryMap(localStore.getTrainingSummary()))
            } catch (e: Exception) {
                promise.reject("E_TRAINING_SUMMARY", e.message, e)
            }
        }
    }

    @ReactMethod
    fun applyTraining(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(summaryMap(localStore.applyTraining()))
            } catch (e: Throwable) {
                promise.reject("E_APPLY_TRAINING", e.message, e)
            }
        }
    }

    @ReactMethod
    fun undoTraining(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(summaryMap(localStore.undoTraining()))
            } catch (e: Exception) {
                promise.reject("E_UNDO_TRAINING", e.message, e)
            }
        }
    }

    @ReactMethod
    fun resetTraining(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(summaryMap(localStore.resetTraining()))
            } catch (e: Exception) {
                promise.reject("E_RESET_TRAINING", e.message, e)
            }
        }
    }

    @ReactMethod
    fun getAutoCommitDelayMs(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(localStore.getAutoCommitDelayMs())
            } catch (e: Exception) {
                promise.reject("E_GET_AUTOCOMMIT", e.message, e)
            }
        }
    }

    @ReactMethod
    fun setAutoCommitDelayMs(delayMs: Int, promise: Promise) {
        executor.execute {
            try {
                localStore.setAutoCommitDelayMs(delayMs)
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_SET_AUTOCOMMIT", e.message, e)
            }
        }
    }

    @ReactMethod
    fun getHandedness(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(localStore.getHandedness())
            } catch (e: Exception) {
                promise.reject("E_GET_HANDEDNESS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun setHandedness(mode: String, promise: Promise) {
        executor.execute {
            try {
                localStore.setHandedness(mode)
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_SET_HANDEDNESS", e.message, e)
            }
        }
    }

    // ---- Learned words ----

    private fun learnedWordsMap() = Arguments.createMap().apply {
        putBoolean("enabled", localStore.isLearnWordsEnabled())
        putInt("count", localStore.learnedWordCount())
        putBoolean("countKnown", true)
    }

    @ReactMethod
    fun getLearnedWords(promise: Promise) {
        executor.execute {
            try {
                promise.resolve(learnedWordsMap())
            } catch (e: Exception) {
                promise.reject("E_LEARNED_WORDS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun setLearnWords(enabled: Boolean, promise: Promise) {
        executor.execute {
            try {
                localStore.setLearnWordsEnabled(enabled)
                promise.resolve(learnedWordsMap())
            } catch (e: Exception) {
                promise.reject("E_LEARNED_WORDS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun forgetLearnedWords(promise: Promise) {
        executor.execute {
            try {
                localStore.forgetLearnedWords()
                promise.resolve(learnedWordsMap())
            } catch (e: Exception) {
                promise.reject("E_LEARNED_WORDS", e.message, e)
            }
        }
    }

    /** Shares the learned-word counts as a file. Returns false when there is nothing to export. */
    @ReactMethod
    fun exportLearnedWords(promise: Promise) {
        executor.execute {
            try {
                val target = localStore.buildLearnedWordsExport()
                if (target == null) {
                    promise.reject("E_NOT_FOUND", "No learned words yet")
                    return@execute
                }
                shareFile(target, "text/tab-separated-values")
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_SHARE", e.message, e)
            }
        }
    }

    private fun shareFile(target: java.io.File, mime: String) {
        val uri = FileProvider.getUriForFile(reactContext, "${reactContext.packageName}.fileprovider", target)
        val sendIntent = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
            putExtra(Intent.EXTRA_SUBJECT, target.name)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        reactContext.startActivity(
            Intent.createChooser(sendIntent, "Share ${target.name}").apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
        )
    }

    @ReactMethod
    fun getTypingPrefs(promise: Promise) {
        executor.execute {
            try {
                val map = Arguments.createMap().apply {
                    putBoolean("hapticsEnabled", localStore.isHapticsEnabled())
                    putBoolean("autoCapEnabled", localStore.isAutoCapEnabled())
                    putBoolean("doubleSpacePeriod", localStore.isDoubleSpacePeriodEnabled())
                    putInt("keyboardHeightDp", localStore.getKeyboardHeightDp())
                }
                promise.resolve(map)
            } catch (e: Exception) {
                promise.reject("E_GET_TYPING_PREFS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun setTypingPrefs(
        hapticsEnabled: Boolean,
        autoCapEnabled: Boolean,
        doubleSpacePeriod: Boolean,
        keyboardHeightDp: Int,
        promise: Promise
    ) {
        executor.execute {
            try {
                localStore.setHapticsEnabled(hapticsEnabled)
                localStore.setAutoCapEnabled(autoCapEnabled)
                localStore.setDoubleSpacePeriodEnabled(doubleSpacePeriod)
                localStore.setKeyboardHeightDp(keyboardHeightDp)
                promise.resolve(null)
            } catch (e: Exception) {
                promise.reject("E_SET_TYPING_PREFS", e.message, e)
            }
        }
    }

    @ReactMethod
    fun readShorthandConfig(promise: Promise) {
        executor.execute {
            try {
                val cfg = localStore.readShorthandConfig()
                val map = Arguments.createMap().apply {
                    putString("shorthand", cfg.shorthand)
                    putString("expansions", cfg.expansions)
                    putInt("paramsVersion", cfg.paramsVersion)
                }
                promise.resolve(map)
            } catch (e: Exception) {
                promise.reject("E_READ_SHORTHAND", e.message, e)
            }
        }
    }

    @ReactMethod
    fun saveShorthandConfig(shorthand: String, expansions: String, promise: Promise) {
        executor.execute {
            try {
                val ver = localStore.saveShorthandConfig(shorthand, expansions)
                val map = Arguments.createMap().apply {
                    putInt("paramsVersion", ver)
                }
                promise.resolve(map)
            } catch (e: Exception) {
                promise.reject("E_SAVE_SHORTHAND", e.message, e)
            }
        }
    }

    /**
     * Opens the share sheet with the practice log: every practice sentence and the touches recorded
     * for it. Nothing leaves the device unless the user picks a destination here.
     */
    @ReactMethod
    fun exportTrainingData(promise: Promise) {
        try {
            val target = localStore.practiceLogFile
            if (!target.exists()) {
                promise.reject("E_NOT_FOUND", "No practice data yet")
                return
            }
            val uri = FileProvider.getUriForFile(
                reactContext,
                "${reactContext.packageName}.fileprovider",
                target
            )
            val sendIntent = Intent(Intent.ACTION_SEND).apply {
                type = "application/x-ndjson"
                putExtra(Intent.EXTRA_STREAM, uri)
                putExtra(Intent.EXTRA_SUBJECT, target.name)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val chooser = Intent.createChooser(sendIntent, "Share ${target.name}").apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            reactContext.startActivity(chooser)
            promise.resolve(null)
        } catch (e: Exception) {
            promise.reject("E_SHARE", e.message, e)
        }
    }

    private fun queryTrieWordCount(): Int {
        val cached = cachedTrieWordCount
        if (cached > 0) return cached
        return synchronized(nativeLock) {
            if (cachedTrieWordCount > 0) return@synchronized cachedTrieWordCount
            val path = localStore.getTriePath() ?: return@synchronized 0
            val handle = KeymonkNative.nativeCreate()
            if (handle == 0L) return@synchronized 0
            try {
                if (KeymonkNative.nativeLoadTrie(handle, path) == 1) {
                    val count = KeymonkNative.nativeTrieWordCount(handle)
                    if (count > 0) cachedTrieWordCount = count
                    count
                } else {
                    0
                }
            } finally {
                KeymonkNative.nativeDestroy(handle)
            }
        }
    }

    private fun currentPssMb(): Double {
        val mi = Debug.MemoryInfo()
        Debug.getMemoryInfo(mi)
        return Math.round((mi.totalPss / 1024.0) * 100.0) / 100.0
    }
}
