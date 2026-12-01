"""SlimTrack 产品版本的唯一事实源。

产品版本与 API 路由版本（`/api/v1`、`/api/v2`）以及 Alembic/内容版本相互
独立。发布流程见 ``docs/engineering/VERSIONING.md``。
"""

APP_NAME = "SlimTrack"
API_VERSION = "v2"

# 只放一处：backend.main、/version 和发布脚本都读它。
__version__ = "1.3.0"
APP_VERSION = __version__


def version_info() -> dict:
    """返回 ``GET /version`` 使用的机器可读版本 payload。"""
    return {
        "service": APP_NAME,
        "version": __version__,
        "api": API_VERSION,
    }
