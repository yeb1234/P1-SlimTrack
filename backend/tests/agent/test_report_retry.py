"""Provider-rate-limit behavior: retry inside the worker, fail as 429 only after
all attempts. Uses fake agent + fake context; no network and no real LLM quota.
"""
import uuid

import backend.agent.report as rs


class FakeRateLimit(Exception):
    status_code = 429


class FakeAgent:
    def __init__(self, fail_times: int):
        self.fail_times = fail_times
        self.calls = 0

    def generate_report(self, prompt, raise_on_error=False):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise FakeRateLimit("429 TPM rate limit exceeded")
        return {"reply": "## 一句话结论\n\n测试报告"}


def main():
    # Import here so the module is loaded in the container's app path.
    import backend.agent.report_context as report_context

    original_get_agent = rs.get_agent
    original_quota = rs.llm_quota
    original_context = report_context.build_report_context
    old_retry = (
        rs.REPORT_RETRY_BASE_SECONDS,
        rs.REPORT_RETRY_MAX_SECONDS,
        rs.REPORT_MAX_ATTEMPTS,
    )
    rs.REPORT_RETRY_BASE_SECONDS = 0.1
    rs.REPORT_RETRY_MAX_SECONDS = 0.2
    rs.REPORT_MAX_ATTEMPTS = 3

    try:
        # Case 1: 429 twice, then success.
        agent = FakeAgent(fail_times=2)
        rs.get_agent = lambda user_id: agent
        rs.llm_quota = lambda user_id: (True, 1, 300)
        report_context.build_report_context = lambda user_id, days=14: "test context"
        result = rs.generate_report(
            f"retry-{uuid.uuid4().hex[:8]}",
            detailed=True,
            wait_seconds=5,
        )
        assert result["status"] == "done", result
        assert result["report"], result
        assert agent.calls == 3, agent.calls
        print("PASS rate_limit_retries_then_success", agent.calls)

        # Case 2: every attempt is 429 -> caller gets a rate-limit error, not a
        # generic 503, and the worker is released for the next job.
        agent = FakeAgent(fail_times=99)
        rs.get_agent = lambda user_id: agent
        try:
            rs.generate_report(
                f"retry-{uuid.uuid4().hex[:8]}",
                detailed=True,
                wait_seconds=5,
            )
            raise AssertionError("expected ReportRateLimited")
        except rs.ReportRateLimited:
            pass
        assert agent.calls == 3, agent.calls
        print("PASS rate_limit_exhausted_is_429", agent.calls)
    finally:
        rs.get_agent = original_get_agent
        rs.llm_quota = original_quota
        report_context.build_report_context = original_context
        (
            rs.REPORT_RETRY_BASE_SECONDS,
            rs.REPORT_RETRY_MAX_SECONDS,
            rs.REPORT_MAX_ATTEMPTS,
        ) = old_retry


if __name__ == "__main__":
    main()
