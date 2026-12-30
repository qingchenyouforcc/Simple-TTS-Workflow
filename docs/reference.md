# Simple-TTS · 技术参考

[返回 Simple-TTS](../README.md) · [模式对照](#模式对照) · [音色预设](#音色预设) · [HTTP API](#http-api) · [配置](#配置) · [输出文件](#输出文件) · [推理加速](#voxcpm2-推理加速) · [开发与测试](#开发与测试)

## 生成模式

### 模式对照

| 页面名称 | API `mode` | 引擎 | 参考音频 | 参考文本 | 情绪/语气 |
| --- | --- | --- | --- | --- | --- |
| 可控克隆 | `vox_controllable_clone` | VoxCPM2 | 必需 | 不需要 | 可选，作为 VoxCPM2 控制前缀 |
| 情景配音 | `scene_dubbing` | Qwen3.5 + VoxCPM2 | 必需 | 不需要 | 由 Qwen3.5 逐条生成 |
| Hi-Fi 克隆 | `vox_hifi_clone` | VoxCPM2 | 必需 | 必需 | 不支持，界面会禁用 |
| 跨语言克隆 | `gpt_sovits_v2` | GPT-SoVITS V2 | 必需 | 必需 | 不支持 |
| 参考音频克隆 | `clone` | Qwen3-TTS Base | 必需 | 必需 | 不传给模型，表达主要来自参考音频 |
| 语音设计 | `vox_design` | VoxCPM2 | 不需要 | 不需要 | 可选 |
| 语气设计 | `voice_design` | Qwen3-TTS VoiceDesign | 不需要 | 不需要 | 必需 |
| 设计后复用 | `voice_design_then_clone` | Qwen3-TTS VoiceDesign + Base | 不需要 | 需要设计参考文本 | 必需 |

默认模型：

- VoxCPM2：`openbmb/VoxCPM2`
- Qwen3-TTS Base：`Qwen/Qwen3-TTS-12Hz-1.7B-Base`
- Qwen3-TTS VoiceDesign：`Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign`
- 情绪分析：`bartowski/Qwen_Qwen3.5-2B-GGUF` 中的 `Qwen_Qwen3.5-2B-Q4_K_M.gguf`

### 启用 GPT-SoVITS V2

1. 选择「跨语言克隆」。GPT 和 SoVITS 权重路径留空时使用默认 V2 权重。如果使用微调模型，请分别填写配套的 `.ckpt` 和 `.pth` 绝对路径，例如 `D:\Models\角色一\voice.ckpt` 和 `D:\Models\角色一\voice.pth`。
2. 上传 3–10 秒参考音频，或填写工作台所在电脑上的文件路径。填写录音逐字稿、参考音频语言和目标文本语言。
3. 点击「保存为预设…」并命名。下次从「V2 自定义预设」中选择名称即可恢复配置。修改后可另存为新名称，同名保存会提示冲突。

权重和录音均可通过「选文件…」「选文件夹」或「输入路径」指定。Windows 文件选择器会分别记住每类素材的上次浏览位置。选文件夹时，工作台扫描目录和子目录，只有一个匹配项时会自动选中，多个匹配项可从列表中选择。

V2 预设独立于普通音色预设。上传的录音随预设保存，直接指定的文件仍从原路径读取。换电脑时可[导出含权重的整合包](migration.md#用整合包迁移角色和音色)。

首次生成时，工作台自动将 V2 的 GPT、SoVITS、中文 BERT、HuBERT 和发音资源下载到 `models/gpt-sovits-v2/`。模型在本地推理进程中按需加载，同一次运行的后续台词及重新生成会复用已加载的模型。工作台重启后复用磁盘缓存。支持 CUDA，未检测到 CUDA 时使用 CPU。

## 本地配置格式

新建的角色、音色和 V2 预设统一使用 UTF-8 JSON，每个文件保存一个对象。顶层的 `schema_version` 为整数 `1`，`kind` 标识记录类型。可用 [JSON Schema](profile.schema.json) 检查文件结构。跨机器分享请使用「设置 → 导出整合包」。`.ttspack` 使用 ZIP 格式，为兼容已有整合包，格式标识保持不变。不含权重时沿用 `SimpleTTSWorkflow/1`，含权重时使用 `SimpleTTSWorkflow/2`。

设置页默认携带已选角色和 V2 预设的自定义权重。直接调用 `POST /api/packages/export` 时，在 JSON 中显式传入 `include_weights: true` 才会包含权重。清单中的 `weights` 将 `gpt_weights` 和 `sovits_weights` 映射到包内的 `.ckpt` 和 `.pth`，不会写入原机器的模型路径。导入预览返回文件类型和字节数，确认后保存到 `.local-state/pack-weights/`，角色与预设自动关联。旧包缺失的模型需要在原机器上重新打包。

### 角色

`.local-state/characters/<id>.json` 中的 `id` 与文件名一致，改显示名时只改 `name`。下面的角色使用共享音色 Alice。

```json
{
  "schema_version": 1,
  "kind": "character",
  "id": "0123456789abcdef0123456789abcdef",
  "name": "旁白",
  "engine": "vox_controllable_clone",
  "mode": "assisted",
  "preset": "Alice",
  "options": { "emotion_instruction": "平静、自然" },
  "filename": null,
  "reference": null
}
```

情景配音角色可在 `options.persona` 中保存最多 200 字的人设。角色整合包会保留该字段。

角色自带音频时，`filename` 保留原始文件名，`reference` 指向同目录下由程序生成的 `<角色 ID>-<音频 ID>.<扩展名>`。请通过角色页更换录音。角色通过 `preset` 引用共享音色，通过 `options.v2Preset` 引用 V2 预设。工作台台词另存于浏览器草稿。

首次访问角色库且新目录不存在时，程序只读打开旧 SQLite 库，先在临时目录转换全部记录，再发布新目录。转换失败会保留原库。迁移后请保留新目录，即使已清空角色。若删除整个新目录且旧库仍在，下次访问会再次执行迁移。

### GPT-SoVITS V2 预设

`.local-state/gpt-sovits-v2-presets/<目录>/preset.json` 将上传的音频存为相对路径。直接选择的外部素材和权重保留本机绝对路径。权重为空时使用默认模型。

```json
{
  "schema_version": 1,
  "kind": "gpt_sovits_v2",
  "name": "旁白 V2",
  "reference": "reference.wav",
  "reference_text": "大家好。",
  "prompt_lang": "zh",
  "text_lang": "auto",
  "gpt_weights": "",
  "sovits_weights": ""
}
```

旧版未标版本的预设可继续使用，V2 的旧字段 `ref_audio_path` 和 `ref_text` 仍可读取。HTTP 接口字段保持不变。

## 音色预设

VoxCPM2 和 Qwen3-TTS 克隆模式可以从 `role/` 读取音色预设。每个预设放在一个独立子目录中：

```text
role/
  alice/
    voice.json
    alice.mp3
```

新建的 `voice.json` 使用以下格式，已有的 `preset.json` 等文件名仍然支持。

```json
{
  "schema_version": 1,
  "kind": "voice",
  "name": "Alice",
  "reference": "alice.mp3",
  "reference_text": "这里填写参考音频中实际说出的完整内容。"
}
```

规则：

- 配置文件必须是预设子目录中的 `.json` 文件。
- `name`、`reference` 和 `reference_text` 都不能为空。
- `reference` 相对当前预设目录解析，且不能指向 `role/` 之外。
- 支持 `.wav`、`.mp3`、`.flac`、`.m4a` 和 `.ogg`。
- 重名、配置无效或参考音频不存在的预设会被跳过，并在终端记录原因。
- 预设参考文本在可控克隆和情景配音中不会参与模型调用，但仍是当前预设格式的必填字段。

仓库提供了 `role/示例预设/` 作为模板；补充真实参考音频后才会出现在页面下拉框中。

## HTTP API

使用 Agent 批量提交脚本并同步到前端时，参见 [Agent 配音 API v1](agent-api.md)。旧的 `/api/generate` 仍然同步返回结果，不进入 Agent 队列。

服务提供以下主要入口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/` | Web 界面 |
| `GET` | `/api/voice-presets` | 返回当前可用音色预设 |
| `POST` | `/api/voice-presets` | 用 `name`、`ref_text` 和 `audio` 新建音色预设 |
| `PUT` | `/api/voice-presets` | 按 `name` 更新 `ref_text`，可选上传 `audio` 替换音频 |
| `GET` | `/api/voice-presets/audio?name=…` | 试听预设的参考音频 |
| `GET` | `/api/characters/{key}/audio` | 获取角色独立保存的参考音频 |
| `GET` | `/api/progress/{key}` | 查询生成请求头 `X-Progress-ID` 对应的进度，任务结束后返回 `null` |
| `GET` | `/api/outputs` | 返回磁盘批次及其文件 |
| `GET` | `/api/outputs/{name}/archive` | 下载整批 WAV，可传 `?role=角色名` 限定角色 |
| `POST` | `/api/outputs/{name}/open` | Windows 本机打开目录，需要 `X-Folder-Picker: 1` |
| `GET`、`POST` | `/api/characters` | 读取、保存本地角色 |
| `DELETE` | `/api/characters/{key}` | 删除本地角色 |
| `POST` | `/api/generate` | 以 `multipart/form-data` 发起生成 |
| `POST` | `/api/results/review` | 传入 JSON 字段 `candidate_id`、`text`，对单条录音执行只读初审 |
| `POST` | `/api/results/retain` | 按候选标识保留选中音频并删除指定的其他候选 |

初审接口保留 `status`、`issues` 和可用的转写、音色、时间标记等字段。`findings` 中每项含稳定的问题代码 `code` 和提示 `message`。自动处理读取单版建议 `action`，不解析提示文案。

| `action` | 含义 |
| --- | --- |
| `accept` | 可参与推荐 |
| `listen` | 建议人工复听，暂停该句自动补录 |
| `retry` | 建议补录，仍需检查同句其他版本、锁定状态与剩余次数 |
| `retry_review` | 初审未完成，重试识别 |

因文字差异建议补录时，`verified` 表示二次识别是否得到相同差异。`retry_signature` 记录已确认的规范化差异，供页面按同一句的相邻版本比较。接口本身不执行补录。

最小的可控克隆请求：

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/generate" `
  -F "mode=vox_controllable_clone" `
  -F "ref_audio=@C:\path\to\reference.wav" `
  -F "texts=第一行要生成的内容。`n第二行要生成的内容。" `
  -F "emotion_instruction=温柔、克制，语速稍慢"
```

`POST /api/generate` 接受以下表单字段：

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `mode` | `vox_controllable_clone` | 生成模式，取值见上方模式表 |
| `scene_dubbing_mode` | `auto` | 情景配音分析方式：`auto` 或 `assisted` |
| `role_name` | 空 | 角色名，指定后按角色创建子目录 |
| `output_batch` | 空 | 后续角色可沿用首个角色响应中的批次编号 |
| `batch_candidate` / `batch_lines` | 空 | 重生成时传原批次候选标识和目标行号 JSON 数组 |
| `voice_preset` | 空 | 音色预设名称；设置后优先于上传文件 |
| `ref_audio` | 空 | 参考音频文件 |
| `ref_text` | 空 | 参考音频逐字文本 |
| `texts` | 空 | 目标文本或辅助配音条目 |
| `language` | `Auto` | Qwen3-TTS 使用的语言 |
| `prompt_lang` / `text_lang` | `auto` | GPT-SoVITS V2 的参考音频 / 目标文本语言，可选 `auto`、`zh`、`yue`、`en`、`ja`、`ko` |
| `gpt_weights` / `sovits_weights` | 空 | V2 的本机 GPT / SoVITS 权重绝对路径，空值使用相应的内置权重 |
| `ref_audio_path` | 空 | V2 本机参考音频绝对路径，与上传的 `ref_audio` 二选一 |
| `emotion_instruction` | 空 | 情绪与语气描述 |
| `design_ref_text` | 空 | “设计后复用”的参考文本 |
| `cfg_value` | `2.0` | VoxCPM2 CFG |
| `inference_timesteps` | `10` | VoxCPM2 推理步数 |
| `normalize` | `false` | 是否启用文本规范化 |
| `denoise` | `false` | 是否对参考音频降噪 |
| `scene_analyses` | 空 | 情景配音首次生成或重录时可复用的指令 JSON 数组，每项含 `text`、`instruction`；顺序、条数和原句须与目标文本一致，不传则重新分析 |

成功响应包含输出目录、音频列表和可选的情绪分析结果：

```json
{
  "output_dir": "C:\\path\\to\\output\\20260731-120000",
  "items": [
    {
      "index": 1,
      "text": "要生成的内容",
      "filename": "line_001.wav",
      "path": "C:\\path\\to\\output\\20260731-120000\\line_001.wav",
      "url": "/outputs/20260731-120000/line_001.wav",
      "candidate_id": "<服务返回的候选标识>"
    }
  ],
  "emotion_analyses": []
}
```

## 配置

### 本机模型与设备

从 v1.6.0 起，点击右上角齿轮，展开「本机模型与设备」。修改后点击「保存本机设置」，在终端按 Ctrl+C 停止服务后重新启动。页面的「保存设置」仍只管理当前浏览器的编辑与监听偏好。

配置优先级从高到低为系统环境变量、项目根目录的 `.env`、`.local-state/settings.json`、程序默认值。页面编辑的是 JSON 层，保存时不会改动环境变量。迁移电脑后请核对本地模型路径和设备编号。

`.env` 使用 UTF-8，每行写一个 `KEY=value`，支持整行注释和成对引号，不展开变量。仅加载 HF_、SIMPLETTS_、QWEN_、VOXCPM_ 前缀和 CUDA_VISIBLE_DEVICES。示例可按需选用。

```dotenv
HF_ENDPOINT=https://huggingface.co
VOXCPM_CUDA_GRAPH=1
QWEN_EMOTION_MAIN_GPU=auto
SIMPLETTS_LOG_LEVEL=INFO
```

合成设备通过 `CUDA_VISIBLE_DEVICES` 限定整个进程可见的 CUDA 设备，选 CPU 时设为 `-1`。Qwen3-TTS 还可以单独选择 CPU。情绪分析使用独立的 Vulkan 编号，自动模式优先选择检测到的首个非共享内存设备。若无法识别设备列表会沿用 llama.cpp 的默认分配。便携版首次准备推理依赖前可能无法枚举显卡，请在准备完成后刷新页面。

工作台会显示依赖安装阶段、下载源、重试次数与模型加载状态。模型下载期间，进度条显示下载百分比（保留两位小数）、已收字节对应的 MiB 数、总大小和平均传输速度。整库下载按同一版本清单的文件大小加权，计入命中的缓存文件和断点续传的偏移量。单文件下载按该文件计算。文件大小未知时不估算百分比。依赖安装由 uv 报告包名和阶段，任务总进度仍按分析、合成和保存计算。

下载期间，进度接口的可选字段 `download.received` 和 `download.total` 以字节为单位，未知总量为 `null`。进入后续阶段后不再返回 `download`。

### Hugging Face 下载

默认优先复用本地缓存。工作台会检查内置 VoxCPM2 和 Qwen3-TTS 模型的必需文件是否存在且非空。情绪分析的 GGUF 文件也会优先从缓存读取。需要检查远端更新时，启动前将 `SIMPLETTS_HF_CACHE_FIRST` 设为 `0`。

默认先查缓存。缺少内置 VoxCPM2、Qwen3-TTS Base / VoiceDesign 或默认情绪 GGUF 时，工作台并行向魔搭 ModelScope、hf-mirror.net 和 Hugging Face 请求目标权重的一段数据（每站 64 KiB）。最多等待 6 秒，按有效响应耗时排序。短请求只能反映当前线路的响应情况，不能保证大文件全程速度。

自动选源仅用于随项目记录了版本、长度和 SHA-256 的公开文件。下载时不向候选站发送 Hub 令牌。文件通过校验后才写入 Hub 缓存目录下的 `simpletts` 子目录。失败时尝试下一站，候选站都失败后回到原 Hub 下载流程。自定义仓库、指定版本和 GPT-SoVITS 文件沿用原流程。显式配置 `HF_ENDPOINT` 或备用端点时不自动选择模型源。设 `SIMPLETTS_HF_CACHE_FIRST=0` 可跳过固定版本副本，直接向 Hub 查询更新。

Windows 便携版首次安装 PyTorch 时，先向官方、南京大学和阿里云三个站点请求 64 KiB，再对通过的站点并行试下 4 MiB。初始评分取本次速度的 80% 和最近 7 天内记录速度的 20%，历史速度对评分的贡献最多按本次速度的两倍计算。

下载器最多并行请求 4 个 16 MiB 分段，按实际速度调整后续分段的来源。正常切源要求候选站速度评分至少高出 20%，且距上次选择已写入至少 64 MiB。请求失败或持续低速复测时可以提前换源。若一分钟内平均速度低于 2 MiB/s，会重新测试候选站点。失败的分段可单独重试，已连续写入的部分保存在 `.local-state/torch-download`，下次可从断点继续。完整文件通过 `uv.lock` 中的 SHA-256 校验后交给 uv 安装。安装成功后删除临时安装包，保留速度记录。没有可用的分段源、加速下载失败或镜像包安装失败时，回到原锁文件安装流程。

普通 PyPI 包优先使用原地址。遇到文件下载失败时，依次尝试华为云、阿里云镜像及原站，保留锁定哈希和已校验的 PyTorch 包。GitHub 依赖沿用原地址。已安装 Torch 或设置 `UV_OFFLINE=1` 时不测试依赖源。模型离线模式 `HF_HUB_OFFLINE=1` 只控制模型下载。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SIMPLETTS_AUTO_SOURCE` | `1` | 设为 `0` 同时关闭模型和便携版依赖自动选源 |
| `HF_ENDPOINT` | `https://hf-mirror.com` | 原 Hub 流程的首选端点 |
| `SIMPLETTS_HF_FALLBACK_ENDPOINT` | `https://huggingface.co` | 默认镜像失败时的备用端点；显式指定其他 `HF_ENDPOINT` 后默认不回退 |
| `HF_HUB_ETAG_TIMEOUT` | `60` | 元数据请求超时秒数 |
| `HF_HUB_DOWNLOAD_TIMEOUT` | `300` | 文件下载网络超时秒数 |
| `SIMPLETTS_HF_MAX_WORKERS` | `2` | 快照并发下载数 |
| `SIMPLETTS_HF_RETRIES` | `3` | 每个端点的最大下载尝试次数 |
| `SIMPLETTS_HF_CACHE_FIRST` | `1` | 优先使用已缓存的内置模型和单文件 |
| `HF_HUB_OFFLINE` | 未启用 | 设为 `1` 时只使用本地缓存 |

切换到 Hugging Face 官方源：

```powershell
$env:HF_ENDPOINT = "https://huggingface.co"
uv run python main.py
```

模型下载完成后强制离线运行：

```powershell
$env:HF_HUB_OFFLINE = "1"
uv run python main.py
```

### 模型与运行参数

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `VOXCPM_MODEL` | `openbmb/VoxCPM2` | VoxCPM2 模型 ID 或本地目录 |
| `VOXCPM_OPTIMIZE` | `true` | 允许 VoxCPM2 启用 `torch.compile`。缺少 CUDA、Triton 或禁用编译时跳过编译预热 |
| `VOXCPM_CUDA_GRAPH` | 跟随 `VOXCPM_OPTIMIZE` | 未启用 `torch.compile` 时，允许 VoxCPM2 为局部流匹配求解器建立 CUDA Graph。设为 `0` 关闭 |
| `VOXCPM_REFERENCE_CACHE` | `true` | 加速读取并复用 VoxCPM2 参考音频特征。设为 `false` 可恢复原版读取和编码流程 |
| `VOXCPM_LOAD_DENOISER` | `false` | 是否加载 VoxCPM2 denoiser |
| `QWEN_TTS_MODEL` | Qwen3-TTS Base 1.7B | Base 模型 ID 或本地目录 |
| `QWEN_TTS_VOICE_DESIGN_MODEL` | Qwen3-TTS VoiceDesign 1.7B | VoiceDesign 模型 ID 或本地目录 |
| `QWEN_TTS_DEVICE` | 自动检测 | 设为 `cuda` 可强制 Qwen3-TTS 使用 GPU |
| `QWEN_TTS_FLASH_ATTENTION` | `1` | 设为 `0` 禁用 FlashAttention；仅在已安装 `flash_attn` 时启用 |

当前锁定的 `voxcpm 2.0.2` 不接受 `device` 参数。即使设置 `VOXCPM_DEVICE`，程序也只会记录警告并忽略它。

工作台、Agent 和单句重录使用同一个固定推理线程。局部计算图仅用于 `voxcpm 2.0.2`、PyTorch 2.10.0 和 CUDA BF16 的标准 VoxCPM2 模型，限单条输入、10 步、CFG 2.0。其他设置按原路径执行，不会改写请求参数。随机噪声在图外生成，每次求解后会复制输出，避免下一个语音块覆盖前一个。每个模型仅保留一张图，重启后重新校验。

前两次符合条件的求解会分别运行原版和计算图，逐元素比较后使用原版结果。若发现数值差异或捕获、重放遇到可恢复的运行时错误，当前模型会停用该图，沿用同一份噪声继续原版求解。原版自身的错误仍会报告。要单独测试局部加速，可在启动前设 `VOXCPM_OPTIMIZE=0`、`VOXCPM_CUDA_GRAPH=1`。两项都设为 `0` 可关闭两种加速。

参考特征缓存适用于 `voxcpm 2.0.2` 配合 `librosa 0.11.0`，支持不超过 32 MiB 且不超过 120 秒的 WAV、FLAC 和 MP3。每个模型在内存中最多保留 32 份 CPU 特征，按文件内容和左右补齐方向区分。更换录音会重新编码，重启后缓存清空。

CUDA 下每种补齐方向的首次编码结果只用于当次生成，避免复用冷启动时的数值差异。其他库版本、格式或启用静音裁剪时沿用原版流程。缓存不改变推理步数、引导强度、降噪和重试设置。

### 情绪分析

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `QWEN_EMOTION_MODEL_PATH` | 空 | 本地 GGUF 文件；设置后不从 Hub 下载 |
| `QWEN_EMOTION_MODEL_REPO` | `bartowski/Qwen_Qwen3.5-2B-GGUF` | GGUF 仓库 |
| `QWEN_EMOTION_MODEL_FILE` | `Qwen_Qwen3.5-2B-Q4_K_M.gguf` | 仓库内文件名 |
| `QWEN_EMOTION_N_CTX` | `4096` | llama.cpp 上下文长度 |
| `QWEN_EMOTION_N_GPU_LAYERS` | `-1` | 卸载到 GPU 的层数，`-1` 表示全部 |
| `QWEN_EMOTION_MAIN_GPU` | `auto` | 自动、`cpu` 或 Vulkan 编号。指定编号时使用单卡模式，GPU 层数为 0 时仅用 CPU |

### 日志

`SIMPLETTS_LOG_LEVEL` 默认为 `INFO`。终端会记录请求、模型下载与加载、情绪分析、逐行生成、文件写入和耗时。查看静态资源请求等更详细信息：

```powershell
$env:SIMPLETTS_LOG_LEVEL = "DEBUG"
uv run python main.py
```

## 输出文件

普通生成沿用时间戳目录。分角色生成在时间戳后追加批次编号，再按角色分目录。输出库读取生成目录的 metadata.json 和仍存在的音频，跳过无关文件夹。

```text
output/
  20260731-120000/
    line_001.wav
    line_002.wav
    metadata.json
  20261213-123456-abcde123/
    01_林夏/
      line_001.wav
      line_001_v2.wav
      metadata.json
    02_阿澈/
      line_001.wav
      metadata.json
  20260731-120000-01/
    line_001.wav
    metadata.json
```

## VoxCPM2 推理加速

从 v1.5.0 开始，便携版和源码版均支持局部 CUDA Graph 加速。使用支持 BF16 的 NVIDIA 显卡时，保持默认 **10 步、CFG 2.0** 即可自动尝试，无需另装 Triton。适用于语音设计、可控克隆、Hi-Fi 克隆和情景配音的合成阶段。

首次运行会额外准备计算图，并用前两次求解的原版结果逐元素校验。看到启动窗口输出 `VoxCPM2 CUDA Graph verified and enabled` 后，后续语音块会复用计算图。每次仍用新的输入执行全部运算，采样、降噪和异常重试保持原样。连续配音收益更明显，单句首次生成可能略慢。

本机 RTX 4080 Laptop 的六组中英文热态测试中，合成 17.28 秒音频耗时从 20.91 秒降至 10.07 秒，固定种子下六组波形均与原版逐采样点一致。计时不含加载模型、建图、情绪分析、写盘和初审，耗时随设备和负载变化。

修改步数或 CFG 后，该次自动使用原求解器。校验不一致或建图失败时，当前模型会停用计算图。已启用 `torch.compile` 时优先沿用编译路径。需要手动关闭局部加速时，停止工作台，在 PowerShell 中执行：

```powershell
$env:VOXCPM_CUDA_GRAPH = "0"
uv run python main.py
```

在同一窗口执行 `Remove-Item Env:VOXCPM_CUDA_GRAPH` 并重启即可恢复默认设置。[查看启用条件与配置](#模型与运行参数)

## 开发与测试

| 路径 | 职责 |
| --- | --- |
| `main.py`、`simplettsworkflow/desktop/` | 命令行入口、浏览器启动、Windows 便携环境 |
| `simplettsworkflow/app.py` | FastAPI 应用与路由注册 |
| `simplettsworkflow/engines/`、`simplettsworkflow/generation/` | 模型加载、推理、批次和候选版本 |
| `simplettsworkflow/agent/`、`simplettsworkflow/review/` | Agent 队列、音频识别与初审建议 |
| `simplettsworkflow/presets/`、`simplettsworkflow/outputs/` | 角色、音色、整合包和磁盘输出库 |
| `templates/`、`static/` | 页面模板、样式、浏览器交互和自动补录 |
| `tests/backend/`、`tests/frontend/` | Python 和 JavaScript 测试 |

项目的 Python 发行名为 `simple-tts`。已有脚本仍可使用 `import simplettsworkflow`。

后端使用 FastAPI，页面使用 Jinja 模板和原生 JavaScript 模块，无需前端构建。前端测试使用 Node.js 24。以下测试使用模拟模型，无需下载推理权重。

```powershell
uv run pytest
node --test tests/frontend/*.cjs
```

如本机已有 VoxCPM2 权重和可用的 CUDA 显卡，可额外运行真实模型对照测试。测试离线加载模型，对比语音设计与两种克隆模式的完整波形和 CUDA 随机状态。

```powershell
$env:SIMPLETTS_TEST_VOX_CUDA = "1"
uv run pytest -q tests/backend/test_vox_graph.py
```

在 Windows x64 上，使用 uv 安装的独立 Python 3.12 和 Git 工作区运行 `uv run --locked python tools/windows/build.py`，会在 `dist/` 生成便携版、独立 Agent Skill 和对应的 SHA-256 校验文件。打包脚本通过 `git ls-files` 收集源码、前端、文档与 Skill，新增文件需纳入 Git 跟踪。

## 注意事项

- Qwen3-TTS Base 的克隆接口没有独立的 `instruct` 参数。不要把“用伤感的语气说”等提示拼到目标文本前，否则它会被当作正文朗读。
- VoxCPM2 Hi-Fi 克隆路径会忽略语气控制，因此该模式在界面中禁用情绪与语气字段。
- 模型会在首次使用对应模式时下载；Qwen3-TTS 会先下载完整仓库快照，再从本地路径加载。
- 本服务默认只监听 `127.0.0.1`，没有用户认证。若修改为公网监听，请自行增加访问控制、上传限制和反向代理。

## 参考

- [VoxCPM2 Quick Start](https://voxcpm.readthedocs.io/en/latest/quickstart.html)
- [VoxCPM2 Usage Guide](https://voxcpm.readthedocs.io/en/latest/usage_guide.html)
- [VoxCPM2 API Reference](https://voxcpm.readthedocs.io/en/latest/reference/api.html)
- [Qwen3-TTS 1.7B Base 模型卡](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base)
- [Qwen3-TTS 1.7B VoiceDesign 模型卡](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign)
- [Qwen3-TTS GitHub](https://github.com/QwenLM/Qwen3-TTS)
