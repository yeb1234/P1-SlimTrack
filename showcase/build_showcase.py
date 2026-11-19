"""Embed the three recorded MP4s and posters into the single-file showcase."""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path

ROOT = Path(r"C:\ProjectYeb\P1D")
SHOWCASE = ROOT / "showcase"
TEMPLATE = SHOWCASE / "项目演示台.template.html"
OUTPUT = SHOWCASE / "项目演示台.html"


def jpg_for(name: str) -> Path:
    src = SHOWCASE / "posters" / f"{name}.png"
    dst = SHOWCASE / "posters" / f"{name}.jpg"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-q:v", "3", str(dst)],
        check=True,
        capture_output=True,
    )
    return dst


def data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


html = TEMPLATE.read_text(encoding="utf-8")
for i, name in enumerate(("01-dashboard", "02-sleep", "03-report"), start=1):
    html = html.replace(f"__V_0{i}__", data_uri(SHOWCASE / "videos" / f"{name}.mp4", "video/mp4"))
    html = html.replace(f"__P_0{i}__", data_uri(jpg_for(name), "image/jpeg"))

OUTPUT.write_text(html, encoding="utf-8")
print("output", OUTPUT)
print("bytes", OUTPUT.stat().st_size)
