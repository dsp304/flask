"""
X (Twitter) Community Listener Agent for TermPatrol.

Monitors public X posts via Serper.dev (`SERPER_API_KEY`) for B2B vendor contract
auto-renewal, evergreen rollover, and missed cancellation-window venting, deduplicates
against MySQL (`x_community_leads`), scores and drafts concise (<240 chars, peer-tone,
no links, no hype) HITL replies via Gemini (with tailored fallback), and sends a daily
HITL email digest via Resend.
"""
import html
import json
import logging
import os
import re
import urllib.request
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from db import (
    claim_daily_x_listener_run,
    get_existing_x_post_ids,
    get_undigested_x_leads,
    mark_x_leads_digested,
    update_daily_x_listener_run,
    upsert_x_lead,
)

logger = logging.getLogger(__name__)

USER_AGENT = "TermPatrol-XListener/1.0 (contact: hello@termpatrol.com)"
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")

# Tavily API queries (Tier 1 when TAVILY_API_KEY is set — uses include_domains=["x.com","twitter.com"] for pure X posts)
X_TAVILY_QUERIES: List[Tuple[str, str, str]] = [
    (
        "Weekly Auto-Renew Venting",
        "auto-renewed OR auto renewed vendor contract OR SaaS subscription forgot to cancel",
        "week",
    ),
    (
        "Monthly SaaS & Vendor Lock-Ins",
        "auto-renewal OR cancellation fee OR 50% remaining balance annual contract cancel",
        "month",
    ),
    (
        "60/90-Day Notice Cutoffs",
        "60 days notice OR 90 days notice OR 30 days notice contract renewal missed window",
        "month",
    ),
    (
        "Evergreen & Stuck in Contract",
        "evergreen clause OR stuck in a contract OR won't let us cancel vendor business",
        "month",
    ),
    (
        "Kaseya, ZoomInfo & DocuSign",
        "Kaseya OR ZoomInfo OR DocuSign OR HubSpot OR Salesforce auto-renew cancel contract",
        "month",
    ),
    (
        "RingCentral, Adobe & VoIP",
        "RingCentral OR Adobe OR Zendesk OR Vonage cancellation fee auto-renew contract",
        "month",
    ),
    (
        "Cintas, Aramark & Uniforms",
        "Cintas OR Aramark OR UniFirst OR Vestis cancel contract auto-renew",
        "year",
    ),
    (
        "Stericycle, WM & GFL Waste",
        "Stericycle OR Shred-it OR Waste Management OR Republic Services OR GFL cancel contract",
        "year",
    ),
    (
        "Copier & Postage Leases",
        "copier lease OR Pitney Bowes OR Konica Minolta OR Ricoh OR Xerox auto-renew cancel",
        "year",
    ),
    (
        "Toast, Mindbody & ServiceTitan",
        "Toast POS OR Mindbody OR ServiceTitan OR Lightspeed OR Clover cancel contract renewal",
        "month",
    ),
    (
        "Canadian Telecom & POS",
        "Rogers Business OR Bell Business OR TELUS Business OR Moneris OR ADT cancel contract fee",
        "month",
    ),
    (
        "SMB Annual Billing Traps",
        "charged us for another year OR forgot to cancel annual software vendor invoice",
        "month",
    ),
]

