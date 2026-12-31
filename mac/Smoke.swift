// Compiled only in the test bundle. Uses a synthetic sample, never a microphone.
import AppKit
import WebKit

extension Studio {
    // Never ask the OS for microphone access in regression tests.
    func simulateCapture(_ op: String, _ body: [String:Any], _ reply: @escaping Reply) {
        if op == "record" {
            guard captureFixture == nil, let seconds = body["seconds"] as? Int,
                  [10,15,90].contains(seconds) else { return reply(nil, "Bad test duration") }
            if seconds == 90 {
                guard let file = defaults.string(forKey: "SmokeLong") else { return reply(nil, "No fixture") }
                captureFixture = URL(fileURLWithPath: file)
            } else {
                captureFixture = Bundle.main.resourceURL!.appendingPathComponent("web/presets/mature_m.wav")
            }
            return reply("{}", nil)
        }
        guard let file = captureFixture else { return reply(nil, "Idle") }
        if op == "meter" { return reply("{\"running\":true,\"power\":-20}", nil) }
        captureFixture = nil
        sendAudio(file, imported: true, reply: reply)
    }
    func trace(_ text: String) {
        FileHandle.standardOutput.write(Data((text + "\n").utf8))
    }
    func failTest(_ text: String) -> Never {
        trace("FAIL " + text)
        engine?.stop()
        exit(1)
    }
    func screenshot(_ name: String) async throws {
        let image = try await web.takeSnapshot(configuration: nil)
        let bytes = NSBitmapImageRep(data: image.tiffRepresentation!)!.representation(using: .png, properties: [:])!
        try bytes.write(to: library.appendingPathComponent(name + ".png"))
    }
    func runSmokeTest() {
        Task {
            do {
                @MainActor func run(_ script: String) async throws {
                    let output = try await self.web.callAsyncJavaScript("""
                        const waitFor = async (condition, count=1800) => {
                          for (let i = 0; i < count; i++) {
                            if (condition()) return
                            const box = document.getElementById('message')
                            if (box && !box.hidden && box.classList.contains('error')) throw Error(box.textContent)
                            await new Promise(done => setTimeout(done, 120))
                          }
                          throw Error("timeout " + condition.toString())
                        }
                        """ + "\n" + script, arguments: [:], in: nil, contentWorld: .page)
                    trace(String(describing: output ?? "ok"))
                }
                try await run("""
                    await waitFor(() => document.getElementById('status').className === 'on', 50)
                    if (!models.sovits.ready || !models.qwen3.ready || !models.voxcpm.ready) throw Error('Missing models')
                    chooseModel('voxcpm')
                    $('usePresets').click()
                    document.querySelector('[data-preset=young_m]').click()
                    if (Object.keys(presets).length !== 8 || !broadcast || style !== 'original') throw Error('preset list failed')
                    await new Promise(done => setTimeout(done, 350))
                    return 'ready: '+JSON.stringify(models)
                """)
                try await screenshot("home")
                try await run("""
                    samplePlayer.muted = true
                    for (const key of Object.keys(presets)) {
                        const play = document.querySelector('[data-try="'+key+'"]')
                        play.click()
                        await waitFor(() => samplePlayer.currentTime > 0 && !samplePlayer.paused && samplePlayer.duration > 3, 35)
                        if (preset !== key || play.getAttribute('aria-pressed') !== 'true') throw Error('sample: '+key)
                        play.click()
                        if (!samplePlayer.paused) throw Error('sample stop failed')
                    }
                    document.querySelector('[data-preset=young_f]').click()
                    $('text').value = '在午后的阳光里，给自己留一点时间。'
                    changeTake()
                    if ($('make').disabled || clip) throw Error('should not need a voice clip')
                    $('make').click()
                    await waitFor(() => !locked && !$('result').hidden && $('outputPlayer').duration > 0)
                    if (!$('download').download.includes('青年女声') || !$('details').textContent.includes('青年女声')) throw Error('preset label missing')
                    return 'preset: '+$('details').textContent
                """)
                try await screenshot("young")
                try await run("""
                    chooseModel('qwen3')
                    document.querySelector('[data-preset=news_m]').click()
                    $('make').click()
                    await waitFor(() => !locked && !$('result').hidden && $('outputPlayer').duration > 0)
                    if (!$('download').download.includes('新闻男声') || !$('details').textContent.includes('24 kHz')) throw Error('Qwen preset failed')
                    return 'preset: '+$('details').textContent
                """)
                try await screenshot("news")
                try await run("""
                    chooseModel('voxcpm')
                    $('usePersonal').click()
                    $('import').click()
                    await waitFor(() => clip && $('inputPlayer').duration > 0, 50)
                    $('prompt').value = '你知道吗？我一开始也觉得，这事儿肯定不行。结果一试，居然真的成了！'
                    $('text').value = '听听看，这就是我的声音。'
                    $('remember').checked = true
                    changeTake()
                    $('usePresets').click()
                    const request = await payload()
                    if (request.preset !== 'news_m' || request.voice || request.audio || request.prompt || request.remember) throw Error('mixed personal data with preset')
                    $('usePersonal').click()
                    if (!clip || !$('prompt').value || !$('remember').checked || !$('text').value || style !== 'chat') throw Error('personal state lost')
                    $('compareModels').click()
                    await waitFor(() => !locked && !$('comparison').hidden)
                    await waitFor(() => $('dry').duration > 0 && $('styled').duration > 0, 50)
                    await new Promise(done => setTimeout(done, 500))
                    return 'model comparison: ' + [$('dry').duration,$('styled').duration].join(', ')
                """)
                try await screenshot("compare")
                try await run("""
                    document.querySelector('[data-use=qwen3]').click()
                    if (model !== 'qwen3') throw Error('selection failed')
                    $('make').click()
                    await waitFor(() => !locked && !$('result').hidden && $('outputPlayer').duration > 0)
                    if (!paired.includes($('voice').value) || !$('details').textContent.includes('24 kHz')) throw Error('save failed')
                    return 'saved: ' + $('details').textContent
                """)
                try await screenshot("saved")
                try await run("""
                    chooseModel('voxcpm')
                    $('text').value = '现在再来试试新语气。'
                    changeTake()
                    $('make').click()
                    await waitFor(() => !locked && !$('result').hidden && $('outputPlayer').duration > 0)
                    if (!$('details').textContent.includes('48 kHz')) throw Error('reuse failed')
                    return 'reused: ' + $('details').textContent
                """)
                try await screenshot("vox")
                try await run("""
                    document.querySelector('[data-style=video]').click()
                    document.querySelector('[data-level=strong]').click()
                    $('compare').click()
                    await waitFor(() => !locked && !$('comparison').hidden)
                    await waitFor(() => $('dry').duration > 0 && $('styled').duration > 0, 50)
                    return 'tone comparison: ' + $('firstLabel').textContent + ' / ' + $('takeLabel').textContent
                """)
                let sample = Bundle.main.resourceURL!.appendingPathComponent("web/presets/mature_m.wav")
                let encoded = try Data(contentsOf: sample).base64EncodedString()
                try await run("""
                    chooseModel('sovits')
                    $('voice').value = ''
                    setClip(asAudio({data:'\(encoded)',name:'本机合成示例.wav',type:'audio/wav'}))
                    if (!$('nextSample').disabled) throw Error('practice changed while holding audio')
                    $('recognize').click()
                    await waitFor(()=> !locked && $('prompt').value.includes('河面'))
                    $('saveClip').click()
                    await waitFor(()=> !locked && $('voice').value && !$('trainPane').hidden)
                    if ($('gsvPane').hidden || !$('qwenpane').hidden || !$('voxpane').hidden) throw Error('wrong pane')
                    $('savedPlayer').muted = true
                    $('hearSaved').click()
                    await waitFor(() => !$('savedPlayer').hidden && $('savedPlayer').duration > 3)
                    $('hearSaved').click()
                    if (!$('savedPlayer').hidden) throw Error('reference replay')
                    const which = $('voice').value
                    $('moreSample').click()
                    if ($('voice').value || practice !== 1 || $('fresh').hidden || active) throw Error('read next')
                    $('voice').value = which
                    $('voice').onchange()
                    $('text').value = '风停了，今天的天空特别蓝。'
                    changeTake()
                    $('result').hidden = true
                    window.scrollTo(0,0)
                    return 'offline transcription and save'
                """)
                try await screenshot("before-tune")
                if defaults.string(forKey:"SmokeLong") != nil {
                    try await run("""
                        $('extraSamples').open = true
                        $('addRecording').click()
                        await waitFor(()=>!!longRecording && !$('chosenRecording').hidden)
                        if (!$('extraSamples').querySelector('summary').textContent.includes('长录音')) throw Error('no supplement')
                        return 'long audio: '+Math.round(longRecording.size/1024)+' KB'
                    """)
                    try await screenshot("training-data")
                    try await run("""
                        window.priorRecording = longRecording
                        window.originalSpeaker = $('voice').value
                        window.originalScript = $('text').value
                        $('openRead').click()
                        if (!room.open || active || stagedRead || !document.querySelector('#useRead').disabled)
                            throw Error('bad initial room state')
                        if (room.querySelectorAll('.readSheet p').length !== 8) throw Error('practice script')
                        return 'opened the script without recording'
                    """)
                    try await screenshot("reading")
                    try await run("""
                        $('cancelRead').click()
                        if (room.open || longRecording!==window.priorRecording) throw Error('cancel lost import')
                        $('openRead').click()
                        $('startRead').click()
                        await waitFor(()=>active && !$('readMeter').hidden && !$('startRead').disabled)
                        if (capture.max!==90 || !$('useRead').disabled) throw Error('wrong capture target')
                        await new Promise(done=>setTimeout(done,460))
                        return 'synthetic mic test in progress'
                    """)
                    try await screenshot("recording")
                    try await run("""
                        $('startRead').click()
                        await waitFor(()=>!active && (!!stagedRead || $('readInfo').classList.contains('error')))
                        if (!stagedRead || $('useRead').disabled || longRecording!==window.priorRecording)
                            throw Error('staging failed: '+$('readInfo').textContent)
                        if ($('readBack').hidden) throw Error('no replay')
                        return 'ready for confirmation'
                    """)
                    try await screenshot("confirm")
                    try await run("""
                        $('useRead').click()
                        if (stagedRead || !longRecording || room.open || $('supplementPlayer').hidden ||
                            $('voice').value!==window.originalSpeaker || $('text').value!==window.originalScript ||
                            !document.getElementById('longName').textContent.includes('跟读录音'))
                            throw Error('commit failed')
                        delete window.priorRecording
                        return 'native recording, review and commit passed'
                    """)
                }
                try await run("""
                    $('train').click()
                    await waitFor(()=>!locked && !$('useProfile').hidden, 3000)
                    if ($('compareTuning').hidden || longRecording) throw Error('adapter or data cleanup failed')
                    window.scrollTo(0,0)
                    await new Promise(done => setTimeout(done,350))
                    return 'personalization: '+$('trainingState').textContent
                """)
                try await screenshot("tuned")
                try await run("""
                    $('compareTuning').click()
                    await waitFor(()=>!locked && !$('comparison').hidden)
                    await waitFor(()=>$('dry').duration > 0 && $('styled').duration > 0)
                    if ($('takeLabel').textContent !== '个人微调') throw Error('tune labels')
                    if ($('tuned').checked) useButtons[0].click()
                    if ($('tuned').checked) throw Error('base selection')
                    useButtons[1].click()
                    if (!$('tuned').checked) throw Error('tuning selection')
                    return 'personalization A/B'
                """)
                try await screenshot("tuning-compare")
                try await run("""
                    $('tuned').checked = true
                    $('make').click()
                    await waitFor(()=>!locked && !$('result').hidden && $('outputPlayer').duration>0)
                    if (!$('details').textContent.includes('个人微调') || !$('download').download.startsWith('GPT-SoVITS-')) throw Error('profile render failed')
                    return 'tuned: '+$('details').textContent
                """)
                try await run("""
                    $('usePresets').click()
                    pickPreset('young_f')
                    $('variant').value = 'v2'
                    $('against').value = 'qwen3'
                    $('reading').value = 'clear'
                    changeTake()
                    $('compareModels').click()
                    await waitFor(()=>!locked && !$('comparison').hidden)
                    if ($('firstLabel').textContent.indexOf('Qwen')<0 || !$('takeLabel').textContent.includes('V2 Pro Plus')) throw Error('wrong competitor')
                    $('make').click()
                    await waitFor(()=>!locked && !$('result').hidden && $('outputPlayer').duration>0)
                    if (!$('details').textContent.includes('32 kHz') || $('details').textContent.includes('个人微调')) throw Error('preset mixed')
                    return 'v2: '+$('details').textContent
                """)
                try await screenshot("gsv")
                trace("PASS; worker \(engine!.process.processIdentifier)")
                window.performClose(nil)
            } catch {
                try? await screenshot("failure")
                let details = try? await web.evaluateJavaScript("JSON.stringify([window.voiceDesktop?.name, document.querySelector('#status')?.textContent, document.querySelector('#message')?.textContent])")
                failTest("\((error as NSError).userInfo) \(String(describing: details))")
            }
        }
    }
}
