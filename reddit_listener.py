"""
Reddit Community Listener Agent for TermPatrol.

Monitors curated B2B subreddits for vendor contract auto-renewal, evergreen rollover,
and missed cancellation-window pain, deduplicates against MySQL (`reddit_community_leads`),
filters/scores candidates and drafts natural Human-in-the-Loop (HITL) replies via Gemini,
and sends a daily HTML/text HITL email digest via Resend.

Fetch strategy:
1. If REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET are configured, uses official Reddit OAuth
   (`https://oauth.reddit.com`) which is permitted from cloud datacenter IPs.
2. Otherwise (or if OAuth returns 0 posts), uses Gemini with official Google Search Grounding
   (`site:reddit.com/r/...`) so live Reddit threads are discovered reliably without being blocked
   by Reddit's unauthenticated cloud-IP 403/429 limits.
"""
import base64
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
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
    ("CommercialRealEstate", "property_mgmt"),
    ("smallbusiness", "home_services"),
    ("CanadianSmallBusiness", "home_services"),
    ("Entrepreneur", "home_services"),
    ("sweatystartup", "home_services"),
    ("HVAC", "home_services"),
    ("Plumbing", "home_services"),
    ("Dentistry", "dental_medical"),
    ("Veterinary", "vet_clinics"),
    ("optometry", "opticians"),
    ("pharmacy", "pharmacies"),
    ("physicaltherapy", "rehab_therapy"),
    ("Chiropractic", "rehab_therapy"),
    ("msp", "msp_it"),
    ("sysadmin", "msp_it"),
    ("restaurateur", "restaurants"),
    ("KitchenConfidential", "restaurants"),
    ("LawFirm", "law_offices"),
    ("accounting", "accounting_cpa"),
    ("Bookkeeping", "accounting_cpa"),
    ("AutoMechanics", "auto_dealerships"),
]

SUBREDDIT_TO_VERTICAL: Dict[str, str] = {sub.lower(): vid for sub, vid in MONITORED_SUBREDDITS}

SEARCH_QUERIES: List[str] = [
    '"auto-renew" OR "auto renew" OR "auto-renewal" OR "evergreen"',
    '"cancellation notice" OR "notice period" OR "missed renewal" OR "locked in"',
    '"Cintas" OR "UniFirst" OR "copier lease" OR "ServiceTitan" OR "IDEXX" OR "Mindbody"',
]

USER_AGENT = "web:TermPatrol-CommunityListener:1.0 (by /u/termpatrol_app)"
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")


def _extract_reddit_post_id(url: str) -> Optional[str]:
    """Extract canonical Reddit post ID (`t3_<id>`) from a reddit.com/r/.../comments/<id>/... URL."""
    m = re.search(r"reddit\.com/r/([^/]+)/comments/([a-z0-9]+)", url or "", re.IGNORECASE)
    if not m:
        return None
    return f"t3_{m.group(2).lower()}"


def _extract_subreddit_from_url(url: str) -> str:
    m = re.search(r"reddit\.com/r/([^/]+)", url or "", re.IGNORECASE)
    return m.group(1) if m else "smallbusiness"


