// The fixed half of the Metal benchmark.
//
// The model writes one Metal Shading Language file. This program is the
// part it cannot change: it compiles that file at run time, builds a render
// pipeline from its two entry points, draws a fixed number of vertices with
// no vertex buffers, and writes what came out. Nothing here is graded. It
// reports, and harness/metal_ladder.py decides.
//
//   metal_host --probe
//       print the name of the Metal device, or exit 3 if there is none
//
//   metal_host SHADER OUTDIR VERTICES SIZE LX LY LZ
//       write OUTDIR/result.json, and three frames if the shader got that far
//
// The three frames are the same draw with one thing changed each time:
//
//   lit.ppm      culling off, the light as given
//   culled.ppm   back faces culled, the light as given
//   relit.ppm    culling off, the light mirrored in x
//
// Exit status is 0 whenever the host did its own job, including when the
// shader failed to compile. A non zero status means the host could not
// work at all: 2 for bad arguments or files, 3 for no usable Metal device.

import Foundation
import Metal

let frameFiles = ["lit": "lit.ppm", "culled": "culled.ppm", "relit": "relit.ppm"]
let uniformBytes = 256

func die(_ message: String, _ code: Int32) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(code)
}

func defaultDevice() -> MTLDevice? {
    if let device = MTLCreateSystemDefaultDevice() {
        return device
    }
    return MTLCopyAllDevices().first
}

final class Report {
    let path: URL
    var fields: [String: Any] = [:]

    init(directory: String) {
        path = URL(fileURLWithPath: directory).appendingPathComponent("result.json")
    }

    // Written after every stage, so that a shader which hangs the GPU still
    // leaves behind how far it got.
    func save() {
        do {
            let data = try JSONSerialization.data(withJSONObject: fields,
                                                  options: [.prettyPrinted, .sortedKeys])
            try data.write(to: path)
        } catch {
            die("could not write \(path.path): \(error)", 2)
        }
    }

    func finish() -> Never {
        save()
        exit(0)
    }
}

