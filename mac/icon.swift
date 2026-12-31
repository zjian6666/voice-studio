import AppKit

let destination = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)

func rgb(_ value: Int, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat((value >> 16) & 255) / 255, green: CGFloat((value >> 8) & 255) / 255,
            blue: CGFloat(value & 255) / 255, alpha: alpha)
}

func paint(_ size: Int) throws -> Data {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
        bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    let graphics = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.current = graphics
    let scale = CGFloat(size) / 1024
    graphics.cgContext.scaleBy(x: scale, y: scale)
    let base = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824),
                            xRadius: 188, yRadius: 188)
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowOffset = NSSize(width: 0, height: -14 * scale)
    shadow.shadowBlurRadius = 25 * scale
    shadow.shadowColor = rgb(0x081611, 0.28)
    shadow.set()
    rgb(0x13413E).setFill()
    base.fill()
    NSGraphicsContext.restoreGraphicsState()
    NSGradient(colors: [rgb(0x0A2529),rgb(0x0A4742),rgb(0x187566)])!.draw(in: base, angle: 110)
    rgb(0xFFFFFF, 0.18).setStroke()
    base.lineWidth = 5
    base.stroke()
    // Seven polished waveform bars echo the small in-app mark.
    let heights: [CGFloat] = [142,318,534,300,434,254,112]
    for (i,h) in heights.enumerated() {
        let x = 512 + CGFloat(i-3)*92
        let bar = NSBezierPath(roundedRect: NSRect(x: x-33, y: 512-h/2, width: 66, height: h),
                               xRadius: 33, yRadius: 33)
        NSGraphicsContext.saveGraphicsState()
        shadow.shadowBlurRadius = 14 * scale
        shadow.shadowOffset = NSSize(width: 0, height: -9 * scale)
        shadow.set()
        rgb(0x58DBAD).setFill()
        bar.fill()
        NSGraphicsContext.restoreGraphicsState()
        NSGradient(colors: [rgb(i < 4 ? 0x4DE6AF : 0x74EBCE), rgb(0xEDFFF5)])!.draw(in: bar, angle: 82)
    }
    graphics.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()
    return bitmap.representation(using: .png, properties: [:])!
}

for size in [16, 32, 128, 256, 512] {
    for multiplier in [1, 2] {
        let suffix = multiplier == 1 ? "" : "@2x"
        let name = "icon_\(size)x\(size)\(suffix).png"
        try paint(size * multiplier).write(to: destination.appendingPathComponent(name))
    }
}
