import Foundation
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

guard CommandLine.arguments.count >= 3 else {
    fputs("Usage: swift key_magenta.swift <input_magenta.png> <output_rgba.png> [optional_clean_rgb_source.png]\n", stderr)
    exit(1)
}

let magURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outURL = URL(fileURLWithPath: CommandLine.arguments[2])
let cleanSrcURL: URL? = CommandLine.arguments.count >= 4 ? URL(fileURLWithPath: CommandLine.arguments[3]) : nil

func loadRGBA(_ url: URL) -> (width: Int, height: Int, data: [UInt8]) {
    let src = CGImageSourceCreateWithURL(url as CFURL, nil)!
    let cg = CGImageSourceCreateImageAtIndex(src, 0, nil)!
    let w = cg.width, h = cg.height
    var buf = [UInt8](repeating: 0, count: w * h * 4)
    let cs = CGColorSpaceCreateDeviceRGB()
    let ctx = CGContext(data: &buf, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                        space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
    return (w, h, buf)
}

let mag = loadRGBA(magURL)
let cleanSrc = cleanSrcURL.map { loadRGBA($0) }
let w = mag.width, h = mag.height

// Measure magenta excess per pixel: m = min(r, b) - g
// On matte black M4, slate grey sleeve, and olive drab glove, true foreground always has m <= 3.
var mMap = [Double](repeating: 0, count: w * h)
var alphaRaw = [Double](repeating: 0, count: w * h)

for p in 0..<(w * h) {
    let i = p * 4
    let r = Double(mag.data[i]), g = Double(mag.data[i+1]), b = Double(mag.data[i+2])
    let m = min(r, b) - g
    mMap[p] = m
    // Tight hard-surface matte ramp:
    //   m <= 14 -> 1.0 (solid foreground)
    //   m >= 64 -> 0.0 (background — kills soft 2-3px diffusion bloom completely)
    let lo = 14.0
    let hi = 64.0
    let u = max(0.0, min(1.0, (m - lo) / (hi - lo)))
    // Smoothstep S-curve for crisp 1px anti-aliasing
    let ss = u * u * (3.0 - 2.0 * u)
    alphaRaw[p] = 1.0 - ss
}

// Pass 1b: subtle 1-pixel edge choke on weak outer halo pixels so edges read razor-crisp
// (erode alpha lightly wherever an immediate 4-neighbor is background, keeping ~1px crisp AA)
var alphaMap = alphaRaw
for y in 1..<(h - 1) {
    for x in 1..<(w - 1) {
        let p = y * w + x
        let a = alphaRaw[p]
        if a <= 0.0 || a >= 0.99 { continue }
        let nMin = min(
            min(alphaRaw[p - 1], alphaRaw[p + 1]),
            min(alphaRaw[p - w], alphaRaw[p + w])
        )
        // If touching transparent background, tighten weak outer fringe
        if nMin < 0.05 {
            let tightened = max(0.0, (a - 0.22) / 0.78)
            alphaMap[p] = tightened * tightened * (3.0 - 2.0 * tightened)
        }
    }
}

// Pass 2: 100% luminance-preserving magenta despill across all pixels
// Eliminates both edge halo tint and pink bounce glints inside M-LOK slots / barrel crevices
var cleanRGB = [UInt8](repeating: 0, count: w * h * 3)
for p in 0..<(w * h) {
    let i = p * 4
    let j = p * 3
    if let src = cleanSrc, alphaMap[p] >= 0.98 && mMap[p] <= 10.0 {
        cleanRGB[j] = src.data[i]
        cleanRGB[j+1] = src.data[i+1]
        cleanRGB[j+2] = src.data[i+2]
        continue
    }
    var r = Double(mag.data[i]), g = Double(mag.data[i+1]), b = Double(mag.data[i+2])
    let minRB = min(r, b)
    if minRB > g + 1.0 {
        // Complete magenta removal while keeping natural dark/neutral metal luminance
        let spill = minRB - g
        r -= spill
        b -= spill
        // Slight luminance compensation when removing strong magenta reflection on dark metal
        let lift = min(spill * 0.08, 6.0)
        r = max(0, min(255, r + lift))
        g = max(0, min(255, g + lift))
        b = max(0, min(255, b + lift))
    }
    cleanRGB[j]   = UInt8(max(0, min(255, Int(r.rounded()))))
    cleanRGB[j+1] = UInt8(max(0, min(255, Int(g.rounded()))))
    cleanRGB[j+2] = UInt8(max(0, min(255, Int(b.rounded()))))
}

// Pass 3: strict core-interior color extension into the 1px AA edge band
// Only sample from 100% uncontaminated core pixels (alpha >= 0.99 && m <= 8)
var out = [UInt8](repeating: 0, count: w * h * 4)
for y in 0..<h {
    for x in 0..<w {
        let p = y * w + x
        let i = p * 4
        let a = alphaMap[p]
        if a <= 0.015 {
            out[i] = 0; out[i+1] = 0; out[i+2] = 0; out[i+3] = 0
        } else if a >= 0.99 && mMap[p] <= 8.0 {
            let j = p * 3
            out[i] = cleanRGB[j]; out[i+1] = cleanRGB[j+1]; out[i+2] = cleanRGB[j+2]
            out[i+3] = 255
        } else {
            var sr = 0.0, sg = 0.0, sb = 0.0, sw = 0.0
            for dy in -4...4 {
                let ny = y + dy
                if ny < 0 || ny >= h { continue }
                for dx in -4...4 {
                    let nx = x + dx
                    if nx < 0 || nx >= w { continue }
                    let np = ny * w + nx
                    if alphaMap[np] >= 0.99 && mMap[np] <= 8.0 {
                        let d2 = Double(dx*dx + dy*dy)
                        let wgt = 1.0 / (d2 * d2) // strongly prefer nearest core pixel
                        let nj = np * 3
                        sr += Double(cleanRGB[nj]) * wgt
                        sg += Double(cleanRGB[nj+1]) * wgt
                        sb += Double(cleanRGB[nj+2]) * wgt
                        sw += wgt
                    }
                }
            }
            if sw > 0 {
                out[i]   = UInt8(max(0, min(255, Int((sr / sw).rounded()))))
                out[i+1] = UInt8(max(0, min(255, Int((sg / sw).rounded()))))
                out[i+2] = UInt8(max(0, min(255, Int((sb / sw).rounded()))))
            } else {
                let j = p * 3
                out[i] = cleanRGB[j]; out[i+1] = cleanRGB[j+1]; out[i+2] = cleanRGB[j+2]
            }
            out[i+3] = UInt8(max(0, min(255, Int((a * 255.0).rounded()))))
        }
    }
}

let cs = CGColorSpaceCreateDeviceRGB()
let provider = CGDataProvider(data: Data(out) as CFData)!
let cgOut = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
                    space: cs, bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.last.rawValue),
                    provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
let dest = CGImageDestinationCreateWithURL(outURL as CFURL, UTType.png.identifier as CFString, 1, nil)!
CGImageDestinationAddImage(dest, cgOut, nil)
CGImageDestinationFinalize(dest)
print("Crispy keyed \(outURL.lastPathComponent) (\(w)x\(h))")
