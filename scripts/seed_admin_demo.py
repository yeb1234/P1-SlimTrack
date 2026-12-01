"""Create (or refresh) the `admin` demo tenant with the Demo1 dataset.

Run inside the app container:

    docker exec slimtrack-mcp python scripts/seed_admin_demo.py

Environment overrides:
    ADMIN_USERNAME (default: admin)
    ADMIN_PASSWORD (default: AdminDemo@2026)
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

    # Re-running the seed replaces this tenant's demo data, which keeps the
    # account reproducible after experiments without touching other tenants.
    result = load_scenario("demo1", user_id)
    storage.users.touch(user_id)

    # Verify the advertised credential still works. If an older admin existed
    # with a different password, say so instead of silently promising login.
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
