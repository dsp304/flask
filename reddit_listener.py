"""
Reddit Community Listener Agent for TermPatrol.

Monitors curated B2B subreddits for vendor contract auto-renewal, evergreen rollover,
and missed cancellation-window pain, deduplicates against MySQL (`reddit_community_leads`),
filters/scores candidates and drafts natural Human-in-the-Loop (HITL) replies via Gemini,
and sends a daily HTML/text HITL email digest via Resend.
"""
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from db import (
    claim_daily_reddit_listener_run,
    get_existing_reddit_post_ids,
    get_undigested_reddit_leads,
    mark_reddit_leads_digested,
    update_daily_reddit_listener_run,
    upsert_reddit_lead,
)
from verticals import VERTICAL_URL_PATHS

logger = logging.getLogger(__name__)

# Curated B2B subreddits mapped to TermPatrol verticals
MONITORED_SUBREDDITS: List[Tuple[str, str]] = [
    ("PropertyManagement", "property_mgmt"),
    ("landlord", "property_mgmt"),
    ("smallbusiness", "home_services"),
    ("HVAC", "home_services"),
    ("Plumbing", "home_services"),
    ("Dentistry", "dental_medical"),
    ("Veterinary", "vet_clinics"),
    ("msp", "msp_it"),
    ("restaurateur", "restaurants"),
    ("LawFirm", "law_offices"),
    ("accounting", "accounting_cpa"),
]

# Search queries targeting vendor contract auto-renewal pain
SEARCH_QUERIES: List[str] = [
    '"auto-renew" OR "auto renew" OR "auto-renewal" OR "evergreen"',
    '"cancellation notice" OR "notice period" OR "missed renewal" OR "locked in"',
    '"Cintas" OR "UniFirst" OR "copier lease" OR "ServiceTitan" OR "IDEXX" OR "Mindbody"',
]

USER_AGENT = "TermPatrol-CommunityListener/1.0 (contact: hello@termpatrol.com)"
GEMINI_MODELS = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite")


def _http_get(url: str, timeout: int = 12) -> Optional[bytes]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/atom+xml, application/xml, text/xml",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return resp.read()
    except urllib.error.HTTPError as he:
        logger.info(f"Reddit fetch HTTP {he.code} for {url[:100]}")
    except Exception as exc:
        logger.info(f"Reddit fetch notice for {url[:100]}: {exc}")
    return None


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    cleaned = re.sub(r"<[^>]+>", " ", unescaped)
    return re.sub(r"\s+", " ", cleaned).strip()


