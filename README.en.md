# Voice Studio · 声音工作台

[简体中文](README.md)　|　**English**　·　[Windows x64 beta](https://github.com/zjian6666/voice-studio/releases/tag/v1.3.0-beta.1)　·　[Setup and builds](docs/setup.en.md)　·　[Model sources](sovits/NOTICE.md)

Produce voice-overs for videos, explainers and stories on your own computer. Start with one of eight synthetic presenters or record your own voice. Compare models, delivery styles and personal fine-tunes before exporting a WAV file.

**Once the models are ready, you can work offline.** Recording, transcription, cloning, fine-tuning, previews and rendering run locally without a speech API key. Initial downloads of public dependencies and models require internet access. Neither the repository nor the Windows ZIP contains pretrained weights, private recordings, personal fine-tunes or finished narrations.

![Voice Studio with eight synthetic presenters on the left and script and delivery controls on the right](docs/images/studio.png)

## Make your first narration

| Starting point | What to do |
| --- | --- |
| Windows 10 / 11 x64 | Download `VoiceStudio-1.3.0-beta.1-windows-x64.zip` from the [release page](https://github.com/zjian6666/voice-studio/releases/tag/v1.3.0-beta.1). Extract it, run `VoiceStudio.exe`, select a model and click **Install selected**. When at least one model is **Ready**, click **Open studio**. |
| Existing Mac app | Open **声音工作台.app**. The complete local build includes all three engines. To reuse an older library, choose **文件 → 选择资料文件夹** (File → Choose library) and select the folder containing `音色` and `成品`. |
| Source checkout | Follow the [setup guide](docs/setup.en.md) to prepare the runtimes and weights. The Mac build targets Apple silicon and macOS 27+. The Windows client uses PyTorch. |

The Windows model manager has an English switch. The studio itself uses Simplified Chinese, so this guide pairs each action with the label you will see. The Windows beta is unsigned. Try **GPT-SoVITS** first if you want local transcription and fine-tuning. Allow at least 30 GB for all three engines. The full Mac disk image is distributed separately from this source repository.

1. Choose **预设播音员** (Presenters). The play button auditions and selects a voice. Click the name to select without playing it. The eight voices are young adult, mature, news and senior, with a male and female voice in each pair.
2. Enter a short line in **合成文稿** (Script) or click **试用示例** (Sample text). For English, try “Guess what woke me up today? The first bird outside my window.”
3. Choose a ready model. With Qwen3-TTS, set **朗读语言** (Language) to **英语** (English) for the example above. Click **生成语音** (Generate). The WAV appears in **成品文件夹** (Output folder). Use **另存 WAV** (Save WAV as) to save a second copy.
4. Keep the same line when changing voices or delivery so that you can hear what changed. Comparisons leave no files in your output folder.

## Pick an engine

| Model | Use it for | Controls to try | Output |
| --- | --- | --- | --- |
| **VoxCPM 2** | Expressive storytelling, short-form video, emphasis | 说话语气 (style), 表现力 (intensity), 补充语气 (direction) | 48 kHz |
| **Qwen3-TTS · Base** | Multilingual narration and speaker matching | 朗读语言 (language), 自动匹配 (auto) or 仅参考音色 (speaker only) | 24 kHz |
| **GPT-SoVITS** | Mandarin, mixed Chinese and English, personal tuning and review | V5 Turbo / V2 Pro Plus, 朗读节奏 (pacing), 复核读音和音色 (speech review) | 48 / 32 kHz |

All three engines can use the same reference. **模型对比** (Compare models) pairs VoxCPM 2 with Qwen3-TTS by default. With GPT-SoVITS selected, choose another installed engine in **对比对象**. With only one engine installed, generation still works. All outputs are mono, 16-bit PCM WAV. Sample rate alone does not predict voice similarity.

## Record and reuse your own voice

### 1. Make a reference

- Open **我的声音** (My voice) and click **开始录音** (Record) or **导入音频** (Import audio). Grant microphone permission if requested. WAV, M4A and MP3 are supported. Keep each file under 30 MB.
- Aim for **6–9 seconds** of clean solo speech for a clip that works with all three engines. VoxCPM and Qwen accept 2–15 seconds. GPT-SoVITS requires 3–10 seconds of usable speech. Keep a steady distance from the microphone and avoid background music, echo, overlapping speakers and long silences.
- Enter exactly what you said in **录音原话** (Reference transcript). Enter what you want to hear in **合成文稿** (Script). With GPT-SoVITS installed, **本机识别** (Transcribe locally) gives you a first draft to check for names, numbers, missing words and punctuation. The limits are 300 characters for the transcript and 3,000 for the script.
- For example, if your recording says “The rain stopped just as I reached the corner,” use those exact words as the transcript. Your new script could be “Tomorrow, let’s walk down to the sea.” Keep delivery notes out of the transcript.

### 2. Save a voice

Check **生成时保存音色** (Save voice on generation) to keep the normalized reference and transcript after a successful render. You can also use **直接保存音色** (Save voice now) in GPT-SoVITS. Pick the voice later from the drop-down and use **听原声** (Play original). **本次参考原话** (Transcript for this take) temporarily overrides the saved text.

### 3. Get more expressive speech

Decide which word should carry the most weight. Choose one starting point below and change only one setting at a time.

| Scene | VoxCPM 2 starting point | Example for 补充语气 (Direction) |
| --- | --- | --- |
| Sharing a discovery | 自然聊天 · 自然 (conversation, natural) | Smile slightly and lift the pitch at the end of the question. |
| Video opening | 短视频口播 · 饱满 (short video, strong) | Start briskly and pause just before the reveal. |
| Bedtime story | 温暖叙述 · 克制 (warm narration, restrained) | Speak softly and slowly. Let the final phrase settle. |
| Step-by-step tutorial | 专业讲解 · 自然 (explanation, natural) | Mark the order clearly. Slow down on the key words. |

- **VoxCPM 2** can follow the original take (**跟随原声**) or take an explicit direction of up to 100 characters. Start with the original and use **语气对比** (Compare styles) to hear how much the direction changes the delivery.
- **Qwen3-TTS · Base** uses the transcript in automatic mode when it is available. Choose **仅参考音色** if you cannot reconstruct the words accurately. Choose automatic detection, Chinese, English, Japanese, Korean, German, French, Russian, Spanish, Portuguese or Italian.
- **GPT-SoVITS** offers 跟随原声 (original), 轻快口播 (brisk), 舒缓叙述 (warm) and 清晰讲解 (clear). These adjust sampling, speed and pauses. Emotion depends heavily on the source performance. Record the expression you want to keep.
- Use commas for brief pauses and blank lines between paragraphs. A preview takes the first segment, up to 64 characters or 52 with GPT-SoVITS. Preview again after editing. Listen to the full export, especially names, numbers and language switches.

## Personal fine-tuning with GPT-SoVITS

![One-minute guided recording with eight passages, recording controls and playback](docs/images/reading.png)

1. Select **GPT-SoVITS → 我的声音** (My voice). Save a clean 6–9 second reference and check the transcript.
2. Lightweight tuning can start with a short clip. For broader coverage, use about a minute of different material from the same speaker. Expand **补充长录音或其他样本** (Add a longer recording or more samples) and choose **一分钟跟读** (One-minute read-along). Read the [eight Chinese passages](一分钟情绪录音稿.txt) with half-second pauses. Skip the mood cues on the left. You can also speak freely.
3. Stop after at least 15 seconds. Recording ends automatically at 90 seconds. Listen back and click **使用这段录音** (Use this take). Alternatively, import a 15–90 second clip or cycle through ten short exercises with **录下一段** (Record next). Save each clip, return to your main voice and select the extra samples. The reference, selected samples and automatic cuts count toward a combined limit of 16. Avoid duplicate takes.
4. Click **本机微调** (Fine-tune locally) or **重新微调** (Fine-tune again) and leave the window open. The studio segments the audio, checks transcripts, adapts a small subset of parameters and validates the result. Too little speech, excessive silence or failed review can prevent saving a new profile.
5. Try **微调对比** (Compare tuning) with a line the model did not hear during tuning. Check pronunciation, rhythm and identity. V5 and V2 are assessed separately. The studio may recommend the adapter for only one variant. You can switch back to the original.
6. **复核读音和音色** (Review pronunciation and voice) generates alternatives for ordinary personal-voice sentences, compares transcripts and speaker similarity, and may retry. Turn it off for a faster draft. Listen before publishing.

Most base parameters stay fixed. Voice-specific changes to semantic and acoustic layers are saved in `.sovits/voice.safetensors` inside the voice folder and are tied to that reference. Re-training backs up an existing adapter first. A long supplemental recording is temporary. It is cleared after successful tuning or switching voices. Keep the original separately if you plan to reuse it.

## Library, privacy and common fixes

| Entry point | Default library |
| --- | --- |
| Windows client | `%LOCALAPPDATA%\VoiceStudio`. The `app` subfolder holds the program, dependencies and weights. |
| Mac client | `~/Library/Application Support/声音工作台` or your chosen library root |
| Mac source web UI and CLI | Project root |

- Treat `音色/<name>/ref.wav`, `prompt.txt` and the hidden `.sovits` directory as personal data. Share only the intended WAV from `成品`. Switching libraries does not move files. Save your script and recordings before closing or refreshing.
- Use only your own voice or a voice you have explicit permission to use. Disclose synthetic narration when sharing it. Keep personal recordings, logs, tuning files and screenshots containing scripts out of public issues.
- **Generate is disabled** — check that one model is ready, a voice is selected and the script is filled in. **Words are missing** — correct the transcript and break the script into shorter phrases. **The voice sounds flat** — make a more expressive recording and compare styles. See the [setup guide](docs/setup.en.md) for verification, backup and troubleshooting.

## Credits

The command-line workflow draws on [x-half/voice-clone-tts](https://github.com/x-half/voice-clone-tts). Voice Studio adds local engines, a recording and narration interface and desktop packaging. Thanks to [VoxCPM](https://github.com/OpenBMB/VoxCPM), [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS), [MLX Audio](https://github.com/Blaizzy/mlx-audio), [GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS), [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) and [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). The [component notices](sovits/NOTICE.md) list sources, pinned versions and license locations. Check the terms for the project, dependencies, models and recordings separately before redistribution or commercial use.