def _get_reddit_oauth_token() -> Optional[str]:
    """Obtain an app-only Reddit OAuth bearer token when REDDIT_CLIENT_ID & REDDIT_CLIENT_SECRET are set."""
    cid = (os.environ.get("REDDIT_CLIENT_ID") or "").strip()
    csec = (os.environ.get("REDDIT_CLIENT_SECRET") or "").strip()
    if not cid or not csec:
        return None
    creds = base64.b64encode(f"{cid}:{csec}".encode("utf-8")).decode("ascii")
    data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("utf-8")
    req = urllib.request.Request(
        "https://www.reddit.com/api/v1/access_token",
        data=data,
        method="POST",
        headers={
            "Authorization": f"Basic {creds}",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return payload.get("access_token")
    except Exception as exc:
        logger.warning(f"Reddit OAuth token fetch failed: {exc}")
        return None


def _fetch_subreddit_via_oauth(token: str, subreddit: str, vertical_id: str, query: str, time_filter: str = "month") -> List[Dict[str, Any]]:
    q_enc = urllib.parse.quote(query)
    url = f"https://oauth.reddit.com/r/{subreddit}/search?q={q_enc}&restrict_sr=1&sort=new&t={time_filter}&limit=8"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    results: List[Dict[str, Any]] = []
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
            children = (payload.get("data") or {}).get("children") or []
            for ch in children:
                d = ch.get("data") or {}
                pid = str(d.get("name") or "").strip()
                title = str(d.get("title") or "").strip()
                permalink = str(d.get("permalink") or "").strip()
                if not pid or not title or not permalink:
                    continue
                created_utc = d.get("created_utc")
                posted_dt = None
                if created_utc:
                    try:
                        posted_dt = datetime.fromtimestamp(float(created_utc), tz=timezone.utc).replace(tzinfo=None)
                    except Exception:
                        posted_dt = None
                results.append({
                    "reddit_post_id": pid[:64],
                    "subreddit": subreddit,
                    "vertical_id": vertical_id,
                    "title": title[:500],
                    "post_url": f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink,
                    "author": str(d.get("author") or "").strip()[:120],
                    "post_excerpt": str(d.get("selftext") or "").strip()[:1200],
                    "matched_keyword": query[:100],
                    "posted_at": posted_dt,
                })
    except Exception as exc:
        logger.info(f"Reddit OAuth search notice for r/{subreddit}: {exc}")
    return results


def _discover_reddit_leads_via_gemini_search(min_save_score: int = 55) -> Dict[str, Any]:
    """
    Use Gemini with Google Search Grounding to discover real, live Reddit threads across B2B
    subreddits discussing vendor contract auto-renewals, evergreen clauses, and missed cancellation windows,
    score each 0-100, and draft ready-to-post HITL replies.
    """
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return {"ok": False, "error": "GEMINI_API_KEY is not configured.", "posts_fetched": 0, "duplicates_skipped": 0, "leads_saved": 0}

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception as exc:
        return {"ok": False, "error": str(exc), "posts_fetched": 0, "duplicates_skipped": 0, "leads_saved": 0}

    # Two focused search batches so we cover high-intent B2B verticals cleanly
    search_batches = [
        (
            "Property Management, Small Business, HVAC & Plumbing",
            "r/PropertyManagement, r/landlord, r/smallbusiness, r/HVAC, r/Plumbing",
            "auto-renew OR evergreen OR Cintas OR UniFirst OR ServiceTitan OR copier lease OR cancellation notice",
        ),
        (
            "Dental, Veterinary, MSP/IT, Restaurants, Law & Accounting",
            "r/Dentistry, r/Veterinary, r/msp, r/restaurateur, r/LawFirm, r/accounting",
            "auto-renew OR evergreen OR IDEXX OR Mindbody OR copier lease OR vendor contract OR notice period",
        ),
    ]

    discovered_items: List[Dict[str, Any]] = []
    seen_urls: set = set()
    quota_hit = False

    for theme_name, subs_csv, kw_hint in search_batches:
        prompt = (
            f"You are a B2B community advisor for TermPatrol, a tool that tracks vendor contract renewals and notice deadlines.\n"
            f"Use Google Search to find 8 real, existing Reddit discussion threads (URLs containing reddit.com/r/.../comments/...) "
            f"from these B2B subreddits: {subs_csv} where a business owner, operator, property manager, or IT/MSP leader is dealing with: {kw_hint}.\n\n"
            "STRICT RULES:\n"
            "1. Every post_url MUST be a real Reddit thread URL returned by Google Search containing `/comments/` — NEVER invent a URL.\n"
            "2. Score each post 0-100 on genuine B2B vendor contract renewal, evergreen clause, missed cancellation window, or vendor billing headache.\n"
            "3. Rules for draft_reply (ANTI-SPAM / BAN-SAFE):\n"
            "- Write like a helpful peer, NOT a marketer.\n"
            "- Give 2-3 sentences of genuinely useful, informal, actionable advice tailored specifically to the post on how to push back on the vendor or handle the notice window.\n"
            "- STRICTLY NO product names (do NOT mention TermPatrol), NO 'I built a tool', NO links/URLs, NO 'DM me', NO 'link in bio', NO hashtags, and NO exclamation-mark hype. Pure peer-to-peer advice only so Reddit's spam filter never flags the account.\n"
            "- Keep the total reply under 90 words.\n\n"
            "Return ONLY a JSON array (no markdown fences):\n"
            '[{"subreddit": "smallbusiness", "title": "...", "post_url": "https://www.reddit.com/r/.../comments/.../", '
            '"post_excerpt": "1-2 sentence summary of the OP post", "matched_keyword": "auto-renew", '
            '"relevance_score": 85, "pain_summary": "1 sentence summary of the vendor renewal pain", "draft_reply": "..."}]'
        )

        for model_name in GEMINI_MODELS:
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.2,
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                    ),
                )
                raw = (getattr(resp, "text", "") or "").strip()
                fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
                if fence:
                    raw = fence.group(1).strip()
                # Extract JSON array if surrounded by prose
                arr_match = re.search(r"\[[\s\S]*\]", raw)
                if arr_match:
                    raw = arr_match.group(0)
                parsed = json.loads(raw or "[]")
                if isinstance(parsed, list):
                    for item in parsed:
                        if not isinstance(item, dict):
                            continue
                        url = str(item.get("post_url") or "").strip()
                        pid = _extract_reddit_post_id(url)
                        if not pid or url in seen_urls:
                            continue
                        seen_urls.add(url)
                        sub = str(item.get("subreddit") or _extract_subreddit_from_url(url)).strip().lstrip("r/")
                        vid = SUBREDDIT_TO_VERTICAL.get(sub.lower(), "home_services")
                        draft = _sanitize_safe_reddit_reply(str(item.get("draft_reply") or ""))
                        discovered_items.append({
                            "reddit_post_id": pid,
                            "subreddit": sub[:80],
                            "vertical_id": vid,
                            "title": str(item.get("title") or "").strip()[:500],
                            "post_url": url[:500],
                            "author": "",
                            "post_excerpt": str(item.get("post_excerpt") or "").strip()[:1200],
                            "matched_keyword": str(item.get("matched_keyword") or theme_name)[:100],
                            "relevance_score": max(0, min(100, int(item.get("relevance_score") or 0))),
                            "pain_summary": str(item.get("pain_summary") or "").strip()[:1000],
                            "draft_reply": draft[:4000],
                        })
                break
            except Exception as exc:
                err_s = str(exc)
                if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s:
                    quota_hit = True
                logger.warning(f"Gemini Google Search Reddit discovery ({model_name}) failed for {theme_name}: {exc}")
                continue

    existing_ids = get_existing_reddit_post_ids([d["reddit_post_id"] for d in discovered_items])
    saved_count = 0
    for d in discovered_items:
        if d["reddit_post_id"] in existing_ids:
            continue
        if d["relevance_score"] < min_save_score:
            continue
        if upsert_reddit_lead(
            reddit_post_id=d["reddit_post_id"],
            subreddit=d["subreddit"],
            title=d["title"],
            post_url=d["post_url"],
            vertical_id=d["vertical_id"],
            author=d["author"],
            post_excerpt=d["post_excerpt"],
            matched_keyword=d["matched_keyword"],
            relevance_score=d["relevance_score"],
            pain_summary=d["pain_summary"],
            draft_reply=d["draft_reply"],
            posted_at=None,
        ):
            saved_count += 1

    return {
        "ok": True,
        "mode": "gemini_google_search",
        "subreddits_scanned": len(MONITORED_SUBREDDITS),
        "posts_fetched": len(discovered_items),
        "duplicates_skipped": len(existing_ids),
        "new_scored": len(discovered_items) - len(existing_ids),
        "leads_saved": saved_count,
        "warning": (
            "Gemini API quota exhausted (HTTP 429). Top up credits in Google AI Studio to restore Gemini discovery & scoring."
            if quota_hit and not discovered_items
            else ""
        ),
    }


