import Foundation
import Vision
import CoreImage
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

let cellW = 640
let cellH = 360
let cols = 6
let rows = 6
let perPage = cols * rows // 36 frames per 3840x2160 RGBA sheet
let pageW = cellW * cols  // 3840
let pageH = cellH * rows  // 2160
let strideStep = 2        // 60fps -> 30fps crisp flipbook

struct ClipDef: Codable {
    let id: String
    let name: String
    let short: String
    let start: Int
    let end: Int
    let loop: String
    let reverse: Bool
    let color: String
    let events: [ClipEvent]?
}
struct ClipEvent: Codable {
    let frame: Int
    let type: String
    let label: String
}
struct ClipsConfig: Codable {
    let fps: Int
    let magSize: Int
    let defaultBlendFrames: Int
    let clips: [ClipDef]
}

func loadScaledRGBA(_ path: String, w: Int, h: Int) -> ([UInt8], CGImage) {
    let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil)!
    let orig = CGImageSourceCreateImageAtIndex(src, 0, nil)!
    var buf = [UInt8](repeating: 0, count: w * h * 4)
    let cs = CGColorSpaceCreateDeviceRGB()
    let ctx = CGContext(data: &buf, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                        space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.interpolationQuality = .high
    ctx.draw(orig, in: CGRect(x: 0, y: 0, width: w, height: h))
    let scaledCG = ctx.makeImage()!
    return (buf, scaledCG)
}

func savePNG(_ rgba: [UInt8], w: Int, h: Int, path: String) {
    let cs = CGColorSpaceCreateDeviceRGB()
    let provider = CGDataProvider(data: Data(rgba) as CFData)!
    let cg = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
                     space: cs, bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.last.rawValue),
                     provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)!
    let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(dest, cg, nil)
    CGImageDestinationFinalize(dest)
}

// Find tiny tripod (dx, dy) offset vs clean plate using left & right HESCO walls where gun never enters
func estimateTripodShift(_ frame: [UInt8], _ plate: [UInt8], w: Int, h: Int) -> (Int, Int) {
    var bestDx = 0, bestDy = 0, bestErr = 1e18
    for dy in -6...6 {
        for dx in -6...6 {
            var err = 0.0, n = 0
            for y in stride(from: 80, to: 240, by: 4) {
                let py = y + dy
                if py < 0 || py >= h { continue }
                for x in stride(from: 12, to: 100, by: 4) {
                    let px = x + dx
                    if px < 0 || px >= w { continue }
                    let fi = (y * w + x) * 4, pi = (py * w + px) * 4
                    err += abs(Double(frame[fi]) - Double(plate[pi])) +
                           abs(Double(frame[fi+1]) - Double(plate[pi+1])) +
                           abs(Double(frame[fi+2]) - Double(plate[pi+2]))
                    n += 1
                }
                for x in stride(from: 550, to: 628, by: 4) {
                    let px = x + dx
                    if px < 0 || px >= w { continue }
                    let fi = (y * w + x) * 4, pi = (py * w + px) * 4
                    err += abs(Double(frame[fi]) - Double(plate[pi])) +
                           abs(Double(frame[fi+1]) - Double(plate[pi+1])) +
                           abs(Double(frame[fi+2]) - Double(plate[pi+2]))
                    n += 1
                }
            }
            let mean = err / Double(max(1, n))
            if mean < bestErr { bestErr = mean; bestDx = dx; bestDy = dy }
        }
    }
    return (bestDx, bestDy)
}

