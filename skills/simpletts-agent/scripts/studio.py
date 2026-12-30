"""Standard-library client for the local Simple-TTS Agent API."""
import argparse
import json
import re
import sys
import time
import uuid
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ACTIVE = {"queued", "running", "cancelling"}


def call(port, path, body=None, *, post=False):
    conn = HTTPConnection("127.0.0.1", port, timeout=1800 if path == "/analyze" else 40)
    try:
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else None
        conn.request("POST" if post or data is not None else "GET", "/api/agent/v1" + path,
                     data, {"X-Studio-Agent": "1", "Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read()
        try:
            result = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"HTTP {response.status}，请检查端口和工作台版本。") from exc
        if response.status >= 300:
            detail = result.get("detail", result)
            if isinstance(detail, list):
                detail = [{"loc": e.get("loc"), "msg": e.get("msg")} for e in detail]
            raise ValueError(f"HTTP {response.status} {detail}")
        return result
    finally:
        conn.close()


def script(args):
    raw = (sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()).decode("utf-8-sig")
    source = next((k for k in ("character", "voice", "v2") if getattr(args, k, None)), None)
    if source:
        body = {"lines": [{source: getattr(args, source), "text": line.strip()}
                          for line in raw.splitlines() if line.strip()]}
    else:
        body = json.loads(raw)
    if not isinstance(body, dict) or "lines" not in body:
        raise ValueError("请提供含 lines 的 JSON 对象，或给纯文本指定 --character、--voice 或 --v2。")
    if args.command not in ("validate", "analyze"):
        start = args.command == "run"
        if "start" in body and body["start"] is not start:
            raise ValueError("脚本 start 与命令冲突，请核对是否应直接生成。")
        if args.request_id and body.get("request_id") and body["request_id"] != args.request_id:
            raise ValueError("request_id 冲突。")
        key = args.request_id or body.get("request_id") or uuid.uuid4().hex
        if not isinstance(key, str) or not key.strip():
            raise ValueError("request_id 必须是非空字符串。")
        body.update(start=start, request_id=key.strip())
        print("request_id =", json.dumps(key.strip(), ensure_ascii=False), file=sys.stderr, flush=True)
    return body


def execute(args):
    cmd, port = args.command, args.port
    if cmd in ("catalog", "list"):
        return call(port, "/catalog" if cmd == "catalog" else "/jobs")
    if cmd in ("validate", "analyze"):
        return call(port, "/" + cmd, script(args))
    if cmd in ("draft", "run"):
        job = call(port, "/jobs", script(args))
    else:
        if not re.fullmatch("[0-9a-f]{32}", args.id):
            raise ValueError("请使用服务返回的 32 位任务 id。")
        path = "/jobs/" + args.id
        if cmd in ("start", "cancel"):
            job = call(port, path + "/" + cmd, post=True)
        elif cmd == "wait" and args.timeout:
            job = {"id": args.id, "status": "queued"}
        else:
            job = call(port, path)
    if cmd in ("run", "start", "wait") and args.timeout and job["status"] in ACTIVE:
        print("job_id =", job["id"], file=sys.stderr, flush=True)
        end = time.monotonic() + args.timeout
        while job["status"] in ACTIVE:
            remaining = end - time.monotonic()
            if remaining <= 0:
                job["wait_expired"] = True
                break
            job = call(port, f"/jobs/{job['id']}/wait?timeout={min(20, remaining)}")
    origin = f"http://127.0.0.1:{port}"
    for item in job.get("items", []):
        item["url"] = origin + item["url"]
    if job.get("archive_url"):
        job["archive_url"] = origin + job["archive_url"]
    if cmd != "get":
        job.pop("lines", None)
    return job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("catalog", "list", "analyze", "validate", "draft", "run", "get", "wait", "start", "cancel"):
        sub = commands.add_parser(cmd)
        if cmd in ("analyze", "validate", "draft", "run"):
            sub.add_argument("file", help="UTF-8 JSON or text file, - for stdin")
            group = sub.add_mutually_exclusive_group()
            for key in (("character",) if cmd == "analyze" else ("character", "voice", "v2")):
                group.add_argument("--" + key, help="Use this source for each non-empty text line")
            if cmd not in ("validate", "analyze"):
                sub.add_argument("--request-id")
        elif cmd not in ("catalog", "list"):
            sub.add_argument("id")
        if cmd in ("run", "wait", "start"):
            sub.add_argument("--timeout", type=int, default=300, help="Seconds to wait, 0 returns immediately")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or getattr(args, "timeout", 0) < 0:
        parser.error("端口应为 1–65535，等待时间不能为负。")
    try:
        result = execute(args)
    except (ValueError, OSError, HTTPException) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    if result.get("wait_expired"):
        return 2
    return int(result.get("status") == "failed")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
