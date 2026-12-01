"""Conversation log tests.

The old implementation stored history inside the profile JSONB and rewrote the
whole array on every message, so concurrent turns overwrote each other. These
tests pin down the new behaviour: append-only, lossless under concurrency,
trimmed, and backwards compatible with the legacy field.
"""
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, ".")

from backend.db.profiles import (  # noqa: E402
    CONVERSATION_KEEP, add_conversation_entry, get_conversation_history,
    get_profile, save_profile,
)
from backend.db.storage import get_storage  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def new_uid(tag: str) -> str:
    return f"conv_{tag}_{uuid.uuid4().hex[:6]}"


def test_concurrent_appends():
    uid = new_uid("conc")
    n = 20

    def write(i):
        add_conversation_entry(uid, "user", f"msg-{i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(n)))

    got = get_conversation_history(uid, limit=100)
    check("no message lost under concurrency", len(got) == n, f"stored={len(got)}")
    check("all payloads distinct", len({g["content"] for g in got}) == n)
    check("entries carry role/time", all(g.get("role") == "user" and g.get("time") for g in got))


def test_ordering():
    uid = new_uid("order")
    for i in range(3):
        add_conversation_entry(uid, "user", f"seq-{i}")
    got = get_conversation_history(uid, limit=10)
    check("returns oldest first",
          [g["content"] for g in got] == ["seq-0", "seq-1", "seq-2"],
          [g["content"] for g in got])

    tail = get_conversation_history(uid, limit=2)
    check("limit returns the newest slice",
          [g["content"] for g in tail] == ["seq-1", "seq-2"], [g["content"] for g in tail])


def test_trim():
    uid = new_uid("trim")
    total = CONVERSATION_KEEP + 5
    for i in range(total):
        add_conversation_entry(uid, "user", f"t-{i}")
    got = get_conversation_history(uid, limit=200)
    check(f"trim keeps {CONVERSATION_KEEP}", len(got) == CONVERSATION_KEEP, len(got))
    check("trim drops the oldest", got[0]["content"] != "t-0", got[0]["content"])
    check("trim keeps the newest", got[-1]["content"] == f"t-{total - 1}", got[-1]["content"])


def test_legacy_migration():
    uid = new_uid("mig")
    save_profile(uid, {"conversation_history": [
        {"role": "user", "content": "旧消息一"},
        {"role": "assistant", "content": "旧回复一"},
    ]})

    add_conversation_entry(uid, "user", "新消息")

    got = get_conversation_history(uid, limit=10)
    contents = [g["content"] for g in got]
    check("legacy entries migrated", "旧消息一" in contents and "旧回复一" in contents, contents)
    check("new message appended after legacy", contents[-1] == "新消息", contents)
    check("legacy field cleared",
          not (get_profile(uid).get("conversation_history") or []),
          get_profile(uid).get("conversation_history"))


def test_clear():
    uid = new_uid("clear")
    add_conversation_entry(uid, "user", "to be removed")
    get_storage().conversations.clear(uid)
    check("clear empties the log", get_conversation_history(uid, limit=10) == [])


if __name__ == "__main__":
    test_concurrent_appends()
    test_ordering()
    test_trim()
    test_legacy_migration()
    test_clear()
    print("\n%s" % ("ALL CONVERSATION CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
