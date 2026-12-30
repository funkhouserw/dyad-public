import XCTest
import UIKit
@testable import KeymonkUI

/// A touch whose position, time and phase the test controls, so two thumbs can be simulated.
final class FakeTouch: UITouch {
    var point: CGPoint = .zero
    var time: TimeInterval = 0
    var fakePhase: UITouch.Phase = .began
    override func location(in view: UIView?) -> CGPoint { point }
    override var timestamp: TimeInterval { time }
    override var phase: UITouch.Phase { fakePhase }
    override var majorRadius: CGFloat { 20 }
}

final class Recorder: KeyboardCanvasDelegate {
    var log: [String] = []
    func canvasLayoutChanged(_ layout: KeyLayout) {}
    func canvasRawTouch(_ sample: CanvasSample) {}
    func canvasLivePreview(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String) {}
    func canvasWordCommit(points: [CanvasSample], hasAnySwipe: Bool, literalTaps: String, appendSpace: Bool, isAutoCommit: Bool) {
        log.append("commit(taps=\(literalTaps) swipe=\(hasAnySwipe) space=\(appendSpace) auto=\(isAutoCommit))")
    }
    func canvasLiteralChar(_ text: String) { log.append("literal(\(text))") }
    func canvasDirectTapChar(_ text: String) { log.append("direct(\(text))") }
    func canvasBackspaceTap(hadPendingStrokes: Bool) { log.append("backspace") }
    func canvasBackspaceWordSwipe() { log.append("wordDelete") }
    func canvasPeriodTap() { log.append("period") }
    func canvasPunctuationSelected(_ symbol: String) { log.append("punct(\(symbol))") }
    func canvasReturnTap() { log.append("return") }
    func canvasShiftStateChanged(_ state: ShiftState) { log.append("shift(\(state))") }
    func canvasCursorMove(_ delta: Int) { log.append("cursor(\(delta))") }
    func canvasSpaceLongPress() { log.append("spaceLong") }
    func canvasEmojiToggleTap() { log.append("emoji") }
    func canvasGlobeTap() { log.append("globe") }
}

final class CanvasTouchTests: XCTestCase {
    var canvas: KeyboardCanvasView!
    var rec: Recorder!
    var layout: KeyLayout!
    var clock: TimeInterval = 1000

    override func setUp() {
        canvas = KeyboardCanvasView(frame: CGRect(x: 0, y: 0, width: 402, height: 236))
        rec = Recorder()
        canvas.delegate = rec
        canvas.hapticsEnabled = false
        canvas.autoCommitEnabled = true
        canvas.autoCommitDelayMs = 20
        canvas.layoutIfNeeded()
        layout = KeyLayout.generate(width: 402, height: 236, includeGlobe: false)
    }

    func center(_ id: String) -> CGPoint {
        let item = layout.items(for: .letters).first { $0.id == id || $0.label == id }!
        return CGPoint(x: item.rect.midX, y: item.rect.midY)
    }
    func down(_ id: String) -> FakeTouch {
        let t = FakeTouch(); t.point = center(id); clock += 0.03; t.time = clock; t.fakePhase = .began
        canvas.touchesBegan([t], with: nil); return t
    }
    func move(_ t: FakeTouch, to p: CGPoint) {
        clock += 0.012; t.time = clock; t.point = p; t.fakePhase = .moved
        canvas.touchesMoved([t], with: nil)
    }
    func up(_ t: FakeTouch) {
        clock += 0.03; t.time = clock; t.fakePhase = .ended
        canvas.touchesEnded([t], with: nil)
    }
    func settle(_ seconds: TimeInterval = 0.25) {
        RunLoop.current.run(until: Date().addingTimeInterval(seconds))
    }
    func glide(_ t: FakeTouch, to id: String) {
        let a = t.point, b = center(id)
        for i in 1...12 { let f = CGFloat(i) / 12; move(t, to: CGPoint(x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f)) }
    }

    func testTwoThumbChordCommitsOnLift() {
        let s = down("s"); let o = down("o")
        up(o); up(s)
        settle()
        print("UNIT chord: \(rec.log)")
        XCTAssertEqual(rec.log, ["commit(taps=so swipe=true space=false auto=true)"])
    }

    func testChordReleasedInOtherOrder() {
        let s = down("s"); let o = down("o")
        up(s); up(o)
        settle()
        print("UNIT chord2: \(rec.log)")
        XCTAssertEqual(rec.log.count, 1)
        XCTAssertTrue(rec.log.first?.contains("taps=so") == true && rec.log.first?.contains("auto=true") == true)
    }

    func testSwipeCommitsOnLift() {
        let t = down("t"); glide(t, to: "o"); up(t)
        settle()
        print("UNIT swipe: \(rec.log)")
        XCTAssertEqual(rec.log.count, 1)
        XCTAssertTrue(rec.log[0].contains("swipe=true") && rec.log[0].contains("auto=true"))
    }

    func testTwoThumbSwipeIsOneWord() {
        let a = down("t"); glide(a, to: "h")
        let b = down("i"); glide(b, to: "n")
        up(a); glide(b, to: "k"); up(b)
        settle()
        print("UNIT two-thumb swipe: \(rec.log)")
        XCTAssertEqual(rec.log.count, 1)
    }

    func testSeparateTapsDoNotAutoCommit() {
        up(down("h")); up(down("i"))
        settle()
        print("UNIT taps: \(rec.log)")
        XCTAssertFalse(rec.log.contains { $0.contains("auto=true") })
        up(down("space"))
        settle()
        print("UNIT taps+space: \(rec.log)")
        XCTAssertTrue(rec.log.contains { $0.contains("taps=hi") && $0.contains("space=true") })
    }

    func testBackspaceHoldRepeats() {
        let t = down("backspace")
        settle(1.0)
        up(t)
        print("UNIT backspace hold: \(rec.log.count) events")
        XCTAssertGreaterThan(rec.log.filter { $0 == "backspace" }.count, 8)
    }

    func testPeriodPullSelectsQuestionMark() {
        let t = down(".")
        let c = t.point
        let rad = 146 * CGFloat.pi / 180
        move(t, to: CGPoint(x: c.x + cos(rad) * 60, y: c.y - sin(rad) * 60))
        move(t, to: CGPoint(x: c.x + cos(rad) * 116, y: c.y - sin(rad) * 116))
        up(t)
        settle(0.1)
        print("UNIT period pull: \(rec.log)")
        XCTAssertEqual(rec.log, ["punct(?)"])
    }
}
