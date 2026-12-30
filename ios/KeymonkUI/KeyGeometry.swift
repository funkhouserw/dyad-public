import CoreGraphics
import Foundation

// Key layouts. Proportions and key sets mirror the Android keyboard (KeyGeometry.kt) so both
// platforms show the same keys in the same places.

public enum KeyboardLayoutMode: Sendable {
    case letters
    case symbols
    case symbols2
    case numpad
    case phonePad
}

public enum KeyKind: Sendable {
    case letter
    case shift
    case backspace
    case symbolsToggle
    case symbolsPageToggle
    case emoji
    case globe
    case space
    case period
    case returnKey
    case symbolChar
}

public struct KeyLayoutItem: Equatable, Sendable {
    public let id: String
    public let label: String
    public let displayLabel: String
    public let rect: CGRect
    /// 0..25 corresponding to 'a'..'z' for letter keys, nil otherwise.
    public let letterIndex: UInt8?
    public let kind: KeyKind

    public var isLetter: Bool { kind == .letter }
}

public struct KeyLayout: Equatable, Sendable {
    public let width: CGFloat
    public let height: CGFloat
    public let keyWidth: CGFloat
    public let keyHeight: CGFloat
    public let letterModeItems: [KeyLayoutItem]
    public let symbolItems: [KeyLayoutItem]
    public let symbol2Items: [KeyLayoutItem]
    public let numpadItems: [KeyLayoutItem]
    public let phonePadItems: [KeyLayoutItem]
    /// The 26 letter keys ordered a..z.
    public let letterItems: [KeyLayoutItem]

    public func items(for mode: KeyboardLayoutMode) -> [KeyLayoutItem] {
        switch mode {
        case .letters: return letterModeItems
        case .symbols: return symbolItems
        case .symbols2: return symbol2Items
        case .numpad: return numpadItems
        case .phonePad: return phonePadItems
        }
    }