// Key a single frame into crispy straight-alpha RGBA (cellW x cellH)
func keyFrame(_ frameIdx: Int, plate: [UInt8], shift: (Int, Int)) -> [UInt8] {
    let path = String(format: "frames/frame_%04d.jpg", frameIdx)
    let (rgb, cg) = loadScaledRGBA(path, w: cellW, h: cellH)

    // 1. Apple Vision Foreground Instance Mask
    var vMask = [Float](repeating: 0, count: cellW * cellH)
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    let req = VNGenerateForegroundInstanceMaskRequest()
    if (try? handler.perform([req])) != nil, let res = req.results?.first, !res.allInstances.isEmpty {
        if let pb = try? res.generateScaledMaskForImage(forInstances: res.allInstances, from: handler) {
            CVPixelBufferLockBaseAddress(pb, .readOnly)
            let mw = CVPixelBufferGetWidth(pb)
            let mh = CVPixelBufferGetHeight(pb)
            let bpr = CVPixelBufferGetBytesPerRow(pb)
            if let base = CVPixelBufferGetBaseAddress(pb) {
                let fptr = base.assumingMemoryBound(to: Float.self)
                let floatsPerRow = bpr / MemoryLayout<Float>.size
                for y in 0..<cellH {
                    let sy = min(mh - 1, (y * mh) / cellH)
                    for x in 0..<cellW {
                        let sx = min(mw - 1, (x * mw) / cellW)
                        vMask[y * cellW + x] = fptr[sy * floatsPerRow + sx]
                    }
                }
            }
            CVPixelBufferUnlockBaseAddress(pb, .readOnly)
        }
    }

    // 2. Compute shadow-invariant clean-plate difference matte (captures detached hands/mags
    //    Vision missed while ignoring shadows cast onto the tan dirt floor!)
    let (sdx, sdy) = shift
    var minPlateDiff = [Double](repeating: 0, count: cellW * cellH)
    var isDirtShadow = [UInt8](repeating: 0, count: cellW * cellH)
    for y in 0..<cellH {
        for x in 0..<cellW {
            let p = y * cellW + x
            let fi = p * 4
            let r = Double(rgb[fi]), g = Double(rgb[fi+1]), b = Double(rgb[fi+2])
            let sum = max(1.0, r + g + b)
            let rn = r / sum, gn = g / sum, bn = b / sum

            var bestD = 999.0
            var shadowHit = false
            for oy in -1...1 {
                let py = min(cellH - 1, max(0, y + sdy + oy))
                for ox in -1...1 {
                    let px = min(cellW - 1, max(0, x + sdx + ox))
                    let pi = (py * cellW + px) * 4
                    let pr = Double(plate[pi]), pg = Double(plate[pi+1]), pb = Double(plate[pi+2])
                    let d = max(abs(r - pr), max(abs(g - pg), abs(b - pb)))
                    if d < bestD { bestD = d }

                    // Shadow check: darkened dirt keeps the exact same normalized chromaticity!
                    let psum = max(1.0, pr + pg + pb)
                    let ratio = sum / psum
                    if ratio > 0.48 && ratio < 1.12 {
                        let cdiff = abs(rn - pr / psum) + abs(gn - pg / psum) + abs(bn - pb / psum)
                        if cdiff < 0.085 {
                            shadowHit = true
                        }
                    }
                }
            }
            minPlateDiff[p] = bestD
            if shadowHit { isDirtShadow[p] = 1 }
        }
    }

    // 3. Build unified foreground mask:
    //    - Primary body: Vision mask
    //    - Detached parts (hands/mags): strong non-shadow clean-plate diff in lower frame
    //    - Knockout: bright white targets, dirt shadows, & outer clean-plate fringe
    var fgBin = [UInt8](repeating: 0, count: cellW * cellH)
    var softAlpha = [Double](repeating: 0, count: cellW * cellH)

    for y in 0..<cellH {
        for x in 0..<cellW {
            let p = y * cellW + x
            let fi = p * 4
            let r = Double(rgb[fi]), g = Double(rgb[fi+1]), b = Double(rgb[fi+2])
            let minC = min(r, min(g, b)), maxC = max(r, max(g, b))
            let va = Double(vMask[p])
            let pd = minPlateDiff[p]
            let sh = (isDirtShadow[p] == 1)

            // Pure white steel target / bright overcast sky knockout
            let isBrightBg = (minC > 188.0 && (maxC - minC) < 24.0 && pd < 35.0)
            if isBrightBg {
                softAlpha[p] = 0.0
                continue
            }

            // Detached foreground (hands/magazines held off to the side — exclude dirt shadows & warm brown dirt!)
            let isWarmDirt = (r - g > 13.0 && r - b > 28.0 && g < 148.0)
            let diffA = (y > 90 && !sh && !isWarmDirt) ? max(0.0, min(1.0, (pd - 22.0) / 18.0)) : 0.0

            var a: Double
            if va > 0.88 && pd < 14.0 {
                let py = min(cellH - 1, max(0, y + sdy))
                let px = min(cellW - 1, max(0, x + sdx))
                let pi = (py * cellW + px) * 4
                let pLum = (Double(plate[pi]) + Double(plate[pi+1]) + Double(plate[pi+2])) / 3.0
                a = (pLum > 145.0) ? 0.0 : va
            } else if va > 0.05 {
                let edgeGate = (va > 0.72) ? 1.0 : (sh ? 0.0 : max(0.0, min(1.0, (pd - 10.0) / 16.0)))
                a = max(va * edgeGate, diffA)
            } else {
                a = diffA
            }

            // Crisp hard-surface curve
            let tight = max(0.0, min(1.0, (a - 0.34) / 0.44))
            let curved = tight * tight * (3.0 - 2.0 * tight)
            softAlpha[p] = curved
            if curved > 0.5 { fgBin[p] = 1 }
        }
    }

    // 4. Connected-component cleanup: keep ONLY components that either touch the bottom edge
    //    (rifle, arms, held mags) OR are large dark objects in the lower half (dropped mags),
    //    killing 100% of floating horizon/hill specks!
    var labels = [Int32](repeating: 0, count: cellW * cellH)
    var compKeep: [Bool] = [false]
    var stack: [Int] = []
    stack.reserveCapacity(4096)

    for p in 0..<(cellW * cellH) {
        if fgBin[p] == 0 || labels[p] != 0 { continue }
        let cid = Int32(compKeep.count)
        var size = 0
        var touchesBottom = false
        var minY = cellH
        var lumSum = 0.0
        stack.append(p)
        labels[p] = cid
        while let cur = stack.popLast() {
            size += 1
            let cx = cur % cellW, cy = cur / cellW
            if cy >= cellH - 4 { touchesBottom = true }
            if cy < minY { minY = cy }
            let fi = cur * 4
            lumSum += (Double(rgb[fi]) + Double(rgb[fi+1]) + Double(rgb[fi+2])) / 3.0
            if cx > 0 && fgBin[cur - 1] == 1 && labels[cur - 1] == 0 { labels[cur - 1] = cid; stack.append(cur - 1) }
            if cx + 1 < cellW && fgBin[cur + 1] == 1 && labels[cur + 1] == 0 { labels[cur + 1] = cid; stack.append(cur + 1) }
            if cy > 0 && fgBin[cur - cellW] == 1 && labels[cur - cellW] == 0 { labels[cur - cellW] = cid; stack.append(cur - cellW) }
            if cy + 1 < cellH && fgBin[cur + cellW] == 1 && labels[cur + cellW] == 0 { labels[cur + cellW] = cid; stack.append(cur + cellW) }
        }
        let meanLum = lumSum / Double(max(1, size))
        let keep = (touchesBottom && size >= 180) || (!touchesBottom && minY > 150 && size >= 500 && meanLum < 95.0)
        compKeep.append(keep)
    }

    var alphaMap = softAlpha
    for p in 0..<(cellW * cellH) {
        let cid = Int(labels[p])
        if cid > 0 && !compKeep[cid] {
            alphaMap[p] = 0.0
            fgBin[p] = 0
        }
    }
    // Also clean soft alpha outside dilated kept components
    var keepDilated = fgBin
    for y in 2..<(cellH - 2) {
        for x in 2..<(cellW - 2) {
            let p = y * cellW + x
            if fgBin[p] == 1 { continue }
            if fgBin[p-1] == 1 || fgBin[p+1] == 1 || fgBin[p-cellW] == 1 || fgBin[p+cellW] == 1 ||
               fgBin[p-2] == 1 || fgBin[p+2] == 1 || fgBin[p-2*cellW] == 1 || fgBin[p+2*cellW] == 1 {
                keepDilated[p] = 1
            }
        }
    }
    for p in 0..<(cellW * cellH) {
        if keepDilated[p] == 0 { alphaMap[p] = 0.0 }
    }

    // Fill tiny interior pinholes (< 50 px) that are NOT bright sky/white-target holes (keeps peephole open!)
    var bgLabels = [Int32](repeating: 0, count: cellW * cellH)
    var bgSizes: [Int] = [0]
    var bgBright: [Bool] = [false]
    for p in 0..<(cellW * cellH) {
        if alphaMap[p] >= 0.5 || bgLabels[p] != 0 { continue }
        let cid = Int32(bgSizes.count)
        var size = 0
        var touchesBorder = false
        var brightSum = 0.0
        stack.append(p)
        bgLabels[p] = cid
        while let cur = stack.popLast() {
            size += 1
            let cx = cur % cellW, cy = cur / cellW
            if cx == 0 || cy == 0 || cx == cellW - 1 || cy == cellH - 1 { touchesBorder = true }
            let fi = cur * 4
            brightSum += (Double(rgb[fi]) + Double(rgb[fi+1]) + Double(rgb[fi+2])) / 3.0
            if cx > 0 && alphaMap[cur - 1] < 0.5 && bgLabels[cur - 1] == 0 { bgLabels[cur - 1] = cid; stack.append(cur - 1) }
            if cx + 1 < cellW && alphaMap[cur + 1] < 0.5 && bgLabels[cur + 1] == 0 { bgLabels[cur + 1] = cid; stack.append(cur + 1) }
            if cy > 0 && alphaMap[cur - cellW] < 0.5 && bgLabels[cur - cellW] == 0 { bgLabels[cur - cellW] = cid; stack.append(cur - cellW) }
            if cy + 1 < cellH && alphaMap[cur + cellW] < 0.5 && bgLabels[cur + cellW] == 0 { bgLabels[cur + cellW] = cid; stack.append(cur + cellW) }
        }
        bgSizes.append(touchesBorder ? 999999 : size)
        bgBright.append((brightSum / Double(max(1, size))) > 165.0)
    }
    for p in 0..<(cellW * cellH) {
        let cid = Int(bgLabels[p])
        if cid > 0 && bgSizes[cid] < 90 && !bgBright[cid] {
            alphaMap[p] = 1.0
        }
    }

    // Subtle 1px outer fringe choke for crispy edges
    let preChoke = alphaMap
    for y in 1..<(cellH - 1) {
        for x in 1..<(cellW - 1) {
            let p = y * cellW + x
            let a = preChoke[p]
            if a <= 0.0 || a >= 0.99 { continue }
            let nMin = min(min(preChoke[p - 1], preChoke[p + 1]), min(preChoke[p - cellW], preChoke[p + cellW]))
            if nMin < 0.04 {
                let t = max(0.0, (a - 0.18) / 0.82)
                alphaMap[p] = t * t * (3.0 - 2.0 * t)
            }
        }
    }

    // 5. Core-interior color extension into 1px AA edge band (eliminates tan dirt / sky halo)
    var out = [UInt8](repeating: 0, count: cellW * cellH * 4)
    for y in 0..<cellH {
        for x in 0..<cellW {
            let p = y * cellW + x
            let i = p * 4
            let a = alphaMap[p]
            if a <= 0.02 {
                out[i] = 0; out[i+1] = 0; out[i+2] = 0; out[i+3] = 0
            } else if a >= 0.98 {
                out[i] = rgb[i]; out[i+1] = rgb[i+1]; out[i+2] = rgb[i+2]; out[i+3] = 255
            } else {
                var sr = 0.0, sg = 0.0, sb = 0.0, sw = 0.0
                for dy in -3...3 {
                    let ny = y + dy
                    if ny < 0 || ny >= cellH { continue }
                    for dx in -3...3 {
                        let nx = x + dx
                        if nx < 0 || nx >= cellW { continue }
                        let np = ny * cellW + nx
                        if alphaMap[np] >= 0.98 {
                            let d2 = Double(dx*dx + dy*dy)
                            let wgt = 1.0 / (d2 * d2)
                            let ni = np * 4
                            sr += Double(rgb[ni]) * wgt
                            sg += Double(rgb[ni+1]) * wgt
                            sb += Double(rgb[ni+2]) * wgt
                            sw += wgt
                        }
                    }
                }
                if sw > 0 {
                    out[i]   = UInt8(max(0, min(255, Int((sr / sw).rounded()))))
                    out[i+1] = UInt8(max(0, min(255, Int((sg / sw).rounded()))))
                    out[i+2] = UInt8(max(0, min(255, Int((sb / sw).rounded()))))
                } else {
                    out[i] = rgb[i]; out[i+1] = rgb[i+1]; out[i+2] = rgb[i+2]
                }
                out[i+3] = UInt8(max(0, min(255, Int((a * 255.0).rounded()))))
            }
        }
    }
    return out
}

