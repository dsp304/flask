"""
AI Lead Generation Service for TermPatrol Admin Console.
Researches real B2B businesses tailored to each TermPatrol vertical using Google Gemini
(with Google Search grounding when available, falling back to structured generation).
"""

import concurrent.futures
import json
import logging
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

from extractor import get_genai_client
from verticals import VERTICAL_CONFIGS

logger = logging.getLogger(__name__)


class LeadSocialMedia(BaseModel):
    linkedin: str = Field(default="", description="Company LinkedIn URL or handle if known.")
    twitter: str = Field(default="", description="Company X/Twitter URL or handle if known.")
    facebook: str = Field(default="", description="Company Facebook URL if known.")
    instagram: str = Field(default="", description="Company Instagram URL or handle if known.")


class VerticalLeadItem(BaseModel):
    business_name: str = Field(description="Official business or organization name.")
    industry_subsegment: str = Field(description="Specific niche within the vertical (e.g., Commercial Multifamily PM, Multi-Location Dental DSO).")
    address: str = Field(description="Headquarters or primary office street/city/state/country address.")
    website: str = Field(description="Official company website URL (https://...).")
    email_addresses: List[str] = Field(default_factory=list, description="Public contact, info, procurement, or partnership email addresses.")
    phone: str = Field(default="", description="Public main phone number.")
    social_media: LeadSocialMedia = Field(default_factory=LeadSocialMedia)
    key_decision_maker: str = Field(default="", description="Practical small-business contact role (e.g., Office Manager, Clinic Manager, Practice Manager, Property Manager, Operations Manager — avoid formal C-suite titles like Chief Operating Officer or VP).")
    why_termpatrol_fits: str = Field(description="Concise 1-sentence explanation of why this business benefits from TermPatrol contract renewal tracking.")


class VerticalLeadBatch(BaseModel):
    leads: List[VerticalLeadItem] = Field(default_factory=list)


