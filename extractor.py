import os
import time
from typing import Optional, List
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from verticals import VERTICAL_CONFIGS

# Lazy initialization of Gemini client to prevent app boot crashes when API key is pending
_client: Optional[genai.Client] = None

def get_genai_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY environment variable is not set. "
                "Please configure a valid Google AI Studio API key in Railway."
            )
        _client = genai.Client(api_key=api_key)
    return _client

class ContractExtractionResult(BaseModel):
    is_valid_contract_or_renewal: bool = Field(
        description="True if this is an actual or partial vendor contract, order form, lease, active subscription renewal notice, invoice with contract terms, or COI. False if marketing newsletter, news article, promotional sales offer, or unrelated email."
    )
    is_marketing_or_newsletter: bool = Field(
        default=False,
        description="True ONLY if this is a promotional marketing email, news/media digest, cold sales pitch, webinar invite, or newsletter with NO active binding contract, order form, lease, COI, or renewal/cancellation terms."
    )
    vendor_name: str = Field(description="Normalized legal or common brand name of vendor.")
    contract_title: str = Field(description="Short descriptive title of agreement.")
    category: str = Field(description="Must match one of the allowed categories for the vertical.")
    expiration_or_renewal_date: Optional[str] = Field(None, description="ISO-8601 date (YYYY-MM-DD).")
    notice_period_days: Optional[int] = Field(None, description="Days prior to expiration required for notice.")
    calculated_cancellation_deadline: Optional[str] = Field(None, description="ISO-8601 date (YYYY-MM-DD).")
    auto_renewal_term_months: Optional[int] = Field(None, description="Auto-renewal extension in months.")
    annual_spend_estimate: Optional[float] = Field(None, description="Annualized dollar value numeric.")
    currency: str = Field("USD", description="3-letter ISO currency code.")
    price_escalation_summary: Optional[str] = Field(None, description="Summary of price increase or CPI escalator.")
    how_to_change_summary: Optional[str] = Field(None, description="Detailed instructions on how to make changes, amend, or cancel/terminate the contract (e.g. certified mail requirement, email address, notice cutoff window, designated contact).")
    coi_or_compliance_expiry: Optional[str] = Field(None, description="ISO-8601 date if COI or insurance expires.")
    key_risk_flags: List[str] = Field(default_factory=list, description="Critical risk bullet points.")
    source_evidence_quote: str = Field(description="Verbatim sentence proving dates or terms.")
    confidence_score: float = Field(description="Float between 0.0 and 1.0.")
    is_cancellation_or_termination: bool = Field(
        default=False,
        description="True if this email/document is a notice of contract cancellation, non-renewal declaration, service termination confirmation, or intent not to renew."
    )
    cancellation_reason: Optional[str] = Field(
        default=None,
        description="Reason or explanation for contract cancellation/non-renewal if mentioned in the notice."
    )

def is_cancellation_message(subject: str = "", text: str = "") -> bool:
    """
    Deterministic rule-based check to verify if email subject or text unambiguously
    confirms or declares an actual contract cancellation / non-renewal (NOT an active
    contract or upcoming renewal reminder explaining how to send cancellation notice).
    """
    subj_lower = (subject or "").lower()
    combined = f"{subject or ''} {text or ''}".lower()

    # If subject clearly announces an upcoming renewal notice / order form, it is NOT a cancellation
    renewal_subject_markers = [
        "renewal notice",
        "upcoming renewal",
        "upcoming annual renewal",
        "renewal schedule",
        "order form",
        "master agreement",
    ]
    if any(rm in subj_lower for rm in renewal_subject_markers) and not any(
        cm in subj_lower for cm in ["cancellation", "termination", "non-renewal confirmation", "cancelled", "terminated"]
    ):
        return False

    # Unambiguous confirmation / declaration phrases (not conditional auto-renewal clauses)
    unambiguous_cancellation_phrases = [
        "confirmation of cancellation",
        "cancellation confirmation",
        "termination confirmation",
        "confirmation of non-renewal",
        "contract has been cancelled",
        "contract cancelled",
        "contract terminated",
        "agreement cancelled",
        "agreement terminated",
        "subscription cancelled",
        "subscription was successfully ended",
        "hereby give notice of non-renewal",
        "hereby terminate",
        "hereby cancel",
        "intent not to renew",
        "elected not to renew",
        "account closed with zero",
        "account fully decommissioned",
    ]
    return any(phrase in combined for phrase in unambiguous_cancellation_phrases)

