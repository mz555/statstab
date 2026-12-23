#!/usr/bin/env python3
"""Create a public-safe #statstab extract from a personal X/Twitter archive.

Accepts an archive ZIP, an extracted archive directory, or a tweets*.js file.
Only public tweet fields needed by the website are written to data/x_statstabs.json.
Never commit the full account archive.
"""
from __future__ import annotations

import argparse
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

STAT = re.compile(r"(?i)(?<!\w)#statstab\b")
LEADING_STAT = re.compile(r"(?is)^\s*#statstab\b")
NUM = re.compile(r"(?is)#statstab\b.{0,60}?#(\d{1,4})\b")
TAG = re.compile(r"(?<!\w)#([\w-]+)", re.UNICODE)
SOCIAL_HOSTS = {"x.com", "twitter.com", "mobile.twitter.com"}


def parse_js(raw: str) -> list[dict]:
    pos = raw.find("=")
    if pos < 0:
        raise ValueError("Could not find the JSON assignment in tweets file")
    payload = raw[pos + 1 :].strip().rstrip(";\n \t")
    data = json.loads(payload)
    if not isinstance(data, list):
        raise ValueError("Expected a list of tweets")
    return data


def archive_members(path: Path) -> list[tuple[str, str]]:
    if path.is_file() and path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if re.search(r"(?:^|/)data/tweets(?:-part\d+)?\.js$", n)]
            if not names:
                names = [n for n in zf.namelist() if re.search(r"(?:^|/)tweets(?:-part\d+)?\.js$", n)]
            if not names:
                raise FileNotFoundError("No tweets.js or tweets-partN.js found in archive")
            return [(n, zf.read(n).decode("utf-8")) for n in sorted(names)]

    if path.is_dir():
        candidates = sorted(path.glob("data/tweets*.js")) or sorted(path.glob("tweets*.js"))
        if not candidates:
            raise FileNotFoundError("No tweets.js or tweets-partN.js found in directory")
        return [(str(p), p.read_text(encoding="utf-8")) for p in candidates]

    if path.is_file():
        return [(str(path), path.read_text(encoding="utf-8"))]

    raise FileNotFoundError(path)


def tweet_obj(item: dict) -> dict:
    value = item.get("tweet") if isinstance(item, dict) else None
    return value if isinstance(value, dict) else item


def is_genuine_statstab(tweet: dict) -> bool:
    text = tweet.get("full_text") or tweet.get("text") or ""
    if not STAT.search(text):
        return False
    if text.lstrip().startswith("RT @"):
        return False
    if tweet.get("in_reply_to_status_id") or tweet.get("in_reply_to_status_id_str"):
        return False
    return bool(NUM.search(text) or LEADING_STAT.search(text))


def created_iso(value: str) -> str:
    parsed = datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def external_links(tweet: dict) -> list[str]:
    out: list[str] = []
    entities = tweet.get("entities") or {}
    for entry in entities.get("urls") or []:
        u = entry.get("expanded_url") or entry.get("url")
        if not u:
            continue
        try:
            host = urlsplit(u).netloc.lower().removeprefix("www.")
        except Exception:
            host = ""
        if host in SOCIAL_HOSTS:
            continue
        if u not in out:
            out.append(u)
    return out


def hashtags(tweet: dict, text: str) -> list[str]:
    entities = tweet.get("entities") or {}
    raw = [h.get("text") for h in entities.get("hashtags") or [] if h.get("text")]
    if not raw:
        raw = TAG.findall(text)
    out: list[str] = []
    seen: set[str] = set()
    for tag in raw:
        if tag.casefold() == "statstab" or tag.isdigit():
            continue
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            out.append(tag)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("archive", type=Path, help="X archive ZIP, extracted directory, or tweets*.js")
    ap.add_argument("--username", default="mzloteanu")
    ap.add_argument("--output", type=Path, default=Path("data/x_statstabs.json"))
    args = ap.parse_args()

    rows: list[dict] = []
    seen: set[str] = set()
    for _, raw in archive_members(args.archive):
        for item in parse_js(raw):
            tweet = tweet_obj(item)
            if not isinstance(tweet, dict) or not is_genuine_statstab(tweet):
                continue
            sid = str(tweet.get("id_str") or tweet.get("id") or "")
            if not sid or sid in seen:
                continue
            seen.add(sid)
            text = tweet.get("full_text") or tweet.get("text") or ""
            created = tweet.get("created_at")
            if not created:
                continue
            rows.append({
                "source_id": sid,
                "url": f"https://x.com/{args.username}/status/{sid}",
                "created_at": created_iso(created),
                "text": text,
                "tags": hashtags(tweet, text),
                "external_links": external_links(tweet),
            })

    rows.sort(key=lambda x: x["created_at"])
    payload = {
        "source": "x_archive_sanitized",
        "username": args.username,
        "count": len(rows),
        "posts": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} #statstab posts to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
