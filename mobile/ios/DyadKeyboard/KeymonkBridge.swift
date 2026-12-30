import Foundation
import KeymonkUI
import React
import UIKit

/// iOS implementation of the host-app bridge defined in mobile/src/bridgeContract.ts.
///
/// The keyboard is a separate process on iOS, so this class never sees touches. It writes prompts
/// and preferences to the shared app group, tells the keyboard something changed, and reads back
/// what the keyboard reports.
@objc(KeymonkBridge)
final class KeymonkBridge: NSObject {
    private let store = AppGroupStore.shared
    private let queue = DispatchQueue(label: "com.funkhouserw.dyadkeyboard.bridge")
    /// Sequence number of the prompt the keyboard is currently recording. Guarded by `queue`.
    private var sequence = Int(Date().timeIntervalSince1970) % 1_000_000
    private var activePayload: [String: Any]?

    @objc static func requiresMainQueueSetup() -> Bool { false }

    private static let keyboardBundleID = "com.funkhouserw.dyadkeyboard.keyboard"

    // MARK: - Keyboard status

    @objc func getKeyboardStatus(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            // iOS lists the user's enabled keyboards, including third-party ones, in this default.
            let enabledList = UserDefaults.standard.stringArray(forKey: "AppleKeyboards") ?? []
            let enabled = enabledList.contains { $0.hasPrefix(Self.keyboardBundleID) }
            let beat = self.store.readHeartbeat()
            resolve([
                "enabled": enabled || beat != nil,
                // iOS does not say which keyboard is showing; "has it ever appeared" is the best signal.
                "selected": beat != nil,
            ] as [String: Any])
        }
    }

    @objc func openKeyboardSettings(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        DispatchQueue.main.async {
            if let url = URL(string: UIApplication.openSettingsURLString) {
                UIApplication.shared.open(url)
            }
            resolve(nil)
        }
    }

    /// iOS has no system keyboard picker an app can open; the globe key does this job.
    @objc func showKeyboardPicker(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        resolve(nil)
    }

    // MARK: - Practice prompts

    @objc func loadPromptBundle(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            guard let url = Bundle.main.url(forResource: "prompts_v1", withExtension: "json"),
                  let text = try? String(contentsOf: url, encoding: .utf8) else {
                reject("E_PROMPTS", "prompts_v1.json is not bundled", nil)
                return
            }
            resolve(text)
        }
    }

    private func writeActiveState(active: Bool, completedSequence: Int? = nil, completedFlag: String? = nil) {
        let p = activePayload ?? [:]
        let state = ActiveCollectionState(
            active: active,
            session_id: p["sessionId"] as? String ?? "session_default",
            prompt_id: p["promptId"] as? String ?? "",
            prompt: p["prompt"] as? String ?? "",
            prompt_category: p["category"] as? String ?? "general",
            language: p["language"] as? String ?? "en",
            sequence: sequence,
            last_completed_sequence: completedSequence,
            last_completed_flag: completedFlag,
            updated_at_iso: "",
            is_tutor: false,
            input_mode: (p["inputMode"] as? String) == "one_hand" ? "one_hand" : "two_thumb"
        )
        _ = store.writeActivePrompt(state)
        SharedNotification.post(SharedNotification.hostChanged)
    }

    @objc func setActivePrompt(_ payloadJson: String, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            guard let data = payloadJson.data(using: .utf8),
                  let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
                reject("E_SET_PROMPT", "Invalid prompt payload", nil)
                return
            }
            // Re-arming the same prompt (app returning to the foreground) must not discard what the
            // keyboard has buffered, so only a different prompt gets a new sequence number.
            let same = (self.activePayload?["promptId"] as? String) == (obj["promptId"] as? String)
                && (self.activePayload?["sessionId"] as? String) == (obj["sessionId"] as? String)
                && (self.activePayload?["prompt"] as? String) == (obj["prompt"] as? String)
            if !same { self.sequence += 1 }
            self.activePayload = obj
            self.writeActiveState(active: true)
            resolve(nil)
        }
    }

    @objc func clearActivePrompt(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            // Leaving the screen discards the unfinished prompt instead of saving it as "ok".
            let finished = self.sequence
            self.sequence += 1
            self.activePayload = nil
            self.writeActiveState(active: false, completedSequence: finished, completedFlag: "redo")
            resolve(nil)
        }
    }

    @objc func finalizePrompt(_ flag: String, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            let clean = flag.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            guard self.activePayload != nil else {
                resolve(["saved": false, "eventCount": 0, "path": "", "calibrationAdded": 0] as [String: Any])
                return
            }
            let finished = self.sequence
            self.sequence += 1
            // The same prompt stays armed under the new sequence until the screen sets the next one.
            self.writeActiveState(active: true, completedSequence: finished, completedFlag: clean)

            if clean != "ok" {
                resolve(["saved": false, "eventCount": 0, "path": "", "calibrationAdded": 0] as [String: Any])
                return
            }

            // The keyboard reports back through a file; give it a moment to handle the notification.
            var result: PromptResult?
            for _ in 0..<12 {
                if let r = self.store.readPromptResult(), r.sequence == finished {
                    result = r
                    break
                }
                Thread.sleep(forTimeInterval: 0.05)
            }
            resolve([
                "saved": result?.saved_trace ?? false,
                "eventCount": result?.event_count ?? 0,
                "path": self.store.practiceLogURL.path,
                "calibrationAdded": result?.calibration_added ?? 0,
            ] as [String: Any])
        }
    }

    // MARK: - Training

    // Values match the Android implementation (LocalStore.kt) and eval/fit_calibration.py.
    private static let minMeasurements = 40
    private static let priorStrength: Float = 6
    private static let offsetScale: Float = 0.75

    private func practiceRecordCount() -> Int {
        guard let text = try? String(contentsOf: store.practiceLogURL, encoding: .utf8) else { return 0 }
        return text.split(whereSeparator: \.isNewline).filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }.count
    }

    private func trainingSummary() -> [String: Any] {
        let stats = store.readCalibrationStats()
        let applied = store.readUserCalibration()
        let total = stats.measurements
        let keys: [[String: Any]] = (0..<26).map { i in
            let n = Double(stats.n[i])
            return [
                "key": String(UnicodeScalar(UInt8(97 + i))),
                "n": Int(stats.n[i]),
                "dx": n > 0 ? stats.sum_dx[i] / n : 0,
                "dy": n > 0 ? stats.sum_dy[i] / n : 0,
            ]
        }
        return [
            "measurements": total,
            "prompts": stats.prompts,
            "words": stats.words,
            "activeMs": stats.active_ms,
            "leftTouches": stats.left_touches,
            "rightTouches": stats.right_touches,
            "minMeasurements": Self.minMeasurements,
            "trained": applied != nil,
            "appliedMeasurements": applied?.measurements ?? 0,
            "canApply": total >= Self.minMeasurements && total != (applied?.measurements ?? 0),
            "canUndo": store.canUndoCalibration,
            "recordCount": practiceRecordCount(),
            "exportBytes": NSNumber(value: store.fileSizeBytes(at: store.practiceLogURL)),
            "keys": keys,
        ]
    }

    @objc func getTrainingSummary(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async { resolve(self.trainingSummary()) }
    }

    @objc func applyTraining(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            let stats = self.store.readCalibrationStats()
            guard stats.measurements >= Self.minMeasurements else {
                reject("E_NOT_ENOUGH", "Not enough practice yet", nil)
                return
            }
            var dx = [Float](repeating: 0, count: 26)
            var dy = [Float](repeating: 0, count: 26)
            guard km_calibration_solve(stats.sum_dx, stats.sum_dy, stats.n, Self.priorStrength, Self.offsetScale, &dx, &dy) == 1 else {
                reject("E_SOLVE", "Could not work out a calibration from this practice", nil)
                return
            }
            self.store.applyCalibration(UserCalibration(
                measurements: stats.measurements, dx_norm: dx, dy_norm: dy,
                sigma_x_scale: 1.10, sigma_y_scale: 0.80))
            resolve(self.trainingSummary())
        }
    }

    @objc func undoTraining(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.store.undoCalibration()
            resolve(self.trainingSummary())
        }
    }

    @objc func resetTraining(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.store.resetCalibration()
            resolve(self.trainingSummary())
        }
    }

    /// Opens the share sheet with the practice log: every practice sentence and the touches
    /// recorded for it. Nothing leaves the device unless the user picks a destination here.
    @objc func exportTrainingData(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        let url = store.practiceLogURL
        guard FileManager.default.fileExists(atPath: url.path) else {
            reject("E_NOT_FOUND", "No practice data yet", nil)
            return
        }
        DispatchQueue.main.async { self.presentShareSheet(url, resolve: resolve, reject: reject) }
    }

    // MARK: - Preferences

    private func updatePrefs(_ mutate: (inout KeyboardPrefs) -> Void) {
        var prefs = store.readPrefs()
        mutate(&prefs)
        store.writePrefs(prefs)
    }

    @objc func getAutoCommitDelayMs(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async { resolve(self.store.readPrefs().autoCommitDelayMs) }
    }

    @objc func setAutoCommitDelayMs(_ delayMs: NSNumber, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.updatePrefs { $0.autoCommitDelayMs = delayMs.intValue }
            resolve(nil)
        }
    }

    @objc func getHandedness(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async { resolve(self.store.readPrefs().handedness) }
    }

    @objc func setHandedness(_ mode: String, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            let clean = ["left", "right", "neutral"].contains(mode) ? mode : "left"
            self.updatePrefs { $0.handedness = clean }
            resolve(nil)
        }
    }

    @objc func getTypingPrefs(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            let p = self.store.readPrefs()
            resolve([
                "hapticsEnabled": p.hapticsEnabled,
                "autoCapEnabled": p.autoCapEnabled,
                "doubleSpacePeriod": p.doubleSpacePeriod,
                "keyboardHeightDp": p.keyboardHeightDp,
            ] as [String: Any])
        }
    }

    @objc func setTypingPrefs(_ hapticsEnabled: Bool, autoCapEnabled: Bool, doubleSpacePeriod: Bool, keyboardHeightDp: NSNumber, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.updatePrefs {
                $0.hapticsEnabled = hapticsEnabled
                $0.autoCapEnabled = autoCapEnabled
                $0.doubleSpacePeriod = doubleSpacePeriod
                $0.keyboardHeightDp = keyboardHeightDp.intValue
            }
            resolve(nil)
        }
    }

    // MARK: - Learned words

    private func learnedWords() -> [String: Any] {
        // The counts live in the keyboard extension's storage, which the app cannot read.
        ["enabled": store.readPrefs().learnWords, "count": 0, "countKnown": false]
    }

    @objc func getLearnedWords(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async { resolve(self.learnedWords()) }
    }

    @objc func setLearnWords(_ enabled: Bool, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.updatePrefs { $0.learnWords = enabled }
            resolve(self.learnedWords())
        }
    }

    @objc func forgetLearnedWords(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.updatePrefs { $0.forgetWordsToken += 1 }
            resolve(self.learnedWords())
        }
    }

    /// Starts a learned-words export and returns the marker the export field must hold.
    @objc func beginLearnedWordsExport(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            let token = UUID().uuidString.lowercased()
            self.updatePrefs {
                $0.exportWordsToken = token
                $0.exportWordsExpires = Date().timeIntervalSince1970 + 180
            }
            resolve(LearnedWordsExport.marker(token: token))
        }
    }

    @objc func endLearnedWordsExport(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            self.updatePrefs {
                $0.exportWordsToken = ""
                $0.exportWordsExpires = 0
            }
            resolve(nil)
        }
    }

    /// Opens the share sheet with the learned words the keyboard typed into the export field.
    @objc func shareLearnedWords(_ text: String, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("dyadkeyboard-learned-words.tsv")
        do {
            try text.write(to: url, atomically: true, encoding: .utf8)
        } catch {
            reject("E_SHARE", error.localizedDescription, error)
            return
        }
        DispatchQueue.main.async { self.presentShareSheet(url, resolve: resolve, reject: reject) }
    }

    private func presentShareSheet(_ url: URL, resolve: @escaping RCTPromiseResolveBlock, reject: @escaping RCTPromiseRejectBlock) {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        guard let root = scene?.keyWindow?.rootViewController else {
            reject("E_SHARE", "No window to present from", nil)
            return
        }
        var top = root
        while let presented = top.presentedViewController, !presented.isBeingDismissed { top = presented }
        let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        sheet.popoverPresentationController?.sourceView = top.view
        top.present(sheet, animated: true)
        resolve(nil)
    }

    // MARK: - Shorthand

    @objc func readShorthandConfig(_ resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            resolve([
                "shorthand": self.store.readShorthandText(),
                "expansions": self.store.readExpansionsTSV(),
                "paramsVersion": self.store.readParamsVersion(),
            ] as [String: Any])
        }
    }

    @objc func saveShorthandConfig(_ shorthand: String, expansions: String, resolver resolve: @escaping RCTPromiseResolveBlock, rejecter reject: @escaping RCTPromiseRejectBlock) {
        queue.async {
            guard self.store.writeShorthandText(shorthand), self.store.writeExpansionsTSV(expansions) else {
                reject("E_SAVE_SHORTHAND", "Could not write shorthand files", nil)
                return
            }
            let version = self.store.bumpParamsVersion()
            SharedNotification.post(SharedNotification.hostChanged)
            resolve(["paramsVersion": version] as [String: Any])
        }
    }
}