def _fetch_subreddit_candidates(subreddit: str, vertical_id: str, query: str, time_filter: str = "month") -> List[Dict[str, Any]]:
    """Fetch recent Reddit posts matching query using public JSON API with RSS fallback."""
    q_enc = urllib.parse.quote(query)
    json_url = (
        f"https://www.reddit.com/r/{subreddit}/search.json"
        f"?q={q_enc}&restrict_sr=1&sort=new&t={time_filter}&limit=8"
    )
    raw = _http_get(json_url, timeout=10)
    results: List[Dict[str, Any]] = []

    if raw:
        try:
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
            children = (payload.get("data") or {}).get("children") or []
            for ch in children:
                d = ch.get("data") or {}
                pid = str(d.get("name") or d.get("id") or "").strip()
                title = str(d.get("title") or "").strip()
                permalink = str(d.get("permalink") or "").strip()
                if not pid or not title or not permalink:
                    continue
                selftext = str(d.get("selftext") or "").strip()
                created_utc = d.get("created_utc")
                posted_dt = None
                if created_utc:
                    try:
                        posted_dt = datetime.fromtimestamp(float(created_utc), tz=timezone.utc).replace(tzinfo=None)
                    except Exception:
                        posted_dt = None
                results.append({
                    "reddit_post_id": pid,
                    "subreddit": subreddit,
                    "vertical_id": vertical_id,
                    "title": title[:500],
                    "post_url": f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink,
                    "author": str(d.get("author") or "").strip()[:120],
                    "post_excerpt": selftext[:1200],
                    "matched_keyword": query[:100],
                    "posted_at": posted_dt,
                })
            return results
        except Exception as exc:
            logger.info(f"Reddit JSON parse notice for r/{subreddit}: {exc}")

    # Fallback: Reddit public Atom/RSS search feed
    rss_url = (
        f"https://www.reddit.com/r/{subreddit}/search.rss"
        f"?q={q_enc}&restrict_sr=1&sort=new&t={time_filter}&limit=8"
    )
    raw_rss = _http_get(rss_url, timeout=10)
    if not raw_rss:
        return results

    try:
        root = ET.fromstring(raw_rss)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns):
            eid = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
            title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
            link_el = entry.find("atom:link", ns)
            href = (link_el.attrib.get("href") if link_el is not None else "").strip()
            author = (entry.findtext("atom:author/atom:name", default="", namespaces=ns) or "").strip()
            content = _strip_html(entry.findtext("atom:content", default="", namespaces=ns) or "")
            updated = (entry.findtext("atom:updated", default="", namespaces=ns) or "").strip()
            posted_dt = None
            if updated:
                try:
                    posted_dt = datetime.fromisoformat(updated.replace("Z", "+00:00")).replace(tzinfo=None)
                except Exception:
                    posted_dt = None
            if not eid or not title or not href:
                continue
            results.append({
                "reddit_post_id": eid[:64],
                "subreddit": subreddit,
                "vertical_id": vertical_id,
                "title": title[:500],
                "post_url": href[:500],
                "author": author.replace("/u/", "")[:120],
                "post_excerpt": content[:1200],
                "matched_keyword": query[:100],
                "posted_at": posted_dt,
            })
    except Exception as exc:
        logger.info(f"Reddit RSS parse notice for r/{subreddit}: {exc}")
    return results


