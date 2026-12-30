import Foundation

public struct KeyRectRecord: Codable, Equatable, Sendable {
    public let label: String
    public let x: Float
    public let y: Float
    public let w: Float
    public let h: Float

    public init(label: String, x: Float, y: Float, w: Float, h: Float) {
        self.label = label
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }
}

public struct TouchEventRecord: Codable, Equatable, Sendable {
    public let t: Double
    public let type: String // "down" | "move" | "up" | "cancel"
    public let pointer_id: Int
    public let x: Float
    public let y: Float
    public let size: Float

    public init(t: Double, type: String, pointer_id: Int, x: Float, y: Float, size: Float) {
        self.t = t
        self.type = type
        self.pointer_id = pointer_id
        self.x = x
        self.y = y
        self.size = size
    }
}

public struct DeviceMetadata: Codable, Equatable, Sendable {
    public let model: String
    public let ios_version: String
    public let screen_w: Float
    public let screen_h: Float
    public let dpr: Float
    public let input_view_frame_y: Float
    public let grip_note: String

    public init(
        model: String,
        ios_version: String,
        screen_w: Float,
        screen_h: Float,
        dpr: Float,
        input_view_frame_y: Float,
        grip_note: String
    ) {
        self.model = model
        self.ios_version = ios_version
        self.screen_w = screen_w
        self.screen_h = screen_h
        self.dpr = dpr
        self.input_view_frame_y = input_view_frame_y
        self.grip_note = grip_note
    }
}

public struct LayoutMetadata: Codable, Equatable, Sendable {
    public let keys: [KeyRectRecord]

    public init(keys: [KeyRectRecord]) {
        self.keys = keys
    }
}

public struct CollectionRecord: Codable, Equatable, Sendable {
    public let schema_version: Int
    public let session_id: String
    public let prompt: String
    public let prompt_category: String
    public let device: DeviceMetadata
    public let layout: LayoutMetadata
    public let events: [TouchEventRecord]
    public var flag: String // "ok" | "mistake" | "skipped"

    public init(
        schema_version: Int = 2,
        session_id: String,
        prompt: String,
        prompt_category: String,
        device: DeviceMetadata,
        layout: LayoutMetadata,
        events: [TouchEventRecord],
        flag: String
    ) {
        self.schema_version = schema_version
        self.session_id = session_id
        self.prompt = prompt
        self.prompt_category = prompt_category
        self.device = device
        self.layout = layout
        self.events = events
        self.flag = flag
    }
}

public struct PromptItem: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let session: String
    public let prompt: String
    public let category: String
    public let language: String

    enum CodingKeys: String, CodingKey {
        case id
        case session
        case session_id
        case prompt
        case text
        case category
        case prompt_category
        case language
        case lang
    }

    public init(id: String, session: String, prompt: String, category: String, language: String = "en") {
        self.id = id
        self.session = session
        self.prompt = prompt
        self.category = category
        self.language = language
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let promptText = (try? c.decode(String.self, forKey: .prompt))
            ?? (try? c.decode(String.self, forKey: .text))
            ?? ""
        let sessionVal = (try? c.decode(String.self, forKey: .session))
            ?? (try? c.decode(String.self, forKey: .session_id))
            ?? "s1"
        let categoryVal = (try? c.decode(String.self, forKey: .category))
            ?? (try? c.decode(String.self, forKey: .prompt_category))
            ?? "common"
        let langVal = (try? c.decode(String.self, forKey: .language))
            ?? (try? c.decode(String.self, forKey: .lang))
            ?? "en"
        let idVal = (try? c.decode(String.self, forKey: .id)) ?? "\(sessionVal)_\(abs(promptText.hashValue))"
        self.id = idVal
        self.session = sessionVal
        self.prompt = promptText
        self.category = categoryVal
        self.language = langVal
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(session, forKey: .session)
        try c.encode(prompt, forKey: .prompt)
        try c.encode(category, forKey: .category)
        try c.encode(language, forKey: .language)
    }
}

public struct PromptBundle: Codable, Sendable {
    public let version: Int
    public let prompts: [PromptItem]

