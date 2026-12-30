import json
import os
import re
from datetime import datetime, timedelta, timezone
import requests

KST = timezone(timedelta(hours=9))
EXPORT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "api", "export.json")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

CATEGORY_RULES = [
    ("항공·물류", ["aviation", "airline", "aircraft", "airport", "flight", "cargo", "freight", "logistics", "supply-chain", "ads-b", "opensky", "iata", "shipping", "uav", "drone"]),
    ("에이전트", ["agent", "multi-agent", "autonomous", "mcp", "claude", "openclaw", "codex", "crew", "swarm", "workflow", "orca"]),
    ("LLM·RAG", ["llm", "rag", "embedding", "vector", "llama", "qwen", "gemini", "openai", "gpt", "inference", "vllm", "fine-tun", "brain"]),
    ("브라우저·자동화", ["browser", "playwright", "puppeteer", "selenium", "webdriver", "headless", "scraper", "scraping", "web-scraping", "crawler", "crawl", re.compile(r"(?<![a-z0-9])cdp(?![a-z0-9])")]),
    ("영상·미디어", ["video", "audio", "tts", "voice", "whisper", "speech", "image", "diffusion", "comfy", "sora", "media", "hyperframes", "heygen"]),
    ("디자인·3D", ["ui", "design", "css", "tailwind", "figma", "3d", "three", "canvas", "diagram", "chart", "svg", "astryx"]),
    ("도구·자동화", ["cli", "automation", "terminal", "shell", "devtools", "proxy"]),
    ("교육·로드맵", ["awesome", "roadmap", "learn", "tutorial", "course", "guide", "book", "interview", "cheatsheet"]),
]

NSFW_KEYWORDS = [
    "hentai", "porn", "nsfw", "nude", "xxx", "erotic", "onlyfans",
    "adult-only", "sex-cam",
    # "jav" must be a standalone token: a raw substring check also matched "java"/"javascript"
    # and wrongly dropped normal JS/Java repos (microsoft/playwright, puppeteer/puppeteer,
    # freeCodeCamp, storybook, immich, ...). Brand stems below still catch the old substring hits.
    re.compile(r"(?<![a-z])jav(?![a-z])"),
    "javhd", "javbus", "javlibrary", "javdb", "javmost", "javfree", "javtube",
    "av-idol", "gambling", "casino",
    "keygen", "crack-tool", "pirate-bay", "色情", "成人", "av女优",
]

FEATURED_REPOS = [
    "stablyai/orca",
    "heygen-com/hyperframes",
    "meta/astryx",
    "facebookresearch/universal-brain",
    "facebookresearch/loopmap",
]


def gh_headers(extra=None):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "GitRadar-Actions/2.1"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    if extra:
        h.update(extra)
    return h


def is_nsfw_repo(name, desc, topics):
    text = f"{name} {desc} {' '.join(topics or [])}".lower()
    return any((kw.search(text) if hasattr(kw, "search") else kw in text) for kw in NSFW_KEYWORDS)


def classify_repo(name, desc, topics):
    text = f"{name} {desc} {' '.join(topics or [])}".lower()
    for cat, kws in CATEGORY_RULES:
        for kw in kws:
            if (kw.search(text) if hasattr(kw, "search") else kw in text):
                return cat
    return "기타"


def fetch_github_search(query_str, per_page=25, force_cat=None):
    url = "https://api.github.com/search/repositories"
    params = {"q": query_str, "sort": "stars", "order": "desc", "per_page": per_page}
    resp = requests.get(url, params=params, headers=gh_headers(), timeout=12)
    resp.raise_for_status()
    results = []
    for idx, item in enumerate(resp.json().get("items", []), 1):
        full_name = item["full_name"]
        desc = item.get("description") or ""
        topics = item.get("topics") or []
        if is_nsfw_repo(full_name, desc, topics):
            continue
        results.append({
            "rank": idx,
            "repo_name": full_name,
            "owner": item["owner"]["login"],
            "description": desc,
            "language": item.get("language") or "Unknown",
            "stars": item.get("stargazers_count", 0),
            "forks": item.get("forks_count", 0),
            "delta_stars": 0,
            "category": force_cat or classify_repo(full_name, desc, topics),
            "url": item.get("html_url", f"https://github.com/{full_name}"),
            "topics": topics[:5],
        })
    return results


