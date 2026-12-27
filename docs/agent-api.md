# Agent 配音 API v1

本机运行工作台后，Agent 可直接提交多角色 JSON 脚本。浏览器打开同一地址的 **Agent** 页即可查看任务、试听和下载。关闭浏览器不影响执行，服务进程需要保持运行。Agent 任务和手动工作区各自管理台词，共用模型、推理锁和输出库。

默认服务地址是 `http://127.0.0.1:8000`。如果启动时指定了其他端口，将下面的端口换成工作台地址栏中的端口。接口前缀为 `/api/agent/v1`。请求头必须包含 `X-Studio-Agent: 1`，请求体采用 UTF-8 JSON。仅允许回环地址调用，固定请求头不提供身份认证，请勿将服务转发到公网。

## 接口清单

| 方法 | 相对路径 | 用途 |
| --- | --- | --- |
| GET | `/catalog` | 获取本机已保存的角色（id、name、engine）、普通音色名和 V2 预设名 |
| POST | `/validate` | 用提交任务的相同请求体检查台词、引用和必填项。返回按顺序解析的 lines，不入队、不加载模型 |
| POST | `/jobs` | 返回 202 和任务详情。默认直接排队，传 `start: false` 创建待确认草稿 |
| GET | `/jobs` | 返回 `jobs` 摘要数组，新任务在前 |
| GET | `/jobs/{job_id}` | 获取任务详情、进度、已生成的音频和 ZIP 下载地址 |
| POST | `/jobs/{job_id}/start` | 启动草稿，返回 202。无需请求体 |
| POST | `/jobs/{job_id}/cancel` | 取消草稿、排队任务或请求在当前分段后停止。无需请求体 |

服务根路径下的 [OpenAPI 描述](http://127.0.0.1:8000/openapi.json) 包含请求和返回结构，可按 `Agent` 标签筛选。[交互文档](http://127.0.0.1:8000/docs#/Agent) 的请求头字段填写 `1`。

## 给 Agent 的调用步骤

1. 查询 `/catalog`，只使用返回的角色或预设。优先用角色 ID，避免角色改名后引用错误。用户只要检查脚本时调用 `/validate`，希望页面显示待确认脚本时用 `start: false`。
2. 一次提交整段对白，为这次提交分配一个唯一的 `request_id`。保存返回的 `id`。网络超时后使用相同正文和相同 `request_id` 重试。任务记录仍在时相同请求返回原任务，更换正文需换 ID。
3. 自动配音时将 `start` 设为 `true`，或对已确认的草稿单独调用 `/start`。每 1–3 秒查询一次任务详情，直到状态为 `completed`、`failed` 或 `cancelled`。不要用重复提交来查进度。
4. 按 `items[].index` 匹配原台词，给 `items[].url` 或 `archive_url` 拼上服务地址即可下载 WAV 或整批 ZIP。需要自动初审时，可把 `candidate_id` 和 `text` 传给已有的 `POST /api/results/review`。失败时读取 `error`，保留已完成的音频，只重提未完成的台词。

## Python 示例

使用标准库即可运行。示例会校验并创建草稿。将 `start` 改为 `True` 可直接生成并等待结果。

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
print(call("/validate", script))
job = call("/jobs", script)
path = "/jobs/" + job["id"]
print(job["id"], job["status"])
# 草稿也可以由用户在界面中启动，或在确认后调用 call(path + "/start", method="POST")
while job["status"] in {"queued", "running", "cancelling"}:
    time.sleep(1)
    job = call(path)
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

情景配音使用单行正文。未提供 `style` 时自动分析情绪，提供 2–160 字的 `style` 则直接用作情绪指令，跳过分析。这里不使用手工工作台的三行辅助格式。VoxCPM2 可在任务顶层设置 `cfg_value`（1–3）、`inference_timesteps`（4–30）、`normalize` 和 `denoise`，默认分别为 2、10、false 和 false。

## 进度与边界

- `draft` 等待确认，`queued` 表示排队，`running` 包含等待推理锁和实际生成，`cancelling` 等待当前分段结束。`progress` 取值 0–1，`completed` 是已发布的音频条数，`total` 是总句数，`stage` 提供当前阶段。
- 每个任务 1–200 句，每句最多 4000 字，全文最多 40000 字。连续使用相同来源和指令的台词每段最多 8 句。分段完成后即可试听。取消不会中断已开始的分段，若最后一段已生成全部台词，状态为 `completed`。
- 服务采用单进程内存队列，最多 16 个未结束任务（含草稿），最多保留 50 条记录。重启后任务、待确认草稿和请求去重记录清空，已写出的音频仍在输出库。不要使用多个 Uvicorn worker。排队期间请保留引用的参考音频和权重。
- HTTP 403 表示本机地址或请求头不符合要求，404 表示任务不存在，409 表示状态、请求 ID 或文件读取冲突，422 表示脚本校验失败，429 表示队列已满。提交返回 202 仅表示已接收，运行时错误看任务详情。
