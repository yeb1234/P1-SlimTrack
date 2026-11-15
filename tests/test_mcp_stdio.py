"""Smoke test the real MCP stdio transport.

Spawns `python -m backend.mcp_server`, performs the JSON-RPC handshake a real
client (Claude Desktop / Codex) would perform, and checks the responses.
"""
import json
import queue
import subprocess
import sys
import threading
import time

PY = sys.executable
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def main():
    proc = subprocess.Popen(
        [PY, "-m", "backend.mcp_server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", bufsize=1,
    )
    lines: "queue.Queue[str]" = queue.Queue()
    threading.Thread(target=lambda: [lines.put(l) for l in proc.stdout], daemon=True).start()

    def send(msg):
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

    def recv(timeout=20):
        return json.loads(lines.get(timeout=timeout))

    try:
        time.sleep(1.0)      # let the server import and bind stdio

        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "slimtrack-smoke", "version": "1.0"},
        }})
        init = recv()
        check("initialize responds", init.get("id") == 1, init)
        info = (init.get("result") or {}).get("serverInfo") or {}
        check("server name reported", "SlimTrack" in info.get("name", ""), info)
        caps = (init.get("result") or {}).get("capabilities") or {}
        check("advertises tools capability", "tools" in caps, caps)

        send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = recv()
        names = [t["name"] for t in (tools.get("result") or {}).get("tools", [])]
        check("tools/list returns 25 tools", len(names) == 25, names)
        check("includes get_daily_context", "get_daily_context" in names, names)

        send({"jsonrpc": "2.0", "id": 3, "method": "resources/templates/list", "params": {}})
        tpl = recv()
        uris = [t["uriTemplate"] for t in (tpl.get("result") or {}).get("resourceTemplates", [])]
        check("resource templates advertised", len(uris) == 6, uris)

        send({"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}})
        prompts = recv()
        pnames = [p["name"] for p in (prompts.get("result") or {}).get("prompts", [])]
        check("prompts advertised", len(pnames) == 4, pnames)

        send({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
            "name": "get_profile", "arguments": {"user_id": "stdio_probe"},
        }})
        called = recv(timeout=30)
        result = called.get("result") or {}
        check("tools/call returns content", bool(result.get("content")), str(called)[:200])
        check("tools/call returns structuredContent",
              bool(result.get("structuredContent")), str(result)[:200])

        send({"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {
            "uri": "slimtrack://health",
        }})
        res = recv()
        contents = (res.get("result") or {}).get("contents") or []
        check("resources/read returns body", bool(contents), str(res)[:200])

    except Exception as exc:
        check(f"stdio handshake completed ({type(exc).__name__})", False, str(exc))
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

    print("\n%s" % ("ALL STDIO CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