    public static func generate(width: CGFloat, height: CGFloat, includeGlobe: Bool = false) -> KeyLayout {
        let w = max(200.0, width)
        let h = max(120.0, height)

        let sidePad: CGFloat = 4
        let topPad: CGFloat = 8
        let bottomPad: CGFloat = 8
        let colGap: CGFloat = 4
        let rowGap: CGFloat = 7

        let contentW = max(10, w - 2 * sidePad)
        let rowH = max(10, (h - topPad - bottomPad - 3 * rowGap) / 4)
        let keyW = (contentW - 9 * colGap) / 10

        let y0 = topPad
        let y1 = topPad + rowH + rowGap
        let y2 = topPad + 2 * (rowH + rowGap)
        let y3 = topPad + 3 * (rowH + rowGap)

        func key(_ label: String, _ display: String, _ kind: KeyKind, _ x: CGFloat, _ y: CGFloat, _ kw: CGFloat) -> KeyLayoutItem {
            var idx: UInt8?
            if kind == .letter, let a = label.unicodeScalars.first?.value {
                idx = UInt8(a - 97)
            }
            return KeyLayoutItem(
                id: label, label: label, displayLabel: display,
                rect: CGRect(x: x, y: y, width: kw, height: rowH),
                letterIndex: idx, kind: kind)
        }

        // ---- Letters ----
        var letters: [KeyLayoutItem] = []
        var all: [KeyLayoutItem] = []
        for (i, ch) in "qwertyuiop".enumerated() {
            let k = key(String(ch), String(ch), .letter, sidePad + CGFloat(i) * (keyW + colGap), y0, keyW)
            letters.append(k)
            all.append(k)
        }
        let row1W = 9 * keyW + 8 * colGap
        let row1X = (w - row1W) * 0.5
        for (i, ch) in "asdfghjkl".enumerated() {
            let k = key(String(ch), String(ch), .letter, row1X + CGFloat(i) * (keyW + colGap), y1, keyW)
            letters.append(k)
            all.append(k)
        }
        let row2W = 7 * keyW + 6 * colGap
        let row2X = (w - row2W) * 0.5
        let shiftW = max(keyW * 1.1, row2X - sidePad - colGap)
        let backX = row2X + row2W + colGap
        let backW = max(keyW * 1.1, w - sidePad - backX)
        all.append(key("shift", "⇧", .shift, sidePad, y2, shiftW))
        for (i, ch) in "zxcvbnm".enumerated() {
            let k = key(String(ch), String(ch), .letter, row2X + CGFloat(i) * (keyW + colGap), y2, keyW)
            letters.append(k)
            all.append(k)
        }
        all.append(key("backspace", "⌫", .backspace, backX, y2, backW))

        // Bottom row, shared by the letter and symbol layers.
        func bottomRow(toggleLabel: String) -> [KeyLayoutItem] {
            let gaps: CGFloat = includeGlobe ? 5 : 4
            let avail = contentW - gaps * colGap
            let symW = avail * (includeGlobe ? 0.13 : 0.14)
            let globeW = includeGlobe ? avail * 0.10 : 0
            let emojiW = avail * (includeGlobe ? 0.10 : 0.11)
            let spaceW = avail * (includeGlobe ? 0.36 : 0.43)
            let periodW = avail * (includeGlobe ? 0.12 : 0.13)
            let returnW = avail - symW - globeW - emojiW - spaceW - periodW
            var out: [KeyLayoutItem] = []
            var x = sidePad
            out.append(key(toggleLabel, toggleLabel, .symbolsToggle, x, y3, symW))
            x += symW + colGap
            if includeGlobe {
                out.append(key("globe", "🌐", .globe, x, y3, globeW))
                x += globeW + colGap
            }
            out.append(key("emoji", "😊", .emoji, x, y3, emojiW))
            x += emojiW + colGap
            out.append(key("space", "space", .space, x, y3, spaceW))
            x += spaceW + colGap
            out.append(key(".", ".", .period, x, y3, periodW))
            x += periodW + colGap
            out.append(key("return", "↵", .returnKey, x, y3, returnW))
            return out
        }
        all.append(contentsOf: bottomRow(toggleLabel: "123"))

        // ---- Symbol pages ----
        func symbolPage(row0: [String], row1: [String], row2: [String], pageLabel: String) -> [KeyLayoutItem] {
            var out: [KeyLayoutItem] = []
            for (i, s) in row0.enumerated() {
                out.append(key(s, s, .symbolChar, sidePad + CGFloat(i) * (keyW + colGap), y0, keyW))
            }
            for (i, s) in row1.enumerated() {
                out.append(key(s, s, .symbolChar, sidePad + CGFloat(i) * (keyW + colGap), y1, keyW))
            }
            out.append(key(pageLabel, pageLabel, .symbolsPageToggle, sidePad, y2, shiftW))
            let avail = (backX - colGap) - (sidePad + shiftW + colGap)
            let kw = (avail - CGFloat(row2.count - 1) * colGap) / CGFloat(row2.count)
            var x = sidePad + shiftW + colGap
            for s in row2 {
                out.append(key(s, s, .symbolChar, x, y2, kw))
                x += kw + colGap
            }
            out.append(key("backspace", "⌫", .backspace, backX, y2, backW))
            out.append(contentsOf: bottomRow(toggleLabel: "ABC"))
            return out
        }
        let syms = symbolPage(
            row0: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
            row1: ["@", "#", "$", "_", "&", "-", "+", "(", ")", "/"],
            row2: ["*", "\"", "'", ":", ";", "!", "?", ","],
            pageLabel: "=\\<")
        let syms2 = symbolPage(
            row0: ["~", "`", "|", "^", "=", "{", "}", "\\", "<", ">"],
            row1: ["€", "£", "¥", "¢", "°", "•", "×", "÷", "[", "]"],
            row2: ["%", "©", "®", "™", "±", "¡", "¿"],
            pageLabel: "123")

        // ---- Number and phone pads (4 rows x 5 columns) ----
        let avail5 = contentW - 4 * colGap
        let colW: [CGFloat] = [avail5 * 0.15, avail5 * 0.22, avail5 * 0.22, avail5 * 0.22, avail5 - (avail5 * 0.15 + avail5 * 0.66)]
        let rowYs = [y0, y1, y2, y3]
        func grid(_ rows: [[(String, String, KeyKind)]]) -> [KeyLayoutItem] {
            var out: [KeyLayoutItem] = []
            for (r, cols) in rows.enumerated() {
                var x = sidePad
                for (c, spec) in cols.enumerated() {
                    out.append(key(spec.0, spec.1, spec.2, x, rowYs[r], colW[c]))
                    x += colW[c] + colGap
                }
            }
            return out
        }
        func ch(_ s: String) -> (String, String, KeyKind) { (s, s, .symbolChar) }
        let numpad = grid([
            [ch("-"), ch("1"), ch("2"), ch("3"), ("backspace", "⌫", .backspace)],
            [ch("+"), ch("4"), ch("5"), ch("6"), ("space", "␣", .space)],
            [ch("/"), ch("7"), ch("8"), ch("9"), ch(":")],
            [("ABC", "ABC", .symbolsToggle), ch("."), ch("0"), ch(","), ("return", "↵", .returnKey)],
        ])
        let phonePad = grid([
            [ch("("), ch("1"), ch("2"), ch("3"), ("backspace", "⌫", .backspace)],
            [ch(")"), ch("4"), ch("5"), ch("6"), ("space", "␣", .space)],
            [ch("-"), ch("7"), ch("8"), ch("9"), ch("+")],
            [("ABC", "ABC", .symbolsToggle), ch("*"), ch("0"), ch("#"), ("return", "↵", .returnKey)],
        ])

        return KeyLayout(
            width: w, height: h, keyWidth: keyW, keyHeight: rowH,
            letterModeItems: all, symbolItems: syms, symbol2Items: syms2,
            numpadItems: numpad, phonePadItems: phonePad,
            letterItems: letters.sorted { ($0.letterIndex ?? 0) < ($1.letterIndex ?? 0) })
    }

