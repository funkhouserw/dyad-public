import React
import UIKit

/// The text field behind the Practice screen.
///
/// iOS only lets a keyboard extension write to storage it shares with its app when the user grants
/// Full Access, which DyadKeyboard never asks for. So practice does not go through the extension:
/// this field runs the same keyboard code inside the app, as its own input view, where saving what
/// was learned needs no special permission.
final class PracticeTextView: UITextView {
    @objc var onPracticeText: RCTDirectEventBlock?

    @objc var wantsKeyboard: Bool = false {
        didSet { DispatchQueue.main.async { self.syncFocus() } }
    }

    /// Changing this empties the field (the screen does it when a sentence starts over).
    @objc var clearToken: NSNumber = 0 {
        didSet {
            guard clearToken != oldValue else { return }
            text = ""
        }
    }

    private lazy var keyboard: KeyboardViewController = {
        let controller = KeyboardViewController()
        controller.loadViewIfNeeded()
        // The controller sets its own height with a constraint. Hosted by an app, its view would
        // otherwise also carry a fixed-frame constraint of height zero, which wins.
        controller.view.translatesAutoresizingMaskIntoConstraints = false
        return controller
    }()

    override var inputViewController: UIInputViewController? { keyboard }
    // No system bar above our keyboard.
    override var inputAccessoryView: UIView? { get { nil } set {} }

    override init(frame: CGRect, textContainer: NSTextContainer?) {
        super.init(frame: frame, textContainer: textContainer)
        autocorrectionType = .no
        autocapitalizationType = .none
        spellCheckingType = .no
        smartQuotesType = .no
        smartDashesType = .no
        smartInsertDeleteType = .no
        backgroundColor = .clear
        textColor = .clear
        tintColor = .clear
        isScrollEnabled = false
        NotificationCenter.default.addObserver(
            self, selector: #selector(textChanged), name: UITextView.textDidChangeNotification, object: self)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        syncFocus()
    }

    private func syncFocus() {
        guard window != nil else { return }
        if wantsKeyboard, !isFirstResponder {
            becomeFirstResponder()
        } else if !wantsKeyboard, isFirstResponder {
            resignFirstResponder()
        }
    }

    @objc private func textChanged() {
        onPracticeText?(["text": text ?? ""])
    }
}

@objc(DyadPracticeInputManager)
final class DyadPracticeInputManager: RCTViewManager {
    override static func requiresMainQueueSetup() -> Bool { true }
    override func view() -> UIView! { PracticeTextView() }
}