    private struct RawSessionItem: Codable {
        let id: String?
        let text: String?
        let prompt: String?
        let category: String?
    }

    private struct RawSessionBlock: Codable {
        let session_id: String
        let language: String?
        let items: [RawSessionItem]
    }

    enum CodingKeys: String, CodingKey {
        case version
        case prompts
        case tutor
        case sessions
        case pt_eval
        case de_eval
    }

    public init(version: Int = 1, prompts: [PromptItem]) {
        self.version = version
        self.prompts = prompts
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let ver = (try? c.decode(Int.self, forKey: .version)) ?? 1

        if let direct = try? c.decode([PromptItem].self, forKey: .prompts), !direct.isEmpty {
            self.version = ver
            self.prompts = direct
            return
        }

        var collected: [PromptItem] = []
        func appendBlock(_ block: RawSessionBlock?) {
            guard let block else { return }
            let sessionName = (block.session_id.lowercased() == "tutor") ? "Tutor" : block.session_id
            let lang = block.language ?? "en"
            for (idx, item) in block.items.enumerated() {
                let text = item.text ?? item.prompt ?? ""
                guard !text.isEmpty else { continue }
                let itemId = item.id ?? "\(sessionName)_\(idx)"
                let cat = item.category ?? "common"
                collected.append(PromptItem(
                    id: itemId,
                    session: sessionName,
                    prompt: text,
                    category: cat,
                    language: lang
                ))
            }
        }

        appendBlock(try? c.decode(RawSessionBlock.self, forKey: .tutor))
        if let sessions = try? c.decode([RawSessionBlock].self, forKey: .sessions) {
            for s in sessions {
                appendBlock(s)
            }
        }
        appendBlock(try? c.decode(RawSessionBlock.self, forKey: .pt_eval))
        appendBlock(try? c.decode(RawSessionBlock.self, forKey: .de_eval))

        self.version = ver
        self.prompts = collected
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(version, forKey: .version)
        try c.encode(prompts, forKey: .prompts)
    }

    public static let fallback: PromptBundle = PromptBundle(
        version: 1,
        prompts: [
            PromptItem(id: "tutor_1", session: "Tutor", prompt: "hello world how are you doing today", category: "common", language: "en"),
            PromptItem(id: "tutor_2", session: "Tutor", prompt: "i'll grab coffee and meet you there around five", category: "common", language: "en"),
            PromptItem(id: "tutor_3", session: "Tutor", prompt: "we'll see what happens with the quick brown fox", category: "common", language: "en"),
            PromptItem(id: "s1_1", session: "s1", prompt: "can you send me the address before we leave", category: "common", language: "en"),
            PromptItem(id: "s1_2", session: "s1", prompt: "minimum stewardess monopoly", category: "hard_same_hand", language: "en"),
            PromptItem(id: "s1_3", session: "s1", prompt: "jazz quiz vex fjord", category: "rare_letter", language: "en"),
            PromptItem(id: "pt_1", session: "pt_eval", prompt: "oi tudo bem com voce hoje", category: "common", language: "pt"),
            PromptItem(id: "de_1", session: "de_eval", prompt: "ich bin gleich wieder da bis spater", category: "common", language: "de")
        ]
    )
}

public struct ActiveCollectionState: Codable, Equatable, Sendable {
    public var active: Bool
    public var session_id: String
    public var prompt_id: String
    public var prompt: String
    public var prompt_category: String
    public var language: String
    public var sequence: Int
    public var last_completed_sequence: Int?
    public var last_completed_flag: String? // "ok" | "mistake" | "skipped" | "redo"
    public var updated_at_iso: String
    /// Warm-up prompts: practised but never learned from or saved.
    public var is_tutor: Bool?
    /// "two_thumb" (default) or "one_hand".
    public var input_mode: String?

