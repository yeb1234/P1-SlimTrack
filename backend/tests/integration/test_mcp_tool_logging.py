"""MCP tool-call and LLM-call logging behaviour.

Guards the observability line, not business behaviour:

- every registered MCP tool routes through the instrumented ToolManager entry;
- each tool call emits one `mcp_tool=` line with tool name, status, duration,
  tenant id and a redacted argument summary;
- each LLM invoke emits one `llm_call=` line with model, user_id, duration and
  token counts (recorded `unknown` when the provider reports no usage).

Backend address comes from `SLIMTRACK_BASE_URL` (default http://127.0.0.1:12401)
so the suite can point at the container, the test stack or a local run. The log
file path comes from `SLIMTRACK_LOG_FILE` (default ./logs/app.log); missing or
empty lines there are reported as SKIP, not FAIL, because this process only
captures its own in-process records.

Usage:
    python backend/tests/integration/test_mcp_tool_logging.py
    SLIMTRACK_BASE_URL=http://127.0.0.1:12401 python backend/tests/integration/test_mcp_tool_logging.py
"""

import asyncio
import json
import logging
import os
import sys
import time
import uuid

sys.path.insert(0, ".")

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401").rstrip("/")
LOG_FILE = os.getenv("SLIMTRACK_LOG_FILE", "./logs/app.log")
# Opt into a real /chat probe: the live model costs quota and can be rate
# limited, so the default path only checks the log format.
LLM_PROBE = os.getenv("SLIMTRACK_LLM_PROBE", "").lower() in ("1", "true", "yes")

FAILED = []
_mcp_records: list[logging.LogRecord] = []
_agent_records: list[logging.LogRecord] = []


class _Capture(logging.Handler):
    def __init__(self, sink: list[logging.LogRecord]):
        super().__init__()
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        self._sink.append(record)


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


async def call_tool(mcp, name, **args):
    result = await mcp.call_tool(name, args)
    if isinstance(result, tuple):
        return result[1]
    return result


async def test_registry_coverage(mcp):
    """All registered tools sit behind the instrumented entry; count == 28."""
    tools = await mcp.list_tools()
    check("registered tool count == 28", len(tools) == 28, str(len(tools)))

    manager = mcp._tool_manager
    check("ToolManager entry is instrumented",
          getattr(manager, "_slimtrack_logging", False) is True,
          getattr(manager, "_slimtrack_logging", None))

    # Every tool the manager knows about goes through the same wrapped entry,
    # so coverage is the registered set, not a hand-picked subset.
    names = sorted(t.name for t in tools)
    check("tools listed without duplicates", len(names) == len(set(names)), names)
    return names


async def test_mcp_tool_lines(mcp):
    """Three different tools each produce a complete mcp_tool= record."""
    mcp_logger = logging.getLogger("slimtrack.mcp")
    mcp_logger.addHandler(_Capture(_mcp_records))
    mcp_logger.setLevel(logging.INFO)

    uid = "logprobe_" + uuid.uuid4().hex[:6]
    cases = [
        ("get_profile", {"user_id": uid}),
        ("lookup_food", {"query": "鸡胸肉"}),
        ("get_weight_recommendation",
         {"height": 176, "weight": 78.6, "age": 34}),
    ]
    for name, args in cases:
        try:
            await call_tool(mcp, name, **args)
        except Exception as exc:
            # A tool failure must still leave an error mcp_tool= line; the
            # assertion below covers that path too.
            print(f"note: {name} raised {type(exc).__name__} (checked on the log line)")

    by_tool: dict[str, logging.LogRecord] = {}
    for rec in _mcp_records:
        msg = rec.getMessage()
        if "mcp_tool=" in msg:
            by_tool[getattr(rec, "tool", "?")] = rec

    for name, _args in cases:
        rec = by_tool.get(name)
        check(f"{name} emitted an mcp_tool= line", rec is not None,
              [r.getMessage() for r in _mcp_records])
        if rec is None:
            continue
        check(f"{name} status recorded",
              getattr(rec, "status", "") in ("ok", "error"),
              getattr(rec, "status", None))
        check(f"{name} duration_ms recorded",
              getattr(rec, "duration_ms", None) is not None,
              getattr(rec, "duration_ms", None))
        check(f"{name} user_id recorded",
              getattr(rec, "user_id", None) is not None,
              getattr(rec, "user_id", None))
        check(f"{name} args summary present",
              getattr(rec, "arg_summary", None) is not None,
              getattr(rec, "arg_summary", None))

    # No secret field name may survive into the summary.
    leaked = [r.getMessage() for r in _mcp_records
              if any(k in r.getMessage() for k in ("password=", "token=", "authorization="))]
    check("no secret material in tool log summary", not leaked, leaked)


