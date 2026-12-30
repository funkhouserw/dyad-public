package com.funkhouserw.dyadkeyboard.ime

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

data class ClipEntry(
    val id: Long,
    val text: String,
    val timestampMs: Long,
    val isSensitive: Boolean,
    val pinned: Boolean = false
)

class ClipboardPanelView(context: Context) : LinearLayout(context) {

    interface Callbacks {
        fun onPasteClip(entry: ClipEntry)
        fun onDeleteClip(id: Long)
        fun onTogglePin(id: Long)
        fun onClearUnpinned()
        fun onCutTap()
        fun onCopyTap()
        fun onPastePrimaryTap()
        fun onSelectAllTap()
        fun onUndoTap()
        fun onBackspaceTap()
        fun onClose()
    }

    var callbacks: Callbacks? = null

    private var entries: List<ClipEntry> = emptyList()
    private lateinit var scrollView: ScrollView
    private lateinit var listContainer: LinearLayout

    private val mainHandler = Handler(Looper.getMainLooper())
    private var backspaceHeld = false
    private val backspaceRepeatRunnable = object : Runnable {
        override fun run() {
            if (!backspaceHeld) return
            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            callbacks?.onBackspaceTap()
            mainHandler.postDelayed(this, 65L)
        }
    }

    private fun dp(v: Float): Int = (v * resources.displayMetrics.density).toInt()

