#!/usr/bin/env python3
"""Build corpus/index.json and corpus/posts.md from corpus/raw (see fetch_corpus.py).

Committed output keeps metadata, links and a short excerpt per post. The full
text of X Articles and linked pages stays in corpus/raw/ (gitignored); our own
distillation of them lives in knowledge/.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "corpus" / "raw"
EXCERPT = 280


def excerpt(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= EXCERPT else text[: EXCERPT - 1].rsplit(" ", 1)[0] + " …"


def main() -> int:
    ix = json.loads((RAW / "index.json").read_text())
    topics = yaml.safe_load((ROOT / "corpus" / "topics.yml").read_text())
    rows = []
    for kind, posts in (("own", ix["own"]), ("mention", ix["mentions"])):
        for p in posts:
            rec = json.loads((RAW / "posts" / f"{p['i']}.json").read_text())
            art = rec.get("article") or {}
            rows.append({
                "id": rec["id"], "kind": kind, "author": rec["author"]["username"],
                "date": rec["created_at"][:10], "url": rec["url"],
                "article_title": (art.get("title") or "").strip() or None,
                "topics": topics.get(rec["id"], []) if kind == "own" else ["mention"],
                "metrics": {k: rec["metrics"].get(k) for k in ("views", "likes", "reposts", "replies", "bookmarks")},
                "links": [l["url"] for l in rec.get("linked") or []],
                "excerpt": excerpt(rec.get("text_display") or rec["text"]),
            })
    rows.sort(key=lambda r: r["date"])
    missing = [r["id"] for r in rows if r["kind"] == "own" and not r["topics"]]
    if missing:
        print("untagged posts (add to corpus/topics.yml):", *missing, file=sys.stderr)
        return 1
    (ROOT / "corpus" / "index.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n")

    out = ["# Addy Osmani on X — post index", "",
           f"{sum(r['kind'] == 'own' for r in rows)} posts by @addyosmani and "
           f"{sum(r['kind'] == 'mention' for r in rows)} mention(s), {rows[0]['date']} → {rows[-1]['date']}.",
           "Excerpts are the first ≤280 characters, quoted for reference with a link to the original. "
           "X Articles are listed by title; their content is distilled in our own words in `knowledge/`. "
           "Run `python scripts/fetch_corpus.py` to download the full text locally.", "",
           "| Date | Topics | Post | Views |", "|---|---|---|---:|"]
    for r in rows:
        label = f"**[Article] {r['article_title']}**" if r["article_title"] else r["excerpt"].replace("|", "\\|")
        who = "" if r["kind"] == "own" else f"@{r['author']}: "
        out.append(f"| {r['date']} | {', '.join(r['topics'])} | {who}{label} [↗]({r['url']}) `{r['id']}` | "
                   f"{r['metrics']['views'] or ''} |")
    (ROOT / "corpus" / "posts.md").write_text("\n".join(out) + "\n")

    links = {}
    for r in rows:
        for u in r["links"]:
            if any(h in u for h in ("x.com/", "twitter.com/", "linkedin.com/", "://implementation-notes.md")):
                continue
            links.setdefault(u, []).append(r["id"])
    titles = {}
    for f in (RAW / "web").glob("*.json"):
        d = json.loads(f.read_text())
        titles[d["url"]] = d.get("title") or ""
    src = ["# Resources Addy linked", "", "Pages linked from the posts above (first-hop only), with the posts that link them.", ""]
    for u in sorted(links, key=lambda u: (titles.get(u, u)).lower()):
        src.append(f"- [{titles.get(u) or u}]({u}) — " + ", ".join(f"`{i}`" for i in links[u]))
    (ROOT / "corpus" / "sources.md").write_text("\n".join(src) + "\n")
    print(f"{len(rows)} posts, {len(links)} linked pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