def verify_website_online(url: str, timeout: float = 4.5) -> Tuple[bool, str]:
    """
    Verify that a lead's website URL is syntactically valid, resolves, and responds online.
    Returns (is_online, normalized_url).
    """
    raw = (url or "").strip()
    if not raw:
        return False, ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    parsed = urllib.parse.urlparse(raw)
    if not parsed.netloc or "." not in parsed.netloc:
        return False, raw

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(raw, method=method, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", 200) or 200
                final_url = resp.geturl() or raw
                if 200 <= code < 400:
                    return True, final_url
        except urllib.error.HTTPError as he:
            # 403/429 often come from Cloudflare/WAF on real active websites; 405 means HEAD not allowed -> try GET
            if he.code == 405 and method == "HEAD":
                continue
            if he.code in (401, 403, 429):
                return True, raw
            return False, raw
        except Exception:
            if method == "HEAD":
                continue
            return False, raw
    return False, raw


def filter_verified_online_leads(leads: List[Dict[str, Any]], max_count: int = 20) -> List[Dict[str, Any]]:
    """Concurrently verify lead websites and return only leads whose websites are online."""
    if not leads:
        return []

    def _check(lead: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ok, norm_url = verify_website_online(str(lead.get("website") or ""), timeout=3)
        if not ok:
            return None
        copy = dict(lead)
        copy["website"] = norm_url
        copy["website_verified"] = True
        return copy

    verified: List[Dict[str, Any]] = []
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=16)
    try:
        futures = [pool.submit(_check, ld) for ld in leads]
        for fut in concurrent.futures.as_completed(futures, timeout=12):
            try:
                res = fut.result()
            except Exception:
                res = None
            if res is not None:
                verified.append(res)
                if len(verified) >= max_count:
                    break
    except concurrent.futures.TimeoutError:
        logger.info(f"Website verification reached 12s budget with {len(verified)} verified leads.")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return verified


def classify_lead_reply_interest(
    subject: str,
    body_text: str,
    business_name: str = "",
) -> Dict[str, str]:
    """
    Classify an inbound email reply from a contacted lead at hello@termpatrol.com
    into ('interested', 'not_interested', 'auto_reply', 'replied') with a 1-line summary.
    """
    combined = f"Subject: {subject}\n\n{body_text}".strip()
    low = combined.lower()

    # Fast deterministic checks for out-of-office / bounce / unsubscribe
    if any(k in low for k in ("out of office", "automatic reply", "auto-reply", "delivery status notification", "undeliverable", "mailer-daemon")):
        return {"status": "auto_reply", "summary": "Automated out-of-office or delivery notice."}
    if any(k in low for k in ("unsubscribe", "remove me", "not interested", "no thanks", "stop emailing")):
        return {"status": "not_interested", "summary": "Lead declined or requested removal."}

    try:
        client = get_genai_client()
        prompt = (
            f"Classify this email reply from B2B prospect '{business_name or 'Lead'}' sent to hello@termpatrol.com.\n"
            "Return JSON with:\n"
            '- "status": one of "interested" (asks for info, pricing, demo, call, forwards to colleague, or expresses interest), '
            '"not_interested", "auto_reply", or "replied" (neutral/unclear).\n'
            '- "summary": concise 1-sentence summary of what the lead said.\n\n'
            f"{combined[:2500]}"
        )
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        data = json.loads((getattr(resp, "text", "") or "{}").strip())
        st = str(data.get("status") or "replied").strip().lower()
        if st not in ("interested", "not_interested", "auto_reply", "replied"):
            st = "replied"
        return {"status": st, "summary": str(data.get("summary") or body_text[:180]).strip()}
    except Exception:
        if any(k in low for k in ("demo", "pricing", "call", "schedule", "interested", "tell me more", "sounds good", "let's talk", "meeting")):
            return {"status": "interested", "summary": body_text[:180].strip()}
        return {"status": "replied", "summary": body_text[:180].strip()}


def draft_and_review_outreach_email(
    vertical_id: str,
    sample_leads: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Two-agent outreach email pipeline:
    1) Drafting Agent writes a first draft for the selected vertical.
    2) Reviewer Agent rewrites it in plain layman's terms for non-technical office managers,
       ensuring 2+ vertical-specific examples covering both major AND smaller contracts (like supplies).
    Returns the reviewed draft + review notes for final admin approval before sending.
    """
    clean_v = (vertical_id or "general_b2b").strip()
    if clean_v not in VERTICAL_CONFIGS:
        clean_v = "general_b2b"
    v_cfg = VERTICAL_CONFIGS[clean_v]
    v_name = v_cfg.get("display_name", "General Business")
    cats = ", ".join(v_cfg.get("categories", []))

    vertical_small_examples = {
        "property_mgmt": "elevator/HVAC service agreements as well as smaller recurring contracts like landscaping, snow removal, janitorial, or building supplies",
        "dental_medical": "imaging/chair equipment leases as well as smaller recurring contracts like clinical/office supplies, linen & sterilization, or medical waste pickups",
        "msp_it": "software & internet/fiber contracts as well as smaller recurring vendor agreements like hardware warranties, backup tools, or office IT supplies",
        "logistics_mfg": "forklift/fleet leases and freight rates as well as smaller recurring contracts like packaging supplies, pallets, uniforms, or facility utilities",
        "auto_dealerships": "DMS software or diagnostic/lift equipment leases as well as smaller recurring contracts like technician uniforms, shop towels, waste oil disposal, or shop supplies",
        "motels_bnbs": "booking/PMS software or commercial Wi-Fi & TV contracts as well as smaller everyday contracts like linen/towel rentals, pest control, waste pickup, or breakfast/guest supplies",
        "restaurants": "POS/ordering software or dishwasher & ice-machine leases as well as smaller everyday contracts like linen/apron rentals, grease-trap pickup, pest control, or coffee/kitchen supplies",
        "law_offices": "legal research subscriptions or office copier leases as well as smaller everyday contracts like document shredding, answering services, courier deliveries, or office supplies",
        "salons_spas": "booking/POS software or spa/aesthetic equipment leases as well as smaller everyday contracts like towel & cape laundry, recurring hair/nail supplies, music licensing, or cleaning",
        "rehab_therapy": "clinic booking/EMR software or rehab equipment leases as well as smaller everyday contracts like towel & sheet laundry, therapy/clinic supplies, cleaning, or insurance",
        "kids_daycare": "childcare billing/parent software or security/HVAC contracts as well as smaller everyday contracts like food/milk delivery, cleaning & paper supplies, or pest control",
        "learning_centers": "student scheduling/tuition software or copier/printer leases as well as smaller everyday contracts like curriculum/classroom supplies, cleaning, Wi-Fi, or insurance",
        "pharmacies": "pharmacy dispensing software or pill-counter/packaging machine leases as well as smaller everyday contracts like sharps waste disposal, fridge monitoring, vial/label supplies, or local courier deliveries",
        "opticians": "optometry EMR software or retinal scanner/edger equipment leases as well as smaller everyday contracts like optical lab/frame supplies, contact-lens shipments, copier leases, or clinic cleaning",
        "print_photo": "commercial digital press, wide-format plotter, or photo lab minilab leases as well as smaller everyday contracts like paper/ink/toner supplies, framing & mounting vendors, print-MIS software, or courier accounts",
        "gyms_playgrounds": "member/booking software or fitness & play equipment leases as well as smaller everyday contracts like sanitization/janitorial, towel/mat laundry, music licensing, HVAC maintenance, or snack/party supplies",
        "real_estate_brokerages": "IDX/lead-gen retainers, transaction/CRM platforms, or commercial copier leases as well as smaller everyday contracts like yard-sign/lockbox vendors, VoIP phones, photography retainers, or office cleaning",
        "funeral_homes": "case-management/tribute software, hearse fleet leases, or cremation/refrigeration service plans as well as smaller everyday contracts like 24/7 answering services, program-printer copier leases, linen laundry, or landscaping",
        "nonprofits_worship": "donor CRM/church-management software or bulletin/office copier leases as well as smaller everyday contracts like waste/recycling hauling, HVAC/boiler maintenance, janitorial, alarm monitoring, or music licensing",
        "vet_clinics": "reference-lab/diagnostic agreements, vet PIMS software, or X-ray/ultrasound leases as well as smaller everyday contracts like biohazard/sharps pickups, pet cremation, linen laundry, or clinic cleaning",
        "home_services": "field-service dispatch SaaS, service-van leases, or GPS/telematics plans as well as smaller everyday contracts like uniform/mat laundry, tool/dumpster rentals, or after-hours answering services",
        "accounting_cpa": "tax/practice-management SaaS or high-speed copier/scanner leases as well as smaller everyday contracts like secure document shredding, IT/cybersecurity retainers, or office cleaning & supplies",
        "general_b2b": "annual software or service agreements as well as smaller everyday vendor contracts like office supplies, printer/copier maintenance, or cleaning services",
    }
    ex_hint = vertical_small_examples.get(clean_v, vertical_small_examples["general_b2b"])

    sample_names = ", ".join(
        str(ld.get("business_name") or "").strip()
        for ld in (sample_leads or [])[:3]
        if str(ld.get("business_name") or "").strip()
    )

    client = get_genai_client()

    def _call_json(prompt_text: str) -> Dict[str, Any]:
        last_err: Optional[Exception] = None
        for model_name in ("gemini-3.5-flash-lite",):
            try:
                def _invoke(m=model_name):
                    return client.models.generate_content(
                        model=m,
                        contents=prompt_text,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=0.3,
                        ),
                    )
                pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                try:
                    resp = pool.submit(_invoke).result(timeout=8)
                finally:
                    pool.shutdown(wait=False)
                raw = (getattr(resp, "text", "") or "").strip()
                fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
                if fence:
                    raw = fence.group(1).strip()
                return json.loads(raw or "{}")
            except Exception as exc:
                last_err = exc
                logger.warning(f"2-agent draft model {model_name} failed/timed out: {exc}")
                continue
        raise last_err or RuntimeError("AI draft generation failed")

    # Fallback templates in case Gemini is temporarily slow/unavailable
    fallback_examples = {
        "property_mgmt": (
            "1) Big agreements like elevator or HVAC maintenance contracts that quietly renew for another 1–3 years if you miss a 60-day notice window.\n"
            "2) Smaller everyday contracts like landscaping, snow removal, trash pickup, or cleaning/building supplies."
        ),
        "dental_medical": (
            "1) Big agreements like X-ray/chair equipment leases or clinic software that lock in for another year unless cancelled 60–90 days early.\n"
            "2) Smaller everyday contracts like lab/dental supplies, linen & sterilization service, or medical waste pickups."
        ),
        "msp_it": (
            "1) Big agreements like internet/fiber lines or software seat commitments that auto-renew at higher rates.\n"
            "2) Smaller everyday contracts like hardware warranties, backup tools, or office IT supplies."
        ),
        "logistics_mfg": (
            "1) Big agreements like forklift/fleet leases or freight carrier rate tables with strict return windows.\n"
            "2) Smaller everyday contracts like packaging supplies, pallets, uniforms, or facility utilities."
        ),
        "auto_dealerships": (
            "1) Big agreements like dealer/shop management software or diagnostic & lift equipment leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like technician uniforms, shop towels, waste oil disposal, or shop supplies."
        ),
        "motels_bnbs": (
            "1) Big agreements like reservation/booking software or commercial Wi-Fi & TV packages that auto-renew for another year.\n"
            "2) Smaller everyday contracts like linen/towel laundry, pest control, dumpster pickup, or breakfast/guest supplies."
        ),
        "restaurants": (
            "1) Big agreements like POS/ordering software or leased dishwashers & ice machines that auto-renew unless cancelled early.\n"
            "2) Smaller everyday contracts like linen/apron laundry, grease-trap/waste pickup, pest control, or coffee/kitchen supplies."
        ),
        "law_offices": (
            "1) Big agreements like legal research subscriptions or office copier leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like document shredding, off-site file storage, answering services, or office supplies."
        ),
        "salons_spas": (
            "1) Big agreements like salon booking/POS software or spa equipment leases that auto-renew unless cancelled early.\n"
            "2) Smaller everyday contracts like towel & cape laundry, recurring color/nail supplies, music licensing, or cleaning."
        ),
        "rehab_therapy": (
            "1) Big agreements like clinic booking/EMR software or rehab equipment leases that auto-renew unless cancelled early.\n"
            "2) Smaller everyday contracts like towel & sheet laundry, therapy/clinic supplies, cleaning, or liability insurance."
        ),
        "kids_daycare": (
            "1) Big agreements like childcare billing/parent software or security/HVAC contracts with 30–60 day cancellation windows.\n"
            "2) Smaller everyday contracts like lunch/milk deliveries, cleaning & paper supplies, or pest control."
        ),
        "learning_centers": (
            "1) Big agreements like student scheduling/tuition software or copier/printer leases with 60-day cancellation windows.\n"
            "2) Smaller everyday contracts like classroom/curriculum supplies, cleaning/janitorial, Wi-Fi, or liability insurance."
        ),
        "pharmacies": (
            "1) Big agreements like pharmacy dispensing software or pill-counter/blister-pack machine leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like sharps/pharma waste pickup, fridge monitoring, vial/label supplies, or local courier deliveries."
        ),
        "opticians": (
            "1) Big agreements like optometry EMR software or retinal scanner/lens-edger equipment leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like optical lab/frame orders, contact-lens shipments, copier leases, or clinic cleaning."
        ),
        "print_photo": (
            "1) Big agreements like commercial digital press, wide-format plotter, or photo-lab minilab equipment leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like paper, ink & toner supply agreements, print-MIS software, framing materials, or local courier accounts."
        ),
        "gyms_playgrounds": (
            "1) Big agreements like member/booking software (Mindbody, Roller, Zen Planner) or fitness/play-structure equipment leases with 30–60 day cancellation windows.\n"
            "2) Smaller everyday contracts like commercial sanitization, towel/mat laundry, music licensing, HVAC maintenance, or snack/party supplies."
        ),
        "real_estate_brokerages": (
            "1) Big agreements like IDX/lead-gen marketing retainers, transaction/CRM seat licenses, or 36–60 month office copier leases with 60-day notice windows.\n"
            "2) Smaller everyday contracts like yard-sign/lockbox vendors, VoIP phones, listing photography retainers, or office cleaning."
        ),
        "funeral_homes": (
            "1) Big agreements like funeral case-management/obituary software, hearse fleet leases, or cremation/refrigeration service plans with 60-day notice windows.\n"
            "2) Smaller everyday contracts like 24/7 answering services, program-printer copier leases, linen laundry, floral supplies, or groundskeeping."
        ),
        "nonprofits_worship": (
            "1) Big agreements like donor CRM/church-management software or 36–60 month bulletin/office copier leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like waste/recycling hauling, HVAC/boiler maintenance, janitorial, alarm monitoring, or music licensing."
        ),
        "vet_clinics": (
            "1) Big agreements like diagnostic reference-lab contracts, vet PIMS software, or X-ray/ultrasound leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like medical waste pickups, pet cremation services, clinic linen laundry, or janitorial."
        ),
        "home_services": (
            "1) Big agreements like field-service dispatch SaaS, service-van/GPS telematics leases, or 36–60 month uniform/mat laundry contracts with 90-day notice windows.\n"
            "2) Smaller everyday contracts like tool/lift/dumpster rentals, after-hours answering services, or shop supplies."
        ),
        "accounting_cpa": (
            "1) Big agreements like tax/practice-management SaaS or 36–60 month copier/scanner leases with 60–90 day cancellation windows.\n"
            "2) Smaller everyday contracts like secure document shredding, managed IT/cybersecurity retainers, or office cleaning."
        ),
        "general_b2b": (
            "1) Big agreements like annual software subscriptions or service retainers that auto-renew if you miss the cutoff.\n"
            "2) Smaller everyday contracts like office supplies, printer/copier service, or cleaning services."
        ),
    }
    fb_ex = fallback_examples.get(clean_v, fallback_examples["general_b2b"])
    fallback_subjects = {
        "dental_medical": "Clinic waste & lab renewals?",
        "vet_clinics": "Vet lab & supply renewals?",
        "opticians": "Lab & equipment renewal dates?",
        "pharmacies": "Pharmacy vendor renewal cutoffs?",
        "rehab_therapy": "Clinic software & linen renewals?",
        "salons_spas": "Booking & linen renewal cutoffs?",
        "property_mgmt": "90-day elevator & waste cutoffs?",
        "real_estate_brokerages": "Copier & MLS renewal cutoffs?",
        "home_services": "Fleet & software renewal cutoffs?",
        "logistics_mfg": "Freight & equipment renewals?",
        "restaurants": "Linen, POS & waste renewals?",
        "motels_bnbs": "Linen & booking renewal cutoffs?",
        "gyms_playgrounds": "Equipment & software renewals?",
        "kids_daycare": "Daycare vendor renewal cutoffs?",
        "learning_centers": "Software & lease renewal dates?",
        "nonprofits_worship": "Copier & cleaning renewals?",
        "funeral_homes": "Facility & fleet renewal dates?",
        "law_offices": "Copier & storage renewal cutoffs?",
        "accounting_cpa": "Vendor renewals for your QBO clients?",
        "msp_it": "Vendor cutoffs at {business_name}?",
        "auto_dealerships": "Shop uniform & DMS renewals?",
        "print_photo": "Printer lease renewal cutoffs?",
    }
    fb_subject = fallback_subjects.get(clean_v, "Quiet renewals at {business_name}?")

    def _format_outreach_subject(raw_subj: str, default_subj: str) -> str:
        s = re.sub(r"\s+", " ", (raw_subj or "").strip()).strip("\"'` ")
        s = re.sub(r"[!.]+$", "", s).strip()
        if not s:
            s = default_subj
        # Guarantee first alphabetic character (outside {placeholder}) is uppercase
        if s and s[0].isalpha():
            s = s[0].upper() + s[1:]
        return s[:72]

    fb_subject = _format_outreach_subject(fb_subject, "Quiet vendor renewals?")
    if clean_v == "accounting_cpa":
        fb_body = (
            "Hi {business_name} Team,\n\n"
            "I'm a founder building TermPatrol (https://termpatrol.com), a lightweight tool that catches 60- and 90-day vendor auto-renewal cutoffs "
            "(like copier leases, Cintas, Stericycle, Rogers/Bell, or software) directly from a business's inbox or last 3 months of credit card statements.\n\n"
            "Not asking your firm to add any new service—just wanted to share our beta invite code (TP-BETA-2026, starter tier up to 5 contracts at no cost) "
            "in case it's ever handy for your own office or for a QuickBooks client during year-round planning who gets burned by a surprise renewal.\n\n"
            "Happy to share a quick 10-minute look if you're ever curious—just reply to this email.\n\n"
            "If this isn't relevant for you, just reply 'no thanks' and I won't follow up.\n\n"
            "Best regards,\nDishant\nTermPatrol Team\nhello@termpatrol.com"
        )
    else:
        fb_body = (
            f"Hi {{business_name}} Team,\n\n"
            "Quick question — how does your office currently keep track of vendor cancellation dates so agreements don't quietly renew without your approval?\n\n"
            f"We built TermPatrol (https://termpatrol.com) to make this effortless for busy {v_name} offices. Just forward vendor emails (or let TermPatrol watch your inbox), and it puts a reminder on your calendar before any deadline passes—for example:\n"
            f"{fb_ex}\n\n"
            "Would you like a quick 10-minute look this week? Just reply to this email.\n\n"
            "If this isn't relevant for you, just reply 'no thanks' and I won't follow up.\n\n"
            "Best regards,\nTermPatrol Team\nhello@termpatrol.com"
        )

    cpa_angle_instruction = ""
    if clean_v == "accounting_cpa":
        cpa_angle_instruction = (
            "\nSPECIAL CPA / BOOKKEEPER PARTNER ANGLE: Most CPAs do NOT sell contract management—they do QuickBooks bookkeeping and year-round planning. "
            "Frame the email warmly around TWO angles: (1) we are NOT asking their firm to add a new service, just sharing a beta invite code (TP-BETA-2026, starter tier up to 5 contracts at no cost) "
            "they can pass along as a value-add to QuickBooks clients who get burned by 60/90-day vendor renewals (copier leases, Cintas, Stericycle, Rogers/Bell, software), "
            "and (2) it's also handy for their own firm's vendor renewals—working from either their inbox or last 3 months of credit card statements. Sign off from Dishant / TermPatrol Team / hello@termpatrol.com.\n"
        )

    # Agent 1: Initial Drafting Agent
    draft_prompt = f"""You are Agent 1 (Outreach Drafting Agent) for TermPatrol (https://termpatrol.com).
Write a concise, friendly cold outreach email for businesses in the "{v_name}" industry.
Target categories: {cats}
Sample businesses selected: {sample_names or v_name}
{cpa_angle_instruction}
SUBJECT LINE RULES:
- Keep the subject SHORT, catchy, and curiosity-driven: 3 to 6 words max (under 45 characters).
- Always capitalize the first letter of the subject (clean sentence case, e.g. "Caught by a 60-day renewal?" or "{fb_subject}").
- Never write boring or wordy subjects like "Quick question for {{business_name}} about vendor renewals".
- No ALL CAPS, no exclamation marks, and no spam-trigger words.

BODY RULES:
- Keep the personalization placeholder {{business_name}} intact so we can send to multiple selected leads. Avoid overly formal C-suite titles like "Chief Operating Officer" — address them casually as "Hi {{business_name}} Team," or "Hi there,".
- Keep it spam-safe: plain conversational tone, no ALL CAPS, no exclamation marks, no hype or spam-trigger words (like "free", "guarantee", "act now", "limited time", "100%", "buy now"), at most 1 link (https://termpatrol.com), and end with a polite one-line opt-out ("If this isn't relevant for you, just reply 'no thanks' and I won't follow up.").
- Sign off from "TermPatrol Team" / "hello@termpatrol.com".

Return JSON ONLY:
{{
  "subject": "...",
  "body": "..."
}}"""

    try:
        draft_data = _call_json(draft_prompt)
        initial_subject = _format_outreach_subject(str(draft_data.get("subject") or ""), fb_subject)
        initial_body = str(draft_data.get("body") or "").strip()
        if not initial_body:
            raise ValueError("Empty initial draft")
    except Exception as e:
        logger.warning(f"Drafting agent fallback used for {v_name}: {e}")
        return {
            "ok": True,
            "vertical_name": v_name,
            "initial_draft": {"subject": fb_subject, "body": fb_body},
            "reviewed_subject": fb_subject,
            "reviewed_body": fb_body,
            "review_notes": [
                "Used short, catchy sentence-case subject line (3-6 words, first letter uppercase).",
                "Used layman's terms tailored for office managers (AI fallback mode).",
                "Included 2 vertical examples covering both major agreements and smaller everyday supply/service contracts.",
                "Applied spam-safety checks (no hype words, single link, polite opt-out line included).",
            ],
        }

    # Agent 2: Reviewer Agent (Plain language for office managers + vertical examples + small contracts like supplies)
    review_prompt = f"""You are Agent 2 (Email Reviewer Agent) reviewing an outreach email before it goes to the Admin for final approval.
The recipients are busy, non-technical **office managers** in the "{v_name}" industry.

Review and rewrite the draft below to strictly satisfy ALL of these rules:
1. **Short, Catchy Subject (First Letter Uppercase)**: Make `reviewed_subject` punchy, intriguing, and **3 to 6 words max** (under 45 characters). Capitalize the first letter (sentence case, e.g. "{fb_subject}" or "Caught by a 60-day renewal?"). Cut any boring filler like "Quick question about...". No ALL CAPS or exclamation marks.
2. **Layman's Terms Only**: Remove any technical or legal jargon (avoid terms like "SaaS", "API", "AI extraction", "automation pipeline", "evergreen clause", "metadata", "onboarding workflow"). Explain how TermPatrol works in simple, everyday words (e.g., forward vendor emails or let TermPatrol watch your inbox, and it puts a reminder on your calendar before a deadline passes).
3. **Include 2 Concrete Vertical Examples**: Show 2 practical examples of how TermPatrol helps in "{v_name}".
4. **Include Smaller Contracts Too (Not Just Huge Ones)**: Make sure the examples cover BOTH larger agreements AND smaller everyday contracts like supplies or routine services ({ex_hint}).
5. **Casual Small-Business Greeting**: Keep {{business_name}} intact and use a friendly, casual greeting like "Hi {{business_name}} Team," (never formal titles like "Chief Operating Officer"). Keep the tone warm and concise (under 170 words), and end with a simple invitation to reply to hello@termpatrol.com.
6. **Spam-Filter Safety & Polite Opt-Out**: Remove any spam-trigger words or sales hype (e.g., "free", "guarantee", "act now", "limited time", "100%", "risk-free", "buy now", ALL CAPS, or exclamation marks). Keep at most 1 link (https://termpatrol.com). Always include a polite one-line opt-out right before the sign-off: "If this isn't relevant for you, just reply 'no thanks' and I won't follow up."

FIRST DRAFT SUBJECT: {initial_subject}
FIRST DRAFT BODY:
{initial_body}

Return JSON ONLY:
{{
  "reviewed_subject": "...",
  "reviewed_body": "...",
  "review_notes": [
    "short bullet of what you simplified or improved",
    "short bullet of the vertical & small-contract examples added"
  ]
}}"""

    try:
        rev_data = _call_json(review_prompt)
        rev_subj = _format_outreach_subject(str(rev_data.get("reviewed_subject") or ""), initial_subject)
        rev_body = str(rev_data.get("reviewed_body") or initial_body).strip()
        notes = rev_data.get("review_notes") or []
        if not isinstance(notes, list):
            notes = [str(notes)]
        return {
            "ok": True,
            "vertical_name": v_name,
            "initial_draft": {"subject": initial_subject, "body": initial_body},
            "reviewed_subject": rev_subj,
            "reviewed_body": rev_body,
            "review_notes": [str(n).strip() for n in notes if str(n).strip()][:5],
        }
    except Exception as e:
        logger.warning(f"Reviewer agent fallback used for {v_name}: {e}")
        return {
            "ok": True,
            "vertical_name": v_name,
            "initial_draft": {"subject": initial_subject, "body": initial_body},
            "reviewed_subject": fb_subject,
            "reviewed_body": fb_body,
            "review_notes": [
                "Simplified to plain layman's terms for office managers.",
                "Included 2 vertical examples covering both large agreements and smaller supply/routine contracts.",
            ],
        }


def _extract_json_leads(raw_text: str) -> List[Dict[str, Any]]:
    """Parse JSON array/object from grounded text output."""
    if not raw_text:
        return []
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and isinstance(parsed.get("leads"), list):
            return parsed["leads"]
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    return []


def _get_fast_genai_client():
    """Return a Gemini client with a strict 18s HTTP timeout so lead generation never stalls."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if api_key:
        try:
            return genai.Client(api_key=api_key, http_options={"timeout": 18000})
        except Exception:
            pass
    return get_genai_client()


def _generate_leads_via_serper_places(
    vertical_id: str,
    count: int = 20,
    exclude_names: Optional[List[str]] = None,
    region: str = "",
) -> List[Dict[str, Any]]:
    """
    Ultra-fast fallback using Serper.dev Google Places API (`SERPER_API_KEY`) to fetch
    real, live local SMBs with verified websites, addresses, and phone numbers in <2s
    whenever Gemini hits 503/429 or times out. Strictly respects `region` when provided.
    """
    serper_key = (os.environ.get("SERPER_API_KEY") or "").strip()
    if not serper_key:
        return []

    v_cfg = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    v_name = v_cfg.get("display_name", "Small Business")
    excl_set = {str(n).strip().lower() for n in (exclude_names or []) if str(n).strip()}
    clean_region = (region or "").strip()
    is_specific_region = bool(clean_region and clean_region.lower() not in ("north america", "usa", "us", "canada", "global", "worldwide", "all"))

    vertical_search_terms = {
        "dental_medical": ["independent dental clinic", "family dentist", "medical diagnostic lab clinic"],
        "vet_clinics": ["independent veterinary clinic", "animal hospital"],
        "opticians": ["independent optometry clinic", "optical boutique"],
        "pharmacies": ["independent compounding pharmacy", "local community pharmacy"],
        "rehab_therapy": ["physiotherapy clinic", "occupational therapy massage clinic"],
        "salons_spas": ["independent hair salon day spa", "nail beauty salon"],
        "property_mgmt": ["property management company", "residential commercial property management"],
        "real_estate_brokerages": ["independent real estate brokerage"],
        "home_services": ["HVAC heating cooling contractor", "plumbing electrical contractor"],
        "logistics_mfg": ["freight warehousing company", "light manufacturing distributor"],
        "restaurants": ["independent bistro restaurant", "local cafe restaurant"],
        "motels_bnbs": ["independent boutique inn", "bed and breakfast motel"],
        "gyms_playgrounds": ["independent fitness studio gym", "indoor kids playground"],
        "kids_daycare": ["independent daycare preschool", "montessori childcare center"],
        "learning_centers": ["tutoring learning center", "kids STEM math enrichment center"],
        "nonprofits_worship": ["community center nonprofit", "local church temple mosque"],
        "funeral_homes": ["family owned funeral home", "crematorium funeral chapel"],
        "law_offices": ["boutique law firm", "independent law office"],
        "accounting_cpa": ["independent CPA accounting firm", "tax bookkeeping firm"],
        "msp_it": ["managed IT service provider MSP", "IT support company"],
        "auto_dealerships": ["independent auto service repair center", "used car dealership service"],
        "print_photo": ["commercial print shop", "photo lab framing print center"],
    }
    terms = vertical_search_terms.get(vertical_id, [v_name])

    # Build targeted queries: strictly lock to `clean_region` when specified
    query_plan: List[Tuple[str, int, str]] = []
    if is_specific_region:
        for term in terms:
            query_plan.append((f"{term} in {clean_region}", 1, clean_region))
            query_plan.append((f"{term} in {clean_region}", 2, clean_region))
    else:
        metros = ["Toronto ON", "Chicago IL", "Dallas TX", "Austin TX", "Seattle WA", "Denver CO", "Boston MA", "Atlanta GA", "Vancouver BC", "Phoenix AZ"]
        random.shuffle(metros)
        for metro in metros[:3]:
            query_plan.append((f"{random.choice(terms)} {metro}", 1, metro))

    found: List[Dict[str, Any]] = []
    seen_domains: set = set()

    for q, page_num, fallback_loc in query_plan:
        if len(found) >= count:
            break
        try:
            payload: Dict[str, Any] = {"q": q, "num": 20}
            if page_num > 1:
                payload["page"] = page_num
            body = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                "https://google.serper.dev/places",
                data=body,
                method="POST",
                headers={
                    "X-API-KEY": serper_key,
                    "Content-Type": "application/json",
                    "User-Agent": "TermPatrol-Leads/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            for pl in (data.get("places") or []):
                bname = str(pl.get("title") or "").strip()
                website = str(pl.get("website") or "").strip()
                if not bname or not website or bname.lower() in excl_set:
                    continue
                if vertical_id == "accounting_cpa":
                    bn_low = bname.lower()
                    cpa_chains = (
                        "deloitte", "pwc", "pricewaterhouse", "ernst & young", "kpmg",
                        "bdo ", "bdo canada", "mnp ", "mnp llp", "grant thornton",
                        "rsm ", "h&r block", "hrblock", "liberty tax", "turbotax", "baker tilly",
                    )
                    if any(ch in bn_low for ch in cpa_chains):
                        continue
                try:
                    host = (urllib.parse.urlparse(website).netloc or "").lower().lstrip("www.")
                except Exception:
                    host = ""
                if not host or host in seen_domains or any(bad in host for bad in ("facebook.com", "instagram.com", "yelp.com", "google.com")):
                    continue
                if vertical_id == "accounting_cpa" and any(ch in host for ch in ("deloitte.", "pwc.", "ey.", "kpmg.", "bdo.", "mnp.", "grantthornton.", "hrblock.", "libertytax.")):
                    continue
                seen_domains.add(host)
                excl_set.add(bname.lower())

                # Try lightweight homepage email lookup for CPA firms (2.5s cap), fallback to info@host
                emails_found = [f"info@{host}"]
                if vertical_id == "accounting_cpa":
                    try:
                        site_req = urllib.request.Request(website, headers={"User-Agent": "Mozilla/5.0 (compatible; TermPatrol/1.0)"})
                        with urllib.request.urlopen(site_req, timeout=2.5) as sresp:
                            page_html = sresp.read(120000).decode("utf-8", errors="ignore")
                        raw_emails = re.findall(r"[A-Za-z0-9._%+\-]+@" + re.escape(host), page_html, re.IGNORECASE)
                        clean_emails = []
                        for em in raw_emails:
                            em_l = em.lower().strip(".")
                            if em_l not in clean_emails and not any(bad in em_l for bad in ("noreply", "no-reply", "example", ".png", ".jpg")):
                                clean_emails.append(em_l)
                        if clean_emails:
                            emails_found = clean_emails[:2]
                    except Exception:
                        pass

                found.append({
                    "business_name": bname,
                    "industry_subsegment": str(pl.get("category") or v_name),
                    "address": str(pl.get("address") or fallback_loc),
                    "website": website,
                    "email_addresses": emails_found,
                    "phone": str(pl.get("phoneNumber") or ""),
                    "social_media": {"linkedin": "", "twitter": "", "facebook": "", "instagram": ""},
                    "key_decision_maker": "Partner / Principal CPA" if vertical_id == "accounting_cpa" else "Office Manager",
                    "why_termpatrol_fits": (
                        "Independent CPA/bookkeeping firm — great fit for own office renewals and as a zero-work value-add for QuickBooks clients."
                        if vertical_id == "accounting_cpa"
                        else f"Independent {v_name} location with recurring software, equipment, and supply vendor renewal deadlines."
                    ),
                    "website_verified": True,
                })
                if len(found) >= count:
                    break
        except Exception as exc:
            logger.warning(f"Serper Places fallback notice for {vertical_id} ({q}): {exc}")
            continue

    return found[:count]


def generate_leads_for_vertical(
    vertical_id: str,
    region_hint: str = "",
    count: int = 20,
    exclude_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Use Gemini AI to find `count` high-fit B2B prospect businesses for `vertical_id`
    and return structured contact details (name, address, emails, phone, website, social media).
    """
    clean_v = (vertical_id or "general_b2b").strip()
    if clean_v not in VERTICAL_CONFIGS:
        clean_v = "general_b2b"
    v_cfg = VERTICAL_CONFIGS[clean_v]
    region_str = (region_hint or "").strip() or "United States and Canada"
    excl = [str(n).strip() for n in (exclude_names or []) if str(n).strip()][:100]
    excl_block = (
        "\nDO NOT include any of these already-saved businesses:\n- " + "\n- ".join(excl) + "\n"
        if excl else ""
    )
    vertical_extra = ""
    if clean_v == "dental_medical":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR DENTAL & MEDICAL CLINICS: In addition to independent dental/medical clinics and small regional DSOs, "
            "actively include regional diagnostic & medical test labs (pathology, bloodwork, and diagnostic imaging lab networks) "
            "that manage lab equipment leases, biohazard waste contracts, LIS/EMR software, and courier/supply agreements.\n"
        )
    elif clean_v == "property_mgmt":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR PROPERTY MANAGEMENT (SMB ONLY): Target ONLY small-to-mid-sized, independent, local or regional "
            "property management companies (roughly 5 to 150 employees, managing 5 to 100 residential, condo, HOA, or commercial properties). "
            "STRICTLY EXCLUDE giant global corporations, national REITs, and mega-brokerages with hundreds or thousands of employees "
            "(do NOT include CBRE, JLL, Colliers, Cushman & Wakefield, Savills, Greystar, Brookfield, FirstService Residential, or similar enterprise conglomerates).\n"
        )
    elif clean_v == "auto_dealerships":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR AUTO DEALERSHIPS & SERVICE CENTERS (SMB ONLY): Target independent used/franchise car dealerships (1–5 rooftops), "
            "multi-bay auto repair shops, tire & alignment centers, and collision repair shops (roughly 5 to 150 employees). "
            "EXCLUDE giant public dealer conglomerates (e.g., AutoNation, Penske, Lithia, Sonic Automotive).\n"
        )
    elif clean_v == "motels_bnbs":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR INDEPENDENT MOTELS & B&Bs (SMB ONLY): Target ONLY independent motels, boutique inns, lodges, and Bed & Breakfasts "
            "(roughly 1 to 75 employees). STRICTLY EXCLUDE big hotel chains and franchise mega-brands "
            "(do NOT include Marriott, Hilton, IHG, Hyatt, Wyndham, Choice Hotels, Best Western, or Accor).\n"
        )
    elif clean_v == "restaurants":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR INDEPENDENT RESTAURANTS & CAFES (SMB ONLY): Target ONLY independent restaurants, cafes, bakeries, bistros, and local caterers "
            "(1–5 locations, roughly 5 to 100 employees). STRICTLY EXCLUDE national/global restaurant chains and fast-food franchises "
            "(do NOT include McDonald's, Starbucks, Chipotle, Subway, Wendy's, Darden, Yum Brands, or Restaurant Brands International).\n"
        )
    elif clean_v == "law_offices":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR LAW OFFICES (SMB ONLY): Target ONLY small-to-mid-sized independent law offices and boutique legal practices "
            "(1–50 attorneys, roughly 2 to 75 employees, e.g., family, real estate, immigration, estate planning, or personal injury firms). "
            "STRICTLY EXCLUDE giant global AmLaw 100 mega-firms (do NOT include Latham & Watkins, Kirkland & Ellis, DLA Piper, Baker McKenzie, Skadden, or Dentons).\n"
        )
    elif clean_v == "salons_spas":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR SALONS, SPAS & PERSONAL CARE (MULTI-CHAIR SMB ONLY): Target established independent multi-chair hair salons, "
            "nail studios, barbershops, day spas, and med-spas (roughly 5 to 60 employees). STRICTLY EXCLUDE giant national franchise chains "
            "(do NOT include Great Clips, Supercuts, Sport Clips, Massage Envy, European Wax Center, or Drybar corporate).\n"
        )
    elif clean_v == "rehab_therapy":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR PHYSIOTHERAPY, OT & MASSAGE CLINICS (MULTI-PRACTITIONER SMB ONLY): Target established independent multi-practitioner "
            "physiotherapy, occupational therapy, chiropractic, and massage wellness clinics (roughly 5 to 60 employees). "
            "EXCLUDE solo 1-person therapists renting a room and giant hospital systems.\n"
        )
    elif clean_v == "kids_daycare":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR KIDS DAYCARE & PRESCHOOLS (INDEPENDENT SMB ONLY): Target independent childcare centers, Montessori schools, "
            "and preschools (1–5 locations, roughly 5 to 80 employees). STRICTLY EXCLUDE giant national/global chains "
            "(do NOT include Bright Horizons, KinderCare, Learning Care Group, or Goddard corporate).\n"
        )
    elif clean_v == "learning_centers":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR KIDS LEARNING & ENRICHMENT CENTERS (INDEPENDENT SMB ONLY): Target independent tutoring academies, "
            "STEM/coding schools, music/art studios, martial arts schools, and swim/enrichment centers (1–5 locations, roughly 5 to 60 employees). "
            "STRICTLY EXCLUDE giant national franchise headquarters (do NOT include Kumon corporate, Sylvan corporate, Mathnasium corporate, or Huntington corporate).\n"
        )
    elif clean_v == "pharmacies":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR INDEPENDENT PHARMACIES (COMMUNITY & COMPOUNDING SMB ONLY): Target independent community pharmacies, "
            "compounding pharmacies, and local apothecaries (1–5 locations, roughly 3 to 50 employees). STRICTLY EXCLUDE giant national pharmacy chains "
            "(do NOT include CVS, Walgreens, Rite Aid, Shoppers Drug Mart, Rexall corporate, Walmart, or Costco).\n"
        )
    elif clean_v == "opticians":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR OPTICIANS & OPTOMETRY CLINICS (INDEPENDENT SMB ONLY): Target independent optometrists, opticians, and optical boutiques "
            "(1–5 locations, roughly 3 to 45 employees). STRICTLY EXCLUDE giant national optical chains "
            "(do NOT include LensCrafters, Pearle Vision, Visionworks, Specsavers corporate, Hakim Optical, or America's Best).\n"
        )
    elif clean_v == "print_photo":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR PRINT SHOPS & PHOTO CENTERS (INDEPENDENT SMB ONLY): Target independent commercial print shops, quick-print/copy centers, "
            "sign & banner shops, and full-service photo labs (1–5 locations, roughly 3 to 60 employees). STRICTLY EXCLUDE giant national chains "
            "(do NOT include Staples, FedEx Office, The UPS Store corporate, Vistaprint, Shutterfly, or Walmart/CVS/Walgreens photo).\n"
        )
    elif clean_v == "gyms_playgrounds":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR GYMS, FITNESS STUDIOS & INDOOR PLAYGROUNDS (INDEPENDENT SMB ONLY): Target independent gyms, boutique fitness studios "
            "(pilates, boxing, CrossFit, yoga, martial arts), and indoor kids playgrounds/play cafes (1–5 locations, roughly 3 to 50 employees). "
            "STRICTLY EXCLUDE giant national chains (do NOT include Planet Fitness, LA Fitness, Equinox, Orangetheory corporate, Chuck E. Cheese, or Sky Zone corporate).\n"
        )
    elif clean_v == "real_estate_brokerages":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR REAL ESTATE BROKERAGES (INDEPENDENT & BOUTIQUE SMB ONLY): Target independent residential and commercial real estate "
            "brokerages (1–4 offices, roughly 5 to 80 agents/staff). STRICTLY EXCLUDE giant national corporate headquarters or mega-franchises "
            "(do NOT include Keller Williams corporate, RE/MAX corporate, Coldwell Banker corporate, Compass corporate, or eXp Realty corporate).\n"
        )
    elif clean_v == "funeral_homes":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR INDEPENDENT FUNERAL HOMES & CREMATORIUMS (FAMILY-OWNED SMB ONLY): Target independent and family-owned funeral homes, "
            "chapels, and crematoriums (1–5 locations, roughly 4 to 40 staff). STRICTLY EXCLUDE giant corporate funeral roll-ups "
            "(do NOT include Service Corporation International / SCI, Dignity Memorial, Carriage Services, or Arbor Memorial corporate).\n"
        )
    elif clean_v == "nonprofits_worship":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR NON-PROFITS & PLACES OF WORSHIP (INDEPENDENT LOCAL ONLY): Target independent local non-profits, community centers, "
            "local charity thrift shops, food banks, and places of worship (churches, synagogues, mosques, temples with roughly 5 to 60 staff). "
            "STRICTLY EXCLUDE giant national/regional headquarters (do NOT include Goodwill Industries corporate/regional HQs, Salvation Army national HQ, "
            "Red Cross, or United Way national).\n"
        )
    elif clean_v == "vet_clinics":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR VETERINARY CLINICS & ANIMAL HOSPITALS (INDEPENDENT SMB ONLY): Target independent veterinary clinics, "
            "animal hospitals, and specialty vet practices (1–5 locations, roughly 4 to 50 staff). STRICTLY EXCLUDE giant corporate vet consolidators "
            "(do NOT include Banfield Pet Hospital, VCA Animal Hospitals, BluePearl, Thrive Pet Healthcare, or VetCor corporate).\n"
        )
    elif clean_v == "home_services":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR HOME SERVICES & TRADES CONTRACTORS (INDEPENDENT SMB ONLY): Target independent HVAC, plumbing, electrical, "
            "roofing, and landscaping contractors (1–3 branches, roughly 5 to 60 technicians/staff). STRICTLY EXCLUDE giant national franchises/consolidators "
            "(do NOT include Roto-Rooter corporate, Mr. Rooter corporate, One Hour Heating corporate, ServiceMaster corporate, or TruGreen corporate).\n"
        )
    elif clean_v == "accounting_cpa":
        vertical_extra = (
            "\nSPECIAL FOCUS FOR ACCOUNTING, CPA & BOOKKEEPING FIRMS (INDEPENDENT SMB ONLY): Target independent CPA, tax, and bookkeeping firms "
            "(1–4 offices, roughly 3 to 50 staff). STRICTLY EXCLUDE giant national/global accounting networks "
            "(do NOT include Deloitte, PwC, EY, KPMG, BDO, RSM, Grant Thornton, or H&R Block corporate).\n"
        )

    # Ask for extra candidates so after verifying live websites we still have up to `count` online leads
    candidate_count = min(30, count + 8)
    prompt = f"""You are a B2B sales research agent for TermPatrol, an AI-powered vendor contract renewal and cancellation-deadline tracker built for small-to-mid-sized businesses.

TARGET VERTICAL: {v_cfg['display_name']}
TARGET COMPANY SIZE: Small-to-mid-sized independent or regional businesses (5–150 employees) where an office manager, operations manager, or owner handles vendor contracts. Do NOT return massive enterprise corporations with thousands of employees.
VERTICAL VALUE PROPOSITION: {v_cfg['roi_hook']}
COMMON VENDOR CONTRACT CATEGORIES IN THIS VERTICAL: {', '.join(v_cfg.get('categories', []))}
TARGET GEOGRAPHY / FOCUS: {region_str}
{vertical_extra}{excl_block}
Find {candidate_count} real, established businesses in the "{v_cfg['display_name']}" vertical in {region_str} that manage multiple vendor contracts (leases, SaaS, maintenance, suppliers) and are strong prospects for TermPatrol.
IMPORTANT: Only include businesses whose official website is currently active and online.

For EACH business, return:
- business_name
- industry_subsegment
- address (street/city/state/country)
- website (https://...)
- email_addresses (list of public contact/info/operations emails on their domain)
- phone
- social_media (object with linkedin, twitter, facebook, instagram URLs)
- key_decision_maker (target role/title)
- why_termpatrol_fits (1 concise sentence tied to this vertical's contract renewal traps)

Return ONLY valid JSON matching:
{{
  "leads": [
    {{
      "business_name": "...",
      "industry_subsegment": "...",
      "address": "...",
      "website": "https://...",
      "email_addresses": ["info@...", "ops@..."],
      "phone": "...",
      "social_media": {{"linkedin": "...", "twitter": "...", "facebook": "...", "instagram": "..."}},
      "key_decision_maker": "...",
      "why_termpatrol_fits": "..."
    }}
  ]
}}"""

    # Attempt 0: Ultra-fast Serper.dev Google Places (100% real local SMBs in <2s, respects region_hint strictly)
    serper_leads = _generate_leads_via_serper_places(clean_v, count=count, exclude_names=exclude_names, region=region_hint)
    if serper_leads:
        return {"ok": True, "leads": serper_leads, "grounded": True, "model": "serper-places", "checked": len(serper_leads)}

    client = _get_fast_genai_client()
    transient_codes = ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED")

    # Attempt 1: Google Search Grounding (abort immediately on 429 quota so we don't stall)
    grounding_quota_exhausted = False
    for g_model in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
        if grounding_quota_exhausted:
            break
        for attempt in range(2):
            try:
                resp = client.models.generate_content(
                    model=g_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.2,
                    ),
                )
                leads = _extract_json_leads(getattr(resp, "text", "") or "")
                if leads:
                    verified = filter_verified_online_leads(leads, max_count=count)
                    if verified:
                        return {"ok": True, "leads": verified, "grounded": True, "model": g_model, "checked": len(leads)}
                break
            except Exception as g_err:
                err_msg = str(g_err)
                logger.info(f"Grounded lead generation ({g_model}, attempt {attempt + 1}) notice for {clean_v}: {err_msg}")
                if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                    grounding_quota_exhausted = True
                    break
                if attempt == 0 and any(c in err_msg for c in transient_codes):
                    time.sleep(1.0)
                    continue
                break

    # Attempt 2: Structured JSON schema across supported Gemini 3.x models (single verification pass)
    last_err: Optional[Exception] = None
    for model_name in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
        for attempt in range(2):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=VerticalLeadBatch,
                        temperature=0.3,
                    ),
                )
                parsed = getattr(resp, "parsed", None)
                if parsed and getattr(parsed, "leads", None):
                    leads_dicts = [item.model_dump() for item in parsed.leads]
                else:
                    leads_dicts = _extract_json_leads(getattr(resp, "text", "") or "")
                if leads_dicts:
                    verified = filter_verified_online_leads(leads_dicts, max_count=count)
                    if verified:
                        if len(verified) < count:
                            existing_n = list(exclude_names or []) + [v.get("business_name", "") for v in verified]
                            extra = _generate_leads_via_serper_places(clean_v, count=count - len(verified), exclude_names=existing_n, region=region_hint)
                            verified.extend(extra)
                        return {"ok": True, "leads": verified[:count], "grounded": False, "model": model_name, "checked": len(leads_dicts)}
                break
            except Exception as e:
                last_err = e
                err_msg = str(e)
                logger.warning(f"Lead generation ({model_name}, attempt {attempt + 1}) failed for {clean_v}: {err_msg}")
                if attempt == 0 and any(c in err_msg for c in transient_codes):
                    time.sleep(1.0)
                    continue
                break

    # Attempt 3: Ultra-fast Serper.dev Google Places fallback (100% real local SMBs in <2s)
    serper_leads = _generate_leads_via_serper_places(clean_v, count=count, exclude_names=exclude_names, region=region_hint)
    if serper_leads:
        return {"ok": True, "leads": serper_leads, "grounded": True, "model": "serper-places", "checked": len(serper_leads)}

    return {"ok": False, "error": str(last_err) if last_err else "AI returned no leads.", "leads": []}
