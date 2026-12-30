import UIKit

public protocol EmojiPickerDelegate: AnyObject {
    func emojiPickerDidSelect(_ emoji: String)
    func emojiPickerBackspace()
    func emojiPickerClose()
}

/// Emoji panel shown in place of the keys. Categories and contents match the Android picker.
public final class EmojiPickerView: UIView, UICollectionViewDataSource, UICollectionViewDelegateFlowLayout {
    public weak var delegate: EmojiPickerDelegate?

    private struct Category {
        let icon: String
        let title: String
        let emojis: [String]
    }

    public static let defaultRecents = [
        "😂", "❤️", "😭", "😍", "😊", "🙏", "🔥", "👍",
        "✨", "🎉", "😅", "🥺", "🤔", "😉", "👀", "💯",
    ]

    private var recents: [String] = EmojiPickerView.defaultRecents

    private let categories: [Category] = [
        Category(icon: "😀", title: "Smileys", emojis: [
            "😀", "😃", "😄", "😁", "😆", "😅", "🤣", "😂",
            "🙂", "🙃", "😉", "😊", "😇", "🥰", "😍", "🤩",
            "😘", "😗", "😚", "😋", "😛", "😜", "🤪", "😝",
            "🤑", "🤗", "🤭", "🤫", "🤔", "🫡", "🤐", "🤨",
            "😐", "😑", "😶", "😏", "😒", "🙄", "😬", "🤥",
            "😌", "😔", "😪", "🤤", "😴", "😷", "🤒", "🤕",
            "🤢", "🤮", "🤧", "🥵", "🥶", "🥴", "😵", "🤯",
            "🤠", "🥳", "🥸", "😎", "🤓", "🧐", "😕", "🥺",
        ]),
        Category(icon: "👋", title: "Gestures & People", emojis: [
            "👋", "🤚", "🖐️", "✋", "🖖", "👌", "🤌", "🤏",
            "✌️", "🤞", "🤟", "🤘", "🤙", "👈", "👉", "👆",
            "🖕", "👇", "☝️", "👍", "👎", "✊", "👊", "🤛",
            "🤜", "👏", "🙌", "👐", "🤲", "🤝", "🙏", "✍️",
            "💪", "🦾", "👀", "👁️", "👅", "👄", "💋", "🫶",
            "🤦", "🤷", "🙋", "🙆", "🙅", "🙇", "🎉", "🕺",
        ]),
        Category(icon: "❤️", title: "Hearts & Emotions", emojis: [
            "❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍",
            "🤎", "💔", "❤️‍🔥", "❤️‍🩹", "❣️", "💕", "💞", "💓",
            "💗", "💖", "💘", "💝", "💟", "😍", "🥰", "😘",
            "😭", "😢", "😤", "😠", "😡", "🤬", "😱", "😨",
            "😰", "😥", "😓", "💀", "☠️", "👻", "🤡", "💩",
        ]),
        Category(icon: "🍕", title: "Food & Drink", emojis: [
            "☕", "🍵", "🧃", "🥤", "🧋", "🍺", "🍻", "🥂",
            "🍷", "🍸", "🍹", "🍾", "🍕", "🍔", "🍟", "🌭",
            "🥪", "🌮", "🌯", "🥗", "🍝", "🍜", "🍲", "🍛",
            "🍣", "🍱", "🥟", "🍤", "🍙", "🍚", "🍞", "🥐",
            "🥯", "🥞", "🧇", "🧀", "🍳", "🥓", "🥩", "🍗",
            "🍎", "🍌", "🍓", "🥑", "🍋", "🍰", "🍪", "🍫",
        ]),
        Category(icon: "✈️", title: "Travel & Places", emojis: [
            "✈️", "🚀", "🚗", "🚕", "🚙", "🚌", "🚎", "🚲",
            "🛴", "🛵", "🚂", "🚆", "🚇", "🚢", "⛵", "🏖️",
            "🏝️", "🏔️", "⛰️", "🌋", "🏕️", "🏠", "🏡", "🏢",
            "🏥", "🏫", "🏪", "🏨", "🏦", "🗽", "🗼", "🌉",
            "🌆", "🌇", "🌃", "🗺️", "🧭", "📍", "🧳", "⏰",
        ]),
        Category(icon: "🎉", title: "Activities & Objects", emojis: [
            "🎉", "🎊", "🎈", "🎁", "🎂", "🎄", "🎃", "🎆",
            "🎇", "🎮", "🎲", "🎯", "🎳", "🎵", "🎶", "🎧",
            "🎤", "🎸", "🎹", "🎬", "📸", "📱", "💻", "⌨️",
            "🔋", "💡", "🔦", "🔑", "🔒", "📦", "📚", "📝",
            "✏️", "📌", "📎", "✂️", "🗑️", "📅", "🛒", "💰",
            "💳", "⚽", "🏀", "🏈", "⚾", "🎾", "🏋️", "🧘",
        ]),
        Category(icon: "✨", title: "Nature & Symbols", emojis: [
            "✨", "⭐", "🌟", "💫", "⚡", "🔥", "💥", "☀️",
            "🌤️", "⛅", "🌧️", "⛈️", "❄️", "🌈", "🌊", "💧",
            "🌸", "🌹", "🌻", "🌿", "🍀", "🍁", "🐶", "🐱",
            "🐻", "🐼", "🐸", "🦋", "🐝", "🐬", "💯", "✅",
            "❌", "❓", "❗", "⚠️", "🚀", "💬", "💭", "♻️",
            "➡️", "⬅️", "⬆️", "⬇️", "🔄", "➕", "➖", "♾️",
        ]),
    ]

