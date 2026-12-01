"""Agent layer: LangChain chat, HITL gate, report generation and tracing.

Exports are lazy so importing ``backend.agent.hitl`` (for example from an
offline eval) does not pull in LangChain or the LLM client.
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
