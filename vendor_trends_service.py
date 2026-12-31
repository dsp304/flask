"""
Vendor Renewal Watch — 3-Gate Deduplicated Issue Trend Extractor.

Pipeline:
  - Gate 1 (MySQL Pre-Filter + Exact Post Dedup):
      Pulls Reddit & X leads with relevance_score >= 70, status != 'dismissed',
      excluding any post_key already recorded in vendor_trend_processed_posts.
  - Gate 2 (AI Quality Filter + Semantic Dedup against Published & Draft Trends):
      Batches unprocessed posts to Gemini alongside existing issue titles per vendor.
      Each post is classified as:
        * SKIP           -> vague rant or non-contract issue (marked processed & dropped)
        * MATCH_EXISTING -> already captured by a published or draft trend (increments mention_count)
        * NEW_ISSUE      -> genuinely new contract/renewal friction (saved as neutral, anonymized 'draft')
  - Gate 3 (Human Approval in /admin):
      Admin reviews only genuinely new drafts and clicks Publish (or Delete).
"""

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from cancellation_guides import VENDOR_GUIDES
from db import (
    claim_daily_vendor_trend_sync_run,
    create_vendor_issue_trend,
    get_high_signal_unprocessed_social_posts,
    increment_vendor_issue_trend_mention,
    list_vendor_issue_trends,
    mark_vendor_trend_post_processed,
    update_daily_vendor_trend_sync_run,
)

logger = logging.getLogger(__name__)

GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")

# Canonical alias map -> (vendor_slug, vendor_name, category)
_KNOWN_VENDOR_ALIASES: List[Tuple[Tuple[str, ...], str, str, str]] = [
    (("cintas",), "cintas", "Cintas", "Uniforms, Linens & Facility Services"),
    (("stericycle", "shred-it", "shredit"), "stericycle", "Stericycle / Shred-it", "Medical Waste & Document Shredding"),
    (("aramark", "vestis"), "aramark", "Aramark / Vestis", "Uniform, Linen & Mat Rentals"),
    (("waste management", "wm.com"), "waste-management", "Waste Management (WM)", "Commercial Dumpster & Hauling"),
    (("republic services",), "republic-services", "Republic Services", "Commercial Waste & Recycling"),
    (("pitney bowes",), "pitney-bowes", "Pitney Bowes", "Postage Meter & Mailing Leases"),
    (("konica minolta", "konica"), "konica-minolta", "Konica Minolta", "Multifunction Printer & Copier Leases"),
    (("adt commercial", "everon", "adt "), "adt-commercial", "ADT Commercial / Everon", "Business Alarm & Security Monitoring"),
    (("toast pos", "toasttab", "toast "), "toast", "Toast POS", "Restaurant Point-of-Sale & Software"),
    (("mindbody",), "mindbody", "Mindbody", "Salon, Spa & Fitness Studio Software"),
    (("henry schein", "dentrix"), "henry-schein", "Henry Schein / Dentrix", "Dental Software & Equipment Service"),
    (("otis elevator", "otis "), "otis-elevator", "Otis Elevator", "Commercial Elevator Maintenance"),
    (("iron mountain",), "iron-mountain", "Iron Mountain", "Document Storage & Shredding"),
    (("kaseya", "datto", "it glue", "autotask"), "kaseya", "Kaseya / Datto", "MSP & IT Platform Agreements"),
    (("servicetitan", "service titan"), "servicetitan", "ServiceTitan", "HVAC, Plumbing & Home Services Software"),
    (("rogers business", "rogers "), "rogers-business", "Rogers Business", "Canadian Business Telecom, Internet & VoIP"),
    (("bell business", "bell canada"), "bell-business", "Bell Business (Bell Canada)", "Canadian Business Telecom, Internet & VoIP"),
    (("telus business security", "adt canada"), "telus-business-security", "TELUS Business Security", "Canadian Security & Monitoring"),
    (("telus business", "telus "), "telus-business", "TELUS Business", "Canadian Business Telecom, Internet & VoIP"),
    (("ringcentral",), "ringcentral-canada", "RingCentral", "Business VoIP & Cloud Phone"),
    (("moneris",), "moneris", "Moneris", "Canadian Payment Processing & POS"),
    (("global payments",), "global-payments-canada", "Global Payments Canada", "Canadian Payment Processing & POS"),
    (("clover", "fiserv"), "clover-canada", "Clover (Fiserv)", "Payment Processing & POS"),
    (("lightspeed",), "lightspeed-commerce", "Lightspeed Commerce", "Payment Processing & POS"),
    (("gfl environmental", "gfl "), "gfl-environmental", "GFL Environmental", "Commercial Waste & Recycling"),
    (("canadian linen", "alsco"), "canadian-linen", "Canadian Linen / Alsco", "Uniform & Linen Rentals"),
    (("ecolab",), "ecolab-canada", "Ecolab", "Commercial Sanitation & Equipment"),
    (("gardaworld", "paladin security"), "gardaworld-paladin", "GardaWorld / Paladin Security", "Commercial Security Services"),
    (("ricoh", "xerox"), "ricoh-xerox-canada", "Ricoh / Xerox", "Office Copier & Equipment Leasing"),
    (("adp ", "adp canada", "workforce now"), "adp-canada", "ADP", "Payroll & HR Software"),
    (("rcap", "econolease"), "rcap-econolease", "RCAP Leasing / Econolease", "Commercial Equipment Leasing"),
    (("yellow pages",), "yellow-pages-canada", "Yellow Pages Canada", "Digital Ads & Directory"),
    # Common non-guide B2B vendors that frequently show up on Reddit/X
    (("zoominfo",), "zoominfo", "ZoomInfo", "B2B Sales & Data Software"),
    (("docusign",), "docusign", "DocuSign", "B2B SaaS & eSignature"),
    (("hubspot",), "hubspot", "HubSpot", "CRM & Marketing Software"),
    (("salesforce",), "salesforce", "Salesforce", "CRM & Enterprise Software"),
    (("adobe",), "adobe", "Adobe", "Business Software Subscriptions"),
    (("unifirst",), "unifirst", "UniFirst", "Uniform, Linen & Mat Rentals"),
    (("connectwise",), "connectwise", "ConnectWise", "MSP & IT Platform Agreements"),
]

