package com.funkhouserw.dyadkeyboard.ime

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.AttributeSet
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import com.funkhouserw.dyadkeyboard.core.KeymonkNative
import com.funkhouserw.dyadkeyboard.store.TouchEventRecord
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

enum class ShiftState {
    OFF,
    ONE_SHOT,
    CAPS_LOCK
}

data class DecodePoint(
    val tMs: Double,
    val xDp: Float,
    val yDp: Float,
    val size: Float,
    val pointerId: Int,
    val type: Int
)

class KeyboardCanvasView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : View(context, attrs) {

    interface Callbacks {
        fun onLayoutChanged(geometry: KeyGeometry)
        fun onRawTouchBatch(events: List<TouchEventRecord>)
        fun onLivePreview(points: List<DecodePoint>, hasAnySwipe: Boolean, literalTaps: String)
        fun onWordCommit(points: List<DecodePoint>, hasAnySwipe: Boolean, literalTaps: String, appendSpace: Boolean, isAutoCommit: Boolean)
        fun onLiteralChar(text: String)
        fun onDirectTapChar(text: String)
        fun onBackspaceTap(hadPendingStrokes: Boolean)
        fun onBackspaceWordSwipe()
        fun onPeriodTap()
        fun onPunctuationSelected(symbol: String)
        fun onReturnTap()
        fun onShiftStateChanged(state: ShiftState)
        fun onCursorMove(delta: Int)
        fun onShowInputMethodPicker()
        fun onEmojiToggleTap()
    }

    var callbacks: Callbacks? = null
    var autoCommitEnabled: Boolean = true
        set(value) {
            field = value
            if (!value) cancelAutoCommit()
        }

    var literalMode: Boolean = false
        set(value) {
            field = value
            if (value) {
                clearPendingStrokes()
            }
            invalidate()
        }

    var shiftState: ShiftState = ShiftState.OFF
        set(value) {
            field = value
            invalidate()
        }

    var shifted: Boolean
        get() = shiftState != ShiftState.OFF
        set(value) {
            shiftState = if (value) ShiftState.ONE_SHOT else ShiftState.OFF
        }

    var hapticsEnabled: Boolean = true

    var returnKeyLabel: String = "↵"
        set(value) {
            field = value
            invalidate()
        }

    private fun consumeOneShotShift() {
        if (shiftState == ShiftState.ONE_SHOT) {
            shiftState = ShiftState.OFF
            callbacks?.onShiftStateChanged(ShiftState.OFF)
        }
    }

    private var lastShiftTapUptimeMs: Long = 0L

    var midWordDirectTap: Boolean = false

    var preferredNumericMode: KeyboardLayoutMode = KeyboardLayoutMode.SYMBOLS

    var layoutMode: KeyboardLayoutMode = KeyboardLayoutMode.LETTERS
        set(value) {
            if (value != KeyboardLayoutMode.LETTERS && field == KeyboardLayoutMode.LETTERS && pendingStrokes.isNotEmpty()) {
                // Commit any in-progress word cleanly before switching away from letters instead of dropping it.
                cancelAutoCommit()
                val pts = collectPoints(pendingStrokes)
                val useDecoder = computeHasAnySwipe(pendingStrokes) || hadMultiTouchOverlap
                val lit = computeLiteralTaps(pendingStrokes)
                pendingStrokes.clear()
                hadMultiTouchOverlap = false
                if (pts.isNotEmpty()) {
                    callbacks?.onWordCommit(pts, useDecoder, lit, appendSpace = false, isAutoCommit = false)
                }
            } else if (value == KeyboardLayoutMode.LETTERS) {
                clearPendingStrokes()
            }
            field = value
            invalidate()
        }

    var symbolsMode: Boolean
        get() = layoutMode != KeyboardLayoutMode.LETTERS
        set(value) {
            layoutMode = if (value) preferredNumericMode else KeyboardLayoutMode.LETTERS
        }

    private var geometry: KeyGeometry? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    // Configurable auto-commit air-gap delay (<= 0 disables auto-commit -> Space-only).
    var autoCommitDelayMs: Long = 20L
        set(value) {
            field = value
            if (value <= 0L) cancelAutoCommit()
        }
    private var hadMultiTouchOverlap: Boolean = false
    private val autoCommitRunnable = Runnable {
        if (autoCommitEnabled && autoCommitDelayMs > 0L && activePointers.isEmpty() && pendingStrokes.isNotEmpty() &&
            (computeHasAnySwipe(pendingStrokes) || hadMultiTouchOverlap)
        ) {
            val pts = collectPoints(pendingStrokes)
            val lit = computeLiteralTaps(pendingStrokes)
            pendingStrokes.clear()
            hadMultiTouchOverlap = false
            callbacks?.onWordCommit(pts, hasAnySwipe = true, literalTaps = lit, appendSpace = false, isAutoCommit = true)
            invalidate()
        }
    }

    // Repeating long-hold Backspace.
    private var backspacePointerId: Int = -1
    private var backspaceRepeatCount: Int = 0
    private val backspaceRepeatRunnable = object : Runnable {
        override fun run() {
            if (backspacePointerId < 0) return
            val ap = activePointers[backspacePointerId]
            if (ap == null || ap.role != PointerRole.BACKSPACE || ap.backspaceWordTriggered) {
                backspacePointerId = -1
                return
            }
            backspaceRepeatCount++
            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            if (backspaceRepeatCount >= 18) {
                callbacks?.onBackspaceWordSwipe()
                mainHandler.postDelayed(this, 90L)
            } else {
                val hadPending = undoLastStroke()
                callbacks?.onBackspaceTap(hadPending)
                mainHandler.postDelayed(this, 55L)
            }
        }
    }

    // Ballistic radial pull-out punctuation menu on Period ('.'):
    // Outer ring holds the 5 most common marks (infinite flick target, no braking needed).
    // Inner ring holds 3 secondary marks for controlled short pulls.
    private val radialOuterSymbols = listOf(",", "?", "!", "'", "-")
    private val radialInnerSymbols = listOf("\"", ":", ";")
    private val radialSymbols = radialOuterSymbols + radialInnerSymbols
    private var periodPointerId: Int = -1
    private var radialOpen: Boolean = false
    private var radialSelectedIdx: Int = -1
    private var radialAnchorXPx: Float = 0f
    private var radialAnchorYPx: Float = 0f
    private val radialCenters = ArrayList<Pair<Float, Float>>(8)
    private val radialOpenRunnable = Runnable {
        if (periodPointerId >= 0) {
            val ap = activePointers[periodPointerId]
            if (ap != null && ap.role == PointerRole.PERIOD) {
                openRadialMenu(ap)
            }
        }
    }

