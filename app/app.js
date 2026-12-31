'use strict'
const $ = id => document.getElementById(id)
let token = '', clip = null, capture = null, locked = false, active = false
let sourceUrl = '', resultUrl = '', job = 0
let profiles = {}, style = '', level = 'natural', lastSeed = null, comparing = false
let model = 'voxcpm', models = {}, paired = [], comparisonKind = ''
let presets = {}, preset = '', broadcast = true
let presetStyle = 'original', personalStyle = 'chat'
const samplePlayer = $('samplePlayer')
const modelButtons = document.querySelectorAll('[data-model]')
const useButtons = document.querySelectorAll('[data-use]')
function chooseModel(name) {
  if (locked || active || !models[name]?.ready || name === model) return
  pauseAll()
  if (comparisonKind !== 'models' || !Array.from(useButtons).some(b=>b.dataset.use===name)) resetComparison()
  model = name
  try {localStorage.setItem('voiceStudio.model', model)} catch {}
  sync()
}
modelButtons.forEach(b => { b.onclick = () => chooseModel(b.dataset.model) })
useButtons.forEach((b,i) => { b.onclick = () => {
  if (comparisonKind !== 'tuning') return chooseModel(b.dataset.use)
  if (locked || active) return
  $('tuned').checked = i === 1
  sync()
} })
$('language').onchange = $('referenceMode').onchange = () => changeTake()
const levels = ['light','natural','strong']
const players = Array.from(document.querySelectorAll('audio'))
for (const player of players) player.addEventListener('play', () => {
  for (const other of players) if (other !== player) other.pause()
})
function pauseAll() { players.forEach(a => a.pause()) }
function refreshSample() {
  const playing = !samplePlayer.paused && !samplePlayer.ended
  for (const button of document.querySelectorAll('[data-try]')) {
    const key = button.dataset.try
    const current = playing && samplePlayer.dataset.key === key
    button.setAttribute('aria-pressed', String(current))
    button.setAttribute('aria-label', (current ? '停止试听' : '试听并选用') + presets[key].label)
    button.title = button.getAttribute('aria-label')
    button.querySelector('use').setAttribute('href', current ? '#stopMark' : '#playMark')
  }
  $('sampleHint').textContent = playing ? '正在试听 · ' + presets[samplePlayer.dataset.key].label :
    '点击播放键试听并选用，点击名称直接选择。'
  $('sampleTime').textContent = ''
}
samplePlayer.onplay = samplePlayer.onpause = samplePlayer.onended = refreshSample
samplePlayer.ontimeupdate = () => {
  if (!samplePlayer.paused && isFinite(samplePlayer.duration)) {
    $('sampleTime').textContent = samplePlayer.currentTime.toFixed(1) + ' / ' + samplePlayer.duration.toFixed(1) + ' 秒'
  }
}
function switchSource(usePreset) {
  if (locked || active || broadcast === usePreset || (usePreset && !presets[preset])) return
  pauseAll()
  if (broadcast) presetStyle = style
  else personalStyle = style
  broadcast = usePreset
  style = broadcast ? presetStyle : personalStyle
  try { localStorage.setItem('voiceStudio.source', broadcast ? 'preset' : 'mine') } catch {}
  notice()
  changeTake()
}
$('usePresets').onclick = () => switchSource(true)
$('usePersonal').onclick = () => switchSource(false)
function pickPreset(key) {
  if (locked || active || !broadcast || !presets[key] || key === preset) return
  pauseAll()
  preset = key
  try { localStorage.setItem('voiceStudio.preset', key) } catch {}
  notice()
  changeTake()
}
async function audition(key) {
  if (locked || active || !broadcast) return
  const stop = !samplePlayer.paused && samplePlayer.dataset.key === key
  pauseAll()
  if (stop) return
  pickPreset(key)
  samplePlayer.dataset.key = key
  samplePlayer.src = 'presets/' + key + '.wav'
  try { await samplePlayer.play() }
  catch (err) {
    if (err.name !== 'AbortError' && samplePlayer.dataset.key === key)
      notice('这段样音未能播放，请重新选择。', true)
  }
}
function listPresets(items) {
  presets = items || {}
  let preferred = ''
  try {
    preferred = localStorage.getItem('voiceStudio.preset')
    broadcast = localStorage.getItem('voiceStudio.source') !== 'mine'
  } catch {}
  preset = Object.hasOwn(presets, preferred) ? preferred : Object.keys(presets)[0] || ''
  broadcast = broadcast && !!preset
  $('presetCount').textContent = Object.keys(presets).length + ' 款音色'
  for (const [key, item] of Object.entries(presets)) {
    const row = $('presenterTemplate').content.firstElementChild.cloneNode(true)
    row.dataset.pair = key.split('_')[0]
    const play = row.querySelector('.tryVoice')
    play.dataset.try = key
    play.onclick = () => audition(key)
    const pick = row.querySelector('.pickVoice')
    pick.dataset.preset = key
    pick.onclick = () => pickPreset(key)
    row.querySelector('b').textContent = item.label
    row.querySelector('small').textContent = item.description
    $('presenters').append(row)
  }
  refreshSample()
}
function resetComparison() {
  lastSeed = null
  comparisonKind = ''
  $('comparison').hidden = true
  for (const id of ['dry','styled']) {
    const audio = $(id)
    audio.pause()
    if (audio.src) URL.revokeObjectURL(audio.src)
    audio.removeAttribute('src')
  }
}
function changeTake() { resetComparison(); sync() }
function selectStyle(name) {
  style = name
  changeTake()
}
$('original').onclick = () => selectStyle('original')
document.querySelectorAll('[data-level]').forEach(button => {
  button.onclick = () => {level = button.dataset.level; changeTake()}
})
$('custom').onclick = () => {
  const opening = $('control').hidden
  $('control').hidden = !opening
  $('custom').setAttribute('aria-expanded',String(opening))
  $('custom').textContent = opening ? '收起' : $('control').value.trim() ? '已补充' : '补充语气'
  if (opening) $('control').focus()
}
function notice(text = '', error = false) {
  $('message').hidden = !text
  $('message').className = error ? 'error' : ''
  $('message').textContent = text
}
async function api(path, body) {
  if (window.voiceDesktop) return window.voiceDesktop(path, body)
  const res = await fetch('/api/' + path, body ? {
    method:'POST', headers:{'Content-Type':'application/json', 'X-Vox-Token':token},
    body:JSON.stringify(body)
  } : {cache:'no-store'})
  const info = await res.json()
  if (!res.ok) throw Error(info.message || '连接已过期，请刷新页面。')
  return info
}
const gsvNames = {v5:'V5 Turbo', v2:'V2 Pro Plus'}
let tuning = {}, currentProfile = '', library = []
const practices = [
  ['惊喜', $('sample').textContent, '想象朋友就在面前。开头带点好奇，停一下，笑着说出结果。'],
  ['讲述', '傍晚回家的路上，我闻到一阵桂花香。抬头一看，那棵老树又开花了。', '慢慢回想这个场景，在「抬头一看」前轻轻停一下。'],
  ['提问', '如果明天可以放一天假，你会留在家里好好休息，还是坐上火车去海边？', '想象对方正在思考，两个选项的语气稍微拉开一点。'],
  ['安慰', '别着急，先坐下来喝口水。今天的事情已经做得很好了，剩下的，我们明天再说。', '放松肩膀，语气柔和，让每个停顿自然落下。'],
  ['口播', '出发前，记得检查这三样东西。身份证、充电器，还有一把能放进背包的小伞。', '轻快地说出清单，在最后一项上多停半拍。'],
  ['期待', '再过几天，我们就能见面了。我已经想好，第一站就去街角那家小店吃早饭。', '带一点笑意，想象即将见到很久没见的朋友。'],
  ['讲解', '先把水烧开，等一小会儿，再沿着杯壁慢慢倒进去。这样泡出来的茶更香。', '把先后次序讲清楚，重点放在「慢慢」两个字上。'],
  ['回忆', '小时候，每到下雨天，我就趴在窗边，看两颗小水珠比赛，谁先跑到最下面。', '前半句轻一些，最后一句带一点孩子气的好奇。'],
  ['坚定', '我知道这条路不好走。可既然已经决定了，就认真做完，一步一步来。', '用平时说话的音量，重读「认真做完」，收尾稳一些。'],
  ['分享', '听说周末会放晴，咱们早点出门吧。带上相机，说不定还能拍到第一缕阳光。', '像邀请朋友一样说话，开头明快，结尾轻一点。']
]
let practice = 0, seconds = {}, replayURL = '', longRecording = null
function setPractice(number) {
  practice = number % practices.length
  const [tone,sentence,help] = practices[practice]
  $('practiceLabel').textContent = tone + ' · ' + (practice+1) + ' / ' + practices.length + ' · 建议 6–9 秒'
  $('sample').textContent = sentence
  $('help').textContent = help
}
setPractice(0)
$('nextSample').onclick = () => {
  if (clip || active || locked) return
  if ($('prompt').value === $('sample').textContent) $('prompt').value = ''
  setPractice(practice+1)
  changeTake()
}
$('moreSample').onclick = () => {
  if (locked || active) return
  $('voice').value = ''
  $('voice').onchange()
  if (!clip) $('nextSample').click()
  $('record').focus()
}
function clearSavedPlayer() {
  const audio = $('savedPlayer')
  audio.pause()
  if (replayURL) URL.revokeObjectURL(replayURL)
  replayURL = ''
  audio.removeAttribute('src')
  audio.hidden = true
  $('hearSaved').textContent = '听原声'
}
$('hearSaved').onclick = async () => {
  if (replayURL) return clearSavedPlayer()
  if (locked || active || !$('voice').value || broadcast) return
  pauseAll()
  const voice = $('voice').value
  $('hearSaved').disabled = true
  try {
    const {audio} = await api('voiceSample',{voice})
    if (broadcast || voice !== $('voice').value || locked || active) return
    const bytes = Uint8Array.from(atob(audio),c=>c.charCodeAt(0))
    replayURL = URL.createObjectURL(new Blob([bytes],{type:'audio/wav'}))
    const player = $('savedPlayer')
    player.src = replayURL
    player.hidden = false
    $('hearSaved').textContent = '收起'
    await player.play().catch(()=>{})
  } catch (err) {failed(err)}
  finally { $('hearSaved').disabled = false }
}
function voiceLabel(name) {
  const match = name.match(/^我的声音-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)-[a-f0-9]{6}$/)
  let label = match ? '我的声音 · '+match[2]+'月'+match[3]+'日 '+match[4]+':'+match[5]+':'+match[6] : name
  if (seconds[name]) label += ' · '+seconds[name].toFixed(1)+' 秒'
  if (Object.hasOwn(tuning,name)) label += ' · 已微调'
  return label
}
function updateDuration() {
  const extras = Array.from($('sampleList').querySelectorAll('input:checked'))
  const total = extras.reduce((v,b)=>v+(seconds[b.value]||0),seconds[$('voice').value]||0)
  const desc = extras.length ? '已选 '+(extras.length+1)+' 段 · '+total.toFixed(1)+' 秒' : ''
  $('extraSamples').querySelector('summary').textContent = longRecording ?
    (desc ? desc+' + 长录音' : '已添加长录音') : desc || '补充长录音或其他样本'
}
function setSupplement(file, label='') {
  if (file && file.size > 30*1024*1024) {
    $('trainingFile').value = ''
    return notice('长录音需小于 30 MB，请先裁剪录音。',true)
  }
  longRecording = file
  $('trainingFile').value = ''
  $('chosenRecording').hidden = !file
  $('longName').textContent = label || file?.name || ''
  setAudioFile($('supplementPlayer'), file)
  updateDuration()
}
$('addRecording').onclick = async () => {
  if (locked || active) return
  if (!window.voiceDesktop) return $('trainingFile').click()
  try {
    const result = await voiceDesktop('importTraining')
    if (result.data) setSupplement(asAudio(result))
  } catch (err) { failed(err) }
}
$('trainingFile').onchange = e => {
  if (e.target.files.length) setSupplement(e.target.files[0])
}
$('removeLong').onclick = () => setSupplement(null)
$('sampleList').onchange = updateDuration

