import Darwin
import Foundation

public final class AppGroupStore: @unchecked Sendable {
    public static let appGroupID = "group.com.funkhouserw.dyadkeyboard"
    public static let shared = AppGroupStore()

    public let rootURL: URL
    public let isUsingAppGroup: Bool

    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    private let isoFormatter = ISO8601DateFormatter()

    public init(appGroupID: String = AppGroupStore.appGroupID) {
        let fm = FileManager.default
        if let groupURL = fm.containerURL(forSecurityApplicationGroupIdentifier: appGroupID) {
            self.rootURL = groupURL
            self.isUsingAppGroup = true
        } else {
            let docs = fm.urls(for: .documentDirectory, in: .userDomainMask).first
                ?? URL(fileURLWithPath: NSTemporaryDirectory(), isDirectory: true)
            self.rootURL = docs.appendingPathComponent("DyadKeyboardFallback", isDirectory: true)
            self.isUsingAppGroup = false
        }

        try? fm.createDirectory(at: rootURL, withIntermediateDirectories: true)
        try? fm.createDirectory(at: rootURL.appendingPathComponent("sessions", isDirectory: true), withIntermediateDirectories: true)

        let enc = JSONEncoder()
        enc.outputFormatting = [.sortedKeys]
        self.encoder = enc
        self.decoder = JSONDecoder()
    }

    // MARK: - Paths

    public var sessionsDirectoryURL: URL {
        rootURL.appendingPathComponent("sessions", isDirectory: true)
    }

    public var paramsVersionURL: URL {
        rootURL.appendingPathComponent("params.version")
    }

    public var activePromptURL: URL {
        rootURL.appendingPathComponent("active_prompt.json")
    }

    public var phase0ReportURL: URL {
        rootURL.appendingPathComponent("phase0_report.json")
    }

    public var jetsamBreadcrumbURL: URL {
        rootURL.appendingPathComponent("jetsam_breadcrumb.json")
    }

    public var shorthandURL: URL {
        rootURL.appendingPathComponent("shorthand.txt")
    }

    public var expansionsURL: URL {
        rootURL.appendingPathComponent("expansions.tsv")
    }