// Entrypoint
let args = CommandLine.arguments
let testMode = args.contains("--test")
let (plateRGB, _) = loadScaledRGBA("frames/frame_0000.jpg", w: cellW, h: cellH)

if testMode {
    let samples = [175, 270, 660, 939, 1120, 1590]
    let gridW = cellW * 3, gridH = cellH * 2
    var preview = [UInt8](repeating: 255, count: gridW * gridH * 4)
    let bgR = 178.0, bgG = 190.0, bgB = 204.0
    for (idx, f) in samples.enumerated() {
        let (frgb, _) = loadScaledRGBA(String(format: "frames/frame_%04d.jpg", f), w: cellW, h: cellH)
        let sh = estimateTripodShift(frgb, plateRGB, w: cellW, h: cellH)
        let keyed = keyFrame(f, plate: plateRGB, shift: sh)
        let ox = (idx % 3) * cellW
        let oy = (idx / 3) * cellH
        for y in 0..<cellH {
            for x in 0..<cellW {
                let si = (y * cellW + x) * 4
                let di = ((oy + y) * gridW + (ox + x)) * 4
                let a = Double(keyed[si+3]) / 255.0
                preview[di]   = UInt8(min(255, Int(Double(keyed[si]) * a + bgR * (1 - a))))
                preview[di+1] = UInt8(min(255, Int(Double(keyed[si+1]) * a + bgG * (1 - a))))
                preview[di+2] = UInt8(min(255, Int(Double(keyed[si+2]) * a + bgB * (1 - a))))
                preview[di+3] = 255
            }
        }
        print(String(format: "Test keyed F%04d shift=(%+d,%+d)", f, sh.0, sh.1))
    }
    let outPath = "/Users/btnorris/.gemini/antigravity-cli/brain/bc06ce6c-10a8-48cf-9771-67bb6996edb0/scratch/hybrid_key_test_v2.png"
    savePNG(preview, w: gridW, h: gridH, path: outPath)
    print("Wrote", outPath)
    exit(0)
}