def test_llm_call_format():
    """The llm_call= record carries every documented field (format-only)."""
    from backend.core.logging import JsonFormatter, TextFormatter

    class _FakeResponse:
        usage_metadata = {"input_tokens": 120, "output_tokens": 48}
        response_metadata = {}

    from backend.agent.chat import _extract_usage
    prompt, completion = _extract_usage(_FakeResponse())
    check("usage extracted from usage_metadata",
          (prompt, completion) == (120, 48), (prompt, completion))

    record = logging.LogRecord(
        name="slimtrack.agent", level=logging.INFO, pathname=__file__, lineno=1,
        msg="llm_call= status=ok model=deepseek-flash user_id=probe "
            "duration_ms=213.4 prompt_tokens=120 completion_tokens=48",
        args=(), exc_info=None,
    )
    record.model = "deepseek-flash"
    record.user_id = "probe"
    record.duration_ms = 213.4
    record.status = "ok"
    record.prompt_tokens = 120
    record.completion_tokens = 48

    json_line = JsonFormatter().format(record)
    parsed = json.loads(json_line)
    for field in ("model", "user_id", "duration_ms", "status",
                  "prompt_tokens", "completion_tokens"):
        check(f"JSON llm_call carries {field}", field in parsed, json_line)

    text_line = TextFormatter().format(record)
    check("text llm_call line greppable", "llm_call" in text_line, text_line)
    for field in ("model=", "user_id=", "duration_ms=", "status=",
                   "prompt_tokens=", "completion_tokens="):
        check(f"text line carries {field}", field in text_line, text_line)

    # Unknown usage must stay unknown, not become 0 or a fabricated number.
    class _NoUsage:
        usage_metadata = {}
        response_metadata = {}

    p2, c2 = _extract_usage(_NoUsage())
    check("missing usage recorded as unknown",
          p2 == "unknown" and c2 == "unknown", (p2, c2))


def test_log_file_lines():
    """If a log file is configured, validate the lines already on disk."""
    if not os.getenv("LOG_FILE", "").strip():
        print("SKIP log file not configured")
        return
    if not os.path.exists(LOG_FILE):
        print(f"SKIP log file not present: {LOG_FILE}")
        return
    with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()

    mcp_lines = [l for l in lines if "mcp_tool=" in l]
    llm_lines = [l for l in lines if "llm_call=" in l]
    check("log file has at least one mcp_tool= line", len(mcp_lines) >= 1,
          f"{len(mcp_lines)} in {LOG_FILE}")
    for line in mcp_lines[:5]:
        for field in ("status=", "duration_ms=", "user_id="):
            check(f"mcp_tool line contains {field}", field in line, line.strip())
    if llm_lines:
        for line in llm_lines[:5]:
            for field in ("status=", "model=", "prompt_tokens=", "completion_tokens="):
                check(f"llm_call line contains {field}", field in line, line.strip())
    else:
        print(f"SKIP no llm_call= line yet in {LOG_FILE} (run a live /chat)")


