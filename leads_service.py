"""
AI Lead Generation Service for TermPatrol Admin Console.
Researches real B2B businesses tailored to each TermPatrol vertical using Google Gemini
(with Google Search grounding when available, falling back to structured generation).
"""

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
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
    key_decision_maker: str = Field(default="", description="Target buyer title/role (e.g., VP of Operations, Director of Facilities, Managing Partner).")
    why_termpatrol_fits: str = Field(description="Concise 1-sentence explanation of why this business benefits from TermPatrol contract renewal tracking.")


class VerticalLeadBatch(BaseModel):
    leads: List[VerticalLeadItem] = Field(default_factory=list)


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
            "\nSPECIAL FOCUS FOR DENTAL & MEDICAL CLINICS: In addition to dental/medical clinics and DSOs, "
            "actively include diagnostic & medical test labs (e.g., LifeLabs, Dynacare, Quest Diagnostics, Labcorp, "
            "pathology, bloodwork, and diagnostic imaging lab networks) that manage lab equipment leases, "
            "biohazard waste contracts, LIS/EMR software, and courier/supply agreements.\n"
        )

    prompt = f"""You are a B2B sales research agent for TermPatrol, an AI-powered vendor contract renewal and cancellation-deadline tracker.

TARGET VERTICAL: {v_cfg['display_name']}
VERTICAL VALUE PROPOSITION: {v_cfg['roi_hook']}
COMMON VENDOR CONTRACT CATEGORIES IN THIS VERTICAL: {', '.join(v_cfg.get('categories', []))}
TARGET GEOGRAPHY / FOCUS: {region_str}
{vertical_extra}{excl_block}
Find {count} real, established businesses in the "{v_cfg['display_name']}" vertical in {region_str} that manage multiple vendor contracts (leases, SaaS, maintenance, suppliers) and are strong prospects for TermPatrol.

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

    client = get_genai_client()
    transient_codes = ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED")

    # Attempt 1: Google Search Grounding (for live business contact info) with retry
    for g_model in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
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
                    return {"ok": True, "leads": leads, "grounded": True, "model": g_model}
                break
            except Exception as g_err:
                err_msg = str(g_err)
                logger.info(f"Grounded lead generation ({g_model}, attempt {attempt + 1}) notice for {clean_v}: {err_msg}")
                if attempt == 0 and any(c in err_msg for c in transient_codes):
                    time.sleep(1.5)
                    continue
                break

    # Attempt 2: Structured JSON schema across supported Gemini 3.x models with retry on 503/429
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
                    return {"ok": True, "leads": leads_dicts, "grounded": False, "model": model_name}
                leads = _extract_json_leads(getattr(resp, "text", "") or "")
                if leads:
                    return {"ok": True, "leads": leads, "grounded": False, "model": model_name}
                break
            except Exception as e:
                last_err = e
                err_msg = str(e)
                logger.warning(f"Lead generation ({model_name}, attempt {attempt + 1}) failed for {clean_v}: {err_msg}")
                if attempt == 0 and any(c in err_msg for c in transient_codes):
                    time.sleep(1.5)
                    continue
                break

    return {"ok": False, "error": str(last_err) if last_err else "AI returned no leads.", "leads": []}