def _heuristic_score_and_draft(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Smart keyword-based fallback scorer and draft reply generator used automatically
    whenever Gemini API hits quota (429) or is temporarily unavailable.
    """
    high_intent = (
        "auto-renew", "auto renew", "auto-renewal", "evergreen", "evergreen clause",
        "cancellation notice", "notice period", "missed renewal",
        "locked in", "stuck in a contract", "early termination",
        "cancel contract", "vendor cancellation", "cancel vendor",
    )
    vendor_traps = (
        "cintas", "unifirst", "aramark", "copier lease", "xerox", "ricoh",
        "servicetitan", "idexx", "antech", "mindbody", "zen planner",
        "brightwheel", "dotloop", "skyslope", "passare",
    )
    b2b_terms = (
        "vendor", "contract", "renewal", "lease", "agreement", "clause",
        "invoice", "clinic", "practice", "office", "property", "contractor",
    )
    consumer_noise = (
        "netflix", "spotify", "xbox", "playstation", "hulu", "disney+",
        "tinder", "bumble", "planet fitness", "personal gym",
    )

    out: Dict[str, Dict[str, Any]] = {}
    for c in candidates:
        title = str(c.get("title") or "")
        excerpt = str(c.get("post_excerpt") or "")
        blob = f"{title} {excerpt}".lower()

        hi_hits = [t for t in high_intent if t in blob]
        vt_hits = [t for t in vendor_traps if t in blob]
        b2b_hits = [t for t in b2b_terms if t in blob]
        noise_hits = [t for t in consumer_noise if t in blob]

        score = 30
        score += min(50, len(hi_hits) * 28)
        score += min(35, len(vt_hits) * 25)
        score += min(20, len(b2b_hits) * 7)
        if noise_hits:
            score -= 40
        score = max(0, min(100, score))

        sub = str(c.get("subreddit") or "smallbusiness")
        sub_l = sub.lower()

        matched = (hi_hits + vt_hits)[:3]
        pain_summary = (
            f"Keyword match ({', '.join(matched)}) in r/{sub} — likely vendor contract or auto-renewal issue."
            if matched
            else f"Potential vendor renewal discussion in r/{sub}."
        )
        draft_reply = _build_tailored_fallback_reply(title, excerpt, sub_l, blob)
        out[c["reddit_post_id"]] = {
            "relevance_score": score,
            "pain_summary": pain_summary,
            "draft_reply": draft_reply,
        }
    return out


def _sanitize_safe_reddit_reply(text: str) -> str:
    """Strip URLs, hashtags, and accidental self-promo/brand mentions so replies stay Reddit-safe."""
    s = (text or "").strip()
    if not s:
        return ""
    s = re.sub(r"https?://\S+|www\.\S+|\btermpatrol(?:\.com)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"#\w+", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _build_tailored_fallback_reply(title: str, excerpt: str, sub_lower: str, blob: str) -> str:
    """Build a 100% peer-tone, zero-promo, zero-link human reply (<90 words) when Gemini is unavailable."""
    import random

    vendor_map = [
        ("cintas", "Cintas"), ("unifirst", "UniFirst"), ("aramark", "Aramark"), ("vestis", "Vestis"),
        ("stericycle", "Stericycle"), ("shred-it", "Shred-it"), ("waste management", "Waste Management"),
        ("republic services", "Republic Services"), ("gfl", "GFL"), ("kaseya", "Kaseya"), ("datto", "Datto"),
        ("zoominfo", "ZoomInfo"), ("docusign", "DocuSign"), ("ringcentral", "RingCentral"),
        ("servicetitan", "ServiceTitan"), ("mindbody", "Mindbody"), ("toast", "Toast"), ("moneris", "Moneris"),
        ("rogers", "Rogers"), ("bell", "Bell"), ("pitney bowes", "Pitney Bowes"), ("konica", "Konica Minolta"),
        ("ricoh", "Ricoh"), ("xerox", "Xerox"), ("otis", "Otis"), ("adt", "ADT"),
    ]
    mentioned_vendor = next((label for key, label in vendor_map if key in blob), "")

    if any(k in blob for k in ("cintas", "unifirst", "aramark", "vestis", "uniform", "linen", "towel")):
        v = mentioned_vendor or "uniform/linen vendors"
        advice = (
            f"Ugh, {v} is notorious for those strict 90-to-180-day certified mail windows in multi-year agreements. "
            "Honestly, I'd ask your rep for a copy of the original signed contract and start logging any missed pickups or billing errors in writing—once they see a dated paper trail and a formal non-renewal letter, they usually get way more flexible."
        )
    elif any(k in blob for k in ("copier", "printer", "xerox", "ricoh", "konica", "pitney bowes")):
        v = mentioned_vendor or "copier lease companies"
        advice = (
            f"Yeah, {v} leases are such a headache because the finance company and the maintenance dealer are usually two separate contracts. "
            "I'd send a certified letter of non-renewal straight to the leasing company address on the agreement right now and ask for written return instructions so it doesn't quietly roll over another year."
        )
    elif sub_lower == "msp" or any(k in blob for k in ("kaseya", "connectwise", "datto", "rmm", "psa", "pax8", "msp")):
        v = mentioned_vendor or "MSP vendors"
        advice = (
            f"Man, getting stuck in a {v} rollover is brutal, especially when they lock in seat minimums. "
            "Pull the original order form and check if they actually sent any required renewal reminder—even if you're stuck this cycle, put non-renewal in writing to your account director today so it can't auto-renew again."
        )
    elif sub_lower in ("propertymanagement", "landlord") or any(k in blob for k in ("stericycle", "waste", "gfl", "dumpster", "elevator", "otis", "landscaping", "snow", "adt")):
        v = mentioned_vendor or "service vendors"
        advice = (
            f"Yeah, {v} contracts love burying 60-to-180-day certified mail windows in the fine print. "
            "Check if your state or province requires vendors to send an advance reminder before enforcing an auto-renewal, and mail a dated non-renewal notice right away so you have leverage to renegotiate."
        )
    elif any(k in blob for k in ("servicetitan", "mindbody", "idexx", "toast", "zoominfo", "docusign", "ringcentral", "rogers", "bell", "moneris", "software", "saas")):
        v = mentioned_vendor or "software vendors"
        advice = (
            f"Been burned by {v} on that exact thing. "
            "Email your rep and billing in writing today asking for the exact renewal clause they're relying on—half the time if you push back calmly and put non-renewal on record, they'll either waive the rollover or meet you halfway."
        )
    else:
        advice = (
            "Ugh, been there—first thing I'd do is pull the original signed PDF and check the exact notice window and whether they require certified mail instead of email. "
            "Send written non-renewal notice right away so another term can't lock in while you push back on billing."
        )

    closings = [
        "Definitely keep a copy of the certified receipt or email timestamp in case they try to dispute it later.",
        "Hope you get out of it cleanly—having everything timestamped in writing makes a huge difference.",
        "Good luck pushing back on them, getting the signed original in front of you usually changes the tone fast.",
    ]
    return f"{advice} {random.choice(closings)}"


def _score_and_draft_with_gemini(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Score Reddit candidates (0-100) and draft customized, informal peer-tone HITL replies via Gemini,
    automatically falling back to tailored keyword scoring/replies if Gemini hits quota (429).
    """
    if not candidates:
        return {}
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return _heuristic_score_and_draft(candidates)
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception:
        return _heuristic_score_and_draft(candidates)

    compact_posts = []
    for c in candidates:
        compact_posts.append({
            "id": c["reddit_post_id"],
            "subreddit": f"r/{c['subreddit']}",
            "title": c["title"],
            "excerpt": (c.get("post_excerpt") or "")[:700],
        })

    prompt = (
        "You are an experienced small-business owner / ops peer browsing Reddit who knows vendor contracts and auto-renewal traps inside out.\n"
        "Analyze each Reddit post and decide if the author is dealing with a B2B vendor contract renewal, evergreen clause, missed cancellation window, or vendor billing headache.\n\n"
        "Score each post 0-100 on relevance.\n\n"
        "STRICT RULES for draft_reply (REDDIT ANTI-SPAM SAFE):\n"
        "1. **React to THEIR specific post first**: Explicitly reference the concrete detail from their post (e.g., the specific vendor they named, the fee/penalty, the notice period, or the exact situation they're asking about). Never write a generic canned response.\n"
        "2. **Give 100% genuinely helpful, practical advice**: Answer their question or share a real tactic to push back on the vendor (e.g., requesting the original signed PDF, checking state/provincial auto-renewal notice laws, sending certified mail, documenting service misses).\n"
        "3. **Informal, natural human voice**: Write like a real person typing a quick helpful Reddit comment—use contractions (I'd, don't, they'll, it's) and casual phrasing. Avoid stiff corporate or legal-sounding language.\n"
        "4. **ZERO self-promotion or spam triggers**: Do NOT mention any product, app, or brand name (never mention TermPatrol). Do NOT say 'I built a tool', 'check out', 'DM me', or 'link in bio'. NO URLs, NO hashtags, NO emojis, NO exclamation-mark hype. Let pure helpfulness build profile clicks naturally.\n"
        "5. Keep the total reply under 90 words.\n\n"
        f"POSTS:\n{json.dumps(compact_posts, ensure_ascii=False)}\n\n"
        'Return STRICT JSON array: [{"id": "...", "relevance_score": 0, "pain_summary": "1 sentence summary", "draft_reply": "..."}]'
    )

    for model_name in GEMINI_MODELS:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.55, response_mime_type="application/json"),
            )
            raw = (getattr(resp, "text", "") or "").strip()
            fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
            if fence:
                raw = fence.group(1).strip()
            parsed = json.loads(raw or "[]")
            out: Dict[str, Dict[str, Any]] = {}
            for item in (parsed if isinstance(parsed, list) else []):
                pid = str(item.get("id") or "").strip()
                if pid:
                    out[pid] = {
                        "relevance_score": max(0, min(100, int(item.get("relevance_score") or 0))),
                        "pain_summary": str(item.get("pain_summary") or "").strip(),
                        "draft_reply": _sanitize_safe_reddit_reply(str(item.get("draft_reply") or "")),
                    }
            if out:
                return out
        except Exception as exc:
            logger.warning(f"Reddit Gemini scorer {model_name} failed (falling back to keyword scorer): {exc}")
            continue
    return _heuristic_score_and_draft(candidates)


