import Foundation

// State shared between the host app and the keyboard extension through the app group.
// On iOS these are separate processes, so everything here is a small file plus a Darwin
// notification to say "something changed".

/// Typing preferences set in the host app and read by the keyboard.
public struct KeyboardPrefs: Codable, Equatable, Sendable {
    /// Delay after the last thumb lifts before a swiped word commits. -1 means wait for space.
    public var autoCommitDelayMs: Int = 20
    public var handedness: String = "left"
    public var hapticsEnabled: Bool = true
    public var autoCapEnabled: Bool = true
    public var doubleSpacePeriod: Bool = true
    public var keyboardHeightDp: Int = 236
    /// Whether the keyboard counts the words the user enters to rank its suggestions.
    public var learnWords: Bool = true
    /// Bumped by the app when the user deletes learned words; the keyboard clears its copy when it sees a new value.
    public var forgetWordsToken: Int = 0
    /// One-time request from the app for the keyboard to type out its learned words. See `LearnedWordsExport`.
    public var exportWordsToken: String = ""
    public var exportWordsExpires: Double = 0

    public init() {}

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let d = KeyboardPrefs()
        autoCommitDelayMs = try c.decodeIfPresent(Int.self, forKey: .autoCommitDelayMs) ?? d.autoCommitDelayMs
        handedness = try c.decodeIfPresent(String.self, forKey: .handedness) ?? d.handedness
        hapticsEnabled = try c.decodeIfPresent(Bool.self, forKey: .hapticsEnabled) ?? d.hapticsEnabled
        autoCapEnabled = try c.decodeIfPresent(Bool.self, forKey: .autoCapEnabled) ?? d.autoCapEnabled
        doubleSpacePeriod = try c.decodeIfPresent(Bool.self, forKey: .doubleSpacePeriod) ?? d.doubleSpacePeriod
        keyboardHeightDp = try c.decodeIfPresent(Int.self, forKey: .keyboardHeightDp) ?? d.keyboardHeightDp
        learnWords = try c.decodeIfPresent(Bool.self, forKey: .learnWords) ?? d.learnWords
        forgetWordsToken = try c.decodeIfPresent(Int.self, forKey: .forgetWordsToken) ?? d.forgetWordsToken
        exportWordsToken = try c.decodeIfPresent(String.self, forKey: .exportWordsToken) ?? d.exportWordsToken
        exportWordsExpires = try c.decodeIfPresent(Double.self, forKey: .exportWordsExpires) ?? d.exportWordsExpires
    }
}

/// Learned words live in the keyboard extension's own storage, which the app cannot read, and
/// without Full Access the extension cannot write anywhere the app can. So to export them the
/// app opens a text field holding a one-time marker; when the keyboard is shown in a field
/// ending with that marker, and the app's request is still fresh, it replaces the marker with
/// the learned words. Only the app can write the request, so no other app can ask for them.
public enum LearnedWordsExport {
    public static let header = "# DyadKeyboard learned words. U = word and count; B = previous word, word and count."
    public static let footer = "# end of learned words"
    public static func marker(token: String) -> String { "dyad-export:\(token)" }
}

/// What the keyboard did with the most recently finished practice prompt.
public struct PromptResult: Codable, Equatable, Sendable {
    public var sequence: Int
    public var event_count: Int
    public var calibration_added: Int
    public var saved_trace: Bool

    public init(sequence: Int, event_count: Int, calibration_added: Int, saved_trace: Bool) {
        self.sequence = sequence
        self.event_count = event_count
        self.calibration_added = calibration_added
        self.saved_trace = saved_trace
    }
}

/// Running totals from practice: per-key touch offsets plus a few counters for the Insights screen.
public struct CalibrationStats: Codable, Equatable, Sendable {
    public var sum_dx: [Double] = Array(repeating: 0, count: 26)
    public var sum_dy: [Double] = Array(repeating: 0, count: 26)
    public var n: [Int32] = Array(repeating: 0, count: 26)
    public var prompts: Int = 0
    /// Words in the practice sentences completed so far.
    public var words: Int = 0
    /// Time from first touch to last touch, summed over completed sentences.
    public var active_ms: Double = 0
    /// Touches that started on the left and right halves of the keyboard.
    public var left_touches: Int = 0
    public var right_touches: Int = 0

    public init() {}

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sum_dx = try c.decodeIfPresent([Double].self, forKey: .sum_dx) ?? sum_dx
        sum_dy = try c.decodeIfPresent([Double].self, forKey: .sum_dy) ?? sum_dy
        n = try c.decodeIfPresent([Int32].self, forKey: .n) ?? n
        prompts = try c.decodeIfPresent(Int.self, forKey: .prompts) ?? 0
        words = try c.decodeIfPresent(Int.self, forKey: .words) ?? 0
        active_ms = try c.decodeIfPresent(Double.self, forKey: .active_ms) ?? 0
        left_touches = try c.decodeIfPresent(Int.self, forKey: .left_touches) ?? 0
        right_touches = try c.decodeIfPresent(Int.self, forKey: .right_touches) ?? 0
    }

    public var isWellFormed: Bool { sum_dx.count == 26 && sum_dy.count == 26 && n.count == 26 }
    public var measurements: Int { n.reduce(0) { $0 + Int($1) } }
}

/// What "Undo" restores: the calibration that was in use before the last "Apply training"
/// (nil means the keyboard was on its built-in preset).
public struct PreviousCalibration: Codable, Equatable, Sendable {
    public var calibration: UserCalibration?
    public init(calibration: UserCalibration?) { self.calibration = calibration }
}