    init {
        orientation = VERTICAL
        setBackgroundColor(Color.parseColor("#0F172A"))
        val dpr = resources.displayMetrics.density

        // Top quick-edit toolbar: Cut / Copy / Paste / All / Undo
        val toolbar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#1E293B"))
            setPadding(dp(6f), dp(4f), dp(6f), dp(4f))
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, dp(40f))
        }

        val actions = listOf(
            "Cut" to { callbacks?.onCutTap() },
            "Copy" to { callbacks?.onCopyTap() },
            "Paste" to { callbacks?.onPastePrimaryTap() },
            "All" to { callbacks?.onSelectAllTap() },
            "Undo" to { callbacks?.onUndoTap() }
        )
        for (i in actions.indices) {
            val (label, handler) = actions[i]
            val btn = TextView(context).apply {
                text = label
                gravity = Gravity.CENTER
                setTextColor(if (label == "Paste") Color.parseColor("#E0F2FE") else Color.parseColor("#F8FAFC"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
                typeface = Typeface.DEFAULT_BOLD
                background = GradientDrawable().apply {
                    cornerRadius = 6f * dpr
                    setColor(if (label == "Paste") Color.parseColor("#0C4A6E") else Color.parseColor("#334155"))
                }
                layoutParams = LayoutParams(0, LayoutParams.MATCH_PARENT, 1f).apply {
                    marginEnd = if (i < actions.lastIndex) dp(4f) else 0
                }
                setOnClickListener {
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    handler()
                }
            }
            toolbar.addView(btn)
        }
        addView(toolbar)

        // Scrollable in-memory clipboard history list
        scrollView = ScrollView(context).apply {
            isVerticalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f)
        }
        listContainer = LinearLayout(context).apply {
            orientation = VERTICAL
            setPadding(dp(6f), dp(6f), dp(6f), dp(6f))
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT)
        }
        scrollView.addView(listContainer)
        addView(scrollView)

        // Bottom bar: ABC + Title + Clear + Repeating Backspace
        val bottomBar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#1E293B"))
            setPadding(dp(8f), dp(4f), dp(8f), dp(4f))
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, dp(40f))
        }

        val abcBtn = TextView(context).apply {
            text = "ABC"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#F8FAFC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(14f), dp(5f), dp(14f), dp(5f))
            background = GradientDrawable().apply {
                cornerRadius = 7f * dpr
                setColor(Color.parseColor("#334155"))
            }
            setOnClickListener {
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                callbacks?.onClose()
            }
        }
        bottomBar.addView(abcBtn)

        val titleView = TextView(context).apply {
            text = "CLIPBOARD"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#94A3B8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
            typeface = Typeface.DEFAULT_BOLD
            layoutParams = LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f)
        }
        bottomBar.addView(titleView)

        val clearBtn = TextView(context).apply {
            text = "Clear"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#FCA5A5"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            typeface = Typeface.DEFAULT_BOLD
            setPadding(dp(10f), dp(5f), dp(10f), dp(5f))
            background = GradientDrawable().apply {
                cornerRadius = 7f * dpr
                setColor(Color.parseColor("#334155"))
            }
            layoutParams = LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
                marginEnd = dp(6f)
            }
            setOnClickListener {
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                callbacks?.onClearUnpinned()
            }
        }
        bottomBar.addView(clearBtn)

        val delBtn = TextView(context).apply {
            text = "⌫"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#F8FAFC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            setPadding(dp(14f), dp(3f), dp(14f), dp(3f))
            background = GradientDrawable().apply {
                cornerRadius = 7f * dpr
                setColor(Color.parseColor("#334155"))
            }
            setOnTouchListener { _, ev ->
                when (ev.actionMasked) {
                    MotionEvent.ACTION_DOWN -> {
                        backspaceHeld = true
                        performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                        callbacks?.onBackspaceTap()
                        mainHandler.removeCallbacks(backspaceRepeatRunnable)
                        mainHandler.postDelayed(backspaceRepeatRunnable, 320L)
                        true
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        cancelBackspace()
                        true
                    }
                    else -> false
                }
            }
        }
        bottomBar.addView(delBtn)
        addView(bottomBar)

        renderEntries()
    }

    fun setClips(list: List<ClipEntry>) {
        entries = list
        renderEntries()
    }

    private fun cancelBackspace() {
        backspaceHeld = false
        mainHandler.removeCallbacks(backspaceRepeatRunnable)
    }

    override fun onDetachedFromWindow() {
        cancelBackspace()
        super.onDetachedFromWindow()
    }

    private fun renderEntries() {
        listContainer.removeAllViews()
        val dpr = resources.displayMetrics.density

        if (entries.isEmpty()) {
            val emptyView = TextView(context).apply {
                text = "Copied text appears here (in-memory only)"
                gravity = Gravity.CENTER
                setTextColor(Color.parseColor("#64748B"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                setPadding(dp(16f), dp(40f), dp(16f), dp(40f))
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT)
            }
            listContainer.addView(emptyView)
            return
        }

        for (entry in entries) {
            val card = LinearLayout(context).apply {
                orientation = HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(10f), dp(8f), dp(6f), dp(8f))
                background = GradientDrawable().apply {
                    cornerRadius = 8f * dpr
                    setColor(if (entry.pinned) Color.parseColor("#162A45") else Color.parseColor("#1E293B"))
                    if (entry.pinned) {
                        setStroke((1f * dpr).toInt().coerceAtLeast(1), Color.parseColor("#0284C7"))
                    }
                }
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = dp(5f)
                }
                setOnClickListener {
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    callbacks?.onPasteClip(entry)
                }
            }

            val previewText = if (entry.isSensitive) {
                "•••••• (sensitive clip)"
            } else {
                entry.text.replace(Regex("\\s+"), " ").trim()
            }
            val textView = TextView(context).apply {
                text = previewText
                setTextColor(if (entry.isSensitive) Color.parseColor("#94A3B8") else Color.parseColor("#F1F5F9"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                maxLines = 2
                ellipsize = TextUtils.TruncateAt.END
                layoutParams = LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply {
                    marginEnd = dp(6f)
                }
            }
            card.addView(textView)

            if (!entry.isSensitive) {
                val pinBtn = TextView(context).apply {
                    text = "📌"
                    gravity = Gravity.CENTER
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                    alpha = if (entry.pinned) 1.0f else 0.4f
                    setPadding(dp(6f), dp(4f), dp(6f), dp(4f))
                    setOnClickListener {
                        performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                        callbacks?.onTogglePin(entry.id)
                    }
                }
                card.addView(pinBtn)
            }

            val delBtn = TextView(context).apply {
                text = "✕"
                gravity = Gravity.CENTER
                setTextColor(Color.parseColor("#94A3B8"))
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
                setPadding(dp(8f), dp(4f), dp(8f), dp(4f))
                setOnClickListener {
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    callbacks?.onDeleteClip(entry.id)
                }
            }
            card.addView(delBtn)

            listContainer.addView(card)
        }
        scrollView.post { scrollView.scrollTo(0, 0) }
    }
}
