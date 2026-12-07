// JPEG を連結したファイル(record-demo.js が保存する frames.mjpeg)を、H.264 の MP4 に書き出す。macOS 標準の AVFoundation を使う。
// 使い方: swift scripts/mjpeg2mp4.swift <frames.mjpeg> <out.mp4> [fps=25]
import AVFoundation
import CoreGraphics
import Foundation
import ImageIO

let args = CommandLine.arguments
guard args.count >= 3 else { print("usage: mjpeg2mp4 <in.mjpeg> <out.mp4> [fps]"); exit(1) }
let fps = Int32(args.count > 3 ? Int(args[3])! : 25)
let data = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let bytes = [UInt8](data)

// JPEG の先頭(FF D8 FF)で区切る
var starts: [Int] = []
var i = 0
while i < bytes.count - 2 {
    if bytes[i] == 0xFF && bytes[i + 1] == 0xD8 && bytes[i + 2] == 0xFF { starts.append(i) }
    i += 1
}
func image(_ k: Int) -> CGImage {
    let end = k + 1 < starts.count ? starts[k + 1] : bytes.count
    let src = CGImageSourceCreateWithData(data.subdata(in: starts[k]..<end) as CFData, nil)!
    return CGImageSourceCreateImageAtIndex(src, 0, nil)!
}
let first = image(0)
let w = first.width, h = first.height

let out = URL(fileURLWithPath: args[2])
try? FileManager.default.removeItem(at: out)
let writer = try AVAssetWriter(outputURL: out, fileType: .mp4)
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: w, AVVideoHeightKey: h,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 6_000_000, AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel],
])
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32ARGB, kCVPixelBufferWidthKey as String: w, kCVPixelBufferHeightKey as String: h,
])
writer.add(input)
writer.startWriting()
writer.startSession(atSourceTime: .zero)

for k in 0..<starts.count {
    while !input.isReadyForMoreMediaData { usleep(1000) }
    var pb: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(nil, adaptor.pixelBufferPool!, &pb)
    CVPixelBufferLockBaseAddress(pb!, [])
    let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pb!), width: w, height: h, bitsPerComponent: 8,
                        bytesPerRow: CVPixelBufferGetBytesPerRow(pb!), space: CGColorSpaceCreateDeviceRGB(),
                        bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue)!
    ctx.draw(image(k), in: CGRect(x: 0, y: 0, width: w, height: h))
    CVPixelBufferUnlockBaseAddress(pb!, [])
    adaptor.append(pb!, withPresentationTime: CMTime(value: CMTimeValue(k), timescale: fps))
}
input.markAsFinished()
let done = DispatchSemaphore(value: 0)
writer.finishWriting { done.signal() }
done.wait()
print("frames \(starts.count), \(w)x\(h), \(String(format: "%.1f", Double(starts.count) / Double(fps))) 秒 → \(out.path) status=\(writer.status.rawValue)")