/// Solved per-key offsets, in the same shape as the Android calibration file.
public struct UserCalibration: Codable, Equatable, Sendable {
    public var version: Int = 1
    public var measurements: Int
    public var dx_norm: [Float]
    public var dy_norm: [Float]
    public var sigma_x_scale: Float
    public var sigma_y_scale: Float

    public init(measurements: Int, dx_norm: [Float], dy_norm: [Float], sigma_x_scale: Float, sigma_y_scale: Float) {
        self.measurements = measurements
        self.dx_norm = dx_norm
        self.dy_norm = dy_norm
        self.sigma_x_scale = sigma_x_scale
        self.sigma_y_scale = sigma_y_scale
    }
}

/// Written by the keyboard each time it appears, so the host app can show that it is set up.
public struct KeyboardHeartbeat: Codable, Equatable, Sendable {
    public var trie_word_count: Int
    public var last_seen_unix: Double

    public init(trie_word_count: Int, last_seen_unix: Double) {
        self.trie_word_count = trie_word_count
        self.last_seen_unix = last_seen_unix
    }
}

public enum SharedNotification {
    /// Host app -> keyboard: the active prompt or the preferences changed.
    public static let hostChanged = "com.funkhouserw.dyadkeyboard.host-changed"

    public static func post(_ name: String) {
        CFNotificationCenterPostNotification(
            CFNotificationCenterGetDarwinNotifyCenter(),
            CFNotificationName(name as CFString), nil, nil, true
        )
    }
}

extension AppGroupStore {
    public var prefsURL: URL { rootURL.appendingPathComponent("prefs.json") }
    public var promptResultURL: URL { rootURL.appendingPathComponent("prompt_result.json") }
    public var calibrationStatsURL: URL { rootURL.appendingPathComponent("calibration_stats.json") }
    public var userCalibrationURL: URL { rootURL.appendingPathComponent("calibration_user.json") }
    public var heartbeatURL: URL { rootURL.appendingPathComponent("keyboard_heartbeat.json") }
    public var previousCalibrationURL: URL { rootURL.appendingPathComponent("calibration_prev.json") }
    /// Every practice sentence the user has completed, one JSON record per line.
    public var practiceLogURL: URL { sessionJSONLURL(sessionID: Self.practiceSessionID) }
    public static let practiceSessionID = "practice"

    private func readJSON<T: Decodable>(_ type: T.Type, from url: URL) -> T? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }

    @discardableResult
    private func writeJSON<T: Encodable>(_ value: T, to url: URL) -> Bool {
        guard let data = try? JSONEncoder().encode(value) else { return false }
        return writeAtomic(data, to: url)
    }

    public func readPrefs() -> KeyboardPrefs { readJSON(KeyboardPrefs.self, from: prefsURL) ?? KeyboardPrefs() }

    @discardableResult
    public func writePrefs(_ prefs: KeyboardPrefs) -> Bool {
        let ok = writeJSON(prefs, to: prefsURL)
        SharedNotification.post(SharedNotification.hostChanged)
        return ok
    }

    public func readPromptResult() -> PromptResult? { readJSON(PromptResult.self, from: promptResultURL) }

    @discardableResult
    public func writePromptResult(_ result: PromptResult) -> Bool { writeJSON(result, to: promptResultURL) }

    public func readCalibrationStats() -> CalibrationStats {
        guard let stats = readJSON(CalibrationStats.self, from: calibrationStatsURL), stats.isWellFormed else {
            return CalibrationStats()
        }
        return stats
    }

    @discardableResult
    public func writeCalibrationStats(_ stats: CalibrationStats) -> Bool { writeJSON(stats, to: calibrationStatsURL) }

    public func readUserCalibration() -> UserCalibration? {
        guard let cal = readJSON(UserCalibration.self, from: userCalibrationURL),
              cal.dx_norm.count == 26, cal.dy_norm.count == 26 else { return nil }
        return cal
    }

    @discardableResult
    public func writeUserCalibration(_ cal: UserCalibration) -> Bool { writeJSON(cal, to: userCalibrationURL) }

    public var canUndoCalibration: Bool { FileManager.default.fileExists(atPath: previousCalibrationURL.path) }

    /// Puts a newly solved calibration into use and remembers the one it replaces.
    public func applyCalibration(_ cal: UserCalibration) {
        writeJSON(PreviousCalibration(calibration: readUserCalibration()), to: previousCalibrationURL)
        writeUserCalibration(cal)
        SharedNotification.post(SharedNotification.hostChanged)
    }

    /// Restores whatever was in use before the last apply. Returns false if there is nothing to undo.
    @discardableResult
    public func undoCalibration() -> Bool {
        guard let prev = readJSON(PreviousCalibration.self, from: previousCalibrationURL) else { return false }
        if let cal = prev.calibration {
            writeUserCalibration(cal)
        } else {
            try? FileManager.default.removeItem(at: userCalibrationURL)
        }
        try? FileManager.default.removeItem(at: previousCalibrationURL)
        SharedNotification.post(SharedNotification.hostChanged)
        return true
    }

    /// Forgets everything learned on this device, including the saved practice sentences.
    public func resetCalibration() {
        for url in [calibrationStatsURL, userCalibrationURL, previousCalibrationURL, practiceLogURL] {
            try? FileManager.default.removeItem(at: url)
        }
        SharedNotification.post(SharedNotification.hostChanged)
    }

    public func readHeartbeat() -> KeyboardHeartbeat? { readJSON(KeyboardHeartbeat.self, from: heartbeatURL) }

    @discardableResult
    public func writeHeartbeat(_ beat: KeyboardHeartbeat) -> Bool { writeJSON(beat, to: heartbeatURL) }
}