    private var activeTab = 0
    private var tabButtons: [UIButton] = []
    private let titleLabel = UILabel()
    private var backspaceTimer: Timer?
    private lazy var collectionView: UICollectionView = {
        let layout = UICollectionViewFlowLayout()
        layout.minimumInteritemSpacing = 0
        layout.minimumLineSpacing = 2
        let cv = UICollectionView(frame: .zero, collectionViewLayout: layout)
        cv.backgroundColor = .clear
        cv.dataSource = self
        cv.delegate = self
        cv.register(EmojiCell.self, forCellWithReuseIdentifier: "emoji")
        cv.delaysContentTouches = false
        return cv
    }()

    public override init(frame: CGRect) {
        super.init(frame: frame)
        build()
    }

    public required init?(coder: NSCoder) {
        super.init(coder: coder)
        build()
    }

    private func build() {
        backgroundColor = UIColor(red: 0.06, green: 0.09, blue: 0.16, alpha: 1)

        let tabs = UIStackView()
        tabs.axis = .horizontal
        tabs.distribution = .fillEqually
        for (i, icon) in (["🕒"] + categories.map(\.icon)).enumerated() {
            let b = UIButton(type: .custom)
            b.setTitle(icon, for: .normal)
            b.titleLabel?.font = .systemFont(ofSize: 19)
            b.layer.cornerRadius = 6
            b.tag = i
            b.addTarget(self, action: #selector(tabTapped(_:)), for: .touchUpInside)
            tabButtons.append(b)
            tabs.addArrangedSubview(b)
        }

        let abc = UIButton(type: .custom)
        abc.setTitle("ABC", for: .normal)
        abc.titleLabel?.font = .systemFont(ofSize: 15, weight: .semibold)
        abc.backgroundColor = UIColor(red: 0.12, green: 0.16, blue: 0.23, alpha: 1)
        abc.layer.cornerRadius = 6
        abc.addTarget(self, action: #selector(closeTapped), for: .touchUpInside)

        titleLabel.font = .systemFont(ofSize: 12, weight: .semibold)
        titleLabel.textColor = UIColor(white: 0.62, alpha: 1)
        titleLabel.textAlignment = .center

        let back = UIButton(type: .custom)
        back.setTitle("⌫", for: .normal)
        back.titleLabel?.font = .systemFont(ofSize: 20)
        back.backgroundColor = UIColor(red: 0.12, green: 0.16, blue: 0.23, alpha: 1)
        back.layer.cornerRadius = 6
        back.addTarget(self, action: #selector(backDown), for: .touchDown)
        back.addTarget(self, action: #selector(backUp), for: [.touchUpInside, .touchUpOutside, .touchCancel])

        let bottom = UIStackView(arrangedSubviews: [abc, titleLabel, back])
        bottom.axis = .horizontal
        bottom.spacing = 6
        abc.widthAnchor.constraint(equalToConstant: 64).isActive = true
        back.widthAnchor.constraint(equalToConstant: 64).isActive = true

        let root = UIStackView(arrangedSubviews: [tabs, collectionView, bottom])
        root.axis = .vertical
        root.spacing = 4
        root.translatesAutoresizingMaskIntoConstraints = false
        addSubview(root)
        NSLayoutConstraint.activate([
            root.topAnchor.constraint(equalTo: topAnchor, constant: 4),
            root.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 4),
            root.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -4),
            root.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -6),
            tabs.heightAnchor.constraint(equalToConstant: 34),
            bottom.heightAnchor.constraint(equalToConstant: 38),
        ])
        refreshTabs()
    }

    public func setRecents(_ list: [String]) {
        if !list.isEmpty { recents = list }
        if activeTab == 0 { collectionView.reloadData() }
    }

    private var activeEmojis: [String] {
        activeTab == 0 ? recents : categories[activeTab - 1].emojis
    }

    private func refreshTabs() {
        for (i, b) in tabButtons.enumerated() {
            b.backgroundColor = i == activeTab ? UIColor(red: 0.05, green: 0.29, blue: 0.43, alpha: 1) : .clear
        }
        titleLabel.text = (activeTab == 0 ? "RECENT" : categories[activeTab - 1].title.uppercased())
        collectionView.reloadData()
        collectionView.setContentOffset(.zero, animated: false)
    }

    @objc private func tabTapped(_ sender: UIButton) {
        activeTab = sender.tag
        refreshTabs()
    }

    @objc private func closeTapped() {
        delegate?.emojiPickerClose()
    }

    @objc private func backDown() {
        delegate?.emojiPickerBackspace()
        backspaceTimer?.invalidate()
        var ticks = 0
        let timer = Timer(timeInterval: 0.07, repeats: true) { [weak self] _ in
            ticks += 1
            if ticks >= 5 { self?.delegate?.emojiPickerBackspace() }
        }
        RunLoop.main.add(timer, forMode: .common)
        backspaceTimer = timer
    }

    @objc private func backUp() {
        backspaceTimer?.invalidate()
        backspaceTimer = nil
    }

    public override func willMove(toWindow newWindow: UIWindow?) {
        super.willMove(toWindow: newWindow)
        if newWindow == nil { backUp() }
    }

    // MARK: - Collection view

    public func collectionView(_ collectionView: UICollectionView, numberOfItemsInSection section: Int) -> Int {
        activeEmojis.count
    }

    public func collectionView(_ collectionView: UICollectionView, cellForItemAt indexPath: IndexPath) -> UICollectionViewCell {
        let cell = collectionView.dequeueReusableCell(withReuseIdentifier: "emoji", for: indexPath) as! EmojiCell
        cell.label.text = activeEmojis[indexPath.item]
        return cell
    }

    public func collectionView(_ collectionView: UICollectionView, layout: UICollectionViewLayout, sizeForItemAt indexPath: IndexPath) -> CGSize {
        let w = floor(collectionView.bounds.width / 8)
        return CGSize(width: w, height: 40)
    }

    public func collectionView(_ collectionView: UICollectionView, didSelectItemAt indexPath: IndexPath) {
        let list = activeEmojis
        guard indexPath.item < list.count else { return }
        delegate?.emojiPickerDidSelect(list[indexPath.item])
    }
}

private final class EmojiCell: UICollectionViewCell {
    let label = UILabel()

    override init(frame: CGRect) {
        super.init(frame: frame)
        label.font = .systemFont(ofSize: 27)
        label.textAlignment = .center
        label.frame = contentView.bounds
        label.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        contentView.addSubview(label)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override var isHighlighted: Bool {
        didSet { contentView.backgroundColor = isHighlighted ? UIColor(white: 1, alpha: 0.15) : .clear }
    }
}
