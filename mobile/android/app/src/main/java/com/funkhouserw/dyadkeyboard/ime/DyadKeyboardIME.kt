package com.funkhouserw.dyadkeyboard.ime

import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.inputmethodservice.InputMethodService
import android.os.Build
import android.os.Bundle
import android.os.Debug
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.text.TextUtils
import android.util.Size
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InlineSuggestionsRequest
import android.view.inputmethod.InlineSuggestionsResponse
import android.view.inputmethod.InputMethodManager
import android.view.inputmethod.InputMethodSubtype
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.inline.InlinePresentationSpec
import androidx.annotation.RequiresApi
import androidx.autofill.inline.UiVersions
import androidx.autofill.inline.common.TextViewStyle
import androidx.autofill.inline.common.ViewStyle
import androidx.autofill.inline.v1.InlineSuggestionUi
import kotlin.math.abs
import com.funkhouserw.dyadkeyboard.core.KeymonkNative
import com.funkhouserw.dyadkeyboard.store.LocalStore
import com.funkhouserw.dyadkeyboard.store.TouchEventRecord
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors

class DyadKeyboardIME : InputMethodService(), KeyboardCanvasView.Callbacks, LocalStore.Listener {

    private lateinit var localStore: LocalStore
    private lateinit var rootView: LinearLayout
    private lateinit var keyboardView: KeyboardCanvasView
    private lateinit var recContainer: LinearLayout
    private lateinit var voiceChip: TextView
    private lateinit var langChip: TextView
    private lateinit var inlineAutofillScrollView: HorizontalScrollView
    private lateinit var inlineAutofillContainer: LinearLayout
    private lateinit var candidateScrollView: HorizontalScrollView
    private lateinit var candidateContainer: LinearLayout
    private lateinit var emojiPickerView: EmojiPickerView
    private lateinit var clipboardPanelView: ClipboardPanelView

    private lateinit var clipboardManager: ClipboardManager
    private val clipboardListener = ClipboardManager.OnPrimaryClipChangedListener {
        mainHandler.post { capturePrimaryClip(markFresh = true) }
    }
    private val clipHistory = ArrayList<ClipEntry>(16)
    private var nextClipId: Long = 1L
    private var latestSuggestionClip: ClipEntry? = null
    private var lastCapturedClipSig: String = ""
    private var hasActiveSelection: Boolean = false
    private var isUriField: Boolean = false
    private var isIncognitoField: Boolean = false
    private var isSensitiveField: Boolean = false
    private var lastSpaceTapUptimeMs: Long = 0L
    private var forgotBannerActive: Boolean = false
    private val clearForgotBannerRunnable = Runnable {
        forgotBannerActive = false
        if (currentCandidates.isEmpty()) {
            refreshCandidateBarUtilityState()
        }
    }

    private data class RecallTarget(
        val word: String,
        val beforeLen: Int,
        val afterLen: Int
    )

    private val recentWordCandidates = LinkedHashMap<String, List<String>>(64, 0.75f, true)
    private var recallTarget: RecallTarget? = null

    private val mainHandler = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private val nativeLock = Any()

    @Volatile
    private var nativeHandle: Long = 0L

    @Volatile
    private var trieLoaded: Boolean = false

    @Volatile
    private var activeLanguage: String = "en"

    private var lastCommittedWord: String = ""
    private var lastCommittedHasSpace: Boolean = false
    private var isComposingWord: Boolean = false
    private var lastComposingText: String = ""
    private var lastEditUptimeMs: Long = 0L
    private var pendingAutoSpace: Boolean = false
    private var currentCandidates: List<String> = emptyList()
    private var personalCommitsSinceSave: Int = 0
    private var seenLearnedWordsEpoch: Int = 0
    private var cachedExpansions: Map<String, String> = emptyMap()

    override fun onCreate() {
        super.onCreate()
        localStore = LocalStore.getInstance(applicationContext)
        localStore.addListener(this)
        activeLanguage = localStore.getActiveLanguage()
        clipboardManager = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        try {
            clipboardManager.addPrimaryClipChangedListener(clipboardListener)
        } catch (_: Exception) {
        }
        capturePrimaryClip(markFresh = false)

        worker.execute {
            localStore.ensureAssetsCopied()
            cachedExpansions = localStore.getExpansionsMap()
            synchronized(nativeLock) {
                if (nativeHandle == 0L) {
                    nativeHandle = KeymonkNative.nativeCreate()
                }
                if (nativeHandle != 0L) {
                    loadLanguageLocked(activeLanguage)
                    loadCalibrationLocked()
                }
            }
        }
    }

    private fun loadLanguageLocked(lang: String) {
        val triePath = localStore.getTriePath(lang)
        if (triePath != null) {
            trieLoaded = KeymonkNative.nativeLoadTrie(nativeHandle, triePath) == 1
        }
        val lmPath = localStore.getLmPath(lang)
        if (lmPath != null) {
            KeymonkNative.nativeLoadKenlmLazy(nativeHandle, 0, lmPath)
        } else {
            KeymonkNative.nativeUnloadKenlm(nativeHandle, 0)
        }
        KeymonkNative.nativeClearPersonalLm(nativeHandle)
        KeymonkNative.nativeLoadPersonalLm(nativeHandle, localStore.getPersonalLmPath(lang))
    }

    /** Reads a calibration file into the engine. Returns false if it is missing or malformed. */
    private fun applyCalibrationFileLocked(path: String?): Boolean {
        if (path == null) return false
        return try {
            val file = File(path)
            if (!file.exists()) return false
            val obj = JSONObject(file.readText(StandardCharsets.UTF_8))
            val dxArr = obj.optJSONArray("dx_norm")
            val dyArr = obj.optJSONArray("dy_norm")
            val sx = obj.optDouble("sigma_x_scale", 1.0).toFloat()
            val sy = obj.optDouble("sigma_y_scale", 1.0).toFloat()
            val dx = if (dxArr != null && dxArr.length() == 26) FloatArray(26) { dxArr.optDouble(it, 0.0).toFloat() } else null
            val dy = if (dyArr != null && dyArr.length() == 26) FloatArray(26) { dyArr.optDouble(it, 0.0).toFloat() } else null
            KeymonkNative.nativeSetCalibration(nativeHandle, dx, dy, sx, sy)
            true
        } catch (_: Exception) {
            false
        }
    }

    private fun loadCalibrationLocked() {
        // Training the user applied wins over the presets.
        if (applyCalibrationFileLocked(localStore.getAppliedCalibrationPath())) return
        val handedness = localStore.getHandedness()
        val leftKeys = "qwertasdfgzxcvb"
        when (handedness) {
            "right" -> {
                val dx = FloatArray(26) { i ->
                    val ch = ('a' + i)
                    if (ch in leftKeys) 0.04f else 0.10f
                }
                val dy = FloatArray(26) { i ->
                    val ch = ('a' + i)
                    if (ch in leftKeys) -0.05f else 0.0f
                }
                KeymonkNative.nativeSetCalibration(nativeHandle, dx, dy, 1.10f, 0.80f)
                return
            }
            "neutral" -> {
                KeymonkNative.nativeSetCalibration(nativeHandle, null, null, 1.0f, 0.85f)
                return
            }
            else -> {
                if (applyCalibrationFileLocked(localStore.getCalibrationPath())) return
                val dx = FloatArray(26) { i ->
                    val ch = ('a' + i)
                    if (ch in leftKeys) -0.10f else -0.04f
                }
                val dy = FloatArray(26) { i ->
                    val ch = ('a' + i)
                    if (ch in leftKeys) 0.0f else -0.05f
                }
                KeymonkNative.nativeSetCalibration(nativeHandle, dx, dy, 1.10f, 0.80f)
            }
        }
    }