# Serper-free-tier-compatible fallback queries (used only if TAVILY_API_KEY is not set)
X_SERPER_QUERIES: List[Tuple[str, str, str]] = [
    (
        "SaaS Auto-Renew Venting",
        "x.com status auto-renewed vendor contract cancel",
        "qdr:y",
    ),
    (
        "Twitter Auto-Renew Venting",
        "twitter auto renewed vendor contract cancel SaaS",
        "qdr:y",
    ),
    (
        "60/90-Day Notice Traps",
        "x.com 60 days notice OR 90 days notice contract renewal",
        "qdr:y",
    ),
    (
        "Evergreen & Contract Lock-Ins",
        "x.com status evergreen clause OR locked into another year vendor contract",
        "qdr:y",
    ),
    (
        "Kaseya, ZoomInfo & DocuSign",
        "x.com status Kaseya OR ZoomInfo OR DocuSign auto renew cancel",
        "qdr:y",
    ),
    (
        "RingCentral, HubSpot & Salesforce",
        "x.com status RingCentral OR HubSpot OR Salesforce auto renew cancel",
        "qdr:y",
    ),
    (
        "Cintas, Aramark & Uniforms",
        "x.com status Cintas OR Aramark OR UniFirst cancel contract",
        "qdr:y",
    ),
    (
        "Stericycle, WM & GFL Waste",
        "x.com status Stericycle OR Waste Management OR GFL cancel contract",
        "qdr:y",
    ),
    (
        "Copier & Postage Leases",
        "x.com status copier lease OR Pitney Bowes OR Konica Minolta cancel",
        "qdr:y",
    ),
    (
        "Toast, Mindbody & ServiceTitan",
        "x.com status Toast POS OR Mindbody OR ServiceTitan cancel contract",
        "qdr:y",
    ),
    (
        "Canadian Telecom & POS",
        "x.com status Rogers Business OR Bell Business OR Moneris cancel contract",
        "qdr:y",
    ),
    (
        "Recent Renewal Venting",
        "x.com status auto renewed subscription forgot to cancel annual",
        "qdr:m",
    ),
]


def _extract_x_post_id_and_handle(url: str) -> Tuple[Optional[str], str]:
    """Extract canonical X post ID (`x_<status_id>`) and @handle from an x.com or twitter.com status URL."""
    m = re.search(r"(?:x\.com|twitter\.com)/([A-Za-z0-9_]+)/status/(\d+)", url or "", re.IGNORECASE)
    if not m:
        return None, ""
    handle = m.group(1)
    status_id = m.group(2)
    return f"x_{status_id}", f"@{handle}"