function resetProfile() {
  clearSavedPlayer()
  currentProfile = ''
  $('savedPrompt').value = ''
  setSupplement(null)
  $('extraSamples').open = false
  $('sampleList').replaceChildren()
  for (const name of library.filter(k=> k !== $('voice').value)) {
    const label = document.createElement('label')
    const box = document.createElement('input')
    box.type = 'checkbox'
    box.value = name
    label.className = 'check'
    label.append(box, document.createTextNode(voiceLabel(name)))
    $('sampleList').append(label)
  }
  updateDuration()
}
function setupGSV(saved, hasText) {
  const on = model === 'sovits'
  const voice = $('voice').value
  const variant = $('variant').value
  const entry = saved && Object.hasOwn(tuning,voice) ? tuning[voice] : null
  const present = entry && Object.hasOwn(entry.variants,variant)
  const key = voice+'|'+variant+'|'+!!present
  if (currentProfile !== key) {
    $('tuned').checked = !!(present && entry.variants[variant])
    currentProfile = key
  }
  $('gsvPane').hidden = !on
  $('reviewLabel').textContent = broadcast ? '复核读音' : '复核读音和音色'
  $('nextSample').disabled = active || !!clip
  $('moreSample').textContent = clip ? '回到录音' : '录下一段'
  $('gsvStatus').textContent = broadcast ? '沿用播音员的音色与语气' :
    hasText ? '参考声音和原话' : '本机自动识别原话'
  $('gsvTip').textContent = broadcast ?
    '节奏可调节速度、停顿和起伏。复核读音会在本机检查疑似漏读的句子。' :
    saved ? '录音决定基础情绪。开启复核后，每段生成至少两版，优先选读音准确、接近原声的一版。' :
    '请录 3–10 秒有表情的独白。原话留空时自动识别，保存音色后可做个人微调。'
  $('packHelp').textContent = paired.includes(voice) ? '已保存录音和原话，可在三个模型间复用。' :
    on ? '这段录音没有原话，可由本机自动识别。' : '这段录音没有原话，可以识别后再合成。'
  $('savedPrompt').placeholder = paired.includes(voice) ? '留空时沿用已保存的原话' : '可识别后校正，本次修改不会覆盖录音'
  $('trainPane').hidden = !on || !saved
  $('extraSamples').hidden = !on || !saved
  $('trainingState').textContent = !entry ? '未微调' : entry.clips+' 段 · '+entry.seconds.toFixed(1)+' 秒'
  $('train').textContent = entry ? '重新微调' : '本机微调'
  $('trainHint').textContent = !entry ?
    '至少需要 6 秒人声。建议用约 1 分钟不同内容的录音，可点「录下一段」练习提问、讲述和感叹。' :
    !present ? '这个版本没有通过复核，请切换至 '+gsvNames[Object.keys(entry.variants)[0]]+' 试听。' :
    (entry.variants[variant] ? '微调版已通过对照复核。' : '两版复核结果接近，默认使用原版。') +
    (entry.seconds < 55 ? '短样本提升有限，建议补充同一人的录音。' : '可用同一段文稿对比试听。')
  $('useProfile').hidden = !present
  $('compareTuning').hidden = !on || !present
  $('compareTuning').disabled = !on || !present || $('make').disabled
  $('recognize').disabled = active || !clip || !models.sovits?.ready
  $('saveClip').disabled = active || !clip
  $('savedRecognize').disabled = active || !saved || !models.sovits?.ready
  $('train').disabled = active || !saved || !models.sovits?.ready
  $('compareModels').disabled = $('make').disabled ||
      (on ? !models[$('against').value]?.ready : !models.voxcpm?.ready || !models.qwen3?.ready)
  if (!comparing) $('compareTuning').textContent = '微调对比'
  if (on) {
    $('rate').textContent = (variant === 'v5' ? '48' : '32')+' kHz · WAV'
    $('mode').textContent = (broadcast ? presets[preset]?.label+' · ' : '')+gsvNames[variant]+
      (present && $('tuned').checked ? ' · 个人微调' : '')
  }
}
async function manageVoice(op) {
  if (locked || active || broadcast) return
  const voice = $('voice').value
  if (!voice && !clip) return
  const extra = Array.from($('sampleList').querySelectorAll('input:checked'), item => item.value)
  if (op === 'train' && extra.length>15) return notice('一次最多补充 15 段录音。',true)
  pauseAll()
  changeTake()
  locked = true
  sync()
  const prompt = voice ? $('savedPrompt') : $('prompt')
  const label = op === 'saveVoice' ? '正在保存音色' : op === 'train' ? '正在准备本机微调' : '正在识别原话'
  $('makeLabel').textContent = label+'…'
  notice(label+'…')
  let queued = false
  try {
    const data = {voice, audio:voice ? '' : await encode(clip), prompt:prompt.value.trim()}
    if (op === 'train') {
      data.extra = extra
      if (longRecording) data.recording = await encode(longRecording)
    }
    const result = await api(op, data)
    if (op === 'transcribe') {
      prompt.value = result.text
      notice('原话已在本机识别，请核对人名、数字和停顿。')
    } else if (op === 'saveVoice') {
      setClip(null)
      await connect(result.voice)
      notice('录音已存入「我的声音」。现在可以微调，也可以继续录制下一段。')
    } else {
      queued = true
      await monitor()
    }
  } catch(err) {failed(err)}
  finally {
    if (!queued) {
      locked = false
      sync()
    }
  }
}
$('saveClip').onclick = () => manageVoice('saveVoice')
$('recognize').onclick = $('savedRecognize').onclick = () => manageVoice('transcribe')
$('train').onclick = () => manageVoice('train')
$('variant').onchange = $('reading').onchange = $('against').onchange = $('review').onchange = changeTake
$('tuned').onchange = () => comparisonKind === 'tuning' ? sync() : changeTake()
$('savedPrompt').oninput = changeTake
$('compareTuning').onclick = () => previewBoth('tuning')