async def test_live_llm_probe():
    """Optional: hit /chat and check the agent logger emitted an llm_call line."""
    if not LLM_PROBE:
        print("SKIP live /chat probe (set SLIMTRACK_LLM_PROBE=1 to enable)")
        return
    import urllib.error
    import urllib.request

    agent_logger = logging.getLogger("slimtrack.agent")
    agent_logger.addHandler(_Capture(_agent_records))
    agent_logger.setLevel(logging.INFO)

    uid = "llmprobe_" + uuid.uuid4().hex[:6]
    body = json.dumps({"user_id": uid, "message": "你好"}).encode()
    request = urllib.request.Request(
        BASE + "/chat", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        print(f"note: /chat returned {exc.code}")
    except Exception as exc:
        print(f"note: /chat unreachable: {exc!r}")

    llm_records = [r for r in _agent_records if "llm_call=" in r.getMessage()]
    check("live /chat emitted an llm_call= line", len(llm_records) >= 1,
          [r.getMessage() for r in _agent_records])
    if llm_records:
        rec = llm_records[-1]
        for field in ("model", "status", "user_id", "duration_ms",
                      "prompt_tokens", "completion_tokens"):
            check(f"llm_call record carries {field}",
                  getattr(rec, field, None) is not None, getattr(rec, field, None))


def _looks_jsonrpc(line: str) -> bool:
    """A stdout frame must parse as a JSON-RPC object; no log text allowed."""
    try:
        obj = json.loads(line)
        return isinstance(obj, dict) and obj.get("jsonrpc") == "2.0"
    except Exception:
        return False


def test_stdio_log_routing():
    """In stdio mode: stdout stays pure JSON-RPC, logs go to stderr (+file).

    Hard acceptance check: a stdio client parses stdout line by line. Any log
    text on stdout breaks the protocol, so this assertion is not relaxed even
    if stderr capture misses a line.
    """
    import queue
    import subprocess
    import threading

    if os.getenv("SLIMTRACK_RUN_STDIO", "1") != "1":
        print("SKIP stdio routing (SLIMTRACK_RUN_STDIO=0)")
        return

    env = os.environ.copy()
    env["PYTHONPATH"] = os.getcwd()
    proc = subprocess.Popen(
        [sys.executable, "-m", "backend.mcp_server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", bufsize=1, cwd=os.getcwd(), env=env,
    )
    out_q: "queue.Queue[str]" = queue.Queue()
    err_q: "queue.Queue[str]" = queue.Queue()
    threading.Thread(
        target=lambda: [out_q.put(l) for l in proc.stdout], daemon=True
    ).start()
    threading.Thread(
        target=lambda: [err_q.put(l) for l in proc.stderr], daemon=True
    ).start()

    def send(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv(q, timeout=20):
        return q.get(timeout=timeout)

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "log-routing-probe", "version": "1"},
        }})
        init = json.loads(recv(out_q))
        check("stdio initialize is JSON-RPC", init.get("jsonrpc") == "2.0", init)

        send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "get_profile", "arguments": {"user_id": "stdio_probe"},
        }})
        call = json.loads(recv(out_q, 30))
        check("stdio tools/call is JSON-RPC", call.get("jsonrpc") == "2.0", call)

        time.sleep(0.5)  # let stderr flush
        stderr_lines = []
        while not err_q.empty():
            stderr_lines.append(err_q.get_nowait().rstrip("\n"))
        remaining_out = []
        while not out_q.empty():
            remaining_out.append(out_q.get_nowait().rstrip("\n"))

        # (a) stdout purity: every frame parses as JSON-RPC and carries no log
        # marker. This is the hard acceptance check.
        stdout_frames = [json.dumps(init), json.dumps(call)] + remaining_out
        for frame in stdout_frames:
            check("stdout frame is JSON-RPC", _looks_jsonrpc(frame), frame[:120])
        leaked = [l for l in remaining_out
                  if "mcp_tool=" in l or "llm_call=" in l]
        check("stdout carries no log text", not leaked, leaked[:3])

        # (b) stderr carries the instrumented tool line with its fields.
        tool_lines = [l for l in stderr_lines if "mcp_tool=" in l]
        check("stderr has an mcp_tool= line", bool(tool_lines),
              stderr_lines[-5:])
        if tool_lines:
            line = tool_lines[-1]
            for field in ("name=", "status=", "duration_ms=", "user_id="):
                check(f"stderr mcp_tool carries {field}", field in line, line)

        # (c) when a log file is configured, the audit line lands there too.
        # A stale ./logs/app.log from an earlier run is not evidence that this
        # stdio child was configured to write a file; only LOG_FILE is.
        if os.getenv("LOG_FILE", "").strip():
            time.sleep(0.3)
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as fh:
                on_disk = fh.readlines()
            check("log file carries an mcp_tool= line",
                  any("mcp_tool=" in l for l in on_disk[-200:]), LOG_FILE)
        else:
            print("SKIP log file assertion (LOG_FILE not configured)")
    except Exception as exc:
        check(f"stdio routing run completed ({type(exc).__name__})", False, str(exc))
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


async def main():
    print(f"base={BASE} log_file={LOG_FILE} llm_probe={LLM_PROBE}\n")
    from backend.mcp_server import mcp

    await test_registry_coverage(mcp)
    await test_mcp_tool_lines(mcp)
    test_llm_call_format()
    test_log_file_lines()
    test_stdio_log_routing()
    await test_live_llm_probe()

    print("\n%s" % ("ALL MCP/LLM LOGGING CHECKS PASSED"
                    if not FAILED else f"FAILED: {FAILED}"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