    override fun onDestroy() {
        if (::clipboardManager.isInitialized) {
            try {
                clipboardManager.removePrimaryClipChangedListener(clipboardListener)
            } catch (_: Exception) {
            }
        }
        localStore.removeListener(this)
        val langSnapshot = activeLanguage
        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle != 0L) {
                    savePersonalLmLocked(localStore.getPersonalLmPath(langSnapshot))
                    KeymonkNative.nativeDestroy(nativeHandle)
                    nativeHandle = 0L
                    trieLoaded = false
                }
            }
        }
        worker.shutdown()
        super.onDestroy()
    }

    override fun onCreateInputView(): View {
        val dpr = resources.displayMetrics.density
        fun dp(v: Float): Int = (v * dpr).toInt()

        rootView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            isMotionEventSplittingEnabled = false
            setBackgroundColor(Color.parseColor("#0F172A"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }

        // Pad cleanly above Android's navigation bar / collapse chevron / globe overlay!
        rootView.setOnApplyWindowInsetsListener { v, insets ->
            val bottom = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                insets.getInsets(WindowInsets.Type.navigationBars() or WindowInsets.Type.displayCutout()).bottom
            } else {
                @Suppress("DEPRECATION")
                insets.systemWindowInsetBottom
            }
            v.setPadding(0, 0, 0, bottom + dp(4f))
            insets
        }

        // Candidate + status bar
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#1E293B"))
            setPadding(dp(6f), dp(4f), dp(6f), dp(4f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(44f)
            )
        }

        // Shown while the Practice tab is measuring touches
        recContainer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(2f), 0, dp(4f), 0)
            visibility = if (localStore.isCollecting()) View.VISIBLE else View.GONE
        }
        val dot = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#22D3EE"))
            }
            layoutParams = LinearLayout.LayoutParams(dp(7f), dp(7f)).apply {
                marginEnd = dp(3f)
            }
        }
        val recLabel = TextView(this).apply {
            text = "PRACTICE"
            setTextColor(Color.parseColor("#A5F3FC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 9f)
            typeface = Typeface.DEFAULT_BOLD
        }
        recContainer.addView(dot)
        recContainer.addView(recLabel)
        bar.addView(recContainer)

        // Android 11+ Inline Autofill strip (swaps cleanly with candidates for passwords / 2FA codes)
        inlineAutofillScrollView = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f).apply {
                marginEnd = dp(4f)
            }
        }
        inlineAutofillContainer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            )
        }
        inlineAutofillScrollView.addView(inlineAutofillContainer)
        bar.addView(inlineAutofillScrollView)

        // Horizontally scrollable candidate strip (holds up to 8 predictions; top 3 fill view cleanly)
        candidateScrollView = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f).apply {
                marginEnd = dp(4f)
            }
        }
        candidateContainer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            )
        }
        candidateScrollView.addView(candidateContainer)
        bar.addView(candidateScrollView)

        // 1-tap Voice Dictation switcher chip (hands off to installed voice IME; zero permissions)
        voiceChip = TextView(this).apply {
            text = "🎤"
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(dp(5f), dp(4f), dp(5f), dp(4f))
            background = GradientDrawable().apply {
                cornerRadius = 6f * dpr
                setColor(Color.parseColor("#334155"))
            }
            visibility = if (findVoiceImeTarget() != null) View.VISIBLE else View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                marginEnd = dp(4f)
            }
            setOnClickListener { switchToVoiceIme() }
        }
        bar.addView(voiceChip)

        // 1-tap EN | PT | DE language chip (100% QWERTY layout preserved)
        langChip = TextView(this).apply {
            text = activeLanguage.uppercase()
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 10f)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(6f), dp(5f), dp(6f), dp(5f))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                marginEnd = dp(4f)
            }
            setOnClickListener { cycleLanguage() }
        }
        updateLangChipVisual(activeLanguage)
        bar.addView(langChip)
        rootView.addView(bar)

        // Small visual/touch dead-zone spacer so high top-row swipes don't clip candidate buttons.
        val barSpacer = View(this).apply {
            setBackgroundColor(Color.parseColor("#0F172A"))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(4f)
            )
        }
        rootView.addView(barSpacer)

        val panelHeightPx = computePanelHeightPx()

        // Keyboard canvas
        keyboardView = KeyboardCanvasView(this).apply {
            callbacks = this@DyadKeyboardIME
            autoCommitEnabled = true
            hapticsEnabled = localStore.isHapticsEnabled()
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                panelHeightPx
            )
        }
        rootView.addView(keyboardView)

        // Built-in dark emoji picker (same height as keyboardView, swapped cleanly on tap)
        emojiPickerView = EmojiPickerView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                panelHeightPx
            )
            callbacks = object : EmojiPickerView.Callbacks {
                override fun onEmojiSelected(emoji: String) {
                    val ic = currentInputConnection ?: return
                    recallTarget = null
                    pendingAutoSpace = false
                    if (!isComposingWord) {
                        ic.finishComposingText()
                    }
                    ic.commitText(emoji, 1)
                    lastEditUptimeMs = SystemClock.uptimeMillis()
                    isComposingWord = false
                    lastComposingText = ""
                    lastCommittedWord = ""
                    lastCommittedHasSpace = false
                    setCandidates(emptyList())
                    localStore.recordRecentEmoji(emoji)
                    setRecents(localStore.getRecentEmojis())
                    refreshMidWordDirectTap(ic)
                }

                override fun onBackspaceTap() {
                    this@DyadKeyboardIME.onBackspaceTap(hadPendingStrokes = false)
                }

                override fun onClose() {
                    showEmojiPicker(false)
                }
            }
        }
        rootView.addView(emojiPickerView)

        // Built-in dark in-memory Clipboard panel (same height as keyboardView)
        clipboardPanelView = ClipboardPanelView(this).apply {
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                panelHeightPx
            )
            callbacks = object : ClipboardPanelView.Callbacks {
                override fun onPasteClip(entry: ClipEntry) {
                    pasteTextDirectly(entry.text)
                    if (latestSuggestionClip?.id == entry.id) {
                        latestSuggestionClip = null
                    }
                    showClipboardPanel(false)
                }

                override fun onDeleteClip(id: Long) {
                    clipHistory.removeAll { it.id == id }
                    if (latestSuggestionClip?.id == id) {
                        latestSuggestionClip = null
                    }
                    clipboardPanelView.setClips(currentDisplayClips())
                    refreshCandidateBarUtilityState()
                }

                override fun onTogglePin(id: Long) {
                    val idx = clipHistory.indexOfFirst { it.id == id }
                    if (idx >= 0) {
                        val cur = clipHistory[idx]
                        clipHistory[idx] = cur.copy(pinned = !cur.pinned)
                        clipboardPanelView.setClips(currentDisplayClips())
                    }
                }

                override fun onClearUnpinned() {
                    clipHistory.removeAll { !it.pinned }
                    latestSuggestionClip = null
                    clipboardPanelView.setClips(currentDisplayClips())
                    refreshCandidateBarUtilityState()
                }

                override fun onCutTap() {
                    performCut()
                }

                override fun onCopyTap() {
                    performCopy()
                }

                override fun onPastePrimaryTap() {
                    performPastePrimary()
                    showClipboardPanel(false)
                }

                override fun onSelectAllTap() {
                    performSelectAll()
                }

                override fun onUndoTap() {
                    performUndo()
                }

                override fun onBackspaceTap() {
                    this@DyadKeyboardIME.onBackspaceTap(hadPendingStrokes = false)
                }

                override fun onClose() {
                    showClipboardPanel(false)
                }
            }
        }
        rootView.addView(clipboardPanelView)

        updateRecBadge()
        rootView.requestApplyInsets()
        return rootView
    }

    private fun updateLangChipVisual(lang: String) {
        if (!::langChip.isInitialized) return
        val dpr = resources.displayMetrics.density
        if (isIncognitoField) {
            langChip.text = "🕶 ${lang.uppercase()}"
            langChip.setTextColor(Color.parseColor("#DDD6FE"))
            langChip.background = GradientDrawable().apply {
                cornerRadius = 6f * dpr
                setColor(Color.parseColor("#4C1D95"))
            }
            return
        }
        val (textColor, bgColor) = when (lang) {
            "pt" -> "#6EE7B7" to "#064E3B"
            "de" -> "#FDE68A" to "#78350F"
            else -> "#7DD3FC" to "#0C4A6E"
        }
        langChip.text = lang.uppercase()
        langChip.setTextColor(Color.parseColor(textColor))
        langChip.background = GradientDrawable().apply {
            cornerRadius = 6f * dpr
            setColor(Color.parseColor(bgColor))
        }
    }

    private fun computePanelHeightPx(): Int {
        val dpr = resources.displayMetrics.density
        val isLandscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        val heightDp = if (isLandscape) 172 else localStore.getKeyboardHeightDp()
        return (heightDp * dpr).toInt()
    }

    private fun applyPanelHeights() {
        val h = computePanelHeightPx()
        if (::keyboardView.isInitialized) {
            val lp = keyboardView.layoutParams
            if (lp != null && lp.height != h) {
                lp.height = h
                keyboardView.layoutParams = lp
            }
        }
        if (::emojiPickerView.isInitialized) {
            val lp = emojiPickerView.layoutParams
            if (lp != null && lp.height != h) {
                lp.height = h
                emojiPickerView.layoutParams = lp
            }
        }
        if (::clipboardPanelView.isInitialized) {
            val lp = clipboardPanelView.layoutParams
            if (lp != null && lp.height != h) {
                lp.height = h
                clipboardPanelView.layoutParams = lp
            }
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applyPanelHeights()
    }

    private fun findVoiceImeTarget(): Pair<String, InputMethodSubtype>? {
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager ?: return null
        val myPkg = packageName
        for (imi in imm.enabledInputMethodList) {
            if (imi.packageName == myPkg) continue
            val subtypes = try {
                imm.getEnabledInputMethodSubtypeList(imi, true)
            } catch (_: Exception) {
                emptyList()
            }
            for (st in subtypes) {
                if (st.mode.equals("voice", ignoreCase = true)) {
                    return imi.id to st
                }
            }
        }
        return null
    }

    private fun switchToVoiceIme() {
        val target = findVoiceImeTarget() ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                switchInputMethod(target.first, target.second)
            } else {
                switchInputMethod(target.first)
            }
        } catch (_: Exception) {
            try {
                (getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager)?.showInputMethodPicker()
            } catch (_: Exception) {
            }
        }
    }

    private fun resolveReturnKeyLabel(info: EditorInfo?): String {
        if (info == null) return "↵"
        if ((info.imeOptions and EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) return "↵"
        val multiLine = (info.inputType and InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0
        if (multiLine) return "↵"
        return when (info.imeOptions and EditorInfo.IME_MASK_ACTION) {
            EditorInfo.IME_ACTION_SEARCH -> "🔍"
            EditorInfo.IME_ACTION_GO -> "Go"
            EditorInfo.IME_ACTION_SEND -> "➤"
            EditorInfo.IME_ACTION_NEXT -> "Next"
            EditorInfo.IME_ACTION_PREVIOUS -> "Prev"
            EditorInfo.IME_ACTION_DONE -> "Done"
            else -> "↵"
        }
    }

    private fun clearInlineAutofill() {
        if (::inlineAutofillContainer.isInitialized) {
            inlineAutofillContainer.removeAllViews()
        }
        if (::inlineAutofillScrollView.isInitialized) {
            inlineAutofillScrollView.visibility = View.GONE
        }
        if (::candidateScrollView.isInitialized) {
            candidateScrollView.visibility = View.VISIBLE
        }
    }

    @RequiresApi(Build.VERSION_CODES.R)
    override fun onCreateInlineSuggestionsRequest(uiExtras: Bundle): InlineSuggestionsRequest? {
        return try {
            val dpr = resources.displayMetrics.density
            fun dp(v: Float): Int = (v * dpr).toInt()
            val chipStyle = ViewStyle.Builder()
                .setBackgroundColor(Color.parseColor("#0C4A6E"))
                .setPadding(dp(10f), dp(4f), dp(10f), dp(4f))
                .build()
            val titleStyle = TextViewStyle.Builder()
                .setTextColor(Color.parseColor("#E0F2FE"))
                .setTextSize(13f)
                .build()
            val subtitleStyle = TextViewStyle.Builder()
                .setTextColor(Color.parseColor("#94A3B8"))
                .setTextSize(11f)
                .build()
            val suggestionStyle = InlineSuggestionUi.newStyleBuilder()
                .setChipStyle(chipStyle)
                .setTitleStyle(titleStyle)
                .setSubtitleStyle(subtitleStyle)
                .build()
            val stylesBundle = UiVersions.newStylesBuilder()
                .addStyle(suggestionStyle)
                .build()
            val spec = InlinePresentationSpec.Builder(
                Size(dp(48f), dp(34f)),
                Size(dp(220f), dp(36f))
            ).setStyle(stylesBundle).build()
            InlineSuggestionsRequest.Builder(listOf(spec))
                .setMaxSuggestionCount(5)
                .build()
        } catch (_: Exception) {
            null
        }
    }

    @RequiresApi(Build.VERSION_CODES.R)
    override fun onInlineSuggestionsResponse(response: InlineSuggestionsResponse): Boolean {
        val suggestions = response.inlineSuggestions
        if (suggestions.isEmpty()) {
            mainHandler.post { clearInlineAutofill() }
            return true
        }
        val dpr = resources.displayMetrics.density
        fun dp(v: Float): Int = (v * dpr).toInt()
        val targetSize = Size(ViewGroup.LayoutParams.WRAP_CONTENT, dp(36f))
        val inflated = ArrayList<View?>(suggestions.size)
        for (i in suggestions.indices) {
            inflated.add(null)
        }
        var remaining = suggestions.size
        for (i in suggestions.indices) {
            try {
                suggestions[i].inflate(this, targetSize, mainExecutor) { contentView ->
                    inflated[i] = contentView
                    remaining--
                    if (remaining <= 0) {
                        val validViews = inflated.filterNotNull()
                        if (validViews.isEmpty()) {
                            clearInlineAutofill()
                        } else if (::inlineAutofillContainer.isInitialized && ::inlineAutofillScrollView.isInitialized) {
                            inlineAutofillContainer.removeAllViews()
                            for (v in validViews) {
                                val lp = LinearLayout.LayoutParams(
                                    LinearLayout.LayoutParams.WRAP_CONTENT,
                                    LinearLayout.LayoutParams.MATCH_PARENT
                                ).apply {
                                    marginEnd = dp(6f)
                                }
                                inlineAutofillContainer.addView(v, lp)
                            }
                            if (::candidateScrollView.isInitialized) {
                                candidateScrollView.visibility = View.GONE
                            }
                            inlineAutofillScrollView.scrollTo(0, 0)
                            inlineAutofillScrollView.visibility = View.VISIBLE
                        }
                    }
                }
            } catch (_: Exception) {
                remaining--
            }
        }
        return true
    }

    private fun cycleLanguage() {
        val next = when (activeLanguage) {
            "en" -> "pt"
            "pt" -> "de"
            else -> "en"
        }
        switchLanguage(next, persist = true)
    }

    private fun switchLanguage(newLang: String, persist: Boolean = true) {
        val target = localStore.normalizeLanguage(newLang)
        val prev = activeLanguage
        if (persist) {
            localStore.setActiveLanguage(target)
        }
        activeLanguage = target
        mainHandler.post { updateLangChipVisual(target) }
        if (target == prev) return

        if (::keyboardView.isInitialized) {
            keyboardView.clearPendingStrokes()
        }
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        recallTarget = null
        setCandidates(emptyList())

        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle != 0L) {
                    savePersonalLmLocked(localStore.getPersonalLmPath(prev))
                    loadLanguageLocked(target)
                }
            }
        }
    }

    override fun onCurrentInputMethodSubtypeChanged(newSubtype: InputMethodSubtype?) {
        super.onCurrentInputMethodSubtypeChanged(newSubtype)
        val locale = newSubtype?.locale
        if (!locale.isNullOrEmpty()) {
            switchLanguage(locale, persist = true)
        }
    }

    override fun onStartInputView(attribute: EditorInfo?, restarting: Boolean) {
        super.onStartInputView(attribute, restarting)
        worker.execute { synchronized(nativeLock) { syncLearnedWordsLocked() } }
        val inputClass = (attribute?.inputType ?: 0) and InputType.TYPE_MASK_CLASS
        val numericMode = when (inputClass) {
            InputType.TYPE_CLASS_PHONE -> KeyboardLayoutMode.PHONE_PAD
            InputType.TYPE_CLASS_NUMBER, InputType.TYPE_CLASS_DATETIME -> KeyboardLayoutMode.NUMPAD
            else -> KeyboardLayoutMode.SYMBOLS
        }
        val startInNumeric = inputClass == InputType.TYPE_CLASS_NUMBER ||
            inputClass == InputType.TYPE_CLASS_PHONE ||
            inputClass == InputType.TYPE_CLASS_DATETIME
        isUriField = isUriInputType(attribute)
        isIncognitoField = attribute != null &&
            (attribute.imeOptions and EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING) != 0
        isSensitiveField = isPasswordInputType(attribute) || isUriField || isEmailInputType(attribute) || isIncognitoField
        val delayMs = localStore.getAutoCommitDelayMs().toLong()
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
        val subtypeLocale = imm?.currentInputMethodSubtype?.locale
        val desiredLang = if (!subtypeLocale.isNullOrEmpty()) {
            localStore.normalizeLanguage(subtypeLocale)
        } else {
            localStore.getActiveLanguage()
        }
        if (desiredLang != activeLanguage) {
            switchLanguage(desiredLang, persist = true)
        } else {
            updateLangChipVisual(activeLanguage)
        }
        if (::voiceChip.isInitialized) {
            voiceChip.visibility = if (findVoiceImeTarget() != null) View.VISIBLE else View.GONE
        }
        applyPanelHeights()
        if (::keyboardView.isInitialized) {
            keyboardView.literalMode = isLiteralInputType(attribute)
            keyboardView.preferredNumericMode = numericMode
            keyboardView.layoutMode = if (startInNumeric) numericMode else KeyboardLayoutMode.LETTERS
            keyboardView.autoCommitDelayMs = delayMs
            keyboardView.autoCommitEnabled = delayMs > 0L
            keyboardView.hapticsEnabled = localStore.isHapticsEnabled()
            keyboardView.returnKeyLabel = resolveReturnKeyLabel(attribute)
            keyboardView.shiftState = ShiftState.OFF
            keyboardView.clearPendingStrokes()
        }
        if (::rootView.isInitialized) {
            rootView.requestApplyInsets()
        }
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        lastSpaceTapUptimeMs = 0L
        forgotBannerActive = false
        mainHandler.removeCallbacks(clearForgotBannerRunnable)
        hasActiveSelection = (attribute != null && attribute.initialSelStart >= 0 &&
            attribute.initialSelEnd >= 0 && attribute.initialSelStart != attribute.initialSelEnd)
        recentWordCandidates.clear()
        recallTarget = null
        clearInlineAutofill()
        showEmojiPicker(false)
        showClipboardPanel(false)
        capturePrimaryClip(markFresh = false)
        setCandidates(emptyList())
        refreshMidWordDirectTap(currentInputConnection)
        refreshAutoShift(currentInputConnection)
        updateRecBadge()
    }

    override fun onFinishInput() {
        if (::keyboardView.isInitialized) {
            keyboardView.cancelTimers()
            keyboardView.clearPendingStrokes()
        }
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        recallTarget = null
        super.onFinishInput()
    }

    override fun onFinishInputView(finishingInput: Boolean) {
        if (::keyboardView.isInitialized) {
            keyboardView.cancelTimers()
            keyboardView.clearPendingStrokes()
        }
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        recallTarget = null
        clearInlineAutofill()
        mainHandler.removeCallbacks(clearForgotBannerRunnable)
        forgotBannerActive = false
        showEmojiPicker(false)
        showClipboardPanel(false)
        if (personalCommitsSinceSave > 0) {
            personalCommitsSinceSave = 0
            val langSnapshot = activeLanguage
            worker.execute {
                synchronized(nativeLock) {
                    if (nativeHandle != 0L) {
                        savePersonalLmLocked(localStore.getPersonalLmPath(langSnapshot))
                    }
                }
            }
        }
        super.onFinishInputView(finishingInput)
    }

    override fun onUpdateSelection(
        oldSelStart: Int,
        oldSelEnd: Int,
        newSelStart: Int,
        newSelEnd: Int,
        candidatesStart: Int,
        candidatesEnd: Int
    ) {
        super.onUpdateSelection(oldSelStart, oldSelEnd, newSelStart, newSelEnd, candidatesStart, candidatesEnd)
        val selectionNow = (newSelStart != newSelEnd)
        val selectionChanged = (selectionNow != hasActiveSelection)
        hasActiveSelection = selectionNow
        if (::keyboardView.isInitialized && keyboardView.hasActivePointers()) return
        val recentOwnEdit = (SystemClock.uptimeMillis() - lastEditUptimeMs) < 150L
        if (isComposingWord) {
            // React Native's TextInput echoes candidatesStart=-1 shortly after setComposingText; ignore that echo.
            if (recentOwnEdit && candidatesStart == -1 && newSelStart == newSelEnd) return
            val movedOutside = newSelStart != newSelEnd ||
                (candidatesStart == -1) ||
                newSelStart < candidatesStart ||
                newSelEnd > candidatesEnd
            if (movedOutside) {
                currentInputConnection?.finishComposingText()
                if (::keyboardView.isInitialized) {
                    keyboardView.clearPendingStrokes()
                }
                isComposingWord = false
                lastComposingText = ""
                pendingAutoSpace = false
                lastCommittedWord = ""
                lastCommittedHasSpace = false
                recallTarget = null
                setCandidates(emptyList())
            }
        } else if (!recentOwnEdit && (newSelStart != oldSelStart || newSelEnd != oldSelEnd)) {
            if (candidatesStart != -1 &&
                (newSelStart < candidatesStart || newSelEnd > candidatesEnd || newSelStart != newSelEnd)
            ) {
                currentInputConnection?.finishComposingText()
            }
            pendingAutoSpace = false
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            if (newSelStart == newSelEnd && !isBlindRecording()) {
                val ic = currentInputConnection
                val target = if (ic != null) extractWordAroundCursor(ic) else null
                val saved = if (target != null) recentWordCandidates[target.word.lowercase()] else null
                if (target != null && saved != null && saved.size >= 2) {
                    val ordered = ArrayList<String>(8)
                    ordered.add(target.word)
                    for (cand in saved) {
                        val c = matchCasing(cand, target.word)
                        if (ordered.none { it.equals(c, ignoreCase = false) } && ordered.size < 8) {
                            ordered.add(c)
                        }
                    }
                    recallTarget = target
                    setCandidates(ordered)
                } else {
                    recallTarget = null
                    setCandidates(emptyList())
                }
            } else {
                recallTarget = null
                setCandidates(emptyList())
            }
        } else if (selectionChanged && currentCandidates.isEmpty()) {
            refreshCandidateBarUtilityState()
        }
        refreshMidWordDirectTap(currentInputConnection)
        refreshAutoShift(currentInputConnection)
    }

    override fun onCollectionStateChanged() {
        cachedExpansions = localStore.getExpansionsMap()
        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle != 0L) {
                    loadCalibrationLocked()
                }
            }
        }
        mainHandler.post {
            if (::recContainer.isInitialized) updateRecBadge()
            if (::keyboardView.isInitialized) {
                val delayMs = localStore.getAutoCommitDelayMs().toLong()
                keyboardView.autoCommitDelayMs = delayMs
                keyboardView.autoCommitEnabled = delayMs > 0L
                keyboardView.hapticsEnabled = localStore.isHapticsEnabled()
            }
            applyPanelHeights()
        }
    }

    private fun isRecordingAllowed(): Boolean {
        if (!localStore.isCollecting()) return false
        val pkg = currentInputEditorInfo?.packageName ?: return false
        if (pkg != applicationContext.packageName) return false
        if (isSensitiveField) return false
        if (::keyboardView.isInitialized && keyboardView.literalMode) return false
        return true
    }

    private fun updateRecBadge() {
        if (::recContainer.isInitialized) {
            recContainer.visibility = if (isRecordingAllowed()) View.VISIBLE else View.GONE
        }
    }

    private fun currentPssMb(): Double {
        val mi = Debug.MemoryInfo()
        Debug.getMemoryInfo(mi)
        return mi.totalPss / 1024.0
    }

    private fun isPasswordInputType(info: EditorInfo?): Boolean {
        if (info == null) return false
        val inputType = info.inputType
        val cls = inputType and InputType.TYPE_MASK_CLASS
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        if (cls == InputType.TYPE_CLASS_NUMBER) {
            return variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD
        }
        if (cls == InputType.TYPE_CLASS_TEXT) {
            return variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
                variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD ||
                variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
        }
        return false
    }

    private fun isUriInputType(info: EditorInfo?): Boolean {
        if (info == null) return false
        val inputType = info.inputType
        return (inputType and InputType.TYPE_MASK_CLASS) == InputType.TYPE_CLASS_TEXT &&
            (inputType and InputType.TYPE_MASK_VARIATION) == InputType.TYPE_TEXT_VARIATION_URI
    }

    private fun isEmailInputType(info: EditorInfo?): Boolean {
        if (info == null) return false
        val inputType = info.inputType
        if ((inputType and InputType.TYPE_MASK_CLASS) != InputType.TYPE_CLASS_TEXT) return false
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        return variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS ||
            variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS
    }

    private fun isLiteralInputType(info: EditorInfo?): Boolean {
        if (info == null) return false
        val inputType = info.inputType
        val cls = inputType and InputType.TYPE_MASK_CLASS
        if (cls == InputType.TYPE_CLASS_NUMBER ||
            cls == InputType.TYPE_CLASS_PHONE ||
            cls == InputType.TYPE_CLASS_DATETIME
        ) {
            return true
        }
        // Keep Chrome URL/Omnibox (TYPE_TEXT_VARIATION_URI) swipe-enabled; only passwords & emails stay literal.
        return isPasswordInputType(info) || isEmailInputType(info)
    }

    override fun onLayoutChanged(geometry: KeyGeometry) {
        val dm = resources.displayMetrics
        val dpr = if (dm.density > 0f) dm.density else 1f
        localStore.setKeyboardLayoutSnapshot(
            keys = geometry.allLetterAndActionKeys.map { it.rectDp },
            screenW = dm.widthPixels / dpr,
            screenH = dm.heightPixels / dpr,
            dpr = dpr
        )

        val letters = geometry.letterKeys
        val ids = ByteArray(letters.size)
        val xs = FloatArray(letters.size)
        val ys = FloatArray(letters.size)
        val ws = FloatArray(letters.size)
        val hs = FloatArray(letters.size)
        for (i in letters.indices) {
            val k = letters[i]
            ids[i] = k.id.toByte()
            xs[i] = k.rectDp.x
            ys[i] = k.rectDp.y
            ws[i] = k.rectDp.w
            hs[i] = k.rectDp.h
        }

        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle == 0L) nativeHandle = KeymonkNative.nativeCreate()
                if (nativeHandle != 0L) KeymonkNative.nativeSetLayout(nativeHandle, ids, xs, ys, ws, hs)
            }
        }
    }

    override fun onRawTouchBatch(events: List<TouchEventRecord>) {
        if (isRecordingAllowed()) localStore.appendEvents(events)
    }

    private fun extractContext(ic: android.view.inputmethod.InputConnection?): Pair<String?, String?> {
        if (ic == null) return Pair(null, null)
        var raw = ic.getTextBeforeCursor(80, 0)?.toString() ?: return Pair(null, null)
        if (raw.isEmpty()) return Pair(null, null)
        // Strip the active composing word so KenLM never scores a word conditioned on itself.
        if (isComposingWord && lastComposingText.isNotEmpty() && raw.endsWith(lastComposingText)) {
            raw = raw.substring(0, raw.length - lastComposingText.length)
        }
        if (raw.isEmpty()) return Pair(null, null)
        var cut = -1
        for (i in raw.lastIndex downTo 0) {
            val ch = raw[i]
            if (ch == '.' || ch == '?' || ch == '!' || ch == '\n' || ch == ';') {
                cut = i
                break
            }
        }
        val segment = if (cut >= 0) raw.substring(cut + 1) else raw
        val tokens = segment.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
            .map { it.trim(',', '"', '(', ')', ':') }
            .filter { it.isNotEmpty() }
        val prev1 = tokens.lastOrNull()
        val prev2 = if (tokens.size >= 2) tokens[tokens.size - 2] else null
        return Pair(prev1, prev2)
    }

    private fun decodeCandidates(
        points: List<DecodePoint>,
        shiftState: ShiftState,
        prev1: String? = null,
        prev2: String? = null
    ): List<String> {
        if (points.isEmpty()) return emptyList()
        val n = points.size
        val tMs = DoubleArray(n)
        val xs = FloatArray(n)
        val ys = FloatArray(n)
        val sizes = FloatArray(n)
        val pids = IntArray(n)
        val types = IntArray(n)
        for (i in 0 until n) {
            val p = points[i]
            tMs[i] = p.tMs
            xs[i] = p.xDp
            ys[i] = p.yDp
            sizes[i] = p.size
            pids[i] = p.pointerId
            types[i] = p.type
        }

        val json = synchronized(nativeLock) {
            if (nativeHandle == 0L) {
                "[]"
            } else {
                val soft = KeymonkNative.nativeDecodeSoftWithContext(
                    nativeHandle, tMs, xs, ys, sizes, pids, types, prev1, prev2, 8
                )
                if (soft != "[]" && soft.isNotEmpty()) soft
                else KeymonkNative.nativeDecodeBaselineA(nativeHandle, tMs, xs, ys, sizes, pids, types, 8)
            }
        }

        val out = ArrayList<String>(8)
        try {
            val arr = JSONArray(json)
            for (i in 0 until arr.length()) {
                var txt = arr.getJSONObject(i).optString("text", "")
                if (txt.isNotEmpty()) {
                    txt = applyCase(txt, shiftState)
                    out.add(txt)
                }
            }
        } catch (_: Exception) {
        }
        return out
    }

    private fun applyCase(word: String, shiftState: ShiftState): String = when (shiftState) {
        ShiftState.CAPS_LOCK -> word.uppercase()
        ShiftState.ONE_SHOT -> if (word.isNotEmpty()) word.replaceFirstChar { it.uppercaseChar() } else word
        ShiftState.OFF -> word
    }

    private fun refreshAutoShift(ic: android.view.inputmethod.InputConnection?) {
        if (!::keyboardView.isInitialized) return
        if (!localStore.isAutoCapEnabled()) return
        if (keyboardView.shiftState == ShiftState.CAPS_LOCK) return
        if (keyboardView.literalMode || isUriField || isSensitiveField) return
        if (isComposingWord || keyboardView.hasPendingStrokes() || pendingAutoSpace) return
        if (keyboardView.layoutMode != KeyboardLayoutMode.LETTERS) return
        val info = currentInputEditorInfo ?: return
        if (ic == null) return
        val caps = try {
            ic.getCursorCapsMode(info.inputType)
        } catch (_: Exception) {
            0
        }
        val next = when {
            (caps and TextUtils.CAP_MODE_CHARACTERS) != 0 -> ShiftState.CAPS_LOCK
            caps != 0 -> ShiftState.ONE_SHOT
            else -> ShiftState.OFF
        }
        if (keyboardView.shiftState != next) {
            keyboardView.shiftState = next
        }
    }

    private fun mergeLiteralFirst(literal: String, decoded: List<String>): List<String> {
        if (literal.isEmpty()) return decoded.take(8)
        val out = ArrayList<String>(8)
        out.add(literal)
        for (d in decoded) {
            if (d != literal && out.size < 8) out.add(d)
        }
        return out
    }

    private fun flushAutoSpaceIfNeeded(ic: android.view.inputmethod.InputConnection) {
        if (pendingAutoSpace) {
            val before = ic.getTextBeforeCursor(1, 0)?.toString()
            if (!before.isNullOrEmpty()) {
                val ch = before.last()
                val suppress = ch.isWhitespace() || ch == '\n' || ch == '/' || ch == '@' || ch == '(' || ch == '[' ||
                    (isUriField && (ch == '.' || ch == ':' || ch == '-' || ch == '_' || ch == '?' || ch == '&' || ch == '='))
                if (!suppress) {
                    ic.commitText(" ", 1)
                }
            }
            pendingAutoSpace = false
        }
    }

    private fun isBlindRecording(): Boolean =
        isRecordingAllowed() && localStore.isBlindCollectMode()

    override fun onLivePreview(points: List<DecodePoint>, hasAnySwipe: Boolean, literalTaps: String) {
        val ic = currentInputConnection ?: return
        recallTarget = null
        val willAutoCommit = hasAnySwipe && keyboardView.autoCommitEnabled && keyboardView.autoCommitDelayMs > 0L

        if (isBlindRecording()) {
            if (!isComposingWord) {
                flushAutoSpaceIfNeeded(ic)
            }
            if (!willAutoCommit) {
                ic.setComposingText("…", 1)
                isComposingWord = true
                lastComposingText = "…"
                lastEditUptimeMs = SystemClock.uptimeMillis()
            }
            setCandidates(listOf("Practice"))
            return
        }
        val curShift = keyboardView.shiftState

        if (!isComposingWord) {
            flushAutoSpaceIfNeeded(ic)
        }

        val (prev1, prev2) = extractContext(ic)
        val decoded = decodeCandidates(points, shiftState = curShift, prev1 = prev1, prev2 = prev2)
        val lit = applyCase(literalTaps, curShift)
        val displayCands = if (!hasAnySwipe) mergeLiteralFirst(lit, decoded) else decoded.take(8)
        val composing = if (!hasAnySwipe && lit.isNotEmpty()) lit else (displayCands.firstOrNull() ?: lit)

        // Never call setComposingText on auto-committing swipe words: avoids React Native
        // composing-span races that eat/replace previous words and break Backspace.
        if (!willAutoCommit && composing.isNotEmpty()) {
            ic.setComposingText(composing, 1)
            isComposingWord = true
            lastComposingText = composing
            lastEditUptimeMs = SystemClock.uptimeMillis()
        }
        setCandidates(displayCands)
    }

    override fun onWordCommit(
        points: List<DecodePoint>,
        hasAnySwipe: Boolean,
        literalTaps: String,
        appendSpace: Boolean,
        isAutoCommit: Boolean
    ) {
        val ic = currentInputConnection
        recallTarget = null
        if (isBlindRecording()) {
            if (ic != null) {
                ic.commitText("• ", 1)
                lastEditUptimeMs = SystemClock.uptimeMillis()
            }
            isComposingWord = false
            lastComposingText = ""
            pendingAutoSpace = false
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            setCandidates(listOf("Practice"))
            return
        }
        val shiftSnapshot = keyboardView.shiftState
        if (shiftSnapshot == ShiftState.ONE_SHOT) {
            keyboardView.shiftState = ShiftState.OFF
        }

        if (ic != null && !isComposingWord) {
            ic.finishComposingText()
            flushAutoSpaceIfNeeded(ic)
        }

        val (prev1, prev2) = extractContext(ic)
        val decoded = decodeCandidates(points, shiftState = shiftSnapshot, prev1 = prev1, prev2 = prev2)
        val lit = applyCase(literalTaps, shiftSnapshot)
        val baseCands = if (!hasAnySwipe) mergeLiteralFirst(lit, decoded) else decoded.take(8)
        var rawChosen = if (!hasAnySwipe && lit.isNotEmpty()) lit else (baseCands.firstOrNull() ?: lit)
        if (!hasAnySwipe && !keyboardView.literalMode && activeLanguage == "en" && rawChosen == "i") {
            rawChosen = "I"
        }
        val expanded = cachedExpansions[rawChosen.lowercase()]
        val chosen = expanded ?: rawChosen
        val displayCands = if (expanded != null) {
            (listOf(expanded, rawChosen) + baseCands.filter { it != expanded && it != rawChosen }).take(8)
        } else {
            baseCands
        }

        if (ic != null) {
            if (chosen.isNotEmpty()) {
                val textToCommit = if (appendSpace) "$chosen " else chosen
                ic.commitText(textToCommit, 1)
                lastEditUptimeMs = SystemClock.uptimeMillis()
                lastCommittedWord = chosen
                lastCommittedHasSpace = appendSpace
                pendingAutoSpace = isAutoCommit && !appendSpace
                lastSpaceTapUptimeMs = if (appendSpace && !isAutoCommit) lastEditUptimeMs else 0L
                rememberWordCandidates(chosen, displayCands)
                setCandidates(displayCands)
                if (!keyboardView.literalMode && !isSensitiveField && expanded == null) {
                    recordPersonalWordAsync(rawChosen, prev1)
                }
            } else {
                ic.finishComposingText()
                if (appendSpace) ic.commitText(" ", 1)
                lastEditUptimeMs = SystemClock.uptimeMillis()
                lastCommittedWord = ""
                lastCommittedHasSpace = false
                pendingAutoSpace = false
                lastSpaceTapUptimeMs = 0L
                setCandidates(emptyList())
            }
        }
        isComposingWord = false
        lastComposingText = ""
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    /** Drops the in-memory learned words if the user deleted them in the app. Call under nativeLock. */
    private fun syncLearnedWordsLocked() {
        val epoch = localStore.learnedWordsEpoch
        if (epoch != seenLearnedWordsEpoch) {
            seenLearnedWordsEpoch = epoch
            if (nativeHandle != 0L) KeymonkNative.nativeClearPersonalLm(nativeHandle)
        }
    }

    private fun savePersonalLmLocked(path: String) {
        val before = seenLearnedWordsEpoch
        syncLearnedWordsLocked()
        // Nothing to write if the user just deleted everything.
        if (before != seenLearnedWordsEpoch) return
        KeymonkNative.nativeSavePersonalLm(nativeHandle, path)
    }

    private fun recordPersonalWordAsync(word: String, prev1: String?) {
        if (!localStore.isLearnWordsEnabled()) return
        personalCommitsSinceSave++
        val shouldSave = personalCommitsSinceSave >= 5
        if (shouldSave) personalCommitsSinceSave = 0
        val langSnapshot = activeLanguage
        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle != 0L) {
                    KeymonkNative.nativeRecordUserWord(nativeHandle, word, prev1)
                    if (shouldSave) {
                        savePersonalLmLocked(localStore.getPersonalLmPath(langSnapshot))
                    }
                }
            }
        }
    }

    override fun onLiteralChar(text: String) {
        val ic = currentInputConnection ?: return
        clearInlineAutofill()
        recallTarget = null
        val now = SystemClock.uptimeMillis()
        if (text == " ") {
            pendingAutoSpace = false
            if (!keyboardView.literalMode &&
                !isUriField &&
                localStore.isDoubleSpacePeriodEnabled() &&
                (now - lastSpaceTapUptimeMs) in 1L..380L
            ) {
                val before = ic.getTextBeforeCursor(2, 0)?.toString()
                if (before != null && before.length == 2 && before[1] == ' ' && before[0].isLetterOrDigit()) {
                    ic.deleteSurroundingText(1, 0)
                    ic.commitText(". ", 1)
                    lastEditUptimeMs = now
                    lastSpaceTapUptimeMs = 0L
                    isComposingWord = false
                    lastComposingText = ""
                    lastCommittedWord = ""
                    lastCommittedHasSpace = false
                    setCandidates(emptyList())
                    refreshMidWordDirectTap(ic)
                    refreshAutoShift(ic)
                    return
                }
            }
            lastSpaceTapUptimeMs = now
        } else {
            lastSpaceTapUptimeMs = 0L
        }
        if (!isComposingWord) {
            ic.finishComposingText()
        }
        ic.commitText(text, 1)
        lastEditUptimeMs = now
        isComposingWord = false
        lastComposingText = ""
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    override fun onDirectTapChar(text: String) {
        val ic = currentInputConnection ?: return
        clearInlineAutofill()
        recallTarget = null
        pendingAutoSpace = false
        lastSpaceTapUptimeMs = 0L
        if (isComposingWord) {
            ic.finishComposingText()
            isComposingWord = false
            lastComposingText = ""
        }
        ic.commitText(text, 1)
        lastEditUptimeMs = SystemClock.uptimeMillis()
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    private fun refreshMidWordDirectTap(ic: android.view.inputmethod.InputConnection?) {
        if (!::keyboardView.isInitialized) return
        if (ic == null || keyboardView.literalMode || isComposingWord || keyboardView.hasPendingStrokes() || pendingAutoSpace) {
            keyboardView.midWordDirectTap = false
            return
        }
        val before = ic.getTextBeforeCursor(1, 0)?.toString()
        val after = ic.getTextAfterCursor(1, 0)?.toString()
        val beforeIsWord = !before.isNullOrEmpty() && isWordChar(before.last())
        val afterIsWord = !after.isNullOrEmpty() && isWordChar(after.first())
        keyboardView.midWordDirectTap = beforeIsWord || afterIsWord
    }

    override fun onBackspaceTap(hadPendingStrokes: Boolean) {
        val ic = currentInputConnection ?: return
        recallTarget = null
        pendingAutoSpace = false
        if (hadPendingStrokes) {
            if (keyboardView.hasPendingStrokes()) {
                val (pts, hasSwipe, lit) = keyboardView.getPendingPreviewState()
                onLivePreview(pts, hasSwipe, lit)
            } else {
                val prevComp = lastComposingText
                ic.setComposingText("", 1)
                ic.finishComposingText()
                // React Native safety fallback: if RN dropped the composing span, delete the lingering text explicitly.
                if (prevComp.isNotEmpty()) {
                    val tail = ic.getTextBeforeCursor(prevComp.length, 0)?.toString()
                    if (tail == prevComp) {
                        ic.deleteSurroundingText(prevComp.length, 0)
                    }
                }
                isComposingWord = false
                lastComposingText = ""
                lastEditUptimeMs = SystemClock.uptimeMillis()
                setCandidates(emptyList())
                refreshMidWordDirectTap(ic)
            }
            return
        }
        if (isComposingWord) {
            ic.finishComposingText()
            isComposingWord = false
            lastComposingText = ""
        }
        val selected = ic.getSelectedText(0)
        if (!selected.isNullOrEmpty()) {
            ic.commitText("", 1)
            lastEditUptimeMs = SystemClock.uptimeMillis()
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            setCandidates(emptyList())
            refreshMidWordDirectTap(ic)
            return
        }
        val before = ic.getTextBeforeCursor(2, 0)?.toString()
        if (!before.isNullOrEmpty()) {
            val delLen = if (before.length >= 2 && Character.isLowSurrogate(before.last()) && Character.isHighSurrogate(before[before.length - 2])) 2 else 1
            ic.deleteSurroundingText(delLen, 0)
        } else {
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_DEL))
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_DEL))
        }
        lastEditUptimeMs = SystemClock.uptimeMillis()
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    override fun onBackspaceWordSwipe() {
        val ic = currentInputConnection ?: return
        recallTarget = null
        pendingAutoSpace = false
        isComposingWord = false
        lastComposingText = ""
        ic.finishComposingText()
        val before = ic.getTextBeforeCursor(64, 0)?.toString() ?: return
        if (before.isEmpty()) return
        var idx = before.length
        while (idx > 0 && before[idx - 1] == ' ') idx--
        while (idx > 0 && before[idx - 1] != ' ' && before[idx - 1] != '\n') idx--
        val deleteCount = before.length - idx
        if (deleteCount > 0) ic.deleteSurroundingText(deleteCount, 0)
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    override fun onPeriodTap() {
        insertPunctuationWithSmartSpace(".")
    }

    override fun onPunctuationSelected(symbol: String) {
        insertPunctuationWithSmartSpace(symbol)
    }

    private fun insertPunctuationWithSmartSpace(symbol: String) {
        val ic = currentInputConnection ?: return
        recallTarget = null
        pendingAutoSpace = false
        isComposingWord = false
        lastComposingText = ""

        val urlNoSpace = isUriField && symbol in setOf(".", ":", "/", "?", "-", "_", "@")
        val trailingSpace = !urlNoSpace && symbol in setOf(".", ",", "?", "!", ":", ";")
        val stripSpaceBefore = if (urlNoSpace) (symbol == ".") else symbol in setOf(".", ",", "?", "!", ":", ";")

        if (stripSpaceBefore && lastCommittedHasSpace && lastCommittedWord.isNotEmpty()) {
            val expected = "$lastCommittedWord "
            val before = ic.getTextBeforeCursor(expected.length, 0)?.toString()
            if (before == expected) {
                ic.deleteSurroundingText(1, 0)
                lastCommittedHasSpace = false
            }
        }
        ic.commitText(if (trailingSpace) "$symbol " else symbol, 1)
        lastEditUptimeMs = SystemClock.uptimeMillis()
        lastSpaceTapUptimeMs = 0L
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    override fun onReturnTap() {
        val ic = currentInputConnection ?: return
        clearInlineAutofill()
        recallTarget = null
        pendingAutoSpace = false
        lastSpaceTapUptimeMs = 0L
        isComposingWord = false
        lastComposingText = ""
        ic.finishComposingText()
        val info = currentInputEditorInfo
        val action = info?.imeOptions?.and(EditorInfo.IME_MASK_ACTION) ?: EditorInfo.IME_ACTION_NONE
        val noEnterAction = info != null && (info.imeOptions and EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0
        val multiLine = info != null && (info.inputType and InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0
        if (!multiLine && !noEnterAction && action != EditorInfo.IME_ACTION_NONE && action != EditorInfo.IME_ACTION_UNSPECIFIED) {
            ic.performEditorAction(action)
        } else {
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ENTER))
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_ENTER))
        }
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
        refreshAutoShift(ic)
    }

    override fun onShiftStateChanged(state: ShiftState) {
        // Re-render live preview casing if composing.
        if (keyboardView.hasPendingStrokes()) {
            val (pts, hasSwipe, lit) = keyboardView.getPendingPreviewState()
            onLivePreview(pts, hasSwipe, lit)
        }
    }

    override fun onCursorMove(delta: Int) {
        if (delta == 0) return
        val ic = currentInputConnection ?: return
        clearInlineAutofill()
        pendingAutoSpace = false
        recallTarget = null
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        lastSpaceTapUptimeMs = 0L
        val keyCode = if (delta < 0) KeyEvent.KEYCODE_DPAD_LEFT else KeyEvent.KEYCODE_DPAD_RIGHT
        val steps = abs(delta).coerceAtMost(12)
        for (i in 0 until steps) {
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, keyCode))
            ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_UP, keyCode))
        }
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
    }

    override fun onShowInputMethodPicker() {
        try {
            (getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager)?.showInputMethodPicker()
        } catch (_: Exception) {
        }
    }

    override fun onEmojiToggleTap() {
        if (!::emojiPickerView.isInitialized) return
        showEmojiPicker(emojiPickerView.visibility != View.VISIBLE)
    }

    private fun showEmojiPicker(show: Boolean) {
        if (!::emojiPickerView.isInitialized || !::keyboardView.isInitialized) return
        if (show) {
            if (::clipboardPanelView.isInitialized) {
                clipboardPanelView.visibility = View.GONE
            }
            emojiPickerView.setRecents(localStore.getRecentEmojis())
            keyboardView.visibility = View.GONE
            emojiPickerView.visibility = View.VISIBLE
        } else {
            emojiPickerView.visibility = View.GONE
            if (!::clipboardPanelView.isInitialized || clipboardPanelView.visibility != View.VISIBLE) {
                keyboardView.visibility = View.VISIBLE
            }
        }
    }

    private fun showClipboardPanel(show: Boolean) {
        if (!::clipboardPanelView.isInitialized || !::keyboardView.isInitialized) return
        if (show) {
            if (::emojiPickerView.isInitialized) {
                emojiPickerView.visibility = View.GONE
            }
            capturePrimaryClip(markFresh = false)
            clipboardPanelView.setClips(currentDisplayClips())
            keyboardView.visibility = View.GONE
            clipboardPanelView.visibility = View.VISIBLE
        } else {
            clipboardPanelView.visibility = View.GONE
            if (!::emojiPickerView.isInitialized || emojiPickerView.visibility != View.VISIBLE) {
                keyboardView.visibility = View.VISIBLE
            }
        }
    }

    private fun currentDisplayClips(): List<ClipEntry> =
        clipHistory.sortedWith(compareByDescending<ClipEntry> { it.pinned }.thenByDescending { it.timestampMs })

    private fun capturePrimaryClip(markFresh: Boolean) {
        if (!::clipboardManager.isInitialized) return
        try {
            val clip = clipboardManager.primaryClip ?: return
            if (clip.itemCount <= 0) return
            val rawText = clip.getItemAt(0)?.coerceToText(this)?.toString() ?: return
            if (rawText.isBlank()) return
            val text = if (rawText.length > 4000) rawText.substring(0, 4000) else rawText
            val extras = clip.description?.extras
            val isSensitive = isIncognitoField || (extras != null && (
                (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                    extras.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false)) ||
                    extras.getBoolean("android.content.extra.IS_SENSITIVE", false)
                ))
            val clipTs = clip.description?.timestamp ?: 0L
            val sig = "$clipTs:${text.hashCode()}:${text.length}:$isSensitive"
            if (sig == lastCapturedClipSig) return
            lastCapturedClipSig = sig

            val now = System.currentTimeMillis()
            val entry = ClipEntry(nextClipId++, text, now, isSensitive, pinned = false)
            if (!isSensitive) {
                val existingPinned = clipHistory.any { it.pinned && it.text == text }
                if (!existingPinned) {
                    clipHistory.removeAll { !it.pinned && it.text == text }
                    clipHistory.add(0, entry)
                    val unpinned = clipHistory.filter { !it.pinned }
                    if (unpinned.size > 15) {
                        val dropIds = unpinned.drop(15).map { it.id }.toSet()
                        clipHistory.removeAll { it.id in dropIds }
                    }
                }
            }
            val ttlMs = if (isSensitive) 60_000L else 180_000L
            if (markFresh || (clipTs > 0L && (now - clipTs) in 0..ttlMs)) {
                latestSuggestionClip = entry
            }
            if (::clipboardPanelView.isInitialized && clipboardPanelView.visibility == View.VISIBLE) {
                clipboardPanelView.setClips(currentDisplayClips())
            }
            if (currentCandidates.isEmpty()) {
                refreshCandidateBarUtilityState()
            }
        } catch (_: SecurityException) {
        } catch (_: Exception) {
        }
    }

    private fun refreshCandidateBarUtilityState() {
        if (!::candidateContainer.isInitialized) return
        if (forgotBannerActive) return
        if (currentCandidates.isNotEmpty() || isComposingWord || isBlindRecording()) return
        if (::keyboardView.isInitialized && keyboardView.hasPendingStrokes()) return

        candidateContainer.removeAllViews()
        val dpr = resources.displayMetrics.density
        fun dp(v: Float): Int = (v * dpr).toInt()

        if (hasActiveSelection) {
            val pills = listOf(
                "Cut" to { performCut() },
                "Copy" to { performCopy() },
                "Paste" to { performPastePrimary() },
                "All" to { performSelectAll() }
            )
            for ((label, action) in pills) {
                val tv = TextView(this).apply {
                    text = label
                    gravity = Gravity.CENTER
                    setTextColor(if (label == "Copy") Color.parseColor("#E0F2FE") else Color.parseColor("#F8FAFC"))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
                    typeface = Typeface.DEFAULT_BOLD
                    setPadding(dp(12f), dp(5f), dp(12f), dp(5f))
                    background = GradientDrawable().apply {
                        cornerRadius = 6f * dpr
                        setColor(if (label == "Copy") Color.parseColor("#0C4A6E") else Color.parseColor("#334155"))
                    }
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.WRAP_CONTENT,
                        LinearLayout.LayoutParams.MATCH_PARENT
                    ).apply {
                        marginEnd = dp(4f)
                    }
                    setOnClickListener { action() }
                }
                candidateContainer.addView(tv)
            }
            return
        }

        val clip = latestSuggestionClip ?: return
        val ttlMs = if (clip.isSensitive) 60_000L else 180_000L
        if (System.currentTimeMillis() - clip.timestampMs > ttlMs) {
            latestSuggestionClip = null
            return
        }

        val singleLine = if (clip.isSensitive) {
            "••••••"
        } else {
            val clean = clip.text.replace(Regex("\\s+"), " ").trim()
            if (clean.length > 22) clean.substring(0, 22) + "…" else clean
        }
        val pastePill = TextView(this).apply {
            text = "📋 $singleLine"
            gravity = Gravity.CENTER_VERTICAL
            setTextColor(Color.parseColor("#E0F2FE"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            typeface = Typeface.DEFAULT_BOLD
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            setPadding(dp(10f), dp(4f), dp(10f), dp(4f))
            background = GradientDrawable().apply {
                cornerRadius = 6f * dpr
                setColor(Color.parseColor("#0C4A6E"))
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            ).apply {
                marginEnd = dp(4f)
            }
            setOnClickListener {
                pasteTextDirectly(clip.text)
                latestSuggestionClip = null
                refreshCandidateBarUtilityState()
            }
        }
        val dismissBtn = TextView(this).apply {
            text = "✕"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#94A3B8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(dp(8f), dp(4f), dp(8f), dp(4f))
            background = GradientDrawable().apply {
                cornerRadius = 6f * dpr
                setColor(Color.parseColor("#334155"))
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.MATCH_PARENT
            )
            setOnClickListener {
                latestSuggestionClip = null
                refreshCandidateBarUtilityState()
            }
        }
        candidateContainer.addView(pastePill)
        candidateContainer.addView(dismissBtn)
    }

    private fun performCopy() {
        val ic = currentInputConnection ?: return
        val ok = ic.performContextMenuAction(android.R.id.copy)
        if (!ok && ::clipboardManager.isInitialized) {
            val sel = ic.getSelectedText(0)?.toString()
            if (!sel.isNullOrEmpty()) {
                try {
                    clipboardManager.setPrimaryClip(ClipData.newPlainText("Copied", sel))
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun performCut() {
        val ic = currentInputConnection ?: return
        val ok = ic.performContextMenuAction(android.R.id.cut)
        if (!ok && ::clipboardManager.isInitialized) {
            val sel = ic.getSelectedText(0)?.toString()
            if (!sel.isNullOrEmpty()) {
                try {
                    clipboardManager.setPrimaryClip(ClipData.newPlainText("Copied", sel))
                    ic.commitText("", 1)
                    lastEditUptimeMs = SystemClock.uptimeMillis()
                    refreshMidWordDirectTap(ic)
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun performPastePrimary() {
        val ic = currentInputConnection ?: return
        if (ic.performContextMenuAction(android.R.id.paste)) {
            lastEditUptimeMs = SystemClock.uptimeMillis()
            latestSuggestionClip = null
            refreshMidWordDirectTap(ic)
            return
        }
        if (::clipboardManager.isInitialized) {
            try {
                val text = clipboardManager.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()
                if (!text.isNullOrEmpty()) {
                    pasteTextDirectly(text)
                    latestSuggestionClip = null
                }
            } catch (_: Exception) {
            }
        }
    }

    private fun performSelectAll() {
        currentInputConnection?.performContextMenuAction(android.R.id.selectAll)
    }

    private fun performUndo() {
        val ic = currentInputConnection ?: return
        ic.performContextMenuAction(android.R.id.undo)
        lastEditUptimeMs = SystemClock.uptimeMillis()
        refreshMidWordDirectTap(ic)
    }

    private fun pasteTextDirectly(text: String) {
        val ic = currentInputConnection ?: return
        recallTarget = null
        pendingAutoSpace = false
        if (isComposingWord) {
            ic.finishComposingText()
            isComposingWord = false
            lastComposingText = ""
        }
        ic.commitText(text, 1)
        lastEditUptimeMs = SystemClock.uptimeMillis()
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates(emptyList())
        refreshMidWordDirectTap(ic)
    }

    private fun rememberWordCandidates(chosen: String, cands: List<String>) {
        val key = chosen.trim().lowercase()
        if (key.isEmpty()) return
        val dedup = ArrayList<String>(8)
        dedup.add(chosen)
        for (c in cands) {
            val clean = c.trim()
            if (clean.isNotEmpty() && dedup.none { it.equals(clean, ignoreCase = false) } && dedup.size < 8) {
                dedup.add(clean)
            }
        }
        recentWordCandidates[key] = dedup
        while (recentWordCandidates.size > 64) {
            val it = recentWordCandidates.entries.iterator()
            if (!it.hasNext()) break
            it.next()
            it.remove()
        }
    }

    private fun isWordChar(ch: Char): Boolean = ch.isLetter() || ch == '\'' || ch == '’'

    private fun extractWordAroundCursor(ic: android.view.inputmethod.InputConnection): RecallTarget? {
        val before = ic.getTextBeforeCursor(40, 0)?.toString() ?: ""
        val after = ic.getTextAfterCursor(40, 0)?.toString() ?: ""
        var bLen = 0
        while (bLen < before.length && isWordChar(before[before.length - 1 - bLen])) {
            bLen++
        }
        var aLen = 0
        while (aLen < after.length && isWordChar(after[aLen])) {
            aLen++
        }
        if (bLen + aLen == 0) return null
        val rawWord = before.substring(before.length - bLen) + after.substring(0, aLen)
        // Trim leading/trailing stray apostrophes cleanly.
        var lead = 0
        while (lead < rawWord.length && (rawWord[lead] == '\'' || rawWord[lead] == '’')) lead++
        var trail = 0
        while (trail < rawWord.length - lead && (rawWord[rawWord.length - 1 - trail] == '\'' || rawWord[rawWord.length - 1 - trail] == '’')) trail++
        val adjBefore = (bLen - lead).coerceAtLeast(0)
        val adjAfter = (aLen - trail).coerceAtLeast(0)
        val word = rawWord.substring(lead, rawWord.length - trail)
        if (word.isEmpty() || adjBefore + adjAfter == 0) return null
        return RecallTarget(word, adjBefore, adjAfter)
    }

    private fun matchCasing(candidate: String, template: String): String {
        if (template.isNotEmpty() && template[0].isUpperCase() &&
            candidate.isNotEmpty() && candidate[0].isLowerCase() &&
            candidate.lowercase() != "i"
        ) {
            return candidate.replaceFirstChar { it.uppercaseChar() }
        }
        return candidate
    }

    private fun setCandidates(cands: List<String>) {
        val filtered = cands.filter { it.isNotEmpty() }.take(8)
        currentCandidates = filtered
        if (!::candidateContainer.isInitialized) return
        candidateContainer.removeAllViews()
        val dpr = resources.displayMetrics.density
        fun dp(v: Float): Int = (v * dpr).toInt()
        val chipMinW = if (filtered.size <= 3) dp(76f) else dp(72f)
        for (i in filtered.indices) {
            val tv = TextView(this).apply {
                text = filtered[i]
                gravity = Gravity.CENTER
                setTextColor(if (i == 0) Color.parseColor("#E0F2FE") else Color.parseColor("#F8FAFC"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                typeface = if (i == 0) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
                minimumWidth = chipMinW
                setPadding(dp(11f), dp(5f), dp(11f), dp(5f))
                background = GradientDrawable().apply {
                    cornerRadius = 6f * dpr
                    setColor(if (i == 0) Color.parseColor("#0C4A6E") else Color.parseColor("#334155"))
                }
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.MATCH_PARENT
                ).apply {
                    marginEnd = dp(4f)
                }
                setOnClickListener { onCandidateClicked(i) }
                setOnLongClickListener {
                    onCandidateLongClicked(filtered[i])
                    true
                }
            }
            candidateContainer.addView(tv)
        }
        if (filtered.isNotEmpty()) {
            clearInlineAutofill()
            mainHandler.removeCallbacks(clearForgotBannerRunnable)
            forgotBannerActive = false
        }
        if (::candidateScrollView.isInitialized) {
            candidateScrollView.scrollTo(0, 0)
        }
        if (filtered.isEmpty()) {
            refreshCandidateBarUtilityState()
        }
    }

    private fun onCandidateLongClicked(word: String) {
        if (isBlindRecording() || word.isEmpty()) return
        if (::keyboardView.isInitialized && keyboardView.hapticsEnabled) {
            keyboardView.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        }
        val langSnapshot = activeLanguage
        worker.execute {
            synchronized(nativeLock) {
                if (nativeHandle != 0L) {
                    val removed = KeymonkNative.nativeForgetUserWord(nativeHandle, word)
                    if (removed != 0) {
                        savePersonalLmLocked(localStore.getPersonalLmPath(langSnapshot))
                    }
                }
            }
        }
        recentWordCandidates.remove(word.lowercase())
        val remaining = currentCandidates.filter { !it.equals(word, ignoreCase = true) }
        if (remaining.isNotEmpty()) {
            setCandidates(remaining)
        } else {
            currentCandidates = emptyList()
            if (::candidateContainer.isInitialized) {
                candidateContainer.removeAllViews()
                val dpr = resources.displayMetrics.density
                val badge = TextView(this).apply {
                    text = "Forgot \"$word\""
                    gravity = Gravity.CENTER_VERTICAL
                    setTextColor(Color.parseColor("#FCA5A5"))
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
                    typeface = Typeface.DEFAULT_BOLD
                    setPadding((10f * dpr).toInt(), (4f * dpr).toInt(), (10f * dpr).toInt(), (4f * dpr).toInt())
                    background = GradientDrawable().apply {
                        cornerRadius = 6f * dpr
                        setColor(Color.parseColor("#450A0A"))
                    }
                }
                candidateContainer.addView(badge)
                forgotBannerActive = true
                mainHandler.removeCallbacks(clearForgotBannerRunnable)
                mainHandler.postDelayed(clearForgotBannerRunnable, 1500L)
            }
        }
    }

    private fun onCandidateClicked(index: Int) {
        if (isBlindRecording() || (::keyboardView.isInitialized && keyboardView.hasActivePointers())) return
        val chosen = currentCandidates.getOrNull(index) ?: return
        val ic = currentInputConnection ?: return
        keyboardView.cancelTimers()

        val rt = recallTarget
        if (rt != null && !isComposingWord && !keyboardView.hasPendingStrokes()) {
            val before = ic.getTextBeforeCursor(rt.beforeLen, 0)?.toString() ?: ""
            val after = ic.getTextAfterCursor(rt.afterLen, 0)?.toString() ?: ""
            if (before + after == rt.word) {
                ic.finishComposingText()
                ic.deleteSurroundingText(rt.beforeLen, rt.afterLen)
                ic.commitText(chosen, 1)
                lastEditUptimeMs = SystemClock.uptimeMillis()
                val reordered = (listOf(chosen) + currentCandidates.filter { it != chosen }).take(8)
                rememberWordCandidates(chosen, reordered)
                recallTarget = RecallTarget(chosen, chosen.length, 0)
                setCandidates(reordered)
                if (!keyboardView.literalMode && !isSensitiveField) {
                    recordPersonalWordAsync(chosen, extractContext(ic).first)
                }
                return
            } else {
                recallTarget = null
            }
        }

        if (isComposingWord || keyboardView.hasPendingStrokes()) {
            keyboardView.clearPendingStrokes()
            if (keyboardView.shifted) keyboardView.shifted = false
            ic.commitText("$chosen ", 1)
            lastEditUptimeMs = SystemClock.uptimeMillis()
            isComposingWord = false
            lastComposingText = ""
            lastCommittedWord = chosen
            lastCommittedHasSpace = true
            pendingAutoSpace = false
            rememberWordCandidates(chosen, currentCandidates)
            return
        }

        if (lastCommittedWord.isEmpty()) return
        val expected = if (lastCommittedHasSpace) "$lastCommittedWord " else lastCommittedWord
        val before = ic.getTextBeforeCursor(expected.length, 0)?.toString()
        if (before == expected) {
            ic.deleteSurroundingText(expected.length, 0)
            val replacement = if (lastCommittedHasSpace) "$chosen " else chosen
            ic.commitText(replacement, 1)
            lastEditUptimeMs = SystemClock.uptimeMillis()
            lastCommittedWord = chosen
            rememberWordCandidates(chosen, currentCandidates)
        }
    }
}