    // Long-press key popups: top-row numbers (1-0) + PT/DE/EN accented characters.
    private val topRowHints = mapOf(
        "q" to "1", "w" to "2", "e" to "3", "r" to "4", "t" to "5",
        "y" to "6", "u" to "7", "i" to "8", "o" to "9", "p" to "0"
    )
    private val keyPopups = mapOf(
        "q" to listOf("1"),
        "w" to listOf("2"),
        "e" to listOf("3", "é", "ê", "è", "ë", "€"),
        "r" to listOf("4"),
        "t" to listOf("5"),
        "y" to listOf("6", "ÿ"),
        "u" to listOf("7", "ü", "ú", "ù", "û"),
        "i" to listOf("8", "í", "î", "ï", "ì"),
        "o" to listOf("9", "ó", "ô", "õ", "ö", "ò", "ø"),
        "p" to listOf("0"),
        "a" to listOf("á", "ã", "â", "ä", "à", "å", "æ"),
        "s" to listOf("ß", "ś", "š", "$"),
        "c" to listOf("ç", "ć", "č"),
        "n" to listOf("ñ", "ń"),
        "z" to listOf("ž", "ź")
    )
    private var popupPointerId: Int = -1
    private var popupOpen: Boolean = false
    private var popupChars: List<String> = emptyList()
    private val popupRects = ArrayList<RectF>(8)
    private val popupBgRect = RectF()
    private var popupSelectedIdx: Int = 0
    private var popupAnchorKey: KeySpec? = null
    private val popupOpenRunnable = Runnable {
        val pid = popupPointerId
        if (pid < 0) return@Runnable
        val ap = activePointers[pid] ?: return@Runnable
        val key = popupAnchorKey ?: return@Runnable
        if (activePointers.size != 1 || layoutMode != KeyboardLayoutMode.LETTERS) return@Runnable
        val rawOptions = keyPopups[key.label] ?: return@Runnable
        openKeyPopup(ap, key, rawOptions)
    }

    // Long-press spacebar -> IME picker (cancelled if cursor glide begins or 2nd finger lands).
    private var spaceLongPressPointerId: Int = -1
    private val spaceLongPressRunnable = Runnable {
        val pid = spaceLongPressPointerId
        if (pid < 0) return@Runnable
        val ap = activePointers[pid] ?: return@Runnable
        if (ap.role == PointerRole.SPACE && !ap.spaceGlideActive && pendingStrokes.isEmpty() && activePointers.size == 1) {
            ap.spaceLongPressFired = true
            spaceLongPressPointerId = -1
            if (hapticsEnabled) {
                performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            }
            callbacks?.onShowInputMethodPicker()
        }
    }

    private enum class PointerRole {
        STROKE,
        SPACE,
        BACKSPACE,
        SHIFT,
        SYMBOLS_TOGGLE,
        SYMBOLS_PAGE_TOGGLE,
        EMOJI,
        PERIOD,
        RETURN,
        LITERAL_KEY
    }

    private data class ActivePointer(
        val pointerId: Int,
        val slot: Int,
        val role: PointerRole,
        val downTimeMs: Double,
        val downXPx: Float,
        val downYPx: Float,
        var lastTimeMs: Double,
        var lastXPx: Float,
        var lastYPx: Float,
        val initialKey: KeySpec?,
        var backspaceWordTriggered: Boolean = false,
        var spaceGlideActive: Boolean = false,
        var spaceGlideAnchorXPx: Float = downXPx,
        var spaceLongPressFired: Boolean = false
    )

    private data class PendingStroke(
        val pointerId: Int,
        val slot: Int,
        val startTimeMs: Double,
        val points: MutableList<DecodePoint>,
        var ended: Boolean = false,
        var endTimeMs: Double = Double.POSITIVE_INFINITY,
        var crossedSwipeThreshold: Boolean = false
    )

    private data class TrailSample(
        val xPx: Float,
        val yPx: Float,
        val tUptimeMs: Long
    )

    private data class VisualTrail(
        val slot: Int,
        val samples: ArrayList<TrailSample> = ArrayList(64),
        var endedAtMs: Long = 0L
    )

    private val activePointers = LinkedHashMap<Int, ActivePointer>(4)
    private val pendingStrokes = ArrayList<PendingStroke>(16)
    private val visualTrails = ArrayList<VisualTrail>(8)

    // Paints
    private val bgPaint = Paint().apply { color = Color.parseColor("#0F172A") }
    private val letterKeyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#1E293B") }
    private val actionKeyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#334155") }
    private val returnKeyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#2563EB") }
    private val keyHighlightFinger0 = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#0284C7") }
    private val keyHighlightFinger1 = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#EA580C") }
    private val shiftActivePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#3B82F6") }
    private val capsLockPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#0EA5E9") }