func run() -> Never {
    let args = CommandLine.arguments

    if args.count == 2 && args[1] == "--probe" {
        guard let device = defaultDevice() else {
            die("no Metal device on this machine", 3)
        }
        print(device.name)
        exit(0)
    }

    guard args.count == 8,
          let vertexCount = Int(args[3]), vertexCount > 0,
          let size = Int(args[4]), size > 0, size <= 4096,
          let lx = Float(args[5]), let ly = Float(args[6]), let lz = Float(args[7]) else {
        die("usage: metal_host SHADER OUTDIR VERTICES SIZE LX LY LZ", 2)
    }
    let shaderPath = args[1]
    let outDir = args[2]

    let source: String
    do {
        source = try String(contentsOfFile: shaderPath, encoding: .utf8)
    } catch {
        die("could not read \(shaderPath): \(error)", 2)
    }

    guard let device = defaultDevice() else {
        die("no Metal device on this machine", 3)
    }

    let report = Report(directory: outDir)
    report.fields["device"] = device.name
    report.fields["vertices"] = vertexCount
    report.fields["size"] = size
    report.fields["compiled"] = false
    report.fields["pipeline"] = false
    report.fields["frames"] = [String: String]()

    // ---- compile
    let library: MTLLibrary
    do {
        library = try device.makeLibrary(source: source, options: nil)
    } catch {
        report.fields["compile_error"] = error.localizedDescription
        report.finish()
    }
    report.fields["compiled"] = true
    report.fields["functions"] = library.functionNames
    report.save()

    // ---- pipeline
    var problems: [String] = []
    let vertexFunction = library.makeFunction(name: "vertex_main")
    let fragmentFunction = library.makeFunction(name: "fragment_main")
    if let f = vertexFunction {
        if f.functionType != .vertex {
            problems.append("vertex_main is not a vertex function")
        }
    } else {
        problems.append("there is no function named vertex_main")
    }
    if let f = fragmentFunction {
        if f.functionType != .fragment {
            problems.append("fragment_main is not a fragment function")
        }
    } else {
        problems.append("there is no function named fragment_main")
    }
    if !problems.isEmpty {
        report.fields["pipeline_error"] = problems.joined(separator: "; ")
        report.finish()
    }

    let pipelineDescriptor = MTLRenderPipelineDescriptor()
    pipelineDescriptor.vertexFunction = vertexFunction
    pipelineDescriptor.fragmentFunction = fragmentFunction
    pipelineDescriptor.colorAttachments[0].pixelFormat = .rgba8Unorm
    pipelineDescriptor.depthAttachmentPixelFormat = .depth32Float
    let pipeline: MTLRenderPipelineState
    do {
        pipeline = try device.makeRenderPipelineState(descriptor: pipelineDescriptor)
    } catch {
        report.fields["pipeline_error"] = error.localizedDescription
        report.finish()
    }
    report.fields["pipeline"] = true
    report.save()

    // ---- what every frame shares
    let colourDescriptor = MTLTextureDescriptor.texture2DDescriptor(
        pixelFormat: .rgba8Unorm, width: size, height: size, mipmapped: false)
    colourDescriptor.usage = [.renderTarget]
    colourDescriptor.storageMode = .private
    let depthDescriptor = MTLTextureDescriptor.texture2DDescriptor(
        pixelFormat: .depth32Float, width: size, height: size, mipmapped: false)
    depthDescriptor.usage = [.renderTarget]
    depthDescriptor.storageMode = .private
    let depthStateDescriptor = MTLDepthStencilDescriptor()
    depthStateDescriptor.depthCompareFunction = .less
    depthStateDescriptor.isDepthWriteEnabled = true

    guard let colour = device.makeTexture(descriptor: colourDescriptor),
          let depth = device.makeTexture(descriptor: depthDescriptor),
          let depthState = device.makeDepthStencilState(descriptor: depthStateDescriptor),
          let queue = device.makeCommandQueue(),
          let uniforms = device.makeBuffer(length: uniformBytes, options: .storageModeShared),
          let readback = device.makeBuffer(length: size * size * 4, options: .storageModeShared) else {
        die("could not allocate the render target", 3)
    }

    // Returns nil when the frame was written, and the reason when it was not.
    func render(_ file: String, cull: MTLCullMode, light: [Float]) -> String? {
        // Eight floats, then zeros to the end of the buffer, so a shader that
        // declares a larger structure reads zeros and not someone else's memory.
        memset(uniforms.contents(), 0, uniformBytes)
        let values: [Float] = [Float(size), Float(size), light[0], light[1], light[2], 0, 0, 0]
        values.withUnsafeBytes { bytes in
            uniforms.contents().copyMemory(from: bytes.baseAddress!, byteCount: bytes.count)
        }

        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = colour
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0.02, green: 0.02, blue: 0.04, alpha: 1.0)
        pass.depthAttachment.texture = depth
        pass.depthAttachment.loadAction = .clear
        pass.depthAttachment.storeAction = .dontCare
        pass.depthAttachment.clearDepth = 1.0

        guard let commands = queue.makeCommandBuffer(),
              let encoder = commands.makeRenderCommandEncoder(descriptor: pass) else {
            return "could not begin a render pass"
        }
        encoder.setRenderPipelineState(pipeline)
        encoder.setDepthStencilState(depthState)
        encoder.setFrontFacing(.clockwise)
        encoder.setCullMode(cull)
        encoder.setVertexBuffer(uniforms, offset: 0, index: 0)
        encoder.setFragmentBuffer(uniforms, offset: 0, index: 0)
        encoder.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: vertexCount)
        encoder.endEncoding()

        guard let blit = commands.makeBlitCommandEncoder() else {
            return "could not read the frame back"
        }
        blit.copy(from: colour, sourceSlice: 0, sourceLevel: 0,
                  sourceOrigin: MTLOrigin(x: 0, y: 0, z: 0),
                  sourceSize: MTLSize(width: size, height: size, depth: 1),
                  to: readback, destinationOffset: 0,
                  destinationBytesPerRow: size * 4,
                  destinationBytesPerImage: size * size * 4)
        blit.endEncoding()
        commands.commit()
        commands.waitUntilCompleted()
        if let error = commands.error {
            return error.localizedDescription
        }

        let pixels = readback.contents().bindMemory(to: UInt8.self, capacity: size * size * 4)
        var rgb = [UInt8](repeating: 0, count: size * size * 3)
        for i in 0..<(size * size) {
            rgb[i * 3] = pixels[i * 4]
            rgb[i * 3 + 1] = pixels[i * 4 + 1]
            rgb[i * 3 + 2] = pixels[i * 4 + 2]
        }
        var data = Data("P6\n\(size) \(size)\n255\n".utf8)
        data.append(contentsOf: rgb)
        do {
            try data.write(to: URL(fileURLWithPath: outDir).appendingPathComponent(file))
        } catch {
            die("could not write \(file): \(error)", 2)
        }
        return nil
    }

    let plan: [(String, MTLCullMode, [Float])] = [
        ("lit", .none, [lx, ly, lz]),
        ("culled", .back, [lx, ly, lz]),
        ("relit", .none, [-lx, ly, lz]),
    ]
    var written: [String: String] = [:]
    for (name, cull, light) in plan {
        let file = frameFiles[name]!
        if let why = render(file, cull: cull, light: light) {
            report.fields["draw_error"] = "\(name): \(why)"
            report.fields["frames"] = written
            report.finish()
        }
        written[name] = file
        report.fields["frames"] = written
        report.save()
    }
    report.finish()
}

run()