def fetch_repo_detail(full_name):
    resp = requests.get(f"https://api.github.com/repos/{full_name}", headers=gh_headers(), timeout=10)
    if resp.status_code != 200:
        return None
    item = resp.json()
    desc = item.get("description") or ""
    topics = item.get("topics") or []
    return {
        "rank": 0,
        "repo_name": item["full_name"],
        "owner": item["owner"]["login"],
        "description": desc,
        "language": item.get("language") or "Unknown",
        "stars": item.get("stargazers_count", 0),
        "forks": item.get("forks_count", 0),
        "delta_stars": 0,
        "category": classify_repo(item["full_name"], desc, topics),
        "url": item.get("html_url", f"https://github.com/{full_name}"),
        "topics": topics[:5],
    }


def fetch_github_trending(since="daily", lang=""):
    path = f"/{lang}" if lang else ""
    url = f"https://github.com/trending{path}?since={since}"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; GitRadar/2.1)"}, timeout=12)
    resp.raise_for_status()
    articles = re.findall(r'<article class="Box-row">(.*?)</article>', resp.text, re.S)
    results = []
    for idx, block in enumerate(articles[:25], 1):
        m_repo = re.search(r'<h2[^>]*>.*?href="/([^"]+)"', block, re.S)
        if not m_repo:
            continue
        full_name = m_repo.group(1).strip()
        m_desc = re.search(r'<p class="col-9[^"]*">(.*?)</p>', block, re.S)
        desc = re.sub(r"<[^>]+>", "", m_desc.group(1)).strip() if m_desc else ""
        if is_nsfw_repo(full_name, desc, []):
            continue
        m_lang = re.search(r'itemprop="programmingLanguage">(.*?)</span>', block, re.S)
        lang_val = m_lang.group(1).strip() if m_lang else "Unknown"
        m_stars = re.search(r'href="/[^"]+/stargazers"[^>]*>.*?([0-9,]+)\s*</a>', block, re.S)
        stars = int(m_stars.group(1).replace(",", "")) if m_stars else 0
        m_delta = re.search(r'([0-9,]+)\s+stars\s+(?:today|this week)', block, re.S)
        delta = int(m_delta.group(1).replace(",", "")) if m_delta else 0
        results.append({
            "rank": idx,
            "repo_name": full_name,
            "owner": full_name.split("/")[0] if "/" in full_name else "",
            "description": desc,
            "language": lang_val,
            "stars": stars,
            "forks": 0,
            "delta_stars": delta,
            "category": classify_repo(full_name, desc, []),
            "url": f"https://github.com/{full_name}",
            "topics": [],
        })
    return results


def merge_trending(since="weekly", limit=30):
    seen = {}
    for lang in ["", "typescript", "python", "rust", "go"]:
        try:
            for item in fetch_github_trending(since, lang):
                name = item["repo_name"]
                if name not in seen or item["delta_stars"] > seen[name]["delta_stars"]:
                    seen[name] = item
        except Exception:
            pass
    merged = sorted(seen.values(), key=lambda x: (x["delta_stars"], x["stars"]), reverse=True)[:limit]
    for i, it in enumerate(merged, 1):
        it["rank"] = i
    return merged


def fetch_popular_hall_of_fame():
    """Fetch top active repos globally & per major category so users never miss famous repos."""
    since_active = (datetime.now(KST) - timedelta(days=90)).strftime("%Y-%m-%d")
    queries = [
        (f"stars:>80000 pushed:>{since_active}", 10, None),
        (f"(agent OR mcp OR claude-code) stars:>15000 pushed:>{since_active}", 12, "에이전트"),
        (f"(llm OR rag OR inference) stars:>20000 pushed:>{since_active}", 6, "LLM·RAG"),
        (f"(video OR tts OR diffusion OR hyperframes) stars:>15000 pushed:>{since_active}", 6, "영상·미디어"),
        (f"(design-system OR ui-components OR figma) stars:>20000 pushed:>{since_active}", 5, "디자인·3D"),
        (f'(playwright OR "browser automation" OR "headless browser" OR cdp OR scraping OR selenium) stars:>15000 pushed:>{since_active}', 10, "브라우저·자동화"),
    ]
    seen = {}
    for q, n, cat in queries:
        try:
            for it in fetch_github_search(q, per_page=n, force_cat=cat):
                name = it["repo_name"]
                if name not in seen:
                    seen[name] = it
        except Exception:
            pass
    # Keep every bucket's own top-n instead of cutting to the 30 biggest repos overall,
    # so smaller buckets (e.g. 브라우저·자동화, 15k~60k stars) actually surface.
    out = sorted(seen.values(), key=lambda x: x["stars"], reverse=True)
    for i, it in enumerate(out, 1):
        it["rank"] = i
    return out


