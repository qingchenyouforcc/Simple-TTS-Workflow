![Simple-TTS · 日落时分的录音棚](docs/images/banner.png)

# Simple-TTS

Simple-TTS 是一个在本机运行的多角色配音工作台。你可以用文字设计声音，也可以用已获授权的录音克隆音色。给角色分配台词后，工作台会逐句生成 WAV。哪句没读好，就单独补录，试听几个版本后再定稿。

**[下载 Windows x64 便携版 v1.7.0](https://github.com/qingchenyouforcc/Simple-TTS/releases/download/v1.7.0/SimpleTTS-1.7.0-windows-x64.zip)** · [SHA-256 校验文件](https://github.com/qingchenyouforcc/Simple-TTS/releases/download/v1.7.0/SimpleTTS-1.7.0-windows-x64.zip.sha256) · [全部版本](https://github.com/qingchenyouforcc/Simple-TTS/releases) · [升级与备份](docs/migration.md)

[快速开始](#快速开始) · [源码运行](#从源码运行) · [选择配音模式](#选择配音模式) · [多角色配音](#多角色配音) · [试听与导出](#试听与导出) · [Agent 自动配音](#agent-自动配音) · [常见问题](#常见问题)

> [!TIP]
> [v1.7.0 发布说明](https://github.com/qingchenyouforcc/Simple-TTS/releases/tag/v1.7.0) · 新增[上下文感知导演](docs/studio.md#上下文感知导演)，可按出场顺序编辑多角色对白，在合成前单独分析、调整并锁定情绪指令。

## 快速开始

推荐使用 Windows x64、NVIDIA 显卡、支持 CUDA 13 的驱动和 Vulkan 环境。建议至少预留 **20 GB** 磁盘空间，实际用量取决于启用的模型。首次使用相应模式时需要联网下载模型，推理和音频初审在本机进行。

### Windows 便携版

1. 下载上方的 `SimpleTTS-1.7.0-windows-x64.zip`，完整解压到可写目录，例如 `D:\Simple-TTS`。便携版已包含 Python 和 uv，GitHub 的 **Source code** 压缩包只含源码。
2. 双击 **一键启动.bat**。浏览器会自动打开 [本机工作台](http://127.0.0.1:8000/)。如未打开，可手动访问该地址。
3. 保留终端窗口，继续下面的[第一次试音](#第一次试音)。首次生成还要准备数 GB 的推理依赖，可在工作台和终端查看进度。结束使用时按 `Ctrl+C` 停止服务。

### 第一次试音

无需准备录音或创建角色。打开「配音工作台」，在右侧「声音设置」点击默认的「可控克隆」，切换到 **语音设计**。在「情绪与语气」填入「轻声讲述，语速稍慢」，把下面两行粘贴到左侧台词区。

```text
这里是灯塔，收到请回答。
雾散了，你们可以进港了。
```

按 **Ctrl+Enter** 开始生成。完成后，底部「音频监听」可切换两句录音。「生成结果」会显示两条记录，对应 `output/` 下同一批次的两个 WAV 文件。

### 从源码运行

安装 [uv](https://docs.astral.sh/uv/) 和 Git，在 PowerShell 中执行以下命令。项目使用 **Python 3.12**。已有源码时，从包含 `pyproject.toml` 的目录执行最后两行即可。

```powershell
git clone https://github.com/qingchenyouforcc/Simple-TTS.git
cd Simple-TTS
uv sync --locked
uv run --locked python main.py --open-browser
```

去掉 `--open-browser` 可只启动服务。Windows 下也可安装 uv 后双击 [一键启动.bat](一键启动.bat)。默认依赖源使用 PyTorch CUDA 13.0 和 llama.cpp Vulkan 构建，其他环境请先检查 [pyproject.toml](pyproject.toml)。

## 选择配音模式

工作台集成 VoxCPM2、Qwen3-TTS 和 GPT-SoVITS V2。先按手头的素材选模式，模型按需下载。

| 你手上的素材 | 选择模式 | 用途 |
| --- | --- | --- |
| 只有台词 | **语音设计** · VoxCPM2 | 直接试音，也可描述想要的声音 |
| 台词和语气描述 | **语气设计** · Qwen3-TTS | 按描述设计声音，语气必填 |
| 语气描述和一段设计参考文本 | **设计后复用** · Qwen3-TTS | 先合成一段样音，再用它配同一批台词 |
| 一段参考录音 | **可控克隆** · VoxCPM2 | 复用音色，可另写语速和情绪要求 |
| 参考录音和对白 | **情景配音** · Qwen3.5 + VoxCPM2 | 逐句分析情绪，也可[逐句写表演提示](docs/studio.md#情景配音的台词格式) |
| 参考录音和逐字稿 | **Hi-Fi 克隆** · VoxCPM2 | 优先保留参考音色，不支持单独设置语气 |
| 参考录音和逐字稿 | **参考音频克隆** · Qwen3-TTS | 从录音中学习声音和表达方式 |
| 3–10 秒参考录音、逐字稿和语言 | **跨语言克隆** · GPT-SoVITS V2 | 分别选择参考和目标语言，可加载[自训练权重](docs/reference.md#启用-gpt-sovits-v2) |

**逐字稿**填写参考录音里实际说过的话。要合成的新内容写在「台词编辑」里。普通模式每个非空行生成一个 WAV，也可以用「导入 TXT」追加 UTF-8 文本。

## 多角色配音

**v1.7.0**新增[上下文感知导演](docs/studio.md#上下文感知导演)。在「情景配音 → 剧本与情绪导演」里按出场顺序粘贴对白，AI 会参考说话人、人设和前三句台词。可以先分析、修改并锁定指令，再选音色合成。也可按角色填写台词，或用 [Agent 脚本](docs/agent-api.md#多角色脚本) 保留出场顺序。

1. 在 **音色预设** 中上传参考录音，填写逐字稿并保存。多个角色可以共用一个预设。用声音设计模式时可跳过这一步。
2. 在 **角色** 中新建「林夏」，选择模式和音色，保存后点击「加入工作台」。用同样的方法添加「阿澈」。
3. 回到 **配音工作台**，切换标签分别填写台词。按 `Ctrl+Enter` 只生成当前角色，点击 **生成全部角色** 则按角色依次生成，并在同一批次下分目录保存。

![示例工作台，林夏使用情景配音，底部可试听单句，右侧可生成全部角色](docs/images/workbench.png)

[角色与共享音色](docs/studio.md) · [用录音匹配音色](docs/studio.md#用录音查找音色) · [导出角色和模型整合包](docs/migration.md#用整合包迁移角色和音色)

## 试听与导出

在 **生成结果** 中选择工作台或某个 Agent 任务，按角色筛选或搜索台词。

| 想做什么 | 操作 |
| --- | --- |
| 重录一句 | 点击该句的「重生成」。新版本会追加到原句下，原录音仍可试听 |
| 保留喜欢的版本 | 切换版本只影响试听和当前播放器的下载。点击「采用版本 … 并锁定」确定选择 |
| 找出可能的漏读、重复或截断 | 点击「初审全部版本」，再用「仅需复听」定位有问题的已选版本，或导出 CSV 报告 |
| 自动补录 | 先筛选范围，再开启「自动重生成」。默认每句最多补录 3 次，跳过已通过或锁定的台词。请保持页面开启 |
| 下载录音 | 播放器下载当前试听的 WAV。在「输出库」可跨批次查找、收藏，按整批或单个角色下载 ZIP |

> [!WARNING]
> 输出库的 ZIP 包含对应范围内的所有版本。**「只保留选中版本」会从磁盘删除未选中的候选 WAV**。如果还想保留备选录音，请逐句下载选定的版本。

[查看版本对比、初审规则和自动补录条件](docs/review.md)

## Agent 自动配音

启动工作台，保存可用角色后，可通过 [Codex Skill](docs/agent-api.md#安装-codex-skill)、命令行或本机 HTTP API 提交脚本。安装 Skill 后可以这样说：

> 用 $simpletts-agent 把下面的对白同步到 Agent 页，先保留为草稿。林夏说「这里是灯塔，收到请回答。」阿澈回答「收到，信号清晰。」

在 **Agent** 页核对角色和台词，再点击 **开始配音**。任务在本机服务中执行，关闭浏览器仍会继续。重启服务会清空任务队列和待确认草稿，已生成的文件可从输出库找回。

[下载独立 Agent Skill v1.7.0](https://github.com/qingchenyouforcc/Simple-TTS/releases/download/v1.7.0/simpletts-agent-1.7.0.zip) · [Skill 校验文件](https://github.com/qingchenyouforcc/Simple-TTS/releases/download/v1.7.0/simpletts-agent-1.7.0.zip.sha256) · [完整脚本与调用示例](docs/agent-api.md) · [本机交互文档](http://127.0.0.1:8000/docs#/Agent) · [OpenAPI](http://127.0.0.1:8000/openapi.json)

## 常见问题

**升级前要备份什么？**

按 `Ctrl+S` 确认工作台显示「已保存」，另存台词，再备份 `.local-state/`、`role/` 和 `output/`。外部权重和引用素材需另外保留。新版便携包解压到新目录，详见[升级与备份](docs/migration.md)。

**换了浏览器，为什么看不到草稿？**

台词、版本选择、偏好和收藏保存在原浏览器的站点数据里。请用原浏览器、原地址和端口打开。磁盘上的历史批次可从「输出库」查看。

**首次生成很慢，或模型下载失败怎么办？**

默认[自动筛选下载源](docs/reference.md#hugging-face-下载)。如需关闭，请在项目根目录的 `.env` 中设置 `SIMPLETTS_AUTO_SOURCE=0` 后重启。查看启动窗口，确认正在安装推理依赖还是下载模型。检查网络和剩余空间后重新生成。遇到 Hugging Face 连接或 SSL 错误，可[切换下载源](docs/reference.md#hugging-face-下载)或[指定本地模型](docs/reference.md#模型与运行参数)。

**为什么启动后仍是旧界面？**

双击脚本会复用已运行的工作台。先在旧终端按 `Ctrl+C`，从新版目录重新启动，再按 `Ctrl+F5` 刷新。源码更新后请先执行 `uv sync --locked`。

## 开发与配置

在「偏好设置」中打开[本机模型与设备](docs/reference.md#本机模型与设备)，支持配置合成显卡、情绪分析设备、模型路径和下载源，也可从项目根目录的 `.env` 读取配置。首次生成时，工作台会显示正在安装的依赖包，模型下载按实际字节显示百分比和平均速度。

后端使用 FastAPI，页面使用 Jinja 模板和原生 JavaScript 模块，无需前端构建。服务默认只监听 `127.0.0.1:8000`，没有用户认证，请勿直接暴露到公网。

[模型与环境变量](docs/reference.md#配置) · [本地配置格式](docs/reference.md#本地配置格式) · [HTTP API](docs/reference.md#http-api) · [输出目录结构](docs/reference.md#输出文件) · [运行测试](docs/reference.md#开发与测试)
