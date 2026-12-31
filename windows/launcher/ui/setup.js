'use strict'
const $ = id => document.getElementById(id)
const items = Array.from(document.querySelectorAll('#engines > label input'))
const english = {
  title: 'Voice Studio', models: 'Local models', help: 'Install only what you need. Ready models run offline.',
  start: 'Open studio', vox: 'Direct conversational, warm, promotional or explanatory delivery',
  qwen: 'Multilingual speech and voice-only cloning', gsv: 'Mandarin, local transcripts, fine-tuning and speech review',
  mirror: 'Use model mirrors', check: 'Verify offline', install: 'Install selected', first: 'Before you start',
  tip: 'Try GPT-SoVITS first. Sizes estimate model files only. Allow at least 30 GB for the full set, Python, dependencies and caches.',
  privacy: 'Only Install selected requests public downloads. Voice recordings, transcripts, scripts and tuning data stay on this computer. Mirrors use ModelScope and hf-mirror. Some files still come from GitHub.',
  directory: 'Library', ready: 'Ready', missing: 'Not ready', lost: 'Connection lost. Reopen Voice Studio.',
  working: 'Please keep the window open during setup.', select: 'Select a model to install or verify.',
  confirm: 'Download the selected public models, Python and dependencies now? You can use the studio offline after setup.',
  retry: 'Check disk space, your connection and the Visual C++ x64 runtime. Details are in the Windows guide.'
}
const chinese = {
  ready:'已就绪', missing:'未就绪', lost:'连接中断，请重新打开声音工作台。', working:'准备过程中请保持窗口打开。',
  select:'勾选需要安装或校验的模型。', confirm:'现在联网下载所选公共模型、Python 和依赖吗？准备好后可断网使用。',
  retry:'请检查磁盘空间、网络和 Visual C++ x64 运行库，详见 Windows 使用说明。'
}
const labels = Array.from(document.querySelectorAll('[data-i]'))
for (const e of labels) chinese[e.dataset.i] = e.textContent
let lang = navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en'
let state = null, initial = true, action = '', dispatching = false, reading = false
function str(key) { return (lang === 'en' ? english : chinese)[key] }
function applyLanguage() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en'
  $('language').textContent = lang === 'zh' ? 'English' : '中文'
  for (const e of labels) e.textContent = str(e.dataset.i)
  paint()
}
function selected() { return items.filter(e => e.checked).map(e => e.value) }
function paint() {
  const busy = !state || state.busy || dispatching
  const anyReady = items.some(e => state?.models[e.value])
  for (const box of items) {
    box.disabled = busy
    const ready = !!state?.models[box.value]
    $(box.value).textContent = state ? str(ready ? 'ready' : 'missing') : '…'
    $(box.value).classList.toggle('ready', ready)
  }
  $('install').disabled = $('check').disabled = busy || !selected().length
  $('mirror').disabled = busy
  $('start').disabled = busy || !anyReady
  $('spinner').hidden = !state || !busy
  $('version').textContent = state ? 'v' + state.version : ''
  $('activity').classList.toggle('error', !!state?.error)
  if (state) {
    $('message').textContent = state.error ? state.error + '\n' + str('retry') :
      state.message || (busy ? str('working') : anyReady ? '' : str('select'))
  }
}
async function refresh() {
  if (reading || dispatching) return
  reading = true
  try {
    const response = await fetch('/status', {cache:'no-store'})
    if (!response.ok) throw Error()
    const next = await response.json()
    if (dispatching) return
    state = next
    if (initial && items.some(e => state.models[e.value])) {
      for (const box of items) box.checked = state.models[box.value]
    }
    initial = false
    if (action === 'start' && !state.busy && state.url && !state.error) {
      action = ''
      location.replace(state.url)
      return
    }
    if (!state.busy) action = ''
    paint()
  } catch {
    state = null
    action = ''
    paint()
    $('message').textContent = str('lost')
  } finally { reading = false }
}
async function request(kind) {
  if (!state || state.busy || dispatching) return
  if (kind === 'install' && !confirm(str('confirm'))) return
  dispatching = true
  action = kind
  paint()
  try {
    const res = await fetch('/action', {
      method: 'POST', headers: {'Content-Type':'application/json', 'X-Studio-Token':state.token},
      body: JSON.stringify({action:kind, models:selected(), mirror:$('mirror').checked})
    })
    if (!res.ok) throw Error(await res.text())
  } catch (e) {
    action = ''
    $('message').textContent = e.message
  } finally {
    dispatching = false
    await refresh()
  }
}
for (const kind of ['install','check','start']) $(kind).onclick = () => request(kind)
for (const box of items) box.onchange = paint
$('language').onclick = () => { lang = lang === 'zh' ? 'en' : 'zh'; applyLanguage() }
window.addEventListener('beforeunload', e => {
  if (action === 'install' && state?.busy) { e.preventDefault(); e.returnValue = '' }
})
applyLanguage()
refresh()
setInterval(refresh, 1200)