def regenerate_reddit_reply_for_lead(lead: Dict[str, Any]) -> str:
    """Regenerate a customized peer-tone reply (<100 words, no links) for a single saved Reddit lead."""
    if not lead:
        return ""
    cand = {
        "reddit_post_id": str(lead.get("reddit_post_id") or f"lead_{lead.get('id')}"),
        "subreddit": str(lead.get("subreddit") or "smallbusiness"),
        "vertical_id": str(lead.get("vertical_id") or ""),
        "title": str(lead.get("title") or ""),
        "post_excerpt": str(lead.get("post_excerpt") or ""),
    }
    res = _score_and_draft_with_gemini([cand])
    item = res.get(cand["reddit_post_id"]) or {}
    return str(item.get("draft_reply") or "").strip()


def _discover_reddit_leads_via_serper(min_save_score: int = 48) -> Optional[Dict[str, Any]]:
    """
    Use Serper.dev Google Search API (`SERPER_API_KEY`) to discover fresh, unseen Reddit threads
    across B2B & Canadian SMB subreddits using rotating freshness-first queries (`qdr:w` / `qdr:m`),
    automatic page-2 fallback when page 1 is already seen, MySQL deduplication, and Gemini scoring
    (with smart keyword heuristic fallback if Gemini hits quota).
    """
    import random

    serper_key = (os.environ.get("SERPER_API_KEY") or "").strip()
    if not serper_key:
        return None

    # 16 Serper-free-tier-compatible plain queries (NO `site:` operator, which Serper free tier blocks with HTTP 400)
    serper_query_pool: List[Tuple[str, str, str]] = [
        (
            "SmallBusiness Auto-Renew",
            "reddit smallbusiness auto renew vendor contract cancel",
            "qdr:m",
        ),
        (
            "PropertyMgmt & CRE Renewals",
            "reddit PropertyManagement vendor contract auto renew notice period",
            "qdr:m",
        ),
        (
            "MSP & Kaseya Lock-Ins",
            "reddit msp auto renew contract cancel Kaseya OR Datto",
            "qdr:m",
        ),
        (
            "Uniform & Linen Traps (Cintas/Aramark)",
            "reddit cintas OR aramark OR unifirst cancel contract auto renew",
            "qdr:m",
        ),
        (
            "Waste & Medical Waste (Stericycle/WM/GFL)",
            "reddit stericycle OR waste management OR GFL cancel contract auto renew",
            "qdr:m",
        ),
        (
            "Copier & Postage Lease Traps",
            "reddit copier lease OR pitney bowes OR konica minolta auto renew cancel",
            "qdr:m",
        ),
        (
            "Canadian SMB Telecom & POS",
            "reddit CanadianSmallBusiness OR smallbusiness rogers business OR bell OR moneris cancel contract",
            "qdr:y",
        ),
        (
            "Clinics & Healthcare Vendors",
            "reddit dentistry OR veterinary vendor contract auto renew cancel stericycle OR idexx",
            "qdr:m",
        ),
        (
            "Restaurants & Hospitality Vendors",
            "reddit restaurateur OR smallbusiness toast pos OR ecolab OR linen contract cancel",
            "qdr:m",
        ),
        (
            "HVAC, Plumbing & Trades",
            "reddit HVAC OR plumbing servicetitan OR cintas contract cancel auto renew",
            "qdr:m",
        ),
        (
            "Law, Accounting & Bookkeeping",
            "reddit lawfirm OR accounting missed vendor auto renewal contract cancel",
            "qdr:m",
        ),
        (
            "Salons, Gyms & Studios (Mindbody)",
            "reddit mindbody OR adt commercial cancel contract auto renew locked in",
            "qdr:m",
        ),
        (
            "B2B SaaS & VoIP Lock-Ins",
            "reddit smallbusiness ringcentral OR zoominfo OR docusign auto renew cancel",
            "qdr:m",
        ),
        (
            "Fresh Weekly Contract Venting",
            "reddit smallbusiness 60 days notice OR 90 days notice cancel vendor contract",
            "qdr:w",
        ),
        (
            "Elevator & Commercial Security",
            "reddit PropertyManagement otis elevator OR alarm monitoring contract auto renew",
            "qdr:y",
        ),
        (
            "General SMB Vendor Renewal Pain",
            "reddit smallbusiness forgot to cancel vendor contract evergreen renewal",
            "qdr:m",
        ),
    ]

    # Pick 8 queries per run: always include the fresh weekly venting query + 7 rotated/shuffled queries
    pinned = [serper_query_pool[0], serper_query_pool[13]]
    rest = [q for i, q in enumerate(serper_query_pool) if i not in (0, 13)]
    random.shuffle(rest)
    selected_queries = pinned + rest[:6]

    def _run_serper_reddit_query(theme_name: str, q_str: str, tbs: str, page: int = 1) -> int:
        added = 0
        try:
            payload: Dict[str, Any] = {"q": q_str, "num": 10, "tbs": tbs}
            if page > 1:
                payload["page"] = page
            body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                "https://google.serper.dev/search",
                data=body,
                method="POST",
                headers={
                    "X-API-KEY": serper_key,
                    "Content-Type": "application/json",
                    "User-Agent": USER_AGENT,
                },
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for item in (data.get("organic") or []):
                url = str(item.get("link") or "").strip()
                pid = _extract_reddit_post_id(url)
                if not pid or pid in candidates_by_id:
                    continue
                sub = _extract_subreddit_from_url(url)
                vid = SUBREDDIT_TO_VERTICAL.get(sub.lower(), "home_services")
                title = str(item.get("title") or "").strip()
                title = re.sub(r"\s*:\s*r/[A-Za-z0-9_]+\s*$", "", title).strip()
                snippet = str(item.get("snippet") or "").strip()
                candidates_by_id[pid] = {
                    "reddit_post_id": pid,
                    "subreddit": sub[:80],
                    "vertical_id": vid,
                    "title": title[:500],
                    "post_url": url[:500],
                    "author": "",
                    "post_excerpt": snippet[:1200],
                    "matched_keyword": theme_name[:100],
                    "posted_at": None,
                }
                added += 1
        except Exception as exc:
            logger.warning(f"Serper.dev Reddit search failed for {theme_name} (p{page}): {exc}")
        return added

    candidates_by_id: Dict[str, Dict[str, Any]] = {}
    for theme_name, q_str, tbs in selected_queries:
        _run_serper_reddit_query(theme_name, q_str, tbs, page=1)

    all_candidates = list(candidates_by_id.values())
    existing_ids = get_existing_reddit_post_ids([c["reddit_post_id"] for c in all_candidates])
    new_candidates = [c for c in all_candidates if c["reddit_post_id"] not in existing_ids]

    # Automatic Page-2 pass if Page 1 returned fewer than 6 brand-new unseen threads
    if len(new_candidates) < 6:
        for theme_name, q_str, tbs in selected_queries[:4]:
            _run_serper_reddit_query(theme_name, q_str, tbs, page=2)
        all_candidates = list(candidates_by_id.values())
        existing_ids = get_existing_reddit_post_ids([c["reddit_post_id"] for c in all_candidates])
        new_candidates = [c for c in all_candidates if c["reddit_post_id"] not in existing_ids]

    saved_count = 0
    for i in range(0, min(len(new_candidates), 60), 12):
        batch = new_candidates[i:i + 12]
        scores_map = _score_and_draft_with_gemini(batch)
        for c in batch:
            sdata = scores_map.get(c["reddit_post_id"])
            if not sdata or int(sdata.get("relevance_score") or 0) < min_save_score:
                continue
            if upsert_reddit_lead(
                reddit_post_id=c["reddit_post_id"],
                subreddit=c["subreddit"],
                title=c["title"],
                post_url=c["post_url"],
                vertical_id=c.get("vertical_id") or "",
                author=c.get("author") or "",
                post_excerpt=c.get("post_excerpt") or "",
                matched_keyword=c.get("matched_keyword") or "",
                relevance_score=int(sdata.get("relevance_score") or 0),
                pain_summary=sdata.get("pain_summary") or "",
                draft_reply=sdata.get("draft_reply") or "",
                posted_at=c.get("posted_at"),
            ):
                saved_count += 1

    return {
        "ok": True,
        "mode": "serper_dev",
        "subreddits_scanned": len(MONITORED_SUBREDDITS),
        "posts_fetched": len(all_candidates),
        "duplicates_skipped": len(existing_ids),
        "new_scored": len(new_candidates),
        "leads_saved": saved_count,
    }