function sync() {
  const saved = !broadcast && !!$('voice').value
  const qwen = model === 'qwen3'
  const vox = model === 'voxcpm'
  const hasText = broadcast || (saved ? paired.includes($('voice').value) || !!$('savedPrompt').value.trim() : !!$('prompt').value.trim())
  const pairedMode = hasText && $('referenceMode').value === 'auto'
  $('usePresets').disabled = active || !preset
  $('usePersonal').disabled = active || !token
  $('usePresets').setAttribute('aria-pressed', String(broadcast))
  $('usePersonal').setAttribute('aria-pressed', String(!broadcast))
  $('personal').hidden = $('packs').hidden = broadcast
  $('studioVoices').hidden = $('presetCount').hidden = !broadcast
  for (const button of document.querySelectorAll('[data-preset]')) {
    const selected = button.dataset.preset === preset
    button.setAttribute('aria-pressed', String(selected))
    button.parentElement.classList.toggle('chosen', selected)
  }
  modelButtons.forEach(b => {
    const name = b.dataset.model
    b.disabled = locked || active || !models[name]?.ready
    b.setAttribute('aria-pressed', String(name === model))
    b.title = models[name]?.ready ? models[name].label : '本地模型未就绪'
  })
  useButtons.forEach((b,i) => {
    const tune = comparisonKind === 'tuning'
    const selected = tune ? $('tuned').checked === (i === 1) : b.dataset.use === model
    b.hidden = comparisonKind !== 'models' && !tune
    b.disabled = locked || active || selected
    b.textContent = selected ? '已选用' : tune ? '选用此版' : '选用此模型'
  })
  $('voxpane').hidden = !vox
  $('qwenpane').hidden = !qwen
  $('rate').textContent = ((models[model]?.rate || 48000) / 1000) + ' kHz · WAV'
  $('qwenStatus').textContent = pairedMode ? '录音 + 原话' : '仅参考音色'
  $('qwenTip').textContent = pairedMode ? '使用录音原话还原说话节奏。想改变情绪，可以直接录一段带有目标语气的声音。' :
    hasText ? '仅使用录音中的音色。选择「自动匹配」可同时使用录音原话。' :
    '可以只用录音。填入准确的录音原话，通常更像本人。语气主要由参考录音决定。'
  if (broadcast) {
    $('qwenStatus').textContent = pairedMode ? '跟随预设' : '仅参考音色'
    $('qwenTip').textContent = pairedMode ?
      '自动配对播音员的样音和原话，让朗读保留样音的节奏与语气。' :
      '只提取播音员的音色。想保留样音的节奏和语气，可以选择「自动匹配」。'
  }
  $('fresh').hidden = saved
  $('saved').hidden = !saved
  const follow = style === 'original'
  $('expression').hidden = follow
  $('compare').hidden = follow || !vox
  $('originalHint').hidden = !follow
  $('original').textContent = broadcast ? '跟随预设' : '跟随原声'
  $('originalHint').textContent = broadcast ? '沿用播音员的语气和节奏。选择上方任一语气，可以调整表现力。' :
    '沿用录音里的节奏和情绪。录音原话填写准确时，通常更贴近本人。'
  $('original').setAttribute('aria-pressed',String(follow))
  document.querySelectorAll('[data-style]').forEach(b => b.setAttribute('aria-pressed',String(b.dataset.style === style)))
  document.querySelectorAll('[data-level]').forEach(b => b.setAttribute('aria-pressed',String(b.dataset.level === level)))
  if (profiles[style] && !follow) $('direction').textContent = profiles[style][1][levels.indexOf(level)]
  $('mode').textContent = qwen ? 'Qwen3-TTS · Base 1.7B' : follow ? (hasText ? '跟随录音的语气和节奏' : '可填录音原话，增强相似度') : 'VoxCPM 2 · ' + (profiles[style]?.[0] || '自然聊天')
  if (broadcast && presets[preset]) $('mode').textContent = presets[preset].label + ' · ' +
    (qwen ? $('qwenStatus').textContent : follow ? '跟随预设' : profiles[style][0])
  $('count').textContent = $('text').value.length + ' / 3000'
  const hasVoice = broadcast ? !!presets[preset] : saved || !!clip
  $('make').disabled = !token || !models[model]?.ready || locked || active || !hasVoice || !$('text').value.trim()
  $('compare').disabled = $('make').disabled || follow || !vox
  setupGSV(saved, hasText)
  if (!comparing) {
    $('compare').textContent = comparisonKind === 'style' ? '换版语气' : '语气对比'
    $('compareModels').textContent = comparisonKind === 'models' ? '重新对比' : '模型对比'
  }
  $('left').disabled = $('right').disabled = $('example').disabled = locked
  $('import').disabled = $('voice').disabled = $('discard').disabled = active
  if (!locked) $('makeLabel').textContent = '生成语音'
}
async function connect(selectVoice) {
  const info = await api('info')
  if (!info.styles || !info.models) throw Error('服务尚未更新，请重新启动声音克隆。')
  models = info.models
  if (info.managerPort && !$('manageModels')) {
    const manage = document.createElement('button')
    manage.className = 'plain'
    manage.id = 'manageModels'
    manage.textContent = '模型管理'
    manage.onclick = () => {
      if (locked || active) return notice('请先完成当前任务或录音。', true)
      if (confirm('返回模型管理会清空未保存的文稿和临时录音。确认继续吗？')) {
        location.replace('http://127.0.0.1:' + info.managerPort + '/')
      }
    }
    $('outputs').before(manage)
  }
  for (const option of $('against').options) option.disabled = !models[option.value]?.ready
  if (!models[$('against').value]?.ready) {
    const available = Array.from($('against').options).find(item => !item.disabled)
    if (available) $('against').value = available.value
  }
  paired = info.paired
  tuning = info.tuning || {}
  library = info.voices
  seconds = info.seconds || {}
  const previousVoice = $('voice').value
  if (!style) {
    let preferred = ''
    try {preferred = localStorage.getItem('voiceStudio.model')} catch {}
    const onlyTuned = library.length === 1 && Object.hasOwn(tuning,library[0]) && models.sovits?.ready
    model = models[preferred]?.ready ? preferred : onlyTuned ? 'sovits' : info.defaultModel
    if (!models[model]?.ready) model = Object.keys(models).find(k=>models[k].ready) || info.defaultModel
    for (const [key,name] of Object.entries(info.languages)) $('language').add(new Option(name,key))
    profiles = info.styles
    listPresets(info.presets)
    if (onlyTuned) {
      let firstLook = true
      try {
        firstLook = !localStorage.getItem('voiceStudio.sovitsTour')
        localStorage.setItem('voiceStudio.sovitsTour','1')
      } catch {}
      if (firstLook) {
        // Show the new engine once after installing a personal profile.
        model = 'sovits'
        broadcast = false
      }
      if (!broadcast) selectVoice = library[0]
    }
    personalStyle = info.defaultStyle
    style = broadcast ? presetStyle : personalStyle
    for (const [key,[name]] of Object.entries(profiles)) {
      if (key === 'original') continue
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = name
      button.dataset.style = key
      button.onclick = () => selectStyle(key)
      $('styles').append(button)
    }
  }
  token = info.token
  $('status').textContent = window.voiceDesktop ? '本机运行' : '本机已连接'
  $('status').className = 'on'
  $('voice').replaceChildren(new Option('录音或导入新声音', ''))
  info.voices.forEach(v => $('voice').add(new Option(voiceLabel(v), v)))
  $('voice').hidden = info.voices.length === 0
  if (selectVoice && info.voices.includes(selectVoice)) $('voice').value = selectVoice
  if (previousVoice !== $('voice').value || $('sampleList').childElementCount !== library.filter(v=>v !== $('voice').value).length) {
    const overrides = previousVoice === $('voice').value ? $('savedPrompt').value : ''
    resetProfile()
    $('savedPrompt').value = overrides
    const modes = tuning[$('voice').value]?.variants
    if (modes && !Object.hasOwn(modes,$('variant').value)) $('variant').value = Object.keys(modes)[0]
  }
  sync()
}
function failed(err) {
  notice(err.message === 'Failed to fetch' ? '无法连接本机服务，请重新打开声音工作台。' : err.message, true)
}
function setClip(file) {
  if (file && broadcast) switchSource(false)
  if (file) { $('voice').value = ''; resetProfile() }
  resetComparison()
  if (sourceUrl) URL.revokeObjectURL(sourceUrl)
  if (clip) $('prompt').value = ''
  clip = file
  $('preview').hidden = !file
  $('help').hidden = !!file
  if (file) {
    sourceUrl = URL.createObjectURL(file)
    $('inputPlayer').src = sourceUrl
    $('filename').textContent = file.name || '刚才的录音'
  } else {
    $('inputPlayer').removeAttribute('src')
    $('remember').checked = false
  }
  $('recordLabel').textContent = file ? '重新录音' : '开始录音'
  notice()
  sync()
}
// Supplemental takes live in memory until accepted. Cancelling or a failed retake
// leaves both the saved speaker and the existing supplement unchanged.
let stagedRead = null
const room = $('readRoom')
function setAudioFile(player, file) {
  player.pause()
  const old = player.getAttribute('src')
  if (old) {
    player.removeAttribute('src')
    player.load()
    if (old.startsWith('blob:')) URL.revokeObjectURL(old)
  }
  player.hidden = !file
  if (file) player.src = URL.createObjectURL(file)
}
function readStatus(message, error = false) {
  $('readInfo').textContent = message
  $('readInfo').classList.toggle('error', error)
}
function resetReadButtons() {
  $('startRead').disabled = $('cancelRead').disabled = false
  $('startRead').classList.toggle('ready', !!stagedRead)
  $('readLabel').textContent = stagedRead ? '重新录音' : '开始录音'
  $('useRead').disabled = !stagedRead
  $('readBack').hidden = !stagedRead
}
function closeRead() {
  if (active) return
  setAudioFile($('readBack'), null)
  stagedRead = null
  room.close()
}
$('openRead').onclick = () => {
  if (active || locked || broadcast || !$('voice').value || room.open) return
  pauseAll()
  readStatus('只在点击「开始录音」后使用麦克风。跟读录音仅用于本次微调。')
  resetReadButtons()
  room.showModal()
  room.querySelector('.readSheet').scrollTop = 0
  $('startRead').focus({preventScroll:true})
}
$('cancelRead').onclick = closeRead
room.oncancel = e => {
  e.preventDefault()
  if (active) stopMic()
  else closeRead()
}
$('useRead').onclick = () => {
  if (active || !stagedRead) return
  setSupplement(stagedRead.file, stagedRead.label)
  closeRead()
  $('train').focus({preventScroll:true})
  $('train').scrollIntoView({block:'nearest'})
}
async function stageReading(file, duration) {
  // Use decoded duration for the native WAV and supported browser codecs.
  // MediaRecorder containers without a duration can use the monotonic timer.
  let decoded
  try {
    const audio = new OfflineAudioContext(1, 1, 16000)
    decoded = await audio.decodeAudioData(await file.arrayBuffer())
  } catch {}
  if (decoded) duration = decoded.duration
  if (!Number.isFinite(duration) || duration < 14.95 || duration > 90.05)
    throw Error(duration > 90.05 ? '录音超过 90 秒，请重新录制。' : '请至少录满 15 秒，再停止录音。')
  if (file.size > 30 * 1024 * 1024) throw Error('超过 30 MB，请缩短录音。')
  if (decoded) {
    const data = decoded.getChannelData(0)
    let peak = 0, energy = 0
    for (const value of data) {
      peak = Math.max(peak, Math.abs(value))
      energy += value * value
    }
    if (peak < .005 || Math.sqrt(energy/data.length) < .0008)
      throw Error('录音音量太低，请检查麦克风或靠近一些重录。')
  }
  const label = '跟读录音 · '+duration.toFixed(1)+' 秒'
  stagedRead = {file, label}
  setAudioFile($('readBack'), file)
  readStatus('已录 '+duration.toFixed(1)+' 秒。回听确认后点「使用这段录音」，再回到工作台微调。')
}