def backfill_recent_star_history(full_name, stars_count, days=14):
    if stars_count <= 0 or stars_count > 39000:
        return []
    per_page = 100
    last_page = max(1, (stars_count + per_page - 1) // per_page)
    start_page = max(1, last_page - 4)
    daily_counts = {}
    for p in range(start_page, last_page + 1):
        try:
            r = requests.get(
                f"https://api.github.com/repos/{full_name}/stargazers",
                params={"per_page": per_page, "page": p},
                headers=gh_headers({"Accept": "application/vnd.github.star+json"}),
                timeout=10,
            )
            if r.status_code != 200:
                break
            for row in r.json():
                ts = row.get("starred_at")
                if not ts:
                    continue
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(KST).strftime("%Y-%m-%d")
                daily_counts[dt] = daily_counts.get(dt, 0) + 1
        except Exception:
            break
    if not daily_counts:
        return []
    today_dt = datetime.now(KST).date()
    oldest_dt = min(daily_counts.keys())
    hist = []
    for offset in range(days - 1, -1, -1):
        d_str = (today_dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        if d_str < oldest_dt:
            continue
        hist.append({"date": d_str, "stars": stars_count, "delta": daily_counts.get(d_str, 0)})
    return hist[-days:]


def fetch_weekly_commits(full_name, weeks=6):
    """Fetch recent N weeks of real commit activity (up & down) from GitHub stats API."""
    url = f"https://api.github.com/repos/{full_name}/stats/commit_activity"
    for attempt in range(2):
        try:
            r = requests.get(url, headers=gh_headers(), timeout=8)
            if r.status_code == 200 and isinstance(r.json(), list):
                data = r.json()[-weeks:]
                out = []
                for w in data:
                    dt = datetime.fromtimestamp(w["week"], tz=KST).strftime("%m-%d")
                    out.append({"week": dt, "commits": w.get("total", 0)})
                return out
            if r.status_code == 202 and attempt == 0:
                import time
                time.sleep(1.2)
                continue
            break
        except Exception:
            break
    return []


def main():
    today = datetime.now(KST).strftime("%Y-%m-%d")
    now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M")

    prev = {}
    if os.path.exists(EXPORT_PATH):
        with open(EXPORT_PATH, "r", encoding="utf-8") as f:
            prev = json.load(f)

    prev_histories = {}
    prev_stars = {}
    prev_ranks = {}
    prev_seen_global = set()
    for feed_name, items in (prev.get("feeds") or {}).items():
        for idx, it in enumerate(items, 1):
            key = (feed_name, it["repo_name"])
            prev_histories[key] = it.get("history", [])
            prev_stars[key] = it.get("stars", 0)
            prev_ranks[key] = it.get("rank") or idx
            prev_seen_global.add(it["repo_name"])

    weekly = merge_trending("weekly", limit=30)
    if not weekly:
        since_w = (datetime.now(KST) - timedelta(days=7)).strftime("%Y-%m-%d")
        weekly = fetch_github_search(f"created:>{since_w} stars:>50", per_page=25)

    daily = merge_trending("daily", limit=25)
    if not daily:
        since_d = (datetime.now(KST) - timedelta(days=1)).strftime("%Y-%m-%d")
        daily = fetch_github_search(f"created:>{since_d} stars:>20", per_page=20)

    popular = fetch_popular_hall_of_fame()

    since_av = (datetime.now(KST) - timedelta(days=90)).strftime("%Y-%m-%d")
    aviation = fetch_github_search(
        f'(aviation OR "air cargo" OR "air freight" OR "flight tracking" OR logistics OR airline) pushed:>{since_av} stars:>80',
        per_page=20,
        force_cat="항공·물류",
    )
    for i, it in enumerate(aviation, 1):
        it["rank"] = i

    featured = []
    seen_feat = set()
    weekly_map = {it["repo_name"]: it for it in weekly}
    for idx, rname in enumerate(FEATURED_REPOS, 1):
        item = weekly_map.get(rname)
        item = dict(item) if item else fetch_repo_detail(rname)
        if item and item["repo_name"] not in seen_feat:
            item["rank"] = idx
            featured.append(item)
            seen_feat.add(item["repo_name"])
    try:
        since_ft = (datetime.now(KST) - timedelta(days=14)).strftime("%Y-%m-%d")
        extra = fetch_github_search(
            f"(org:meta OR org:facebookresearch OR org:openai OR org:anthropics OR org:heygen-com) created:>{since_ft} stars:>100",
            per_page=10,
        )
        for it in extra:
            if it["repo_name"] not in seen_feat:
                it["rank"] = len(featured) + 1
                featured.append(it)
                seen_feat.add(it["repo_name"])
    except Exception:
        pass

    backfill_cache = {}
    commit_cache = {}
    priority_repos = list(dict.fromkeys([it["repo_name"] for it in (featured + weekly[:15] + popular[:15] + aviation[:10])]))
    for rname in priority_repos:
        if rname not in commit_cache:
            commit_cache[rname] = fetch_weekly_commits(rname, weeks=6)

    for target in featured[:6]:
        if target["repo_name"] not in backfill_cache and target["stars"] <= 39000:
            backfill_cache[target["repo_name"]] = backfill_recent_star_history(target["repo_name"], target["stars"], days=14)

    def enrich(feed_name, items):
        out = []
        for idx, it in enumerate(items, 1):
            it["rank"] = idx
            key = (feed_name, it["repo_name"])
            had_prev = key in prev_ranks
            it["is_new"] = (len(prev_seen_global) > 0) and (not had_prev)
            it["rank_change"] = (prev_ranks[key] - idx) if had_prev else 0
            if commit_cache.get(it["repo_name"]):
                it["weekly_commits"] = commit_cache[it["repo_name"]]

            hist = [h for h in prev_histories.get(key, []) if h.get("date") != today][-27:]
            if len(hist) < 2 and it["repo_name"] in backfill_cache and backfill_cache[it["repo_name"]]:
                hist = backfill_cache[it["repo_name"]]
                if hist and it["delta_stars"] == 0:
                    it["delta_stars"] = sum(h["delta"] for h in hist[-7:])
            else:
                if feed_name in ("aviation", "featured", "popular") and key in prev_stars and it["delta_stars"] == 0:
                    it["delta_stars"] = it["stars"] - prev_stars[key]
                hist.append({"date": today, "stars": it["stars"], "delta": it.get("delta_stars", 0)})
            it["history"] = hist[-28:]
            it["starred"] = False
            it["use_tag"] = ""
            it["memo"] = ""
            out.append(it)
        return out

    w_out = enrich("weekly", weekly)
    d_out = enrich("daily", daily)
    p_out = enrich("popular", popular)
    a_out = enrich("aviation", aviation)
    f_out = enrich("featured", featured)

    sorted_by_delta = sorted(w_out, key=lambda x: x["delta_stars"], reverse=True)
    payload = {
        "schema_version": "1.0",
        "source": "GitRadar",
        "generated_at": now_str,
        "summary": {
            "top1": sorted_by_delta[0] if len(sorted_by_delta) > 0 else None,
            "top2": sorted_by_delta[1] if len(sorted_by_delta) > 1 else None,
            "champ": max(p_out or w_out, key=lambda x: x["stars"]) if (p_out or w_out) else None,
            "total_delta": sum(x["delta_stars"] for x in w_out),
            "weekly_count": len(w_out),
            "daily_count": len(d_out),
            "popular_count": len(p_out),
            "aviation_count": len(a_out),
            "featured_count": len(f_out),
        },
        "feeds": {
            "weekly": w_out,
            "daily": d_out,
            "popular": p_out,
            "aviation": a_out,
            "featured": f_out,
            "starred": (prev.get("feeds") or {}).get("starred", []),
        },
    }

    os.makedirs(os.path.dirname(EXPORT_PATH), exist_ok=True)
    with open(EXPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Updated export.json at {now_str}: weekly={len(w_out)}, daily={len(d_out)}, popular={len(p_out)}, aviation={len(a_out)}, featured={len(f_out)}")


if __name__ == "__main__":
    main()
