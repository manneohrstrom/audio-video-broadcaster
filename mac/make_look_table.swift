// Make a colour table (.cube, 33x33x33) of one of macOS's built-in colour filters, for the
// editor's Look step (user, 2026-12-01: "Photo Effect Process", as ScreenFlow shows it).
//
//     swift mac/make_look_table.swift CIPhotoEffectProcess process "Process"
//
// Arguments: the Core Image filter, the table's id on the hub (lower case, digits, dashes)
// and the name the editor shows. It runs the filter once over every colour of a 33^3 grid
// (sRGB in, sRGB out, as the video is shown) and writes the result to
// ~/.config/studio-multicam/look-tables/<id>.cube. These tables are made from Apple's
// filters, so they stay out of the (public) repo: the deploy copies every file there to the
// hub (/var/lib/hubd/look-tables), where the editor lists each one with the Studio filters.
// Only colour filters work: one colour in, one colour out (no blur, no vignette).
//
//     swift mac/make_look_table.swift --apply CIPhotoEffectProcess in.png out.png
//
// applies the filter itself to a picture, to compare with the table (docs/editor-plan.md, "Colour tables from macOS").
import CoreImage
import Foundation

let size = 33
let sRGB = CGColorSpace(name: CGColorSpace.sRGB)!
let context = CIContext(options: [.workingColorSpace: CGColorSpace(name: CGColorSpace.extendedLinearSRGB)!])

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}

func makeFilter(_ name: String, _ input: CIImage) -> CIImage {
    guard let filter = CIFilter(name: name) else { fail("No Core Image filter called \(name).") }
    filter.setValue(input, forKey: kCIInputImageKey)
    guard let output = filter.outputImage else { fail("\(name) gave no picture.") }
    return output
}

/// The grid as a picture: `size` wide, size*size high; row (blue*size + green), column red.
func gridColours() -> [Float] {
    var pixels = [Float](repeating: 1, count: size * size * size * 4)
    for blue in 0..<size {
        for green in 0..<size {
            for red in 0..<size {
                let i = ((blue * size + green) * size + red) * 4
                pixels[i] = Float(red) / Float(size - 1)
                pixels[i + 1] = Float(green) / Float(size - 1)
                pixels[i + 2] = Float(blue) / Float(size - 1)
            }
        }
    }
    return pixels
}

func makeTable(filterName: String, id: String, title: String) {
    guard id.range(of: "^[a-z0-9][a-z0-9-]{0,39}$", options: .regularExpression) != nil else {
        fail("The id must be lower case letters, digits and dashes, e.g. process.")
    }
    let pixels = gridColours()
    let rowBytes = size * 4 * MemoryLayout<Float>.size
    let input = CIImage(bitmapData: pixels.withUnsafeBufferPointer { Data(buffer: $0) }, bytesPerRow: rowBytes,
                        size: CGSize(width: size, height: size * size), format: .RGBAf, colorSpace: sRGB)
    var output = [Float](repeating: 0, count: pixels.count)
    context.render(makeFilter(filterName, input), toBitmap: &output, rowBytes: rowBytes, bounds: input.extent,
                   format: .RGBAf, colorSpace: sRGB)
    var lines = ["TITLE \"\(title)\"", "# made by mac/make_look_table.swift from macOS's \(filterName)", "LUT_3D_SIZE \(size)"]
    for i in stride(from: 0, to: output.count, by: 4) {     // red fastest, then green, then blue: the .cube order
        lines.append((0..<3).map { String(format: "%.6f", min(1, max(0, output[i + $0]))) }.joined(separator: " "))
    }
    let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/studio-multicam/look-tables")
    try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let file = folder.appendingPathComponent(id + ".cube")
    try! (lines.joined(separator: "\n") + "\n").write(to: file, atomically: true, encoding: .utf8)
    print("Saved \(file.path).\nCopy it to the hub with the deploy:\n    cd deploy && .venv/bin/ansible-playbook site.yml --limit hub")
}

func applyToPicture(filterName: String, inPath: String, outPath: String) {
    guard let input = CIImage(contentsOf: URL(fileURLWithPath: inPath)) else { fail("Can't read \(inPath).") }
    let output = makeFilter(filterName, input)
    try! context.writePNGRepresentation(of: output, to: URL(fileURLWithPath: outPath), format: .RGBA8, colorSpace: sRGB)
}

let arguments = Array(CommandLine.arguments.dropFirst())
if arguments.count == 4 && arguments[0] == "--apply" {
    applyToPicture(filterName: arguments[1], inPath: arguments[2], outPath: arguments[3])
} else if arguments.count == 3 {
    makeTable(filterName: arguments[0], id: arguments[1], title: arguments[2])
} else {
    fail("swift mac/make_look_table.swift <CoreImage filter> <id> \"<name>\"\n"
         + "swift mac/make_look_table.swift --apply <CoreImage filter> in.png out.png")
}
