import QuartzCore
import UIKit

// The keyboard's touch surface. Behaviour mirrors the Android KeyboardCanvasView.kt: the same
// pointer roles, thresholds and timings, so a gesture means the same thing on both platforms.

public enum CanvasTouchPhase: Int32, Sendable {
    case down = 0
    case move = 1
    case up = 2
    case cancel = 3

    public var wireName: String {
        switch self {
        case .down: return "down"
        case .move: return "move"
        case .up: return "up"
        case .cancel: return "cancel"
        }
    }
}

public struct CanvasSample: Equatable, Sendable {
    public let tMs: Double
    public let x: Float
    public let y: Float
    public let size: Float
    public let pointerID: Int32
    public let phase: CanvasTouchPhase

    public init(tMs: Double, x: Float, y: Float, size: Float, pointerID: Int32, phase: CanvasTouchPhase) {
        self.tMs = tMs
        self.x = x
        self.y = y
        self.size = size
        self.pointerID = pointerID
        self.phase = phase
    }
}

public enum ShiftState: Sendable {
    case off
    case oneShot
    case capsLock
}

public protocol KeyboardCanvasDelegate: AnyObject {
    func canvasLayoutChanged(_ layout: KeyLayout)
    /// Every raw touch sample, for practice recording.
    func canvasRawTouch(_ sample: CanvasSample)
    func canvasLivePreview(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String)
    func canvasWordCommit(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String, appendSpace: Bool, isAutoCommit: Bool)
    func canvasLiteralChar(_ text: String)
    func canvasDirectTapChar(_ text: String)
    func canvasBackspaceTap(hadPendingStrokes: Bool)
    func canvasBackspaceWordSwipe()
    func canvasPeriodTap()
    func canvasPunctuationSelected(_ symbol: String)
    func canvasReturnTap()
    func canvasShiftStateChanged(_ state: ShiftState)
    func canvasCursorMove(_ delta: Int)
    func canvasSpaceLongPress()
    func canvasEmojiToggleTap()
    func canvasGlobeTap()
}

public final class KeyboardCanvasView: UIView {
    public weak var delegate: KeyboardCanvasDelegate?

    // MARK: - Settings

    public var autoCommitEnabled = true {
        didSet { if !autoCommitEnabled { cancelAutoCommit() } }
    }
    /// Delay after the last thumb lifts before a swiped word commits. Zero or less: wait for space.
    public var autoCommitDelayMs: Int = 20 {
        didSet { if autoCommitDelayMs <= 0 { cancelAutoCommit() } }
    }
    public var literalMode = false {
        didSet { if literalMode { clearPendingStrokes() } }
    }
    public var shiftState: ShiftState = .off {
        didSet { if oldValue != shiftState { refreshKeyLabels(); refreshColors() } }
    }
    public var hapticsEnabled = true
    public var returnKeyLabel = "↵" {
        didSet { if oldValue != returnKeyLabel { refreshKeyLabels() } }
    }
    /// True when the cursor sits inside or against an existing word: taps then insert letters directly.
    public var midWordDirectTap = false
    public var preferredNumericMode: KeyboardLayoutMode = .symbols
    public var includeGlobeKey = false {
        didSet { if oldValue != includeGlobeKey { rebuildLayout() } }
    }
    public var isDarkAppearance = true {
        didSet { if oldValue != isDarkAppearance { refreshColors() } }
    }

    public var layoutMode: KeyboardLayoutMode = .letters {
        didSet {
            guard oldValue != layoutMode else { return }
            if layoutMode != .letters, oldValue == .letters, !pendingStrokes.isEmpty {
                // Commit the word in progress before leaving the letters instead of dropping it.
                cancelAutoCommit()
                let pts = collectPoints(pendingStrokes)
                let useDecoder = computeHasAnySwipe(pendingStrokes) || hadMultiTouchOverlap
                let lit = computeLiteralTaps(pendingStrokes)
                pendingStrokes.removeAll()
                hadMultiTouchOverlap = false
                if !pts.isEmpty {
                    delegate?.canvasWordCommit(points: pts, hasAnySwipe: useDecoder, literalTaps: lit, appendSpace: false, isAutoCommit: false)
                }
            } else if layoutMode == .letters {
                clearPendingStrokes()
            }
            rebuildKeyLayers()
        }
    }

    public private(set) var keyLayout = KeyLayout.generate(width: 390, height: 236)

    public var hasActiveTouches: Bool { !activePointers.isEmpty }
    public var hasPendingStrokes: Bool { !pendingStrokes.isEmpty }

    // MARK: - Pointer state

    private enum PointerRole {
        case stroke, space, backspace, shift, symbolsToggle, symbolsPageToggle, emoji, globe, period, returnKey, literalKey
    }

    private final class ActivePointer {
        let pointerID: Int32
        let slot: Int
        let role: PointerRole
        let downTimeMs: Double
        let downPoint: CGPoint
        var lastTimeMs: Double
        var lastPoint: CGPoint
        let initialKey: KeyLayoutItem?
        var backspaceWordTriggered = false
        var spaceGlideActive = false
        var spaceGlideAnchorX: CGFloat
        var spaceLongPressFired = false
        var trailLayer: CAShapeLayer?
        var trailPath: UIBezierPath?

        init(pointerID: Int32, slot: Int, role: PointerRole, timeMs: Double, point: CGPoint, key: KeyLayoutItem?) {
            self.pointerID = pointerID
            self.slot = slot
            self.role = role
            self.downTimeMs = timeMs
            self.downPoint = point
            self.lastTimeMs = timeMs
            self.lastPoint = point
            self.initialKey = key
            self.spaceGlideAnchorX = point.x
        }
    }

    private final class PendingStroke {
        let pointerID: Int32
        let startTimeMs: Double
        var points: [CanvasSample]
        var ended = false
        var endTimeMs = Double.infinity
        var crossedSwipeThreshold = false

        init(pointerID: Int32, startTimeMs: Double, first: CanvasSample) {
            self.pointerID = pointerID
            self.startTimeMs = startTimeMs
            self.points = [first]
            self.points.reserveCapacity(32)
        }
    }

