"""Unit tests for the Bailian WebSearch gate and response normalization.

These do not call the network; the live MCP path is exercised separately with
the real key in the demo environment.
"""

import json

from backend.agent.search import (
    _parse_payload,
    extract_search_query,
    public_sources,
    should_use_web_search,
)


def test_record_checkins_do_not_search():
    assert not should_use_web_search("今天中午吃了牛肉面")
    assert not should_use_web_search("我今天体重 78.6kg")
    assert not should_use_web_search("昨晚睡了 7 小时，帮我记录")


def test_external_fact_questions_trigger_search():
    assert should_use_web_search("查一下 2026 年最新减重研究")
    assert should_use_web_search("帮我搜索今天的空气质量")
    assert should_use_web_search("最近有什么减重药新闻")


def test_extract_query_removes_system_note():
    text = "[系统：已记录体重 78.6kg]\n查一下最新减重研究"
    assert extract_search_query(text) == "查一下最新减重研究"


def test_parse_payload_keeps_http_sources_only():
    payload = {
        "pages": [
            {"title": "A", "url": "https://example.com/a", "snippet": "a"},
            {"title": "B", "url": "javascript:alert(1)", "snippet": "b"},
            {"title": "C", "url": "https://example.com/a", "snippet": "duplicate"},
        ]
    }
    sources = _parse_payload(json.dumps(payload))
    assert [s["title"] for s in sources] == ["A"]
    assert sources[0]["url"] == "https://example.com/a"


def test_public_sources_hides_snippet_and_limits():
    sources = [
        {"title": "A", "url": "https://example.com/a", "hostname": "example.com", "snippet": "secret"},
        {"title": "B", "url": "javascript:alert(1)", "hostname": "", "snippet": "x"},
    ]
    public = public_sources(sources)
    assert len(public) == 1
    assert "snippet" not in public[0]