function disposeMic(c) {
  cancelAnimationFrame(c.frame)
  clearTimeout(c.limit)
  clearInterval(c.meterTimer)
  c.stream?.getTracks().forEach(track => track.stop())
  if (c.context) c.context.close().catch(()=>{})
}
async function finishMic(c, file, error) {
  if (capture !== c || c.finishing) return
  c.finishing = true
  c.button.disabled = true
  disposeMic(c)
  c.meter.hidden = true
  c.button.classList.remove('active')
  c.button.querySelector('use').setAttribute('href','#mic')
  if (!error && !file?.size) error = '没有录到声音，请重新录音。'
  if (c.long && !error) {
    c.label.textContent = '检查录音中'
    try { await stageReading(file, ((c.stopped || performance.now())-c.start)/1000) }
    catch (err) { error = err.message }
  }
  capture = null
  active = false
  c.button.disabled = false
  if (c.long) {
    resetReadButtons()
    if (error) readStatus(error + (stagedRead ? ' 上一段录音已保留。' : ''),true)
  } else {
    c.label.textContent = clip ? '重新录音' : '开始录音'
    if (error) notice(error,true)
    else setClip(file)
  }
  sync()
}
function stopMic() {
  const c = capture
  if (!c || !c.stop || c.stopped || c.finishing) return
  c.stopped = performance.now()
  c.button.disabled = true
  c.label.textContent = '结束录音中'
  clearInterval(c.meterTimer)
  clearTimeout(c.limit)
  cancelAnimationFrame(c.frame)
  try { c.stop() } catch { finishMic(c,null,'录音中断，请重新录制。') }
}
function micReady(c, stop) {
  c.stop = stop
  c.start = performance.now()
  c.button.disabled = false
  c.button.classList.add('active')
  c.button.querySelector('use').setAttribute('href','#stopMark')
  c.label.textContent = '停止录音'
  c.meter.hidden = false
  c.timer.textContent = '0.0 / '+c.max+' s'
  if (c.long) readStatus('正在录音，至少录满 15 秒。读完即可停止，最长 90 秒。')
  c.limit = setTimeout(() => { if (capture === c) stopMic() }, c.max*1000-(window.voiceDesktop?0:150))
}
function micTick(c) {
  const elapsed = (performance.now()-c.start)/1000
  c.timer.textContent = Math.min(elapsed,c.max).toFixed(1)+' / '+c.max+' s'
  if (c.long && elapsed>=15 && !c.enough) {
    c.enough = true
    readStatus('已满 15 秒。读完后点「停止录音」即可回听，90 秒自动停止。')
  }
}
async function startWebMic(c) {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
    throw Error('此浏览器无法录音。请用 Edge、Chrome 或 Safari 打开本机地址，或直接导入音频。')
  c.stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:false,autoGainControl:false}})
  if (capture !== c) return disposeMic(c)
  const type = ['audio/webm;codecs=opus','audio/mp4','audio/webm'].find(t=>MediaRecorder.isTypeSupported(t))
  const recorder = new MediaRecorder(c.stream, type ? {mimeType:type} : {})
  const chunks = []
  recorder.ondataavailable = e => {if (e.data.size) chunks.push(e.data)}
  recorder.onstop = () => finishMic(c, new Blob(chunks, {type:recorder.mimeType}))
  recorder.onerror = () => finishMic(c,null,'录音中断，请重试。')
  c.context = new AudioContext()
  const analyser = c.context.createAnalyser()
  c.context.createMediaStreamSource(c.stream).connect(analyser)
  analyser.fftSize = 1024
  const samples = new Uint8Array(analyser.fftSize)
  await c.context.resume()
  if (capture !== c) return disposeMic(c)
  recorder.start()
  micReady(c, () => recorder.stop())
  const g = c.canvas.getContext('2d')
  const draw = () => {
    if (capture !== c || c.stopped || c.finishing) return
    micTick(c)
    analyser.getByteTimeDomainData(samples)
    g.clearRect(0,0,600,44)
    g.lineWidth = 3
    g.strokeStyle = '#c94330'
    g.beginPath()
    samples.forEach((s,i)=>g.lineTo(600*i/samples.length,22+(s-128)*0.8))
    g.stroke()
    c.frame = requestAnimationFrame(draw)
  }
  draw()
}
async function toggleMic(long) {
  if (locked || long !== room.open) return
  if (active) {
    if (capture?.long === long) stopMic()
    return
  }
  if (long && (!$('voice').value || broadcast || model !== 'sovits')) return
  pauseAll()
  notice()
  const c = {
    long, button:$(long?'startRead':'record'), label:$(long?'readLabel':'recordLabel'),
    max:long ? 90 : model === 'sovits' ? 10 : 15, meter:$(long?'readMeter':'meter'),
    canvas:$(long?'readLine':'line'), timer:$(long?'readTime':'timer')
  }
  capture = c
  active = true
  c.button.disabled = true
  c.label.textContent = '等待麦克风'
  if (long) {
    $('cancelRead').disabled = $('useRead').disabled = true
    $('readBack').hidden = true
    room.querySelector('.readSheet').scrollTop = 0
    readStatus('正在等待麦克风权限。')
  }
  sync()
  try {
    if (window.voiceDesktop) await startDesktopMic(c)
    else await startWebMic(c)
  } catch (err) {
    const message = window.voiceDesktop ? err.message : err.name==='NotAllowedError' ?
      '未获得麦克风权限。请在浏览器的网站设置中允许麦克风，或直接导入音频。' :
      '无法开始录音，请检查麦克风，或导入现有录音。'
    finishMic(c, null, message)
  }
}
$('record').onclick = () => toggleMic(false)
$('startRead').onclick = () => toggleMic(true)
window.addEventListener('pagehide', () => {
  const c = capture
  if (!c) return
  capture = null
  active = false
  disposeMic(c)
  if (window.voiceDesktop && !c.stopped) voiceDesktop('stop').catch(()=>{})
})
$('import').onclick = () => $('file').click()
$('file').onchange = () => {
  const file = $('file').files[0]
  $('file').value = ''
  if (!file) return
  if (file.size > 30*1024*1024) return notice('请先裁剪音频，选择小于 30 MB 的文件。',true)
  setClip(file)
}
$('discard').onclick = () => setClip(null)
$('voice').onchange = () => {
  pauseAll()
  resetProfile()
  const modes = tuning[$('voice').value]?.variants
  if (modes && !Object.hasOwn(modes,$('variant').value)) $('variant').value = Object.keys(modes)[0]
  notice()
  changeTake()
}
$('text').oninput = $('prompt').oninput = $('control').oninput = changeTake
$('clear').onclick = () => { $('text').value = ''; changeTake(); $('text').focus() }
$('example').onclick = () => {
  if ($('text').value.trim() && !confirm('用示例替换当前文稿？')) return
  $('text').value = '你有没有遇到过这种情况？一开口，就觉得自己像在念稿。后来我试了一个小办法，效果还真挺惊喜的！'
  changeTake()
}
$('copy').onclick = () => { $('prompt').value = $('sample').textContent; changeTake() }
$('outputs').onclick = () => api('outputs',{}).catch(failed)
$('packs').onclick = () => api('voices',{}).catch(failed)
function encode(blob) {
  return new Promise((resolve,reject)=>{
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(Error('无法读取录音文件。'))
    reader.readAsDataURL(blob)
  })
}
async function monitor() {
  clearTimeout(job)
  try {
    const info = await api('status')
    locked = info.phase === 'busy'
    $('trainingProgress').hidden = !locked || info.task !== 'train'
    if (locked) {
      const training = info.task === 'train'
      $('makeLabel').textContent = training ? '本机微调中…' : info.message + '…'
      if (training) {
        $('trainingProgress').textContent = info.message
        notice('微调在本机进行，完成前请保持工作台打开。')
      }
      job = setTimeout(monitor,650)
    } else if (info.phase === 'tuned') {
      currentProfile = ''
      setSupplement(null)
      $('extraSamples').open = false
      for (const item of $('sampleList').querySelectorAll('input')) item.checked = false
      updateDuration()
      await connect(info.voice)
      const modes = info.profile.variants
      $('variant').value = Object.keys(modes).find(v=>modes[v]) || Object.keys(modes)[0]
      notice('微调已完成，原录音已保留。输入一段新文稿，点「微调对比」试听原版和微调版。')
    } else if (info.phase === 'error') {
      notice(info.message, true)
    } else if (info.phase === 'done') {
      if ($('download').download !== info.file) {
        const audio = window.voiceDesktop ? await desktopAudio(info.file) : await fetch('/audio/' + info.file)
        if (!audio.ok) throw Error('成品已被移动，请打开成品文件夹查看。')
        if (resultUrl) URL.revokeObjectURL(resultUrl)
        resultUrl = URL.createObjectURL(await audio.blob())
        $('download').href = $('outputPlayer').src = resultUrl
        $('download').download = info.file
        $('details').textContent = [presets[info.preset]?.label, models[info.model]?.label, info.label, info.duration+' 秒', info.rate/1000+' kHz'].filter(Boolean).join(' · ')
        $('result').hidden = false
        $('result').scrollIntoView({behavior:'smooth',block:'nearest'})
      }
      if (info.check?.length) notice('请复听第 '+info.check.slice(0,8).join('、')+' 段。自动识别结果与文稿有差异。')
      else if (info.retries) notice('已复核读音，并对 '+info.retries+' 段文稿生成备选录音后择优保存。')
      else notice()
      if (!broadcast && info.voice) {
        if ($('remember').checked && !$('voice').value) setClip(null)
        await connect(info.voice)
      }
    }
  } catch(err) {
    locked = false
    failed(err)
  } finally {sync()}
}
async function payload() {
  const voice = broadcast ? '' : $('voice').value
  return {
    preset:broadcast ? preset : '', voice, audio:broadcast || voice ? '' : await encode(clip),
    prompt:broadcast ? '' : voice ? $('savedPrompt').value.trim() : $('prompt').value.trim(),
    variant:$('variant').value, reading:$('reading').value, review:$('review').checked, against:$('against').value,
    tuned:model === 'sovits' && !!voice && !$('useProfile').hidden && $('tuned').checked,
    text:$('text').value.trim(), control:style === 'original' ? '' : $('control').value.trim(),
    style, level, seed:lastSeed, remember:!broadcast && !voice && !comparing && $('remember').checked,
    model, language:$('language').value, speakerOnly:$('referenceMode').value === 'speaker'
  }
}
$('compare').onclick = () => previewBoth('style')
$('compareModels').onclick = () => previewBoth('models')
async function previewBoth(kind) {
  const cross = kind === 'models'
  const tune = kind === 'tuning'
  const button = $(cross ? 'compareModels' : tune ? 'compareTuning' : 'compare')
  if (button.disabled) return
  comparing = locked = true
  pauseAll()
  resetComparison()
  sync()
  notice()
  button.textContent = '试听中…'
  try {
    const preview = await api('preview', {...await payload(), comparison:kind})
    for (const [id, data] of [['dry',preview.original], ['styled',preview.styled]]) {
      const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0))
      $(id).src = URL.createObjectURL(new Blob([bytes], {type:'audio/wav'}))
    }
    lastSeed = preview.seed
    comparisonKind = kind
    if (cross) useButtons.forEach((b,i)=>{ b.dataset.use = preview.pair[i] })
    $('compareTitle').textContent = (cross ? '模型对比' : tune ? '微调对比' : '语气对比') + (broadcast ? ' · ' + presets[preset].label : '')
    $('firstLabel').textContent = preview.firstLabel
    $('takeLabel').textContent = (cross || tune) ? preview.label : preview.label + ' · ' + document.querySelector('[data-level][aria-pressed=true]').textContent
    $('excerpt').textContent = preview.text
    $('comparison').hidden = false
    $('comparison').scrollIntoView({behavior:'smooth',block:'nearest'})
  } catch(err) {
    failed(err)
  } finally {
    comparing = locked = false
    sync()
  }
}
$('form').onsubmit = async e => {
  e.preventDefault()
  if ($('make').disabled || room.open) return
  locked = true
  sync()
  pauseAll()
  $('makeLabel').textContent = broadcast ? '正在准备音色…' : '正在准备录音…'
  $('result').hidden = true
  notice()
  try {
    await api('generate', await payload())
    await monitor()
  } catch(err) {
    locked = false
    sync()
    failed(err)
  }
}
if (window.voiceDesktop) setupDesktop()
connect().then(monitor).catch(failed)
