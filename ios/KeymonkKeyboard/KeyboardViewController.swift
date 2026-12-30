import Darwin
import KeymonkUI
import UIKit

// The iOS keyboard. Typing rules mirror the Android IME (DyadKeyboardIME.kt): the same commit,
// spacing, capitalisation, punctuation, recall and learning behaviour, expressed through
// UITextDocumentProxy instead of InputConnection.

public final class KeyboardViewController: UIInputViewController, KeyboardCanvasDelegate, EmojiPickerDelegate {
    private let store = AppGroupStore.shared
    private let canvasView = KeyboardCanvasView()
    private let emojiPicker = EmojiPickerView()
    private let barView = UIView()
    private let langChip = UIButton(type: .custom)
    private let candidateScroll = UIScrollView()
    private let candidateStack = UIStackView()
    private var heightConstraint: NSLayoutConstraint?

    private var engine: OpaquePointer?
    private var prefs = KeyboardPrefs()
    private var knownParamsVersion = -1
    private var activeLanguage = "en"
    private var cachedExpansions: [String: String] = [:]
    private var personalCommitsSinceSave = 0

    // Typing state (names match the Android IME).
    private var currentCandidates: [String] = []
    private var isComposingWord = false
    private var lastComposingText = ""
    private var pendingAutoSpace = false
    private var lastCommittedWord = ""
    private var lastCommittedHasSpace = false
    private var lastSpaceTapMs: Double = 0
    private var lastEditMs: Double = 0
    private var isUriField = false
    private var isSensitiveField = false
    private var forgotBannerWork: DispatchWorkItem?

    private struct RecallTarget {
        let word: String
        let beforeLen: Int
        let afterLen: Int
    }
    private var recallTarget: RecallTarget?
    private var recentWordCandidates: [String: [String]] = [:]
    private var recentWordOrder: [String] = []

    // What the text around the cursor looked like after our own last edit, to tell the user moving
    // the cursor apart from the host app echoing our edit back.
    private var lastKnownBefore: String?
    private var lastKnownAfter: String?
    private var lastTraitSignature = ""

    // Practice recording.
    private var activeCollection: ActiveCollectionState?
    private var promptEvents: [TouchEventRecord] = []
    private var promptStartMs: Double?

    private static let barHeight: CGFloat = 44

    deinit {
        if let engine {
            km_engine_destroy(engine)
        }
        CFNotificationCenterRemoveEveryObserver(
            CFNotificationCenterGetDarwinNotifyCenter(), Unmanaged.passUnretained(self).toOpaque())
    }

    // MARK: - Lifecycle

    public override func viewDidLoad() {
        super.viewDidLoad()
        engine = km_engine_create()
        activeLanguage = Self.normalizeLanguage(UserDefaults.standard.string(forKey: "activeLanguage"))
        setupUI()
        loadLanguage(activeLanguage)
        applySharedSettings()
        observeHostChanges()
        syncActivePromptState(allowFlush: false)
    }