_GUIDE_SLUGS = {g["slug"] for g in VENDOR_GUIDES}


def _resolve_vendor_identity(raw_vendor_name: str, fallback_blob: str = "") -> Tuple[str, str, str]:
    """Map an extracted vendor string or post text to a canonical (slug, name, category)."""
    check_text = f" {(raw_vendor_name or '').lower()} {(fallback_blob or '').lower()} "
    for aliases, slug, label, cat in _KNOWN_VENDOR_ALIASES:
        if any(a in check_text for a in aliases):
            return slug, label, cat
    clean_name = (raw_vendor_name or "").strip()[:80]
    if clean_name and clean_name.lower() not in ("unknown", "general", "vendor", "none", "n/a"):
        slug = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-")[:60] or "other"
        return slug, clean_name, "B2B Vendor Agreements"
    return "general-b2b", "General Commercial Vendors", "B2B Vendor Agreements"


def _sanitize_neutral_copy(text: str) -> str:
    """Remove URLs, Reddit/X handles, and overly aggressive/defamatory words."""
    s = (text or "").strip()
    s = re.sub(r"https?://\S+|www\.\S+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:^|\s)[@u]/[A-Za-z0-9_-]+", "", s)
    s = re.sub(r"\b(scam|scammers|fraud|fraudulent|criminal|thieves|stealing)\b", "disputed practice", s, flags=re.IGNORECASE)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def sync_vendor_trends_from_social(min_score: int = 65, max_posts: int = 25) -> Dict[str, Any]:
    """
    Execute Gate 1 (unprocessed high-score posts) + Gate 2 (Gemini quality filter &
    semantic deduplication against existing published + draft trends).
    New trends are saved as 'draft' for Gate 3 human approval in /admin.
    """
    candidates = get_high_signal_unprocessed_social_posts(min_score=min_score, limit=max_posts)
    if not candidates:
        return {
            "ok": True,
            "posts_reviewed": 0,
            "new_drafts": 0,
            "matched_existing": 0,
            "skipped": 0,
            "message": f"No new unprocessed Reddit/X posts with score >= {min_score}.",
        }

    existing_trends = list_vendor_issue_trends(status_filter=None, limit=250)
    existing_compact = [
        {
            "id": t["id"],
            "vendor_slug": t["vendor_slug"],
            "vendor_name": t["vendor_name"],
            "issue_title": t["issue_title"],
            "status": t["status"],
        }
        for t in existing_trends
    ]

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    decisions: List[Dict[str, Any]] = []

    if api_key:
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=api_key)

            prompt = (
                "You are a neutral B2B contract analyst curating a public 'Vendor Renewal Watch' resource for small businesses.\n"
                "For each NEW_POST below, apply Gate 2 (Quality Filter + Semantic Deduplication):\n\n"
                "QUALITY GATE — Return action='SKIP' UNLESS the post clearly involves ALL THREE:\n"
                "1. An identifiable commercial vendor (e.g., Cintas, Kaseya, Stericycle, Moneris, ZoomInfo, Xerox, etc.).\n"
                "2. A concrete contract, renewal, billing, notice-window, liquidated-damages, price-escalator, or hardware-return mechanic (skip generic customer-service gripes or software bugs).\n"
                "3. A practical takeaway useful to another business owner before signing or renewing.\n\n"
                "DEDUPLICATION GATE — Compare against EXISTING_TRENDS (both published and draft):\n"
                "- If the vendor + core contract friction is ALREADY captured by an item in EXISTING_TRENDS, return:\n"
                "  {\"post_key\": \"...\", \"action\": \"MATCH_EXISTING\", \"matched_trend_id\": <existing_id>}\n"
                "- If it is a genuinely NEW contract friction point for that vendor not in EXISTING_TRENDS (and not a duplicate of another post in this same batch), return:\n"
                "  {\"post_key\": \"...\", \"action\": \"NEW_ISSUE\", \"vendor_name\": \"...\", \"friction_type\": \"Auto-Renewal | Notice Window | Early Termination Fee | Price Escalator | Equipment Return | Billing After Cancel\", \"issue_title\": \"Short neutral 5-10 word title\", \"issue_summary\": \"1-2 neutral, anonymized sentences starting with 'Business owners report...' or 'Merchants frequently note...' — ZERO usernames, ZERO URLs, ZERO defamatory words like scam/fraud.\"}\n"
                "- Otherwise return: {\"post_key\": \"...\", \"action\": \"SKIP\"}\n\n"
                f"EXISTING_TRENDS:\n{json.dumps(existing_compact, ensure_ascii=False)}\n\n"
                f"NEW_POSTS:\n{json.dumps(candidates, ensure_ascii=False)}\n\n"
                "Return ONLY a valid JSON array with one object per post_key."
            )

            for model_name in GEMINI_MODELS:
                try:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.2,
                            response_mime_type="application/json",
                        ),
                    )
                    raw = (getattr(resp, "text", "") or "").strip()
                    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
                    if fence:
                        raw = fence.group(1).strip()
                    parsed = json.loads(raw or "[]")
                    if isinstance(parsed, list) and parsed:
                        decisions = parsed
                        break
                except Exception as exc:
                    logger.warning(f"Vendor trends Gemini model {model_name} failed: {exc}")
                    continue
        except Exception as exc:
            logger.warning(f"Vendor trends Gemini init failed: {exc}")

    # Map decisions by post_key
    dec_by_key = {str(d.get("post_key") or ""): d for d in decisions if isinstance(d, dict)}
    valid_existing_ids = {t["id"] for t in existing_trends}
    # In-batch dedup guard: (vendor_slug, normalized_title_tokens) -> trend_id
    batch_created: Dict[Tuple[str, str], int] = {}

    new_drafts = 0
    matched_existing = 0
    skipped = 0

    for c in candidates:
        pkey = c["post_key"]
        plat = c["source_platform"]
        d = dec_by_key.get(pkey)

        if not d:
            # If Gemini wasn't available, don't mark processed so a later sync can retry
            if not decisions:
                continue
            mark_vendor_trend_post_processed(pkey, plat, "SKIP", None)
            skipped += 1
            continue

        action = str(d.get("action") or "SKIP").strip().upper()

        if action == "MATCH_EXISTING":
            try:
                tid = int(d.get("matched_trend_id") or 0)
            except (ValueError, TypeError):
                tid = 0
            if tid in valid_existing_ids:
                increment_vendor_issue_trend_mention(tid)
                mark_vendor_trend_post_processed(pkey, plat, "MATCH_EXISTING", tid)
                matched_existing += 1
            else:
                mark_vendor_trend_post_processed(pkey, plat, "SKIP", None)
                skipped += 1

        elif action == "NEW_ISSUE":
            v_slug, v_name, v_cat = _resolve_vendor_identity(
                str(d.get("vendor_name") or ""),
                f"{c.get('title', '')} {c.get('excerpt', '')}",
            )
            title = _sanitize_neutral_copy(str(d.get("issue_title") or ""))[:220]
            summary = _sanitize_neutral_copy(str(d.get("issue_summary") or ""))[:1000]
            ftype = str(d.get("friction_type") or "Auto-Renewal").strip()[:64]

            if not title or not summary or v_slug == "general-b2b":
                mark_vendor_trend_post_processed(pkey, plat, "SKIP", None)
                skipped += 1
                continue

            # Guard against duplicate NEW_ISSUE items within the same batch
            norm_key = (v_slug, re.sub(r"[^a-z0-9]+", "", ftype.lower()))
            if norm_key in batch_created:
                existing_batch_id = batch_created[norm_key]
                increment_vendor_issue_trend_mention(existing_batch_id)
                mark_vendor_trend_post_processed(pkey, plat, "MATCH_EXISTING", existing_batch_id)
                matched_existing += 1
                continue

            new_id = create_vendor_issue_trend(
                vendor_slug=v_slug,
                vendor_name=v_name,
                category=v_cat,
                issue_title=title,
                issue_summary=summary,
                friction_type=ftype,
                status="draft",
            )
            if new_id:
                batch_created[norm_key] = new_id
                valid_existing_ids.add(new_id)
                mark_vendor_trend_post_processed(pkey, plat, "NEW_ISSUE", new_id)
                new_drafts += 1
            else:
                mark_vendor_trend_post_processed(pkey, plat, "SKIP", None)
                skipped += 1
        else:
            mark_vendor_trend_post_processed(pkey, plat, "SKIP", None)
            skipped += 1

    return {
        "ok": True,
        "posts_reviewed": len(candidates),
        "new_drafts": new_drafts,
        "matched_existing": matched_existing,
        "skipped": skipped,
        "message": (
            f"Reviewed {len(candidates)} high-signal posts (score >= {min_score}): "
            f"{new_drafts} new draft(s) queued for approval, {matched_existing} matched existing trend(s), {skipped} skipped."
            if decisions
            else "Gemini API unavailable for trend extraction — no posts were marked processed; retry when Gemini quota is active."
        ),
    }