    public func sessionJSONLURL(sessionID: String) -> URL {
        let sanitized = sessionID
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "..", with: "_")
        let name = sanitized.isEmpty ? "default" : sanitized
        return sessionsDirectoryURL.appendingPathComponent("\(name).jsonl")
    }

    public func nowISO() -> String {
        isoFormatter.string(from: Date())
    }

    // MARK: - Atomic & Crash-Safe I/O

    @discardableResult
    public func writeAtomic(_ data: Data, to url: URL, sync: Bool = true) -> Bool {
        let fm = FileManager.default
        let dir = url.deletingLastPathComponent()
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

        let tmpURL = dir.appendingPathComponent(".\(url.lastPathComponent).tmp.\(UUID().uuidString)")
        let fd = open(tmpURL.path, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
        guard fd >= 0 else { return false }

        var writeOK = true
        data.withUnsafeBytes { rawBuf in
            guard let base = rawBuf.baseAddress else { return }
            var remaining = rawBuf.count
            var offset = 0
            while remaining > 0 {
                let n = Darwin.write(fd, base.advanced(by: offset), remaining)
                if n <= 0 {
                    writeOK = false
                    break
                }
                offset += n
                remaining -= n
            }
        }
        if writeOK && sync {
            _ = Darwin.fsync(fd)
        }
        Darwin.close(fd)

        guard writeOK else {
            try? fm.removeItem(at: tmpURL)
            return false
        }

        if Darwin.rename(tmpURL.path, url.path) != 0 {
            try? fm.removeItem(at: tmpURL)
            return false
        }
        return true
    }

    @discardableResult
    public func appendJSONLLine(_ data: Data, to url: URL, sync: Bool = true) -> Bool {
        let fm = FileManager.default
        let dir = url.deletingLastPathComponent()
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

        var line = data
        if line.last != 0x0A {
            line.append(0x0A)
        }

        let fd = open(url.path, O_WRONLY | O_CREAT | O_APPEND, 0o644)
        guard fd >= 0 else { return false }

        var writeOK = true
        line.withUnsafeBytes { rawBuf in
            guard let base = rawBuf.baseAddress else { return }
            var remaining = rawBuf.count
            var offset = 0
            while remaining > 0 {
                let n = Darwin.write(fd, base.advanced(by: offset), remaining)
                if n <= 0 {
                    writeOK = false
                    break
                }
                offset += n
                remaining -= n
            }
        }
        if writeOK && sync {
            _ = Darwin.fsync(fd)
        }
        Darwin.close(fd)
        return writeOK
    }

    // MARK: - params.version

    public func readParamsVersion() -> Int {
        guard let str = try? String(contentsOf: paramsVersionURL, encoding: .utf8) else {
            return 0
        }
        return Int(str.trimmingCharacters(in: .whitespacesAndNewlines)) ?? 0
    }

    @discardableResult
    public func bumpParamsVersion() -> Int {
        let next = readParamsVersion() + 1
        if let data = "\(next)\n".data(using: .utf8) {
            writeAtomic(data, to: paramsVersionURL)
        }
        return next
    }

    // MARK: - Active Collection State

    public func readActivePrompt() -> ActiveCollectionState? {
        guard let data = try? Data(contentsOf: activePromptURL) else { return nil }
        return try? decoder.decode(ActiveCollectionState.self, from: data)
    }

    @discardableResult
    public func writeActivePrompt(_ state: ActiveCollectionState) -> Bool {
        var copy = state
        if copy.updated_at_iso.isEmpty {
            copy.updated_at_iso = nowISO()
        }
        guard let data = try? encoder.encode(copy) else { return false }
        return writeAtomic(data, to: activePromptURL)
    }

    // MARK: - Collection Records (JSONL)

    @discardableResult
    public func appendCollectionRecord(_ record: CollectionRecord) -> Bool {
        guard let data = try? encoder.encode(record) else { return false }
        return appendJSONLLine(data, to: sessionJSONLURL(sessionID: record.session_id), sync: true)
    }

    public func listJSONLFiles() -> [URL] {
        let fm = FileManager.default
        guard let items = try? fm.contentsOfDirectory(
            at: sessionsDirectoryURL,
            includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey],
            options: [.skipsHiddenFiles]
        ) else {
            return []
        }
        return items
            .filter { $0.pathExtension.lowercased() == "jsonl" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    public func readCollectionRecords(from url: URL) -> [CollectionRecord] {
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        var out: [CollectionRecord] = []
        for line in text.split(whereSeparator: \.isNewline) {
            let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty, let data = trimmed.data(using: .utf8) else { continue }
            if let rec = try? decoder.decode(CollectionRecord.self, from: data) {
                out.append(rec)
            }
        }
        return out
    }

    public func fileSizeBytes(at url: URL) -> Int64 {
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: url.path),
              let num = attrs[.size] as? NSNumber else {
            return 0
        }
        return num.int64Value
    }

    // MARK: - Memory report and jetsam breadcrumb

    public func readPhase0Report() -> Phase0Report {
        guard let data = try? Data(contentsOf: phase0ReportURL),
              let report = try? decoder.decode(Phase0Report.self, from: data) else {
            return Phase0Report()
        }
        return report
    }

    @discardableResult
    public func writePhase0Report(_ report: Phase0Report) -> Bool {
        var copy = report
        copy.updated_at_iso = nowISO()
        guard let data = try? encoder.encode(copy) else { return false }
        return writeAtomic(data, to: phase0ReportURL, sync: true)
    }

    public func updatePhase0Report(_ mutate: (inout Phase0Report) -> Void) {
        var report = readPhase0Report()
        mutate(&report)
        _ = writePhase0Report(report)
    }

    public func readJetsamBreadcrumb() -> JetsamBreadcrumb? {
        guard let data = try? Data(contentsOf: jetsamBreadcrumbURL) else { return nil }
        return try? decoder.decode(JetsamBreadcrumb.self, from: data)
    }

    @discardableResult
    public func writeJetsamBreadcrumb(_ crumb: JetsamBreadcrumb) -> Bool {
        guard let data = try? encoder.encode(crumb) else { return false }
        return writeAtomic(data, to: jetsamBreadcrumbURL, sync: true)
    }

    // MARK: - Shorthand & Expansions

    public func readShorthandText() -> String {
        (try? String(contentsOf: shorthandURL, encoding: .utf8)) ?? ""
    }

    @discardableResult
    public func writeShorthandText(_ text: String) -> Bool {
        guard let data = text.data(using: .utf8) else { return false }
        return writeAtomic(data, to: shorthandURL, sync: true)
    }

    public func readExpansionsTSV() -> String {
        (try? String(contentsOf: expansionsURL, encoding: .utf8)) ?? ""
    }

    @discardableResult
    public func writeExpansionsTSV(_ text: String) -> Bool {
        guard let data = text.data(using: .utf8) else { return false }
        return writeAtomic(data, to: expansionsURL, sync: true)
    }
}
