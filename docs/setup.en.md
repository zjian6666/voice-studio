# Installation, builds and maintenance

[User guide](../README.en.md)　·　[简体中文](setup.zh-CN.md)　·　[Model and dependency sources](../sovits/NOTICE.md)

If you have a complete Mac app, you can start narrating immediately. Windows users should prepare at least one model first. The build sections are for developers. Run commands from the repository root unless specified otherwise.

## Windows 10 / 11 x64

### Install the client

1. Get `VoiceStudio-1.3.0-beta.1-windows-x64.zip` and `SHA256SUMS.txt` from the [release page](https://github.com/zjian6666/voice-studio/releases/tag/v1.3.0-beta.1). GitHub’s automatically generated Source code archives are for developers.
2. In PowerShell, switch to the download folder and run the following command. Compare the result with the line for the ZIP in the checksum file. Stop if the hash differs and download again from the release page. This beta has no Authenticode signature. Keep Windows security protections enabled.

```powershell
Get-FileHash .\VoiceStudio-1.3.0-beta.1-windows-x64.zip -Algorithm SHA256
```

3. Extract the ZIP and run `VoiceStudio.exe` as a regular user. The app window uses an installed copy of Microsoft Edge or Google Chrome. An updated Windows 10 22H2 or Windows 11 x64 system is recommended. ARM64 and 32-bit Windows have not been verified.
4. In **Local models**, select one or more engines. Choose VoxCPM 2 for expression, Qwen3-TTS for multilingual narration or GPT-SoVITS for local transcripts and personal fine-tuning. Click **Install selected**, confirm the download and keep the window open. The manager verifies uv, creates private Python 3.12 environments, installs pinned dependencies and verifies the assets. You do not need to install Python or Go first.
5. If Hugging Face downloads are slow, select **Use model mirrors** and retry. The mirror option uses ModelScope and hf-mirror with the same checksums. Some components still require GitHub, PyPI or ModelScope. Retry the same installation after a dropped connection. Verified files are skipped. Partial downloads resume when the server supports it.
6. When at least one model is **Ready**, you can disconnect. Click **Open studio**. Select **青年女声** (Young female), **试用示例** (Sample text) and **生成语音** (Generate). The first load can take time. CPU rendering can be much slower than playback, so start with a short line.
7. To add more engines, save any recordings, scripts and outputs before choosing **模型管理** (Model manager) in the top bar. Select an installed engine and click **Verify offline** to check the runtime and complete file hashes. Only the install action requests downloads.

**Storage and performance.** Model assets take about 5 GB for VoxCPM 2, 4.5 GB for Qwen3-TTS and 3 GB for GPT-SoVITS. Allow at least 30 GB on the system drive for a full setup including Python, PyTorch, caches and temporary files. The default packages target CPU compatibility and do not require an NVIDIA GPU. Free up memory before running large models or tuning.

### Data, backups and uninstallation

Paste `%LOCALAPPDATA%\VoiceStudio` into File Explorer. `音色` contains recordings, transcripts and voice-specific adapters. `成品` contains exported WAVs. `app` holds the program, runtimes and model assets. For updates, replace the downloaded EXE and keep the library. If a newer build marks existing models as unavailable, try **Verify offline** first.

Quit before copying the library. Keep each voice folder intact, including its `.sovits` subfolder. Replacing or moving `ref.wav` separately invalidates the associated adapter. To uninstall, back up `音色` and `成品` first, then remove the EXE and `app` as needed. Removing the EXE alone leaves your data and model downloads on disk.

## macOS on Apple silicon

### Existing app

A complete `声音工作台.app` includes its own runtimes, models and dictionaries. Its default library is `~/Library/Application Support/声音工作台`. Choose **文件 → 选择资料文件夹** to point to another library. Save your work before switching. Back up all of `音色` and `成品`. In Finder, press ⌘⇧. to show hidden adapter folders.

| Shortcut | Action |
| --- | --- |
| ⌘O | Import audio |
| ⌘↩ | Generate |
| ⌘S | Save WAV as |
| ⌘J / ⌘K | Open outputs / voice library |
| ⌘Q | Quit |

### Prepare a checkout

The locked MLX Metal runtime and app target macOS 27+ on arm64. Use a local APFS volume and install the Xcode command line tools. A fresh online setup also requires [uv](https://docs.astral.sh/uv/getting-started/installation/). Check free space before building a self-contained app because the build cache and app occupy additional storage.

```zsh
git clone https://github.com/zjian6666/voice-studio.git
cd voice-studio
```

**Option A — offline import from your own complete Mac app.** Adjust the path. The script verifies signature integrity, copies two runtimes and imports only the asset inventory. It does not read the voice library. An ad hoc signature cannot establish publisher identity. Use only a build you trust.

```zsh
zsh mac/setup.command --from-app "$HOME/Applications/声音工作台.app"
```

**Option B — fresh online setup.** Use a clean checkout and run one of these commands. Both install the runtimes under `.runtime` and verify 20 MLX files and 101 GPT-SoVITS-related files.

```zsh
zsh mac/setup.command --download
# Alternatively, use the public model mirrors
zsh mac/setup.command --download --mirror
```

**Run the browser studio.** Execute `zsh 启动声音克隆.command` or choose a port explicitly. By default the server listens only at `http://127.0.0.1:8808/`. Keep the terminal open while working. Press Control+C to stop it. Do not expose the port publicly.

```zsh
.runtime/venv/bin/python -B app/server.py --port 8808 --open
```

**Build a local app.** The second command creates a standalone app under `.build/macos/release-…`. Its final line prints the actual path. Verify the new build before moving it. This build uses ad hoc signing and is not notarized by Apple.

```zsh
.runtime/venv/bin/python -B tools/assets.py --platform mac --check
.runtime/venv/bin/python -B mac/build.py
```

Set `APP` to that path. These tests use the included synthetic voices and temporary libraries. No personal recordings are needed.

```zsh
APP="/actual/build/path/声音工作台.app"
.runtime/venv/bin/python -B mac/check_install.py "$APP"
.runtime/venv/bin/python -B mac/check_reading.py "$APP"
# Optional, slower coverage of 8 presenters across 4 model settings
.runtime/venv/bin/python -B mac/check_presets.py
```

## Command-line rendering

These commands use a prepared Mac checkout and an included synthetic voice. On Windows, run the equivalent commands from `%LOCALAPPDATA%\VoiceStudio\app` with `.runtime\venv\Scripts\python.exe` and PowerShell syntax after installing the required engines. `--out` writes directly to the named path. Use fresh filenames to preserve previous takes.

```zsh
PY=.runtime/venv/bin/python
TTS=voice-clone-tts/scripts/voxcpm_say.py
REF=app/presets/young_f.wav

"$PY" "$TTS" --model voxcpm --ref "$REF" \
  --style warm --level natural --control "问句轻轻上扬" \
  --text "你还记得那次日出吗？" --out 成品/story.wav

"$PY" "$TTS" --model qwen3 --ref "$REF" --language english \
  --mode control --text "The sky is turning pink." --out 成品/english.wav

"$PY" "$TTS" --model sovits --ref "$REF" --version v5 --reading clear \
  --text "第一步，先把声音录清楚。" --out 成品/guide.wav
```

- Use `--voice "saved voice folder name"` instead of `--ref` for a saved voice. Provide a reference transcript with `--prompt-text`. `--mode ultimate` requires a transcript. `--mode control` ignores it. GPT-SoVITS can transcribe missing words locally.
- VoxCPM accepts `--style chat|video|warm|explain|original` and `--level light|natural|strong`. Use `original` without an extra direction. Qwen and GPT-SoVITS do not take VoxCPM performance instructions.
- Use `--language` for Qwen. GPT-SoVITS accepts `--version v5|v2` and `--reading natural|bright|warm|clear`. See `"$PY" "$TTS" --help` for all options.

## Build the Windows executable

The build host needs Python 3.12, Go and [rsrc](https://github.com/akavel/rsrc). Put Go’s bin folder on PATH. You can build on Windows or cross-compile on macOS. Running the resulting EXE requires Windows x64.

```powershell
git clone https://github.com/zjian6666/voice-studio.git
cd voice-studio
go install github.com/akavel/rsrc@v0.10.2
$env:Path = "$(go env GOPATH)\bin;$env:Path"
python -B -m unittest discover -s tests -v
python -B windows/build.py
```

Output goes to `.build/windows`. The builder embeds an explicit list of program files, model manifests and eight verified synthetic samples. `windows/launcher` contains the Go manager. `app` contains the shared UI and local service. `voice-clone-tts/scripts` contains the model adapters. `sovits` runs speech and tuning in a separate process. The Windows PyTorch and Mac MLX weight inventories are platform-specific.

Maintainers can manually run **Windows desktop verification** in GitHub Actions. By default it builds and checks the EXE. Enabling model tests downloads public assets on separate Windows runners and synthesizes an included sample. The workflow has read-only repository access and cannot publish or change releases.

## Troubleshooting

| Symptom | First checks |
| --- | --- |
| No Windows app window | Check Edge or Chrome and look for an existing Voice Studio window. Extract the archive first and use a local folder. |
| Windows DLL import failure | Check the last error in the manager, Windows updates and the [Microsoft Visual C++ x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). Retry offline verification. |
| Interrupted download or hash mismatch | Check system disk space and connectivity, then install the same model again. Move only the identified mismatched file to a backup folder and retry. Keep verification enabled. |
| No microphone or silent recording | Check OS permission, browser site permission and input device. You can import a WAV while troubleshooting. |
| Slow generation or engine exit | Shorten the script, disable speech review for a draft and close memory-intensive apps. Changing models reloads weights. |
| Tuning unavailable or not selected | Save the main reference, add different material from the same speaker and check the transcript. Inspect V5 and V2 separately. |
| Missing library | Check whether you launched the desktop or source version, then inspect the library root and each `ref.wav`. Avoid overwriting a different voice with the same name when restoring backups. |

To import already downloaded assets into a matching checkout on the same platform, run `tools/assets.py --from-dir <prepared-project-root>` with Python 3.12. Only files in the manifests are imported. `tools/assets.py --check` verifies without downloading. Prepare Python environments separately.