def get_grouped_published_vendor_trends() -> List[Dict[str, Any]]:
    """Group published vendor_issue_trends by vendor for the public /vendor-watch page."""
    rows = list_vendor_issue_trends(status_filter="published", limit=200)
    by_slug: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        slug = r["vendor_slug"]
        if slug not in by_slug:
            by_slug[slug] = {
                "vendor_slug": slug,
                "vendor_name": r["vendor_name"],
                "category": r["category"],
                "has_cancel_guide": slug in _GUIDE_SLUGS,
                "total_mentions": 0,
                "latest_seen": r["last_seen_at"],
                "issues": [],
            }
        grp = by_slug[slug]
        grp["total_mentions"] += int(r["mention_count"] or 1)
        if r["last_seen_at"] and r["last_seen_at"] > grp["latest_seen"]:
            grp["latest_seen"] = r["last_seen_at"]
        grp["issues"].append(r)

    grouped = list(by_slug.values())
    grouped.sort(key=lambda g: (-g["total_mentions"], g["vendor_name"].lower()))
    return grouped


def run_daily_vendor_trends_sync_if_due() -> Optional[Dict[str, Any]]:
    """
    Runs automatically once per day at or after 08:00 right after the daily
    Reddit & X listeners finish pulling fresh posts.
    Atomic DB claim prevents duplicate runs across multi-worker Gunicorn.
    """
    now = datetime.now()
    if now.hour < 8:
        return None
    today_ymd = now.strftime("%Y-%m-%d")
    if not claim_daily_vendor_trend_sync_run(today_ymd):
        return None
    logger.info(f"Running daily Vendor Renewal Watch trend sync for {today_ymd}...")
    res = sync_vendor_trends_from_social(min_score=65, max_posts=30)
    update_daily_vendor_trend_sync_run(
        run_date_ymd=today_ymd,
        posts_reviewed=int(res.get("posts_reviewed") or 0),
        new_drafts=int(res.get("new_drafts") or 0),
        matched_existing=int(res.get("matched_existing") or 0),
        skipped=int(res.get("skipped") or 0),
    )
    logger.info(f"Daily Vendor Watch sync complete: {res}")
    return res
