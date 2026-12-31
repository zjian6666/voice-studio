# 组件来源与许可位置 · Components and notices

[使用说明](../README.md) · [User guide](../README.en.md)

工作台按平台使用不同的模型文件。公开源码和 Windows 启动器只附校验清单、处理代码与八个本机合成样本。首次安装需要获取第三方组件。各组件的许可和使用条件由其提供方单独说明。

The two platforms use different model files. The source and Windows launcher ship manifests, integration code and eight locally synthesized examples. Setup retrieves the third-party components separately. Their respective authors specify the terms for each component.

| 组件 / Component | 来源 / Source | 校验清单 / Inventory |
| --- | --- | --- |
| Mac · MLX Audio | [VoxCPM2-bf16](https://huggingface.co/mlx-community/VoxCPM2-bf16/tree/a7fb80d9056983135a54ca3f71fcc5a637ccddf5), [Qwen3-TTS-12Hz-1.7B-Base-bf16](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16/tree/a6eb4f68e4b056f1215157bb696209bc82a6db48) | [MLX](../models/SHA256SUMS) |
| Windows · PyTorch | [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2/tree/7936080b41163874f38610f46f438e2c0757f9fd), [Qwen3-TTS-12Hz-1.7B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base/tree/fd4b254389122332181a7c3db7f27e918eec64e3) | [PyTorch](../windows/SHA256SUMS) |
| GPT-SoVITS | [RVC-Boss/GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS/tree/6d51ffceafbf240145619af4c92408a6e54b7924), [预训练权重 / Weights](https://huggingface.co/lj1995/GPT-SoVITS/tree/8f8857563c040d542de108a2c18b0425abd6c9c5) | [Shared](SHA256SUMS) |
| 本机识别 / ASR | [SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall), [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) | [Shared](SHA256SUMS) |
| 合成播音员 / Synthetic presenters | [设计脚本 / Design script](../mac/design_voices.py), [原话 / Transcripts](../app/presets/catalog.json) | [Presets](../app/presets/SHA256SUMS) |

## GPT-SoVITS

上游 GPT-SoVITS 代码按 [MIT 许可](https://github.com/RVC-Boss/GPT-SoVITS/blob/6d51ffceafbf240145619af4c92408a6e54b7924/LICENSE) 提供，安装时保留完整声明至 `.runtime/sovits/repo/LICENSE`。工作台仅提取清单内的文件，并通过 [prepare_vendor.py](prepare_vendor.py) 移除中文前端的联网下载和运行时词典写入。Windows 的分词使用 jieba。训练、复核和界面由工作台实现。

The upstream GPT-SoVITS code uses the [MIT license](https://github.com/RVC-Boss/GPT-SoVITS/blob/6d51ffceafbf240145619af4c92408a6e54b7924/LICENSE), preserved at `.runtime/sovits/repo/LICENSE` during setup. Voice Studio extracts only listed files. [prepare_vendor.py](prepare_vendor.py) removes remote downloads and runtime dictionary writes from the Mandarin frontend. Windows uses jieba for segmentation. The workbench implements its own training, review and UI layers.

预训练组件 / Pretrained components include s1v3, V2 Pro Plus, V5 Turbo, a vocoder, ERes2NetV2, Chinese HuBERT and RoBERTa. 中文多音字模型 / Mandarin pronunciation uses [G2PWModel](https://www.modelscope.cn/models/XXXXRT/GPT-SoVITS-Pretrained) from the [g2pW project](https://github.com/GitYCC/g2pW). 英文发音 / English pronunciation uses the [CMU Pronouncing Dictionary](https://github.com/cmusphinx/cmudict).

## SenseVoiceSmall

SenseVoiceSmall by FunAudioLLM / FunASR, Alibaba Group. 本机识别使用 sherpa-onnx 转换的 2024-07-17 版 INT8 ONNX 模型。FunASR Model License v1.1 与相关说明随模型写入 `.runtime/sovits/artifacts/sensevoice/SENSE_LICENSE.md`。

The recognizer uses the 2024-07-17 INT8 ONNX conversion from sherpa-onnx. Setup places the [FunASR Model License v1.1](https://www.modelscope.cn/models/iic/SenseVoiceSmall/resolve/master/MODEL_LICENSE.md) and related notes under `.runtime/sovits/artifacts/sensevoice/SENSE_LICENSE.md`. In a Mac bundle, these paths are relative to `Contents/Resources/core`.

## 运行环境 · Runtimes

Mac 依赖 / Mac dependencies are in [requirements.lock](../requirements.lock) and [sovits/requirements.lock](requirements.lock). Windows 的固定依赖 / Windows pins are in [base.lock](../windows/base.lock), [torch.lock](../windows/torch.lock), [engines.lock](../windows/engines.lock) and [sovits.lock](../windows/sovits.lock). Windows uses [uv](https://github.com/astral-sh/uv) to prepare CPython and the private environments. The Windows ZIP includes the Go license. The audio importer uses [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg). See the respective package distributions for full notices.