    public var letterKeyRecords: [KeyRectRecord] {
        letterModeItems.filter { $0.isLetter }.map {
            KeyRectRecord(
                label: $0.label,
                x: Float($0.rect.origin.x), y: Float($0.rect.origin.y),
                w: Float($0.rect.size.width), h: Float($0.rect.size.height))
        }
    }

    /// Returns 26 tuples ordered by key_id 0..25 ('a'..'z') for bridging to km_key_rect_t.
    public var cLetterTuples: [(keyId: UInt8, x: Float, y: Float, w: Float, h: Float)] {
        letterItems.compactMap { item in
            guard let idx = item.letterIndex else { return nil }
            return (
                keyId: idx,
                x: Float(item.rect.origin.x), y: Float(item.rect.origin.y),
                w: Float(item.rect.size.width), h: Float(item.rect.size.height))
        }
    }

    /// The key under a point, or the nearest one within 12 pt when the point falls in a gap.
    public func hitTest(_ point: CGPoint, mode: KeyboardLayoutMode) -> KeyLayoutItem? {
        let list = items(for: mode)
        if let exact = list.first(where: { $0.rect.contains(point) }) {
            return exact
        }
        var best: KeyLayoutItem?
        var bestD2: CGFloat = 12 * 12
        for item in list {
            let cx = min(max(point.x, item.rect.minX), item.rect.maxX)
            let cy = min(max(point.y, item.rect.minY), item.rect.maxY)
            let d2 = (point.x - cx) * (point.x - cx) + (point.y - cy) * (point.y - cy)
            if d2 < bestD2 {
                bestD2 = d2
                best = item
            }
        }
        return best
    }
}
