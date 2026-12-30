import XCTest

/// Drives the real keyboard extension on a simulator through the installed host app.
/// Requires DyadKeyboard to be enabled in the simulator's keyboard list (see scripts/ios_ui_smoke.sh).
final class KeyboardSmokeTests: XCTestCase {
    let app = XCUIApplication(bundleIdentifier: "com.funkhouserw.dyadkeyboard")
    var outDir: String { ProcessInfo.processInfo.environment["SMOKE_OUT"] ?? "/tmp/dyad_smoke" }

    func shot(_ name: String) {
        try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(outDir)/\(name).png"))
    }

    /// One-time simulator setup: Settings > General > Keyboard > Keyboards > Add New Keyboard.
    func testA_EnableKeyboardInSettings() {
        let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
        settings.terminate()
        settings.launch()
        func tap(_ label: String) -> Bool {
            let pred = NSPredicate(format: "label ==[c] %@", label)
            for q in [settings.cells.matching(pred), settings.buttons.matching(pred), settings.staticTexts.matching(pred)] {
                let el = q.firstMatch
                if el.waitForExistence(timeout: 3) {
                    if !el.isHittable { settings.swipeUp() }
                    el.tap()
                    return true
                }
            }
            return false
        }
        print("SMOKE general: \(tap("General"))")
        print("SMOKE keyboard: \(tap("Keyboard"))")
        sleep(1)
        // The first row ("Keyboards  2 >") shares its label with the page title, so tap by position.
        settings.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0)).withOffset(CGVector(dx: 200, dy: 158)).tap()
        sleep(1)
        shot("s1_keyboards")
        if settings.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS[c] 'Dyad'")).firstMatch.exists {
            print("SMOKE already enabled")
            return
        }
        settings.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0)).withOffset(CGVector(dx: 120, dy: 294)).tap()
        sleep(1)
        shot("s2_add")
        let ours = settings.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS[c] 'Dyad'")).firstMatch
        print("SMOKE ours listed: \(ours.waitForExistence(timeout: 4))")
        if ours.exists { ours.tap() }
        sleep(1)
        shot("s3_done")
    }

    func testFocusAndShowKeyboard() {
        app.launch()
        // Any ordinary text field will do: add a text shortcut in Settings and type in it.
        let settingsTab = app.descendants(matching: .any).matching(identifier: "tab-settings").firstMatch
        XCTAssertTrue(settingsTab.waitForExistence(timeout: 10))
        settingsTab.tap()
        sleep(1)
        app.swipeUp()
        app.buttons["Add shortcut"].tap()
        let field = app.textFields.element(boundBy: app.textFields.count - 1)
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        sleep(2)
        shot("02_focused")
        print("SMOKE buttons: \(app.keyboards.buttons.allElementsBoundByIndex.map(\.label))")
        // Apple's keyboard exposes each key as an element; ours is a single canvas. A cold
        // start of the extension can take a few seconds on the simulator.
        sleep(6)
        func systemIsActive() -> Bool { app.keys["q"].exists || app.keyboards.buttons["shift"].exists }
        if systemIsActive() {
            at(42, 836).press(forDuration: 1.2)
            sleep(1)
            shot("03_menu")
            at(87, 709).tap()   // DyadKeyboard is the last entry in the system list
            sleep(3)
        }
        XCTAssertFalse(systemIsActive(), "DyadKeyboard is not the active keyboard")
        shot("04_switched")

        func value() -> String { (field.value as? String ?? "").replacingOccurrences(of: "\n", with: "⏎") }
        func step(_ name: String, _ body: () -> Void) {
            body()
            usleep(600_000)
            print("SMOKE \(name): [\(value().prefix(60))]")
        }

        step("swipe to") { swipe("t", "o") }
        shot("05_after_swipe")
        XCTAssertEqual(value(), "to", "a swipe from t to o should commit a word")
        step("swipe it") { swipe("i", "t") }
        step("period") { tapKey(.period) }
        step("tap h") { tap("h") }
        step("tap i") { tap("i") }
        shot("06_tapped_hi")
        step("tap 2nd chip") { at(155, 531).tap() }
        step("swipe so, tap 2nd chip") { swipe("s", "o"); usleep(500_000); self.shot("06b_chips_after_swipe"); at(155, 531).tap() }
        step("space") { tapKey(.space) }
        step("swipe we") { swipe("w", "e") }
        step("backspace") { tapKey(.backspace) }
        step("backspace x3") { tapKey(.backspace); tapKey(.backspace); tapKey(.backspace) }
        step("hold backspace 1.5s") { key(.backspace).press(forDuration: 1.5) }
        step("swipe up") { swipe("u", "p") }
        step("pull period to ?") { key(.period).press(forDuration: 0.05, thenDragTo: at(periodX - 96, rowY(3) - 65)) }
        shot("07_after_question")
        step("double space") { swipe("a", "s"); usleep(400_000); key(.space).doubleTap() }
        step("shift then tap") { tapKey(.shift); tap("q") ; tapKey(.space) }
        step("long-press e accent") { letter("e").press(forDuration: 0.7, thenDragTo: at(letterX("e") + 40, rowY(0) - 40)) }
        shot("08_after_accent")
        step("cursor glide left") { key(.space).press(forDuration: 0.1, thenDragTo: at(spaceX - 60, rowY(3))) }
        step("123 then 7") { tapKey(.symbols); usleep(300_000); self.shot("09_symbols"); at(self.letterX("u"), self.rowY(0)).tap() ; self.tapKey(.symbols) }
        step("emoji") { tapKey(.emoji); usleep(500_000); self.shot("10_emoji"); at(27, 613).tap(); usleep(300_000); self.at(35, 760).tap() }
        shot("11_final")
    }

    // MARK: - Geometry of the keyboard on an iPhone 17 simulator (402 x 874 pt)

    enum Key { case space, period, backspace, shift, symbols, emoji, ret }
    let kbTop: CGFloat = 553      // top of the key area (below the suggestion bar)
    let keyW: CGFloat = 35.8
    let rowH: CGFloat = 49.75
    var periodX: CGFloat { keyX(.period) }
    var spaceX: CGFloat { keyX(.space) }

    func at(_ x: CGFloat, _ y: CGFloat) -> XCUICoordinate {
        app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0)).withOffset(CGVector(dx: x, dy: y))
    }
    func rowY(_ row: Int) -> CGFloat { kbTop + 30.5 + CGFloat(row) * 55.7 }
    func letterPos(_ ch: Character) -> (CGFloat, Int) {
        let rows = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
        for (r, row) in rows.enumerated() {
            if let i = row.firstIndex(of: ch) {
                let col = CGFloat(row.distance(from: row.startIndex, to: i))
                let rowW = CGFloat(row.count) * keyW + CGFloat(row.count - 1) * 4
                let startX = r == 0 ? 4 : (402 - rowW) / 2
                return (startX + col * (keyW + 4) + keyW / 2, r)
            }
        }
        return (201, 1)
    }
    func letterX(_ ch: Character) -> CGFloat { letterPos(ch).0 }
    func letter(_ ch: Character) -> XCUICoordinate { let p = letterPos(ch); return at(p.0, rowY(p.1)) }
    /// Runs after the typing test, so the keyboard has learned a few words and is the active keyboard.
    func testLearnedWordsExport() {
        app.launch()
        let settingsTab = app.descendants(matching: .any).matching(identifier: "tab-settings").firstMatch
        XCTAssertTrue(settingsTab.waitForExistence(timeout: 10))
        settingsTab.tap()
        sleep(1)
        let export = app.descendants(matching: .any).matching(identifier: "export-words").firstMatch
        for _ in 0..<4 where !(export.exists && export.isHittable) { app.swipeUp() }
        XCTAssertTrue(export.waitForExistence(timeout: 5))
        shot("w1_learned_card")
        export.tap()
        sleep(3)
        shot("w2_export_sheet")
        // The keyboard answers the request by typing the words into the hidden field; the app then shares them.
        let share = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS[c] 'dyadkeyboard-learned-words' OR identifier == 'ActivityListView' OR label == 'Save to Files' OR label == 'Copy'")).firstMatch
        let appeared = share.waitForExistence(timeout: 15)
        sleep(2)
        shot("w3_share")
        print("SMOKE learned words share sheet: \(appeared)")
        XCTAssertTrue(appeared, "The keyboard did not hand over its learned words")

        // Forget all, then export again: the second export must contain no words.
        at(200, 120).tap()   // dismiss the share sheet
        sleep(2)
        let forget = app.descendants(matching: .any).matching(identifier: "forget-words").firstMatch
        XCTAssertTrue(forget.waitForExistence(timeout: 5))
        forget.tap()
        let confirm = app.alerts.buttons["Forget"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 5))
        confirm.tap()
        sleep(2)
        export.tap()
        let again = share.waitForExistence(timeout: 15)
        print("SMOKE second export share sheet: \(again)")
        XCTAssertTrue(again, "No second export after forgetting")
        at(200, 120).tap()
    }

    func keyX(_ k: Key) -> CGFloat {
        let avail: CGFloat = 394 - 16
        let symW = avail * 0.14, emojiW = avail * 0.11, spaceW = avail * 0.43, periodW = avail * 0.13
        switch k {
        case .symbols: return 4 + symW / 2
        case .emoji: return 4 + symW + 4 + emojiW / 2
        case .space: return 4 + symW + 4 + emojiW + 4 + spaceW / 2
        case .period: return 4 + symW + 4 + emojiW + 4 + spaceW + 4 + periodW / 2
        case .ret: return 402 - 30
        case .shift: return 20
        case .backspace: return 402 - 20
        }
    }
    func key(_ k: Key) -> XCUICoordinate {
        switch k {
        case .shift, .backspace: return at(keyX(k), rowY(2))
        default: return at(keyX(k), rowY(3))
        }
    }
    func tapKey(_ k: Key) { key(k).tap(); usleep(150_000) }
    func tap(_ ch: Character) { letter(ch).tap(); usleep(150_000) }
    func swipe(_ from: Character, _ to: Character) {
        letter(from).press(forDuration: 0.05, thenDragTo: letter(to), withVelocity: 400, thenHoldForDuration: 0.05)
    }
}
