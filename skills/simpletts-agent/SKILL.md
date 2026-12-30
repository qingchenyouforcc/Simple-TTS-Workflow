---
name: simpletts-agent
description: 使用本机 Simple-TTS 的 Agent API 校验多角色台词、独立分析情绪、同步待确认草稿、提交配音、查询或取消任务并交付 WAV 与 ZIP。用户提到该工作台、SimpleTTS、已有的本地角色或 GPT-SoVITS V2 预设并希望通过 Agent 操作时使用。
---

# Simple-TTS 本机配音

使用技能目录内的 `scripts/studio.py`，只需 Python 3.10+ 标准库。以下命令从技能目录运行，操作用户文件时使用绝对路径。Windows 便携版可用工作台根目录的 `runtime\python.exe` 代替 python。默认访问已启动的 v1.2+ 工作台，端口不同就在子命令前加 `--port 端口号`。仅连接 127.0.0.1。连接失败时先核对服务和端口。

## 准备台词

运行 `python scripts/studio.py catalog`。沿用本次会话已确认的角色 ID 或准确的预设名。同名角色、普通音色、V2 预设可能使用不同的模型。按用户指定的来源选择，需复用已保存的角色设置时优先用 character。遇到缺失或歧义且无法从上下文确定时，请用户选择。保留原文顺序，角色标签和舞台提示不要读出来。

单一来源用 UTF-8 纯文本，每个非空行一句。例如 `python scripts/studio.py draft lines.txt --character 旁白`。也可换成 `--voice 名称` 或 `--v2 名称`。多角色按下面格式写 UTF-8 JSON，省略 start 交由命令决定。把示例名称换成真实目录项。

```json
{"title":"灯塔","lines":[
  {"character":"旁白","text":"天亮了。"},
  {"voice":"船长","text":"收到，请靠岸。","style":"平静，语速稍慢"},
  {"v2":"电台","text":"明白。"}
]}
```

每句只选 character、voice、v2 中的一项。V2、vox_hifi_clone、clone 省略 style。scene_dubbing 不填时自动分析，填写 2–160 字会跳过分析。每批 1–200 句，每句单行至多 4000 字，全文至多 40000 字。按自然段拆分超限任务，记录每批的原文起始行。

## 上下文感知导演（v1.7.0 起）

用户只要分析时，运行 `python scripts/studio.py analyze scene.json`，无需参考录音。单角色也可以用 `analyze lines.txt --character 旁白`。JSON 顶层只填 lines，逐句使用临时 speaker 或已保存的 character，按需填写 persona、description 和字符串数组 keywords。前面三句按出场顺序提供上下文。context_only 为 true 的行不分析，locked 为 true 的行需有 2–160 字 instruction，分析时保留。重新分析会覆盖其余指令。

提交配音时按原出场顺序指定真实来源，去掉 speaker 和 context_only。仅情景配音角色保留导演字段。已有 instruction 会直接用于配音，不再填写 style。要让模型自动判断时省略这两项并取消锁定。

## 按用户意图执行

- 仅检查用 `python scripts/studio.py validate script.json`。不会创建任务。提交自带校验，无需例行重复检查。
- 要在前端核对或暂未确定是否生成时，用 `python scripts/studio.py draft script.json`。告知用户到 Agent 页核对，停在 draft。确认后用 `python scripts/studio.py start JOB_ID`，或由用户在页面启动。
- 用户要求直接生成时用 `python scripts/studio.py run script.json`。run 和 start 默认等 300 秒，传 `--timeout 0` 可立即返回。不要再提交已有草稿。
- `list` 列出最近任务。`get JOB_ID` 读取详情和已有音频。`wait JOB_ID --timeout 300` 继续等待，超时返回 wait_expired 和退出码 2，任务仍在执行。用户要求取消时才用 `cancel JOB_ID`，cancelling 需等当前分段结束。
- 从 stdout 读取 JSON。记录 stderr 的 request_id 和返回的任务 id，续查用任务 id。提交断线先用 list 查 request_id。确认仍在同一次服务且任务未过期时，可用原命令、相同正文加 `--request-id 原值` 重试。服务重启或记录淘汰后去重失效，先核对输出库。409 核对任务状态或 ID 冲突，422 修正脚本，429 等待队列腾出空间。避免自动反复重提。

## 交付

检查 status。仅 completed 代表全部完成。按 items[].index（从 1 开始）列出角色和 WAV 链接，长脚本可给出总数及 archive_url 整包链接。链接只在本机服务可用时有效。failed 或 cancelled 时说明 error、已完成的句数和可用音频。需要补录时仅提交未完成的台词并使用新的 request_id。

无法运行 Python 时可直接调用同一工作台的 `/api/agent/v1`，所有请求加 `X-Studio-Agent: 1`，正文为 UTF-8 JSON。GET /catalog、GET /jobs、GET /jobs/{id}、GET /jobs/{id}/wait?timeout=20，POST /analyze、POST /validate、POST /jobs、POST /jobs/{id}/start、POST /jobs/{id}/cancel。直接 POST /jobs 必须自行明确 start 布尔值并指定唯一 request_id，省略 start 会立即排队。等待接口每次最多等 30 秒，活跃时只返回摘要，结束或草稿返回详情。原始音频 URL 需要补上本机来源地址。