// Full batch mode
let clipsData = try Data(contentsOf: URL(fileURLWithPath: "clips.json"))
let clipsCfg = try JSONDecoder().decode(ClipsConfig.self, from: clipsData)

try FileManager.default.createDirectory(atPath: "flipbook_rgba", withIntermediateDirectories: true)

struct OutEvent: Codable { let frame: Int; let type: String; let label: String }
struct OutClip: Codable {
    let id: String
    let name: String
    let start: Int
    let end: Int
    let loop: String
    let reverse: Bool
    let color: String
    let events: [OutEvent]
}
struct FlipbookManifest: Codable {
    let fps: Int
    let magSize: Int
    let frameCount: Int
    let cellWidth: Int
    let cellHeight: Int
    let cols: Int
    let rows: Int
    let framesPerPage: Int
    let pageWidth: Int
    let pageHeight: Int
    let pageCount: Int
    let pattern: String
    let pad: Int
    let clips: [OutClip]
}

var sourceFrames: [Int] = []
var sourceShifts: [(Int, Int)] = []
var outClips: [OutClip] = []
var clipFrameMap: [String: (Int, Int)] = [:]

for c in clipsCfg.clips {
    if c.id == "holstered" {
        outClips.append(OutClip(id: c.id, name: c.name, start: -1, end: -1, loop: c.loop, reverse: c.reverse, color: c.color, events: []))
        continue
    }
    if c.id == "holster" {
        let fr = clipFrameMap["first_raise"]!
        let holsterLen = (92 - 48) / strideStep
        outClips.append(OutClip(id: c.id, name: c.name, start: fr.0, end: fr.0 + holsterLen, loop: c.loop, reverse: true, color: c.color, events: []))
        continue
    }

    let (sampleRGB, _) = loadScaledRGBA(String(format: "frames/frame_%04d.jpg", c.start), w: cellW, h: cellH)
    let sh = estimateTripodShift(sampleRGB, plateRGB, w: cellW, h: cellH)
    let outStart = sourceFrames.count
    var f = c.start
    while f <= c.end {
        sourceFrames.append(f)
        sourceShifts.append(sh)
        f += strideStep
    }
    let outEnd = sourceFrames.count - 1
    clipFrameMap[c.id] = (outStart, outEnd)

    let mappedEvents: [OutEvent] = (c.events ?? []).map { ev in
        let localIdx = min(outEnd - outStart, max(0, (ev.frame - c.start) / strideStep))
        return OutEvent(frame: outStart + localIdx, type: ev.type, label: ev.label)
    }
    outClips.append(OutClip(id: c.id, name: c.name, start: outStart, end: outEnd, loop: c.loop, reverse: c.reverse, color: c.color, events: mappedEvents))
    print("Clip \(c.id) src=\(c.start)..\(c.end) -> out=\(outStart)..\(outEnd) (\(outEnd - outStart + 1)f) shift=(\(sh.0),\(sh.1))")
}

