import XCTest

/// Walks through the app's own screens on a simulator: practice, apply/undo, insights, settings.
final class AppFlowTests: XCTestCase {
    let app = XCUIApplication(bundleIdentifier: "com.funkhouserw.dyadkeyboard")
    var outDir: String { ProcessInfo.processInfo.environment["SMOKE_OUT"] ?? "/tmp/dyad_smoke" }

    func shot(_ name: String) {
        try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(outDir)/\(name).png"))
    }

    // Keyboard hosted by the app's practice field on an iPhone 17 simulator (402 x 874 pt):
    // it sits at the very bottom, with no system row under it.
    func at(_ x: CGFloat, _ y: CGFloat) -> XCUICoordinate {
        app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0)).withOffset(CGVector(dx: x, dy: y))
    }
    func rowY(_ row: Int) -> CGFloat { 638 + 33 + CGFloat(row) * 56.75 }
    func letter(_ ch: Character) -> XCUICoordinate {
        let rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
        for (r, row) in rows.enumerated() {
            guard let i = row.firstIndex(of: ch) else { continue }
            let col = CGFloat(row.distance(from: row.startIndex, to: i))
            let rowW = CGFloat(row.count) * 35.8 + CGFloat(row.count - 1) * 4
            let startX = r == 0 ? 4 : (402 - rowW) / 2
            return at(startX + col * 39.8 + 17.9, rowY(r))
        }
        return at(201, rowY(1))
    }
    /// One gesture per word: a swipe from its first letter to its last, or a tap plus space.
    func typeWord(_ word: Substring) {
        let letters = word.filter(\.isLetter)
        guard let first = letters.first, let last = letters.last else { return }
        if letters.count == 1 || first == last {
            letter(first).tap()
            tapSpace()
        } else {
            letter(first).press(forDuration: 0.05, thenDragTo: letter(last), withVelocity: 500, thenHoldForDuration: 0.05)
        }
    }
    func tapSpace() { at(187, rowY(3)).tap() }
    func element(_ id: String) -> XCUIElement { app.descendants(matching: .any).matching(identifier: id).firstMatch }

    func testPracticeApplyUndo() {
        app.launch()
        let start = element("start-practice")
        XCTAssertTrue(start.waitForExistence(timeout: 10))
        start.tap()
        let sentence = element("practice-sentence")
        XCTAssertTrue(sentence.waitForExistence(timeout: 10))
        sleep(4)   // first appearance of the hosted keyboard loads the word list and model

        for n in 0..<2 {
            let text = sentence.label
            print("FLOW typing [\(text)]")
            for word in text.split(separator: " ") {
                typeWord(word)
            }
            if n == 0 { shot("b1_after_first_sentence") }
            // The screen moves to the next sentence by itself.
            let moved = NSPredicate(format: "label != %@", text)
            let waited = XCTWaiter().wait(for: [expectation(for: moved, evaluatedWith: sentence)], timeout: 8)
            print("FLOW advanced after sentence \(n + 1): \(waited == .completed)")
            XCTAssertEqual(waited, .completed, "typing every word should move to the next sentence")
        }
        shot("b2_third_sentence")
        app.buttons["Done"].tap()
        XCTAssertTrue(start.waitForExistence(timeout: 10))
        sleep(1)
        shot("b3_round_done")

        let apply = element("apply-training")
        let undo = element("undo-training")
        print("FLOW apply enabled=\(apply.isEnabled) undo enabled=\(undo.isEnabled)")
        XCTAssertTrue(apply.isEnabled, "two typed sentences should be enough to apply")
        XCTAssertFalse(undo.isEnabled)
        apply.tap()
        sleep(1)
        shot("b4_applied")
        print("FLOW after apply: apply enabled=\(apply.isEnabled) undo enabled=\(undo.isEnabled)")
        XCTAssertFalse(apply.isEnabled)
        XCTAssertTrue(undo.isEnabled)

        element("tab-insights").tap()
        XCTAssertTrue(element("aim-map").waitForExistence(timeout: 5))
        shot("b5_insights")
        app.swipeUp()
        shot("b5_insights_lower")

        element("tab-settings").tap()
        sleep(1)
        shot("b6_settings")
        app.swipeUp()
        sleep(1)
        shot("b6_settings_lower")
        print("FLOW export enabled=\(element("export-training").isEnabled)")
        XCTAssertTrue(element("export-training").isEnabled)

        element("tab-practice").tap()
        undo.tap()
        sleep(1)
        shot("b7_undone")
        print("FLOW after undo: apply enabled=\(apply.isEnabled) undo enabled=\(undo.isEnabled)")
        XCTAssertTrue(apply.isEnabled)
        XCTAssertFalse(undo.isEnabled)
    }
}
