"""The product version has one source of truth and a deploy smoke endpoint."""

import re
import sys

sys.path.insert(0, ".")

from fastapi.testclient import TestClient

from backend.main import app
from backend.version import APP_VERSION, version_info

client = TestClient(app)
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def test_version_format():
    assert SEMVER.match(APP_VERSION), APP_VERSION
    print("PASS version format:", APP_VERSION)


def test_version_endpoint():
    r = client.get("/version")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == version_info(), body
    assert body["version"] == APP_VERSION
    assert body["api"] == "v2"
    print("PASS /version:", body)


if __name__ == "__main__":
    test_version_format()
    test_version_endpoint()
    print("\nALL VERSION TESTS PASSED")
