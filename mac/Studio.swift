import AppKit
import AVFoundation
import WebKit
import UniformTypeIdentifiers

@main @MainActor
final class Studio: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate,
                    WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    static func main() {
        signal(SIGPIPE, SIG_IGN)
        let app = NSApplication.shared
        let delegate = Studio()
        app.setActivationPolicy(.regular)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }

    let files = FileManager.default
    let resources = Bundle.main.resourceURL!
    lazy var index = resources.appendingPathComponent("web/index.html")
    var window: NSWindow!
    var web: WKWebView!
    var engine: Engine?
    var library: URL!
    var scratch: URL!
    var recording: AVAudioRecorder?
    #if STUDIO_TEST
    var captureFixture: URL?
    #endif
    var processing = false
    var lastOutput: String?
    var willQuit = false
    let defaults = UserDefaults.standard

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.appearance = NSAppearance(named: .aqua)
        buildMenu()
        let config = WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "studio")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        let bounds = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1200, height: 900)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(bounds.width - 36, 1170),
                          height: min(bounds.height - 60, 826)),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "声音工作台"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.backgroundColor = .white
        window.isReleasedWhenClosed = false
        window.contentMinSize = NSSize(width: 890, height: 610)
        window.contentView = web
        window.delegate = self
        window.center()
        #if !STUDIO_TEST
        window.setFrameAutosaveName("VoiceStudioMainWindow")
        #endif
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        let appSupport = files.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let preferred = defaults.string(forKey: "SavedLibrary") ?? defaults.string(forKey: "InitialLibrary")
        let folder = preferred.map { URL(fileURLWithPath: $0, isDirectory: true) } ??
            appSupport.appendingPathComponent("声音工作台", isDirectory: true)
        do {
            try start(folder)
        } catch {
            #if STUDIO_TEST
            failTest(error.localizedDescription)
            #else
            let alert = NSAlert(error: error)
            alert.informativeText = "启动失败，请检查应用是否完整，或重新选择一个可读写的资料文件夹。\n" + error.localizedDescription
            alert.addButton(withTitle: "选择文件夹…")
            alert.addButton(withTitle: "退出")
            if alert.runModal() == .alertFirstButtonReturn { chooseLibrary() }
            if engine == nil { NSApp.terminate(nil) }
            #endif
        }
    }

    func start(_ folder: URL) throws {
        for name in ["成品", "音色"] {
            let directory = folder.appendingPathComponent(name, isDirectory: true)
            try files.createDirectory(at: directory, withIntermediateDirectories: true,
                                      attributes: [.posixPermissions: 0o700])
            guard files.isReadableFile(atPath: directory.path), files.isWritableFile(atPath: directory.path)
                else { throw StudioError("无法读写「\(directory.path)」。") }
        }
        let temp = files.temporaryDirectory.appendingPathComponent("VoiceStudio-" + UUID().uuidString)
        try files.createDirectory(at: temp, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        let next: Engine
        do { next = try Engine(resources: resources, library: folder, scratch: temp) }
        catch {
            try? files.removeItem(at: temp)
            throw error
        }
        engine?.stop()
        engine = next
        lastOutput = nil
        scratch = temp
        library = folder
        #if !STUDIO_TEST
        defaults.set(folder.path, forKey: "SavedLibrary")
        #endif
        web.loadFileURL(index, allowingReadAccessTo: index.deletingLastPathComponent())
    }

    func buildMenu() {
        let bar = NSMenu()
        NSApp.mainMenu = bar
        func menu(_ name: String) -> NSMenu {
            let menu = NSMenu(title: name)
            let root = NSMenuItem()
            bar.addItem(root)
            root.submenu = menu
            return menu
        }
        let app = menu("声音工作台")
        app.addItem(withTitle: "关于声音工作台", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "隐藏声音工作台", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "退出声音工作台", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = menu("文件")
        file.addItem(withTitle: "导入音频…", action: #selector(openAudio), keyEquivalent: "o").target = self
        file.addItem(withTitle: "生成语音", action: #selector(generate), keyEquivalent: "\r").target = self
        file.addItem(withTitle: "另存 WAV…", action: #selector(exportLast), keyEquivalent: "s").target = self
        file.addItem(.separator())
        file.addItem(withTitle: "打开成品文件夹", action: #selector(openOutputs), keyEquivalent: "j").target = self
        file.addItem(withTitle: "打开音色文件夹", action: #selector(openVoices), keyEquivalent: "k").target = self
        file.addItem(withTitle: "选择资料文件夹…", action: #selector(chooseLibrary), keyEquivalent: "").target = self
        file.addItem(.separator())
        file.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        let edit = menu("编辑")
        for (title, action, key) in [("撤销","undo:","z"), ("重做","redo:","Z"), ("剪切","cut:","x"),
                                     ("复制","copy:","c"), ("粘贴","paste:","v"), ("全选","selectAll:","a")] {
            edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        let windows = menu("窗口")
        windows.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windows.addItem(withTitle: "切换全屏", action: #selector(NSWindow.toggleFullScreen(_:)),
                        keyEquivalent: "f").keyEquivalentModifierMask = [.control, .command]
        NSApp.windowsMenu = windows
    }

    @objc func openAudio() { web.evaluateJavaScript("void importAudio()") }
    @objc func generate() { web.evaluateJavaScript("document.getElementById('make').click()") }
    @objc func exportLast() {
        if lastOutput == nil || processing { NSSound.beep(); return }
        web.evaluateJavaScript("document.getElementById('download').click()")
    }
    @objc func openOutputs() { showFolder("成品") }
    @objc func openVoices() { showFolder("音色") }
    func showFolder(_ name: String) {
        guard let library else { return }
        NSWorkspace.shared.open(library.appendingPathComponent(name, isDirectory: true))
    }
    @objc func chooseLibrary() {
        guard !processing, recording == nil else { NSSound.beep(); return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = library
        panel.prompt = "使用此文件夹"
        panel.message = "将在这里读取或创建「音色」和「成品」。切换后会清空当前文稿和临时录音，原有文件仍保留在原处。"
        if panel.runModal() == .OK, let url = panel.url, url.path != library?.path {
            do { try start(url) } catch { NSAlert(error: error).runModal() }
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if !willQuit { NSApp.terminate(nil) }
        return willQuit
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if !willQuit && (processing || recording != nil) {
            let alert = NSAlert()
            alert.messageText = recording == nil ? "本地任务尚未完成，确定退出？" : "录音尚未结束，确定退出？"
            alert.informativeText = "退出会停止当前操作。已保存的音色和成品将保留。"
            alert.addButton(withTitle: "继续")
            alert.addButton(withTitle: "停止并退出")
            if alert.runModal() != .alertSecondButtonReturn { return .terminateCancel }
        }
        willQuit = true
        return .terminateNow
    }
    func applicationWillTerminate(_ notification: Notification) {
        recording?.stop()
        engine?.stop()
        web.configuration.userContentController.removeScriptMessageHandler(forName: "studio", contentWorld: .page)
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        let allowed = action.targetFrame?.isMainFrame == true && url?.isFileURL == true && url?.path == index.path
        decisionHandler(allowed ? .allow : .cancel)
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "替换")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        recording?.stop()
        recording = nil
        webView.loadFileURL(index, allowingReadAccessTo: index.deletingLastPathComponent())
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        #if STUDIO_TEST
        runSmokeTest()
        #endif
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage, replyHandler reply: @escaping Reply) {
        guard message.frameInfo.isMainFrame, message.webView === web, web.url?.path == index.path,
              let packet = message.body as? [String: Any], let op = packet["op"] as? String,
              let body = packet["body"] as? [String: Any], let current = engine else {
            return reply(nil, "无法访问本地引擎。")
        }
        #if STUDIO_TEST
        if ["record", "meter", "stop"].contains(op) {
            return simulateCapture(op, body, reply)
        }
        #endif
        switch op {
        case "outputs", "voices":
            showFolder(op == "outputs" ? "成品" : "音色")
            reply("{}", nil)
        case "import": importFile(reply)
        case "importTraining": importFile(reply, training: true)
        case "record":
            guard let seconds = body["seconds"] as? Int, [10, 15, 90].contains(seconds) else {
                return reply(nil, "请重新选择录音方式。")
            }
            record(reply, seconds: TimeInterval(seconds))
        case "stop": stopRecording(reply)
        case "meter":
            guard let mic = recording else { return reply(nil, "录音已停止。") }
            mic.updateMeters()
            reply("{\"power\":\(mic.averagePower(forChannel: 0)),\"running\":\(mic.isRecording)}", nil)
        case "audio", "export":
            guard let name = body["file"] as? String, name == lastOutput,
                  !name.contains("/"), name.hasSuffix(".wav") else { return reply(nil, "请先生成语音。") }
            let url = library.appendingPathComponent("成品").appendingPathComponent(name)
            guard (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == false else {
                return reply(nil, "找不到 WAV 文件，请在成品文件夹中检查。")
            }
            if op == "export" { saveFile(url, reply) }
            else { sendAudio(url, imported: false, reply: reply) }
        case "status", "info", "generate", "preview", "transcribe", "saveVoice", "train", "voiceSample":
            if op != "status" && op != "info" { processing = true }
            current.send(packet) { [weak self] result, error in
                guard let self, self.engine === current else { return reply(nil, "已切换资料文件夹。") }
                if ["preview", "transcribe", "saveVoice", "voiceSample"].contains(op) || error != nil { self.processing = false }
                if ["status","generate","train"].contains(op), let raw = result as? String,
                   let status = try? JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String: Any] {
                    if op == "status" { self.processing = status["phase"] as? String == "busy" }
                    if status["phase"] as? String == "done" { self.lastOutput = status["file"] as? String }
                    if status["error"] != nil { self.processing = false }
                }
                reply(result, error)
            }
        default: reply(nil, "此操作不可用。")
        }
    }
}

extension Studio {
    func importFile(_ reply: @escaping Reply, training: Bool = false) {
        #if STUDIO_TEST
        if let reference = defaults.string(forKey: training ? "SmokeLong" : "SmokeInput") {
            return sendAudio(URL(fileURLWithPath: reference), imported: true, reply: reply)
        }
        #endif
        let dialog = NSOpenPanel()
        dialog.title = training ? "导入微调录音" : "导入参考声音"
        dialog.prompt = "导入"
        dialog.message = training
            ? "请选择 15–90 秒同一人的独白。录音会在本机切段，用于本次微调。"
            : "建议选择 6–9 秒的单人录音。GPT-SoVITS 使用 3–10 秒，其他模型支持 2–15 秒。"
        dialog.allowedContentTypes = [.audio] + ["m4a", "webm", "ogg", "aac", "flac"].compactMap { UTType(filenameExtension: $0) }
        dialog.allowsMultipleSelection = false
        dialog.beginSheetModal(for: window) { response in
            guard response == .OK, let url = dialog.url else { return reply("{}", nil) }
            self.sendAudio(url, imported: true, reply: reply)
        }
    }

    func sendAudio(_ url: URL, imported: Bool, temporary: Bool = false, reply: @escaping Reply) {
        DispatchQueue.global(qos: .userInitiated).async {
            defer { if temporary { try? FileManager.default.removeItem(at: url) } }
            do {
                let attributes = try url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
                guard attributes.isRegularFile == true, let size = attributes.fileSize, size > 0 else {
                    throw StudioError("音频文件为空，请重新选择。")
                }
                if imported && size > 30 * 1024 * 1024 { throw StudioError("请先裁剪音频，文件需小于 30 MB。") }
                let mime = UTType(filenameExtension: url.pathExtension)?.preferredMIMEType ?? "audio/wav"
                let bytes = try Data(contentsOf: url, options: .mappedIfSafe)
                let message = ["name": temporary ? "刚才的录音.wav" : url.lastPathComponent,
                               "type": mime, "data": bytes.base64EncodedString()]
                let encoded = try JSONSerialization.data(withJSONObject: message, options: [.withoutEscapingSlashes])
                let text = String(decoding: encoded, as: UTF8.self)
                DispatchQueue.main.async { reply(text, nil) }
            } catch {
                DispatchQueue.main.async { reply(nil, error.localizedDescription) }
            }
        }
    }

    func saveFile(_ source: URL, _ reply: @escaping Reply) {
        let dialog = NSSavePanel()
        dialog.title = "另存 WAV"
        dialog.nameFieldStringValue = source.lastPathComponent
        dialog.allowedContentTypes = [.wav]
        dialog.canCreateDirectories = true
        dialog.beginSheetModal(for: window) { response in
            guard response == .OK, let target = dialog.url else { return reply("{}", nil) }
            do {
                if target.standardizedFileURL != source.standardizedFileURL {
                    try Data(contentsOf: source, options: .mappedIfSafe).write(to: target, options: .atomic)
                }
                reply("{}", nil)
            } catch { reply(nil, "无法保存音频。\n" + error.localizedDescription) }
        }
    }

    func record(_ reply: @escaping Reply, seconds: TimeInterval) {
        guard recording == nil, !processing else { return reply(nil, "请先完成当前操作。") }
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { allowed in
                DispatchQueue.main.async {
                    if allowed { self.record(reply, seconds: seconds) }
                    else { reply(nil, "未获得麦克风权限。可在「系统设置 → 隐私与安全性 → 麦克风」中开启，也可以导入音频。") }
                }
            }
        case .authorized:
            do {
                let path = scratch.appendingPathComponent(UUID().uuidString + ".wav")
                let settings: [String: Any] = [
                    AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 24000.0,
                    AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                    AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsFloatKey: false
                ]
                let recorder = try AVAudioRecorder(url: path, settings: settings)
                recorder.isMeteringEnabled = true
                guard recorder.prepareToRecord(), recorder.record(forDuration: seconds) else {
                    throw StudioError("请检查系统的声音输入设备。")
                }
                recording = recorder
                reply("{}", nil)
            } catch { reply(nil, "无法录音，请检查系统的声音输入设备，或导入一段音频。") }
        default:
            reply(nil, "需要麦克风权限。请在「系统设置 → 隐私与安全性 → 麦克风」中允许声音工作台使用麦克风，或直接导入音频。")
        }
    }

    func stopRecording(_ reply: @escaping Reply) {
        guard let mic = recording else { return reply(nil, "没有正在进行的录音。") }
        mic.stop()
        recording = nil
        sendAudio(mic.url, imported: true, temporary: true, reply: reply)
    }
}
