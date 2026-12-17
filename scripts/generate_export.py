import json
import os
import re
from datetime import datetime, timedelta, timezone
import requests

KST = timezone(timedelta(hours=9))
EXPORT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "api", "export.json")

CATEGORY_RULES = [
    ("항공·물류", ["aviation", "airline", "aircraft", "airport", "flight", "cargo", "freight", "logistics", "supply-chain", "ads-b", "opensky", "iata", "shipping", "uav", "drone"]),
    ("에이전트", ["agent", "multi-agent", "autonomous", "mcp", "claude", "openclaw", "codex", "crew", "swarm", "workflow"]),
    ("LLM·RAG", ["llm", "rag", "embedding", "vector", "llama", "qwen", "gemini", "openai", "gpt", "inference", "vllm", "fine-tun"]),
    ("영상·미디어", ["video", "audio", "tts", "voice", "whisper", "speech", "image", "diffusion", "comfy", "sora", "media"]),
    ("디자인·3D", ["ui", "design", "css", "tailwind", "figma", "3d", "three", "canvas", "diagram", "chart", "svg"]),
    ("도구·자동화", ["cli", "automation", "scraper", "crawl", "browser", "playwright", "terminal", "shell", "devtools", "proxy"]),
    ("교육·로드맵", ["awesome", "roadmap", "learn", "tutorial", "course", "guide", "book", "interview", "cheatsheet"]),
]

NSFW_KEYWORDS = [
    "hentai", "porn", "nsfw", "nude", "xxx", "erotic", "onlyfans",
    "adult-only", "sex-cam", "jav", "av-idol", "gambling", "casino",
    "keygen", "crack-tool", "pirate-bay", "色情", "成人", "av女优",
]


def is_nsfw_repo(name, desc, topics):
    text = f"{name} {desc} {' '.join(topics or [])}".lower()
    return any(kw in text for kw in NSFW_KEYWORDS)


def classify_repo(name, desc, topics):
    text = f"{name} {desc} {' '.join(topics or [])}".lower()
    for cat, kws in CATEGORY_RULES:
        if any(kw in text for kw in kws):
            return cat
    return "기타"


def fetch_github_search(query_str, per_page=25, force_cat=None):
    url = "https://api.github.com/search/repositories"
    params = {"q": query_str, "sort": "stars", "order": "desc", "per_page": per_page}
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "GitRadar-Actions/1.0"}
    resp = requests.get(url, params=params, headers=headers, timeout=10)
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


def fetch_github_trending(since="daily"):
    url = f"https://github.com/trending?since={since}"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; GitRadar/1.0)"}, timeout=10)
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
        lang = m_lang.group(1).strip() if m_lang else "Unknown"
        m_stars = re.search(r'href="/[^"]+/stargazers"[^>]*>.*?([0-9,]+)\s*</a>', block, re.S)
        stars = int(m_stars.group(1).replace(",", "")) if m_stars else 0
        m_delta = re.search(r'([0-9,]+)\s+stars\s+(?:today|this week)', block, re.S)
        delta = int(m_delta.group(1).replace(",", "")) if m_delta else 0
        results.append({
            "rank": idx,
            "repo_name": full_name,
            "owner": full_name.split("/")[0] if "/" in full_name else "",
            "description": desc,
            "language": lang,
            "stars": stars,
            "forks": 0,
            "delta_stars": delta,
            "category": classify_repo(full_name, desc, []),
            "url": f"https://github.com/{full_name}",
            "topics": [],
        })
    return results


def main():
    today = datetime.now(KST).strftime("%Y-%m-%d")
    now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M")

    prev = {}
    if os.path.exists(EXPORT_PATH):
        with open(EXPORT_PATH, "r", encoding="utf-8") as f:
            prev = json.load(f)

    prev_histories = {}
    prev_stars = {}
    for feed_name, items in (prev.get("feeds") or {}).items():
        for it in items:
            key = (feed_name, it["repo_name"])
            prev_histories[key] = it.get("history", [])
            prev_stars[key] = it.get("stars", 0)

    weekly = []
    try:
        weekly = fetch_github_trending("weekly")
    except Exception:
        pass
    if not weekly:
        since_w = (datetime.now(KST) - timedelta(days=7)).strftime("%Y-%m-%d")
        weekly = fetch_github_search(f"created:>{since_w} stars:>50", per_page=25)

    daily = []
    try:
        daily = fetch_github_trending("daily")
    except Exception:
        pass
    if not daily:
        since_d = (datetime.now(KST) - timedelta(days=1)).strftime("%Y-%m-%d")
        daily = fetch_github_search(f"created:>{since_d} stars:>20", per_page=20)

    since_av = (datetime.now(KST) - timedelta(days=90)).strftime("%Y-%m-%d")
    aviation = fetch_github_search(
        f'(aviation OR "air cargo" OR "air freight" OR "flight tracking" OR logistics OR airline) pushed:>{since_av} stars:>80',
        per_page=20,
        force_cat="항공·물류",
    )

    def enrich(feed_name, items):
        out = []
        for it in items:
            key = (feed_name, it["repo_name"])
            hist = [h for h in prev_histories.get(key, []) if h.get("date") != today][-6:]
            if feed_name == "aviation" and key in prev_stars:
                it["delta_stars"] = it["stars"] - prev_stars[key]
            hist.append({"date": today, "stars": it["stars"], "delta": it.get("delta_stars", 0)})
            it["history"] = hist
            it["starred"] = False
            it["use_tag"] = ""
            it["memo"] = ""
            out.append(it)
        return out

    w_out = enrich("weekly", weekly)
    d_out = enrich("daily", daily)
    a_out = enrich("aviation", aviation)

    sorted_by_delta = sorted(w_out, key=lambda x: x["delta_stars"], reverse=True)
    payload = {
        "schema_version": "1.0",
        "source": "GitRadar",
        "generated_at": now_str,
        "summary": {
            "top1": sorted_by_delta[0] if len(sorted_by_delta) > 0 else None,
            "top2": sorted_by_delta[1] if len(sorted_by_delta) > 1 else None,
            "champ": max(w_out, key=lambda x: x["stars"]) if w_out else None,
            "total_delta": sum(x["delta_stars"] for x in w_out),
            "weekly_count": len(w_out),
            "daily_count": len(d_out),
            "aviation_count": len(a_out),
        },
        "feeds": {
            "weekly": w_out,
            "daily": d_out,
            "aviation": a_out,
            "starred": (prev.get("feeds") or {}).get("starred", []),
        },
    }

    os.makedirs(os.path.dirname(EXPORT_PATH), exist_ok=True)
    with open(EXPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Updated export.json at {now_str}: weekly={len(w_out)}, daily={len(d_out)}, aviation={len(a_out)}")


if __name__ == "__main__":
    main()