def extract_contract_from_text(raw_text: str, vertical_id: str = "general_b2b") -> ContractExtractionResult:
    config = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    
    system_prompt = f"""
You are an expert B2B contract analyst and procurement risk intelligence assistant. Inspect raw email bodies or agreement text and extract structured renewal, cancellation, pricing, and compliance metadata.

STRICT RULES:
1. NEVER GUESS DATES: If unstated, set date fields to null and lower confidence_score below 0.65.
2. CALCULATE DEADLINES: Subtract notice_period_days from expiration_or_renewal_date accurately.
3. HOW TO MAKE CHANGES: Extract specific instructions on how to make changes, amend, or terminate/cancel the contract (e.g., written notice via certified mail, notice address, designated email, notice window).
4. CONFIDENCE SCORING: Score >= 0.85 only when vendor and dates are explicit. If it IS a real vendor agreement, lease, order form, or renewal notice (even if some dates are missing or need human review), keep is_valid_contract_or_renewal=true and set confidence_score between 0.50 and 0.84 so it enters human review rather than being missed.
5. CANCELLATION & NON-RENEWAL: Set is_cancellation_or_termination=true ONLY when this message is an actual notice confirming, declaring, or executing the cancellation, non-renewal, or termination of an agreement (e.g. "Confirmation of Cancellation", "Notice of Termination" ending service). Set is_cancellation_or_termination=false when this is an active contract, order form, or upcoming renewal reminder that merely explains how or when to submit cancellation notice before auto-renewal.
6. EXCLUDE MARKETING & NEWSLETTERS: Set is_valid_contract_or_renewal=false and is_marketing_or_newsletter=true (with confidence_score <= 0.25) when the email is a promotional offer (e.g., "Subscribe now for $1/week", "Special discount offer"), news/media digest (e.g., Washington Post, Morningstar market commentary), webinar/event invite, or marketing newsletter with no existing agreement or renewal schedule. Never mark a genuine vendor contract, renewal notice, or order form as marketing merely because its footer has an unsubscribe link.

{config['llm_domain_hints']}
ALLOWED CATEGORIES: {config['categories']}
"""

    client = get_genai_client()
    last_err = None
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model='gemini-3.5-flash-lite',
                contents=f"Analyze the following contract/email text:\n\n{raw_text}",
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    response_schema=ContractExtractionResult,
                    temperature=0.1
                ),
            )
            # Pydantic structured output returned directly in response.parsed
            return response.parsed
        except Exception as e:
            last_err = e
            err_msg = str(e)
            if attempt < 2 and any(code in err_msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED")):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise last_err


class CCRecurringVendor(BaseModel):
    vendor_name: str = Field(description="Clean normalized B2B vendor or software brand name (e.g., 'Cintas', 'Stericycle', 'Adobe', 'Rogers Business').")
    suggested_title: str = Field(description="Short descriptive contract/subscription title (e.g., 'Uniform & Linen Service', 'Creative Cloud Subscription').")
    category: str = Field(description="Best matching category from ALLOWED CATEGORIES.")
    billing_frequency: str = Field(default="Monthly", description="One of: Monthly, Quarterly, Annual, Unknown.")
    typical_charge_amount: Optional[float] = Field(None, description="Typical single charge amount on the statement.")
    estimated_annual_spend: Optional[float] = Field(None, description="Estimated annualized spend in dollars.")
    currency: str = Field(default="USD", description="3-letter currency code (USD or CAD).")
    months_seen: int = Field(default=1, description="How many billing cycles / charges were observed across the statements.")
    last_charge_date: Optional[str] = Field(None, description="Most recent charge date in YYYY-MM-DD format if visible.")
    statement_evidence: str = Field(default="", description="Short verbatim merchant line(s) from the credit card statement.")


class CCStatementExtractionResult(BaseModel):
    contracts: List[CCRecurringVendor] = Field(default_factory=list, description="Deduplicated list of recurring B2B vendor contracts and subscriptions found in the statements.")


def _fallback_extract_cc_vendors(raw_text: str, default_category: str = "Vendor Services") -> List[dict]:
    """
    Deterministic recurring-charge detector used when Gemini is unavailable or rate-limited.
    Looks for repeated merchant descriptions or known SaaS/B2B billing lines with dollar amounts.
    """
    import re
    from collections import defaultdict

    ignore_words = (
        "payment thank you", "autopay", "interest charge", "balance", "subtotal", "total",
        "credit limit", "minimum payment", "previous balance", "new balance", "starbucks",
        "tim hortons", "mcdonald", "uber eats", "doordash", "shell ", "esso ", "chevron",
        "exxon", "walmart", "costco", "grocery", "supermarket", "restaurant", "cafe ", "coffee",
    )
    known_b2b_hints = (
        "cintas", "stericycle", "shred", "aramark", "vestis", "waste", "republic",
        "pitney", "konica", "xerox", "ricoh", "adt", "toast", "mindbody", "schein",
        "dentrix", "otis", "iron mountain", "kaseya", "datto", "servicetitan", "adobe",
        "microsoft", "google workspace", "intuit", "quickbooks", "xero", "ringcentral",
        "zoom", "slack", "dropbox", "docusign", "shopify", "square", "stripe", "rogers",
        "bell ", "telus", "comcast", "verizon", "at&t", "godaddy", "cloudflare", "aws",
        "hubspot", "salesforce", "mailchimp", "zendesk", "canva", "linkedin", "indeed",
    )

    merchant_hits = defaultdict(list)
    line_pattern = re.compile(r"([A-Za-z][A-Za-z0-9\s\.\-\*&'/]{3,48}?)\s+\$?\s*(\d{1,5}(?:,\d{3})*\.\d{2})\b")

    for line in (raw_text or "").splitlines():
        clean_line = " ".join(line.split())
        if len(clean_line) < 8:
            continue
        low = clean_line.lower()
        if any(iw in low for iw in ignore_words):
            continue
        m = line_pattern.search(clean_line)
        if not m:
            continue
        merch_raw = re.sub(r"\b\d{2,}\b", "", m.group(1)).strip(" -*#/")
        if len(merch_raw) < 3:
            continue
        try:
            amt = float(m.group(2).replace(",", ""))
        except ValueError:
            continue
        if amt < 10 or amt > 50000:
            continue
        key = re.sub(r"[^a-z0-9]+", " ", merch_raw.lower()).strip()
        if len(key) < 3:
            continue
        merchant_hits[key].append((merch_raw, amt, clean_line[:140]))

    results = []
    for key, entries in merchant_hits.items():
        is_known = any(h in key for h in known_b2b_hints)
        if len(entries) >= 2 or is_known:
            sample_name = entries[0][0].title()
            avg_amt = round(sum(e[1] for e in entries) / len(entries), 2)
            results.append({
                "vendor_name": sample_name[:60],
                "suggested_title": f"{sample_name[:42]} Recurring Service",
                "category": default_category,
                "billing_frequency": "Monthly",
                "typical_charge_amount": avg_amt,
                "estimated_annual_spend": round(avg_amt * 12, 2),
                "currency": "CAD" if "cad" in (raw_text or "").lower() else "USD",
                "months_seen": len(entries),
                "last_charge_date": None,
                "statement_evidence": entries[0][2],
            })

    results.sort(key=lambda x: (x["months_seen"], x["estimated_annual_spend"] or 0), reverse=True)
    return results[:25]


def extract_recurring_contracts_from_cc_statements(raw_text: str, vertical_id: str = "general_b2b") -> List[dict]:
    """
    Extract recurring B2B vendor contracts & subscriptions from 1–3 months of credit card statements.
    Bypasses confidence filtering: returns all detected recurring B2B vendors for manual user acceptance.
    Falls back to deterministic recurring-charge extraction if Gemini is unavailable.
    """
    config = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    allowed_cats = config.get("categories") or ["Vendor Services"]
    default_cat = allowed_cats[0]

    system_prompt = f"""
You are a B2B spend analyst for TermPatrol. You are given up to 3 months of business credit card statements (PDF text or CSV).
Identify EVERY recurring B2B vendor service, software/SaaS subscription, equipment lease, telecom/internet plan, security/alarm monitoring, waste/linen/facility service, insurance policy, or ongoing vendor contract.

RULES:
1. CONSOLIDATE BY VENDOR: If the same vendor appears in Month 1, Month 2, and Month 3, output ONE entry with months_seen=3 and typical_charge_amount equal to the monthly charge.
2. EXCLUDE ONE-OFF / PERSONAL PURCHASES: Ignore restaurants/coffee/dining, gas stations, flights/hotels, parking, grocery stores, one-off retail/hardware store runs, credit card payments, interest, and bank fees.
3. INCLUDE RECURRING B2B VENDORS EVEN IF SEEN ONLY ONCE IF OBVIOUSLY A SUBSCRIPTION OR ANNUAL CONTRACT (e.g. annual software, insurance, equipment maintenance, Cintas, Stericycle, Toast, Mindbody, Adobe, Microsoft 365, Google Workspace, QuickBooks, etc.).
4. ESTIMATE ANNUAL SPEND: Monthly charge * 12, Quarterly * 4, Annual * 1.
5. CLEAN NAMES: Normalize merchant descriptors like "INTUIT *QBOOKS ONLINE" -> "Intuit QuickBooks", "CINTAS CORP #412" -> "Cintas".
6. CURRENCY: Detect CAD vs USD from the statement text.

ALLOWED CATEGORIES: {allowed_cats}
"""

    trimmed = (raw_text or "").strip()[:36000]
    try:
        client = get_genai_client()
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=f"Extract recurring B2B vendor contracts and subscriptions from these credit card statements:\n\n{trimmed}",
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=CCStatementExtractionResult,
                temperature=0.1,
            ),
        )
        parsed = response.parsed
        if parsed and parsed.contracts:
            return [c.model_dump() for c in parsed.contracts]
        return []
    except Exception:
        return _fallback_extract_cc_vendors(trimmed, default_category=default_cat)