let totalFrames = sourceFrames.count
let pageCount = (totalFrames + perPage - 1) / perPage
print("Keying \(totalFrames) frames into \(pageCount) RGBA atlas sheets (\(pageW)x\(pageH), \(cols)x\(rows) of \(cellW)x\(cellH))...")

let tStart = Date()
let sem = DispatchSemaphore(value: 4)
for p in 0..<pageCount {
    let baseIdx = p * perPage
    let count = min(perPage, totalFrames - baseIdx)
    var pageBuf = [UInt8](repeating: 0, count: pageW * pageH * 4)
    let results = UnsafeMutablePointer<[UInt8]>.allocate(capacity: count)
    results.initialize(repeating: [], count: count)

    let group = DispatchGroup()
    let q = DispatchQueue.global(qos: .userInitiated)
    for local in 0..<count {
        sem.wait()
        group.enter()
        q.async {
            let idx = baseIdx + local
            results[local] = keyFrame(sourceFrames[idx], plate: plateRGB, shift: sourceShifts[idx])
            sem.signal()
            group.leave()
        }
    }
    group.wait()

    for local in 0..<count {
        let cell = results[local]
        let ox = (local % cols) * cellW
        let oy = (local / cols) * cellH
        for y in 0..<cellH {
            let srcOff = y * cellW * 4
            let dstOff = ((oy + y) * pageW + ox) * 4
            pageBuf.replaceSubrange(dstOff..<(dstOff + cellW * 4), with: cell[srcOff..<(srcOff + cellW * 4)])
        }
    }
    results.deinitialize(count: count)
    results.deallocate()

    let outPath = String(format: "flipbook_rgba/atlas_%02d.png", p)
    savePNG(pageBuf, w: pageW, h: pageH, path: outPath)
    let elapsed = Date().timeIntervalSince(tStart)
    print(String(format: "  [%2d/%2d] wrote %@ (%.1fs elapsed)", p + 1, pageCount, outPath, elapsed))
    fflush(stdout)
}

let manifest = FlipbookManifest(
    fps: clipsCfg.fps / strideStep,
    magSize: clipsCfg.magSize,
    frameCount: totalFrames,
    cellWidth: cellW,
    cellHeight: cellH,
    cols: cols,
    rows: rows,
    framesPerPage: perPage,
    pageWidth: pageW,
    pageHeight: pageH,
    pageCount: pageCount,
    pattern: "flipbook_rgba/atlas_{index}.png",
    pad: 2,
    clips: outClips
)
let enc = JSONEncoder()
enc.outputFormatting = [.prettyPrinted, .sortedKeys]
try enc.encode(manifest).write(to: URL(fileURLWithPath: "flipbook_rgba/manifest.json"))
print(String(format: "DONE! Keyed %d frames into %d RGBA sheets in %.1fs", totalFrames, pageCount, Date().timeIntervalSince(tStart)))
