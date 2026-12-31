# 安装、构建与维护

[返回使用指南](../README.md)　·　[English](setup.en.md)　·　[模型与依赖来源](../sovits/NOTICE.md)

已装好完整 Mac 客户端的用户可以直接配音。Windows 用户请先完成下面的模型准备。开发者可从源码构建两个平台的客户端。本文中的命令默认在仓库根目录执行。

## Windows 10 / 11 x64

### 安装客户端

1. 通过[发布页](https://github.com/zjian6666/voice-studio/releases/tag/v1.3.0-beta.1)下载 `VoiceStudio-1.3.0-beta.1-windows-x64.zip` 和同页的 `SHA256SUMS.txt`。GitHub 自动生成的 Source code 压缩包供开发者使用。
2. 在下载目录打开 PowerShell，执行以下命令，将结果与清单中同名 ZIP 对应的一行对照。校验失败请停止，并重新从发布页获取。测试版没有 Authenticode 签名。请保留系统安全设置。

```powershell
Get-FileHash .\VoiceStudio-1.3.0-beta.1-windows-x64.zip -Algorithm SHA256
```

3. 解压到本地文件夹。以普通用户打开 `VoiceStudio.exe`，窗口使用已安装的 Microsoft Edge 或 Google Chrome。建议使用已更新的 Windows 10 22H2 或 Windows 11 x64。ARM64 和 32 位 Windows 未验证。
4. 在 **本机模型** 勾选需要的引擎。语气控制选 VoxCPM 2，多语言选 Qwen3-TTS，识别和个人微调选 GPT-SoVITS。一次可以只装一个。点 **安装所选模型** 并确认联网，保持窗口打开。安装器会校验 uv，创建专用 Python 3.12 环境，安装锁定的依赖，再校验模型。无需预先安装 Python 或 Go。
5. 如果从 Hugging Face 下载较慢，可勾选 **使用模型镜像** 后重试。镜像使用 ModelScope 和 hf-mirror，校验清单相同。部分依赖仍需访问 GitHub、PyPI 或 ModelScope。大文件下载中断后再次安装，已通过校验的文件会跳过。服务器支持续传时会沿用未完成的部分。
6. 看到 **已就绪** 后可断网，点 **进入工作台**。选 **青年女声 → 试用示例 → 生成语音** 进行一次验证。首次加载需要时间，纯 CPU 合成可能比实际录音时长慢很多。建议先用短句。
7. 若要增加模型，先保存录音、文稿和成品，再点右上角 **模型管理**。勾选某个已安装模型，点 **离线校验** 可检查运行环境和完整文件哈希。安装器只有在主动选择安装时才下载文件。

**存储建议**　VoxCPM 2 约 5 GB，Qwen3-TTS 约 4.5 GB，GPT-SoVITS 约 3 GB。另需 Python、PyTorch、下载缓存及临时工作空间，全部安装建议系统盘预留至少 30 GB。默认依赖以 CPU 兼容性为主，无需 NVIDIA 显卡。大模型和微调需要额外可用内存，建议关闭其他占用大量内存的程序后再试。

### 资料、备份与卸载

在资源管理器地址栏输入 `%LOCALAPPDATA%\VoiceStudio`。`音色` 存放录音、原话和个人微调，`成品` 存放 WAV。`app` 内为可重新准备的程序、模型和环境。升级时可直接更换下载的 EXE，保留原来的资料目录。如果新版提示模型未就绪，先做一次离线校验。

退出客户端后再复制资料。保留 `音色` 下面每个子目录及其 `.sovits` 文件夹，移走或替换 `ref.wav` 会导致对应的个人微调失效。卸载时先备份 `音色` 与 `成品`，再按需移走 EXE 和 `app`。仅移走 EXE 不会自动清除本机资料或释放模型占用的空间。

## macOS · Apple 芯片

### 已有客户端

完整的 `声音工作台.app` 内含运行环境、模型和词典。默认资料位置为 `~/Library/Application Support/声音工作台`。在 **文件 → 选择资料文件夹** 可切换到已有根目录。切换前先保存当前内容。可把整个 `音色` 文件夹与 `成品` 一起备份，Finder 中按 ⌘⇧. 显示隐藏的微调目录。

| 快捷键 | 功能 |
| --- | --- |
| ⌘O | 导入音频 |
| ⌘↩ | 生成语音 |
| ⌘S | 另存 WAV |
| ⌘J / ⌘K | 打开成品 / 音色文件夹 |
| ⌘Q | 退出程序 |

### 从源码准备

当前锁定的 MLX Metal 运行环境和应用构建目标为 macOS 27+、arm64。使用本地 APFS 磁盘，安装 Xcode 命令行工具。全新下载还需要 [uv](https://docs.astral.sh/uv/getting-started/installation/)。构建完整应用会额外占用空间，准备前请检查可用磁盘空间。

```zsh
git clone https://github.com/zjian6666/voice-studio.git
cd voice-studio
```

**方式一，已有可信的完整应用，可离线还原。** 把下面的路径换成自己的应用位置。脚本校验本机签名完整性，复制两个运行环境，并只导入校验清单指定的模型与依赖文件。不会读取音色库。本机临时签名不能证明发布者身份，只选择自己信任的构建。

```zsh
zsh mac/setup.command --from-app "$HOME/Applications/声音工作台.app"
```

**方式二，首次联网准备。** 使用干净的源码目录。选择下面一条执行。两者都将运行环境放入 `.runtime`，并校验 20 个 MLX 文件与 101 个 GPT-SoVITS 相关文件。

```zsh
zsh mac/setup.command --download
# 或通过公开的模型镜像
zsh mac/setup.command --download --mirror
```

**运行网页工作台**　执行 `zsh 启动声音克隆.command`，或直接指定端口。默认仅在 `http://127.0.0.1:8808/` 提供页面，使用时保持终端打开，按 Control+C 停止。请勿做公网映射。

```zsh
.runtime/venv/bin/python -B app/server.py --port 8808 --open
```

**打包本机客户端**　下面的构建命令会在 `.build/macos/release-…` 生成独立应用，输出最后一行为路径。先在新目录验证，确认后再自行移动。构建使用本机临时签名，未经过 Apple 公证。

```zsh
.runtime/venv/bin/python -B tools/assets.py --platform mac --check
.runtime/venv/bin/python -B mac/build.py
```

将 `APP` 设置为实际输出。测试使用随仓库提供的合成播音员和临时资料库，不需要个人录音。

```zsh
APP="/实际构建路径/声音工作台.app"
.runtime/venv/bin/python -B mac/check_install.py "$APP"
.runtime/venv/bin/python -B mac/check_reading.py "$APP"
# 可选，运行全部 8 位播音员 × 4 种配置，耗时较长
.runtime/venv/bin/python -B mac/check_presets.py
```

## 命令行生成

以下示例使用已准备好的 Mac 源码环境和合成样本。Windows 已装好相应模型时，在 `%LOCALAPPDATA%\VoiceStudio\app` 使用 `.runtime\venv\Scripts\python.exe` 替换解释器路径，并按 PowerShell 语法换行。`--out` 会写入给定位置，重复执行请使用新文件名。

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

- 可用 `--voice "已保存的音色目录名"` 替代 `--ref`。`--prompt-text` 提供参考原话。`--mode ultimate` 需要准确原话，`--mode control` 会忽略原话。GPT-SoVITS 缺原话时仍会尝试本机识别。
- VoxCPM 可用 `--style chat|video|warm|explain|original`、`--level light|natural|strong`。`original` 不与补充语气一起使用。Qwen 与 GPT-SoVITS 不接收表演指令。
- Qwen 使用 `--language`。GPT-SoVITS 支持 `--version v5|v2` 与 `--reading natural|bright|warm|clear`。完整列表见 `"$PY" "$TTS" --help`。

## 从源码构建 Windows EXE

构建主机需要 Python 3.12、Go 和 [rsrc](https://github.com/akavel/rsrc)。请确保 Go 的 bin 目录在 PATH 中。可用 Windows 或 Mac 交叉构建，运行 EXE 需要 Windows x64。

```powershell
git clone https://github.com/zjian6666/voice-studio.git
cd voice-studio
go install github.com/akavel/rsrc@v0.10.2
$env:Path = "$(go env GOPATH)\bin;$env:Path"
python -B -m unittest discover -s tests -v
python -B windows/build.py
```

产物位于 `.build/windows`。构建脚本只嵌入指定程序文件、模型清单和校验过的 8 个合成样本。`windows/launcher` 是 Go 启动器，`app` 是共用界面和本机服务，`voice-clone-tts/scripts` 是模型适配器，`sovits` 是单独的语音与微调进程。Windows 的模型清单与 Mac 的 MLX 清单不可互换。

维护者可从 GitHub Actions 手动运行 **Windows desktop verification**。默认只构建并检查 EXE。启用模型选项会在独立 Windows 环境下载公开模型，并用内置样本执行合成。工作流只有仓库读取权限，不会发布或修改版本。

## 排错

| 现象 | 优先检查 |
| --- | --- |
| Windows 窗口未出现 | 检查 Edge 或 Chrome 是否已安装，确认程序没有在其他窗口打开。解压后从普通本地路径启动。 |
| Windows 报 DLL 加载失败 | 查看安装日志最后的错误，检查 [Microsoft Visual C++ x64 运行库](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist) 和系统更新，随后重试离线校验。 |
| 下载中断或校验不通过 | 检查系统盘与网络，再次安装同一模型。出现已有文件哈希不匹配时，把提示的单个模型文件移至备份目录后重试。切勿跳过校验。 |
| 录音无声或麦克风不可用 | 检查系统麦克风权限、浏览器站点权限和输入设备。也可先导入一段 WAV。 |
| 运行慢、引擎退出 | 缩短文稿，先关闭复核，减少同时占用内存的程序。首次加载和切换模型会重新读取权重。 |
| 微调未保留或选项不可用 | 确认主音色已保存，补充同一人不同内容，检查原话，分别查看 V5 和 V2 的评估结果。 |
| 旧音色消失 | 检查使用的是客户端还是源码版，再核对资料根目录和每个音色下的 `ref.wav`。恢复备份时不要覆盖另一份同名资料。 |

要迁移已下载的模型，可在相同平台、相同版本的源码环境中运行 `tools/assets.py --from-dir <已准备的项目根目录>`，只导入清单文件。默认运行 `tools/assets.py --check` 只校验。Python 环境需要单独准备。
