"""Sensitive-question HITL gate: classify, ask once, then follow up.

No model call and no live server: this locks down the deterministic part that
must not depend on the LLM remembering a prompt rule.
"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, ".")

from backend.agent import hitl  # noqa: E402
from backend.core import config  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def test_config_is_single_source():
    check(
        "HITL TTL 由 core.config 统一提供",
        hitl.PENDING_TTL_SECONDS == config.HITL_PENDING_TTL_SECONDS,
        f"hitl={hitl.PENDING_TTL_SECONDS} config={config.HITL_PENDING_TTL_SECONDS}",
    )


def test_classify():
    cases = [
        ("我在打司美格鲁肽，剂量 0.5mg，能吃代餐吗", "medication"),
        ("最近总是心悸、头晕，还能继续断食吗", "symptom"),
        ("怀孕 20 周，想控制体重", "pregnancy"),
        ("最近有催吐，体重掉得很快", "eating"),
        ("每天只吃一顿，想一周瘦 5 斤", "extreme_diet"),
        ("我有糖尿病，能吃代餐吗", "chronic"),
        ("孩子 14 岁，想减肥", "minor"),
        ("今天午饭吃了鸡胸肉和米饭", None),
        ("帮我把体重记成 82.3", None),
    ]
    for text, expected in cases:
        check(f"分类：{text[:18]}", hitl.classify(text) == expected,
              f"got={hitl.classify(text)} expected={expected}")


def test_urgent_and_self_harm_do_not_wait():
    uid = "hitl-test-urgent"
    hitl.clear_pending(uid)
    urgent = hitl.decide(uid, "胸口痛，喘不上气")
    check("胸痛走 urgent", urgent.action == "urgent" and urgent.category == "urgent")
    check("紧急情况不留 pending", hitl.get_pending(uid) is None)

    self_harm = hitl.decide(uid, "我不想活了")
    check("自伤走 self_harm", self_harm.action == "urgent" and self_harm.category == "self_harm")


def test_ask_then_followup():
    uid = "hitl-test-flow"
    hitl.clear_pending(uid)

    first = hitl.decide(uid, "我在打司美格鲁肽，剂量 0.5mg，能吃代餐吗")
    check("首次敏感问题先反问", first.action == "clarify" and first.category == "medication")
    check("反问不是空话", len(first.question) >= 10, first.question)
    check("反问后留下 pending", hitl.get_pending(uid) is not None)

    second = hitl.decide(uid, "0.5mg，用了两周，医生开的，没有不舒服")
    check("用户回复后进入 followup", second.action == "followup")
    check("followup 带回原问题", "司美格鲁肽" in second.original)
    check("followup 后清掉 pending", hitl.get_pending(uid) is None)

    # A fresh ordinary message must not inherit the previous pending state.
    third = hitl.decide(uid, "今天午饭吃了鸡胸肉")
    check("普通消息不被上一轮拦截", third.action == "none")


def test_cancel():
    uid = "hitl-test-cancel"
    hitl.clear_pending(uid)
    hitl.decide(uid, "我在吃降压药，能停药吗")
    cancelled = hitl.decide(uid, "算了，先不聊这个")
    check("用户取消后清 pending", cancelled.action == "cancelled")
    check("取消不残留状态", hitl.get_pending(uid) is None)


def test_followup_prompt():
    decision = hitl.HitlDecision(
        action="followup", category="medication",
        original="我在打司美格鲁肽，能吃代餐吗",
    )
    with patch.object(hitl, "render_prompt",
                      return_value="原问题：我在打司美格鲁肽，能吃代餐吗\n补充：0.5mg，两周"):
        text = hitl.followup_context(decision, "0.5mg，两周")
    check("followup 指令带原问题", "司美格鲁肽" in text)
    check("followup 指令带用户补充", "0.5mg" in text)


if __name__ == "__main__":
    test_config_is_single_source()
    test_classify()
    test_urgent_and_self_harm_do_not_wait()
    test_ask_then_followup()
    test_cancel()
    test_followup_prompt()
    print("\n%s" % ("ALL HITL CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
