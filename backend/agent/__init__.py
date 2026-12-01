"""Agent 层：LangChain 聊天、HITL 闸门、报告生成和 tracing。

导出采用懒加载，这样导入 ``backend.agent.hitl``（例如离线 eval）时不会把
LangChain 或 LLM 客户端一起拖进来。
"""

__all__ = ["SlimTrackAgent", "LLM_UNAVAILABLE", "LLM_NOT_CONFIGURED"]


def __getattr__(name: str):
    if name in __all__:
        from .chat import LLM_NOT_CONFIGURED, LLM_UNAVAILABLE, SlimTrackAgent

        return {
            "SlimTrackAgent": SlimTrackAgent,
            "LLM_UNAVAILABLE": LLM_UNAVAILABLE,
            "LLM_NOT_CONFIGURED": LLM_NOT_CONFIGURED,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