    private var activePointers: [ObjectIdentifier: ActivePointer] = [:]
    private var pendingStrokes: [PendingStroke] = []
    private var hadMultiTouchOverlap = false
    private var nextPointerID: Int32 = 1
    private var lastShiftTapMs: Double = 0

    // Timers
    private var autoCommitWork: DispatchWorkItem?
    private var backspaceTimer: Timer?
    private var backspaceTouch: ObjectIdentifier?
    private var backspaceRepeatCount = 0
    private var spaceLongPressWork: DispatchWorkItem?
    private var spaceLongPressTouch: ObjectIdentifier?

    // Long-press popups: top-row numbers plus accented letters (same table as Android).
    private static let topRowHints: [String: String] = [
        "q": "1", "w": "2", "e": "3", "r": "4", "t": "5", "y": "6", "u": "7", "i": "8", "o": "9", "p": "0",
    ]
    private static let keyPopups: [String: [String]] = [
        "q": ["1"], "w": ["2"], "e": ["3", "é", "ê", "è", "ë", "€"], "r": ["4"], "t": ["5"],
        "y": ["6", "ÿ"], "u": ["7", "ü", "ú", "ù", "û"], "i": ["8", "í", "î", "ï", "ì"],
        "o": ["9", "ó", "ô", "õ", "ö", "ò", "ø"], "p": ["0"],
        "a": ["á", "ã", "â", "ä", "à", "å", "æ"], "s": ["ß", "ś", "š", "$"],
        "c": ["ç", "ć", "č"], "n": ["ñ", "ń"], "z": ["ž", "ź"],
    ]
    private var popupTouch: ObjectIdentifier?
    private var popupOpenWork: DispatchWorkItem?
    private var popupOpen = false
    private var popupChars: [String] = []
    private var popupRects: [CGRect] = []
    private var popupSelectedIdx = 0
    private var popupAnchorKey: KeyLayoutItem?
    private let popupContainerLayer = CALayer()

    // Punctuation chooser on the period key. Outer ring: five commonest marks, reachable with a
    // fast flick. Inner ring: three more for short pulls.
    private static let radialOuterSymbols = [",", "?", "!", "'", "-"]
    private static let radialInnerSymbols = ["\"", ":", ";"]
    private static let radialSymbols = radialOuterSymbols + radialInnerSymbols
    private var radialTouch: ObjectIdentifier?
    private var radialOpen = false
    private var radialSelectedIdx = -1
    private var radialAnchor = CGPoint.zero
    private var radialCenters: [CGPoint] = []
    private var radialOpenWork: DispatchWorkItem?
    private let radialContainerLayer = CALayer()
    private var radialBubbleLayers: [CAShapeLayer] = []
    private var radialTextLayers: [CATextLayer] = []

    // Rendering
    private var keyLayers: [String: CALayer] = [:]
    private var keyTextLayers: [String: CATextLayer] = [:]
    private let keysContainerLayer = CALayer()
    private let trailsContainerLayer = CALayer()
    private let thumbColors: [UIColor] = [
        UIColor(red: 0.13, green: 0.83, blue: 0.93, alpha: 1.0),
        UIColor(red: 0.98, green: 0.62, blue: 0.11, alpha: 1.0),
    ]
    private let tapHaptic = UIImpactFeedbackGenerator(style: .light)
    private let tickHaptic = UISelectionFeedbackGenerator()

    // MARK: - Init & layout

    public override init(frame: CGRect) {
        super.init(frame: frame)
        commonInit()
    }

    public required init?(coder: NSCoder) {
        super.init(coder: coder)
        commonInit()
    }

    private func commonInit() {
        isMultipleTouchEnabled = true
        isExclusiveTouch = false
        layer.addSublayer(keysContainerLayer)
        layer.addSublayer(trailsContainerLayer)
        radialContainerLayer.zPosition = 10
        radialContainerLayer.isHidden = true
        layer.addSublayer(radialContainerLayer)
        popupContainerLayer.zPosition = 11
        popupContainerLayer.isHidden = true
        layer.addSublayer(popupContainerLayer)
    }

    public override func layoutSubviews() {
        super.layoutSubviews()
        if bounds.width > 10, bounds.height > 10,
           abs(keyLayout.width - bounds.width) > 0.5 || abs(keyLayout.height - bounds.height) > 0.5 {
            rebuildLayout()
        }
    }

    public func rebuildLayout() {
        guard bounds.width > 10, bounds.height > 10 else { return }
        keyLayout = KeyLayout.generate(width: bounds.width, height: bounds.height, includeGlobe: includeGlobeKey)
        rebuildKeyLayers()
        delegate?.canvasLayoutChanged(keyLayout)
    }

    public override func willMove(toWindow newWindow: UIWindow?) {
        super.willMove(toWindow: newWindow)
        if newWindow == nil { cancelTimers() }
    }

    // MARK: - Public controls

    public func cancelTimers() {
        cancelAutoCommit()
        cancelBackspaceRepeat()
        cancelRadialMenu()
        cancelKeyPopup()
        cancelSpaceLongPress()
    }

    public func clearPendingStrokes() {
        cancelAutoCommit()
        pendingStrokes.removeAll()
        hadMultiTouchOverlap = false
    }

    @discardableResult
    public func undoLastStroke() -> Bool {
        cancelAutoCommit()
        guard !pendingStrokes.isEmpty else { return false }
        pendingStrokes.removeLast()
        return true
    }

    public func pendingPreviewState() -> (points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String) {
        (collectPoints(pendingStrokes),
         computeHasAnySwipe(pendingStrokes) || hadMultiTouchOverlap,
         computeLiteralTaps(pendingStrokes))
    }

    private func haptic(_ strong: Bool = false) {
        guard hapticsEnabled else { return }
        if strong {
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        } else {
            tapHaptic.impactOccurred()
        }
    }

    private func tick() {
        guard hapticsEnabled else { return }
        tickHaptic.selectionChanged()
    }

