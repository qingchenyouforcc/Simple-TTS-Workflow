# Simple-TTS · Agent 配音 API v1

[返回 Simple-TTS](../README.md) · [安装 Skill](#安装-codex-skill) · [多角色脚本](#多角色脚本) · [接口清单](#接口清单) · [Python 示例](#python-示例)

本机运行工作台后，Agent 可直接提交多角色 JSON 脚本。浏览器打开同一地址的 **Agent** 页即可查看任务、试听和下载。关闭浏览器不影响执行，服务进程需要保持运行。Agent 任务和手动工作区各自管理台词，共用模型、推理锁和输出库。

默认服务地址是 `http://127.0.0.1:8000`。如果启动时指定了其他端口，将下面的端口换成工作台地址栏中的端口。接口前缀为 `/api/agent/v1`。请求头必须包含 `X-Studio-Agent: 1`，请求体采用 UTF-8 JSON。仅允许回环地址调用，固定请求头不提供身份认证，请勿将服务转发到公网。

## 安装 Codex Skill

把 [skills/simpletts-agent](../skills/simpletts-agent) 整个文件夹复制到 `~/.codex/skills/`，确认目录为 `~/.codex/skills/simpletts-agent/SKILL.md`。[独立 Skill ZIP](https://github.com/qingchenyouforcc/Simple-TTS/releases/download/v1.7.0/simpletts-agent-1.7.0.zip) 直接解压到同一位置即可。重新启动 Codex，打开工作台并保存至少一个角色，在新会话中试试：

> 用 $simpletts-agent 查看本机有哪些角色，把这段对白同步到 Agent 页，先保留为草稿。

也可以直接在便携版根目录运行下面的命令。先查看本机目录，再把示例角色名换成实际名称。`lines.txt` 是 UTF-8 文本，每个非空行一句。

```powershell
.\runtime\python.exe skills/simpletts-agent/scripts/studio.py catalog
.\runtime\python.exe skills/simpletts-agent/scripts/studio.py draft lines.txt --character 旁白
```

将 `draft` 换成 `run` 即可直接生成并等待 WAV 和 ZIP 链接。已有草稿请用 `start 任务ID` 启动，等待超时用 `wait 任务ID` 续查。

## 多角色脚本

把下面的内容保存为 UTF-8 文件 `script.json`，用 `catalog` 返回的角色名替换「林夏」和「阿澈」。脚本按出场顺序排列。每一项只写一句，角色名无需再写进正文。

```json
{
  "title": "海上电台",
  "lines": [
    { "character": "林夏", "text": "这里是灯塔，收到请回答。" },
    { "character": "阿澈", "text": "收到，信号清晰。" },
    { "character": "林夏", "text": "雾散了，你们可以进港了。" }
  ]
}
```

在项目根目录运行以下命令。便携版请将 `python` 换成 `.\runtime\python.exe`。

```powershell
python skills/simpletts-agent/scripts/studio.py validate script.json
python skills/simpletts-agent/scripts/studio.py draft script.json
```

`validate` 仅检查脚本。执行 `draft` 后可在 **Agent** 页核对并点击 **开始配音**。需要直接生成时用 `run script.json` 替代 `draft script.json`，避免重复提交。

![Agent 页按发言顺序列出林夏和阿澈的待确认对白](images/agent.png)

关闭浏览器后生成仍会继续。录音按剧本顺序同步到「生成结果」，可逐句试听、按角色筛选、初审并导出报告。用左上角的来源菜单切回「工作台」或其他任务，手动草稿和候选录音保持不变。浏览器保留最近 50 个已同步任务的结果记录。也可以在 Agent 页选择任务，点击「查看生成结果」或整批下载。

## 用 PowerShell 创建草稿

在「角色」页保存至少一个可用角色，打开顶部 **Agent** 页。在同一台电脑的 PowerShell 中运行下面的示例，页面会自动显示一份**待确认草稿**。示例使用角色列表中的第一个角色，如果使用自定义端口，请与工作台地址栏保持一致。

```powershell
$api = 'http://127.0.0.1:8000/api/agent/v1'
$headers = @{ 'X-Studio-Agent' = '1' }
$catalog = Invoke-RestMethod "$api/catalog" -Headers $headers
if (-not $catalog.characters) { throw '请先在角色页保存角色' }

$body = @{
    title = '海上电台试音'
    start = $false
    lines = @(
        @{ character = $catalog.characters[0].id; text = '这里是灯塔，收到请回答。' }
    )
} | ConvertTo-Json -Depth 4
Invoke-RestMethod "$api/jobs" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body
```

核对台词后点击 **开始配音**。把 `start` 改为 `$true`，提交后就会直接排队。多角色对白按说话顺序写进 `lines`，每句可以指定一个角色、普通音色或 GPT-SoVITS V2 预设。

## 独立情绪分析

v1.7.0 提供 `POST /api/agent/v1/analyze`，需带 `X-Studio-Agent: 1`。使用仓库中的新版 Skill，可将以下内容保存为 `scene.json`，运行 `python skills/simpletts-agent/scripts/studio.py analyze scene.json`。独立分析会加载 Qwen3.5，无需音色，不创建任务或音频。

```json
{"lines":[
  {"speaker":"林夏","text":"都十点了。","instruction":"压低声音，语速稍慢","locked":true},
  {"speaker":"阿澈","text":"我才迟到两个小时。","context_only":true},
  {"speaker":"林夏","text":"你可真准时。","persona":"擅长冷幽默","description":"反讽","keywords":["克制","停顿"]}
]}
```

接口按原顺序返回 `lines`，把分析结果写入每行的 `instruction`。可用 `character` 替换临时的 `speaker`，按角色名或 ID 读取已保存的人设。显式传入非空 `persona` 会覆盖人设。每句最多参考前面三句，`context_only: true` 和锁定句只提供上下文。重新分析会覆盖未锁定指令。全部锁定或仅供参考时跳过推理。

提交配音时，给每行指定实际的 `character`、`voice` 或 `v2`，移除分析专用的 `speaker` 和 `context_only`。仅为情景配音角色保留导演字段。需要直接采用分析结果时传入 `instruction`，希望重新判断时省略该字段并取消锁定。

## 接口清单

| 方法 | 相对路径 | 用途 |
| --- | --- | --- |
| GET | `/catalog` | 获取本机已保存的角色（id、name、engine、persona）、普通音色名和 V2 预设名 |
| POST | `/analyze` | 按剧本顺序分析情绪，保留锁定指令，不合成音频 |
| POST | `/validate` | 用提交任务的相同请求体检查台词、引用和必填项。返回按顺序解析的 lines，不入队、不加载模型 |
| POST | `/jobs` | 返回 202 和任务详情。默认直接排队，传 `start: false` 创建待确认草稿 |
| GET | `/jobs` | 返回 `jobs` 摘要数组，新任务在前 |
| GET | `/jobs/{job_id}` | 获取任务详情、进度、已生成的音频和 ZIP 下载地址 |
| GET | `/jobs/{job_id}/wait?timeout=20` | 等待结束。超时返回进度摘要，结束或草稿返回完整详情 |
| POST | `/jobs/{job_id}/start` | 启动草稿，返回 202。无需请求体 |
| POST | `/jobs/{job_id}/cancel` | 取消草稿、排队任务或请求在当前分段后停止。无需请求体 |

服务根路径下的 [OpenAPI 描述](http://127.0.0.1:8000/openapi.json) 包含请求和返回结构，可按 `Agent` 标签筛选。[交互文档](http://127.0.0.1:8000/docs#/Agent) 的请求头字段填写 `1`。

## 给 Agent 的调用步骤

随附的 [命令行客户端](../skills/simpletts-agent/scripts/studio.py) 只依赖 Python 标准库，会自动添加请求头、生成请求 ID 并补全下载地址。`run` 和 `start` 默认等待 300 秒，`--timeout 0` 立即返回。超时退出码为 2，用 `wait 任务ID` 续查。端口参数放在子命令前，例如 `studio.py --port 8001 catalog`。

直接调用 HTTP 接口时按以下步骤操作。

1. 查询 `/catalog`，只使用返回的角色或预设。优先用角色 ID，避免角色改名后引用错误。用户只要检查脚本时调用 `/validate`，希望页面显示待确认脚本时用 `start: false`。
2. 一次提交整段对白，为这次提交分配一个唯一的 `request_id`。保存返回的 `id`。网络超时后使用相同正文和相同 `request_id` 重试。任务记录仍在时相同请求返回原任务，更换正文需换 ID。
3. 自动配音时将 `start` 设为 `true`，或对已确认的草稿单独调用 `/start`。提交已校验脚本，无需额外调用 `/validate`。对 queued、running、cancelling 调用 `GET /jobs/{job_id}/wait`，默认等待 20 秒，timeout 单位为秒，大于 0 且不超过 30。HTTP 客户端超时应比它长。任务仍在执行时返回 200 摘要，省略 lines、items、archive_url，按需继续等待。草稿立即返回，运行结束后返回 completed、failed 或 cancelled 详情。中途要试听时用普通详情接口。
4. 按 `items[].index` 匹配原台词，给 `items[].url` 或 `archive_url` 拼上服务地址即可下载 WAV 或整批 ZIP。需要自动初审时，可把 `candidate_id` 和 `text` 传给已有的 `POST /api/results/review`。失败时读取 `error`，保留已完成的音频，只重提未完成的台词。

## Python 示例

使用标准库即可运行。示例会创建草稿。将 `start` 改为 `True` 可直接生成并等待结果。

```python
import json
import time
import uuid
from urllib.request import Request, urlopen

origin = "http://127.0.0.1:8000"
headers = {"X-Studio-Agent": "1", "Content-Type": "application/json"}

def call(path, body=None, method=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    request = Request(origin + "/api/agent/v1" + path, data=data, headers=headers, method=method)
    with urlopen(request, timeout=30) as response:
        return json.load(response)

catalog = call("/catalog")
roles = catalog["characters"]
if not roles:
    raise SystemExit("请先在角色页保存角色")
script = {
    "title": "电台试音",
    "request_id": uuid.uuid4().hex,
    "start": False,
    "lines": [
        {"character": roles[0]["id"], "text": "这里是灯塔，收到请回答。"},
        {"character": roles[-1]["id"], "text": "收到，信号清晰。"},
    ],
}
print("request_id", script["request_id"], flush=True)
job = call("/jobs", script)
path = "/jobs/" + job["id"]
print(job["id"], job["status"])
# 草稿也可以由用户在界面中启动，或在确认后调用 call(path + "/start", method="POST")
deadline = time.monotonic() + 300
while job["status"] in {"queued", "running", "cancelling"}:
    if time.monotonic() >= deadline:
        raise SystemExit("等待超时，任务仍在运行，请用任务 ID 续查")
    job = call(path + "/wait")
    print(job["status"], job["stage"], job["completed"], "/", job["total"])
for item in job["items"]:
    print(item["index"], item["role"], origin + item["url"])
if job["archive_url"]:
    print(origin + job["archive_url"])
if job["error"]:
    print(job["error"])
```

## 脚本规则

每个 `lines` 元素包含单行 `text`，并从三种声音来源中选一项。同一任务可混用，顺序保持不变。

| 字段 | 内容 |
| --- | --- |
| `character` | 已保存角色的 ID 或名称。使用角色的引擎、关联预设或专用参考音频 |
| `voice` | 普通音色预设名，使用 VoxCPM2 可控克隆 |
| `v2` | GPT-SoVITS V2 预设名，使用预设的参考音频、语言和权重 |
| `style` | 可选的逐句表演指令，覆盖支持语气控制的角色设置。V2、Hi-Fi 和 Qwen 参考音频克隆不支持该字段 |
| `persona` | 情景配音的一句话人设，最多 200 字 |
| `description`、`keywords` | 情感描述最多 500 字，关键词为字符串数组，最多 32 项，每项最多 60 字 |
| `instruction`、`locked` | 情绪指令为 2–160 字。锁定需有指令。不能同时填写 `style` 与 `instruction` |

情景配音使用单行正文。未提供 `style` 或 `instruction` 时会跨角色、跨分段参考前文自动分析，任务详情返回最终指令。已有指令或 2–160 字的 `style` 会直接用于合成。这里不使用手工工作台的三行辅助格式。VoxCPM2 可在任务顶层设置 `cfg_value`（1–3）、`inference_timesteps`（4–30）、`normalize` 和 `denoise`，默认分别为 2、10、false 和 false。

## 进度与边界

- `draft` 等待确认，`queued` 表示排队，`running` 包含等待推理锁和实际生成，`cancelling` 等待当前分段结束。`progress` 取值 0–1，`completed` 是已发布的音频条数，`total` 是总句数，`stage` 提供当前阶段。
- 每个任务 1–200 句，每句最多 4000 字，全文最多 40000 字。连续使用相同来源和指令的台词每段最多 8 句。分段完成后即可试听。取消不会中断已开始的分段，若最后一段已生成全部台词，状态为 `completed`。
- 服务采用单进程内存队列，最多 16 个未结束任务（含草稿），最多保留 50 条记录。重启后任务、待确认草稿和请求去重记录清空，已写出的音频仍在输出库。不要使用多个 Uvicorn worker。排队期间请保留引用的参考音频和权重。
- HTTP 403 表示本机地址或请求头不符合要求，404 表示任务不存在，409 表示状态、请求 ID 或文件读取冲突，422 表示脚本校验失败，429 表示队列已满。提交返回 202 仅表示已接收，运行时错误看任务详情。
