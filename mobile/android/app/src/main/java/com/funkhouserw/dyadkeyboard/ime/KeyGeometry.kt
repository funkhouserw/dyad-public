package com.funkhouserw.dyadkeyboard.ime

import android.graphics.RectF
import com.funkhouserw.dyadkeyboard.store.LayoutKeyRect

enum class KeyboardLayoutMode {
    LETTERS,
    SYMBOLS,
    SYMBOLS_2,
    NUMPAD,
    PHONE_PAD
}

enum class SpecialKeyKind {
    LETTER,
    SHIFT,
    BACKSPACE,
    SYMBOLS_TOGGLE,
    SYMBOLS_PAGE_TOGGLE,
    EMOJI,
    SPACE,
    PERIOD,
    RETURN,
    SYMBOL_CHAR
}

data class KeySpec(
    val id: Int, // 0..25 for letters, -1 for non-letters
    val label: String,
    val displayLabel: String,
    val kind: SpecialKeyKind,
    val rectPx: RectF,
    val rectDp: LayoutKeyRect
)

class KeyGeometry(
    val viewWidthPx: Int,
    val viewHeightPx: Int,
    val density: Float
) {
    val letterKeys: List<KeySpec>
    val allLetterAndActionKeys: List<KeySpec>
    val symbolKeys: List<KeySpec>
    val symbol2Keys: List<KeySpec>
    val numpadKeys: List<KeySpec>
    val phonePadKeys: List<KeySpec>
    val keyWidthDp: Float
    val keyHeightDp: Float

    init {
        val dpr = if (density > 0f) density else 1f
        val w = viewWidthPx.toFloat().coerceAtLeast(1f)
        val h = viewHeightPx.toFloat().coerceAtLeast(1f)

        val sidePad = 4f * dpr
        val topPad = 8f * dpr
        val bottomPad = 8f * dpr
        val colGap = 4f * dpr
        val rowGap = 7f * dpr

        val contentW = (w - 2f * sidePad).coerceAtLeast(10f)
        val rowH = ((h - topPad - bottomPad - 3f * rowGap) / 4f).coerceAtLeast(10f)
        val keyW = (contentW - 9f * colGap) / 10f

        keyWidthDp = keyW / dpr
        keyHeightDp = rowH / dpr

        val letters = ArrayList<KeySpec>(26)
        val allKeys = ArrayList<KeySpec>(32)

        fun makeRectPx(x: Float, y: Float, kw: Float, kh: Float): RectF =
            RectF(x, y, x + kw, y + kh)

        fun makeRectDp(label: String, x: Float, y: Float, kw: Float, kh: Float): LayoutKeyRect =
            LayoutKeyRect(label, x / dpr, y / dpr, kw / dpr, kh / dpr)

        // Row 0: qwertyuiop
        val row0 = "qwertyuiop"
        val y0 = topPad
        for (i in row0.indices) {
            val ch = row0[i]
            val x = sidePad + i * (keyW + colGap)
            val spec = KeySpec(
                id = ch - 'a',
                label = ch.toString(),
                displayLabel = ch.toString(),
                kind = SpecialKeyKind.LETTER,
                rectPx = makeRectPx(x, y0, keyW, rowH),
                rectDp = makeRectDp(ch.toString(), x, y0, keyW, rowH)
            )
            letters.add(spec)
            allKeys.add(spec)
        }

        // Row 1: asdfghjkl (centered)
        val row1 = "asdfghjkl"
        val y1 = topPad + rowH + rowGap
        val row1W = row1.length * keyW + (row1.length - 1) * colGap
        val row1StartX = (w - row1W) * 0.5f
        for (i in row1.indices) {
            val ch = row1[i]
            val x = row1StartX + i * (keyW + colGap)
            val spec = KeySpec(
                id = ch - 'a',
                label = ch.toString(),
                displayLabel = ch.toString(),
                kind = SpecialKeyKind.LETTER,
                rectPx = makeRectPx(x, y1, keyW, rowH),
                rectDp = makeRectDp(ch.toString(), x, y1, keyW, rowH)
            )
            letters.add(spec)
            allKeys.add(spec)
        }

        // Row 2: shift + zxcvbnm + backspace
        val row2 = "zxcvbnm"
        val y2 = topPad + 2f * (rowH + rowGap)
        val letters2W = row2.length * keyW + (row2.length - 1) * colGap
        val row2StartX = (w - letters2W) * 0.5f
        val shiftW = (row2StartX - sidePad - colGap).coerceAtLeast(keyW * 1.1f)
        val backX = row2StartX + letters2W + colGap
        val backW = (w - sidePad - backX).coerceAtLeast(keyW * 1.1f)

        allKeys.add(
            KeySpec(
                id = -1,
                label = "shift",
                displayLabel = "⇧",
                kind = SpecialKeyKind.SHIFT,
                rectPx = makeRectPx(sidePad, y2, shiftW, rowH),
                rectDp = makeRectDp("shift", sidePad, y2, shiftW, rowH)
            )
        )

        for (i in row2.indices) {
            val ch = row2[i]
            val x = row2StartX + i * (keyW + colGap)
            val spec = KeySpec(
                id = ch - 'a',
                label = ch.toString(),
                displayLabel = ch.toString(),
                kind = SpecialKeyKind.LETTER,
                rectPx = makeRectPx(x, y2, keyW, rowH),
                rectDp = makeRectDp(ch.toString(), x, y2, keyW, rowH)
            )
            letters.add(spec)
            allKeys.add(spec)
        }

        allKeys.add(
            KeySpec(
                id = -1,
                label = "backspace",
                displayLabel = "⌫",
                kind = SpecialKeyKind.BACKSPACE,
                rectPx = makeRectPx(backX, y2, backW, rowH),
                rectDp = makeRectDp("backspace", backX, y2, backW, rowH)
            )
        )

        // Row 3: 123, emoji, space, period, return
        val y3 = topPad + 3f * (rowH + rowGap)
        val avail3 = contentW - 4f * colGap
        val symW = avail3 * 0.14f
        val emojiW = avail3 * 0.11f
        val spaceW = avail3 * 0.43f
        val periodW = avail3 * 0.13f
        val returnW = avail3 - symW - emojiW - spaceW - periodW

        var x3 = sidePad
        allKeys.add(
            KeySpec(
                id = -1,
                label = "123",
                displayLabel = "123",
                kind = SpecialKeyKind.SYMBOLS_TOGGLE,
                rectPx = makeRectPx(x3, y3, symW, rowH),
                rectDp = makeRectDp("123", x3, y3, symW, rowH)
            )
        )
        x3 += symW + colGap

        allKeys.add(
            KeySpec(
                id = -1,
                label = "emoji",
                displayLabel = "😊",
                kind = SpecialKeyKind.EMOJI,
                rectPx = makeRectPx(x3, y3, emojiW, rowH),
                rectDp = makeRectDp("emoji", x3, y3, emojiW, rowH)
            )
        )
        x3 += emojiW + colGap

        allKeys.add(
            KeySpec(
                id = -1,
                label = "space",
                displayLabel = "space",
                kind = SpecialKeyKind.SPACE,
                rectPx = makeRectPx(x3, y3, spaceW, rowH),
                rectDp = makeRectDp("space", x3, y3, spaceW, rowH)
            )
        )
        x3 += spaceW + colGap

        allKeys.add(
            KeySpec(
                id = -1,
                label = ".",
                displayLabel = ".",
                kind = SpecialKeyKind.PERIOD,
                rectPx = makeRectPx(x3, y3, periodW, rowH),
                rectDp = makeRectDp(".", x3, y3, periodW, rowH)
            )
        )
        x3 += periodW + colGap

        allKeys.add(
            KeySpec(
                id = -1,
                label = "return",
                displayLabel = "↵",
                kind = SpecialKeyKind.RETURN,
                rectPx = makeRectPx(x3, y3, returnW, rowH),
                rectDp = makeRectDp("return", x3, y3, returnW, rowH)
            )
        )

        letterKeys = letters
        allLetterAndActionKeys = allKeys

        // Symbols / numbers layer (Page 1: 1-0, core punctuation incl. _ and /, page toggle =\<)
        val syms = ArrayList<KeySpec>(34)
        val symRow0 = listOf("1", "2", "3", "4", "5", "6", "7", "8", "9", "0")
        for (i in symRow0.indices) {
            val s = symRow0[i]
            val x = sidePad + i * (keyW + colGap)
            syms.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(x, y0, keyW, rowH), makeRectDp(s, x, y0, keyW, rowH))
            )
        }
        val symRow1 = listOf("@", "#", "$", "_", "&", "-", "+", "(", ")", "/")
        for (i in symRow1.indices) {
            val s = symRow1[i]
            val x = sidePad + i * (keyW + colGap)
            syms.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(x, y1, keyW, rowH), makeRectDp(s, x, y1, keyW, rowH))
            )
        }
        syms.add(
            KeySpec(-1, "=\\<", "=\\<", SpecialKeyKind.SYMBOLS_PAGE_TOGGLE, makeRectPx(sidePad, y2, shiftW, rowH), makeRectDp("=\\<", sidePad, y2, shiftW, rowH))
        )
        val symRow2 = listOf("*", "\"", "'", ":", ";", "!", "?", ",")
        val s2Avail = (backX - colGap) - (sidePad + shiftW + colGap)
        val s2KeyW = (s2Avail - (symRow2.size - 1) * colGap) / symRow2.size
        var s2x = sidePad + shiftW + colGap
        for (s in symRow2) {
            syms.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(s2x, y2, s2KeyW, rowH), makeRectDp(s, s2x, y2, s2KeyW, rowH))
            )
            s2x += s2KeyW + colGap
        }
        syms.add(
            KeySpec(-1, "backspace", "⌫", SpecialKeyKind.BACKSPACE, makeRectPx(backX, y2, backW, rowH), makeRectDp("backspace", backX, y2, backW, rowH))
        )

        var sx3 = sidePad
        syms.add(KeySpec(-1, "ABC", "ABC", SpecialKeyKind.SYMBOLS_TOGGLE, makeRectPx(sx3, y3, symW, rowH), makeRectDp("ABC", sx3, y3, symW, rowH)))
        sx3 += symW + colGap
        syms.add(KeySpec(-1, "emoji", "😊", SpecialKeyKind.EMOJI, makeRectPx(sx3, y3, emojiW, rowH), makeRectDp("emoji", sx3, y3, emojiW, rowH)))
        sx3 += emojiW + colGap
        syms.add(KeySpec(-1, "space", "space", SpecialKeyKind.SPACE, makeRectPx(sx3, y3, spaceW, rowH), makeRectDp("space", sx3, y3, spaceW, rowH)))
        sx3 += spaceW + colGap
        syms.add(KeySpec(-1, ".", ".", SpecialKeyKind.PERIOD, makeRectPx(sx3, y3, periodW, rowH), makeRectDp(".", sx3, y3, periodW, rowH)))
        sx3 += periodW + colGap
        syms.add(KeySpec(-1, "return", "↵", SpecialKeyKind.RETURN, makeRectPx(sx3, y3, returnW, rowH), makeRectDp("return", sx3, y3, returnW, rowH)))

        symbolKeys = syms

        // Symbols layer (Page 2: brackets, slashes, comparisons, math, currency, %, Spanish punctuation)
        val syms2 = ArrayList<KeySpec>(33)
        val sym2Row0 = listOf("~", "`", "|", "^", "=", "{", "}", "\\", "<", ">")
        for (i in sym2Row0.indices) {
            val s = sym2Row0[i]
            val x = sidePad + i * (keyW + colGap)
            syms2.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(x, y0, keyW, rowH), makeRectDp(s, x, y0, keyW, rowH))
            )
        }
        val sym2Row1 = listOf("€", "£", "¥", "¢", "°", "•", "×", "÷", "[", "]")
        for (i in sym2Row1.indices) {
            val s = sym2Row1[i]
            val x = sidePad + i * (keyW + colGap)
            syms2.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(x, y1, keyW, rowH), makeRectDp(s, x, y1, keyW, rowH))
            )
        }
        syms2.add(
            KeySpec(-1, "123", "123", SpecialKeyKind.SYMBOLS_PAGE_TOGGLE, makeRectPx(sidePad, y2, shiftW, rowH), makeRectDp("123", sidePad, y2, shiftW, rowH))
        )
        val sym2Row2 = listOf("%", "©", "®", "™", "±", "¡", "¿")
        val s22Avail = (backX - colGap) - (sidePad + shiftW + colGap)
        val s22KeyW = (s22Avail - (sym2Row2.size - 1) * colGap) / sym2Row2.size
        var s22x = sidePad + shiftW + colGap
        for (s in sym2Row2) {
            syms2.add(
                KeySpec(-1, s, s, SpecialKeyKind.SYMBOL_CHAR, makeRectPx(s22x, y2, s22KeyW, rowH), makeRectDp(s, s22x, y2, s22KeyW, rowH))
            )
            s22x += s22KeyW + colGap
        }
        syms2.add(
            KeySpec(-1, "backspace", "⌫", SpecialKeyKind.BACKSPACE, makeRectPx(backX, y2, backW, rowH), makeRectDp("backspace", backX, y2, backW, rowH))
        )

        var sx23 = sidePad
        syms2.add(KeySpec(-1, "ABC", "ABC", SpecialKeyKind.SYMBOLS_TOGGLE, makeRectPx(sx23, y3, symW, rowH), makeRectDp("ABC", sx23, y3, symW, rowH)))
        sx23 += symW + colGap
        syms2.add(KeySpec(-1, "emoji", "😊", SpecialKeyKind.EMOJI, makeRectPx(sx23, y3, emojiW, rowH), makeRectDp("emoji", sx23, y3, emojiW, rowH)))
        sx23 += emojiW + colGap
        syms2.add(KeySpec(-1, "space", "space", SpecialKeyKind.SPACE, makeRectPx(sx23, y3, spaceW, rowH), makeRectDp("space", sx23, y3, spaceW, rowH)))
        sx23 += spaceW + colGap
        syms2.add(KeySpec(-1, ".", ".", SpecialKeyKind.PERIOD, makeRectPx(sx23, y3, periodW, rowH), makeRectDp(".", sx23, y3, periodW, rowH)))
        sx23 += periodW + colGap
        syms2.add(KeySpec(-1, "return", "↵", SpecialKeyKind.RETURN, makeRectPx(sx23, y3, returnW, rowH), makeRectDp("return", sx23, y3, returnW, rowH)))

        symbol2Keys = syms2

        // Dedicated 4x5 numeric & phone pad layers (reusing identical outer bounds and row heights)
        val avail5 = contentW - 4f * colGap
        val colWidths = floatArrayOf(
            avail5 * 0.15f,
            avail5 * 0.22f,
            avail5 * 0.22f,
            avail5 * 0.22f,
            avail5 - (avail5 * 0.15f + avail5 * 0.22f * 3f)
        )
        val rowYs = floatArrayOf(y0, y1, y2, y3)

        fun buildGrid(rows: List<List<Triple<String, String, SpecialKeyKind>>>): List<KeySpec> {
            val out = ArrayList<KeySpec>(20)
            for (r in rows.indices) {
                var cx = sidePad
                val ry = rowYs[r]
                val cols = rows[r]
                for (c in cols.indices) {
                    val (label, display, kind) = cols[c]
                    val cw = colWidths[c]
                    out.add(
                        KeySpec(-1, label, display, kind, makeRectPx(cx, ry, cw, rowH), makeRectDp(label, cx, ry, cw, rowH))
                    )
                    cx += cw + colGap
                }
            }
            return out
        }

        numpadKeys = buildGrid(
            listOf(
                listOf(
                    Triple("-", "-", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("1", "1", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("2", "2", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("3", "3", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("backspace", "⌫", SpecialKeyKind.BACKSPACE)
                ),
                listOf(
                    Triple("+", "+", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("4", "4", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("5", "5", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("6", "6", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("space", "␣", SpecialKeyKind.SPACE)
                ),
                listOf(
                    Triple("/", "/", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("7", "7", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("8", "8", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("9", "9", SpecialKeyKind.SYMBOL_CHAR),
                    Triple(":", ":", SpecialKeyKind.SYMBOL_CHAR)
                ),
                listOf(
                    Triple("ABC", "ABC", SpecialKeyKind.SYMBOLS_TOGGLE),
                    Triple(".", ".", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("0", "0", SpecialKeyKind.SYMBOL_CHAR),
                    Triple(",", ",", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("return", "↵", SpecialKeyKind.RETURN)
                )
            )
        )

        phonePadKeys = buildGrid(
            listOf(
                listOf(
                    Triple("(", "(", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("1", "1", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("2", "2", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("3", "3", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("backspace", "⌫", SpecialKeyKind.BACKSPACE)
                ),
                listOf(
                    Triple(")", ")", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("4", "4", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("5", "5", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("6", "6", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("space", "␣", SpecialKeyKind.SPACE)
                ),
                listOf(
                    Triple("-", "-", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("7", "7", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("8", "8", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("9", "9", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("+", "+", SpecialKeyKind.SYMBOL_CHAR)
                ),
                listOf(
                    Triple("ABC", "ABC", SpecialKeyKind.SYMBOLS_TOGGLE),
                    Triple("*", "*", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("0", "0", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("#", "#", SpecialKeyKind.SYMBOL_CHAR),
                    Triple("return", "↵", SpecialKeyKind.RETURN)
                )
            )
        )
    }

    fun keysForMode(mode: KeyboardLayoutMode): List<KeySpec> = when (mode) {
        KeyboardLayoutMode.LETTERS -> allLetterAndActionKeys
        KeyboardLayoutMode.SYMBOLS -> symbolKeys
        KeyboardLayoutMode.SYMBOLS_2 -> symbol2Keys
        KeyboardLayoutMode.NUMPAD -> numpadKeys
        KeyboardLayoutMode.PHONE_PAD -> phonePadKeys
    }

    fun hitTest(xPx: Float, yPx: Float, symbolsMode: Boolean): KeySpec? =
        hitTest(xPx, yPx, if (symbolsMode) KeyboardLayoutMode.SYMBOLS else KeyboardLayoutMode.LETTERS)

    fun hitTest(xPx: Float, yPx: Float, mode: KeyboardLayoutMode): KeySpec? {
        val list = keysForMode(mode)
        for (k in list) {
            if (k.rectPx.contains(xPx, yPx)) return k
        }
        // Fallback to closest key within 8dp margin
        val maxDist = 12f * density
        var best: KeySpec? = null
        var bestD = maxDist * maxDist
        for (k in list) {
            val dx = when {
                xPx < k.rectPx.left -> k.rectPx.left - xPx
                xPx > k.rectPx.right -> xPx - k.rectPx.right
                else -> 0f
            }
            val dy = when {
                yPx < k.rectPx.top -> k.rectPx.top - yPx
                yPx > k.rectPx.bottom -> yPx - k.rectPx.bottom
                else -> 0f
            }
            val d2 = dx * dx + dy * dy
            if (d2 < bestD) {
                bestD = d2
                best = k
            }
        }
        return best
    }
}
