"""把 seed/data/*.md 灌進 KnowledgeBase 的 earnings-materials 類別。
用法:python seed/seed_kb.py [--kb-url http://localhost:8001]
冪等:重跑即更新既有 entry。

實測筆記(KnowledgeBase backend/app/main.py create_category,2026-08-16):
重複 slug 時回 409(HTTPException(409, ...)),不是 500。ingest 端點對同一
(category, source_key) 重打會走更新分支(見 main.py ingest_knowledge),
故本腳本本身天生冪等,不需額外的 GET 存在性檢查。
"""
import argparse
import os
import sys

import httpx

CATEGORY = {
    "slug": "earnings-materials",
    "name": "法說與財報資料(示意)",
    "description": "research-app 範例文件:虛構公司的法說會重點與財報摘要",
    "ttl_seconds": 60 * 60 * 24 * 365,  # 示意資料,一年
}
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb-url", default="http://localhost:8001")
    kb = ap.parse_args().kb_url.rstrip("/")

    r = httpx.post(f"{kb}/api/knowledge/categories", json=CATEGORY, timeout=30)
    if r.status_code == 201:
        print(f"created category {CATEGORY['slug']}")
    elif r.status_code in (400, 409):
        print(f"category {CATEGORY['slug']} 已存在,略過")
    else:
        r.raise_for_status()

    for fn in sorted(os.listdir(DATA_DIR)):
        if not fn.endswith(".md"):
            continue
        key = fn[:-3]
        with open(os.path.join(DATA_DIR, fn), encoding="utf-8") as f:
            content = f.read()
        title = content.splitlines()[0].lstrip("# ").strip()
        r = httpx.post(f"{kb}/api/knowledge/ingest", json={
            "category": CATEGORY["slug"], "query_text": key,
            "content": content, "title": title,
        }, timeout=30)
        r.raise_for_status()
        print(f"ingested {key} ({len(content)} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
