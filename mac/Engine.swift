import Foundation

struct StudioError: LocalizedError {
    let errorDescription: String?
    init(_ text: String) { errorDescription = text }
}

typealias Reply = (Any?, String?) -> Void

/// IPC is private to one application instance. Requests / replies are serialized on a non-UI queue.
final class Engine {
    let process = Process()
    private let input = Pipe()
    private let output = Pipe()
    private let finished = DispatchSemaphore(value: 0)
    private let queue = DispatchQueue(label: "local.voicestudio.model", qos: .userInitiated)
    private let scratch: URL

    init(resources: URL, library: URL, scratch: URL) throws {
        self.scratch = scratch
        let python = resources.appendingPathComponent("python/bin/python3.12")
        let worker = resources.appendingPathComponent("core/app/worker.py")
        process.executableURL = python
        process.arguments = ["-I", "-B", "-u", worker.path, library.path, scratch.path]
        process.environment = [
            "HOME": NSHomeDirectory(), "TMPDIR": scratch.path,
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
            "XDG_CACHE_HOME": scratch.appendingPathComponent("cache").path,
            "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1", "TOKENIZERS_PARALLELISM": "false"
        ]
        process.currentDirectoryURL = scratch
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.standardError
        process.terminationHandler = { [finished] _ in finished.signal() }
        try process.run()
    }

    func send(_ message: [String: Any], reply: @escaping Reply) {
        queue.async { [self] in
            do {
                guard process.isRunning else { throw StudioError("合成引擎已停止，请重新打开声音工作台。") }
                var line = try JSONSerialization.data(withJSONObject: message, options: [.withoutEscapingSlashes])
                guard line.count <= 42 * 1024 * 1024 else { throw StudioError("请使用 30 MB 以内的录音。") }
                line.append(10)
                try input.fileHandleForWriting.write(contentsOf: line)
                var data = Data()
                repeat {
                    let chunk = output.fileHandleForReading.availableData
                    guard !chunk.isEmpty, data.count < 96 * 1024 * 1024 else {
                        throw StudioError("合成引擎未响应，请重新打开声音工作台。")
                    }
                    data.append(chunk)
                } while data.last != 10
                guard let answer = String(data: data, encoding: .utf8) else {
                    throw StudioError("无法读取模型返回的结果。")
                }
                DispatchQueue.main.async { reply(answer, nil) }
            } catch {
                DispatchQueue.main.async { reply(nil, error.localizedDescription) }
            }
        }
    }

    func stop() {
        // EOF gives Python time to release native libraries and multiprocessing semaphores.
        try? input.fileHandleForWriting.close()
        if process.isRunning {
            if finished.wait(timeout: .now() + 1.5) == .timedOut, process.isRunning {
                process.terminate()
                process.waitUntilExit()
            }
        }
        try? output.fileHandleForReading.close()
        try? FileManager.default.removeItem(at: scratch)
    }
}
