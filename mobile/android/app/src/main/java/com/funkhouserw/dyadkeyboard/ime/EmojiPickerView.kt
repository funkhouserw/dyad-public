package com.funkhouserw.dyadkeyboard.ime

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class EmojiPickerView(context: Context) : LinearLayout(context) {

    interface Callbacks {
        fun onEmojiSelected(emoji: String)
        fun onBackspaceTap()
        fun onClose()
    }

    var callbacks: Callbacks? = null

    private data class EmojiCategory(
        val icon: String,
        val title: String,
        val emojis: List<String>
    )

    private var recentEmojis: List<String> = listOf(
        "😂", "❤️", "😭", "😍", "😊", "🙏", "🔥", "👍",
        "✨", "🎉", "😅", "🥺", "🤔", "😉", "👀", "💯"
    )

    private val staticCategories = listOf(
        EmojiCategory(
            "😀", "Smileys",
            listOf(
                "😀", "😃", "😄", "😁", "😆", "😅", "🤣", "😂",
                "🙂", "🙃", "😉", "😊", "😇", "🥰", "😍", "🤩",
                "😘", "😗", "😚", "😋", "😛", "😜", "🤪", "😝",
                "🤑", "🤗", "🤭", "🤫", "🤔", "🫡", "🤐", "🤨",
                "😐", "😑", "😶", "😏", "😒", "🙄", "😬", "🤥",
                "😌", "😔", "😪", "🤤", "😴", "😷", "🤒", "🤕",
                "🤢", "🤮", "🤧", "🥵", "🥶", "🥴", "😵", "🤯",
                "🤠", "🥳", "🥸", "😎", "🤓", "🧐", "😕", "🥺"
            )
        ),
        EmojiCategory(
            "👋", "Gestures & People",
            listOf(
                "👋", "🤚", "🖐️", "✋", "🖖", "👌", "🤌", "🤏",
                "✌️", "🤞", "🤟", "🤘", "🤙", "👈", "👉", "👆",
                "🖕", "👇", "☝️", "👍", "👎", "✊", "👊", "🤛",
                "🤜", "👏", "🙌", "👐", "🤲", "🤝", "🙏", "✍️",
                "💪", "🦾", "👀", "👁️", "👅", "👄", "💋", "🫶",
                "🤦", "🤷", "🙋", "🙆", "🙅", "🙇", "🎉", "🕺"
            )
        ),
        EmojiCategory(
            "❤️", "Hearts & Emotions",
            listOf(
                "❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍",
                "🤎", "💔", "❤️‍🔥", "❤️‍🩹", "❣️", "💕", "💞", "💓",
                "💗", "💖", "💘", "💝", "💟", "😍", "🥰", "😘",
                "😭", "😢", "😤", "😠", "😡", "🤬", "😱", "😨",
                "😰", "😥", "😓", "💀", "☠️", "👻", "🤡", "💩"
            )
        ),
        EmojiCategory(
            "🍕", "Food & Drink",
            listOf(
                "☕", "🍵", "🧃", "🥤", "🧋", "🍺", "🍻", "🥂",
                "🍷", "🍸", "🍹", "🍾", "🍕", "🍔", "🍟", "🌭",
                "🥪", "🌮", "🌯", "🥗", "🍝", "🍜", "🍲", "🍛",
                "🍣", "🍱", "🥟", "🍤", "🍙", "🍚", "🍞", "🥐",
                "🥯", "🥞", "🧇", "🧀", "🍳", "🥓", "🥩", "🍗",
                "🍎", "🍌", "🍓", "🥑", "🍋", "🍰", "🍪", "🍫"
            )
        ),
        EmojiCategory(
            "✈️", "Travel & Places",
            listOf(
                "✈️", "🚀", "🚗", "🚕", "🚙", "🚌", "🚎", "🚲",
                "🛴", "🛵", "🚂", "🚆", "🚇", "🚢", "⛵", "🏖️",
                "🏝️", "🏔️", "⛰️", "🌋", "🏕️", "🏠", "🏡", "🏢",
                "🏥", "🏫", "🏪", "🏨", "🏦", "🗽", "🗼", "🌉",
                "🌆", "🌇", "🌃", "🗺️", "🧭", "📍", "🧳", "⏰"
            )
        ),
        EmojiCategory(
            "🎉", "Activities & Objects",
            listOf(
                "🎉", "🎊", "🎈", "🎁", "🎂", "🎄", "🎃", "🎆",
                "🎇", "🎮", "🎲", "🎯", "🎳", "🎵", "🎶", "🎧",
                "🎤", "🎸", "🎹", "🎬", "📸", "📱", "💻", "⌨️",
                "🔋", "💡", "🔦", "🔑", "🔒", "📦", "📚", "📝",
                "✏️", "📌", "📎", "✂️", "🗑️", "📅", "🛒", "💰",
                "💳", "⚽", "🏀", "🏈", "⚾", "🎾", "🏋️", "🧘"
            )
        ),
        EmojiCategory(
            "✨", "Nature & Symbols",
            listOf(
                "✨", "⭐", "🌟", "💫", "⚡", "🔥", "💥", "☀️",
                "🌤️", "⛅", "🌧️", "⛈️", "❄️", "🌈", "🌊", "💧",
                "🌸", "🌹", "🌻", "🌿", "🍀", "🍁", "🐶", "🐱",
                "🐻", "🐼", "🐸", "🦋", "🐝", "🐬", "💯", "✅",
                "❌", "❓", "❗", "⚠️", "🚀", "💬", "💭", "♻️",
                "➡️", "⬅️", "⬆️", "⬇️", "🔄", "➕", "➖", "♾️"
            )
        )
    )

    private var activeTabIndex: Int = 0
    private val tabViews = ArrayList<TextView>(8)
    private lateinit var scrollView: ScrollView
    private lateinit var gridContainer: LinearLayout
    private lateinit var categoryTitleView: TextView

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

        // Top category tabs
        val tabBar = LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#1E293B"))
            setPadding(dp(4f), dp(3f), dp(4f), dp(3f))
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, dp(38f))
        }
        val tabIcons = listOf("🕒") + staticCategories.map { it.icon }
        for (i in tabIcons.indices) {
            val tv = TextView(context).apply {
                text = tabIcons[i]
                gravity = Gravity.CENTER
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
                layoutParams = LayoutParams(0, LayoutParams.MATCH_PARENT, 1f).apply {
                    marginEnd = if (i < tabIcons.lastIndex) dp(2f) else 0
                }
                setOnClickListener {
                    activeTabIndex = i
                    updateTabVisuals()
                    renderActiveCategory()
                }
            }
            tabViews.add(tv)
            tabBar.addView(tv)
        }
        addView(tabBar)

        // Scrollable 8-column emoji grid
        scrollView = ScrollView(context).apply {
            isVerticalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_NEVER
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f)
        }
        gridContainer = LinearLayout(context).apply {
            orientation = VERTICAL
            setPadding(dp(4f), dp(4f), dp(4f), dp(6f))
            layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT)
        }
        scrollView.addView(gridContainer)
        addView(scrollView)

        // Bottom action bar: ABC + Category Label + Repeating Backspace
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
            setPadding(dp(16f), dp(5f), dp(16f), dp(5f))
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

        categoryTitleView = TextView(context).apply {
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#94A3B8"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11f)
            typeface = Typeface.DEFAULT_BOLD
            layoutParams = LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f)
        }
        bottomBar.addView(categoryTitleView)

        val delBtn = TextView(context).apply {
            text = "⌫"
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#F8FAFC"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 17f)
            setPadding(dp(18f), dp(3f), dp(18f), dp(3f))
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

        updateTabVisuals()
        renderActiveCategory()
    }

    fun setRecents(list: List<String>) {
        if (list.isNotEmpty()) {
            recentEmojis = list
        }
        if (activeTabIndex == 0) {
            renderActiveCategory()
        }
    }

    private fun cancelBackspace() {
        backspaceHeld = false
        mainHandler.removeCallbacks(backspaceRepeatRunnable)
    }

    override fun onDetachedFromWindow() {
        cancelBackspace()
        super.onDetachedFromWindow()
    }

    private fun updateTabVisuals() {
        val dpr = resources.displayMetrics.density
        for (i in tabViews.indices) {
            val active = (i == activeTabIndex)
            tabViews[i].background = if (active) {
                GradientDrawable().apply {
                    cornerRadius = 6f * dpr
                    setColor(Color.parseColor("#0C4A6E"))
                }
            } else {
                null
            }
            tabViews[i].alpha = if (active) 1f else 0.65f
        }
    }

    private fun renderActiveCategory() {
        val (title, emojis) = if (activeTabIndex == 0) {
            "RECENT" to recentEmojis
        } else {
            val cat = staticCategories[activeTabIndex - 1]
            cat.title.uppercase() to cat.emojis
        }
        categoryTitleView.text = title
        gridContainer.removeAllViews()

        val cols = 8
        var idx = 0
        while (idx < emojis.size) {
            val row = LinearLayout(context).apply {
                orientation = HORIZONTAL
                layoutParams = LayoutParams(LayoutParams.MATCH_PARENT, dp(42f))
            }
            for (c in 0 until cols) {
                val cell = TextView(context).apply {
                    gravity = Gravity.CENTER
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 23f)
                    layoutParams = LayoutParams(0, LayoutParams.MATCH_PARENT, 1f)
                }
                if (idx < emojis.size) {
                    val emoji = emojis[idx]
                    cell.text = emoji
                    cell.setOnClickListener {
                        performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                        callbacks?.onEmojiSelected(emoji)
                    }
                    idx++
                }
                row.addView(cell)
            }
            gridContainer.addView(row)
        }
        scrollView.post { scrollView.scrollTo(0, 0) }
    }
}
