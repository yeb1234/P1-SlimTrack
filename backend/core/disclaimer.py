"""免责声明文案，统一放在一处。

为什么它是代码而不是让模型写：

1. 一个“记得加免责声明”的模型，迟早会忘。报告页脚由服务端追加，忘不了。
2. 法律/医疗措辞不能在聊天、报告、MCP 响应和 UI 之间漂移。一个源，四个
   消费方。

分寸很重要：每句回复都硬贴“非医疗建议”会让用户直接忽略它。提示词只在
风险真实存在时要求（见 backend/agent.py），完整文本放在报告和 UI。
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
    """只追加一次报告页脚。"""
    body = (text or "").rstrip()
    if DISCLAIMER_REPORT in body:
        return body
    return f"{body}\n\n---\n\n> {DISCLAIMER_REPORT}"