def _score_and_draft_with_gemini(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Use Gemini API to score each Reddit post (0-100) for B2B vendor contract auto-renewal pain
    and generate a genuinely helpful, non-salesy, Reddit-native HITL draft reply.
    """
    if not candidates:
        return {}
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("GEMINI_API_KEY not configured; using heuristic fallback scoring for Reddit listener.")
        return _heuristic_fallback_score(candidates)

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception as exc:
        logger.warning(f"Could not initialize Gemini client for Reddit listener: {exc}")
        return _heuristic_fallback_score(candidates)

    compact_posts = []
    for c in candidates:
        slug = VERTICAL_URL_PATHS.get(c.get("vertical_id") or "", "/")
        utm_link = f"https://termpatrol.com{slug}?utm_source=reddit&utm_campaign=r_{c['subreddit'].lower()}"
        compact_posts.append({
            "id": c["reddit_post_id"],
            "subreddit": f"r/{c['subreddit']}",
            "title": c["title"],
            "excerpt": (c.get("post_excerpt") or "")[:700],
            "utm_link": utm_link,
        })

    prompt = (
        "You are a B2B community research assistant for TermPatrol (an automated vendor-contract renewal & cancellation-deadline tracker for small/medium businesses).\n"
        "Evaluate each Reddit post below and return JSON ONLY (a JSON array of objects).\n\n"
        "SCORING RUBRIC (0-100):\n"
        "- 80-100: A business owner, office manager, practice manager, or property manager actively experiencing or asking about B2B vendor contract auto-renewals, evergreen clauses, missed 30/60/90-day cancellation notices, software/equipment/uniform/copier lease lock-ins, or how to track vendor renewal dates.\n"
        "- 55-79: Related B2B vendor contract management / lease renewal pain where practical advice on notice windows helps.\n"
        "- 0-54: Consumer personal subscriptions (gym/Netflix/phone), residential tenant leases unrelated to vendors, memes, job posts, or off-topic.\n\n"
        "DRAFT REPLY RULES (for posts scoring >= 55):\n"
        "- Write like a helpful, experienced peer on Reddit (NOT a marketer or corporate bot).\n"
        "- Give 2-3 sentences of genuinely useful, practical advice first (e.g., checking written notice clauses, sending certified notice early, setting a 60-90 day calendar buffer).\n"
        "- Keep it under 120 words, plain conversational text, zero hype, zero exclamation spam.\n"
        "- Only at the end, add one low-pressure sentence mentioning you built a small beta tool (TermPatrol) that watches vendor emails for renewal cutoffs, and include the provided utm_link ONLY if it fits naturally (or invite them to DM if they want a free beta invite code).\n\n"
        f"POSTS TO EVALUATE:\n{json.dumps(compact_posts, ensure_ascii=False)}\n\n"
        "Return STRICT JSON array:\n"
        '[{"id": "...", "relevance_score": 0, "pain_summary": "1 sentence summary", "draft_reply": "..."}]'
    )

    for model_name in GEMINI_MODELS:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.25,
                    response_mime_type="application/json",
                ),
            )
            raw = (getattr(resp, "text", "") or "").strip()
            fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
            if fence:
                raw = fence.group(1).strip()
            parsed = json.loads(raw or "[]")
            if isinstance(parsed, dict) and "items" in parsed:
                parsed = parsed["items"]
            out: Dict[str, Dict[str, Any]] = {}
            for item in (parsed if isinstance(parsed, list) else []):
                pid = str(item.get("id") or "").strip()
                if not pid:
                    continue
                out[pid] = {
                    "relevance_score": max(0, min(100, int(item.get("relevance_score") or 0))),
                    "pain_summary": str(item.get("pain_summary") or "").strip(),
                    "draft_reply": str(item.get("draft_reply") or "").strip(),
                }
            if out:
                return out
        except Exception as exc:
            logger.warning(f"Reddit Gemini scorer {model_name} failed: {exc}")
            continue

    return _heuristic_fallback_score(candidates)


def _heuristic_fallback_score(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Fallback scorer if Gemini is temporarily unavailable."""
    strong_terms = ("auto-renew", "auto renew", "evergreen", "cintas", "unifirst", "copier lease", "cancellation notice", "notice period", "servicetitan", "idexx", "mindbody")
    out: Dict[str, Dict[str, Any]] = {}
    for c in candidates:
        blob = f"{c.get('title', '')} {c.get('post_excerpt', '')}".lower()
        hits = [t for t in strong_terms if t in blob]
        score = 68 if hits else 40
        slug = VERTICAL_URL_PATHS.get(c.get("vertical_id") or "", "/")
        utm_link = f"https://termpatrol.com{slug}?utm_source=reddit&utm_campaign=r_{c['subreddit'].lower()}"
        out[c["reddit_post_id"]] = {
            "relevance_score": score,
            "pain_summary": f"Mentions {', '.join(hits[:3])} in r/{c['subreddit']}." if hits else "Potential vendor contract discussion.",
            "draft_reply": (
                "Those evergreen auto-renewal clauses are brutal — most vendors hide a 60-to-90-day written notice window right in the fine print. "
                "Best move is usually to pull the signed PDF, check the exact termination method required (email vs certified mail), and send written non-renewal notice right away so it's documented.\n\n"
                f"I'm actually building a lightweight tool called TermPatrol ({utm_link}) that pulls those cutoff dates from vendor emails onto your calendar — happy to share a free beta invite if that's helpful."
            ),
        }
    return out


def scan_reddit_communities(
    max_subreddits: int = 8,
    min_save_score: int = 55,
    time_filter: str = "month",
) -> Dict[str, Any]:
    """
    Scan B2B subreddits, deduplicate against MySQL, score + draft HITL replies via Gemini,
    and persist qualifying leads into `reddit_community_leads`.
    """
    candidates_by_id: Dict[str, Dict[str, Any]] = {}
    scanned_subreddits: List[str] = []

    for sub, vid in MONITORED_SUBREDDITS[:max_subreddits]:
        scanned_subreddits.append(sub)
        for q in SEARCH_QUERIES[:2]:
            posts = _fetch_subreddit_candidates(sub, vid, q, time_filter=time_filter)
            for p in posts:
                pid = p["reddit_post_id"]
                if pid not in candidates_by_id:
                    candidates_by_id[pid] = p
            time.sleep(0.35)

    all_candidates = list(candidates_by_id.values())
    existing_ids = get_existing_reddit_post_ids([c["reddit_post_id"] for c in all_candidates])
    new_candidates = [c for c in all_candidates if c["reddit_post_id"] not in existing_ids]

    saved_count = 0
    scored_count = 0

    # Batch into chunks of 12 for Gemini
    for i in range(0, min(len(new_candidates), 36), 12):
        batch = new_candidates[i:i + 12]
        scores_map = _score_and_draft_with_gemini(batch)
        scored_count += len(batch)
        for c in batch:
            sdata = scores_map.get(c["reddit_post_id"])
            if not sdata:
                continue
            score = int(sdata.get("relevance_score") or 0)
            if score < min_save_score:
                continue
            inserted = upsert_reddit_lead(
                reddit_post_id=c["reddit_post_id"],
                subreddit=c["subreddit"],
                title=c["title"],
                post_url=c["post_url"],
                vertical_id=c.get("vertical_id") or "",
                author=c.get("author") or "",
                post_excerpt=c.get("post_excerpt") or "",
                matched_keyword=c.get("matched_keyword") or "",
                relevance_score=score,
                pain_summary=sdata.get("pain_summary") or "",
                draft_reply=sdata.get("draft_reply") or "",
                posted_at=c.get("posted_at"),
            )
            if inserted:
                saved_count += 1

    return {
        "ok": True,
        "subreddits_scanned": len(scanned_subreddits),
        "posts_fetched": len(all_candidates),
        "duplicates_skipped": len(existing_ids),
        "new_scored": scored_count,
        "leads_saved": saved_count,
    }


def send_daily_reddit_digest(to_email: Optional[str] = None, min_score: int = 60) -> Dict[str, Any]:
    """
    Send a Human-in-the-Loop (HITL) daily email digest of new high-scoring Reddit leads
    with ready-to-post draft replies via Resend API.
    """
    recipient = (to_email or os.environ.get("REDDIT_DIGEST_EMAIL") or "admin@termpatrol.com").strip()
    leads = get_undigested_reddit_leads(min_score=min_score, limit=15)
    if not leads:
        return {"ok": True, "sent": False, "count": 0, "message": "No new undigested Reddit leads to email."}

    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"ok": False, "sent": False, "count": len(leads), "message": "RESEND_API_KEY is not configured."}

    today_label = date.today().strftime("%b %d, %Y")
    subject = f"TermPatrol Reddit HITL Digest ({len(leads)} lead{'s' if len(leads) != 1 else ''}) · {today_label}"

    text_blocks = [
        f"TermPatrol Daily Reddit Community Digest — {today_label}",
        f"Review and copy ready-to-post replies in Admin: https://termpatrol.com/admin?tab=reddit\n",
    ]
    html_cards = []
    for ld in leads:
        sub = html.escape(str(ld.get("subreddit") or ""))
        title = html.escape(str(ld.get("title") or ""))
        url = html.escape(str(ld.get("post_url") or ""))
        score = int(ld.get("relevance_score") or 0)
        pain = html.escape(str(ld.get("pain_summary") or ""))
        draft = html.escape(str(ld.get("draft_reply") or "")).replace("\n", "<br>")

        text_blocks.append(
            f"[{score}/100] r/{ld.get('subreddit')} — {ld.get('title')}\n"
            f"URL: {ld.get('post_url')}\n"
            f"Pain: {ld.get('pain_summary')}\n"
            f"Draft Reply:\n{ld.get('draft_reply')}\n"
            + ("-" * 60)
        )
        html_cards.append(
            f"<div style='border:1px solid #e2e8f0;border-radius:14px;padding:16px;margin-bottom:14px;background:#ffffff;'>"
            f"<div style='font-size:12px;color:#4f46e5;font-weight:700;margin-bottom:4px;'>r/{sub} &middot; Score {score}/100</div>"
            f"<div style='font-size:15px;font-weight:700;color:#0f172a;margin-bottom:6px;'>"
            f"<a href='{url}' style='color:#0f172a;text-decoration:none;'>{title}</a></div>"
            f"<div style='font-size:13px;color:#475569;margin-bottom:10px;'><strong>Pain:</strong> {pain}</div>"
            f"<div style='background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px;font-size:13px;color:#1e293b;line-height:1.55;'>"
            f"<div style='font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;margin-bottom:4px;'>Ready-to-Post Draft Reply</div>"
            f"{draft}</div>"
            f"<div style='margin-top:10px;'><a href='{url}' style='font-size:12px;font-weight:700;color:#4f46e5;'>Open Reddit Thread &rarr;</a></div>"
            f"</div>"
        )

    html_body = (
        "<div style='font-family:sans-serif;max-width:680px;margin:0 auto;color:#0f172a;'>"
        f"<h2 style='margin-bottom:4px;'>Reddit Community Listener Digest ({len(leads)} new)</h2>"
        f"<p style='font-size:13px;color:#475569;margin-top:0;'>Human-in-the-Loop review for {today_label}. "
        "<a href='https://termpatrol.com/admin?tab=reddit' style='color:#4f46e5;font-weight:600;'>Open Admin Reddit Tab &rarr;</a></p>"
        + "".join(html_cards)
        + "</div>"
    )
    text_body = "\n".join(text_blocks)

    try:
        payload = json.dumps({
            "from": "TermPatrol <hello@termpatrol.com>",
            "to": [recipient],
            "reply_to": "hello@termpatrol.com",
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {resend_key}",
                "User-Agent": "TermPatrol-Server/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp_data = json.loads(resp.read().decode("utf-8") or "{}")
            if resp.status in (200, 201, 202) and resp_data.get("id"):
                mark_reddit_leads_digested([int(ld["id"]) for ld in leads])
                return {"ok": True, "sent": True, "count": len(leads), "resend_id": str(resp_data["id"]), "to": recipient}
            return {"ok": False, "sent": False, "count": len(leads), "message": f"Unexpected Resend status {resp.status}"}
    except Exception as exc:
        logger.warning(f"Failed sending Reddit HITL digest to {recipient}: {exc}")
        return {"ok": False, "sent": False, "count": len(leads), "message": str(exc)}


def run_daily_reddit_listener_if_due() -> Optional[Dict[str, Any]]:
    """
    Called periodically by the app background daemon.
    Runs once per day at or after 08:00 local/server time (atomic DB claim prevents duplicate runs).
    """
    now = datetime.now()
    if now.hour < 8:
        return None
    today_ymd = now.strftime("%Y-%m-%d")
    if not claim_daily_reddit_listener_run(today_ymd):
        return None
    logger.info(f"Running daily Reddit Community Listener for {today_ymd}...")
    scan_res = scan_reddit_communities()
    digest_res = send_daily_reddit_digest()
    update_daily_reddit_listener_run(
        run_date_ymd=today_ymd,
        posts_scanned=int(scan_res.get("posts_fetched") or 0),
        leads_saved=int(scan_res.get("leads_saved") or 0),
        digest_sent=bool(digest_res.get("sent")),
    )
    logger.info(f"Daily Reddit Listener complete: scan={scan_res}, digest={digest_res}")
    return {"scan": scan_res, "digest": digest_res}
