'use strict'
// Only loaded in the signed bundle. WebKit sends messages to the native window.
async function voiceDesktop(op, body = {}) {
  const json = await window.webkit.messageHandlers.studio.postMessage({op, body})
  const answer = JSON.parse(json)
  if (answer.error) throw Error(answer.error)
  return answer
}
function asAudio({data, name, type}) {
  const bytes = Uint8Array.fromBase64 ? Uint8Array.fromBase64(data) :
    Uint8Array.from(atob(data), c => c.charCodeAt(0))
  return new File([bytes], name, {type})
}
async function desktopAudio(file) {
  return new Response(asAudio(await voiceDesktop('audio', {file})))
}
async function importAudio() {
  if (active || locked || room.open) return
  try {
    const result = await voiceDesktop('import')
    if (result.data) {
      $('voice').value = ''
      pauseAll()
      setClip(asAudio(result))
    }
  } catch (error) { failed(error) }
}
async function startDesktopMic(c) {
  await voiceDesktop('record',{seconds:c.max})
  if (capture !== c) {
    await voiceDesktop('stop').catch(()=>{})
    return
  }
  micReady(c, () => {
    voiceDesktop('stop').then(raw => finishMic(c,asAudio(raw)))
      .catch(err => finishMic(c,null,err.message))
  })
  const g = c.canvas.getContext('2d')
  const amplitudes = new Float32Array(100)
  g.fillStyle = '#c94330'
  let pending = false
  c.meterTimer = setInterval(async () => {
    if (capture !== c || pending || c.stopped) return
    micTick(c)
    pending = true
    try {
      const {power, running} = await voiceDesktop('meter')
      if (capture !== c || c.stopped) return
      if (!running) return stopMic()
      amplitudes.copyWithin(0,1)
      amplitudes[99] = Math.min(21,Math.pow(10, power/40) * 42)
      g.clearRect(0,0,600,44)
      amplitudes.forEach((h,i)=>g.fillRect(i*6,21-h,4,2+h*2))
    } catch { if (capture === c) stopMic() }
    finally { pending = false }
  }, 55)
}
function setupDesktop() {
  $('import').onclick = importAudio
  $('download').onclick = e => {
    e.preventDefault()
    voiceDesktop('export', {file:$('download').download}).catch(failed)
  }
  document.addEventListener('dragover', e => {
    if (e.dataTransfer.types.includes('Files')) e.preventDefault()
  })
  document.addEventListener('drop', e => {
    const file = e.dataTransfer.files[0]
    if (!file) return
    e.preventDefault()
    if (locked || active || room.open) return
    if (!file.type.startsWith('audio/') && !/\.(wav|mp3|flac|m4a|aac|aiff?|caf|ogg|webm)$/i.test(file.name))
      return notice('请拖入音频文件。', true)
    if (file.size > 30 * 1024 * 1024) return notice('请先裁剪音频，文件需小于 30 MB。',true)
    $('voice').value = ''
    pauseAll()
    setClip(file)
  })
  $('import').title = '⌘O 选择文件，或将音频拖入窗口'
  $('make').title = '⌘回车 生成语音'
  $('download').title = '⌘S 另存为 WAV'
  // Keep input and action controls visible in the smaller desktop window.
  new MutationObserver(() => {
    if (!$('message').hidden) $('message').scrollIntoView({behavior:'smooth',block:'nearest'})
  }).observe($('message'), {childList:true})
}
