import QuartzCore
import UIKit

public final class TracePreviewView: UIView {
    public var record: CollectionRecord? {
        didSet {
            setNeedsLayout()
            redraw()
        }
    }

    private let keysLayer = CALayer()
    private let trailsLayer = CALayer()

    private let palette: [UIColor] = [
        .systemTeal,
        .systemOrange,
        .systemGreen,
        .systemPink
    ]

    public override init(frame: CGRect) {
        super.init(frame: frame)
        commonInit()
    }

    public required init?(coder: NSCoder) {
        super.init(coder: coder)
        commonInit()
    }

    private func commonInit() {
        backgroundColor = UIColor.secondarySystemBackground
        layer.cornerRadius = 10
        layer.masksToBounds = true
        layer.addSublayer(keysLayer)
        layer.addSublayer(trailsLayer)
    }

    public override func layoutSubviews() {
        super.layoutSubviews()
        keysLayer.frame = bounds
        trailsLayer.frame = bounds
        redraw()
    }

    private func redraw() {
        keysLayer.sublayers?.forEach { $0.removeFromSuperlayer() }
        trailsLayer.sublayers?.forEach { $0.removeFromSuperlayer() }

        guard let record, bounds.width > 10, bounds.height > 10 else { return }

        let keys = record.layout.keys
        guard !keys.isEmpty else { return }

        let minX = CGFloat(keys.map(\.x).min() ?? 0)
        let minY = CGFloat(keys.map(\.y).min() ?? 0)
        let maxX = CGFloat(keys.map { $0.x + $0.w }.max() ?? 390)
        let maxY = CGFloat(keys.map { $0.y + $0.h }.max() ?? 260)

        let srcW = max(1.0, maxX - minX)
        let srcH = max(1.0, maxY - minY)
        let pad: CGFloat = 8.0
        let availW = max(1.0, bounds.width - 2.0 * pad)
        let availH = max(1.0, bounds.height - 2.0 * pad)
        let scale = min(availW / srcW, availH / srcH)
        let offsetX = (bounds.width - srcW * scale) * 0.5 - minX * scale
        let offsetY = (bounds.height - srcH * scale) * 0.5 - minY * scale

        func mapPoint(_ x: Float, _ y: Float) -> CGPoint {
            CGPoint(x: CGFloat(x) * scale + offsetX, y: CGFloat(y) * scale + offsetY)
        }

        let contentsScale = window?.screen.scale ?? traitCollection.displayScale

        for k in keys {
            let cap = CALayer()
            cap.frame = CGRect(
                x: CGFloat(k.x) * scale + offsetX,
                y: CGFloat(k.y) * scale + offsetY,
                width: CGFloat(k.w) * scale,
                height: CGFloat(k.h) * scale
            )
            cap.backgroundColor = UIColor.systemBackground.cgColor
            cap.cornerRadius = 4.0
            cap.borderWidth = 0.5
            cap.borderColor = UIColor.separator.cgColor

            let text = CATextLayer()
            text.string = k.label
            text.fontSize = max(9.0, min(14.0, cap.bounds.height * 0.45))
            text.alignmentMode = .center
            text.contentsScale = max(1.0, contentsScale)
            text.foregroundColor = UIColor.secondaryLabel.cgColor
            text.frame = CGRect(
                x: 0,
                y: (cap.bounds.height - text.fontSize * 1.2) * 0.5,
                width: cap.bounds.width,
                height: text.fontSize * 1.3
            )
            cap.addSublayer(text)
            keysLayer.addSublayer(cap)
        }

        // Group events by pointer_id while preserving chronological segments
        var pathsByPointer: [Int: [CGPoint]] = [:]
        var pointerOrder: [Int] = []
        for ev in record.events {
            let pt = mapPoint(ev.x, ev.y)
            if pathsByPointer[ev.pointer_id] == nil {
                pointerOrder.append(ev.pointer_id)
                pathsByPointer[ev.pointer_id] = [pt]
            } else {
                pathsByPointer[ev.pointer_id]?.append(pt)
            }
            if ev.type == "down" || ev.type == "up" {
                let dot = CAShapeLayer()
                let r: CGFloat = ev.type == "down" ? 3.5 : 2.8
                dot.path = UIBezierPath(ovalIn: CGRect(x: pt.x - r, y: pt.y - r, width: r * 2, height: r * 2)).cgPath
                let idx = pointerOrder.firstIndex(of: ev.pointer_id) ?? 0
                dot.fillColor = (ev.type == "down" ? palette[idx % palette.count] : UIColor.systemRed).cgColor
                trailsLayer.addSublayer(dot)
            }
        }

        for (idx, pid) in pointerOrder.enumerated() {
            guard let pts = pathsByPointer[pid], pts.count >= 2 else { continue }
            let bezier = UIBezierPath()
            bezier.move(to: pts[0])
            for pt in pts.dropFirst() {
                bezier.addLine(to: pt)
            }
            let shape = CAShapeLayer()
            shape.path = bezier.cgPath
            shape.fillColor = UIColor.clear.cgColor
            shape.strokeColor = palette[idx % palette.count].withAlphaComponent(0.85).cgColor
            shape.lineWidth = 2.5
            shape.lineCap = .round
            shape.lineJoin = .round
            trailsLayer.addSublayer(shape)
        }
    }
}