    // MARK: - Timers

    private func cancelAutoCommit() {
        autoCommitWork?.cancel()
        autoCommitWork = nil
    }

    private func scheduleAutoCommit() {
        cancelAutoCommit()
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.autoCommitEnabled, self.autoCommitDelayMs > 0,
                  self.activePointers.isEmpty, !self.pendingStrokes.isEmpty,
                  self.computeHasAnySwipe(self.pendingStrokes) || self.hadMultiTouchOverlap else { return }
            let pts = self.collectPoints(self.pendingStrokes)
            let lit = self.computeLiteralTaps(self.pendingStrokes)
            self.pendingStrokes.removeAll()
            self.hadMultiTouchOverlap = false
            self.delegate?.canvasWordCommit(points: pts, hasAnySwipe: true, literalTaps: lit, appendSpace: false, isAutoCommit: true)
        }
        autoCommitWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(autoCommitDelayMs), execute: work)
    }

    private func cancelBackspaceRepeat() {
        backspaceTimer?.invalidate()
        backspaceTimer = nil
        backspaceTouch = nil
        backspaceRepeatCount = 0
    }

    private func startBackspaceRepeat(for touchID: ObjectIdentifier) {
        cancelBackspaceRepeat()
        backspaceTouch = touchID
        scheduleBackspaceTick(after: 0.32)
    }

    private func scheduleBackspaceTick(after delay: TimeInterval) {
        let timer = Timer(timeInterval: delay, repeats: false) { [weak self] _ in
            guard let self, let id = self.backspaceTouch, let ap = self.activePointers[id],
                  ap.role == .backspace, !ap.backspaceWordTriggered else {
                self?.backspaceTouch = nil
                return
            }
            self.backspaceRepeatCount += 1
            self.tick()
            if self.backspaceRepeatCount >= 18 {
                self.delegate?.canvasBackspaceWordSwipe()
                self.scheduleBackspaceTick(after: 0.09)
            } else {
                let hadPending = self.undoLastStroke()
                self.delegate?.canvasBackspaceTap(hadPendingStrokes: hadPending)
                self.scheduleBackspaceTick(after: 0.055)
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        backspaceTimer = timer
    }

    private func cancelSpaceLongPress() {
        spaceLongPressWork?.cancel()
        spaceLongPressWork = nil
        spaceLongPressTouch = nil
    }

    private func cancelKeyPopup() {
        popupOpenWork?.cancel()
        popupOpenWork = nil
        popupTouch = nil
        popupOpen = false
        popupChars = []
        popupRects = []
        popupAnchorKey = nil
        popupSelectedIdx = 0
        popupContainerLayer.isHidden = true
    }

    private func cancelRadialMenu() {
        radialOpenWork?.cancel()
        radialOpenWork = nil
        radialTouch = nil
        radialOpen = false
        radialSelectedIdx = -1
        radialContainerLayer.isHidden = true
    }

    private func schedulePopup(for touchID: ObjectIdentifier, key: KeyLayoutItem) {
        cancelKeyPopup()
        popupTouch = touchID
        popupAnchorKey = key
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.popupTouch == touchID, let ap = self.activePointers[touchID],
                  let key = self.popupAnchorKey, self.activePointers.count == 1, self.layoutMode == .letters,
                  let options = Self.keyPopups[key.label] else { return }
            self.openKeyPopup(ap, key: key, rawOptions: options)
        }
        popupOpenWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(340), execute: work)
    }

    // MARK: - Touch handling

    private func classifyRole(_ hit: KeyLayoutItem?) -> PointerRole {
        let inAltLayer = layoutMode != .letters
        guard let hit else { return (literalMode || inAltLayer) ? .literalKey : .stroke }
        switch hit.kind {
        case .letter: return (literalMode || inAltLayer) ? .literalKey : .stroke
        case .symbolChar: return .literalKey
        case .space: return .space
        case .backspace: return .backspace
        case .shift: return .shift
        case .symbolsToggle: return .symbolsToggle
        case .symbolsPageToggle: return .symbolsPageToggle
        case .emoji: return .emoji
        case .globe: return .globe
        case .period: return .period
        case .returnKey: return .returnKey
        }
    }

    private func sample(_ touch: UITouch, _ pointerID: Int32, _ phase: CanvasTouchPhase, timeMs: Double? = nil) -> CanvasSample {
        let pt = touch.location(in: self)
        return CanvasSample(
            tMs: timeMs ?? touch.timestamp * 1000.0,
            x: Float(pt.x), y: Float(pt.y),
            size: Float(touch.majorRadius),
            pointerID: pointerID, phase: phase)
    }

    private func activeStrokePointers() -> [ActivePointer] {
        activePointers.values.filter { $0.role == .stroke }
    }

    private func findActiveStroke(_ pointerID: Int32) -> PendingStroke? {
        pendingStrokes.last(where: { $0.pointerID == pointerID && !$0.ended })
    }

    public override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        for touch in touches {
            cancelAutoCommit()
            if !activePointers.isEmpty {
                cancelKeyPopup()
                cancelSpaceLongPress()
            }
            let touchID = ObjectIdentifier(touch)
            // Palm and grip safety: only two thumbs at a time.
            guard activePointers[touchID] == nil, activePointers.count < 2 else { continue }

            let pt = touch.location(in: self)
            let tMs = touch.timestamp * 1000.0
            let slot = activePointers.values.contains(where: { $0.slot == 0 }) ? 1 : 0
            let hit = keyLayout.hitTest(pt, mode: layoutMode)
            let role = classifyRole(hit)
            if hit != nil { haptic() }

            let pointerID = nextPointerID
            nextPointerID &+= 1
            let ap = ActivePointer(pointerID: pointerID, slot: slot, role: role, timeMs: tMs, point: pt, key: hit)
            activePointers[touchID] = ap
            let down = sample(touch, pointerID, .down)
            delegate?.canvasRawTouch(down)

            switch role {
            case .stroke:
                let strokes = activeStrokePointers()
                if !midWordDirectTap, strokes.count >= 2 {
                    let earliest = strokes.map(\.downTimeMs).min() ?? tMs
                    flushReleasedPureTaps(before: earliest)
                    hadMultiTouchOverlap = true
                }
                pendingStrokes.append(PendingStroke(pointerID: pointerID, startTimeMs: tMs, first: down))
                beginTrail(ap, at: pt)
                if activePointers.count == 1, layoutMode == .letters, let hit, hit.kind == .letter,
                   Self.keyPopups[hit.label] != nil {
                    schedulePopup(for: touchID, key: hit)
                }
            case .literalKey:
                if activePointers.count == 1, layoutMode == .letters, let hit, hit.kind == .letter,
                   Self.keyPopups[hit.label] != nil {
                    schedulePopup(for: touchID, key: hit)
                }
            case .space:
                if activePointers.count == 1, pendingStrokes.isEmpty {
                    cancelSpaceLongPress()
                    spaceLongPressTouch = touchID
                    let work = DispatchWorkItem { [weak self] in
                        guard let self, self.spaceLongPressTouch == touchID, let ap = self.activePointers[touchID],
                              ap.role == .space, !ap.spaceGlideActive, self.pendingStrokes.isEmpty,
                              self.activePointers.count == 1 else { return }
                        ap.spaceLongPressFired = true
                        self.spaceLongPressTouch = nil
                        self.haptic(true)
                        self.delegate?.canvasSpaceLongPress()
                    }
                    spaceLongPressWork = work
                    DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(550), execute: work)
                }
            case .backspace:
                startBackspaceRepeat(for: touchID)
            case .period:
                cancelRadialMenu()
                radialTouch = touchID
                radialAnchor = hit.map { CGPoint(x: $0.rect.midX, y: $0.rect.midY) } ?? pt
                let work = DispatchWorkItem { [weak self] in
                    guard let self, self.radialTouch == touchID, let ap = self.activePointers[touchID] else { return }
                    self.openRadialMenu(ap)
                }
                radialOpenWork = work
                DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(180), execute: work)
            default:
                break
            }
        }
        refreshColors()
    }

    public override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        for touch in touches {
            let touchID = ObjectIdentifier(touch)
            guard let ap = activePointers[touchID] else { continue }
            for sampleTouch in event?.coalescedTouches(for: touch) ?? [touch] {
                processMove(ap, touchID: touchID, touch: sampleTouch)
            }
        }
        refreshColors()
    }

    private func processMove(_ ap: ActivePointer, touchID: ObjectIdentifier, touch: UITouch) {
        let pt = touch.location(in: self)
        let tMs = max(touch.timestamp * 1000.0, ap.lastTimeMs)
        if tMs == ap.lastTimeMs, abs(pt.x - ap.lastPoint.x) < 0.01, abs(pt.y - ap.lastPoint.y) < 0.01 { return }
        ap.lastTimeMs = tMs
        ap.lastPoint = pt
        let move = sample(touch, ap.pointerID, .move, timeMs: tMs)
        delegate?.canvasRawTouch(move)

        let keyW = keyLayout.keyWidth
        if popupOpen, popupTouch == touchID {
            updatePopupSelection(pt.x)
            return
        }
        if popupTouch == touchID, !popupOpen,
           hypot(pt.x - ap.downPoint.x, pt.y - ap.downPoint.y) >= 0.28 * keyW {
            cancelKeyPopup()
        }

        switch ap.role {
        case .space:
            if !ap.spaceLongPressFired, pendingStrokes.isEmpty, activePointers.count == 1 {
                if !ap.spaceGlideActive, abs(pt.x - ap.downPoint.x) > 16 {
                    ap.spaceGlideActive = true
                    cancelSpaceLongPress()
                    ap.spaceGlideAnchorX = pt.x
                }
                if ap.spaceGlideActive {
                    let step: CGFloat = 11
                    let steps = Int((pt.x - ap.spaceGlideAnchorX) / step)
                    if steps != 0 {
                        ap.spaceGlideAnchorX += CGFloat(steps) * step
                        tick()
                        delegate?.canvasCursorMove(steps)
                    }
                }
            } else if abs(pt.x - ap.downPoint.x) > 12 || abs(pt.y - ap.downPoint.y) > 12 {
                cancelSpaceLongPress()
            }
        case .stroke:
            if let stroke = findActiveStroke(ap.pointerID) {
                stroke.points.append(move)
                if !stroke.crossedSwipeThreshold, let p0 = stroke.points.first,
                   hypot(CGFloat(move.x - p0.x), CGFloat(move.y - p0.y)) >= 0.38 * keyW {
                    stroke.crossedSwipeThreshold = true
                    if !midWordDirectTap {
                        flushReleasedPureTaps(before: stroke.startTimeMs)
                    } else if activeStrokePointers().count >= 2 {
                        hadMultiTouchOverlap = true
                    }
                }
            }
            extendTrail(ap, to: pt)
        case .backspace:
            if !ap.backspaceWordTriggered, ap.downPoint.x - pt.x > keyW * 0.7 {
                ap.backspaceWordTriggered = true
                cancelBackspaceRepeat()
                if !pendingStrokes.isEmpty {
                    pendingStrokes.removeAll()
                    delegate?.canvasBackspaceTap(hadPendingStrokes: true)
                } else {
                    delegate?.canvasBackspaceWordSwipe()
                }
            }
        case .period:
            if !radialOpen, hypot(pt.x - ap.downPoint.x, pt.y - ap.downPoint.y) > keyW * 0.35 {
                openRadialMenu(ap)
            }
            if radialOpen { updateRadialSelection(pt) }
        default:
            break
        }
    }

    public override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        for touch in touches {
            let touchID = ObjectIdentifier(touch)
            guard let ap = activePointers[touchID] else { continue }
            // Deliver any movement that arrived with the lift before ending the stroke.
            let coalesced = event?.coalescedTouches(for: touch) ?? [touch]
            for sampleTouch in coalesced.dropLast() {
                processMove(ap, touchID: touchID, touch: sampleTouch)
            }
            activePointers.removeValue(forKey: touchID)
            let pt = touch.location(in: self)
            let tMs = max(touch.timestamp * 1000.0, ap.lastTimeMs)
            let up = sample(touch, ap.pointerID, .up, timeMs: tMs)
            delegate?.canvasRawTouch(up)
            handlePointerUp(ap, touchID: touchID, up: up, point: pt)
        }
        refreshColors()
    }

    public override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        cancelTimers()
        for touch in touches {
            let touchID = ObjectIdentifier(touch)
            guard let ap = activePointers.removeValue(forKey: touchID) else { continue }
            delegate?.canvasRawTouch(sample(touch, ap.pointerID, .cancel, timeMs: max(touch.timestamp * 1000.0, ap.lastTimeMs)))
            if ap.role == .stroke {
                pendingStrokes.removeAll { $0.pointerID == ap.pointerID && !$0.ended }
                endTrail(ap)
            }
        }
        refreshColors()
    }

    private func consumeOneShotShift() {
        if shiftState == .oneShot {
            shiftState = .off
            delegate?.canvasShiftStateChanged(.off)
        }
    }

    private func handlePointerUp(_ ap: ActivePointer, touchID: ObjectIdentifier, up: CanvasSample, point: CGPoint) {
        if popupTouch == touchID {
            if popupOpen {
                let chosen = popupChars.indices.contains(popupSelectedIdx) ? popupChars[popupSelectedIdx] : nil
                cancelKeyPopup()
                if let chosen {
                    delegate?.canvasDirectTapChar(chosen)
                    if chosen.contains(where: { $0.isLetter }) { consumeOneShotShift() }
                }
                return
            }
            cancelKeyPopup()
        }

        let tMs = up.tMs
        switch ap.role {
        case .stroke:
            let stroke = findActiveStroke(ap.pointerID)
            if let stroke {
                stroke.points.append(up)
                stroke.ended = true
                stroke.endTimeMs = tMs
            }
            endTrail(ap)
            let anySwipe = computeHasAnySwipe(pendingStrokes)
            if midWordDirectTap, !anySwipe, let stroke {
                pendingStrokes.removeAll { $0 === stroke }
                if pendingStrokes.isEmpty { hadMultiTouchOverlap = false }
                if let tapped = resolveSingleTapChar(stroke, ap) {
                    let out = shiftState != .off ? tapped.uppercased() : tapped
                    consumeOneShotShift()
                    delegate?.canvasDirectTapChar(out)
                    return
                }
            }
            let pts = collectPoints(pendingStrokes)
            let useDecoder = anySwipe || hadMultiTouchOverlap
            if !pts.isEmpty {
                delegate?.canvasLivePreview(points: pts, hasAnySwipe: useDecoder, literalTaps: computeLiteralTaps(pendingStrokes))
            }
            if autoCommitEnabled, autoCommitDelayMs > 0, useDecoder, activePointers.isEmpty {
                scheduleAutoCommit()
            }
        case .literalKey:
            let hit = keyLayout.hitTest(point, mode: layoutMode) ?? ap.initialKey
            if let hit, hit.kind == .letter || hit.kind == .symbolChar {
                let text = (hit.kind == .letter && shiftState != .off) ? hit.label.uppercased() : hit.label
                delegate?.canvasLiteralChar(text)
                if hit.kind == .letter { consumeOneShotShift() }
            }
        case .space:
            cancelSpaceLongPress()
            if ap.spaceGlideActive || ap.spaceLongPressFired { return }
            cancelAutoCommit()
            if !pendingStrokes.isEmpty {
                commitStrokes(before: ap.downTimeMs, upTimeMs: tMs, appendSpace: true)
            } else {
                delegate?.canvasLiteralChar(" ")
            }
        case .period:
            let picked = (radialOpen && Self.radialSymbols.indices.contains(radialSelectedIdx))
                ? Self.radialSymbols[radialSelectedIdx] : nil
            cancelRadialMenu()
            cancelAutoCommit()
            if !pendingStrokes.isEmpty {
                commitStrokes(before: ap.downTimeMs, upTimeMs: tMs, appendSpace: false)
            }
            if let picked {
                delegate?.canvasPunctuationSelected(picked)
            } else {
                delegate?.canvasPeriodTap()
            }
        case .returnKey:
            cancelAutoCommit()
            if !pendingStrokes.isEmpty {
                commitStrokes(before: ap.downTimeMs, upTimeMs: tMs, appendSpace: false)
            }
            delegate?.canvasReturnTap()
        case .backspace:
            let repeated = backspaceRepeatCount > 0
            let swiped = ap.backspaceWordTriggered
            cancelBackspaceRepeat()
            if !swiped, !repeated {
                let hadPending = undoLastStroke()
                delegate?.canvasBackspaceTap(hadPendingStrokes: hadPending)
            }
        case .shift:
            switch shiftState {
            case .off: shiftState = .oneShot
            case .oneShot: shiftState = (tMs - lastShiftTapMs < 350) ? .capsLock : .off
            case .capsLock: shiftState = .off
            }
            lastShiftTapMs = tMs
            delegate?.canvasShiftStateChanged(shiftState)
        case .symbolsToggle:
            layoutMode = (layoutMode == .letters) ? preferredNumericMode : .letters
        case .symbolsPageToggle:
            layoutMode = (layoutMode == .symbols) ? .symbols2 : .symbols
        case .emoji:
            cancelAutoCommit()
            if !pendingStrokes.isEmpty {
                commitStrokes(before: ap.downTimeMs, upTimeMs: tMs, appendSpace: false)
            }
            delegate?.canvasEmojiToggleTap()
        case .globe:
            delegate?.canvasGlobeTap()
        }
    }

    // MARK: - Stroke bookkeeping

    /// Commits strokes that began before the space/period/return key went down; later ones stay
    /// buffered for the next word (rolling onto the spacebar).
    private func commitStrokes(before cutoffMs: Double, upTimeMs: Double, appendSpace: Bool) {
        var committed: [PendingStroke] = []
        var remaining: [PendingStroke] = []
        for s in pendingStrokes {
            if s.startTimeMs <= cutoffMs {
                if !s.ended, let last = s.points.last {
                    s.points.append(CanvasSample(
                        tMs: max(upTimeMs, last.tMs), x: last.x, y: last.y, size: last.size,
                        pointerID: s.pointerID, phase: .up))
                    if let ap = activePointers.values.first(where: { $0.pointerID == s.pointerID }) {
                        endTrail(ap)
                    }
                    s.ended = true
                }
                committed.append(s)
            } else {
                remaining.append(s)
            }
        }
        let wasOverlap = hadMultiTouchOverlap
        pendingStrokes = remaining
        if remaining.isEmpty { hadMultiTouchOverlap = false }

        let pts = collectPoints(committed)
        if !pts.isEmpty {
            delegate?.canvasWordCommit(
                points: pts, hasAnySwipe: computeHasAnySwipe(committed) || wasOverlap,
                literalTaps: computeLiteralTaps(committed), appendSpace: appendSpace, isAutoCommit: false)
        } else if appendSpace {
            delegate?.canvasLiteralChar(" ")
        }
    }

    /// When a swipe or two-thumb chord starts, any plain taps that were already finished belong to
    /// the previous word: commit them first.
    private func flushReleasedPureTaps(before cutoffMs: Double) {
        guard !pendingStrokes.isEmpty else { return }
        let prior = pendingStrokes.filter { $0.ended && $0.endTimeMs < cutoffMs }
        let remaining = pendingStrokes.filter { !($0.ended && $0.endTimeMs < cutoffMs) }
        guard !prior.isEmpty, !computeHasAnySwipe(prior) else { return }
        for i in prior.indices {
            for j in prior.indices where j > i {
                if max(prior[i].startTimeMs, prior[j].startTimeMs) < min(prior[i].endTimeMs, prior[j].endTimeMs) {
                    return
                }
            }
        }
        pendingStrokes = remaining
        hadMultiTouchOverlap = false
        let pts = collectPoints(prior)
        if !pts.isEmpty {
            delegate?.canvasWordCommit(
                points: pts, hasAnySwipe: false, literalTaps: computeLiteralTaps(prior),
                appendSpace: true, isAutoCommit: true)
        }
    }

    private func collectPoints(_ strokes: [PendingStroke]) -> [CanvasSample] {
        strokes.flatMap(\.points)
    }

    private func computeHasAnySwipe(_ strokes: [PendingStroke]) -> Bool {
        let threshold = Float(0.38 * keyLayout.keyWidth)
        for s in strokes where s.points.count >= 2 {
            let p0 = s.points[0]
            for p in s.points where hypotf(p.x - p0.x, p.y - p0.y) >= threshold {
                return true
            }
        }
        return false
    }

    private func centroidLetter(_ stroke: PendingStroke) -> String? {
        guard !stroke.points.isEmpty else { return nil }
        var sx: Float = 0, sy: Float = 0
        for p in stroke.points {
            sx += p.x
            sy += p.y
        }
        let n = Float(stroke.points.count)
        let hit = keyLayout.hitTest(CGPoint(x: CGFloat(sx / n), y: CGFloat(sy / n)), mode: .letters)
        return (hit?.kind == .letter) ? hit?.label : nil
    }

    private func computeLiteralTaps(_ strokes: [PendingStroke]) -> String {
        strokes.compactMap(centroidLetter).joined()
    }

    private func resolveSingleTapChar(_ stroke: PendingStroke, _ ap: ActivePointer) -> String? {
        if let ch = centroidLetter(stroke) { return ch }
        if let key = ap.initialKey, key.kind == .letter { return key.label }
        return nil
    }

    // MARK: - Accent / number popup

    private func openKeyPopup(_ ap: ActivePointer, key: KeyLayoutItem, rawOptions: [String]) {
        guard !popupOpen else { return }
        // Drop the stroke this press started so nothing decodes underneath.
        pendingStrokes.removeAll { $0.pointerID == ap.pointerID && !$0.ended }
        endTrail(ap)

        let options = shiftState != .off ? rawOptions.map { $0 == "ß" ? $0 : $0.uppercased() } : rawOptions
        let itemW: CGFloat = 36, itemH: CGFloat = 42, gap: CGFloat = 3, pad: CGFloat = 5
        let totalW = CGFloat(options.count) * itemW + CGFloat(options.count - 1) * gap + 2 * pad
        let maxLeft = max(4, bounds.width - totalW - 4)
        let left = min(max(key.rect.midX - totalW * 0.5, 4), maxLeft)
        let top = max(2, key.rect.minY - itemH - 8)

        popupRects = options.indices.map { i in
            CGRect(x: left + pad + CGFloat(i) * (itemW + gap), y: top + pad, width: itemW, height: itemH)
        }
        popupChars = options
        popupSelectedIdx = 0
        popupOpen = true
        haptic(true)

        popupContainerLayer.sublayers?.forEach { $0.removeFromSuperlayer() }
        popupContainerLayer.frame = bounds
        let bg = CALayer()
        bg.frame = CGRect(x: left, y: top, width: totalW, height: itemH + 2 * pad)
        bg.cornerRadius = 9
        bg.backgroundColor = (isDarkAppearance ? UIColor(white: 0.20, alpha: 0.98) : UIColor(white: 0.98, alpha: 0.98)).cgColor
        bg.borderColor = (isDarkAppearance ? UIColor(white: 0.55, alpha: 1) : UIColor(white: 0.45, alpha: 1)).cgColor
        bg.borderWidth = 1.5
        popupContainerLayer.addSublayer(bg)
        for (i, ch) in options.enumerated() {
            let cell = CALayer()
            cell.frame = popupRects[i]
            cell.cornerRadius = 6
            cell.name = "cell\(i)"
            let text = CATextLayer()
            text.string = ch
            text.fontSize = 20
            text.alignmentMode = .center
            text.contentsScale = UIScreen.main.scale
            text.frame = CGRect(x: 0, y: (itemH - 26) * 0.5, width: itemW, height: 26)
            text.name = "text"
            cell.addSublayer(text)
            popupContainerLayer.addSublayer(cell)
        }
        popupContainerLayer.isHidden = false
        renderPopupSelection()
    }

    private func renderPopupSelection() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for (i, _) in popupChars.enumerated() {
            guard let cell = popupContainerLayer.sublayers?.first(where: { $0.name == "cell\(i)" }) else { continue }
            let sel = (i == popupSelectedIdx)
            cell.backgroundColor = sel ? thumbColors[0].cgColor : UIColor.clear.cgColor
            if let text = cell.sublayers?.first as? CATextLayer {
                text.foregroundColor = (sel ? UIColor.black : (isDarkAppearance ? UIColor.white : UIColor.black)).cgColor
            }
        }
        CATransaction.commit()
    }

    private func updatePopupSelection(_ x: CGFloat) {
        guard popupOpen, !popupRects.isEmpty else { return }
        let best = popupRects.indices.min(by: { abs(x - popupRects[$0].midX) < abs(x - popupRects[$1].midX) }) ?? 0
        if best != popupSelectedIdx {
            popupSelectedIdx = best
            tick()
            renderPopupSelection()
        }
    }

    // MARK: - Punctuation chooser

    private func openRadialMenu(_ ap: ActivePointer) {
        guard !radialOpen else { return }
        radialOpenWork?.cancel()
        radialOpen = true
        haptic(true)

        let pad: CGFloat = 28
        func place(_ deg: CGFloat, _ r: CGFloat) -> CGPoint {
            let rad = deg * .pi / 180
            return CGPoint(
                x: min(max(radialAnchor.x + r * cos(rad), pad), bounds.width - pad),
                y: min(max(radialAnchor.y - r * sin(rad), pad), bounds.height - pad))
        }
        radialCenters = [172, 146, 120, 94, 68].map { place($0, 116) } + [158, 120, 82].map { place($0, 62) }

        if radialBubbleLayers.isEmpty {
            for symbol in Self.radialSymbols {
                let bubble = CAShapeLayer()
                let text = CATextLayer()
                text.string = symbol
                text.fontSize = 19
                text.alignmentMode = .center
                text.contentsScale = UIScreen.main.scale
                radialContainerLayer.addSublayer(bubble)
                radialContainerLayer.addSublayer(text)
                radialBubbleLayers.append(bubble)
                radialTextLayers.append(text)
            }
        }
        radialContainerLayer.frame = bounds
        radialContainerLayer.isHidden = false
        updateRadialSelection(ap.lastPoint)
        renderRadialMenu()
    }

    private func renderRadialMenu() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let bubbleR: CGFloat = 22
        for i in Self.radialSymbols.indices where i < radialCenters.count {
            let isOuter = i < Self.radialOuterSymbols.count
            let isSel = (i == radialSelectedIdx)
            let r = isSel ? bubbleR * 1.18 : (isOuter ? bubbleR * 1.04 : bubbleR)
            let c = radialCenters[i]
            let bubble = radialBubbleLayers[i]
            bubble.path = UIBezierPath(ovalIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)).cgPath
            bubble.fillColor = (isSel
                ? thumbColors[0]
                : (isDarkAppearance ? UIColor(white: 0.20, alpha: 0.98) : UIColor(white: 0.98, alpha: 0.98))).cgColor
            bubble.strokeColor = (isDarkAppearance ? UIColor(white: 0.55, alpha: 1.0) : UIColor(white: 0.45, alpha: 1.0)).cgColor
            bubble.lineWidth = isOuter ? 1.75 : 1.5
            let text = radialTextLayers[i]
            text.frame = CGRect(x: c.x - r, y: c.y - 12, width: 2 * r, height: 24)
            text.foregroundColor = (isSel ? UIColor.black : (isDarkAppearance ? UIColor.white : UIColor.black)).cgColor
        }
        CATransaction.commit()
    }

    private func updateRadialSelection(_ pt: CGPoint) {
        guard radialCenters.count == Self.radialSymbols.count else { return }
        func dist(_ i: Int) -> CGFloat { hypot(pt.x - radialCenters[i].x, pt.y - radialCenters[i].y) }
        let fromAnchor = hypot(pt.x - radialAnchor.x, pt.y - radialAnchor.y)
        if fromAnchor < 28 {
            if radialSelectedIdx != -1 {
                radialSelectedIdx = -1
                renderRadialMenu()
            }
            return
        }
        let outer = Array(Self.radialOuterSymbols.indices)
        let inner = Array(Self.radialOuterSymbols.count..<Self.radialSymbols.count)
        var best = -1
        if fromAnchor >= 88 {
            // Fast flicks always land on one of the five outer marks.
            best = outer.min(by: { dist($0) < dist($1) }) ?? -1
        } else if let nearInner = inner.min(by: { dist($0) < dist($1) }), dist(nearInner) <= 40 {
            best = nearInner
        } else {
            best = (outer + inner).min(by: { dist($0) < dist($1) }) ?? -1
        }
        if best != radialSelectedIdx, best >= 0 {
            radialSelectedIdx = best
            tick()
            renderRadialMenu()
        }
    }

    // MARK: - Swipe trails

    private func beginTrail(_ ap: ActivePointer, at pt: CGPoint) {
        let shape = CAShapeLayer()
        shape.fillColor = UIColor.clear.cgColor
        shape.strokeColor = thumbColors[ap.slot].withAlphaComponent(0.86).cgColor
        shape.lineWidth = 4.5
        shape.lineCap = .round
        shape.lineJoin = .round
        shape.actions = ["path": NSNull()]
        trailsContainerLayer.addSublayer(shape)
        let path = UIBezierPath()
        path.move(to: pt)
        ap.trailLayer = shape
        ap.trailPath = path
    }

    private func extendTrail(_ ap: ActivePointer, to pt: CGPoint) {
        guard let path = ap.trailPath, let shape = ap.trailLayer else { return }
        path.addLine(to: pt)
        shape.path = path.cgPath
    }

    private func endTrail(_ ap: ActivePointer) {
        guard let shape = ap.trailLayer else { return }
        ap.trailLayer = nil
        ap.trailPath = nil
        CATransaction.begin()
        CATransaction.setCompletionBlock { shape.removeFromSuperlayer() }
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 1.0
        fade.toValue = 0.0
        fade.duration = 0.32
        shape.opacity = 0
        shape.add(fade, forKey: "fade")
        CATransaction.commit()
    }

    // MARK: - Key rendering

    private func rebuildKeyLayers() {
        keysContainerLayer.sublayers?.forEach { $0.removeFromSuperlayer() }
        keyLayers.removeAll(keepingCapacity: true)
        keyTextLayers.removeAll(keepingCapacity: true)
        keysContainerLayer.frame = bounds
        trailsContainerLayer.frame = bounds

        let scale = max(1.0, window?.screen.scale ?? traitCollection.displayScale)
        for item in keyLayout.items(for: layoutMode) {
            let cap = CALayer()
            cap.frame = item.rect
            cap.cornerRadius = 6
            cap.actions = ["backgroundColor": NSNull()]

            let text = CATextLayer()
            text.alignmentMode = .center
            text.contentsScale = scale
            text.actions = ["string": NSNull(), "foregroundColor": NSNull(), "fontSize": NSNull(), "bounds": NSNull(), "position": NSNull()]
            cap.addSublayer(text)

            if layoutMode == .letters, item.kind == .letter, let hint = Self.topRowHints[item.label] {
                let hintLayer = CATextLayer()
                hintLayer.string = hint
                hintLayer.fontSize = 9.5
                hintLayer.alignmentMode = .right
                hintLayer.contentsScale = scale
                hintLayer.foregroundColor = UIColor(white: 0.62, alpha: 1).cgColor
                hintLayer.frame = CGRect(x: 0, y: 2, width: item.rect.width - 4, height: 12)
                cap.addSublayer(hintLayer)
            }

            keysContainerLayer.addSublayer(cap)
            keyLayers[item.id] = cap
            keyTextLayers[item.id] = text
        }
        refreshKeyLabels()
        refreshColors()
    }

    private func refreshKeyLabels() {
        let isNumMode = layoutMode == .numpad || layoutMode == .phonePad
        for item in keyLayout.items(for: layoutMode) {
            guard let text = keyTextLayers[item.id] else { continue }
            let label: String
            var fontSize: CGFloat
            var weight = UIFont.Weight.regular
            switch item.kind {
            case .letter:
                label = shiftState != .off ? item.displayLabel.uppercased() : item.displayLabel
                fontSize = 22
            case .symbolChar:
                label = item.displayLabel
                fontSize = isNumMode ? 24 : 21
            case .shift:
                label = shiftState == .capsLock ? "⇪" : item.displayLabel
                fontSize = 20
            case .returnKey:
                label = returnKeyLabel
                // Single symbols read small at word size; give them a bigger glyph.
                fontSize = label.count <= 2 ? 26 : 16
                weight = .bold
            case .space:
                label = item.displayLabel == "space" ? "" : item.displayLabel
                fontSize = 15
            case .emoji, .globe:
                label = item.displayLabel
                fontSize = 20
            case .backspace:
                label = item.displayLabel
                fontSize = 20
            default:
                label = item.displayLabel
                fontSize = 15
                weight = .medium
            }
            text.string = label
            text.font = UIFont.systemFont(ofSize: fontSize, weight: weight)
            text.fontSize = fontSize
            let h = ceil(fontSize * 1.25)
            text.frame = CGRect(x: 1, y: (item.rect.height - h) * 0.5, width: max(4, item.rect.width - 2), height: h)
        }
    }

    private func refreshColors() {
        let dark = isDarkAppearance
        backgroundColor = dark ? UIColor(red: 0.06, green: 0.09, blue: 0.16, alpha: 1) : UIColor(red: 0.82, green: 0.84, blue: 0.87, alpha: 1)
        let letterFill = dark ? UIColor(red: 0.20, green: 0.25, blue: 0.33, alpha: 1) : UIColor.white
        let actionFill = dark ? UIColor(red: 0.12, green: 0.16, blue: 0.23, alpha: 1) : UIColor(red: 0.68, green: 0.71, blue: 0.76, alpha: 1)
        let textColor = dark ? UIColor(white: 0.97, alpha: 1) : UIColor.black
        let isNumMode = layoutMode == .numpad || layoutMode == .phonePad

        var pressed: [String: Int] = [:]
        for ap in activePointers.values {
            if let key = keyLayout.hitTest(ap.lastPoint, mode: layoutMode) { pressed[key.id] = ap.slot }
        }

        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for item in keyLayout.items(for: layoutMode) {
            guard let cap = keyLayers[item.id], let text = keyTextLayers[item.id] else { continue }
            let isDigit = isNumMode && item.kind == .symbolChar && item.label.count == 1 && item.label.first!.isNumber
            let fill: UIColor
            if let slot = pressed[item.id] {
                fill = thumbColors[slot].withAlphaComponent(0.55)
            } else if item.kind == .shift, shiftState == .capsLock {
                fill = UIColor(red: 0.98, green: 0.62, blue: 0.11, alpha: 1)
            } else if item.kind == .shift, shiftState == .oneShot {
                fill = UIColor(red: 0.13, green: 0.83, blue: 0.93, alpha: 0.75)
            } else if item.kind == .returnKey {
                fill = UIColor(red: 0.03, green: 0.44, blue: 0.62, alpha: 1)
            } else if isNumMode {
                fill = isDigit ? letterFill : actionFill
            } else if item.kind == .letter || item.kind == .symbolChar || item.kind == .space {
                fill = letterFill
            } else {
                fill = actionFill
            }
            cap.backgroundColor = fill.cgColor
            text.foregroundColor = (item.kind == .returnKey ? UIColor.white : textColor).cgColor
        }
        CATransaction.commit()
    }
}
