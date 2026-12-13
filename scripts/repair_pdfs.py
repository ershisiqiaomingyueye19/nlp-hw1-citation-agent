"""重下 pdf_health.json 里被判定为截断的 PDF。

判定标准比旧脚本严格：%PDF 头 + 文件尾有 %%EOF + pypdf 能读出 ≥3 页，三条都过才替换。
下载先落 .tmp，校验通过才覆盖原文件，失败保留原状并写回 pdf_health.json 的 err。
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CITLIST = ROOT / "examples" / "manual" / "citlist"
FULLTEXT = ROOT / "examples" / "manual" / "fulltext"
HEALTH = CITLIST / "pdf_health.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"


def inspect(path: Path) -> tuple[bool, int, str]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        return False, 0, f"read:{exc}"
    if not data.startswith(b"%PDF"):
        return False, 0, "no_pdf_header"
    if b"%%EOF" not in data[-2048:]:
        return False, 0, "no_eof_marker"
    try:
        pages = len(PdfReader(str(path)).pages)
    except Exception as exc:  # noqa: BLE001 - pypdf 抛的异常类型很杂
        return False, 0, f"parse:{type(exc).__name__}"
    if pages < 3:
        return False, pages, f"pages={pages}"
    return True, pages, ""


def fetch(url: str, dest: Path, timeout: int = 120) -> tuple[bool, int, str]:
    tmp = dest.with_suffix(".tmp")
    try:
        with requests.get(url, headers={"User-Agent": UA}, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as fh:
                for chunk in resp.iter_content(1 << 16):
                    fh.write(chunk)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        return False, 0, f"http:{type(exc).__name__}:{exc}"
    ok, pages, err = inspect(tmp)
    if ok:
        tmp.replace(dest)
    else:
        tmp.unlink(missing_ok=True)
    return ok, pages, err


def main() -> None:
    health = json.loads(HEALTH.read_text(encoding="utf-8"))
    downloads = {
        r["file"]: r for r in csv.DictReader((CITLIST / "downloads.csv").open(encoding="utf-8-sig"))
    }
    bad = [h for h in health if h.get("err") or (h.get("pages") or 0) < 3]
    print(f"待重下 {len(bad)} 篇")
    fixed = still = 0
    for entry in bad:
        name = entry["file"]
        row = downloads.get(name, {})
        url = row.get("pdfUrl", "")
        if not url:
            print(f"- {name}: 无下载地址，跳过")
            still += 1
            continue
        ok, pages, err = fetch(url, FULLTEXT / name)
        if ok:
            entry.update({"pages": pages, "err": "", "has_eof": True, "bytes": (FULLTEXT / name).stat().st_size})
            entry["kb"] = entry["bytes"] // 1024
            fixed += 1
            print(f"+ {name}: {pages} 页，已修复")
        else:
            entry.update({"pages": pages, "err": err or "unknown"})
            still += 1
            print(f"- {name}: {err}")
        time.sleep(1.5)
    HEALTH.write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"修复 {fixed} 篇，仍不可用 {still} 篇")


if __name__ == "__main__":
    main()