    public init(
        active: Bool = false,
        session_id: String = "Tutor",
        prompt_id: String = "",
        prompt: String = "",
        prompt_category: String = "common",
        language: String = "en",
        sequence: Int = 0,
        last_completed_sequence: Int? = nil,
        last_completed_flag: String? = nil,
        updated_at_iso: String = "",
        is_tutor: Bool? = nil,
        input_mode: String? = nil
    ) {
        self.active = active
        self.session_id = session_id
        self.prompt_id = prompt_id
        self.prompt = prompt
        self.prompt_category = prompt_category
        self.language = language
        self.sequence = sequence
        self.last_completed_sequence = last_completed_sequence
        self.last_completed_flag = last_completed_flag
        self.updated_at_iso = updated_at_iso
        self.is_tutor = is_tutor
        self.input_mode = input_mode
    }
}

public struct Phase0Report: Codable, Equatable, Sendable {
    public var empty_ext_mb: Double?
    public var with_15mb_kenlm_before_mb: Double?
    public var with_15mb_kenlm_mb: Double?
    public var with_15mb_kenlm_post_query_mb: Double?
    public var kenlm_15mb_load_ms: Double?
    public var kenlm_15mb_query_ms: Double?
    public var kenlm_15mb_error: String?
    public var with_2pack_before_mb: Double?
    public var with_2pack_mb: Double?
    public var with_2pack_post_query_mb: Double?
    public var kenlm_2pack_load_ms: Double?
    public var kenlm_2pack_query_ms: Double?
    public var kenlm_2pack_error: String?
    public var edge_latency_edge_ms: [Double]
    public var edge_latency_center_ms: [Double]
    public var edge_workaround_enabled: Bool
    public var estimated_polling_hz: Double?
    public var updated_at_iso: String

    public init(
        empty_ext_mb: Double? = nil,
        with_15mb_kenlm_before_mb: Double? = nil,
        with_15mb_kenlm_mb: Double? = nil,
        with_15mb_kenlm_post_query_mb: Double? = nil,
        kenlm_15mb_load_ms: Double? = nil,
        kenlm_15mb_query_ms: Double? = nil,
        kenlm_15mb_error: String? = nil,
        with_2pack_before_mb: Double? = nil,
        with_2pack_mb: Double? = nil,
        with_2pack_post_query_mb: Double? = nil,
        kenlm_2pack_load_ms: Double? = nil,
        kenlm_2pack_query_ms: Double? = nil,
        kenlm_2pack_error: String? = nil,
        edge_latency_edge_ms: [Double] = [],
        edge_latency_center_ms: [Double] = [],
        edge_workaround_enabled: Bool = false,
        estimated_polling_hz: Double? = nil,
        updated_at_iso: String = ""
    ) {
        self.empty_ext_mb = empty_ext_mb
        self.with_15mb_kenlm_before_mb = with_15mb_kenlm_before_mb
        self.with_15mb_kenlm_mb = with_15mb_kenlm_mb
        self.with_15mb_kenlm_post_query_mb = with_15mb_kenlm_post_query_mb
        self.kenlm_15mb_load_ms = kenlm_15mb_load_ms
        self.kenlm_15mb_query_ms = kenlm_15mb_query_ms
        self.kenlm_15mb_error = kenlm_15mb_error
        self.with_2pack_before_mb = with_2pack_before_mb
        self.with_2pack_mb = with_2pack_mb
        self.with_2pack_post_query_mb = with_2pack_post_query_mb
        self.kenlm_2pack_load_ms = kenlm_2pack_load_ms
        self.kenlm_2pack_query_ms = kenlm_2pack_query_ms
        self.kenlm_2pack_error = kenlm_2pack_error
        self.edge_latency_edge_ms = edge_latency_edge_ms
        self.edge_latency_center_ms = edge_latency_center_ms
        self.edge_workaround_enabled = edge_workaround_enabled
        self.estimated_polling_hz = estimated_polling_hz
        self.updated_at_iso = updated_at_iso
    }
}

public struct JetsamBreadcrumb: Codable, Equatable, Sendable {
    public var step: Int
    public var allocated_mb: Double
    public var phys_footprint_mb: Double
    public var timestamp_iso: String

    public init(step: Int, allocated_mb: Double, phys_footprint_mb: Double, timestamp_iso: String) {
        self.step = step
        self.allocated_mb = allocated_mb
        self.phys_footprint_mb = phys_footprint_mb
        self.timestamp_iso = timestamp_iso
    }
}
