"""用 Demo1 数据集创建（或刷新）`admin` demo 租户。

在应用容器内运行：

    docker exec slimtrack-mcp python scripts/seed_admin_demo.py

环境变量覆盖：
    ADMIN_USERNAME（默认：admin）
    ADMIN_PASSWORD（默认：AdminDemo@2026）
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.auth import authenticate, create_user
from backend.domain.scenarios import load_scenario
from backend.db.storage import get_storage


def main() -> int:
    username = (os.getenv("ADMIN_USERNAME") or "admin").strip().lower()
    password = os.getenv("ADMIN_PASSWORD") or "AdminDemo@2026"
    storage = get_storage()

    credential = storage.users.get_credential(username)
    created = False
    if credential:
        user_id = credential[0]
    else:
        user_id, _token = create_user(username, password)
        created = True

    # 重跑 seed 会替换该租户的 demo 数据，保证账号在实验后仍可复现，
    # 且不影响其他租户。
    result = load_scenario("demo1", user_id)
    storage.users.touch(user_id)

    # 验证对外公布的凭证仍然可用。如果旧 admin 用的是别的密码，
    # 要明确说出来，不能默默承诺能登录。
    login_ok = authenticate(username, password) is not None

    print(json.dumps({
        "username": username,
        "password": password,
        "user_id": user_id,
        "created": created,
        "login_ok": login_ok,
        "demo": result,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
