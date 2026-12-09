#!/usr/bin/env python3
"""Rebuild the full Addy Osmani corpus locally from the xnews backup archive.

The repo commits only an index, short excerpts and our own distillation. Full
post text, X Articles and linked pages are fetched into corpus/raw/ (gitignored)
so you can re-check any claim in knowledge/ against the source.

    python scripts/fetch_corpus.py              # posts by @addyosmani + posts mentioning him
    python scripts/fetch_corpus.py --no-linked  # skip linked web pages / quoted posts

Source: https://xnews-opal.vercel.app/#/people/addyosmani (backup mirror of X).
Stdlib only. Re-running skips files that already exist.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://xnews-opal.vercel.app"
HANDLE = "addyosmani"
UA = {"User-Agent": "addyflow-corpus-fetch/1.0"}


def get_json(url: str, retries: int = 4):
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except (urllib.error.URLError, TimeoutError) as e:
            err = e
        time.sleep(2 ** i)
    raise RuntimeError(f"{url}: {err}")


def save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "corpus" / "raw"))
    ap.add_argument("--no-linked", action="store_true")
    a = ap.parse_args(argv)
    out = Path(a.out)

    posts = get_json(f"{BASE}/data/posts.json")
    mine = [p for p in posts if p["u"].lower() == HANDLE]
    mentions = [p for p in posts if p["u"].lower() != HANDLE and f"@{HANDLE}" in p.get("x", "").lower()]
    save(out / "index.json", {"own": mine, "mentions": mentions})
    print(f"{len(mine)} own posts, {len(mentions)} mentions")

    linked: list[dict] = []
    for p in mine + mentions:
        dst = out / "posts" / f"{p['i']}.json"
        if not dst.exists():
            rec = get_json(f"{BASE}/archive/posts/{p['m']}/{p['i']}.json")
            if rec is None:
                print(f"  missing archive record {p['i']}", file=sys.stderr)
                continue
            save(dst, rec)
        linked += json.loads(dst.read_text()).get("linked") or []

    if not a.no_linked:
        for l in linked:
            if l.get("kind") == "web":
                dst, url = out / "web" / f"{l['key']}.json", f"{BASE}/archive/web/{l['key']}.json"
            elif l.get("kind") == "x" and l.get("m"):
                dst, url = out / "linked_posts" / f"{l['id']}.json", f"{BASE}/archive/posts/{l['m']}/{l['id']}.json"
            else:
                continue
            if not dst.exists():
                rec = get_json(url)
                if rec is not None:
                    save(dst, rec)
    n = sum(1 for _ in out.rglob("*.json"))
    print(f"wrote {n} files under {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
