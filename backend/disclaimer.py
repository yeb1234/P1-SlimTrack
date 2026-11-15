"""Disclaimer copy, kept in one place.

Two reasons this is code and not something the model writes:

1. A model that "remembers to add a disclaimer" will, eventually, not. The
   report footer is appended by the server so it cannot be forgotten.
2. Legal/medical wording must not drift between the chat, the report, the MCP
   response and the UI. One source, four consumers.

Grading matters: bolting "not medical advice" onto every reply trains users to
ignore it. The prompt only requires it where the risk is real (see
backend/agent.py), and the full text lives in the report and the UI.
"""

# 运动方案 / 强度建议后使用
DISCLAIMER_EXERCISE = (
    "运动强度请按自身情况调整；如有心血管、关节或代谢疾病，"
    "先跟医生确认这个方案再开始。"
)

# 用户描述症状时使用
DISCLAIMER_MEDICAL = (
    "你提到的这些表现需要医生面诊判断，我无法替代。"
    "建议尽快就医，并把最近的体重和饮食记录一并带给医生。"
)

# 报告固定页脚 —— 由服务端追加，不依赖模型
DISCLAIMER_REPORT = (
    "本报告由 SlimTrack 根据你自行记录的数据生成，仅供健康管理参考，"
    "不构成诊断或治疗建议。涉及用药、慢性病、孕期或出现不适时，"
    "请咨询医生或注册营养师。"
)

# 应用常驻声明（页面页脚 / MCP instructions）
DISCLAIMER_APP = (
    "SlimTrack 提供健康管理参考，不构成医疗建议。"
    "如有疾病、正在用药或处于孕期，请遵医嘱。"
)


def append_report_disclaimer(text: str) -> str:
    """Append the report footer exactly once."""
    body = (text or "").rstrip()
    if DISCLAIMER_REPORT in body:
        return body
    return f"{body}\n\n---\n\n> {DISCLAIMER_REPORT}"