    public override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        // The field's text is not always readable while the keyboard is still appearing.
        for delay in [0.4, 1.2, 2.5] {
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in self?.applySharedSettings() }
        }
    }

    public override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        checkParamsVersionReload()
        syncActivePromptState(allowFlush: true)
        applySharedSettings()
        if let engine {
            store.writeHeartbeat(KeyboardHeartbeat(
                trie_word_count: Int(km_engine_trie_word_count(engine)),
                last_seen_unix: Date().timeIntervalSince1970))
        }
        canvasView.includeGlobeKey = needsInputModeSwitchKey
        startInput()
    }

    public override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        canvasView.cancelTimers()
        canvasView.clearPendingStrokes()
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        recallTarget = nil
        showEmojiPicker(false)
        savePersonalLMIfNeeded(force: true)
        syncActivePromptState(allowFlush: true)
    }

    public override func textDidChange(_ textInput: UITextInput?) {
        super.textDidChange(textInput)
        deliverLearnedWordsIfRequested()
        if traitSignature() != lastTraitSignature {
            startInput()
        } else {
            handleExternalChange()
        }
    }

    public override func selectionDidChange(_ textInput: UITextInput?) {
        super.selectionDidChange(textInput)
        handleExternalChange()
    }

    public override func didReceiveMemoryWarning() {
        super.didReceiveMemoryWarning()
        recentWordCandidates.removeAll()
        recentWordOrder.removeAll()
    }

    // MARK: - UI

    private func setupUI() {
        view.backgroundColor = UIColor(red: 0.06, green: 0.09, blue: 0.16, alpha: 1)
        // Needed when the app hosts this controller for its practice field; harmless in the extension.
        inputView?.allowsSelfSizing = true
        let hc = view.heightAnchor.constraint(equalToConstant: Self.barHeight + CGFloat(prefs.keyboardHeightDp))
        hc.priority = .defaultHigh
        hc.isActive = true
        heightConstraint = hc

        barView.backgroundColor = UIColor(red: 0.04, green: 0.06, blue: 0.11, alpha: 1)
        barView.translatesAutoresizingMaskIntoConstraints = false

        langChip.titleLabel?.font = .systemFont(ofSize: 12, weight: .bold)
        langChip.setTitleColor(UIColor(white: 0.75, alpha: 1), for: .normal)
        langChip.backgroundColor = UIColor(red: 0.12, green: 0.16, blue: 0.23, alpha: 1)
        langChip.layer.cornerRadius = 6
        langChip.translatesAutoresizingMaskIntoConstraints = false
        langChip.addTarget(self, action: #selector(cycleLanguage), for: .touchUpInside)

        candidateScroll.showsHorizontalScrollIndicator = false
        candidateScroll.translatesAutoresizingMaskIntoConstraints = false
        candidateScroll.delaysContentTouches = false
        if #available(iOS 26.0, *) {
            // The system's scroll-edge effect blurs content near a scroll view's edges; in a
            // 32 pt tall strip that is all of it.
            candidateScroll.topEdgeEffect.isHidden = true
            candidateScroll.bottomEdgeEffect.isHidden = true
            candidateScroll.leftEdgeEffect.isHidden = true
            candidateScroll.rightEdgeEffect.isHidden = true
        }
        candidateStack.axis = .horizontal
        candidateStack.spacing = 4
        candidateStack.translatesAutoresizingMaskIntoConstraints = false
        candidateScroll.addSubview(candidateStack)
        barView.addSubview(langChip)
        barView.addSubview(candidateScroll)

        canvasView.translatesAutoresizingMaskIntoConstraints = false
        canvasView.delegate = self
        emojiPicker.translatesAutoresizingMaskIntoConstraints = false
        emojiPicker.delegate = self
        emojiPicker.isHidden = true

        view.addSubview(barView)
        view.addSubview(canvasView)
        view.addSubview(emojiPicker)
        NSLayoutConstraint.activate([
            barView.topAnchor.constraint(equalTo: view.topAnchor),
            barView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            barView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            barView.heightAnchor.constraint(equalToConstant: Self.barHeight),

            langChip.leadingAnchor.constraint(equalTo: barView.leadingAnchor, constant: 6),
            langChip.centerYAnchor.constraint(equalTo: barView.centerYAnchor),
            langChip.widthAnchor.constraint(equalToConstant: 34),
            langChip.heightAnchor.constraint(equalToConstant: 30),

            candidateScroll.leadingAnchor.constraint(equalTo: langChip.trailingAnchor, constant: 6),
            candidateScroll.trailingAnchor.constraint(equalTo: barView.trailingAnchor, constant: -4),
            candidateScroll.topAnchor.constraint(equalTo: barView.topAnchor, constant: 6),
            candidateScroll.bottomAnchor.constraint(equalTo: barView.bottomAnchor, constant: -6),
            candidateStack.leadingAnchor.constraint(equalTo: candidateScroll.contentLayoutGuide.leadingAnchor),
            candidateStack.trailingAnchor.constraint(equalTo: candidateScroll.contentLayoutGuide.trailingAnchor),
            candidateStack.topAnchor.constraint(equalTo: candidateScroll.contentLayoutGuide.topAnchor),
            candidateStack.bottomAnchor.constraint(equalTo: candidateScroll.contentLayoutGuide.bottomAnchor),
            candidateStack.heightAnchor.constraint(equalTo: candidateScroll.frameLayoutGuide.heightAnchor),

            canvasView.topAnchor.constraint(equalTo: barView.bottomAnchor),
            canvasView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            canvasView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            canvasView.bottomAnchor.constraint(equalTo: view.bottomAnchor),

            emojiPicker.topAnchor.constraint(equalTo: barView.bottomAnchor),
            emojiPicker.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            emojiPicker.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            emojiPicker.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
        updateLangChip()
    }

    private func updateLangChip() {
        langChip.setTitle(activeLanguage.uppercased(), for: .normal)
    }

    // MARK: - Engine, language, settings

    /// The word lists and language models ship inside the keyboard extension. The host app also
    /// runs this controller (for the practice field), and finds them in its embedded extension.
    private static let resourceBundle: Bundle = {
        let own = Bundle(for: KeyboardViewController.self)
        if own.bundleURL.pathExtension == "appex" { return own }
        if let plugins = own.builtInPlugInsURL,
           let appex = Bundle(url: plugins.appendingPathComponent("KeymonkKeyboard.appex")) {
            return appex
        }
        return own
    }()

    private func resourcePath(_ name: String, _ ext: String) -> String? {
        Self.resourceBundle.path(forResource: name, ofType: ext)
    }

    private static func normalizeLanguage(_ raw: String?) -> String {
        let l = (raw ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        if l.hasPrefix("pt") { return "pt" }
        if l.hasPrefix("de") { return "de" }
        return "en"
    }

    private func personalLMPath(_ lang: String) -> String {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSTemporaryDirectory())
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("personal_lm_\(lang).tsv").path
    }

    private func loadLanguage(_ lang: String) {
        guard let engine else { return }
        if let trie = resourcePath("lexicon_\(lang)", "trie") ?? resourcePath("lexicon_en", "trie") {
            _ = trie.withCString { km_engine_load_trie(engine, $0) }
        }
        if let lm = resourcePath("lm_\(lang)", "binary") {
            var loadMs = 0.0
            var err = [CChar](repeating: 0, count: 128)
            _ = lm.withCString { km_engine_load_kenlm_lazy(engine, 0, $0, &loadMs, &err, Int32(err.count)) }
        } else {
            km_engine_unload_kenlm(engine, 0)
        }
        km_engine_clear_personal_lm(engine)
        _ = personalLMPath(lang).withCString { km_engine_load_personal_lm(engine, $0) }
        pushLayoutToCore()
    }

    @objc private func cycleLanguage() {
        guard !canvasView.hasActiveTouches else { return }
        savePersonalLMIfNeeded(force: true)
        let order = ["en", "pt", "de"]
        let next = order[((order.firstIndex(of: activeLanguage) ?? 0) + 1) % order.count]
        activeLanguage = next
        UserDefaults.standard.set(next, forKey: "activeLanguage")
        canvasView.clearPendingStrokes()
        finishComposing()
        loadLanguage(next)
        updateLangChip()
        setCandidates([])
    }

    private func checkParamsVersionReload() {
        let latest = store.readParamsVersion()
        if knownParamsVersion != latest {
            knownParamsVersion = latest
            cachedExpansions = Self.parseExpansions(store.readExpansionsTSV())
        }
    }

    private static func parseExpansions(_ tsv: String) -> [String: String] {
        var out: [String: String] = [:]
        for line in tsv.split(whereSeparator: \.isNewline) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            guard !trimmed.isEmpty, !trimmed.hasPrefix("#"), let tab = trimmed.firstIndex(of: "\t") else { continue }
            let key = trimmed[..<tab].trimmingCharacters(in: .whitespaces).lowercased()
            let value = trimmed[trimmed.index(after: tab)...].trimmingCharacters(in: .whitespaces)
            if !key.isEmpty, !value.isEmpty { out[key] = value }
        }
        return out
    }

    /// The host app (a separate process) posts this when the prompt, preferences or calibration change.
    private func observeHostChanges() {
        CFNotificationCenterAddObserver(
            CFNotificationCenterGetDarwinNotifyCenter(),
            Unmanaged.passUnretained(self).toOpaque(),
            { _, observer, _, _, _ in
                guard let observer else { return }
                let vc = Unmanaged<KeyboardViewController>.fromOpaque(observer).takeUnretainedValue()
                DispatchQueue.main.async {
                    vc.syncActivePromptState(allowFlush: true)
                    vc.applySharedSettings()
                    vc.checkParamsVersionReload()
                }
            },
            SharedNotification.hostChanged as CFString,
            nil,
            .deliverImmediately
        )
    }

    /// Preferences set in the host app, plus touch calibration (learned from practice, or a default
    /// for the chosen hand).
    private func applySharedSettings() {
        prefs = store.readPrefs()
        canvasView.autoCommitDelayMs = prefs.autoCommitDelayMs
        canvasView.autoCommitEnabled = prefs.autoCommitDelayMs > 0
        canvasView.hapticsEnabled = prefs.hapticsEnabled
        heightConstraint?.constant = Self.barHeight + CGFloat(min(max(prefs.keyboardHeightDp, 180), 340))
        forgetLearnedWordsIfRequested()
        deliverLearnedWordsIfRequested()

        guard let engine else { return }
        let leftKeys = Set("qwertasdfgzxcvb")
        func perKey(_ left: Float, _ right: Float) -> [Float] {
            (0..<26).map { leftKeys.contains(Character(UnicodeScalar(UInt8(97 + $0)))) ? left : right }
        }
        // Training the user applied wins over the presets.
        if let cal = store.readUserCalibration() {
            _ = km_engine_set_calibration(engine, cal.dx_norm, cal.dy_norm, cal.sigma_x_scale, cal.sigma_y_scale)
            return
        }
        switch prefs.handedness {
        case "right":
            _ = km_engine_set_calibration(engine, perKey(0.04, 0.10), perKey(-0.05, 0.0), 1.10, 0.80)
        case "neutral":
            _ = km_engine_set_calibration(engine, nil, nil, 1.0, 0.85)
        default:
            _ = km_engine_set_calibration(engine, perKey(-0.10, -0.04), perKey(0.0, -0.05), 1.10, 0.80)
        }
    }

    private func pushLayoutToCore() {
        guard let engine else { return }
        let tuples = canvasView.keyLayout.cLetterTuples
        guard tuples.count == 26 else { return }
        let rects = tuples.map { km_key_rect_t(key_id: $0.keyId, x: $0.x, y: $0.y, w: $0.w, h: $0.h) }
        _ = km_engine_set_layout(engine, rects, Int32(rects.count))
    }

    // MARK: - Field setup

    private func traitSignature() -> String {
        let p = textDocumentProxy
        return "\(p.keyboardType?.rawValue ?? 0)|\(p.returnKeyType?.rawValue ?? 0)|\(p.autocapitalizationType?.rawValue ?? 0)|\((p.textContentType ?? nil)?.rawValue ?? "")"
    }

    /// Called when the keyboard appears or the focused field changes (Android: onStartInputView).
    private func startInput() {
        lastTraitSignature = traitSignature()
        let p = textDocumentProxy
        let kType = p.keyboardType ?? .default
        let cType: UITextContentType? = p.textContentType ?? nil

        let numericMode: KeyboardLayoutMode
        var startInNumeric = false
        switch kType {
        case .phonePad, .namePhonePad:
            numericMode = .phonePad
            startInNumeric = (kType == .phonePad)
        case .numberPad, .decimalPad, .asciiCapableNumberPad:
            numericMode = .numpad
            startInNumeric = true
        default:
            numericMode = .symbols
            startInNumeric = (kType == .numbersAndPunctuation)
        }

        isUriField = (kType == .URL) || cType == .URL
        let isEmail = (kType == .emailAddress) || cType == .emailAddress
        let isCredential = cType == .username || cType == .password || cType == .newPassword || cType == .oneTimeCode
        isSensitiveField = isUriField || isEmail || isCredential

        canvasView.cancelTimers()
        canvasView.literalMode = startInNumeric || isEmail || isCredential
        canvasView.preferredNumericMode = numericMode
        canvasView.layoutMode = startInNumeric ? numericMode : .letters
        canvasView.returnKeyLabel = Self.returnLabel(p.returnKeyType ?? .default)
        canvasView.shiftState = .off
        canvasView.clearPendingStrokes()

        lastCommittedWord = ""
        lastCommittedHasSpace = false
        isComposingWord = false
        lastComposingText = ""
        pendingAutoSpace = false
        lastSpaceTapMs = 0
        recentWordCandidates.removeAll()
        recentWordOrder.removeAll()
        recallTarget = nil
        showEmojiPicker(false)
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    private static func returnLabel(_ type: UIReturnKeyType) -> String {
        switch type {
        case .search, .google, .yahoo: return "🔍"
        case .go: return "Go"
        case .send: return "➤"
        case .next: return "Next"
        case .done: return "Done"
        case .join: return "Join"
        case .route: return "Route"
        default: return "↵"
        }
    }

    // MARK: - Text helpers

    private var nowMs: Double { ProcessInfo.processInfo.systemUptime * 1000.0 }

    private func before(_ n: Int) -> String {
        String((textDocumentProxy.documentContextBeforeInput ?? "").suffix(n))
    }

    private func after(_ n: Int) -> String {
        String((textDocumentProxy.documentContextAfterInput ?? "").prefix(n))
    }

    private func deleteBackward(_ count: Int) {
        guard count > 0 else { return }
        for _ in 0..<count { textDocumentProxy.deleteBackward() }
    }

    private func insert(_ text: String) {
        textDocumentProxy.insertText(text)
        lastEditMs = nowMs
    }

    private func setComposing(_ text: String) {
        textDocumentProxy.setMarkedText(text, selectedRange: NSRange(location: (text as NSString).length, length: 0))
        isComposingWord = !text.isEmpty
        lastComposingText = text
        lastEditMs = nowMs
    }

    /// Leaves any in-progress preview text in the field as ordinary text.
    private func finishComposing() {
        if isComposingWord { textDocumentProxy.unmarkText() }
        isComposingWord = false
        lastComposingText = ""
    }

    /// Removes any in-progress preview text from the field.
    private func discardComposing() {
        if isComposingWord {
            textDocumentProxy.setMarkedText("", selectedRange: NSRange(location: 0, length: 0))
            textDocumentProxy.unmarkText()
            lastEditMs = nowMs
        }
        isComposingWord = false
        lastComposingText = ""
    }

    private func rememberContext() {
        lastKnownBefore = textDocumentProxy.documentContextBeforeInput
        lastKnownAfter = textDocumentProxy.documentContextAfterInput
    }

    private static func isWordChar(_ ch: Character) -> Bool {
        ch.isLetter || ch == "'" || ch == "\u{2019}"
    }

    /// The two words before the cursor in the current sentence, for the language model.
    private func extractContext() -> (prev1: String?, prev2: String?) {
        var raw = before(80)
        if isComposingWord, !lastComposingText.isEmpty, raw.hasSuffix(lastComposingText) {
            raw = String(raw.dropLast(lastComposingText.count))
        }
        guard !raw.isEmpty else { return (nil, nil) }
        if let cut = raw.lastIndex(where: { ".?!\n;".contains($0) }) {
            raw = String(raw[raw.index(after: cut)...])
        }
        let strip = CharacterSet(charactersIn: ",\"():")
        let tokens = raw.split(whereSeparator: \.isWhitespace)
            .map { $0.trimmingCharacters(in: strip) }
            .filter { !$0.isEmpty }
        return (tokens.last, tokens.count >= 2 ? tokens[tokens.count - 2] : nil)
    }

    // MARK: - Decoding

    private static func withOptionalCString<R>(_ s: String?, _ body: (UnsafePointer<CChar>?) -> R) -> R {
        guard let s else { return body(nil) }
        return s.withCString { body($0) }
    }

    private static func extractText(from cand: km_candidate_t) -> String {
        withUnsafeBytes(of: cand.text) { raw in
            guard let base = raw.baseAddress?.assumingMemoryBound(to: CChar.self) else { return "" }
            return String(cString: base)
        }
    }

    private func applyCase(_ word: String, _ shift: ShiftState) -> String {
        switch shift {
        case .capsLock: return word.uppercased()
        case .oneShot: return word.prefix(1).uppercased() + word.dropFirst()
        case .off: return word
        }
    }

    private func decodeCandidates(_ points: [CanvasSample], shift: ShiftState, prev1: String?, prev2: String?) -> [String] {
        guard let engine, !points.isEmpty else { return [] }
        let flat = points.map {
            km_point_t(t_ms: $0.tMs, x: $0.x, y: $0.y, size: $0.size, pointer_id: $0.pointerID, type: $0.phase.rawValue)
        }
        var out = [km_candidate_t](repeating: km_candidate_t(), count: 8)
        var count = Self.withOptionalCString(prev1) { p1 in
            Self.withOptionalCString(prev2) { p2 in
                km_engine_decode_soft_with_context(engine, flat, Int32(flat.count), p1, p2, &out, 8)
            }
        }
        if count <= 0 {
            count = km_engine_decode_baseline_a(engine, flat, Int32(flat.count), &out, 8)
        }
        guard count > 0 else { return [] }
        return (0..<Int(count)).map { Self.extractText(from: out[$0]) }
            .filter { !$0.isEmpty }
            .map { applyCase($0, shift) }
    }

    private func mergeLiteralFirst(_ literal: String, _ decoded: [String]) -> [String] {
        guard !literal.isEmpty else { return Array(decoded.prefix(8)) }
        var out = [literal]
        for d in decoded where d != literal && out.count < 8 { out.append(d) }
        return out
    }

    // MARK: - Shift and tap mode

    private func refreshAutoShift() {
        guard prefs.autoCapEnabled, canvasView.shiftState != .capsLock,
              !canvasView.literalMode, !isUriField, !isSensitiveField,
              !isComposingWord, !canvasView.hasPendingStrokes, !pendingAutoSpace,
              canvasView.layoutMode == .letters else { return }
        let text = textDocumentProxy.documentContextBeforeInput ?? ""
        let next: ShiftState
        switch textDocumentProxy.autocapitalizationType ?? .sentences {
        case .allCharacters:
            next = .capsLock
        case .words:
            next = (text.last.map(\.isWhitespace) ?? true) ? .oneShot : .off
        case .sentences:
            let trimmed = Array(text.reversed().drop(while: { $0 == " " }))
            if trimmed.isEmpty {
                next = .oneShot
            } else if trimmed[0] == "\n" {
                next = .oneShot
            } else if ".!?".contains(trimmed[0]), text.last == " " {
                next = .oneShot
            } else {
                next = .off
            }
        default:
            next = .off
        }
        if canvasView.shiftState != next { canvasView.shiftState = next }
    }

    private func refreshMidWordDirectTap() {
        if canvasView.literalMode || isComposingWord || canvasView.hasPendingStrokes || pendingAutoSpace {
            canvasView.midWordDirectTap = false
            return
        }
        let b = before(1).last.map(Self.isWordChar) ?? false
        let a = after(1).first.map(Self.isWordChar) ?? false
        canvasView.midWordDirectTap = b || a
    }

    private func flushAutoSpaceIfNeeded() {
        guard pendingAutoSpace else { return }
        if let ch = before(1).last {
            let suppress = ch.isWhitespace || "/@([".contains(ch) || (isUriField && ".:-_?&=".contains(ch))
            if !suppress { insert(" ") }
        }
        pendingAutoSpace = false
    }

    private var isBlindRecording: Bool {
        // Practice never shows decoded words: the point is where the thumbs land, and seeing a
        // wrong word invites corrections that would spoil the sample.
        activeCollection?.active == true
    }

    // MARK: - Cursor moved or field edited by something else

    private func handleExternalChange() {
        guard !canvasView.hasActiveTouches else { return }
        let b = textDocumentProxy.documentContextBeforeInput
        let a = textDocumentProxy.documentContextAfterInput
        if b == lastKnownBefore, a == lastKnownAfter { return }
        if nowMs - lastEditMs < 300 {
            // The host app reporting our own edit back.
            rememberContext()
            refreshMidWordDirectTap()
            refreshAutoShift()
            return
        }
        rememberContext()

        if isComposingWord {
            if !(b ?? "").hasSuffix(lastComposingText) {
                finishComposing()
                canvasView.clearPendingStrokes()
                pendingAutoSpace = false
                lastCommittedWord = ""
                lastCommittedHasSpace = false
                recallTarget = nil
                setCandidates([])
            }
        } else {
            pendingAutoSpace = false
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            let hasSelection = !(textDocumentProxy.selectedText ?? "").isEmpty
            if !hasSelection, !isBlindRecording, let target = extractWordAroundCursor(),
               let saved = recentWordCandidates[target.word.lowercased()], saved.count >= 2 {
                // Cursor placed on a word typed earlier: offer its alternatives again.
                var ordered = [target.word]
                for cand in saved {
                    let c = matchCasing(cand, template: target.word)
                    if !ordered.contains(c), ordered.count < 8 { ordered.append(c) }
                }
                recallTarget = target
                setCandidates(ordered)
            } else {
                recallTarget = nil
                setCandidates([])
            }
        }
        refreshMidWordDirectTap()
        refreshAutoShift()
    }

    private func extractWordAroundCursor() -> RecallTarget? {
        let b = Array(before(40))
        let a = Array(after(40))
        var bLen = 0
        while bLen < b.count, Self.isWordChar(b[b.count - 1 - bLen]) { bLen += 1 }
        var aLen = 0
        while aLen < a.count, Self.isWordChar(a[aLen]) { aLen += 1 }
        guard bLen + aLen > 0 else { return nil }
        let raw = Array(b[(b.count - bLen)...]) + Array(a[..<aLen])
        func isApostrophe(_ c: Character) -> Bool { c == "'" || c == "\u{2019}" }
        var lead = 0
        while lead < raw.count, isApostrophe(raw[lead]) { lead += 1 }
        var trail = 0
        while trail < raw.count - lead, isApostrophe(raw[raw.count - 1 - trail]) { trail += 1 }
        let adjBefore = max(0, bLen - lead)
        let adjAfter = max(0, aLen - trail)
        let word = String(raw[lead..<(raw.count - trail)])
        guard !word.isEmpty, adjBefore + adjAfter > 0 else { return nil }
        return RecallTarget(word: word, beforeLen: adjBefore, afterLen: adjAfter)
    }

    private func matchCasing(_ candidate: String, template: String) -> String {
        if let t = template.first, t.isUppercase, let c = candidate.first, c.isLowercase, candidate.lowercased() != "i" {
            return candidate.prefix(1).uppercased() + candidate.dropFirst()
        }
        return candidate
    }

    private func rememberWordCandidates(_ chosen: String, _ cands: [String]) {
        let key = chosen.trimmingCharacters(in: .whitespaces).lowercased()
        guard !key.isEmpty else { return }
        var dedup = [chosen]
        for c in cands {
            let clean = c.trimmingCharacters(in: .whitespaces)
            if !clean.isEmpty, !dedup.contains(clean), dedup.count < 8 { dedup.append(clean) }
        }
        if recentWordCandidates[key] == nil { recentWordOrder.append(key) }
        recentWordCandidates[key] = dedup
        while recentWordOrder.count > 64 {
            recentWordCandidates.removeValue(forKey: recentWordOrder.removeFirst())
        }
    }

    // MARK: - Personal word model

    private func recordPersonalWord(_ word: String, prev1: String?) {
        guard let engine, prefs.learnWords else { return }
        word.withCString { w in
            Self.withOptionalCString(prev1) { p in
                _ = km_engine_record_user_word(engine, w, p)
            }
        }
        personalCommitsSinceSave += 1
        savePersonalLMIfNeeded(force: false)
    }

    private var personalLMDirectory: URL {
        URL(fileURLWithPath: personalLMPath(activeLanguage)).deletingLastPathComponent()
    }

    private func personalLMFiles() -> [URL] {
        let all = (try? FileManager.default.contentsOfDirectory(at: personalLMDirectory, includingPropertiesForKeys: nil)) ?? []
        return all.filter { $0.lastPathComponent.hasPrefix("personal_lm_") && $0.pathExtension == "tsv" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    /// The user pressed "Forget learned words" in the app since this keyboard last looked.
    private func forgetLearnedWordsIfRequested() {
        let seenKey = "forgetWordsTokenSeen"
        guard prefs.forgetWordsToken != UserDefaults.standard.integer(forKey: seenKey) else { return }
        UserDefaults.standard.set(prefs.forgetWordsToken, forKey: seenKey)
        if let engine { km_engine_clear_personal_lm(engine) }
        personalCommitsSinceSave = 0
        for url in personalLMFiles() { try? FileManager.default.removeItem(at: url) }
        recentWordCandidates.removeAll()
    }

    /// Types the learned words into the app's export field. See `LearnedWordsExport`.
    private func deliverLearnedWordsIfRequested() {
        let token = prefs.exportWordsToken
        let doneKey = "exportWordsTokenDone"
        guard !token.isEmpty, Date().timeIntervalSince1970 < prefs.exportWordsExpires,
              UserDefaults.standard.string(forKey: doneKey) != token else { return }
        let marker = LearnedWordsExport.marker(token: token)
        // The cursor may sit on either side of the marker when the field gets focus.
        if (textDocumentProxy.documentContextAfterInput ?? "").hasPrefix(marker) {
            textDocumentProxy.adjustTextPosition(byCharacterOffset: (marker as NSString).length)
        } else if !(textDocumentProxy.documentContextBeforeInput ?? "").hasSuffix(marker) {
            return
        }
        UserDefaults.standard.set(token, forKey: doneKey)

        if let engine {
            _ = personalLMPath(activeLanguage).withCString { km_engine_save_personal_lm(engine, $0) }
            personalCommitsSinceSave = 0
        }
        var out = LearnedWordsExport.header + "\n"
        for url in personalLMFiles() {
            guard let text = try? String(contentsOf: url, encoding: .utf8), !text.isEmpty else { continue }
            out += "# \(url.lastPathComponent)\n" + text
            if !text.hasSuffix("\n") { out += "\n" }
        }
        out += LearnedWordsExport.footer + "\n"
        for _ in 0..<marker.count { textDocumentProxy.deleteBackward() }
        textDocumentProxy.insertText(out)
    }

    private func savePersonalLMIfNeeded(force: Bool) {
        guard let engine, personalCommitsSinceSave >= (force ? 1 : 5) else { return }
        personalCommitsSinceSave = 0
        _ = personalLMPath(activeLanguage).withCString { km_engine_save_personal_lm(engine, $0) }
    }

    // MARK: - KeyboardCanvasDelegate

    public func canvasLayoutChanged(_ layout: KeyLayout) {
        pushLayoutToCore()
    }

    public func canvasRawTouch(_ sample: CanvasSample) {
        recordCollectionSample(sample)
    }

    public func canvasLivePreview(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String) {
        recallTarget = nil
        let willAutoCommit = hasAnySwipe && canvasView.autoCommitEnabled && canvasView.autoCommitDelayMs > 0
        if isBlindRecording {
            if !isComposingWord { flushAutoSpaceIfNeeded() }
            if !willAutoCommit { setComposing("…") }
            setCandidates([])
            rememberContext()
            return
        }
        let shift = canvasView.shiftState
        if !isComposingWord { flushAutoSpaceIfNeeded() }
        let ctx = extractContext()
        let decoded = decodeCandidates(points, shift: shift, prev1: ctx.prev1, prev2: ctx.prev2)
        let lit = applyCase(literalTaps, shift)
        let display = hasAnySwipe ? Array(decoded.prefix(8)) : mergeLiteralFirst(lit, decoded)
        let composing = (!hasAnySwipe && !lit.isEmpty) ? lit : (display.first ?? lit)
        // Words that are about to commit on their own skip the preview step entirely.
        if !willAutoCommit, !composing.isEmpty { setComposing(composing) }
        setCandidates(display)
        rememberContext()
    }

    public func canvasWordCommit(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String, appendSpace: Bool, isAutoCommit: Bool) {
        recallTarget = nil
        if isBlindRecording {
            insert("• ")
            isComposingWord = false
            lastComposingText = ""
            pendingAutoSpace = false
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            setCandidates([])
            rememberContext()
            return
        }
        let shift = canvasView.shiftState
        if shift == .oneShot { canvasView.shiftState = .off }
        if !isComposingWord { flushAutoSpaceIfNeeded() }

        let ctx = extractContext()
        let decoded = decodeCandidates(points, shift: shift, prev1: ctx.prev1, prev2: ctx.prev2)
        let lit = applyCase(literalTaps, shift)
        let base = hasAnySwipe ? Array(decoded.prefix(8)) : mergeLiteralFirst(lit, decoded)
        var rawChosen = (!hasAnySwipe && !lit.isEmpty) ? lit : (base.first ?? lit)
        if !hasAnySwipe, !canvasView.literalMode, activeLanguage == "en", rawChosen == "i" {
            rawChosen = "I"
        }
        let expanded = cachedExpansions[rawChosen.lowercased()]
        let chosen = expanded ?? rawChosen
        let display: [String]
        if let expanded {
            display = Array(([expanded, rawChosen] + base.filter { $0 != expanded && $0 != rawChosen }).prefix(8))
        } else {
            display = base
        }

        if !chosen.isEmpty {
            // Inserting replaces any preview text still marked in the field.
            insert(appendSpace ? chosen + " " : chosen)
            lastCommittedWord = chosen
            lastCommittedHasSpace = appendSpace
            pendingAutoSpace = isAutoCommit && !appendSpace
            lastSpaceTapMs = (appendSpace && !isAutoCommit) ? lastEditMs : 0
            rememberWordCandidates(chosen, display)
            setCandidates(display)
            if !canvasView.literalMode, !isSensitiveField, expanded == nil {
                recordPersonalWord(rawChosen, prev1: ctx.prev1)
            }
        } else {
            finishComposing()
            if appendSpace { insert(" ") }
            lastCommittedWord = ""
            lastCommittedHasSpace = false
            pendingAutoSpace = false
            lastSpaceTapMs = 0
            setCandidates([])
        }
        isComposingWord = false
        lastComposingText = ""
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasLiteralChar(_ text: String) {
        recallTarget = nil
        let now = nowMs
        if text == " " {
            pendingAutoSpace = false
            if !canvasView.literalMode, !isUriField, prefs.doubleSpacePeriod,
               now - lastSpaceTapMs > 0, now - lastSpaceTapMs <= 380 {
                let b = Array(before(2))
                if b.count == 2, b[1] == " ", b[0].isLetter || b[0].isNumber {
                    deleteBackward(1)
                    insert(". ")
                    lastSpaceTapMs = 0
                    isComposingWord = false
                    lastComposingText = ""
                    lastCommittedWord = ""
                    lastCommittedHasSpace = false
                    setCandidates([])
                    refreshMidWordDirectTap()
                    refreshAutoShift()
                    rememberContext()
                    return
                }
            }
            lastSpaceTapMs = now
        } else {
            lastSpaceTapMs = 0
        }
        finishComposing()
        insert(text)
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasDirectTapChar(_ text: String) {
        recallTarget = nil
        pendingAutoSpace = false
        lastSpaceTapMs = 0
        finishComposing()
        insert(text)
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasBackspaceTap(hadPendingStrokes: Bool) {
        recallTarget = nil
        pendingAutoSpace = false
        if hadPendingStrokes {
            if canvasView.hasPendingStrokes {
                let state = canvasView.pendingPreviewState()
                canvasLivePreview(points: state.points, hasAnySwipe: state.hasAnySwipe, literalTaps: state.literalTaps)
            } else {
                discardComposing()
                setCandidates([])
                refreshMidWordDirectTap()
            }
            rememberContext()
            return
        }
        finishComposing()
        textDocumentProxy.deleteBackward()
        lastEditMs = nowMs
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasBackspaceWordSwipe() {
        recallTarget = nil
        pendingAutoSpace = false
        finishComposing()
        let b = Array(before(64))
        guard !b.isEmpty else {
            textDocumentProxy.deleteBackward()
            return
        }
        var idx = b.count
        while idx > 0, b[idx - 1] == " " { idx -= 1 }
        while idx > 0, b[idx - 1] != " ", b[idx - 1] != "\n" { idx -= 1 }
        deleteBackward(max(1, b.count - idx))
        lastEditMs = nowMs
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasPeriodTap() {
        insertPunctuationWithSmartSpace(".")
    }

    public func canvasPunctuationSelected(_ symbol: String) {
        insertPunctuationWithSmartSpace(symbol)
    }

    private func insertPunctuationWithSmartSpace(_ symbol: String) {
        recallTarget = nil
        pendingAutoSpace = false
        finishComposing()
        let spaced: Set<String> = [".", ",", "?", "!", ":", ";"]
        let urlNoSpace = isUriField && [".", ":", "/", "?", "-", "_", "@"].contains(symbol)
        let trailingSpace = !urlNoSpace && spaced.contains(symbol)
        let stripSpaceBefore = urlNoSpace ? (symbol == ".") : spaced.contains(symbol)
        if stripSpaceBefore, lastCommittedHasSpace, !lastCommittedWord.isEmpty {
            let expected = lastCommittedWord + " "
            if before(expected.count) == expected {
                deleteBackward(1)
                lastCommittedHasSpace = false
            }
        }
        insert(trailingSpace ? symbol + " " : symbol)
        lastSpaceTapMs = 0
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
    }

    public func canvasReturnTap() {
        recallTarget = nil
        pendingAutoSpace = false
        lastSpaceTapMs = 0
        finishComposing()
        insert("\n")
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        setCandidates([])
        refreshMidWordDirectTap()
        refreshAutoShift()
        rememberContext()
        syncActivePromptState(allowFlush: true)
    }

    public func canvasShiftStateChanged(_ state: ShiftState) {
        if canvasView.hasPendingStrokes {
            let s = canvasView.pendingPreviewState()
            canvasLivePreview(points: s.points, hasAnySwipe: s.hasAnySwipe, literalTaps: s.literalTaps)
        }
    }

    public func canvasCursorMove(_ delta: Int) {
        guard delta != 0 else { return }
        finishComposing()
        pendingAutoSpace = false
        recallTarget = nil
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        lastSpaceTapMs = 0
        textDocumentProxy.adjustTextPosition(byCharacterOffset: max(-12, min(12, delta)))
        lastEditMs = nowMs
        setCandidates([])
    }

    public func canvasSpaceLongPress() {
        advanceToNextInputMode()
    }

    public func canvasGlobeTap() {
        advanceToNextInputMode()
    }

    public func canvasEmojiToggleTap() {
        showEmojiPicker(emojiPicker.isHidden)
    }

    // MARK: - Emoji

    private func showEmojiPicker(_ show: Bool) {
        if show {
            emojiPicker.setRecents(UserDefaults.standard.stringArray(forKey: "recentEmojis") ?? [])
        }
        emojiPicker.isHidden = !show
        canvasView.isHidden = show
    }

    public func emojiPickerDidSelect(_ emoji: String) {
        finishComposing()
        flushAutoSpaceIfNeeded()
        insert(emoji)
        lastCommittedWord = ""
        lastCommittedHasSpace = false
        var recents = UserDefaults.standard.stringArray(forKey: "recentEmojis") ?? EmojiPickerView.defaultRecents
        recents.removeAll { $0 == emoji }
        recents.insert(emoji, at: 0)
        UserDefaults.standard.set(Array(recents.prefix(32)), forKey: "recentEmojis")
        rememberContext()
    }

    public func emojiPickerBackspace() {
        canvasBackspaceTap(hadPendingStrokes: false)
    }

    public func emojiPickerClose() {
        showEmojiPicker(false)
    }

    // MARK: - Suggestion bar

    private func setCandidates(_ cands: [String]) {
        let filtered = Array(cands.filter { !$0.isEmpty }.prefix(8))
        currentCandidates = filtered
        forgotBannerWork?.cancel()
        UIView.performWithoutAnimation {
            candidateStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
            for (i, word) in filtered.enumerated() {
                candidateStack.addArrangedSubview(makeChip(word, index: i))
            }
            candidateScroll.setContentOffset(.zero, animated: false)
            candidateScroll.layoutIfNeeded()
        }
    }

    private func makeChip(_ word: String, index: Int) -> UIButton {
        // A plain button: configuration-based buttons animate their titles in, which reads as a
        // blur on every keystroke.
        let chip = UIButton(type: .custom)
        chip.setTitle(word, for: .normal)
        chip.titleLabel?.font = .systemFont(ofSize: 15, weight: index == 0 ? .bold : .regular)
        chip.titleLabel?.lineBreakMode = .byTruncatingTail
        chip.setTitleColor(index == 0 ? UIColor(red: 0.88, green: 0.95, blue: 1.0, alpha: 1) : UIColor(white: 0.97, alpha: 1), for: .normal)
        chip.backgroundColor = index == 0
            ? UIColor(red: 0.05, green: 0.29, blue: 0.43, alpha: 1)
            : UIColor(red: 0.20, green: 0.25, blue: 0.33, alpha: 1)
        chip.layer.cornerRadius = 6
        chip.contentEdgeInsets = UIEdgeInsets(top: 0, left: 11, bottom: 0, right: 11)
        chip.tag = index
        chip.widthAnchor.constraint(greaterThanOrEqualToConstant: currentCandidates.count <= 3 ? 76 : 72).isActive = true
        chip.widthAnchor.constraint(lessThanOrEqualToConstant: 190).isActive = true
        chip.addTarget(self, action: #selector(candidateTapped(_:)), for: .touchUpInside)
        chip.addGestureRecognizer(UILongPressGestureRecognizer(target: self, action: #selector(candidateLongPressed(_:))))
        return chip
    }

    /// Long-press a suggestion to make the keyboard forget a word it learned from you.
    @objc private func candidateLongPressed(_ gr: UILongPressGestureRecognizer) {
        guard gr.state == .began, let chip = gr.view as? UIButton, chip.tag < currentCandidates.count,
              !isBlindRecording else { return }
        let word = currentCandidates[chip.tag]
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        if let engine, word.withCString({ km_engine_forget_user_word(engine, $0) }) != 0 {
            _ = personalLMPath(activeLanguage).withCString { km_engine_save_personal_lm(engine, $0) }
        }
        recentWordCandidates.removeValue(forKey: word.lowercased())
        let remaining = currentCandidates.filter { $0.lowercased() != word.lowercased() }
        if !remaining.isEmpty {
            setCandidates(remaining)
            return
        }
        setCandidates([])
        let badge = UILabel()
        badge.text = "  Forgot \"\(word)\"  "
        badge.font = .systemFont(ofSize: 12, weight: .bold)
        badge.textColor = UIColor(red: 0.99, green: 0.65, blue: 0.65, alpha: 1)
        badge.backgroundColor = UIColor(red: 0.27, green: 0.04, blue: 0.04, alpha: 1)
        badge.layer.cornerRadius = 6
        badge.layer.masksToBounds = true
        candidateStack.addArrangedSubview(badge)
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.currentCandidates.isEmpty else { return }
            self.setCandidates([])
        }
        forgotBannerWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: work)
    }

    @objc private func candidateTapped(_ sender: UIButton) {
        guard !isBlindRecording, !canvasView.hasActiveTouches, sender.tag < currentCandidates.count else { return }
        let chosen = currentCandidates[sender.tag]
        canvasView.cancelTimers()
        defer { rememberContext() }

        // Replacing a word the cursor was placed on.
        if let rt = recallTarget, !isComposingWord, !canvasView.hasPendingStrokes {
            if before(rt.beforeLen) + after(rt.afterLen) == rt.word {
                if rt.afterLen > 0 {
                    textDocumentProxy.adjustTextPosition(byCharacterOffset: (after(rt.afterLen) as NSString).length)
                }
                deleteBackward(rt.beforeLen + rt.afterLen)
                insert(chosen)
                let reordered = Array(([chosen] + currentCandidates.filter { $0 != chosen }).prefix(8))
                rememberWordCandidates(chosen, reordered)
                recallTarget = RecallTarget(word: chosen, beforeLen: chosen.count, afterLen: 0)
                setCandidates(reordered)
                if !canvasView.literalMode, !isSensitiveField {
                    recordPersonalWord(chosen, prev1: extractContext().prev1)
                }
                return
            }
            recallTarget = nil
        }

        // Choosing for the word in progress.
        if isComposingWord || canvasView.hasPendingStrokes {
            canvasView.clearPendingStrokes()
            if canvasView.shiftState == .oneShot { canvasView.shiftState = .off }
            insert(chosen + " ")
            isComposingWord = false
            lastComposingText = ""
            lastCommittedWord = chosen
            lastCommittedHasSpace = true
            pendingAutoSpace = false
            rememberWordCandidates(chosen, currentCandidates)
            return
        }

        // Swapping the word just committed for an alternative.
        guard !lastCommittedWord.isEmpty else { return }
        let expected = lastCommittedHasSpace ? lastCommittedWord + " " : lastCommittedWord
        if before(expected.count) == expected {
            deleteBackward(expected.count)
            insert(lastCommittedHasSpace ? chosen + " " : chosen)
            lastCommittedWord = chosen
            rememberWordCandidates(chosen, currentCandidates)
        }
    }

    // MARK: - Practice recording and on-device calibration

    private func syncActivePromptState(allowFlush: Bool) {
        let latest = store.readActivePrompt()
        if allowFlush, let prev = activeCollection, prev.active {
            let seqChanged = (latest?.sequence != prev.sequence) || (latest?.active == false)
            if seqChanged {
                let flag: String
                if latest?.last_completed_sequence == prev.sequence, let f = latest?.last_completed_flag {
                    flag = f
                } else {
                    flag = "ok"
                }
                if flag != "redo" {
                    finishPrompt(state: prev, flag: flag)
                }
                promptEvents.removeAll(keepingCapacity: true)
                promptStartMs = nil
            }
        }
        activeCollection = latest
    }

    private func recordCollectionSample(_ sample: CanvasSample) {
        guard activeCollection?.active == true else { return }
        if promptStartMs == nil { promptStartMs = sample.tMs }
        promptEvents.append(TouchEventRecord(
            t: max(0.0, sample.tMs - (promptStartMs ?? sample.tMs)),
            type: sample.phase.wireName,
            pointer_id: Int(sample.pointerID),
            x: sample.x, y: sample.y, size: sample.size))
    }

    /// Handles a finished practice sentence: add its touches to the running totals, keep the
    /// sentence in the practice log (the user can export or delete it), and tell the host app.
    /// Nothing changes in how the keyboard decodes until the user applies the training.
    private func finishPrompt(state: ActiveCollectionState, flag: String) {
        var calibrationAdded = 0
        var saved = false
        if flag == "ok", !promptEvents.isEmpty {
            calibrationAdded = learnCalibration(prompt: state.prompt)
            flushCollectionRecord(state: state, flag: flag)
            saved = true
        }
        store.writePromptResult(PromptResult(
            sequence: state.sequence,
            event_count: promptEvents.count,
            calibration_added: calibrationAdded,
            saved_trace: saved
        ))
    }

    // Matches the Android implementation (LocalStore.kt) and eval/fit_calibration.py.
    private static let calibrationWordGapMs: Float = 80

    /// Adds this sentence's unambiguous key touches to the running per-key sums. Returns the number
    /// of measurements added.
    private func learnCalibration(prompt: String) -> Int {
        let tuples = canvasView.keyLayout.cLetterTuples
        guard tuples.count == 26, !promptEvents.isEmpty else { return 0 }
        let keys = tuples.map { km_key_rect_t(key_id: $0.keyId, x: $0.x, y: $0.y, w: $0.w, h: $0.h) }
        let points: [km_point_t] = promptEvents.compactMap { ev in
            let type: Int32
            switch ev.type {
            case "down": type = 0
            case "move": type = 1
            case "up": type = 2
            case "cancel": type = 3
            default: return nil
            }
            return km_point_t(t_ms: ev.t, x: ev.x, y: ev.y, size: ev.size, pointer_id: Int32(ev.pointer_id), type: type)
        }
        guard !points.isEmpty else { return 0 }

        var stats = store.readCalibrationStats()
        let added = prompt.withCString { cPrompt in
            km_calibration_accumulate(
                keys, Int32(keys.count), points, Int32(points.count), cPrompt,
                Self.calibrationWordGapMs, &stats.sum_dx, &stats.sum_dy, &stats.n)
        }
        guard added > 0 else { return 0 }
        stats.prompts += 1
        stats.words += prompt.split(separator: " ").count
        stats.active_ms += (promptEvents.last?.t ?? 0) - (promptEvents.first?.t ?? 0)
        let midX = Float(canvasView.bounds.width / 2)
        for ev in promptEvents where ev.type == "down" {
            if ev.x < midX { stats.left_touches += 1 } else { stats.right_touches += 1 }
        }
        store.writeCalibrationStats(stats)
        return Int(added)
    }

    private func flushCollectionRecord(state: ActiveCollectionState, flag: String) {
        let screenBounds = UIScreen.main.bounds
        let record = CollectionRecord(
            schema_version: 2,
            session_id: AppGroupStore.practiceSessionID,
            prompt: state.prompt,
            prompt_category: state.prompt_category,
            device: DeviceMetadata(
                model: Self.deviceModelIdentifier(),
                ios_version: UIDevice.current.systemVersion,
                screen_w: Float(screenBounds.width),
                screen_h: Float(screenBounds.height),
                dpr: Float(UIScreen.main.scale),
                input_view_frame_y: Float(view.window?.frame.origin.y ?? 0),
                grip_note: "two-thumb-portrait"
            ),
            layout: LayoutMetadata(keys: canvasView.keyLayout.letterKeyRecords),
            events: promptEvents,
            flag: flag
        )
        _ = store.appendCollectionRecord(record)
    }

    private static func deviceModelIdentifier() -> String {
        var sysinfo = utsname()
        uname(&sysinfo)
        return withUnsafeBytes(of: &sysinfo.machine) { raw in
            let bytes = raw.prefix { $0 != 0 }
            return String(bytes: bytes, encoding: .utf8) ?? "iPhone"
        }
    }
}