    private val keyTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F8FAFC")
        textAlign = Paint.Align.CENTER
    }
    private val numpadDigitPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F8FAFC")
        textAlign = Paint.Align.CENTER
    }
    private val hintDigitPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#64748B")
        textAlign = Paint.Align.RIGHT
    }
    private val actionTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#CBD5E1")
        textAlign = Paint.Align.CENTER
    }
    // Return/action key label: white on the blue key, sized per label in onDraw (glyphs larger than words).
    private val returnTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FFFFFF")
        textAlign = Paint.Align.CENTER
        typeface = android.graphics.Typeface.DEFAULT_BOLD
    }
    private val trailPaint0 = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val trailPaint1 = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FB923C")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val radialBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#E6141821")
    }
    private val radialBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#475569")
        style = Paint.Style.STROKE
    }
    private val radialOuterBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        style = Paint.Style.STROKE
    }
    private val radialActivePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#0284C7")
    }
    private val radialTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F8FAFC")
        textAlign = Paint.Align.CENTER
        isFakeBoldText = true
    }
    private val trailPath = Path()

    private val cornerRadiusPx: Float
        get() = 7f * resources.displayMetrics.density

    private val trailFadeDurationMs = 280L

    fun hasPendingStrokes(): Boolean = pendingStrokes.isNotEmpty()

    fun hasActivePointers(): Boolean = activePointers.isNotEmpty()

    fun cancelTimers() {
        cancelAutoCommit()
        cancelBackspaceRepeat()
        cancelRadialMenu()
        cancelKeyPopup()
        cancelSpaceLongPress()
    }

    private fun cancelKeyPopup() {
        mainHandler.removeCallbacks(popupOpenRunnable)
        popupPointerId = -1
        popupOpen = false
        popupChars = emptyList()
        popupRects.clear()
        popupAnchorKey = null
        popupSelectedIdx = 0
    }

    private fun cancelSpaceLongPress() {
        mainHandler.removeCallbacks(spaceLongPressRunnable)
        spaceLongPressPointerId = -1
    }

    private fun cancelAutoCommit() {
        mainHandler.removeCallbacks(autoCommitRunnable)
    }

    private fun cancelBackspaceRepeat() {
        mainHandler.removeCallbacks(backspaceRepeatRunnable)
        backspacePointerId = -1
        backspaceRepeatCount = 0
    }

    private fun cancelRadialMenu() {
        mainHandler.removeCallbacks(radialOpenRunnable)
        periodPointerId = -1
        radialOpen = false
        radialSelectedIdx = -1
    }

    fun clearPendingStrokes() {
        cancelAutoCommit()
        pendingStrokes.clear()
        hadMultiTouchOverlap = false
        invalidate()
    }

    fun undoLastStroke(): Boolean {
        cancelAutoCommit()
        if (pendingStrokes.isEmpty()) return false
        pendingStrokes.removeAt(pendingStrokes.lastIndex)
        invalidate()
        return true
    }

    fun getPendingPreviewState(): Triple<List<DecodePoint>, Boolean, String> {
        val pts = collectPoints(pendingStrokes)
        val useDecoder = computeHasAnySwipe(pendingStrokes) || hadMultiTouchOverlap
        val lit = computeLiteralTaps(pendingStrokes)
        return Triple(pts, useDecoder, lit)
    }

    fun getGeometry(): KeyGeometry? = geometry

    override fun onDetachedFromWindow() {
        cancelTimers()
        super.onDetachedFromWindow()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        if (w > 0 && h > 0) {
            val dpr = resources.displayMetrics.density
            val g = KeyGeometry(w, h, dpr)
            geometry = g
            keyTextPaint.textSize = 20f * dpr
            numpadDigitPaint.textSize = 24f * dpr
            hintDigitPaint.textSize = 9.5f * dpr
            actionTextPaint.textSize = 15f * dpr
            radialTextPaint.textSize = 19f * dpr
            radialBorderPaint.strokeWidth = 1.5f * dpr
            radialOuterBorderPaint.strokeWidth = 1.75f * dpr
            trailPaint0.strokeWidth = 4.5f * dpr
            trailPaint1.strokeWidth = 4.5f * dpr
            callbacks?.onLayoutChanged(g)
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val g = geometry ?: return
        canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), bgPaint)

        val keys = g.keysForMode(layoutMode)
        val isNumMode = layoutMode == KeyboardLayoutMode.NUMPAD || layoutMode == KeyboardLayoutMode.PHONE_PAD
        val r = cornerRadiusPx

        val pressedMap = HashMap<KeySpec, Int>(2)
        for (ap in activePointers.values) {
            val curKey = g.hitTest(ap.lastXPx, ap.lastYPx, layoutMode)
            if (curKey != null) pressedMap[curKey] = ap.slot
        }

        for (k in keys) {
            val pressedSlot = pressedMap[k]
            val isDigitKey = isNumMode && k.kind == SpecialKeyKind.SYMBOL_CHAR &&
                k.label.length == 1 && k.label[0] in '0'..'9'
            val fill = when {
                pressedSlot == 0 -> keyHighlightFinger0
                pressedSlot == 1 -> keyHighlightFinger1
                k.kind == SpecialKeyKind.SHIFT && shiftState == ShiftState.CAPS_LOCK -> capsLockPaint
                k.kind == SpecialKeyKind.SHIFT && shiftState == ShiftState.ONE_SHOT -> shiftActivePaint
                k.kind == SpecialKeyKind.RETURN -> returnKeyPaint
                isNumMode && isDigitKey -> letterKeyPaint
                isNumMode -> actionKeyPaint
                k.kind == SpecialKeyKind.LETTER || k.kind == SpecialKeyKind.SYMBOL_CHAR -> letterKeyPaint
                else -> actionKeyPaint
            }
            canvas.drawRoundRect(k.rectPx, r, r, fill)

            val label = when {
                k.kind == SpecialKeyKind.LETTER && shiftState != ShiftState.OFF -> k.displayLabel.uppercase()
                k.kind == SpecialKeyKind.SHIFT && shiftState == ShiftState.CAPS_LOCK -> "⇪"
                k.kind == SpecialKeyKind.PERIOD -> "."
                k.kind == SpecialKeyKind.RETURN -> returnKeyLabel
                else -> k.displayLabel
            }
            val tp = when {
                k.kind == SpecialKeyKind.RETURN -> returnTextPaint.apply {
                    // Single symbols (↵, ➤, 🔍) read small at word size; give them a bigger glyph.
                    textSize = actionTextPaint.textSize * (if (label.codePointCount(0, label.length) <= 2) 1.75f else 1.1f)
                }
                isDigitKey -> numpadDigitPaint
                isNumMode && k.kind == SpecialKeyKind.SYMBOL_CHAR -> keyTextPaint
                k.kind == SpecialKeyKind.LETTER || k.kind == SpecialKeyKind.SYMBOL_CHAR -> keyTextPaint
                else -> actionTextPaint
            }
            val fm = tp.fontMetrics
            val cy = k.rectPx.centerY() - (fm.ascent + fm.descent) * 0.5f
            canvas.drawText(label, k.rectPx.centerX(), cy, tp)

            if (layoutMode == KeyboardLayoutMode.LETTERS && k.kind == SpecialKeyKind.LETTER) {
                val hint = topRowHints[k.label]
                if (hint != null) {
                    val dpr = resources.displayMetrics.density
                    canvas.drawText(hint, k.rectPx.right - 4f * dpr, k.rectPx.top + 11f * dpr, hintDigitPaint)
                }
            }
        }

        // Draw fading dual-color swipe trails
        val nowMs = SystemClock.uptimeMillis()
        var needsMoreFrames = false
        val iter = visualTrails.iterator()
        while (iter.hasNext()) {
            val vt = iter.next()
            if (vt.endedAtMs > 0L && nowMs - vt.endedAtMs > trailFadeDurationMs) {
                iter.remove()
                continue
            }
            if (vt.samples.size < 2) {
                if (vt.endedAtMs > 0L) needsMoreFrames = true
                continue
            }
            val alphaFrac = if (vt.endedAtMs == 0L) {
                1f
            } else {
                needsMoreFrames = true
                (1f - (nowMs - vt.endedAtMs).toFloat() / trailFadeDurationMs).coerceIn(0f, 1f)
            }
            val paint = if (vt.slot == 0) trailPaint0 else trailPaint1
            paint.alpha = (220f * alphaFrac).toInt().coerceIn(0, 255)

            trailPath.reset()
            trailPath.moveTo(vt.samples[0].xPx, vt.samples[0].yPx)
            for (i in 1 until vt.samples.size) {
                trailPath.lineTo(vt.samples[i].xPx, vt.samples[i].yPx)
            }
            canvas.drawPath(trailPath, paint)
        }

        // Draw Keymonk-style radial pull-out punctuation menu when active
        if (radialOpen && radialCenters.size == radialSymbols.size) {
            val bubbleR = 22f * resources.displayMetrics.density
            val fm = radialTextPaint.fontMetrics
            for (i in radialSymbols.indices) {
                val (cx, cy) = radialCenters[i]
                val isOuter = i < radialOuterSymbols.size
                val isSel = (i == radialSelectedIdx)
                val rad = if (isSel) bubbleR * 1.18f else if (isOuter) bubbleR * 1.04f else bubbleR
                canvas.drawCircle(cx, cy, rad, if (isSel) radialActivePaint else radialBgPaint)
                canvas.drawCircle(cx, cy, rad, if (isOuter && !isSel) radialOuterBorderPaint else radialBorderPaint)
                val ty = cy - (fm.ascent + fm.descent) * 0.5f
                canvas.drawText(radialSymbols[i], cx, ty, radialTextPaint)
            }
        }

        // Draw long-press number / accent popup tray when active
        if (popupOpen && popupRects.size == popupChars.size && popupChars.isNotEmpty()) {
            val dpr = resources.displayMetrics.density
            val popupR = 8f * dpr
            canvas.drawRoundRect(popupBgRect, popupR, popupR, radialBgPaint)
            canvas.drawRoundRect(popupBgRect, popupR, popupR, radialOuterBorderPaint)
            val fm = radialTextPaint.fontMetrics
            for (i in popupChars.indices) {
                val pr = popupRects[i]
                if (i == popupSelectedIdx) {
                    canvas.drawRoundRect(pr, 6f * dpr, 6f * dpr, radialActivePaint)
                }
                val ty = pr.centerY() - (fm.ascent + fm.descent) * 0.5f
                canvas.drawText(popupChars[i], pr.centerX(), ty, radialTextPaint)
            }
        }

        if (needsMoreFrames) {
            postInvalidateOnAnimation()
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        val g = geometry ?: return true
        val dpr = if (g.density > 0f) g.density else 1f
        val batchEvents = ArrayList<TouchEventRecord>(16)

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                cancelAutoCommit()
                if (event.actionMasked == MotionEvent.ACTION_POINTER_DOWN) {
                    cancelKeyPopup()
                    cancelSpaceLongPress()
                }
                val idx = event.actionIndex
                val pid = event.getPointerId(idx)
                if (!activePointers.containsKey(pid) && activePointers.size >= 2) {
                    return true
                }
                val xPx = event.getX(idx)
                val yPx = event.getY(idx)
                val size = event.getSize(idx)
                val tMs = event.eventTime.toDouble()
                val slot = allocateSlot()
                val hit = g.hitTest(xPx, yPx, layoutMode)
                val role = classifyRole(hit)
                if (hit != null && hapticsEnabled) {
                    performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                }

                val ap = ActivePointer(
                    pointerId = pid,
                    slot = slot,
                    role = role,
                    downTimeMs = tMs,
                    downXPx = xPx,
                    downYPx = yPx,
                    lastTimeMs = tMs,
                    lastXPx = xPx,
                    lastYPx = yPx,
                    initialKey = hit
                )
                activePointers[pid] = ap

                val xDp = xPx / dpr
                val yDp = yPx / dpr
                batchEvents.add(TouchEventRecord(tMs, "down", pid, xDp, yDp, size))

                when (role) {
                    PointerRole.STROKE -> {
                        val activeStrokePointers = activePointers.values.filter { it.role == PointerRole.STROKE }
                        if (!midWordDirectTap && activeStrokePointers.size >= 2) {
                            val earliestActiveStart = activeStrokePointers.minOf { it.downTimeMs }
                            flushReleasedPureTapsBefore(earliestActiveStart)
                            hadMultiTouchOverlap = true
                        }
                        val stroke = PendingStroke(
                            pointerId = pid,
                            slot = slot,
                            startTimeMs = tMs,
                            points = ArrayList<DecodePoint>(32).apply {
                                add(DecodePoint(tMs, xDp, yDp, size, pid, KeymonkNative.KM_EVENT_DOWN))
                            }
                        )
                        pendingStrokes.add(stroke)
                        visualTrails.add(
                            VisualTrail(
                                slot = slot,
                                samples = ArrayList<TrailSample>(32).apply {
                                    add(TrailSample(xPx, yPx, event.eventTime))
                                }
                            )
                        )
                        if (activePointers.size == 1 &&
                            layoutMode == KeyboardLayoutMode.LETTERS &&
                            hit != null &&
                            hit.kind == SpecialKeyKind.LETTER &&
                            keyPopups.containsKey(hit.label)
                        ) {
                            cancelKeyPopup()
                            popupPointerId = pid
                            popupAnchorKey = hit
                            mainHandler.postDelayed(popupOpenRunnable, 340L)
                        }
                    }
                    PointerRole.LITERAL_KEY -> {
                        if (activePointers.size == 1 &&
                            layoutMode == KeyboardLayoutMode.LETTERS &&
                            hit != null &&
                            hit.kind == SpecialKeyKind.LETTER &&
                            keyPopups.containsKey(hit.label)
                        ) {
                            cancelKeyPopup()
                            popupPointerId = pid
                            popupAnchorKey = hit
                            mainHandler.postDelayed(popupOpenRunnable, 340L)
                        }
                    }
                    PointerRole.SPACE -> {
                        if (activePointers.size == 1 && pendingStrokes.isEmpty()) {
                            cancelSpaceLongPress()
                            spaceLongPressPointerId = pid
                            mainHandler.postDelayed(spaceLongPressRunnable, 550L)
                        }
                    }
                    PointerRole.BACKSPACE -> {
                        cancelBackspaceRepeat()
                        backspacePointerId = pid
                        backspaceRepeatCount = 0
                        mainHandler.postDelayed(backspaceRepeatRunnable, 320L)
                    }
                    PointerRole.PERIOD -> {
                        cancelRadialMenu()
                        periodPointerId = pid
                        radialAnchorXPx = hit?.rectPx?.centerX() ?: xPx
                        radialAnchorYPx = hit?.rectPx?.centerY() ?: yPx
                        mainHandler.postDelayed(radialOpenRunnable, 180L)
                    }
                    else -> {}
                }
                invalidate()
            }

            MotionEvent.ACTION_MOVE -> {
                val historySize = event.historySize
                for (h in 0 until historySize) {
                    val htMs = event.getHistoricalEventTime(h).toDouble()
                    for (p in 0 until event.pointerCount) {
                        val pid = event.getPointerId(p)
                        val ap = activePointers[pid] ?: continue
                        processMoveSample(
                            ap, htMs,
                            event.getHistoricalX(p, h),
                            event.getHistoricalY(p, h),
                            event.getHistoricalSize(p, h),
                            dpr, batchEvents
                        )
                    }
                }
                val tMs = event.eventTime.toDouble()
                for (p in 0 until event.pointerCount) {
                    val pid = event.getPointerId(p)
                    val ap = activePointers[pid] ?: continue
                    processMoveSample(
                        ap, tMs,
                        event.getX(p), event.getY(p), event.getSize(p),
                        dpr, batchEvents
                    )
                }
                invalidate()
            }

            MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP -> {
                val idx = event.actionIndex
                val pid = event.getPointerId(idx)
                val ap = activePointers.remove(pid) ?: return true
                val isPalmCancelled = (event.flags and MotionEvent.FLAG_CANCELED) != 0
                val xPx = event.getX(idx)
                val yPx = event.getY(idx)
                val size = event.getSize(idx)
                val tMs = maxOf(event.eventTime.toDouble(), ap.lastTimeMs)
                val xDp = xPx / dpr
                val yDp = yPx / dpr

                if (isPalmCancelled) {
                    batchEvents.add(TouchEventRecord(tMs, "cancel", pid, xDp, yDp, size))
                    if (ap.role == PointerRole.STROKE) {
                        pendingStrokes.removeAll { it.pointerId == pid && !it.ended }
                        endVisualTrail(ap.slot, SystemClock.uptimeMillis())
                    }
                    invalidate()
                } else {
                    batchEvents.add(TouchEventRecord(tMs, "up", pid, xDp, yDp, size))
                    handlePointerUp(ap, tMs, xPx, yPx, xDp, yDp, size, g)
                    invalidate()
                }
            }

            MotionEvent.ACTION_CANCEL -> {
                cancelTimers()
                val tMs = event.eventTime.toDouble()
                for (p in 0 until event.pointerCount) {
                    val pid = event.getPointerId(p)
                    val ap = activePointers.remove(pid) ?: continue
                    val xDp = event.getX(p) / dpr
                    val yDp = event.getY(p) / dpr
                    val size = event.getSize(p)
                    batchEvents.add(TouchEventRecord(tMs, "cancel", pid, xDp, yDp, size))
                    if (ap.role == PointerRole.STROKE) {
                        pendingStrokes.removeAll { it.pointerId == pid && !it.ended }
                        endVisualTrail(ap.slot, SystemClock.uptimeMillis())
                    }
                }
                invalidate()
            }
        }

        if (batchEvents.isNotEmpty()) {
            callbacks?.onRawTouchBatch(batchEvents)
        }
        return true
    }

    private fun processMoveSample(
        ap: ActivePointer,
        tMs: Double,
        xPx: Float,
        yPx: Float,
        size: Float,
        dpr: Float,
        batchEvents: MutableList<TouchEventRecord>
    ) {
        if (tMs <= ap.lastTimeMs && xPx == ap.lastXPx && yPx == ap.lastYPx) return
        val monoT = maxOf(tMs, ap.lastTimeMs)
        if (monoT == ap.lastTimeMs && abs(xPx - ap.lastXPx) < 0.01f && abs(yPx - ap.lastYPx) < 0.01f) return
        ap.lastTimeMs = monoT
        ap.lastXPx = xPx
        ap.lastYPx = yPx

        val xDp = xPx / dpr
        val yDp = yPx / dpr
        batchEvents.add(TouchEventRecord(monoT, "move", ap.pointerId, xDp, yDp, size))

        if (popupOpen && ap.pointerId == popupPointerId) {
            updatePopupSelection(xPx)
            return
        }
        if (popupPointerId == ap.pointerId && !popupOpen) {
            val keyW = (geometry?.keyWidthDp ?: 35f) * dpr
            if (hypot(xPx - ap.downXPx, yPx - ap.downYPx) >= 0.28f * keyW) {
                cancelKeyPopup()
            }
        }

        when (ap.role) {
            PointerRole.SPACE -> {
                if (!ap.spaceLongPressFired && pendingStrokes.isEmpty() && activePointers.size == 1) {
                    if (!ap.spaceGlideActive && abs(xPx - ap.downXPx) > 16f * dpr) {
                        ap.spaceGlideActive = true
                        cancelSpaceLongPress()
                        ap.spaceGlideAnchorXPx = xPx
                    }
                    if (ap.spaceGlideActive) {
                        val stepPx = 11f * dpr
                        val dx = xPx - ap.spaceGlideAnchorXPx
                        val steps = (dx / stepPx).toInt()
                        if (steps != 0) {
                            ap.spaceGlideAnchorXPx += steps * stepPx
                            if (hapticsEnabled) {
                                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                            }
                            callbacks?.onCursorMove(steps)
                        }
                    }
                } else if (abs(xPx - ap.downXPx) > 12f * dpr || abs(yPx - ap.downYPx) > 12f * dpr) {
                    cancelSpaceLongPress()
                }
            }
            PointerRole.STROKE -> {
                val stroke = findActiveStroke(ap.pointerId)
                if (stroke != null) {
                    stroke.points.add(
                        DecodePoint(monoT, xDp, yDp, size, ap.pointerId, KeymonkNative.KM_EVENT_MOVE)
                    )
                    if (!stroke.crossedSwipeThreshold && stroke.points.isNotEmpty()) {
                        val keyW = geometry?.keyWidthDp ?: 35f
                        val p0 = stroke.points.first()
                        if (hypot(xDp - p0.xDp, yDp - p0.yDp) >= 0.38f * keyW) {
                            stroke.crossedSwipeThreshold = true
                            if (!midWordDirectTap) {
                                flushReleasedPureTapsBefore(stroke.startTimeMs)
                            } else if (activePointers.values.count { it.role == PointerRole.STROKE } >= 2) {
                                hadMultiTouchOverlap = true
                            }
                        }
                    }
                }
                appendVisualTrail(ap.slot, xPx, yPx, SystemClock.uptimeMillis())
            }
            PointerRole.BACKSPACE -> {
                if (!ap.backspaceWordTriggered) {
                    val keyW = (geometry?.keyWidthDp ?: 35f) * dpr
                    if (ap.downXPx - xPx > keyW * 0.7f) {
                        ap.backspaceWordTriggered = true
                        cancelBackspaceRepeat()
                        if (pendingStrokes.isNotEmpty()) {
                            pendingStrokes.clear()
                            callbacks?.onBackspaceTap(hadPendingStrokes = true)
                        } else {
                            callbacks?.onBackspaceWordSwipe()
                        }
                    }
                }
            }
            PointerRole.PERIOD -> {
                val keyW = (geometry?.keyWidthDp ?: 35f) * dpr
                val dist = hypot(xPx - ap.downXPx, yPx - ap.downYPx)
                if (!radialOpen && dist > keyW * 0.35f) {
                    openRadialMenu(ap)
                }
                if (radialOpen) {
                    updateRadialSelection(xPx, yPx)
                }
            }
            else -> {}
        }
    }

    private fun openRadialMenu(ap: ActivePointer) {
        if (radialOpen) return
        mainHandler.removeCallbacks(radialOpenRunnable)
        radialOpen = true
        performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)

        val dpr = resources.displayMetrics.density
        val pad = 28f * dpr
        radialCenters.clear()

        // Outer ring (ballistic fast flicks: ',', '?', '!', '\'', '-') + inner ring ('"', ':', ';')
        val outerR = 116f * dpr
        val innerR = 62f * dpr
        val outerAnglesDeg = listOf(172.0, 146.0, 120.0, 94.0, 68.0)
        val innerAnglesDeg = listOf(158.0, 120.0, 82.0)

        for (deg in outerAnglesDeg) {
            val rad = Math.toRadians(deg)
            val cx = (radialAnchorXPx + outerR * cos(rad).toFloat()).coerceIn(pad, width - pad)
            val cy = (radialAnchorYPx - outerR * sin(rad).toFloat()).coerceIn(pad, height - pad)
            radialCenters.add(cx to cy)
        }
        for (deg in innerAnglesDeg) {
            val rad = Math.toRadians(deg)
            val cx = (radialAnchorXPx + innerR * cos(rad).toFloat()).coerceIn(pad, width - pad)
            val cy = (radialAnchorYPx - innerR * sin(rad).toFloat()).coerceIn(pad, height - pad)
            radialCenters.add(cx to cy)
        }

        updateRadialSelection(ap.lastXPx, ap.lastYPx)
        invalidate()
    }

    private fun updateRadialSelection(xPx: Float, yPx: Float) {
        val dpr = resources.displayMetrics.density
        val distFromAnchor = hypot(xPx - radialAnchorXPx, yPx - radialAnchorYPx)
        if (distFromAnchor < 28f * dpr) {
            radialSelectedIdx = -1
            return
        }

        var bestIdx = -1
        var bestD = Float.MAX_VALUE
        if (distFromAnchor >= 88f * dpr) {
            // Ballistic outer ring: fast flicks always lock onto the 5 primary punctuation marks.
            for (i in 0 until radialOuterSymbols.size) {
                val (cx, cy) = radialCenters[i]
                val d = hypot(xPx - cx, yPx - cy)
                if (d < bestD) {
                    bestD = d
                    bestIdx = i
                }
            }
        } else {
            // Controlled middle zone: prefer an inner bubble if directly over it, else nearest overall.
            var bestInnerIdx = -1
            var bestInnerD = Float.MAX_VALUE
            for (i in radialOuterSymbols.size until radialSymbols.size) {
                val (cx, cy) = radialCenters[i]
                val d = hypot(xPx - cx, yPx - cy)
                if (d < bestInnerD) {
                    bestInnerD = d
                    bestInnerIdx = i
                }
            }
            if (bestInnerIdx >= 0 && bestInnerD <= 40f * dpr) {
                bestIdx = bestInnerIdx
            } else {
                for (i in radialCenters.indices) {
                    val (cx, cy) = radialCenters[i]
                    val d = hypot(xPx - cx, yPx - cy)
                    if (d < bestD) {
                        bestD = d
                        bestIdx = i
                    }
                }
            }
        }
        if (bestIdx != radialSelectedIdx && bestIdx >= 0) {
            radialSelectedIdx = bestIdx
            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
        }
    }

    private fun openKeyPopup(ap: ActivePointer, key: KeySpec, rawOptions: List<String>) {
        if (popupOpen) return
        // Cancel any pending stroke/trail created by this press so nothing decodes underneath.
        pendingStrokes.removeAll { it.pointerId == ap.pointerId && !it.ended }
        endVisualTrail(ap.slot, SystemClock.uptimeMillis())

        val options = if (shiftState != ShiftState.OFF) {
            rawOptions.map { ch -> if (ch == "ß") ch else ch.uppercase() }
        } else {
            rawOptions
        }
        val dpr = resources.displayMetrics.density
        val itemW = 36f * dpr
        val itemH = 42f * dpr
        val gap = 3f * dpr
        val pad = 5f * dpr
        val totalW = options.size * itemW + (options.size - 1) * gap + 2f * pad
        val minLeft = 4f * dpr
        val maxLeft = (width - totalW - 4f * dpr).coerceAtLeast(minLeft)
        val left = (key.rectPx.centerX() - totalW * 0.5f).coerceIn(minLeft, maxLeft)
        val top = (key.rectPx.top - itemH - 8f * dpr).coerceAtLeast(2f * dpr)

        popupBgRect.set(left, top, left + totalW, top + itemH + 2f * pad)
        popupRects.clear()
        var rx = left + pad
        for (i in options.indices) {
            popupRects.add(RectF(rx, top + pad, rx + itemW, top + pad + itemH))
            rx += itemW + gap
        }
        popupChars = options
        popupSelectedIdx = 0
        popupOpen = true
        if (hapticsEnabled) {
            performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
        }
        invalidate()
    }

    private fun updatePopupSelection(xPx: Float) {
        if (!popupOpen || popupRects.isEmpty()) return
        var bestIdx = 0
        var bestD = Float.MAX_VALUE
        for (i in popupRects.indices) {
            val d = abs(xPx - popupRects[i].centerX())
            if (d < bestD) {
                bestD = d
                bestIdx = i
            }
        }
        if (bestIdx != popupSelectedIdx) {
            popupSelectedIdx = bestIdx
            if (hapticsEnabled) {
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            }
        }
    }

    private fun handlePointerUp(
        ap: ActivePointer,
        tMs: Double,
        xPx: Float,
        yPx: Float,
        xDp: Float,
        yDp: Float,
        size: Float,
        g: KeyGeometry
    ) {
        if (popupPointerId == ap.pointerId) {
            if (popupOpen) {
                val chosen = popupChars.getOrNull(popupSelectedIdx)
                cancelKeyPopup()
                if (chosen != null) {
                    val isLetter = chosen.any { it.isLetter() }
                    callbacks?.onDirectTapChar(chosen)
                    if (isLetter) {
                        consumeOneShotShift()
                    }
                }
                return
            } else {
                cancelKeyPopup()
            }
        }

        when (ap.role) {
            PointerRole.STROKE -> {
                val stroke = findActiveStroke(ap.pointerId)
                if (stroke != null) {
                    stroke.points.add(
                        DecodePoint(tMs, xDp, yDp, size, ap.pointerId, KeymonkNative.KM_EVENT_UP)
                    )
                    stroke.ended = true
                    stroke.endTimeMs = tMs
                }
                endVisualTrail(ap.slot, SystemClock.uptimeMillis())

                val anySwipe = computeHasAnySwipe(pendingStrokes)
                if (midWordDirectTap && !anySwipe && stroke != null) {
                    pendingStrokes.remove(stroke)
                    if (pendingStrokes.isEmpty()) {
                        hadMultiTouchOverlap = false
                    }
                    val tapped = resolveSingleTapChar(stroke, ap, g)
                    if (tapped != null) {
                        val out = if (shiftState != ShiftState.OFF) tapped.uppercase() else tapped
                        consumeOneShotShift()
                        callbacks?.onDirectTapChar(out)
                        return
                    }
                }

                // Immediate live preview on EVERY thumb lift!
                val pts = collectPoints(pendingStrokes)
                val useDecoder = anySwipe || hadMultiTouchOverlap
                val lit = computeLiteralTaps(pendingStrokes)
                if (pts.isNotEmpty()) {
                    callbacks?.onLivePreview(pts, useDecoder, lit)
                }

                // Crisp air-gap auto-commit when all thumbs are up and word has >= 1 swipe or multi-touch overlap.
                if (autoCommitEnabled && autoCommitDelayMs > 0L && useDecoder && activePointers.isEmpty()) {
                    mainHandler.postDelayed(autoCommitRunnable, autoCommitDelayMs)
                }
            }
            PointerRole.LITERAL_KEY -> {
                val hit = g.hitTest(xPx, yPx, layoutMode) ?: ap.initialKey
                if (hit != null && (hit.kind == SpecialKeyKind.LETTER || hit.kind == SpecialKeyKind.SYMBOL_CHAR)) {
                    val text = if (hit.kind == SpecialKeyKind.LETTER && shiftState != ShiftState.OFF) {
                        hit.label.uppercase()
                    } else {
                        hit.label
                    }
                    callbacks?.onLiteralChar(text)
                    if (hit.kind == SpecialKeyKind.LETTER) {
                        consumeOneShotShift()
                    }
                }
            }
            PointerRole.SPACE -> {
                cancelSpaceLongPress()
                if (ap.spaceGlideActive || ap.spaceLongPressFired) {
                    return
                }
                cancelAutoCommit()
                if (pendingStrokes.isNotEmpty()) {
                    commitStrokesBefore(ap.downTimeMs, tMs, appendSpace = true, isAutoCommit = false)
                } else {
                    callbacks?.onLiteralChar(" ")
                }
            }
            PointerRole.PERIOD -> {
                val wasRadial = radialOpen
                val selIdx = radialSelectedIdx
                cancelRadialMenu()
                cancelAutoCommit()
                if (pendingStrokes.isNotEmpty()) {
                    commitStrokesBefore(ap.downTimeMs, tMs, appendSpace = false, isAutoCommit = false)
                }
                if (wasRadial && selIdx in radialSymbols.indices) {
                    callbacks?.onPunctuationSelected(radialSymbols[selIdx])
                } else {
                    callbacks?.onPeriodTap()
                }
            }
            PointerRole.RETURN -> {
                cancelAutoCommit()
                if (pendingStrokes.isNotEmpty()) {
                    commitStrokesBefore(ap.downTimeMs, tMs, appendSpace = false, isAutoCommit = false)
                }
                callbacks?.onReturnTap()
            }
            PointerRole.BACKSPACE -> {
                val repeated = backspaceRepeatCount > 0
                val swiped = ap.backspaceWordTriggered
                cancelBackspaceRepeat()
                if (!swiped && !repeated) {
                    val hadPending = undoLastStroke()
                    callbacks?.onBackspaceTap(hadPending)
                }
            }
            PointerRole.SHIFT -> {
                val now = SystemClock.uptimeMillis()
                shiftState = when (shiftState) {
                    ShiftState.OFF -> ShiftState.ONE_SHOT
                    ShiftState.ONE_SHOT -> if (now - lastShiftTapUptimeMs < 350L) ShiftState.CAPS_LOCK else ShiftState.OFF
                    ShiftState.CAPS_LOCK -> ShiftState.OFF
                }
                lastShiftTapUptimeMs = now
                callbacks?.onShiftStateChanged(shiftState)
            }
            PointerRole.SYMBOLS_TOGGLE -> {
                layoutMode = if (layoutMode == KeyboardLayoutMode.LETTERS) {
                    preferredNumericMode
                } else {
                    KeyboardLayoutMode.LETTERS
                }
            }
            PointerRole.SYMBOLS_PAGE_TOGGLE -> {
                layoutMode = if (layoutMode == KeyboardLayoutMode.SYMBOLS) {
                    KeyboardLayoutMode.SYMBOLS_2
                } else {
                    KeyboardLayoutMode.SYMBOLS
                }
            }
            PointerRole.EMOJI -> {
                cancelAutoCommit()
                if (pendingStrokes.isNotEmpty()) {
                    commitStrokesBefore(ap.downTimeMs, tMs, appendSpace = false, isAutoCommit = false)
                }
                callbacks?.onEmojiToggleTap()
            }
        }
    }

    private fun commitStrokesBefore(
        cutoffTimeMs: Double,
        upTimeMs: Double,
        appendSpace: Boolean,
        isAutoCommit: Boolean
    ) {
        val committed = ArrayList<PendingStroke>(8)
        val remaining = ArrayList<PendingStroke>(4)

        for (s in pendingStrokes) {
            if (s.startTimeMs <= cutoffTimeMs) {
                if (!s.ended && s.points.isNotEmpty()) {
                    val last = s.points.last()
                    s.points.add(
                        DecodePoint(
                            maxOf(upTimeMs, last.tMs),
                            last.xDp, last.yDp, last.size,
                            s.pointerId, KeymonkNative.KM_EVENT_UP
                        )
                    )
                    activePointers[s.pointerId]?.let {
                        endVisualTrail(it.slot, SystemClock.uptimeMillis())
                    }
                    s.ended = true
                }
                committed.add(s)
            } else {
                remaining.add(s)
            }
        }

        val wasOverlap = hadMultiTouchOverlap
        pendingStrokes.clear()
        pendingStrokes.addAll(remaining)
        if (remaining.isEmpty()) {
            hadMultiTouchOverlap = false
        }

        val wordPoints = collectPoints(committed)
        val useDecoder = computeHasAnySwipe(committed) || wasOverlap
        val lit = computeLiteralTaps(committed)
        if (wordPoints.isNotEmpty()) {
            callbacks?.onWordCommit(wordPoints, useDecoder, lit, appendSpace, isAutoCommit)
        } else if (appendSpace) {
            callbacks?.onLiteralChar(" ")
        }
    }

    private fun flushReleasedPureTapsBefore(cutoffTimeMs: Double) {
        if (pendingStrokes.isEmpty()) return
        val prior = ArrayList<PendingStroke>(pendingStrokes.size)
        val remaining = ArrayList<PendingStroke>(pendingStrokes.size)
        for (s in pendingStrokes) {
            if (s.ended && s.endTimeMs < cutoffTimeMs) {
                prior.add(s)
            } else {
                remaining.add(s)
            }
        }
        if (prior.isEmpty()) return
        // Only flush if the released prefix consists purely of non-overlapping taps.
        if (computeHasAnySwipe(prior)) return
        for (i in prior.indices) {
            for (j in i + 1 until prior.size) {
                if (maxOf(prior[i].startTimeMs, prior[j].startTimeMs) <
                    minOf(prior[i].endTimeMs, prior[j].endTimeMs)
                ) {
                    return
                }
            }
        }
        pendingStrokes.clear()
        pendingStrokes.addAll(remaining)
        hadMultiTouchOverlap = false
        val pts = collectPoints(prior)
        val lit = computeLiteralTaps(prior)
        if (pts.isNotEmpty()) {
            callbacks?.onWordCommit(pts, hasAnySwipe = false, literalTaps = lit, appendSpace = true, isAutoCommit = true)
        }
    }

    private fun collectPoints(strokes: List<PendingStroke>): List<DecodePoint> {
        val out = ArrayList<DecodePoint>(strokes.size * 12)
        for (s in strokes) out.addAll(s.points)
        return out
    }

    private fun computeHasAnySwipe(strokes: List<PendingStroke>): Boolean {
        val keyW = geometry?.keyWidthDp ?: 35f
        for (s in strokes) {
            if (s.points.size < 2) continue
            val p0 = s.points.first()
            var maxDisp = 0f
            for (p in s.points) {
                val d = hypot(p.xDp - p0.xDp, p.yDp - p0.yDp)
                if (d > maxDisp) maxDisp = d
            }
            if (maxDisp >= 0.38f * keyW) return true
        }
        return false
    }

    private fun computeLiteralTaps(strokes: List<PendingStroke>): String {
        val g = geometry ?: return ""
        val dpr = if (g.density > 0f) g.density else 1f
        val sb = StringBuilder(strokes.size)
        for (s in strokes) {
            if (s.points.isEmpty()) continue
            var sx = 0f
            var sy = 0f
            for (p in s.points) {
                sx += p.xDp
                sy += p.yDp
            }
            val cxPx = (sx / s.points.size) * dpr
            val cyPx = (sy / s.points.size) * dpr
            val hit = g.hitTest(cxPx, cyPx, KeyboardLayoutMode.LETTERS)
            if (hit != null && hit.kind == SpecialKeyKind.LETTER) {
                sb.append(hit.label)
            }
        }
        return sb.toString()
    }

    private fun resolveSingleTapChar(stroke: PendingStroke, ap: ActivePointer, g: KeyGeometry): String? {
        val dpr = if (g.density > 0f) g.density else 1f
        if (stroke.points.isNotEmpty()) {
            var sx = 0f
            var sy = 0f
            for (p in stroke.points) {
                sx += p.xDp
                sy += p.yDp
            }
            val cxPx = (sx / stroke.points.size) * dpr
            val cyPx = (sy / stroke.points.size) * dpr
            val hit = g.hitTest(cxPx, cyPx, KeyboardLayoutMode.LETTERS)
            if (hit != null && hit.kind == SpecialKeyKind.LETTER) {
                return hit.label
            }
        }
        val init = ap.initialKey
        return if (init != null && init.kind == SpecialKeyKind.LETTER) init.label else null
    }

    private fun classifyRole(hit: KeySpec?): PointerRole {
        val inAltLayer = layoutMode != KeyboardLayoutMode.LETTERS
        if (hit == null) return if (literalMode || inAltLayer) PointerRole.LITERAL_KEY else PointerRole.STROKE
        return when (hit.kind) {
            SpecialKeyKind.LETTER -> if (literalMode || inAltLayer) PointerRole.LITERAL_KEY else PointerRole.STROKE
            SpecialKeyKind.SYMBOL_CHAR -> PointerRole.LITERAL_KEY
            SpecialKeyKind.SPACE -> PointerRole.SPACE
            SpecialKeyKind.BACKSPACE -> PointerRole.BACKSPACE
            SpecialKeyKind.SHIFT -> PointerRole.SHIFT
            SpecialKeyKind.SYMBOLS_TOGGLE -> PointerRole.SYMBOLS_TOGGLE
            SpecialKeyKind.SYMBOLS_PAGE_TOGGLE -> PointerRole.SYMBOLS_PAGE_TOGGLE
            SpecialKeyKind.EMOJI -> PointerRole.EMOJI
            SpecialKeyKind.PERIOD -> PointerRole.PERIOD
            SpecialKeyKind.RETURN -> PointerRole.RETURN
        }
    }

    private fun allocateSlot(): Int {
        var slot0Used = false
        for (ap in activePointers.values) {
            if (ap.slot == 0) slot0Used = true
        }
        return if (!slot0Used) 0 else 1
    }

    private fun findActiveStroke(pointerId: Int): PendingStroke? {
        for (i in pendingStrokes.lastIndex downTo 0) {
            val s = pendingStrokes[i]
            if (s.pointerId == pointerId && !s.ended) return s
        }
        return null
    }

    private fun appendVisualTrail(slot: Int, xPx: Float, yPx: Float, nowMs: Long) {
        for (i in visualTrails.lastIndex downTo 0) {
            val vt = visualTrails[i]
            if (vt.slot == slot && vt.endedAtMs == 0L) {
                vt.samples.add(TrailSample(xPx, yPx, nowMs))
                return
            }
        }
    }

    private fun endVisualTrail(slot: Int, nowMs: Long) {
        for (i in visualTrails.lastIndex downTo 0) {
            val vt = visualTrails[i]
            if (vt.slot == slot && vt.endedAtMs == 0L) {
                vt.endedAtMs = nowMs
                return
            }
        }
    }
}