def _sanitize_safe_x_reply(text: str) -> str:
    """Strip URLs, hashtags, and accidental self-promo/brand mentions so replies stay X anti-spam safe."""
    s = (text or "").strip()
    if not s:
        return ""
    s = re.sub(r"https?://\S+|www\.\S+|\btermpatrol(?:\.com)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"#\w+", "", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s[:240]


def _build_tailored_x_fallback_reply(title: str, excerpt: str, blob: str) -> str:
    """Build a casual, context-aware human X reply (<240 chars, no links, no hype) when Gemini is unavailable."""
    import random

    vendor_map = [
        ("kaseya", "Kaseya"), ("zoominfo", "ZoomInfo"), ("docusign", "DocuSign"), ("hubspot", "HubSpot"),
        ("salesforce", "Salesforce"), ("adobe", "Adobe"), ("ringcentral", "RingCentral"),
        ("cintas", "Cintas"), ("unifirst", "UniFirst"), ("aramark", "Aramark"), ("stericycle", "Stericycle"),
        ("toast", "Toast"), ("mindbody", "Mindbody"), ("servicetitan", "ServiceTitan"),
        ("rogers", "Rogers"), ("bell", "Bell"), ("moneris", "Moneris"), ("pitney bowes", "Pitney Bowes"),
        ("konica", "Konica"), ("ricoh", "Ricoh"), ("xerox", "Xerox"),
    ]
    v = next((label for key, label in vendor_map if key in blob), "")

    if v and any(k in blob for k in ("kaseya", "zoominfo", "docusign", "hubspot", "salesforce", "adobe", "ringcentral", "toast", "mindbody", "servicetitan")):
        advice = f"ugh {v} is brutal with that. I'd email your rep asking for the exact renewal clause and put non-renewal in writing today so it can't roll over again."
    elif v and any(k in blob for k in ("cintas", "unifirst", "aramark", "stericycle")):
        advice = f"yeah {v} loves those buried 90-to-180-day notice windows. Ask for the original signed PDF and send certified non-renewal notice—they usually negotiate once there's a paper trail."
    elif any(k in blob for k in ("copier", "xerox", "ricoh", "konica", "pitney bowes", "lease")):
        advice = "copier/equipment leases are the worst for this—send certified non-renewal straight to the leasing company address now and ask for written return steps."
    else:
        advice = "been burned by this too—I'd pull the signed PDF to check if they require certified mail and get non-renewal in writing today so it can't roll over again."

    closings = [
        "Keep the timestamp or receipt.",
        "Having it in writing usually changes their tone fast.",
        "Hope you get out of it cleanly.",
    ]
    return f"{advice} {random.choice(closings)}"[:240]


def _heuristic_score_and_draft_x(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    high_intent = (
        "auto-renew", "auto renew", "auto-renewed", "auto renewed", "auto-renewal",
        "evergreen", "cancellation notice", "notice period", "missed renewal",
        "locked in", "stuck in a contract", "won't let us cancel", "vendor cancellation",
        "forgot to cancel", "60 days notice", "90 days notice", "30 days notice",
        "charged us for another year", "cancellation window", "termination fee",
    )
    vendor_traps = (
        "kaseya", "zoominfo", "docusign", "hubspot", "salesforce", "adobe",
        "cintas", "unifirst", "aramark", "vestis", "stericycle", "shred-it",
        "waste management", "republic services", "gfl", "pitney bowes",
        "copier lease", "konica", "ricoh", "xerox", "servicetitan", "mindbody",
        "idexx", "toast", "lightspeed", "clover", "moneris", "ringcentral",
        "rogers business", "bell business", "telus business", "adt",
    )
    b2b_terms = ("vendor", "contract", "renewal", "saas", "b2b", "company", "business", "office", "billing", "invoice")
    consumer_noise = ("netflix", "spotify", "xbox", "playstation", "hulu", "tinder", "bumble", "planet fitness")

    out: Dict[str, Dict[str, Any]] = {}
    for c in candidates:
        title = str(c.get("title") or "")
        excerpt = str(c.get("post_excerpt") or "")
        blob = f"{title} {excerpt}".lower()

        hi_hits = [t for t in high_intent if t in blob]
        vt_hits = [t for t in vendor_traps if t in blob]
        b2b_hits = [t for t in b2b_terms if t in blob]
        noise_hits = [t for t in consumer_noise if t in blob]

        score = 30 + min(50, len(hi_hits) * 28) + min(35, len(vt_hits) * 25) + min(20, len(b2b_hits) * 7)
        if noise_hits:
            score -= 40
        score = max(0, min(100, score))

        matched = (hi_hits + vt_hits)[:3]
        pain = (
            f"Mentions {', '.join(matched)} — likely B2B vendor renewal or cancellation headache."
            if matched
            else "Potential B2B vendor contract renewal post on X."
        )
        out[c["x_post_id"]] = {
            "relevance_score": score,
            "pain_summary": pain,
            "draft_reply": _build_tailored_x_fallback_reply(title, excerpt, blob),
        }
    return out


def _score_and_draft_x_with_gemini(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Score X posts (0-100) and draft concise (<240 chars) peer-tone replies via Gemini, with tailored fallback."""
    if not candidates:
        return {}
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return _heuristic_score_and_draft_x(candidates)
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception:
        return _heuristic_score_and_draft_x(candidates)

    compact_posts = [
        {
            "id": c["x_post_id"],
            "author": c.get("author_handle") or "",
            "title": c["title"],
            "excerpt": (c.get("post_excerpt") or "")[:500],
        }
        for c in candidates
    ]

    prompt = (
        "You are an experienced small-business owner / ops peer scrolling X (Twitter) who knows vendor contracts and auto-renewal traps inside out.\n"
        "Analyze each X post and decide if the author is dealing with a B2B vendor contract renewal, evergreen clause, cancellation fee, missed notice window, or vendor billing headache.\n\n"
        "Score each post 0-100 on relevance.\n\n"
        "STRICT RULES for draft_reply (X ANTI-SPAM / INAUTHENTIC-BEHAVIOR SAFE):\n"
        "1. **React to THEIR specific tweet first**: Reference a concrete detail from what they actually posted (the vendor name, the 50% fee, the annual lock-in, etc.) so it clearly sounds like a real human who read their tweet.\n"
        "2. **Give 100% pure, genuinely helpful casual advice**: Offer 1 short, practical tip on how to push back or handle it—using informal, relaxed X language (contractions, natural phrasing). Zero corporate tone.\n"
        "3. **ZERO self-promotion or spam triggers**: Do NOT mention any product, app, or brand name (never mention TermPatrol). Do NOT say 'I built a tool', 'check out', 'DM me', or 'link in bio'. NO links/URLs, NO hashtags, NO emojis, NO repetitive phrasing, NO exclamation-mark hype. Let your X bio do the work passively.\n"
        "4. Keep the total reply strictly under 220 characters so it reads like a natural human reply.\n\n"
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
                        "draft_reply": _sanitize_safe_x_reply(str(item.get("draft_reply") or "")),
                    }
            if out:
                return out
        except Exception as exc:
            logger.warning(f"X Gemini scorer {model_name} failed (falling back to keyword scorer): {exc}")
            continue
    return _heuristic_score_and_draft_x(candidates)


def regenerate_x_reply_for_lead(lead: Dict[str, Any]) -> str:
    """Regenerate a tailored <240-char peer-tone reply for a single saved X lead."""
    if not lead:
        return ""
    cand = {
        "x_post_id": str(lead.get("x_post_id") or f"x_{lead.get('id')}"),
        "author_handle": str(lead.get("author_handle") or ""),
        "title": str(lead.get("title") or ""),
        "post_excerpt": str(lead.get("post_excerpt") or ""),
    }
    res = _score_and_draft_x_with_gemini([cand])
    item = res.get(cand["x_post_id"]) or {}
    return str(item.get("draft_reply") or "").strip()


def scan_x_communities(min_save_score: int = 38) -> Dict[str, Any]:
    """
    Search public X/Twitter posts via Tavily API (`TAVILY_API_KEY`, Tier 1 with
    `include_domains=["x.com", "twitter.com"]`) or Serper.dev (`SERPER_API_KEY`, Tier 2),
    deduplicate in MySQL, score & draft peer-tone replies (<240 chars, no links),
    and persist qualifying leads.
    """
    import random

    tavily_key = (os.environ.get("TAVILY_API_KEY") or "").strip()
    serper_key = (os.environ.get("SERPER_API_KEY") or "").strip()
    if not tavily_key and not serper_key:
        return {
            "ok": False,
            "warning": "Neither TAVILY_API_KEY nor SERPER_API_KEY is configured on Railway.",
            "queries_run": 0,
            "posts_fetched": 0,
            "duplicates_skipped": 0,
            "leads_saved": 0,
        }

    candidates_by_id: Dict[str, Dict[str, Any]] = {}
    queries_run = 0
    search_mode = "tavily" if tavily_key else "serper_dev"

    if tavily_key:
        # Always run the 2 freshest queries + 6 rotated vendor/topic queries (8 Tavily credits per scan)
        pinned = [X_TAVILY_QUERIES[0], X_TAVILY_QUERIES[1]]
        rest = list(X_TAVILY_QUERIES[2:])
        random.shuffle(rest)
        selected_tavily = pinned + rest[:6]

        for topic_name, q_str, time_range in selected_tavily:
            queries_run += 1
            try:
                payload = {
                    "api_key": tavily_key,
                    "query": q_str,
                    "search_depth": "basic",
                    "max_results": 15,
                    "include_domains": ["x.com", "twitter.com"],
                    "time_range": time_range,
                }
                req = urllib.request.Request(
                    "https://api.tavily.com/search",
                    data=json.dumps(payload).encode("utf-8"),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                )
                with urllib.request.urlopen(req, timeout=14) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                for item in (data.get("results") or []):
                    url = str(item.get("url") or "").strip()
                    pid, handle = _extract_x_post_id_and_handle(url)
                    if not pid or pid in candidates_by_id:
                        continue
                    title = str(item.get("title") or "").strip()
                    snippet = str(item.get("content") or "").strip()
                    candidates_by_id[pid] = {
                        "x_post_id": pid,
                        "author_handle": handle,
                        "title": title[:500] or f"Post by {handle}",
                        "post_url": url[:500],
                        "post_excerpt": snippet[:1200],
                        "matched_topic": topic_name[:120],
                    }
            except Exception as exc:
                logger.warning(f"Tavily X search failed for {topic_name}: {exc}")
                continue
    else:
        # Fallback to Serper.dev plain queries
        selected_queries = list(X_SERPER_QUERIES)
        random.shuffle(selected_queries)

        def _run_serper_x_query(topic_name: str, q_str: str, tbs: str, page: int = 1) -> int:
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
                    pid, handle = _extract_x_post_id_and_handle(url)
                    if not pid or pid in candidates_by_id:
                        continue
                    title = str(item.get("title") or "").strip()
                    snippet = str(item.get("snippet") or "").strip()
                    candidates_by_id[pid] = {
                        "x_post_id": pid,
                        "author_handle": handle,
                        "title": title[:500] or f"Post by {handle}",
                        "post_url": url[:500],
                        "post_excerpt": snippet[:1200],
                        "matched_topic": topic_name[:120],
                    }
                    added += 1
            except Exception as exc:
                logger.warning(f"Serper.dev X search failed for {topic_name} (p{page}): {exc}")
            return added

        for topic_name, q_str, tbs in selected_queries:
            queries_run += 1
            _run_serper_x_query(topic_name, q_str, tbs, page=1)

    all_candidates = list(candidates_by_id.values())
    existing_ids = get_existing_x_post_ids([c["x_post_id"] for c in all_candidates])
    new_candidates = [c for c in all_candidates if c["x_post_id"] not in existing_ids]

    saved_count = 0
    for i in range(0, min(len(new_candidates), 60), 12):
        batch = new_candidates[i:i + 12]
        scores_map = _score_and_draft_x_with_gemini(batch)
        for c in batch:
            sdata = scores_map.get(c["x_post_id"])
            if not sdata or int(sdata.get("relevance_score") or 0) < min_save_score:
                continue
            if upsert_x_lead(
                x_post_id=c["x_post_id"],
                title=c["title"],
                post_url=c["post_url"],
                author_handle=c.get("author_handle") or "",
                post_excerpt=c.get("post_excerpt") or "",
                matched_topic=c.get("matched_topic") or "",
                relevance_score=int(sdata.get("relevance_score") or 0),
                pain_summary=sdata.get("pain_summary") or "",
                draft_reply=sdata.get("draft_reply") or "",
            ):
                saved_count += 1

    return {
        "ok": True,
        "mode": search_mode,
        "queries_run": queries_run,
        "posts_fetched": len(all_candidates),
        "duplicates_skipped": len(existing_ids),
        "new_scored": len(new_candidates),
        "leads_saved": saved_count,
    }


def send_daily_x_digest(to_email: Optional[str] = None, min_score: int = 42) -> Dict[str, Any]:
    """Send a Human-in-the-Loop (HITL) daily email digest of new high-scoring X posts via Resend."""
    recipient = (
        to_email
        or os.environ.get("X_DIGEST_EMAIL")
        or os.environ.get("REDDIT_DIGEST_EMAIL")
        or "admin@termpatrol.com"
    ).strip()
    leads = get_undigested_x_leads(min_score=min_score, limit=15)
    if not leads:
        return {"ok": True, "sent": False, "count": 0, "message": "No new undigested X leads to email."}

    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"ok": False, "sent": False, "count": len(leads), "message": "RESEND_API_KEY is not configured."}

    today_label = date.today().strftime("%b %d, %Y")
    subject = f"TermPatrol X (Twitter) HITL Digest ({len(leads)} lead{'s' if len(leads) != 1 else ''}) · {today_label}"

    text_blocks = [
        f"TermPatrol Daily X Community Digest — {today_label}",
        "Review and copy ready-to-post replies in Admin: https://termpatrol.com/admin?tab=x\n",
    ]
    html_cards = []
    for ld in leads:
        handle = html.escape(str(ld.get("author_handle") or "@user"))
        title = html.escape(str(ld.get("title") or ""))
        url = html.escape(str(ld.get("post_url") or ""))
        score = int(ld.get("relevance_score") or 0)
        pain = html.escape(str(ld.get("pain_summary") or ""))
        draft = html.escape(str(ld.get("draft_reply") or "")).replace("\n", "<br>")

        text_blocks.append(
            f"[{score}/100] {ld.get('author_handle') or ''} — {ld.get('title')}\n"
            f"URL: {ld.get('post_url')}\n"
            f"Pain: {ld.get('pain_summary')}\n"
            f"Draft Reply:\n{ld.get('draft_reply')}\n"
            + ("-" * 60)
        )
        html_cards.append(
            f"<div style='border:1px solid #e2e8f0;border-radius:14px;padding:16px;margin-bottom:14px;background:#ffffff;'>"
            f"<div style='font-size:12px;color:#0f172a;font-weight:700;margin-bottom:4px;'>{handle} &middot; Score {score}/100</div>"
            f"<div style='font-size:15px;font-weight:700;color:#0f172a;margin-bottom:6px;'>"
            f"<a href='{url}' style='color:#0f172a;text-decoration:none;'>{title}</a></div>"
            f"<div style='font-size:13px;color:#475569;margin-bottom:10px;'><strong>Pain:</strong> {pain}</div>"
            f"<div style='background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px;font-size:13px;color:#1e293b;line-height:1.55;'>"
            f"<div style='font-size:11px;font-weight:700;color:#64748b;text-transform:uppercase;margin-bottom:4px;'>Ready-to-Post X Reply</div>"
            f"{draft}</div>"
            f"<div style='margin-top:10px;'><a href='{url}' style='font-size:12px;font-weight:700;color:#4f46e5;'>Open on X &rarr;</a></div>"
            f"</div>"
        )

    html_body = (
        "<div style='font-family:sans-serif;max-width:680px;margin:0 auto;color:#0f172a;'>"
        f"<h2 style='margin-bottom:4px;'>X (Twitter) Community Listener Digest ({len(leads)} new)</h2>"
        f"<p style='font-size:13px;color:#475569;margin-top:0;'>Human-in-the-Loop review for {today_label}. "
        "<a href='https://termpatrol.com/admin?tab=x' style='color:#4f46e5;font-weight:600;'>Open Admin X Tab &rarr;</a></p>"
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
                mark_x_leads_digested([int(ld["id"]) for ld in leads])
                return {"ok": True, "sent": True, "count": len(leads), "resend_id": str(resp_data["id"]), "to": recipient}
            return {"ok": False, "sent": False, "count": len(leads), "message": f"Unexpected Resend status {resp.status}"}
    except Exception as exc:
        logger.warning(f"Failed sending X HITL digest to {recipient}: {exc}")
        return {"ok": False, "sent": False, "count": len(leads), "message": str(exc)}


def run_daily_x_listener_if_due() -> Optional[Dict[str, Any]]:
    """Run X Community Listener + HITL digest once per day at or after 08:00."""
    now = datetime.now()
    if now.hour < 8:
        return None
    today_ymd = now.strftime("%Y-%m-%d")
    if not claim_daily_x_listener_run(today_ymd):
        return None
    logger.info(f"Running daily X Community Listener for {today_ymd}...")
    scan_res = scan_x_communities()
    digest_res = send_daily_x_digest()
    update_daily_x_listener_run(
        run_date_ymd=today_ymd,
        posts_scanned=int(scan_res.get("posts_fetched") or 0),
        leads_saved=int(scan_res.get("leads_saved") or 0),
        digest_sent=bool(digest_res.get("sent")),
    )
    logger.info(f"Daily X Listener complete: scan={scan_res}, digest={digest_res}")
    return {"scan": scan_res, "digest": digest_res}