def scan_reddit_communities(
    max_subreddits: int = 8,
    min_save_score: int = 48,
    time_filter: str = "month",
) -> Dict[str, Any]:
    """
    Scan B2B subreddits, deduplicate against MySQL, score + draft HITL replies via Gemini,
    and persist qualifying leads into `reddit_community_leads`.
    """
    oauth_token = _get_reddit_oauth_token()
    if oauth_token:
        candidates_by_id: Dict[str, Dict[str, Any]] = {}
        for sub, vid in MONITORED_SUBREDDITS[:max_subreddits]:
            for q in SEARCH_QUERIES[:2]:
                for p in _fetch_subreddit_via_oauth(oauth_token, sub, vid, q, time_filter=time_filter):
                    candidates_by_id.setdefault(p["reddit_post_id"], p)
                time.sleep(0.25)

        all_candidates = list(candidates_by_id.values())
        if all_candidates:
            existing_ids = get_existing_reddit_post_ids([c["reddit_post_id"] for c in all_candidates])
            new_candidates = [c for c in all_candidates if c["reddit_post_id"] not in existing_ids]
            saved_count = 0
            for i in range(0, min(len(new_candidates), 36), 12):
                batch = new_candidates[i:i + 12]
                scores_map = _score_and_draft_with_gemini(batch)
                for c in batch:
                    sdata = scores_map.get(c["reddit_post_id"])
                    if not sdata or int(sdata.get("relevance_score") or 0) < min_save_score:
                        continue
                    if upsert_reddit_lead(
                        reddit_post_id=c["reddit_post_id"],
                        subreddit=c["subreddit"],
                        title=c["title"],
                        post_url=c["post_url"],
                        vertical_id=c.get("vertical_id") or "",
                        author=c.get("author") or "",
                        post_excerpt=c.get("post_excerpt") or "",
                        matched_keyword=c.get("matched_keyword") or "",
                        relevance_score=int(sdata.get("relevance_score") or 0),
                        pain_summary=sdata.get("pain_summary") or "",
                        draft_reply=sdata.get("draft_reply") or "",
                        posted_at=c.get("posted_at"),
                    ):
                        saved_count += 1
            return {
                "ok": True,
                "mode": "reddit_oauth",
                "subreddits_scanned": min(max_subreddits, len(MONITORED_SUBREDDITS)),
                "posts_fetched": len(all_candidates),
                "duplicates_skipped": len(existing_ids),
                "new_scored": len(new_candidates),
                "leads_saved": saved_count,
            }

    # Tier 2: Serper.dev Google Search API (independent of Reddit IP blocks & Gemini quota)
    serper_res = _discover_reddit_leads_via_serper(min_save_score=min_save_score)
    if serper_res is not None:
        return serper_res

    # Tier 3: Gemini with Google Search Grounding
    return _discover_reddit_leads_via_gemini_search(min_save_score=min_save_score)


def send_daily_reddit_digest(to_email: Optional[str] = None, min_score: int = 50) -> Dict[str, Any]:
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
        "Review and copy ready-to-post replies in Admin: https://termpatrol.com/admin?tab=reddit\n",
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
