import os
import re
import time
import hmac
import json
import hashlib
import imaplib
import smtplib
import logging
import urllib.parse
import urllib.request
import urllib.error
from typing import Optional, Dict, List
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, date, timezone, timedelta
from flask import (
    Flask,
    request,
    jsonify,
    render_template,
    redirect,
    url_for,
    flash,
    session,
    abort,
    send_file,
    Response,
    make_response,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("termpatrol")

# Local application imports
from db import (
    init_db,
    list_workspaces,
    get_workspace,
    create_workspace,
    get_workspace_vertical,
    get_dashboard_contracts,
    get_contract,
    approve_and_update_contract,
    check_duplicate_fingerprint,
    insert_contract,
    find_existing_contract_id,
    deduplicate_existing_contracts,
    encrypt_token,
    decrypt_token,
    add_workspace_member,
    get_workspace_emails,
    get_user_workspaces,
    can_user_access_workspace,
    save_oauth_connection,
    get_oauth_connection,
    reset_database_data,
    delete_user_account_data,
    get_user_profile,
    save_user_profile,
    record_beta_terms_acceptance,
    is_admin_login_locked,
    record_admin_login_failure,
    clear_admin_login_failures,
    update_reddit_lead_status,
    update_reddit_lead_draft,
    delete_reddit_lead,
    list_reddit_leads,
    update_x_lead_status,
    update_x_lead_draft,
    delete_x_lead,
    list_x_leads,
    update_workspace,
    seed_sample_workspaces_and_contracts,
    perform_24_month_mailbox_scan,
    get_workspace_plan,
    get_user_plan,
    set_user_plan,
    set_workspace_plan,
    get_contract_history,
    cancel_contract,
    reject_contract,
    is_message_or_contract_rejected,
    get_cancelled_contracts,
    get_workspace_member_forwarding_records,
    is_workspace_forwarding_fully_verified,
    remove_workspace_member_email,
    SUPERUSER_ADMIN_EMAIL,
    is_superuser_email,
    get_user_billing_overview,
    get_user_stripe_info,
    schedule_user_downgrade_at_period_end,
    record_contact_inquiry,
    update_contact_inquiry_delivery,
    update_contact_inquiry_status,
    delete_contact_inquiry,
    is_relevant_customer_inquiry,
    get_admin_universal_snapshot,
    admin_update_user_billing,
    admin_update_workspace_billing,
    admin_update_any_contract,
    admin_create_contract_for_workspace,
    admin_delete_contract,
    admin_save_payment,
    admin_delete_payment,
    process_due_pro_renewals,
    run_daily_billing_if_due,
    get_existing_lead_names,
    save_vertical_leads,
    delete_vertical_lead,
    clear_vertical_leads,
    record_webapp_visit,
    get_leads_by_ids,
    mark_lead_outreach_sent,
    record_lead_email_open,
    update_lead_delivery_event,
    sync_resend_delivery_statuses,
    prune_broken_lead_websites,
    match_and_record_lead_reply,
)
from calendar_service import (
    auto_setup_critical_contract_calendar_reminders,
    setup_calendar_reminder_for_contract,
    generate_calendar_ics,
)
from forwarding_service import (
    get_expected_forwarding_address,
    verify_workspace_member_forwarding,
    auto_create_microsoft_forwarding_rule,
    auto_create_gmail_forwarding_filter,
    recheck_workspace_forwarding_rules,
    start_background_login_forwarding_check,
    invalidate_workspace_forwarding_cache,
    process_inbound_forwarding_verification_or_confirmation,
)
from parser import parse_inbound_email, convert_raw_mime_to_payload
from extractor import extract_contract_from_text, ContractExtractionResult
from verticals import VERTICAL_CONFIGS
from reddit_listener import (
    scan_reddit_communities,
    send_daily_reddit_digest,
    run_daily_reddit_listener_if_due,
    regenerate_reddit_reply_for_lead,
)
from x_listener import (
    scan_x_communities,
    send_daily_x_digest,
    run_daily_x_listener_if_due,
    regenerate_x_reply_for_lead,
)
from stripe_service import (
    is_stripe_configured,
    is_stripe_test_mode,
    create_pro_checkout_session,
    verify_and_activate_checkout_session,
    create_customer_portal_session,
    cancel_user_stripe_subscription,
    process_stripe_webhook,
    create_card_setup_intent,
    sync_user_card_from_stripe,
    upgrade_with_saved_stripe_card,
)

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or os.environ.get("TOKEN_ENCRYPTION_KEY") or "termpatrol_secret_2026"

_billing_scheduler_started = False


def _start_daily_billing_scheduler():
    """Start a background daemon thread that runs `process_due_pro_renewals` daily at 1:00 AM."""
    global _billing_scheduler_started
    if _billing_scheduler_started:
        return
    _billing_scheduler_started = True
    import threading
    import time

    def _loop():
        time.sleep(15)
        while True:
            try:
                run_daily_billing_if_due()
            except Exception as exc:
                logger.warning(f"Daily billing scheduler loop notice: {exc}")
            try:
                run_daily_reddit_listener_if_due()
            except Exception as exc:
                logger.warning(f"Daily Reddit listener loop notice: {exc}")
            try:
                run_daily_x_listener_if_due()
            except Exception as exc:
                logger.warning(f"Daily X listener loop notice: {exc}")
            try:
                from vendor_trends_service import run_daily_vendor_trends_sync_if_due
                run_daily_vendor_trends_sync_if_due()
            except Exception as exc:
                logger.warning(f"Daily Vendor Watch sync loop notice: {exc}")
            time.sleep(60)

    t = threading.Thread(target=_loop, name="termpatrol-daily-billing-1am", daemon=True)
    t.start()


_start_daily_billing_scheduler()


@app.before_request
def track_webapp_visitor_before():
    """Assign/read anonymous tp_vid cookie and record daily new vs returning page visits."""
    if request.method != "GET":
        return
    p = request.path or "/"
    if p.startswith(("/static/", "/api/", "/admin", "/favicon", "/robots.txt", "/sitemap")):
        return
    ua = (request.headers.get("User-Agent") or "").lower()
    if not ua or any(b in ua for b in ("bot", "crawler", "spider", "curl/", "python-urllib", "healthcheck")):
        return
    import uuid
    from urllib.parse import urlparse
    from flask import g
    vid = (request.cookies.get("tp_vid") or "").strip()
    if not vid or len(vid) > 64:
        vid = uuid.uuid4().hex
        g._set_tp_vid_cookie = vid
    ref_raw = (request.headers.get("Referer") or "").strip()
    ref_host = "Direct"
    if ref_raw:
        try:
            parsed_ref = urlparse(ref_raw)
            host_clean = (parsed_ref.netloc or "").lower().lstrip("www.")
            if host_clean and "termpatrol.com" not in host_clean and "127.0.0.1" not in host_clean and "localhost" not in host_clean:
                ref_host = host_clean[:255]
        except Exception:
            ref_host = "Direct"
    utm_source = (request.args.get("utm_source") or "").strip()[:100]
    utm_medium = (request.args.get("utm_medium") or "").strip()[:100]
    utm_campaign = (request.args.get("utm_campaign") or "").strip()[:100]
    country = (
        request.headers.get("CF-IPCountry")
        or request.headers.get("X-Vercel-IP-Country")
        or request.headers.get("X-Country-Code")
        or ""
    ).strip().upper()[:64]
    if country in ("XX", "T1"):
        country = ""
    if "ipad" in ua or "tablet" in ua:
        device_type = "Tablet"
    elif any(m in ua for m in ("mobi", "android", "iphone", "ipod")):
        device_type = "Mobile"
    else:
        device_type = "Desktop"
    try:
        record_webapp_visit(
            vid,
            path=p,
            referrer=ref_host,
            utm_source=utm_source,
            utm_medium=utm_medium,
            utm_campaign=utm_campaign,
            country=country,
            device_type=device_type,
        )
    except Exception:
        pass


@app.after_request
def track_webapp_visitor_after(response):
    from flask import g
    new_vid = getattr(g, "_set_tp_vid_cookie", None)
    if new_vid:
        response.set_cookie(
            "tp_vid",
            new_vid,
            max_age=365 * 24 * 3600,
            httponly=True,
            samesite="Lax",
        )
    return response


@app.context_processor
def inject_plan_defaults():
    user_email = session.get("user_email")
    active_ws = session.get("active_workspace_id")
    stripe_ctx = {
        "stripe_enabled": is_stripe_configured(),
        "stripe_test_mode": is_stripe_test_mode(),
        "stripe_publishable_key": (os.environ.get("STRIPE_PUBLISHABLE_KEY") or "").strip(),
    }
    if user_email:
        try:
            u_plan = get_user_plan(user_email)
            if u_plan == "pro":
                return {"plan_tier": "pro", **stripe_ctx}
            if active_ws:
                return {"plan_tier": get_workspace_plan(active_ws), **stripe_ctx}
            return {"plan_tier": u_plan, **stripe_ctx}
        except Exception:
            pass
    return {"plan_tier": "free", **stripe_ctx}


# Initialize database tables on application start
try:
    init_db()
except Exception as e:
    logger.error(f"Failed to initialize database tables on startup: {e}")


def format_search_query_string(keywords: list) -> str:
    """Format keywords into a clean Gmail search query while excluding social and forum chatter."""
    terms = []
    for kw in keywords:
        clean = kw.strip()
        if " " in clean:
            terms.append(f'"{clean}"')
        else:
            terms.append(clean)
    return f"({' OR '.join(terms)}) -category:social -category:forums"


def render_vertical_landing(vertical_id: str):
    """Render landing page focused on Verticals, Review, Demo, and Sign-in."""
    if vertical_id not in VERTICAL_CONFIGS:
        vertical_id = "general_b2b"
    vertical = VERTICAL_CONFIGS[vertical_id]
    
    # If user is logged in, pass scoped workspaces; otherwise default
    user_email = session.get("user_email")
    all_workspaces = get_user_workspaces(user_email) if user_email else list_workspaces()
    
    return render_template(
        "landing.html",
        active_nav="landing",
        vertical_id=vertical_id,
        vertical=vertical,
        all_verticals=VERTICAL_CONFIGS,
        all_workspaces=all_workspaces,
    )


def render_dashboard_view(workspace_id: str, is_demo: bool = False, user_workspaces: list = None):
    """Helper to render dashboard view with contract metrics and human-review modal hydration."""
    if user_workspaces is None:
        user_workspaces = [get_workspace(workspace_id)] if get_workspace(workspace_id) else []

    current_workspace = get_workspace(workspace_id)
    if not current_workspace:
        if is_demo or workspace_id == "ws_default":
            current_workspace = create_workspace("ws_default", "Demo Workspace", "general_b2b")
        else:
            abort(404)

    if workspace_id == "ws_default" or (current_workspace and (current_workspace.get("name") == "Demo Workspace" or current_workspace.get("id") == "ws_default")):
        is_demo = True

    vertical_id = current_workspace.get("vertical_id") or "general_b2b"
    vertical_info = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    search_query_string = format_search_query_string(vertical_info.get("search_keywords", []))

    workspace_emails = get_workspace_emails(workspace_id) if not is_demo else []
    forwarding_records = get_workspace_member_forwarding_records(workspace_id) if not is_demo else []
    is_forwarding_verified = True if is_demo else is_workspace_forwarding_fully_verified(workspace_id)

    # Use the primary email that the user used to login for setting up the calendar reminder
    primary_login_email = session.get("user_email") or (workspace_emails[0] if workspace_emails else "demo@termpatrol.com")

    # Once the contract is in the critical stage, automatically setup a reminder in the calendar
    try:
        auto_setup_critical_contract_calendar_reminders(workspace_id, primary_login_email=primary_login_email)
    except Exception as cal_err:
        logger.warning(f"Auto calendar reminder setup notice for workspace {workspace_id}: {cal_err}")

    plan_tier = "free"
    if not is_demo and current_workspace:
        u_plan = get_user_plan(primary_login_email) if session.get("user_email") else "free"
        plan_tier = "pro" if u_plan == "pro" else (current_workspace.get("plan_tier") or get_workspace_plan(workspace_id) or "free")

    active_contracts, review_contracts = get_dashboard_contracts(workspace_id)
    cancelled_contracts = get_cancelled_contracts(workspace_id)

    # Free Tier Contract Limit Enforcement:
    # A user on the Free tier is strictly limited to 5 monitored contracts.
    free_tier_contract_limit = 5
    excess_contracts_count = 0
    if plan_tier == "free" and len(active_contracts) > free_tier_contract_limit:
        excess_contracts_count = len(active_contracts) - free_tier_contract_limit
        active_contracts = active_contracts[:free_tier_contract_limit]

    total_spend = sum(
        float(c.get("annual_spend_estimate") or 0.0)
        for c in active_contracts
    )
    critical_deadlines = sum(
        1 for c in active_contracts
        if c.get("days_left") is not None and c.get("days_left") <= 45
    )

    combined_contracts = []
    for c in (review_contracts + active_contracts + cancelled_contracts):
        c_copy = dict(c)
        for k in ("expiration_or_renewal_date", "calculated_cancellation_deadline", "coi_or_compliance_expiry", "created_at", "updated_at", "calendar_reminder_set_at", "calendar_reminder_date"):
            if c_copy.get(k) is not None:
                c_copy[k] = str(c_copy[k])
        if c_copy.get("annual_spend_estimate") is not None:
            try:
                c_copy["annual_spend_estimate"] = float(c_copy["annual_spend_estimate"])
            except Exception:
                c_copy["annual_spend_estimate"] = str(c_copy["annual_spend_estimate"])
        combined_contracts.append(c_copy)

    sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    checked_ws_list = session.get("forwarding_checked_workspaces") or []
    run_bg_forwarding_check = (
        (not is_demo)
        and (workspace_id not in sample_ws_ids)
        and (request.args.get("trigger_scan") != "1")
        and (workspace_id not in checked_ws_list)
    )

    return render_template(
        "dashboard.html",
        active_nav="dashboard",
        current_workspace=current_workspace,
        all_workspaces=user_workspaces,
        workspace_emails=workspace_emails,
        forwarding_records=forwarding_records,
        is_forwarding_verified=is_forwarding_verified,
        run_bg_forwarding_check=run_bg_forwarding_check,
        vertical_info=vertical_info,
        search_query_string=search_query_string,
        active_contracts=active_contracts,
        review_contracts=review_contracts,
        cancelled_contracts=cancelled_contracts,
        excess_contracts_count=excess_contracts_count,
        all_contracts_json=json.dumps(combined_contracts, default=str),
        total_spend=total_spend,
        critical_deadlines=critical_deadlines,
        is_demo=is_demo,
        plan_tier=plan_tier,
    )


def generate_synthetic_contract_pdf(contract: dict, filename: str) -> bytes:
    """Generate a clean, professional PDF document for contracts without a physical disk file."""
    try:
        import fitz
        doc = fitz.open()
        page = doc.new_page(width=612, height=792)  # Standard Letter size

        # Colors
        NAVY = (0.09, 0.15, 0.28)
        SLATE = (0.39, 0.45, 0.55)
        DARK = (0.1, 0.1, 0.1)
        AMBER = (0.85, 0.55, 0.1)
        INDIGO = (0.31, 0.27, 0.75)
        LIGHT_BG = (0.96, 0.97, 0.99)
        BORDER_COLOR = (0.85, 0.88, 0.92)

        # Header bar
        page.draw_rect(fitz.Rect(0, 0, 612, 54), fill=NAVY)
        page.insert_text(fitz.Point(36, 34), "TERMPATROL  |  OFFICIAL AGREEMENT RECORD", fontsize=10, color=(1, 1, 1))

        # Title & Vendor
        vendor = contract.get("vendor_name") or "Vendor Agreement"
        title = contract.get("contract_title") or f"Agreement - {vendor}"
        page.insert_text(fitz.Point(36, 90), title[:55], fontsize=17, color=NAVY)
        page.insert_text(fitz.Point(36, 110), f"Vendor / Counterparty: {vendor}", fontsize=11, color=SLATE)
        page.insert_text(fitz.Point(36, 126), f"Document Attachment: {filename}", fontsize=9, color=SLATE)

        # Key Terms Box
        page.draw_rect(fitz.Rect(36, 142, 576, 260), fill=LIGHT_BG, color=BORDER_COLOR)

        col1_x = 50
        col2_x = 320
        y = 168

        cat = contract.get("category") or "General"
        spend = f"${float(contract.get('annual_spend_estimate') or 0):,.2f}" if contract.get("annual_spend_estimate") else "N/A"
        expiry = str(contract.get("expiration_or_renewal_date") or "Not Specified")
        notice = f"{contract.get('notice_period_days') or 30} days required"
        deadline = str(contract.get("calculated_cancellation_deadline") or "Not Calculated")
        renewal_term = f"{contract.get('auto_renewal_term_months') or 12} months" if contract.get("auto_renewal_term_months") else "Annual"

        page.insert_text(fitz.Point(col1_x, y), "Category:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col1_x + 110, y), cat, fontsize=10, color=DARK)
        page.insert_text(fitz.Point(col2_x, y), "Annual Spend:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col2_x + 110, y), spend, fontsize=10, color=DARK)

        y += 24
        page.insert_text(fitz.Point(col1_x, y), "Expiration / Renewal:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col1_x + 110, y), expiry, fontsize=10, color=DARK)
        page.insert_text(fitz.Point(col2_x, y), "Notice Period:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col2_x + 110, y), notice, fontsize=10, color=DARK)

        y += 24
        page.insert_text(fitz.Point(col1_x, y), "Cancellation Deadline:", fontsize=10, color=INDIGO)
        page.insert_text(fitz.Point(col1_x + 110, y), deadline, fontsize=10, color=INDIGO)
        page.insert_text(fitz.Point(col2_x, y), "Renewal Extension:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col2_x + 110, y), renewal_term, fontsize=10, color=DARK)

        y += 24
        page.insert_text(fitz.Point(col1_x, y), "Status:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col1_x + 110, y), (contract.get("status") or "active").upper(), fontsize=10, color=DARK)
        page.insert_text(fitz.Point(col2_x, y), "Confidence Score:", fontsize=10, color=SLATE)
        page.insert_text(fitz.Point(col2_x + 110, y), f"{int((contract.get('confidence_score') or 0.95)*100)}%", fontsize=10, color=DARK)

        # Section: How to Make Changes / Cancel Procedure
        y = 285
        page.insert_text(fitz.Point(36, y), "HOW TO MAKE CHANGES / NOTICE PROCEDURE", fontsize=10, color=INDIGO)
        y += 8
        page.draw_line(fitz.Point(36, y), fitz.Point(576, y), color=BORDER_COLOR)
        y += 18
        change_text = contract.get("how_to_change_summary") or "Written notice required to counterparty contact prior to cancellation deadline."
        change_rect = fitz.Rect(36, y, 576, y + 45)
        page.insert_textbox(change_rect, change_text, fontsize=9.5, color=DARK)

        # Section: Key Risk Flags
        y += 60
        page.insert_text(fitz.Point(36, y), "KEY RISK FLAGS & RENEWAL RESTRICTIONS", fontsize=10, color=AMBER)
        y += 8
        page.draw_line(fitz.Point(36, y), fitz.Point(576, y), color=BORDER_COLOR)
        y += 18
        risk_flags = contract.get("key_risk_flags") or []
        if isinstance(risk_flags, str):
            try:
                risk_flags = json.loads(risk_flags)
            except Exception:
                risk_flags = [risk_flags]
        if not risk_flags:
            risk_flags = ["Standard annual auto-renewal terms detected."]
        for flag in risk_flags:
            page.insert_text(fitz.Point(44, y), f"•  {flag}", fontsize=9, color=DARK)
            y += 15

        # Section: Source Evidence Quote
        y += 10
        page.insert_text(fitz.Point(36, y), "SOURCE EVIDENCE & CONTRACT CLAUSE EXCERPT", fontsize=10, color=NAVY)
        y += 8
        page.draw_line(fitz.Point(36, y), fitz.Point(576, y), color=BORDER_COLOR)
        y += 16
        quote = contract.get("source_evidence_quote") or "Clause extracted from executed master vendor agreement."
        quote_rect = fitz.Rect(36, y, 576, y + 55)
        page.insert_textbox(quote_rect, f'"{quote}"', fontsize=9, color=SLATE)

        # Section: Raw Record Content Excerpt
        y += 70
        page.insert_text(fitz.Point(36, y), "RECORD DETAILS & EXTRACTED BODY EXCERPT", fontsize=10, color=SLATE)
        y += 8
        page.draw_line(fitz.Point(36, y), fitz.Point(576, y), color=BORDER_COLOR)
        y += 16
        raw_body = contract.get("raw_content") or f"Contract agreement record for {vendor} filed in TermPatrol."
        body_rect = fitz.Rect(36, y, 576, 730)
        page.insert_textbox(body_rect, raw_body[:800], fontsize=8.5, color=DARK)

        # Footer
        page.draw_line(fitz.Point(36, 745), fitz.Point(576, 745), color=BORDER_COLOR)
        page.insert_text(fitz.Point(36, 760), "TermPatrol  •  termpatrol.com  •  Confidential & Proprietary", fontsize=8, color=SLATE)
        page.insert_text(fitz.Point(460, 760), datetime.now().strftime("%B %d, %Y"), fontsize=8, color=SLATE)

        pdf_bytes = doc.tobytes()
        doc.close()
        return pdf_bytes
    except Exception as e:
        logger.exception("Failed to synthesize PDF with fitz; falling back to minimal PDF")
        return b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Resources<<>>>>endobj\nxref\n0 4\n0000000000 65535 f\n0000000009 00000 n\n0000000052 00000 n\n0000000101 00000 n\ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF\n"


# ---------------------------------------------------------------------------
# Task 7 Minimalist Landing Page Routes
# ---------------------------------------------------------------------------
@app.route("/", methods=["GET"])
def landing_general_b2b():
    """General Business landing page (vertical_id='general_b2b')."""
    return render_vertical_landing("general_b2b")


@app.route("/property-management", methods=["GET"])
def landing_property_management():
    """Property Management landing page (vertical_id='property_mgmt')."""
    return render_vertical_landing("property_mgmt")


@app.route("/dental-clinics", methods=["GET"])
def landing_dental_clinics():
    """Dental & Medical Clinics landing page (vertical_id='dental_medical')."""
    return render_vertical_landing("dental_medical")


@app.route("/msp", methods=["GET"])
def landing_msp():
    """MSPs & IT Agencies landing page (vertical_id='msp_it')."""
    return render_vertical_landing("msp_it")


@app.route("/logistics", methods=["GET"])
def landing_logistics():
    """Logistics & Light Manufacturing landing page (vertical_id='logistics_mfg')."""
    return render_vertical_landing("logistics_mfg")


@app.route("/auto-dealerships", methods=["GET"])
def landing_auto_dealerships():
    """Auto Dealerships & Service Centers landing page (vertical_id='auto_dealerships')."""
    return render_vertical_landing("auto_dealerships")


@app.route("/motels-bnbs", methods=["GET"])
def landing_motels_bnbs():
    """Independent Motels & B&Bs landing page (vertical_id='motels_bnbs')."""
    return render_vertical_landing("motels_bnbs")


@app.route("/restaurants", methods=["GET"])
def landing_restaurants():
    """Independent Restaurants & Cafes landing page (vertical_id='restaurants')."""
    return render_vertical_landing("restaurants")


@app.route("/law-offices", methods=["GET"])
def landing_law_offices():
    """Law Offices & Legal Practices landing page (vertical_id='law_offices')."""
    return render_vertical_landing("law_offices")


@app.route("/salons-spas", methods=["GET"])
def landing_salons_spas():
    """Salons, Spas & Personal Care landing page (vertical_id='salons_spas')."""
    return render_vertical_landing("salons_spas")


@app.route("/physio-rehab-clinics", methods=["GET"])
def landing_rehab_therapy():
    """Physiotherapy, OT & Massage Clinics landing page (vertical_id='rehab_therapy')."""
    return render_vertical_landing("rehab_therapy")


@app.route("/daycare-centers", methods=["GET"])
def landing_kids_daycare():
    """Kids Daycare & Preschools landing page (vertical_id='kids_daycare')."""
    return render_vertical_landing("kids_daycare")


@app.route("/learning-centers", methods=["GET"])
def landing_learning_centers():
    """Kids Learning & Enrichment Centers landing page (vertical_id='learning_centers')."""
    return render_vertical_landing("learning_centers")


@app.route("/pharmacies", methods=["GET"])
def landing_pharmacies():
    """Independent Pharmacies landing page (vertical_id='pharmacies')."""
    return render_vertical_landing("pharmacies")


@app.route("/opticians", methods=["GET"])
def landing_opticians():
    """Opticians & Optometry Clinics landing page (vertical_id='opticians')."""
    return render_vertical_landing("opticians")


@app.route("/print-photo-centers", methods=["GET"])
def landing_print_photo():
    """Print Shops & Photo Centers landing page (vertical_id='print_photo')."""
    return render_vertical_landing("print_photo")


@app.route("/gyms-playgrounds", methods=["GET"])
def landing_gyms_playgrounds():
    """Gyms, Fitness Studios & Indoor Playgrounds landing page (vertical_id='gyms_playgrounds')."""
    return render_vertical_landing("gyms_playgrounds")


@app.route("/real-estate-brokerages", methods=["GET"])
def landing_real_estate_brokerages():
    """Real Estate Brokerages landing page (vertical_id='real_estate_brokerages')."""
    return render_vertical_landing("real_estate_brokerages")


@app.route("/funeral-homes", methods=["GET"])
def landing_funeral_homes():
    """Independent Funeral Homes & Crematoriums landing page (vertical_id='funeral_homes')."""
    return render_vertical_landing("funeral_homes")


@app.route("/nonprofits-worship", methods=["GET"])
def landing_nonprofits_worship():
    """Non-Profits & Places of Worship landing page (vertical_id='nonprofits_worship')."""
    return render_vertical_landing("nonprofits_worship")


@app.route("/veterinary-clinics", methods=["GET"])
def landing_vet_clinics():
    """Veterinary Clinics & Animal Hospitals landing page (vertical_id='vet_clinics')."""
    return render_vertical_landing("vet_clinics")


@app.route("/home-services-trades", methods=["GET"])
def landing_home_services():
    """Home Services & Trades Contractors landing page (vertical_id='home_services')."""
    return render_vertical_landing("home_services")


@app.route("/accounting-cpa", methods=["GET"])
def landing_accounting_cpa():
    """Accounting, CPA & Bookkeeping Firms landing page (vertical_id='accounting_cpa')."""
    return render_vertical_landing("accounting_cpa")


@app.route("/privacy", methods=["GET"])
def privacy_page():
    """Privacy Policy page."""
    return render_template("privacy.html", active_nav="privacy")


@app.route("/terms", methods=["GET"])
def terms_page():
    """Terms of Use page."""
    return render_template("terms.html", active_nav="terms")


# ---------------------------------------------------------------------------
# Public Lead-Magnet Tools & SEO Vendor Cancellation Directory
# ---------------------------------------------------------------------------
_PUBLIC_CHECK_RATE_LIMIT: Dict[str, List[float]] = {}


def _check_public_clause_rate_limit(ip: str, limit: int = 8, window_sec: int = 3600) -> bool:
    """Allow up to `limit` free clause checks per IP per hour (in-memory only)."""
    now = time.time()
    hits = [t for t in _PUBLIC_CHECK_RATE_LIMIT.get(ip, []) if now - t < window_sec]
    if len(hits) >= limit:
        _PUBLIC_CHECK_RATE_LIMIT[ip] = hits
        return False
    hits.append(now)
    _PUBLIC_CHECK_RATE_LIMIT[ip] = hits
    return True


@app.route("/check-contract", methods=["GET"])
def public_clause_checker_page():
    """Free, no-login 1-PDF Contract Clause Checker lead magnet."""
    prefill_vendor = (request.args.get("vendor") or "").strip()[:80]
    return render_template(
        "clause_checker.html",
        active_nav="clause_checker",
        prefill_vendor=prefill_vendor,
    )


@app.route("/deadline-calculator", methods=["GET"])
def public_deadline_calculator_page():
    """Free Contract Notice Deadline Calculator (Canada/US holidays, business days & mail buffer)."""
    prefill_vendor = (request.args.get("vendor") or "").strip()[:80]
    try:
        prefill_notice = max(1, min(365, int(request.args.get("notice") or 60)))
    except ValueError:
        prefill_notice = 60
    return render_template(
        "deadline_calculator.html",
        active_nav="deadline_calculator",
        prefill_vendor=prefill_vendor,
        prefill_notice=prefill_notice,
    )


@app.route("/api/public/check-contract", methods=["POST"])
def api_public_check_contract():
    """
    Analyze a single uploaded contract (PDF/DOCX/TXT) or pasted text strictly in memory.
    Zero files or raw contract bodies are written to disk or database.
    """
    from parser import extract_text_from_pdf, extract_text_from_docx
    from cancellation_guides import analyze_contract_text_fallback

    client_ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "unknown").split(",")[0].strip()
    if not _check_public_clause_rate_limit(client_ip):
        return jsonify({
            "ok": False,
            "error": "Free hourly check limit reached for this network. Sign up free to scan unlimited contracts from your inbox."
        }), 429

    raw_text = ""
    filename = ""

    uploaded = request.files.get("file")
    if uploaded and uploaded.filename:
        filename = uploaded.filename.strip()
        lower_name = filename.lower()
        if not lower_name.endswith((".pdf", ".docx", ".txt")):
            return jsonify({"ok": False, "error": "Unsupported file type. Please upload a PDF, DOCX, or TXT file."}), 400

        file_bytes = uploaded.read(10 * 1024 * 1024 + 1)  # 10 MB cap
        if len(file_bytes) > 10 * 1024 * 1024:
            return jsonify({"ok": False, "error": "File exceeds the 10 MB limit. Try pasting the renewal/termination clause instead."}), 400

        if lower_name.endswith(".pdf"):
            raw_text = extract_text_from_pdf(file_bytes, max_pages=25)
        elif lower_name.endswith(".docx"):
            raw_text = extract_text_from_docx(file_bytes)
        else:
            raw_text = file_bytes.decode("utf-8", errors="ignore")
    else:
        raw_text = (request.form.get("text") or "").strip()

    if not raw_text or len(raw_text.strip()) < 30:
        return jsonify({
            "ok": False,
            "error": "Could not read enough text from this file (it may be a scanned image PDF). Try pasting the renewal & termination clause text directly."
        }), 400

    # Trim to 18,000 chars to keep Gemini fast and economical
    trimmed_text = raw_text.strip()[:18000]

    result_dict = None
    try:
        from extractor import extract_contract_from_text
        extracted = extract_contract_from_text(trimmed_text, vertical_id="general_b2b")
        auto_months = extracted.auto_renewal_term_months
        notice_days = extracted.notice_period_days
        flags = list(extracted.key_risk_flags or [])
        how_to = extracted.how_to_change_summary or ""
        auto_detected = bool(auto_months) or any(
            kw in (f"{how_to} {' '.join(flags)} {extracted.source_evidence_quote or ''}".lower())
            for kw in ("auto-renew", "auto renew", "automatically renew", "evergreen", "successive")
        )
        risk_level = (
            "High"
            if (auto_detected and ((notice_days and notice_days >= 60) or "certified mail" in how_to.lower() or "liquidated" in " ".join(flags).lower()))
            else ("Medium" if (auto_detected or notice_days) else "Standard")
        )
        result_dict = {
            "vendor_name": extracted.vendor_name or filename or "Vendor Agreement",
            "contract_title": extracted.contract_title or filename or "Vendor Agreement",
            "category": extracted.category or "Vendor Contract",
            "expiration_or_renewal_date": extracted.expiration_or_renewal_date,
            "notice_period_days": notice_days,
            "calculated_cancellation_deadline": extracted.calculated_cancellation_deadline,
            "auto_renewal_term_months": auto_months,
            "auto_renewal_detected": auto_detected,
            "annual_spend_estimate": extracted.annual_spend_estimate,
            "currency": extracted.currency or "USD",
            "price_escalation_summary": extracted.price_escalation_summary,
            "how_to_change_summary": how_to,
            "key_risk_flags": flags,
            "source_evidence_quote": extracted.source_evidence_quote or "",
            "risk_level": risk_level,
            "confidence_score": extracted.confidence_score,
            "analysis_mode": "ai",
        }
    except Exception as e:
        logger.warning(f"Public clause checker falling back to keyword analyzer: {e}")
        result_dict = analyze_contract_text_fallback(trimmed_text, filename=filename)

    # Record anonymous non-PII usage metadata (zero files or contract text stored)
    try:
        from db import record_public_tool_usage
        if uploaded and uploaded.filename:
            ext = os.path.splitext(uploaded.filename.strip().lower())[1].lstrip(".") or "file"
            in_mode = ext[:16]
        else:
            in_mode = "pasted_text"
        record_public_tool_usage(
            tool_name="clause_checker",
            input_mode=in_mode,
            vendor_name=str((result_dict or {}).get("vendor_name") or "")[:160],
            category=str((result_dict or {}).get("category") or "")[:100],
            notice_days=(result_dict or {}).get("notice_period_days"),
            auto_renew=(result_dict or {}).get("auto_renewal_detected"),
            risk_level=str((result_dict or {}).get("risk_level") or "")[:24],
            action_type="analyze",
        )
    except Exception:
        pass

    return jsonify({"ok": True, "result": result_dict}), 200


@app.route("/api/public/track-deadline-calc", methods=["POST"])
def api_public_track_deadline_calc():
    """Lightweight anonymous usage tracker for the Free Notice Deadline Calculator."""
    try:
        from db import record_public_tool_usage
        payload = request.get_json(silent=True) or {}
        vendor_name = str(payload.get("vendor_name") or "").strip()[:160]
        if vendor_name.lower() in ("vendor contract", "your vendor"):
            vendor_name = ""
        notice_days = payload.get("notice_days")
        region_code = str(payload.get("region_code") or "").strip()[:24]
        action_type = str(payload.get("action_type") or "calculate").strip().lower()[:32]
        if action_type not in ("calculate", "gcal_click", "ics_download"):
            action_type = "calculate"
        record_public_tool_usage(
            tool_name="deadline_calculator",
            input_mode=str(payload.get("day_type") or "calendar")[:24],
            vendor_name=vendor_name,
            notice_days=notice_days,
            region_code=region_code,
            action_type=action_type,
        )
    except Exception:
        pass
    return jsonify({"ok": True}), 200


@app.route("/cancel", methods=["GET"])
def cancel_directory_page():
    """SEO Vendor Cancellation Directory."""
    from cancellation_guides import VENDOR_GUIDES, GUIDES_LAST_REVISED, GUIDES_LAST_REVISED_ISO
    return render_template(
        "cancel_directory.html",
        active_nav="cancel",
        guides=VENDOR_GUIDES,
        last_revised=GUIDES_LAST_REVISED,
        last_revised_iso=GUIDES_LAST_REVISED_ISO,
    )


@app.route("/cancel/<slug>", methods=["GET"])
def cancel_guide_detail_page(slug: str):
    """Individual SEO Vendor Cancellation Guide."""
    from cancellation_guides import get_vendor_guide, GUIDES_LAST_REVISED, GUIDES_LAST_REVISED_ISO
    from db import list_vendor_issue_trends
    guide = get_vendor_guide(slug)
    if not guide:
        return redirect("/cancel", code=302)
    guide_ctx = dict(guide)
    m_days = re.search(r"\b(\d{2,3})\b", guide_ctx.get("typical_notice_window") or "")
    guide_ctx["default_notice_days"] = int(m_days.group(1)) if m_days else 60
    last_revised = guide_ctx.get("last_revised") or GUIDES_LAST_REVISED
    last_revised_iso = guide_ctx.get("last_revised_iso") or GUIDES_LAST_REVISED_ISO
    published_trends = list_vendor_issue_trends(status_filter="published", vendor_slug=slug, limit=12)
    return render_template(
        "cancel_guide.html",
        active_nav="cancel",
        guide=guide_ctx,
        last_revised=last_revised,
        last_revised_iso=last_revised_iso,
        vendor_trends=published_trends,
    )


@app.route("/vendor-watch", methods=["GET"])
def public_vendor_watch_page():
    """Public, no-login Vendor Renewal Watch — anonymized community-reported contract friction trends."""
    from vendor_trends_service import get_grouped_published_vendor_trends
    from cancellation_guides import GUIDES_LAST_REVISED, GUIDES_LAST_REVISED_ISO
    from db import get_latest_vendor_trend_sync_date
    grouped = get_grouped_published_vendor_trends()
    latest_iso = get_latest_vendor_trend_sync_date() or GUIDES_LAST_REVISED_ISO
    try:
        latest_pretty = datetime.strptime(latest_iso, "%Y-%m-%d").strftime("%B %d, %Y").replace(" 0", " ")
    except Exception:
        latest_pretty = GUIDES_LAST_REVISED
    return render_template(
        "vendor_watch.html",
        active_nav="cancel",
        vendor_groups=grouped,
        last_revised=latest_pretty,
        last_revised_iso=latest_iso,
    )


@app.route("/compare", methods=["GET"])
def compare_hub_page():
    """SEO Comparison Hub: TermPatrol vs. ContractSafe, Contract Hound & Trackado."""
    from comparisons import COMPETITORS
    return render_template("compare_hub.html", active_nav="compare", competitors=COMPETITORS)


@app.route("/compare/<slug>", methods=["GET"])
def compare_detail_page(slug: str):
    """Individual SEO Competitor Alternative Page (/compare/contractsafe, etc.)."""
    from comparisons import get_competitor
    comp = get_competitor(slug)
    if not comp:
        return redirect("/compare", code=302)
    return render_template("compare_detail.html", active_nav="compare", comp=comp)


@app.route("/robots.txt", methods=["GET"])
def robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /api/\n"
        "Sitemap: https://termpatrol.com/sitemap.xml\n"
    )
    return Response(body, mimetype="text/plain")


@app.route("/sitemap.xml", methods=["GET"])
def sitemap_xml():
    from cancellation_guides import VENDOR_GUIDES
    from comparisons import COMPETITORS
    base_url = "https://termpatrol.com"
    urls = [
        f"{base_url}/",
        f"{base_url}/check-contract",
        f"{base_url}/deadline-calculator",
        f"{base_url}/cancel",
        f"{base_url}/vendor-watch",
        f"{base_url}/compare",
        f"{base_url}/demo",
        f"{base_url}/privacy",
        f"{base_url}/terms",
        f"{base_url}/contact",
    ]
    for vid, vcfg in VERTICAL_CONFIGS.items():
        rp = vcfg.get("route_path")
        if rp and rp != "/" and f"{base_url}{rp}" not in urls:
            urls.append(f"{base_url}{rp}")
    for g in VENDOR_GUIDES:
        urls.append(f"{base_url}/cancel/{g['slug']}")
    for c in COMPETITORS:
        urls.append(f"{base_url}/compare/{c['slug']}")

    xml_items = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    xml_body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{xml_items}"
        "</urlset>"
    )
    return Response(xml_body, mimetype="application/xml")


def _resolve_contact_recipient(topic: str) -> str:
    """
    Route Contact Us inquiries to the appropriate official @termpatrol.com mailbox:
    - "Pro Plan & Pricing" -> billing@termpatrol.com
    - "Forwarding & Account Setup", "Contract Extraction Feedback",
      "Privacy & Security", "General Inquiry" -> support@termpatrol.com
    """
    t = (topic or "").strip().lower()
    if "pro plan" in t or "pricing" in t or "billing" in t:
        return "billing@termpatrol.com"
    return "support@termpatrol.com"


def _dispatch_contact_email(
    sender_name: str,
    sender_email: str,
    topic: str,
    recipient_email: str,
    message: str,
) -> tuple[bool, str]:
    """
    Dispatch Contact Us message to billing@termpatrol.com or support@termpatrol.com.
    Uses configured SMTP credentials if present, and/or Cloudflare Email Relay (relay.termpatrol.com).
    """
    clean_sender_name = (sender_name or "Website Visitor").strip()
    clean_sender_email = (sender_email or "").strip()
    clean_topic = (topic or "General Inquiry").strip()
    clean_recipient = (recipient_email or "support@termpatrol.com").strip().lower()
    subject = f"[TermPatrol · {clean_topic}] Message from {clean_sender_name} <{clean_sender_email}>"

    text_body = (
        f"New TermPatrol Contact Us Submission\n"
        f"====================================\n"
        f"Routed To : {clean_recipient}\n"
        f"Topic     : {clean_topic}\n"
        f"From      : {clean_sender_name} <{clean_sender_email}>\n"
        f"Timestamp : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n\n"
        f"Message:\n"
        f"--------\n"
        f"{message}\n"
    )
    escaped_msg = (
        message.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br>")
    )
    html_body = (
        f"<div style='font-family:sans-serif;max-width:600px;color:#0f172a;'>"
        f"<h2 style='margin:0 0 12px;color:#4f46e5;'>TermPatrol Contact Us Inquiry</h2>"
        f"<p style='font-size:13px;color:#475569;margin:4px 0;'><strong>Routed Mailbox:</strong> {clean_recipient}</p>"
        f"<p style='font-size:13px;color:#475569;margin:4px 0;'><strong>Topic:</strong> {clean_topic}</p>"
        f"<p style='font-size:13px;color:#475569;margin:4px 0;'><strong>Sender:</strong> {clean_sender_name} &lt;{clean_sender_email}&gt;</p>"
        f"<hr style='border:none;border-top:1px solid #e2e8f0;margin:16px 0;'>"
        f"<div style='font-size:14px;line-height:1.6;color:#1e293b;'>{escaped_msg}</div>"
        f"</div>"
    )

    # 1. Optional direct SMTP delivery if SMTP credentials are configured
    smtp_host = (os.environ.get("SMTP_HOST") or "").strip()
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_pass = os.environ.get("SMTP_PASSWORD") or ""
    if smtp_host and smtp_user and smtp_pass:
        try:
            smtp_port = int(os.environ.get("SMTP_PORT") or 465)
            mime_msg = MIMEMultipart("alternative")
            mime_msg["Subject"] = subject
            mime_msg["From"] = f"TermPatrol Contact <{smtp_user}>"
            mime_msg["To"] = clean_recipient
            mime_msg["Reply-To"] = clean_sender_email
            mime_msg.attach(MIMEText(text_body, "plain", "utf-8"))
            mime_msg.attach(MIMEText(html_body, "html", "utf-8"))
            if smtp_port == 465:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as srv:
                    srv.login(smtp_user, smtp_pass)
                    srv.sendmail(smtp_user, [clean_recipient], mime_msg.as_string())
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as srv:
                    srv.starttls()
                    srv.login(smtp_user, smtp_pass)
                    srv.sendmail(smtp_user, [clean_recipient], mime_msg.as_string())
            return True, f"smtp:{smtp_host}"
        except Exception as smtp_err:
            logger.warning(f"Direct SMTP contact dispatch failed, falling back to Cloudflare relay: {smtp_err}")

    # 2. Cloudflare Email Service Relay (relay.termpatrol.com/send-email)
    relay_url = (os.environ.get("EMAIL_RELAY_URL") or "https://relay.termpatrol.com/send-email").strip()
    relay_secret = (os.environ.get("EMAIL_RELAY_SECRET") or "").strip()
    if relay_url and relay_secret:
        try:
            payload_bytes = json.dumps({
                "from": {"email": "contact@mail.termpatrol.com", "name": "TermPatrol Contact Form"},
                "to": clean_recipient,
                "replyTo": clean_sender_email,
                "subject": subject,
                "text": text_body,
                "html": html_body,
            }).encode("utf-8")
            req = urllib.request.Request(
                relay_url,
                data=payload_bytes,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {relay_secret}",
                    "User-Agent": "TermPatrol-Server/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                resp_data = json.loads(resp.read().decode("utf-8") or "{}")
                if resp.status in (200, 201, 202) and resp_data.get("success"):
                    msg_id = str(resp_data.get("messageId") or "cf_relay_ok")
                    logger.info(f"Contact email relayed to {clean_recipient} (messageId={msg_id})")
                    return True, msg_id
        except Exception as relay_err:
            logger.warning(f"Cloudflare email relay dispatch notice for {clean_recipient}: {relay_err}")
            return False, str(relay_err)

    return False, "relay_unconfigured"


def _dispatch_outreach_email(
    recipient_email: str,
    subject: str,
    body_text: str,
    tracking_lead_id: Optional[int] = None,
) -> tuple[bool, str]:
    """
    Send an approved personalized B2B outreach email from `hello@termpatrol.com`
    using Resend, SMTP, or Cloudflare Email Relay, with Reply-To set to `hello@termpatrol.com`
    and an embedded 1x1 open-tracking pixel when `tracking_lead_id` is provided.
    """
    clean_recipient = (recipient_email or "").strip()
    if not clean_recipient or "@" not in clean_recipient:
        return False, "Invalid recipient email"

    escaped_msg = (
        body_text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br>")
    )
    pixel_html = (
        f'<img src="https://termpatrol.com/api/leads/open/{int(tracking_lead_id)}.gif" '
        f'width="1" height="1" alt="" style="display:none;opacity:0;" />'
        if tracking_lead_id else ""
    )
    html_body = (
        f"<div style='font-family:sans-serif;max-width:620px;color:#0f172a;font-size:14px;line-height:1.6;'>"
        f"{escaped_msg}{pixel_html}"
        f"</div>"
    )

    # 1. Optional Resend API (if RESEND_API_KEY is configured in Railway)
    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if resend_key:
        try:
            res_payload = json.dumps({
                "from": "TermPatrol <hello@termpatrol.com>",
                "to": [clean_recipient],
                "reply_to": "hello@termpatrol.com",
                "subject": subject,
                "text": body_text,
                "html": html_body,
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=res_payload,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {resend_key}",
                    "User-Agent": "TermPatrol-Server/1.0",
                },
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                resp_data = json.loads(resp.read().decode("utf-8") or "{}")
                if resp.status in (200, 201, 202) and resp_data.get("id"):
                    return True, str(resp_data["id"])
        except urllib.error.HTTPError as he:
            try:
                err_body = he.read().decode("utf-8", errors="ignore")
            except Exception:
                err_body = str(he)
            logger.warning(f"Resend outreach failed for {clean_recipient}: {err_body}")
            return False, f"Resend error: {err_body[:180]}"
        except Exception as res_err:
            logger.warning(f"Resend outreach failed for {clean_recipient}: {res_err}")
            return False, str(res_err)

    # 2. Optional direct SMTP delivery if SMTP credentials are configured
    smtp_host = (os.environ.get("SMTP_HOST") or "").strip()
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_pass = os.environ.get("SMTP_PASSWORD") or ""
    if smtp_host and smtp_user and smtp_pass:
        try:
            smtp_port = int(os.environ.get("SMTP_PORT") or 465)
            mime_msg = MIMEMultipart("alternative")
            mime_msg["Subject"] = subject
            mime_msg["From"] = "TermPatrol <hello@termpatrol.com>"
            mime_msg["To"] = clean_recipient
            mime_msg["Reply-To"] = "hello@termpatrol.com"
            mime_msg.attach(MIMEText(body_text, "plain", "utf-8"))
            mime_msg.attach(MIMEText(html_body, "html", "utf-8"))
            if smtp_port == 465:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as srv:
                    srv.login(smtp_user, smtp_pass)
                    srv.sendmail(smtp_user, [clean_recipient], mime_msg.as_string())
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as srv:
                    srv.starttls()
                    srv.login(smtp_user, smtp_pass)
                    srv.sendmail(smtp_user, [clean_recipient], mime_msg.as_string())
            return True, f"smtp:{smtp_host}"
        except Exception as smtp_err:
            logger.warning(f"Direct SMTP outreach failed, trying Cloudflare relay: {smtp_err}")

    # 3. Cloudflare Email Relay
    relay_url = (os.environ.get("EMAIL_RELAY_URL") or "https://relay.termpatrol.com/send-email").strip()
    relay_secret = (os.environ.get("EMAIL_RELAY_SECRET") or "").strip()
    if relay_url and relay_secret:
        last_err = "Relay send failed"
        for from_addr in ("hello@termpatrol.com", "hello@mail.termpatrol.com"):
            try:
                payload_bytes = json.dumps({
                    "from": {"email": from_addr, "name": "TermPatrol"},
                    "to": clean_recipient,
                    "replyTo": "hello@termpatrol.com",
                    "subject": subject,
                    "text": body_text,
                    "html": html_body,
                }).encode("utf-8")
                req = urllib.request.Request(
                    relay_url,
                    data=payload_bytes,
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {relay_secret}",
                        "User-Agent": "TermPatrol-Server/1.0",
                    },
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8") or "{}")
                    if resp.status in (200, 201, 202) and resp_data.get("success"):
                        msg_id = str(resp_data.get("messageId") or "cf_relay_ok")
                        return True, msg_id
            except urllib.error.HTTPError as he:
                try:
                    err_json = json.loads(he.read().decode("utf-8", errors="ignore") or "{}")
                    last_err = err_json.get("error") or str(he)
                except Exception:
                    last_err = str(he)
                logger.warning(f"Cloudflare outreach relay ({from_addr} -> {clean_recipient}) notice: {last_err}")
                continue
            except Exception as relay_err:
                last_err = str(relay_err)
                logger.warning(f"Cloudflare outreach relay ({from_addr} -> {clean_recipient}) notice: {last_err}")
                continue
        return False, last_err

    return False, "relay_unconfigured"


@app.route("/contact", methods=["GET", "POST"])
def contact_page():
    """Contact Us page with topic-based routing to billing@termpatrol.com and support@termpatrol.com."""
    submitted = False
    submitted_name = ""
    routed_to = ""
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip()
        topic = (request.form.get("topic") or "General Inquiry").strip()
        message = (request.form.get("message") or "").strip()
        if not email or "@" not in email or not message:
            flash("Please provide a valid email address and message so our team can follow up.", "error")
        else:
            routed_to = _resolve_contact_recipient(topic)
            logger.info(f"Contact inquiry from {name or 'Visitor'} <{email}> [{topic} -> {routed_to}]: {message[:300]}")
            inq_id = record_contact_inquiry(
                sender_name=name,
                sender_email=email,
                topic=topic,
                routed_to_email=routed_to,
                message=message,
                delivery_status="sending",
            )
            sent_ok, mid_or_err = _dispatch_contact_email(
                sender_name=name,
                sender_email=email,
                topic=topic,
                recipient_email=routed_to,
                message=message,
            )
            if inq_id:
                update_contact_inquiry_delivery(
                    inquiry_id=inq_id,
                    delivery_status="sent" if sent_ok else "stored",
                    provider_message_id=mid_or_err if sent_ok else None,
                )
            submitted = True
            submitted_name = name or email.split("@")[0]
            flash(f"Thank you for reaching out! Your message has been sent to {routed_to} and our team will respond within 1 business day.", "success")
    return render_template(
        "contact.html",
        active_nav="contact",
        submitted=submitted,
        submitted_name=submitted_name,
        routed_to=routed_to,
    )


# ---------------------------------------------------------------------------
# Task 7 Authentication & Multi-Email Session Routes
# ---------------------------------------------------------------------------
# Authentication Routes (OAuth: Google Workspace & Microsoft 365 + Superuser Admin)
# ---------------------------------------------------------------------------
def _get_beta_invite_codes() -> list:
    """Return list of valid beta invite codes from BETA_INVITE_CODE (comma-separated, uppercase)."""
    raw = (os.environ.get("BETA_INVITE_CODE") or "").strip()
    if not raw:
        return []
    return [c.strip().upper() for c in raw.split(",") if c.strip()]


def _is_beta_invite_required() -> bool:
    """Invite-only gate is enabled whenever BETA_INVITE_CODE is configured (or BETA_INVITE_ONLY=true)."""
    flag = (os.environ.get("BETA_INVITE_ONLY") or "").strip().lower()
    if flag in ("0", "false", "no"):
        return False
    return bool(_get_beta_invite_codes())


def _is_valid_beta_invite_code(submitted: str) -> bool:
    valid_codes = _get_beta_invite_codes()
    if not valid_codes:
        return True
    clean = (submitted or "").strip().upper()
    if not clean:
        return False
    return any(hmac.compare_digest(clean.encode("utf-8"), vc.encode("utf-8")) for vc in valid_codes)


def _validate_beta_signup_gate(vertical_id: str):
    """
    Enforce Beta Terms clickwrap acceptance and invite-only secret code before OAuth sign-up.
    Returns a redirect Response on failure, or None when allowed.
    """
    terms_ok = (request.args.get("terms_accepted") or "").strip() in ("1", "true", "yes", "on")
    if not terms_ok:
        flash("Please accept the Beta Terms of Service before connecting your email.", "error")
        return redirect(url_for("auth_login", vertical=vertical_id))

    submitted_code = (request.args.get("invite_code") or "").strip()
    if _is_beta_invite_required():
        if not _is_valid_beta_invite_code(submitted_code):
            flash("A valid Beta Invite Code is required during our invite-only validation phase.", "error")
            return redirect(url_for("auth_login", vertical=vertical_id))

    session["beta_terms_accepted"] = True
    if submitted_code:
        session["beta_invite_code"] = submitted_code.upper()[:64]
    return None


@app.route("/auth/login", methods=["GET"])
def auth_login():
    """
    Strict OAuth Sign-In Entry Point (Google Workspace & Microsoft 365) + Superuser Admin Support Sign-In.
    Accepts vertical query parameter from 'Start Free Contract Review' or 'Sign-in'.
    """
    vertical_id = (request.args.get("vertical") or "general_b2b").strip()
    if vertical_id not in VERTICAL_CONFIGS:
        vertical_id = "general_b2b"

    # If already logged in, route superuser to /admin and regular users to /dashboard
    if session.get("user_email"):
        if is_superuser_email(session.get("user_email")):
            return redirect(url_for("admin_universal_view"))
        return redirect(url_for("dashboard"))

    return render_template(
        "auth_login.html",
        active_nav="login",
        vertical_id=vertical_id,
        vertical=VERTICAL_CONFIGS[vertical_id],
        beta_invite_required=_is_beta_invite_required(),
        admin_totp_enabled=bool((os.environ.get("ADMIN_TOTP_SECRET") or "").strip()),
    )


def _get_client_ip() -> str:
    cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
    if cf_ip:
        return cf_ip[:64]
    xff = (request.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        return xff.split(",")[0].strip()[:64]
    return (request.remote_addr or "unknown").strip()[:64]


def _verify_totp_code(secret_b32: str, submitted_code: str, window: int = 1) -> bool:
    """Verify a 6-digit RFC 6238 TOTP code using pure Python stdlib (no extra dependencies)."""
    import base64
    import hashlib
    import struct
    import time

    clean_secret = (secret_b32 or "").strip().replace(" ", "").upper()
    clean_code = (submitted_code or "").strip().replace(" ", "")
    if not clean_secret or len(clean_code) != 6 or not clean_code.isdigit():
        return False
    pad_len = (-len(clean_secret)) % 8
    try:
        key = base64.b32decode(clean_secret + ("=" * pad_len), casefold=True)
    except Exception:
        return False

    now_counter = int(time.time() // 30)
    for offset in range(-window, window + 1):
        ctr = now_counter + offset
        msg = struct.pack(">Q", ctr)
        digest = hmac.new(key, msg, hashlib.sha1).digest()
        pos = digest[-1] & 0x0F
        truncated = struct.unpack(">I", digest[pos:pos + 4])[0] & 0x7FFFFFFF
        expected = f"{truncated % 1000000:06d}"
        if hmac.compare_digest(clean_code.encode("utf-8"), expected.encode("utf-8")):
            return True
    return False


def _verify_superuser_admin_credentials(email: str, password: str) -> bool:
    """
    Authenticate `admin@termpatrol.com`:
    1) When `ADMIN_SUPERUSER_PASSWORD` is configured, verify strictly against it (constant-time)
       and disable IONOS IMAP/SMTP fallback unless `ADMIN_ALLOW_IMAP_FALLBACK=true`.
    2) If `ADMIN_SUPERUSER_PASSWORD` is not yet configured, allow IMAP/SMTP fallback so admin isn't locked out.
    """
    clean_email = (email or "").strip().lower()
    if not is_superuser_email(clean_email) or not password:
        return False

    configured_secret = os.environ.get("ADMIN_SUPERUSER_PASSWORD") or ""
    if configured_secret:
        if hmac.compare_digest(password.encode("utf-8"), configured_secret.encode("utf-8")):
            return True
        allow_fallback = (os.environ.get("ADMIN_ALLOW_IMAP_FALLBACK") or "false").strip().lower() in ("1", "true", "yes")
        if not allow_fallback:
            return False

    imap_host = (os.environ.get("ADMIN_IMAP_HOST") or "imap.ionos.com").strip()
    try:
        with imaplib.IMAP4_SSL(imap_host, 993, timeout=8) as imap_conn:
            typ, _ = imap_conn.login(clean_email, password)
            if typ == "OK":
                return True
    except Exception as imap_err:
        logger.info(f"Superuser IMAP auth attempt notice for {clean_email} ({imap_host}): {imap_err}")

    smtp_host = (os.environ.get("ADMIN_SMTP_HOST") or "smtp.ionos.com").strip()
    try:
        with smtplib.SMTP_SSL(smtp_host, 465, timeout=8) as smtp_conn:
            code, _ = smtp_conn.login(clean_email, password)
            if int(code) in (235, 250):
                return True
    except Exception as smtp_err:
        logger.info(f"Superuser SMTP auth attempt notice for {clean_email} ({smtp_host}): {smtp_err}")

    return False


@app.route("/auth/admin-login", methods=["POST"])
def auth_admin_login():
    """
    Direct sign-in endpoint exclusively for platform superuser `admin@termpatrol.com`,
    protected by per-IP & account rate limiting (5 fails -> 30-min lockout) and optional TOTP 2FA.
    """
    import time

    client_ip = _get_client_ip()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    totp_code = request.form.get("totp_code") or ""

    locked, retry_secs = is_admin_login_locked(client_ip, email or SUPERUSER_ADMIN_EMAIL)
    if locked:
        mins = max(1, (retry_secs + 59) // 60)
        logger.warning(f"Blocked locked-out admin login attempt from {client_ip}")
        flash(f"Too many failed attempts. Administrator sign-in is temporarily locked for about {mins} minute(s).", "error")
        resp = redirect(url_for("auth_login"))
        resp.status_code = 429
        return resp

    if not is_superuser_email(email):
        record_admin_login_failure(client_ip, email or "invalid")
        time.sleep(0.75)
        flash("Invalid administrator credentials.", "error")
        return redirect(url_for("auth_login"))

    if not _verify_superuser_admin_credentials(email, password):
        record_admin_login_failure(client_ip, email)
        time.sleep(0.75)
        flash("Invalid administrator credentials.", "error")
        return redirect(url_for("auth_login"))

    totp_secret = (os.environ.get("ADMIN_TOTP_SECRET") or "").strip()
    if totp_secret and not _verify_totp_code(totp_secret, totp_code):
        record_admin_login_failure(client_ip, email)
        time.sleep(0.75)
        flash("Invalid or missing 6-digit authenticator code.", "error")
        return redirect(url_for("auth_login"))

    clear_admin_login_failures(client_ip, email)

    session.clear()
    session["user_email"] = SUPERUSER_ADMIN_EMAIL
    session["user_name"] = "TermPatrol Admin"
    session["full_name"] = "TermPatrol Admin"
    session["is_superuser"] = True

    existing_prof = get_user_profile(SUPERUSER_ADMIN_EMAIL)
    if not existing_prof or not existing_prof.get("full_name"):
        save_user_profile(
            email=SUPERUSER_ADMIN_EMAIL,
            full_name="TermPatrol Admin",
            company_name="TermPatrol",
            phone="",
            role_title="Platform Superuser",
        )

    logger.info(f"Superuser {SUPERUSER_ADMIN_EMAIL} signed in via /auth/admin-login")
    flash(f"Signed in as Superuser Administrator ({SUPERUSER_ADMIN_EMAIL}).", "success")
    return redirect(url_for("admin_universal_view"))


@app.route("/auth/google", methods=["GET"])
def auth_google():
    """
    Initiate Google Workspace OAuth flow.
    Supports live Google OAuth credentials when configured, with simulated dev fallback.
    Requests both Gmail read-only access and Calendar write access.
    """
    vertical_id = (request.args.get("vertical") or "general_b2b").strip()
    gate_resp = _validate_beta_signup_gate(vertical_id)
    if gate_resp is not None:
        return gate_resp
    google_client_id = os.environ.get("GOOGLE_CLIENT_ID")
    
    if google_client_id:
        redirect_uri = url_for("auth_callback", provider="google", _external=True)
        scope = (
            "openid email profile "
            "https://www.googleapis.com/auth/gmail.readonly "
            "https://www.googleapis.com/auth/gmail.settings.basic "
            "https://www.googleapis.com/auth/calendar.events"
        )
        login_hint = (request.args.get("login_hint") or "").strip()
        hint_param = f"&login_hint={urllib.parse.quote(login_hint)}" if login_hint else ""
        auth_url = (
            f"https://accounts.google.com/o/oauth2/v2/auth?"
            f"client_id={google_client_id}&"
            f"redirect_uri={urllib.parse.quote(redirect_uri)}&"
            f"response_type=code&"
            f"scope={urllib.parse.quote(scope)}&"
            f"state={urllib.parse.quote(vertical_id)}&"
            f"access_type=offline&prompt=consent{hint_param}"
        )
        return redirect(auth_url)

    # Simulated / Instant Google Workspace Sign-In for dev & testing
    mock_email = (request.args.get("email") or f"user@workspace.com").strip().lower()
    session["user_email"] = mock_email
    logger.info(f"User authenticated with Google: {mock_email}")
    if is_superuser_email(mock_email):
        session["user_name"] = "TermPatrol Admin"
        session["full_name"] = "TermPatrol Admin"
        session["is_superuser"] = True
        return redirect(url_for("admin_universal_view"))

    profile = get_user_profile(mock_email)
    if not profile or not profile.get("full_name"):
        session["user_name"] = mock_email.split("@")[0]
        flash("Welcome! Please complete your profile to continue.", "info")
        return redirect(url_for("user_profile", setup="1", vertical=vertical_id))

    session["user_name"] = profile.get("full_name") or mock_email.split("@")[0]
    session["full_name"] = profile.get("full_name")

    workspaces = get_user_workspaces(mock_email)
    if not workspaces:
        flash("Welcome! Please set up your first workspace to start monitoring contracts.", "info")
        return redirect(url_for("onboarding", vertical=vertical_id))
    primary_workspace_id = workspaces[0]["id"]
    session["active_workspace_id"] = primary_workspace_id
    flash(f"Signed in with Google as {mock_email}.", "success")
    return redirect(url_for("dashboard", workspace_id=primary_workspace_id))


@app.route("/auth/microsoft", methods=["GET"])
def auth_microsoft():
    """
    Initiate Microsoft Entra ID / M365 OAuth flow.
    Supports live Microsoft OAuth credentials when configured, with simulated dev fallback.
    Requests both Mail.Read and Calendars.ReadWrite access.
    """
    vertical_id = (request.args.get("vertical") or "general_b2b").strip()
    gate_resp = _validate_beta_signup_gate(vertical_id)
    if gate_resp is not None:
        return gate_resp
    ms_client_id = os.environ.get("MICROSOFT_CLIENT_ID")

    if ms_client_id:
        redirect_uri = url_for("auth_callback", provider="microsoft", _external=True)
        scope = "openid email profile User.Read Mail.Read MailboxSettings.ReadWrite Calendars.ReadWrite offline_access"
        login_hint = (request.args.get("login_hint") or "").strip()
        hint_param = f"&login_hint={urllib.parse.quote(login_hint)}" if login_hint else ""
        auth_url = (
            f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?"
            f"client_id={ms_client_id}&"
            f"redirect_uri={urllib.parse.quote(redirect_uri)}&"
            f"response_type=code&"
            f"scope={urllib.parse.quote(scope)}&"
            f"state={urllib.parse.quote(vertical_id)}{hint_param}"
        )
        return redirect(auth_url)

    # Simulated / Instant Microsoft 365 Sign-In for dev & testing
    mock_email = (request.args.get("email") or f"user@enterprise.onmicrosoft.com").strip().lower()
    session["user_email"] = mock_email
    logger.info(f"User authenticated with Microsoft: {mock_email}")
    if is_superuser_email(mock_email):
        session["user_name"] = "TermPatrol Admin"
        session["full_name"] = "TermPatrol Admin"
        session["is_superuser"] = True
        return redirect(url_for("admin_universal_view"))

    profile = get_user_profile(mock_email)
    if not profile or not profile.get("full_name"):
        session["user_name"] = mock_email.split("@")[0]
        flash("Welcome! Please complete your profile to continue.", "info")
        return redirect(url_for("user_profile", setup="1", vertical=vertical_id))

    session["user_name"] = profile.get("full_name") or mock_email.split("@")[0]
    session["full_name"] = profile.get("full_name")

    workspaces = get_user_workspaces(mock_email)
    if not workspaces:
        flash("Welcome! Please set up your first workspace to start monitoring contracts.", "info")
        return redirect(url_for("onboarding", vertical=vertical_id))
    primary_workspace_id = workspaces[0]["id"]
    session["active_workspace_id"] = primary_workspace_id
    flash(f"Signed in with Microsoft as {mock_email}.", "success")
    return redirect(url_for("dashboard", workspace_id=primary_workspace_id))


@app.route("/auth/connect-member/<provider>", methods=["GET"])
def auth_connect_member(provider: str):
    """
    Initiate Google or Microsoft OAuth specifically to connect & verify a workspace member email's
    forwarding filter/rule (and pull its 24-month historical contracts) without switching the primary user session.
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in first.", "info")
        return redirect(url_for("auth_login"))

    prov = (provider or "").strip().lower()
    ws_id = (request.args.get("workspace_id") or session.get("active_workspace_id") or "").strip().lower()
    target_email = (request.args.get("email") or "").strip().lower()
    auto_create = "1" if request.args.get("auto_create") == "1" else "0"

    if not ws_id or not can_user_access_workspace(user_email, ws_id):
        flash("Access denied to workspace.", "error")
        return redirect(url_for("dashboard"))

    state_token = f"verify_member|{ws_id}|{target_email}|{auto_create}"
    redirect_uri = url_for("auth_callback", provider=prov, _external=True)

    if prov == "google":
        google_client_id = os.environ.get("GOOGLE_CLIENT_ID")
        if not google_client_id:
            flash("Google OAuth is not configured on this server.", "error")
            return redirect(url_for("workspace_email_setup", workspace_id=ws_id))
        scope = (
            "openid email profile "
            "https://www.googleapis.com/auth/gmail.readonly "
            "https://www.googleapis.com/auth/gmail.settings.basic "
            "https://www.googleapis.com/auth/calendar.events"
        )
        auth_url = (
            f"https://accounts.google.com/o/oauth2/v2/auth?"
            f"client_id={google_client_id}&"
            f"redirect_uri={urllib.parse.quote(redirect_uri)}&"
            f"response_type=code&"
            f"scope={urllib.parse.quote(scope)}&"
            f"state={urllib.parse.quote(state_token)}&"
            f"login_hint={urllib.parse.quote(target_email)}&"
            f"access_type=offline&prompt=consent"
        )
        return redirect(auth_url)

    if prov == "microsoft":
        ms_client_id = os.environ.get("MICROSOFT_CLIENT_ID")
        if not ms_client_id:
            flash("Microsoft OAuth is not configured on this server.", "error")
            return redirect(url_for("workspace_email_setup", workspace_id=ws_id))
        scope = "openid email profile User.Read Mail.Read MailboxSettings.ReadWrite Calendars.ReadWrite offline_access"
        auth_url = (
            f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?"
            f"client_id={ms_client_id}&"
            f"redirect_uri={urllib.parse.quote(redirect_uri)}&"
            f"response_type=code&"
            f"scope={urllib.parse.quote(scope)}&"
            f"state={urllib.parse.quote(state_token)}&"
            f"login_hint={urllib.parse.quote(target_email)}&"
            f"prompt=consent"
        )
        return redirect(auth_url)

    abort(400)


@app.route("/auth/callback", methods=["GET"])
@app.route("/auth/callback/<provider>", methods=["GET"])
def auth_callback(provider: str = "google"):
    """
    OAuth Callback Handler for Google and Microsoft.
    Exchanges code for tokens, resolves email, checks profile, and redirects.
    """
    code = request.args.get("code")
    raw_state = request.args.get("state") or "general_b2b"
    is_member_verify_flow = raw_state.startswith("verify_member|")
    vertical_id = "general_b2b" if is_member_verify_flow else raw_state

    email = None
    full_name = None
    access_token = None
    refresh_token = None
    token_expiry = None

    # Handle live Google OAuth token exchange if code & credentials exist
    if provider == "google" and code:
        client_id = os.environ.get("GOOGLE_CLIENT_ID")
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
        if client_id and client_secret:
            try:
                redirect_uri = url_for("auth_callback", provider="google", _external=True)
                token_data = urllib.parse.urlencode({
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code"
                }).encode("utf-8")
                token_req = urllib.request.Request(
                    "https://oauth2.googleapis.com/token",
                    data=token_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}
                )
                with urllib.request.urlopen(token_req, timeout=10) as resp:
                    tokens = json.loads(resp.read().decode("utf-8"))
                    access_token = tokens.get("access_token")
                    refresh_token = tokens.get("refresh_token")
                    expires_in = tokens.get("expires_in", 3600)
                    token_expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

                # Fetch real email & name from Google's userinfo endpoint
                if access_token:
                    user_req = urllib.request.Request(
                        "https://www.googleapis.com/oauth2/v2/userinfo",
                        headers={"Authorization": f"Bearer {access_token}"}
                    )
                    with urllib.request.urlopen(user_req, timeout=10) as uresp:
                        user_info = json.loads(uresp.read().decode("utf-8"))
                        email = (user_info.get("email") or "").strip().lower()
                        full_name = user_info.get("name")
            except Exception as oauth_err:
                logger.error(f"Error during Google OAuth token exchange: {oauth_err}")
                flash("Google sign-in could not be completed. Please try again.", "error")
                return redirect(url_for("auth_login", vertical=vertical_id))

    # Handle live Microsoft OAuth token exchange if code & credentials exist
    if provider == "microsoft" and code:
        client_id = os.environ.get("MICROSOFT_CLIENT_ID")
        client_secret = os.environ.get("MICROSOFT_CLIENT_SECRET")
        if client_id and client_secret:
            try:
                redirect_uri = url_for("auth_callback", provider="microsoft", _external=True)
                token_data = urllib.parse.urlencode({
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code"
                }).encode("utf-8")
                token_req = urllib.request.Request(
                    "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                    data=token_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}
                )
                with urllib.request.urlopen(token_req, timeout=10) as resp:
                    tokens = json.loads(resp.read().decode("utf-8"))
                    access_token = tokens.get("access_token")
                    refresh_token = tokens.get("refresh_token")
                    expires_in = tokens.get("expires_in", 3600)
                    token_expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

                # Fetch real email & name from Microsoft Graph
                if access_token:
                    user_req = urllib.request.Request(
                        "https://graph.microsoft.com/v1.0/me",
                        headers={"Authorization": f"Bearer {access_token}"}
                    )
                    with urllib.request.urlopen(user_req, timeout=10) as uresp:
                        user_info = json.loads(uresp.read().decode("utf-8"))
                        email = (user_info.get("mail") or user_info.get("userPrincipalName") or "").strip().lower()
                        full_name = user_info.get("displayName")
            except Exception as oauth_err:
                logger.error(f"Error during Microsoft OAuth token exchange: {oauth_err}")
                flash("Microsoft sign-in could not be completed. Please try again.", "error")
                return redirect(url_for("auth_login", vertical=vertical_id))

    if not email:
        email = request.args.get("email") or session.get("user_email") or f"{provider}_user@company.com"
    email = email.strip().lower()

    scopes_str = (
        "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.settings.basic https://www.googleapis.com/auth/calendar.events"
        if provider == "google"
        else "User.Read Mail.Read MailboxSettings.ReadWrite Calendars.ReadWrite"
    )

    # Dedicated callback branch when connecting/verifying a specific workspace member email from /email-setup
    if is_member_verify_flow:
        parts = raw_state.split("|")
        target_ws_id = parts[1].strip().lower() if len(parts) > 1 else ""
        expected_member_email = parts[2].strip().lower() if len(parts) > 2 else ""
        should_auto_create = (parts[3].strip() == "1") if len(parts) > 3 else False

        if not access_token:
            flash("Authorization was cancelled or could not be completed.", "warning")
            return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))

        if expected_member_email and email != expected_member_email:
            flash(
                f"You signed into '{email}', which does not match '{expected_member_email}'. "
                f"Please sign into '{expected_member_email}' to verify forwarding for that email.",
                "error",
            )
            return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))

        save_oauth_connection(
            workspace_id=target_ws_id,
            provider=provider,
            email=email,
            access_token=access_token,
            refresh_token=refresh_token,
            token_expiry=token_expiry,
            scopes=scopes_str,
        )

        # If this is an additional mailbox, also scan its past 24 months of contracts automatically
        if email != (session.get("user_email") or "").strip().lower():
            try:
                perform_24_month_mailbox_scan(
                    workspace_id=target_ws_id,
                    email_to_scan=email,
                    is_new_email=True,
                )
            except Exception as scan_err:
                logger.warning(f"Member mailbox 24-month scan notice for {email}: {scan_err}")

        if provider == "microsoft" and should_auto_create:
            ws_vert = get_workspace_vertical(target_ws_id)
            vert_kws = VERTICAL_CONFIGS.get(ws_vert, VERTICAL_CONFIGS["general_b2b"]).get("search_keywords", [])
            auto_res = auto_create_microsoft_forwarding_rule(target_ws_id, email, keywords=vert_kws)
            if auto_res.get("verified"):
                flash(f"⚡ {auto_res.get('detail')}", "success")
                return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))

        if provider == "google" and should_auto_create:
            ws_vert = get_workspace_vertical(target_ws_id)
            vert_kws = VERTICAL_CONFIGS.get(ws_vert, VERTICAL_CONFIGS["general_b2b"]).get("search_keywords", [])
            q_str = format_search_query_string(vert_kws)
            auto_res = auto_create_gmail_forwarding_filter(target_ws_id, email, query_string=q_str)
            if auto_res.get("verified"):
                flash(f"⚡ {auto_res.get('detail')}", "success")
                return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))
            if auto_res.get("message"):
                flash(auto_res.get("message"), "info")
                return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))

        ver_res = verify_workspace_member_forwarding(target_ws_id, email, force_live_check=True)
        if ver_res.get("verified"):
            flash(f"✓ Forwarding verified for {email}: {ver_res.get('detail')}", "success")
        else:
            flash(
                f"Connected {email} ({provider.title()}). {ver_res.get('message')}",
                "info",
            )
        return redirect(url_for("workspace_email_setup", workspace_id=target_ws_id))

    session["user_email"] = email
    if is_superuser_email(email):
        admin_display = full_name or "TermPatrol Admin"
        session["user_name"] = admin_display
        session["full_name"] = admin_display
        session["is_superuser"] = True
        existing_prof = get_user_profile(email)
        if not existing_prof or not existing_prof.get("full_name"):
            save_user_profile(
                email=email,
                full_name=admin_display,
                company_name="TermPatrol",
                phone="",
                role_title="Platform Superuser",
            )
        flash(f"Signed in as Superuser Administrator ({email}).", "success")
        return redirect(url_for("admin_universal_view"))

    session["login_forwarding_check_pending"] = True
    session["forwarding_checked_workspaces"] = []

    if session.get("beta_terms_accepted"):
        try:
            record_beta_terms_acceptance(email, invite_code=session.get("beta_invite_code") or "")
        except Exception as bt_err:
            logger.warning(f"Failed recording beta terms acceptance for {email}: {bt_err}")

    # Persist live OAuth tokens in database under pending:<email> (avoiding >4KB browser cookie limits)
    # so first-time users proceeding through /profile and /onboarding attach tokens on workspace creation
    if access_token:
        session["oauth_provider"] = provider
        try:
            save_oauth_connection(
                workspace_id=f"pending:{email[:54]}",
                provider=provider,
                email=email,
                access_token=access_token,
                refresh_token=refresh_token,
                token_expiry=token_expiry,
                scopes=scopes_str,
            )
        except Exception as pend_err:
            logger.warning(f"Failed saving pending OAuth connection for {email}: {pend_err}")

        for existing_ws in get_user_workspaces(email):
            ws_id_existing = existing_ws.get("id")
            if ws_id_existing and ws_id_existing not in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic"):
                try:
                    save_oauth_connection(
                        workspace_id=ws_id_existing,
                        provider=provider,
                        email=email,
                        access_token=access_token,
                        refresh_token=refresh_token,
                        token_expiry=token_expiry,
                        scopes=scopes_str,
                    )
                except Exception as e_ws:
                    logger.warning(f"Failed saving OAuth token to existing workspace {ws_id_existing}: {e_ws}")

    profile = get_user_profile(email)
    if not profile or not profile.get("full_name"):
        resolved_name = full_name or email.split("@")[0]
        session["user_name"] = resolved_name
        if full_name:
            save_user_profile(
                email=email,
                full_name=full_name,
                company_name="",
                phone="",
                role_title="",
            )
        flash("Welcome! Please complete your profile to continue.", "info")
        return redirect(url_for("user_profile", setup="1", vertical=vertical_id))

    session["user_name"] = profile.get("full_name") or full_name or email.split("@")[0]
    session["full_name"] = profile.get("full_name") or full_name

    workspaces = get_user_workspaces(email)
    if not workspaces:
        flash("Welcome! Please set up your first workspace to start monitoring contracts.", "info")
        return redirect(url_for("onboarding", vertical=vertical_id))
    primary_workspace_id = workspaces[0]["id"]
    session["active_workspace_id"] = primary_workspace_id

    # If real tokens were obtained, persist into oauth_connections for the workspace
    if access_token:
        try:
            save_oauth_connection(
                workspace_id=primary_workspace_id,
                provider=provider,
                email=email,
                access_token=access_token,
                refresh_token=refresh_token,
                token_expiry=token_expiry,
                scopes=scopes_str,
            )
        except Exception as conn_err:
            logger.warning(f"Failed to persist OAuth connection: {conn_err}")

    # At every login, verify in the background whether forwarding rules are still in place for all workspace emails
    start_background_login_forwarding_check(email)

    flash(f"Signed in as {email}.", "success")
    return redirect(url_for("dashboard", workspace_id=primary_workspace_id))


@app.route("/profile", methods=["GET", "POST"])
def user_profile():
    """
    User Profile Management Route:
    - Initial sign-up setup mode (?setup=1) requires basic user information (Full Name, Company, Role, Phone).
    - Later allows users to view and update their profile details at any time.
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to view or edit your profile.", "info")
        return redirect(url_for("auth_login"))

    is_setup = request.args.get("setup") == "1" or request.form.get("is_setup") == "1"
    is_super = is_superuser_email(user_email)
    active_tab = "profile" if is_super else ("billing" if (request.args.get("tab") or "").strip().lower() == "billing" else "profile")
    vertical_id = (request.args.get("vertical") or request.form.get("vertical") or "general_b2b").strip()
    if vertical_id not in VERTICAL_CONFIGS:
        vertical_id = "general_b2b"

    if request.args.get("skip") == "1":
        return redirect(url_for("profile_skip", vertical=vertical_id))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        company_name = (request.form.get("company_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        role_title = (request.form.get("role_title") or "").strip()

        if not full_name:
            flash("Full Name is required.", "error")
            profile = {
                "email": user_email,
                "full_name": full_name,
                "company_name": company_name,
                "phone": phone,
                "role_title": role_title,
            }
            return render_template(
                "profile.html",
                active_nav="profile",
                active_tab="profile",
                profile=profile,
                user_email=user_email,
                is_setup=is_setup,
                is_superuser=is_super,
                billing_overview=None if is_setup else get_user_billing_overview(user_email),
                vertical_id=vertical_id,
            )

        save_user_profile(
            email=user_email,
            full_name=full_name,
            company_name=company_name,
            phone=phone,
            role_title=role_title,
        )
        session["user_name"] = full_name
        session["full_name"] = full_name

        if is_setup:
            if is_super:
                return redirect(url_for("admin_universal_view"))
            workspaces = get_user_workspaces(user_email)
            if not workspaces:
                flash(f"Welcome, {full_name}! Please set up your first workspace to start monitoring contracts.", "info")
                return redirect(url_for("onboarding", vertical=vertical_id))
            primary_ws_id = workspaces[0]["id"]
            session["active_workspace_id"] = primary_ws_id
            flash(f"Welcome, {full_name}!", "success")
            return redirect(url_for("dashboard", workspace_id=primary_ws_id))

        flash("Profile updated successfully.", "success")
        return redirect(url_for("user_profile", tab="profile"))

    profile = get_user_profile(user_email) or {"email": user_email}
    if (not is_setup) and (not is_super) and active_tab == "billing" and is_stripe_configured():
        sync_user_card_from_stripe(user_email)
    return render_template(
        "profile.html",
        active_nav="profile",
        active_tab=active_tab,
        profile=profile,
        user_email=user_email,
        is_setup=is_setup,
        is_superuser=is_super,
        billing_overview=None if is_setup else get_user_billing_overview(user_email),
        vertical_id=vertical_id,
    )


@app.route("/profile/skip", methods=["GET"])
def profile_skip():
    """
    Handles user skipping profile completion:
    - If user already has a workspace (and contracts) setup, take user to dashboard with their default workspace.
    - If user does not have workspace setup, take user to create workspace (/onboarding).
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to continue.", "info")
        return redirect(url_for("auth_login"))

    vertical_id = (request.args.get("vertical") or "general_b2b").strip()
    if vertical_id not in VERTICAL_CONFIGS:
        vertical_id = "general_b2b"

    workspaces = get_user_workspaces(user_email)
    if workspaces:
        default_ws = workspaces[0]["id"]
        session["active_workspace_id"] = default_ws
        return redirect(url_for("dashboard", workspace_id=default_ws))
    else:
        flash("Please set up your workspace to start monitoring contracts.", "info")
        return redirect(url_for("onboarding", vertical=vertical_id))


@app.route("/auth/logout", methods=["GET", "POST"])
def auth_logout():
    """Sign user out and clear active session."""
    session.pop("user_email", None)
    session.clear()
    flash("You have been signed out successfully.", "info")
    return redirect(url_for("landing_general_b2b"))


# ---------------------------------------------------------------------------
# Read-Only Demo Dashboard Route
# ---------------------------------------------------------------------------
@app.route("/demo", methods=["GET"])
def demo_dashboard():
    """
    Read-only demo workspace view (ws_default) accessible without requiring login.
    """
    return render_dashboard_view(workspace_id="ws_default", is_demo=True)


# ---------------------------------------------------------------------------
# Dashboard Route (Scoped by Authenticated Email)
# ---------------------------------------------------------------------------
@app.route("/dashboard", methods=["GET"])
def dashboard():
    """
    Scoped Dashboard route:
    - If ?demo=1 or demo mode requested, renders read-only demo dashboard for ws_default without login.
    - Otherwise enforces session['user_email'] authentication and scopes workspace switcher to ONLY
      the workspaces associated with the user's email or linked emails.
    """
    # 1. Check for Demo Mode parameter
    if request.args.get("demo") == "1":
        return render_dashboard_view(workspace_id="ws_default", is_demo=True)

    # 2. Enforce Authentication
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in with Google or Microsoft to view your dashboard.", "info")
        return redirect(url_for("auth_login"))

    is_super = is_superuser_email(user_email)
    requested_ws_id = request.args.get("workspace_id")
    if is_super and not requested_ws_id:
        return redirect(url_for("admin_universal_view"))

    # 3. Retrieve workspaces scoped to this authenticated user
    user_workspaces = get_user_workspaces(user_email)
    if not user_workspaces:
        flash("You do not have any workspaces yet. Create your first workspace to begin monitoring contracts.", "info")
        return redirect(url_for("onboarding"))

    # 4. Resolve requested workspace and enforce access scoping
    # If no workspace requested, show the workspace associated with the login email address by default (user_workspaces[0])
    if requested_ws_id:
        if not can_user_access_workspace(user_email, requested_ws_id):
            flash(f"Access denied: You are not authorized to view workspace '{requested_ws_id}'.", "error")
            requested_ws_id = user_workspaces[0]["id"]
    else:
        requested_ws_id = user_workspaces[0]["id"]

    session["active_workspace_id"] = requested_ws_id

    # Mandatory Ongoing Email Forwarding Setup Gate:
    # After the 24-month historical scan runs (when trigger_scan != '1'), force the user to complete
    # and verify email forwarding for EVERY email listed in the workspace before unlocking the dashboard.
    sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    if (not is_super) and requested_ws_id not in sample_ws_ids and request.args.get("trigger_scan") != "1":
        if not is_workspace_forwarding_fully_verified(requested_ws_id):
            return redirect(url_for("workspace_email_setup", workspace_id=requested_ws_id))

    return render_dashboard_view(workspace_id=requested_ws_id, is_demo=False, user_workspaces=user_workspaces)


# ---------------------------------------------------------------------------
# Mandatory Email Forwarding Setup & Per-Email Verification Workflow
# ---------------------------------------------------------------------------
@app.route("/workspaces/<workspace_id>/email-setup", methods=["GET"])
def workspace_email_setup(workspace_id: str):
    """
    Mandatory post-2-year-scan workflow step:
    Guides user through setting up forwarding rules to contracts+<workspace_id>@termpatrol.com
    and verifies EACH email address registered during workspace setup before unlocking the dashboard.
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to configure workspace email forwarding.", "info")
        return redirect(url_for("auth_login"))

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        flash(f"Access denied to workspace '{clean_ws}'.", "error")
        return redirect(url_for("dashboard"))

    current_workspace = get_workspace(clean_ws)
    if not current_workspace:
        abort(404)

    session["active_workspace_id"] = clean_ws
    user_workspaces = get_user_workspaces(user_email)
    vertical_id = current_workspace.get("vertical_id") or "general_b2b"
    vertical_info = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    raw_kws = vertical_info.get("search_keywords", [])
    search_query_string = format_search_query_string(raw_kws)
    outlook_keywords_list = [kw.strip().strip('"') for kw in raw_kws if kw.strip()]

    # Always run a fast live forwarding rule check when opening /email-setup so manually removed
    # Gmail filters/addresses or Outlook rules are immediately reflected on screen
    try:
        recheck_workspace_forwarding_rules(clean_ws, max_cache_age_sec=2.0)
    except Exception as recheck_err:
        logger.warning(f"Live forwarding recheck notice on email-setup for {clean_ws}: {recheck_err}")

    member_records = get_workspace_member_forwarding_records(clean_ws)
    verified_count = sum(1 for r in member_records if r.get("forwarding_verified"))
    total_count = len(member_records)
    all_verified = total_count > 0 and verified_count == total_count

    # Prioritize unverified emails first when choosing the default provider tab ('outlook' vs 'gmail')
    def _is_ms_record(rec_obj: dict) -> bool:
        em_l = (rec_obj.get("email") or "").lower()
        prov_l = (rec_obj.get("oauth_provider") or "").lower()
        return prov_l == "microsoft" or any(d in em_l for d in ("@hotmail.", "@outlook.", "@live.", "@msn."))

    unverified_records = [r for r in member_records if not r.get("forwarding_verified")]
    candidate_records = unverified_records if unverified_records else member_records
    default_setup_tab = "outlook" if any(_is_ms_record(r) for r in candidate_records[:1]) else (
        "outlook" if (not any(not _is_ms_record(r) for r in candidate_records) and any(_is_ms_record(r) for r in candidate_records)) else "gmail"
    )

    revoked_emails = [
        r["email"]
        for r in member_records
        if (not r.get("forwarding_verified")) and r.get("forwarding_verification_method") == "revoked_missing_rule"
    ]
    first_unverified_gmail = next(
        (r for r in unverified_records if not _is_ms_record(r)),
        next((r for r in member_records if not _is_ms_record(r)), None),
    )

    active_contracts, review_contracts = get_dashboard_contracts(clean_ws)
    scanned_contracts_count = len(active_contracts) + len(review_contracts)
    plan_tier = current_workspace.get("plan_tier") or get_workspace_plan(clean_ws) or "free"

    return render_template(
        "email_setup.html",
        active_nav="email_setup",
        current_workspace=current_workspace,
        all_workspaces=user_workspaces,
        vertical_info=vertical_info,
        search_query_string=search_query_string,
        outlook_keywords_list=outlook_keywords_list,
        default_setup_tab=default_setup_tab,
        revoked_emails=revoked_emails,
        first_unverified_gmail=first_unverified_gmail,
        forwarding_address=get_expected_forwarding_address(clean_ws),
        member_records=member_records,
        verified_count=verified_count,
        total_count=total_count,
        all_verified=all_verified,
        scanned_contracts_count=scanned_contracts_count,
        plan_tier=plan_tier,
    )


@app.route("/api/workspaces/<workspace_id>/background-forwarding-check", methods=["POST"])
def api_background_forwarding_check(workspace_id: str):
    """
    Non-blocking background check invoked after login to confirm every workspace email
    still has its Gmail or Microsoft forwarding rule active. If any email's forwarding rule
    was removed or disabled, only that email is unmarked and the client is redirected to setup.
    """
    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"error": "Access denied"}), 403

    res = recheck_workspace_forwarding_rules(clean_ws)

    checked_list = list(session.get("forwarding_checked_workspaces") or [])
    if clean_ws not in checked_list:
        checked_list.append(clean_ws)
    session["forwarding_checked_workspaces"] = checked_list
    session["login_forwarding_check_pending"] = False
    session.modified = True

    if not res.get("all_verified") and not is_superuser_email(user_email):
        missing_list = res.get("revoked_emails") or res.get("unverified_emails") or []
        if missing_list:
            joined = ", ".join(missing_list)
            noun = "that email" if len(missing_list) == 1 else "those emails"
            flash(
                f"⚠️ Forwarding rule missing or disabled for {joined}. Please complete forwarding setup for {noun} again below.",
                "warning",
            )
        res["redirect_url"] = url_for("workspace_email_setup", workspace_id=clean_ws, reverify="1")

    return jsonify(res), 200


@app.route("/api/workspaces/<workspace_id>/auto-create-outlook-rule", methods=["POST"])
def api_auto_create_outlook_rule(workspace_id: str):
    """
    1-Click API to automatically create (or repair) the 'TermPatrol Contract Forwarding'
    Inbox Rule inside a Microsoft / Hotmail / Outlook mailbox and verify it immediately.
    """
    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"error": "Access denied"}), 403

    data = request.get_json(silent=True) or request.form.to_dict() or {}
    target_email = (data.get("email") or user_email).strip().lower()

    ws_vert = get_workspace_vertical(clean_ws)
    vert_kws = VERTICAL_CONFIGS.get(ws_vert, VERTICAL_CONFIGS["general_b2b"]).get("search_keywords", [])
    res = auto_create_microsoft_forwarding_rule(clean_ws, target_email, keywords=vert_kws)

    updated_records = get_workspace_member_forwarding_records(clean_ws)
    verified_count = sum(1 for r in updated_records if r.get("forwarding_verified"))
    total_count = len(updated_records)
    res["verified_count"] = verified_count
    res["total_count"] = total_count
    res["all_workspace_emails_verified"] = total_count > 0 and verified_count == total_count
    return jsonify(res), 200


@app.route("/api/workspaces/<workspace_id>/auto-create-gmail-filter", methods=["POST"])
def api_auto_create_gmail_filter(workspace_id: str):
    """
    1-Click API to automatically create the Gmail contract forwarding filter (`gmail.settings.basic`)
    once the workspace forwarding address is confirmed in Gmail, and verify it immediately.
    """
    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"error": "Access denied"}), 403

    data = request.get_json(silent=True) or request.form.to_dict() or {}
    target_email = (data.get("email") or user_email).strip().lower()

    ws_vert = get_workspace_vertical(clean_ws)
    vert_kws = VERTICAL_CONFIGS.get(ws_vert, VERTICAL_CONFIGS["general_b2b"]).get("search_keywords", [])
    q_str = format_search_query_string(vert_kws)
    res = auto_create_gmail_forwarding_filter(clean_ws, target_email, query_string=q_str)

    updated_records = get_workspace_member_forwarding_records(clean_ws)
    verified_count = sum(1 for r in updated_records if r.get("forwarding_verified"))
    total_count = len(updated_records)
    res["verified_count"] = verified_count
    res["total_count"] = total_count
    res["all_workspace_emails_verified"] = total_count > 0 and verified_count == total_count
    return jsonify(res), 200


@app.route("/api/workspaces/<workspace_id>/verify-email-forwarding", methods=["POST"])
def api_verify_workspace_email_forwarding(workspace_id: str):
    """
    Verify email forwarding setup for a single workspace email or all unverified workspace emails.
    Checks live Gmail filters, Microsoft Graph inbox rules, Sent Items probes, and Inbound Webhook receipts.
    """
    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"error": "Access denied"}), 403

    data = request.get_json(silent=True) or request.form.to_dict() or {}
    verify_all = bool(data.get("verify_all"))
    target_email = (data.get("email") or "").strip().lower()
    force_live = bool(data.get("force_live_check", True))

    if verify_all:
        records = get_workspace_member_forwarding_records(clean_ws)
        results = []
        for rec in records:
            res = verify_workspace_member_forwarding(
                clean_ws,
                rec["email"],
                force_live_check=True,
            )
            results.append(res)
        updated_records = get_workspace_member_forwarding_records(clean_ws)
        verified_count = sum(1 for r in updated_records if r.get("forwarding_verified"))
        total_count = len(updated_records)
        return jsonify({
            "status": "ok",
            "results": results,
            "verified_count": verified_count,
            "total_count": total_count,
            "all_workspace_emails_verified": total_count > 0 and verified_count == total_count,
        }), 200

    if not target_email:
        return jsonify({"error": "Target email is required"}), 400

    result = verify_workspace_member_forwarding(clean_ws, target_email, force_live_check=force_live)
    updated_records = get_workspace_member_forwarding_records(clean_ws)
    matched_rec = next((r for r in updated_records if r.get("email") == target_email), None)
    if matched_rec:
        result["gmail_confirmation_code"] = matched_rec.get("gmail_confirmation_code")
        result["gmail_confirmation_url"] = matched_rec.get("gmail_confirmation_url")
    verified_count = sum(1 for r in updated_records if r.get("forwarding_verified"))
    total_count = len(updated_records)
    result["verified_count"] = verified_count
    result["total_count"] = total_count
    result["all_workspace_emails_verified"] = total_count > 0 and verified_count == total_count
    return jsonify(result), 200


@app.route("/api/workspaces/<workspace_id>/email-setup-status", methods=["GET"])
def api_workspace_email_setup_status(workspace_id: str):
    """
    Lightweight status endpoint polled by /email-setup so newly captured Gmail forwarding
    confirmation codes/links or inbound [TP-VERIFY-...] probes appear automatically on screen.
    """
    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"error": "Access denied"}), 403

    records = get_workspace_member_forwarding_records(clean_ws)
    verified_count = sum(1 for r in records if r.get("forwarding_verified"))
    total_count = len(records)
    serialized = []
    for r in records:
        serialized.append({
            "email": r.get("email"),
            "verified": bool(r.get("forwarding_verified")),
            "detail": r.get("forwarding_verification_detail"),
            "gmail_confirmation_code": r.get("gmail_confirmation_code"),
            "gmail_confirmation_url": r.get("gmail_confirmation_url"),
        })
    return jsonify({
        "members": serialized,
        "verified_count": verified_count,
        "total_count": total_count,
        "all_workspace_emails_verified": total_count > 0 and verified_count == total_count,
    }), 200


@app.route("/api/workspaces/<workspace_id>/upload-contract-pdf", methods=["POST"])
def api_workspace_upload_contract_pdf(workspace_id: str):
    """
    Manual PDF/DOCX contract ingestion inside a logged-in user's workspace.
    - Processes files strictly in memory (zero raw files written to disk or DB).
    - Prevents duplicate contracts by fingerprint hash AND workspace vendor/title/date matching.
    """
    from parser import extract_text_from_pdf, extract_text_from_docx
    from extractor import extract_contract_from_text
    from cancellation_guides import analyze_contract_text_fallback
    from db import find_duplicate_contract_in_workspace, insert_contract, check_duplicate_fingerprint

    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"ok": False, "error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"ok": False, "error": "Access denied to workspace"}), 403

    ws = get_workspace(clean_ws)
    vertical_id = (ws or {}).get("vertical_id") or "general_b2b"

    files = request.files.getlist("files")
    if not files:
        single = request.files.get("file")
        if single and single.filename:
            files = [single]
    files = [f for f in files if f and f.filename]

    if not files:
        return jsonify({"ok": False, "error": "Please select at least one PDF or DOCX contract file."}), 400
    if len(files) > 10:
        return jsonify({"ok": False, "error": "Please upload up to 10 contract files at a time."}), 400

    ingested = []
    duplicates = []
    errors = []

    for f in files:
        fname = f.filename.strip()
        low = fname.lower()
        if not low.endswith((".pdf", ".docx", ".txt")):
            errors.append({"filename": fname, "error": "Unsupported file type (use PDF, DOCX, or TXT)."})
            continue

        raw_bytes = f.read(10 * 1024 * 1024 + 1)
        if len(raw_bytes) > 10 * 1024 * 1024:
            errors.append({"filename": fname, "error": "File exceeds 10 MB limit."})
            continue

        if low.endswith(".pdf"):
            extracted_text = extract_text_from_pdf(raw_bytes, max_pages=40)
        elif low.endswith(".docx"):
            extracted_text = extract_text_from_docx(raw_bytes)
        else:
            extracted_text = raw_bytes.decode("utf-8", errors="ignore")

        if not extracted_text or len(extracted_text.strip()) < 30:
            errors.append({"filename": fname, "error": "Could not read text from this file (it may be a scanned image PDF)."})
            continue

        trimmed = extracted_text.strip()[:22000]
        content_hash = hashlib.sha256(trimmed.encode("utf-8")).hexdigest()
        fp_hash = hashlib.sha256(f"{clean_ws}|manual_pdf|{content_hash}".encode("utf-8")).hexdigest()

        # Fast duplicate check on identical uploaded document
        if check_duplicate_fingerprint(clean_ws, fp_hash):
            duplicates.append({
                "filename": fname,
                "vendor_name": fname,
                "reason": "This exact contract document has already been uploaded to this workspace.",
            })
            continue

        # Extract structured contract metadata (Gemini with smart fallback)
        extraction_obj = None
        try:
            extraction_obj = extract_contract_from_text(trimmed, vertical_id=vertical_id)
            ext_dict = extraction_obj.model_dump()
        except Exception as e:
            logger.warning(f"Manual PDF upload falling back to keyword analyzer for {fname}: {e}")
            ext_dict = analyze_contract_text_fallback(trimmed, filename=fname)
            ext_dict["is_valid_contract_or_renewal"] = True
            ext_dict["is_marketing_or_newsletter"] = False
            ext_dict["is_cancellation_or_termination"] = False

        vendor_name = (ext_dict.get("vendor_name") or "").strip() or fname
        contract_title = (ext_dict.get("contract_title") or "").strip() or fname
        exp_date = ext_dict.get("expiration_or_renewal_date")

        # Duplicate check against existing workspace contracts (vendor + title/expiry)
        dup_existing = find_duplicate_contract_in_workspace(
            workspace_id=clean_ws,
            vendor_name=vendor_name,
            contract_title=contract_title,
            expiration_date=exp_date,
            fingerprint_hash=fp_hash,
            strict_vendor_match=False,
        )
        if dup_existing:
            duplicates.append({
                "filename": fname,
                "vendor_name": vendor_name,
                "existing_id": dup_existing.get("id"),
                "reason": f"Duplicate skipped: '{dup_existing.get('vendor_name')}' ({dup_existing.get('contract_title')}) is already tracked in this workspace.",
            })
            continue

        conf = float(ext_dict.get("confidence_score") or 0.7)
        status = "active" if conf >= 0.85 else "review_needed"

        try:
            rec = insert_contract(
                workspace_id=clean_ws,
                fingerprint_hash=fp_hash,
                status=status,
                extraction=extraction_obj if extraction_obj is not None else ext_dict,
                raw_content="",
                sender_email=user_email,
                email_subject=f"Manual PDF Upload: {fname}",
                attachment_filename=fname,
                how_to_change_summary=ext_dict.get("how_to_change_summary"),
            )
            if rec.get("skipped_rejected"):
                duplicates.append({
                    "filename": fname,
                    "vendor_name": vendor_name,
                    "reason": "Previously marked as rejected/non-contract in this workspace.",
                })
                continue

            ingested.append({
                "id": rec.get("id"),
                "filename": fname,
                "vendor_name": vendor_name,
                "contract_title": contract_title,
                "expiration_or_renewal_date": exp_date,
                "notice_period_days": ext_dict.get("notice_period_days"),
                "annual_spend_estimate": ext_dict.get("annual_spend_estimate"),
                "status": rec.get("status") or status,
            })
        except Exception as e:
            logger.exception(f"Failed inserting manual PDF contract {fname}: {e}")
            errors.append({"filename": fname, "error": f"Database error saving contract: {e}"})

    return jsonify({
        "ok": True,
        "ingested": ingested,
        "duplicates": duplicates,
        "errors": errors,
    }), 200


@app.route("/api/workspaces/<workspace_id>/upload-cc-statements", methods=["POST"])
def api_workspace_upload_cc_statements(workspace_id: str):
    """
    Upload up to 3 months of credit card statements (PDF or CSV) in memory.
    Extracts recurring B2B vendor contracts and bypasses confidence scoring so
    the user can manually review, complete missing details, and accept each contract.
    """
    from parser import extract_text_from_pdf
    from extractor import extract_recurring_contracts_from_cc_statements
    from db import find_duplicate_contract_in_workspace

    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"ok": False, "error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"ok": False, "error": "Access denied to workspace"}), 403

    ws = get_workspace(clean_ws)
    vertical_id = (ws or {}).get("vertical_id") or "general_b2b"
    vertical_cfg = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])

    files = request.files.getlist("files")
    if not files:
        single = request.files.get("file")
        if single and single.filename:
            files = [single]
    files = [f for f in files if f and f.filename]

    if not files:
        return jsonify({"ok": False, "error": "Please upload 1 to 3 credit card statement files (PDF or CSV)."}), 400
    if len(files) > 3:
        return jsonify({"ok": False, "error": "Please upload at most 3 monthly credit card statements at a time."}), 400

    parts = []
    processed_names = []
    for idx, f in enumerate(files, start=1):
        fname = f.filename.strip()
        low = fname.lower()
        if not low.endswith((".pdf", ".csv", ".txt")):
            return jsonify({"ok": False, "error": f"Unsupported file '{fname}'. Please upload PDF or CSV statements."}), 400

        raw_bytes = f.read(10 * 1024 * 1024 + 1)
        if len(raw_bytes) > 10 * 1024 * 1024:
            return jsonify({"ok": False, "error": f"File '{fname}' exceeds the 10 MB limit."}), 400

        if low.endswith(".pdf"):
            txt = extract_text_from_pdf(raw_bytes, max_pages=30)
        else:
            txt = raw_bytes.decode("utf-8", errors="ignore")

        if txt and len(txt.strip()) >= 20:
            parts.append(f"=== Statement {idx}: {fname} ===\n{txt.strip()[:12000]}")
            processed_names.append(fname)

    if not parts:
        return jsonify({
            "ok": False,
            "error": "Could not extract readable transactions from the uploaded statement(s). If using scanned PDFs, try exporting a CSV or text PDF from your card portal."
        }), 400

    combined_statements = "\n\n".join(parts)
    candidates = extract_recurring_contracts_from_cc_statements(combined_statements, vertical_id=vertical_id)

    # Annotate each candidate with whether a matching vendor contract already exists in the workspace
    annotated = []
    for c in candidates:
        dup = find_duplicate_contract_in_workspace(
            workspace_id=clean_ws,
            vendor_name=c.get("vendor_name"),
            contract_title=c.get("suggested_title"),
            strict_vendor_match=True,
        )
        c["already_in_workspace"] = dup is not None
        c["existing_match_title"] = (f"{dup.get('vendor_name')} — {dup.get('contract_title')}") if dup else None
        annotated.append(c)

    return jsonify({
        "ok": True,
        "statements_processed": len(processed_names),
        "statement_names": processed_names,
        "candidates": annotated,
        "categories": vertical_cfg.get("categories") or ["Vendor Services"],
    }), 200


@app.route("/api/workspaces/<workspace_id>/accept-cc-contract", methods=["POST"])
def api_workspace_accept_cc_contract(workspace_id: str):
    """
    Accept a user-verified contract extracted from credit card statements.
    - Bypasses confidence scoring (saved directly as 'active' after manual user acceptance).
    - Checks for duplicate contracts in the workspace before accepting.
    """
    from db import find_duplicate_contract_in_workspace, insert_contract

    user_email = session.get("user_email")
    if not user_email:
        return jsonify({"ok": False, "error": "Authentication required"}), 401

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        return jsonify({"ok": False, "error": "Access denied to workspace"}), 403

    payload = request.get_json(silent=True) or {}
    vendor_name = (payload.get("vendor_name") or "").strip()
    contract_title = (payload.get("contract_title") or "").strip()
    category = (payload.get("category") or "Vendor Services").strip()
    exp_date_str = (payload.get("expiration_or_renewal_date") or "").strip() or None
    currency = (payload.get("currency") or "USD").strip().upper()[:3] or "USD"
    how_to_change = (payload.get("how_to_change_summary") or "").strip() or None
    evidence = (payload.get("statement_evidence") or "Extracted from uploaded credit card statements and verified manually.").strip()

    if not vendor_name or not contract_title:
        return jsonify({"ok": False, "error": "Vendor name and contract title are required."}), 400

    try:
        annual_spend = float(payload.get("annual_spend_estimate")) if payload.get("annual_spend_estimate") not in (None, "") else None
    except (ValueError, TypeError):
        annual_spend = None

    try:
        notice_days = int(payload.get("notice_period_days")) if payload.get("notice_period_days") not in (None, "") else None
    except (ValueError, TypeError):
        notice_days = None

    try:
        auto_renew_months = int(payload.get("auto_renewal_term_months")) if payload.get("auto_renewal_term_months") not in (None, "") else None
    except (ValueError, TypeError):
        auto_renew_months = None

    # Calculate cancellation deadline from expiration_or_renewal_date - notice_period_days
    calc_deadline = None
    if exp_date_str and notice_days is not None and notice_days >= 0:
        try:
            exp_dt = datetime.strptime(exp_date_str[:10], "%Y-%m-%d").date()
            calc_deadline = (exp_dt - timedelta(days=notice_days)).isoformat()
        except ValueError:
            pass

    fp_hash = hashlib.sha256(
        f"{clean_ws}|cc_statement|{vendor_name.lower()}|{contract_title.lower()}|{exp_date_str or ''}".encode("utf-8")
    ).hexdigest()

    # Check if a duplicate contract already exists in this workspace before accepting
    dup_existing = find_duplicate_contract_in_workspace(
        workspace_id=clean_ws,
        vendor_name=vendor_name,
        contract_title=contract_title,
        expiration_date=exp_date_str,
        fingerprint_hash=fp_hash,
        strict_vendor_match=True,
    )
    if dup_existing:
        return jsonify({
            "ok": False,
            "duplicate": True,
            "error": f"Duplicate contract detected: '{dup_existing.get('vendor_name')}' ({dup_existing.get('contract_title')}) is already tracked in this workspace.",
            "existing_id": dup_existing.get("id"),
        }), 409

    extraction_dict = {
        "is_valid_contract_or_renewal": True,
        "is_marketing_or_newsletter": False,
        "is_cancellation_or_termination": False,
        "vendor_name": vendor_name,
        "contract_title": contract_title,
        "category": category,
        "expiration_or_renewal_date": exp_date_str,
        "notice_period_days": notice_days,
        "calculated_cancellation_deadline": calc_deadline,
        "auto_renewal_term_months": auto_renew_months,
        "annual_spend_estimate": annual_spend,
        "currency": currency,
        "price_escalation_summary": None,
        "how_to_change_summary": how_to_change,
        "coi_or_compliance_expiry": None,
        "key_risk_flags": ["Added manually from credit card statement review"],
        "source_evidence_quote": evidence[:350],
        "confidence_score": 1.0,
    }

    try:
        rec = insert_contract(
            workspace_id=clean_ws,
            fingerprint_hash=fp_hash,
            status="active",
            extraction=extraction_dict,
            raw_content="",
            sender_email=user_email,
            email_subject=f"Credit Card Statement Import: {vendor_name}",
            attachment_filename=None,
            how_to_change_summary=how_to_change,
        )
        return jsonify({
            "ok": True,
            "contract": {
                "id": rec.get("id"),
                "vendor_name": vendor_name,
                "contract_title": contract_title,
                "calculated_cancellation_deadline": calc_deadline,
                "status": "active",
            },
        }), 200
    except Exception as e:
        logger.exception(f"Error saving accepted CC contract {vendor_name}: {e}")
        return jsonify({"ok": False, "error": f"Failed to save contract: {e}"}), 500


@app.route("/workspaces/<workspace_id>/email-setup/add-email", methods=["POST"])
def email_setup_add_member_email(workspace_id: str):
    """Add an additional forwarding email from the Email Setup page."""
    user_email = session.get("user_email")
    if not user_email:
        return redirect(url_for("auth_login"))

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        flash("Access denied.", "error")
        return redirect(url_for("dashboard"))

    new_email = (request.form.get("new_email") or "").strip().lower()
    if not new_email or "@" not in new_email:
        flash("Please enter a valid email address.", "error")
        return redirect(url_for("workspace_email_setup", workspace_id=clean_ws))

    existing = [e.lower() for e in get_workspace_emails(clean_ws)]
    if new_email in existing:
        flash(f"{new_email} is already listed in this workspace.", "info")
        return redirect(url_for("workspace_email_setup", workspace_id=clean_ws))

    add_workspace_member(clean_ws, new_email, role="owner")
    flash(f"Added {new_email}. Please setup and verify contract forwarding for this email.", "success")
    return redirect(url_for("workspace_email_setup", workspace_id=clean_ws))


@app.route("/workspaces/<workspace_id>/email-setup/remove-email", methods=["POST"])
def email_setup_remove_member_email(workspace_id: str):
    """Remove a mistyped or unneeded secondary email from the Email Setup page."""
    user_email = session.get("user_email")
    if not user_email:
        return redirect(url_for("auth_login"))

    clean_ws = workspace_id.strip().lower()
    if not can_user_access_workspace(user_email, clean_ws):
        flash("Access denied.", "error")
        return redirect(url_for("dashboard"))

    target_email = (request.form.get("email") or "").strip().lower()
    if target_email == user_email.strip().lower():
        flash("Your primary signed-in email cannot be removed from the workspace.", "error")
        return redirect(url_for("workspace_email_setup", workspace_id=clean_ws))

    if remove_workspace_member_email(clean_ws, target_email, protected_email=user_email):
        flash(f"Removed {target_email} from workspace forwarding setup.", "info")
    else:
        flash(f"Could not remove {target_email}.", "error")
    return redirect(url_for("workspace_email_setup", workspace_id=clean_ws))


# ---------------------------------------------------------------------------
# Contract Review & Approval Route (Enforces Scoping & Demo Guard)
# ---------------------------------------------------------------------------
@app.route("/contracts/<int:contract_id>/approve", methods=["POST"])
def approve_contract(contract_id: int):
    """
    Approve & Update Route:
    Enforces authentication, workspace scoping, and blocks modifications in demo mode.
    """
    # Check demo mode
    if request.args.get("demo") == "1":
        if request.is_json:
            return jsonify({"error": "Modifications are disabled in read-only demo mode."}), 403
        flash("Action disabled: Approvals cannot be performed in read-only demo mode.", "error")
        return redirect(url_for("demo_dashboard"))

    user_email = session.get("user_email")
    if not user_email:
        if request.is_json:
            return jsonify({"error": "Authentication required"}), 401
        flash("Please sign in to approve contracts.", "error")
        return redirect(url_for("auth_login"))

    contract = get_contract(contract_id)
    if not contract:
        if request.is_json:
            return jsonify({"error": f"Contract #{contract_id} not found"}), 404
        flash(f"Contract #{contract_id} not found.", "error")
        return redirect(url_for("dashboard"))

    # A cancelled contract cannot be reopened
    if contract.get("status") == "cancelled":
        if request.is_json:
            return jsonify({"error": "A cancelled contract cannot be reopened. New contracts for this vendor must be ingested as a separate contract."}), 400
        flash("Cancelled contracts cannot be reopened. If this vendor has a new agreement, it will be created as a new contract.", "error")
        return redirect(url_for("dashboard", workspace_id=contract["workspace_id"]))

    # Enforce workspace access check
    if not can_user_access_workspace(user_email, contract["workspace_id"]):
        logger.warning(f"Unauthorized approval attempt on contract {contract_id} by {user_email}")
        if request.is_json:
            return jsonify({"error": "Access denied: Unauthorized workspace"}), 403
        flash("Access denied: You do not have permission to modify contracts in this workspace.", "error")
        return redirect(url_for("dashboard"))

    # Enforce Free Starter plan 5-contract limit
    ws_plan = get_workspace_plan(contract["workspace_id"])
    if ws_plan == "free" and contract.get("status") != "active":
        active_c, _ = get_dashboard_contracts(contract["workspace_id"])
        if len(active_c) >= 5:
            if request.is_json:
                return jsonify({
                    "error": "Free Starter plan limit reached (5 of 5 contracts monitored). Upgrade to Pro ($49/month) to monitor unlimited contracts."
                }), 400
            flash("Free Starter plan limit reached (5 of 5 contracts monitored). Upgrade to Pro ($49/month) to monitor unlimited contracts.", "warning")
            return redirect(url_for("dashboard", workspace_id=contract["workspace_id"]))

    if request.is_json:
        data = request.get_json()
    else:
        data = request.form.to_dict()

    success = approve_and_update_contract(contract_id, data)
    if not success:
        if request.is_json:
            return jsonify({"error": f"Failed to approve contract {contract_id}"}), 400
        flash(f"Error: Could not update contract #{contract_id}.", "error")
        return redirect(url_for("dashboard", workspace_id=contract["workspace_id"]))

    vendor = data.get("vendor_name") or f"Contract #{contract_id}"
    logger.info(f"Approved contract {contract_id} ({vendor}) in workspace {contract['workspace_id']} by {user_email}")

    # If approved contract is in critical stage, automatically schedule calendar reminder
    try:
        primary_login_email = user_email or session.get("user_email") or "admin@termpatrol.com"
        auto_setup_critical_contract_calendar_reminders(contract["workspace_id"], primary_login_email=primary_login_email)
    except Exception as cal_ex:
        logger.warning(f"Calendar reminder setup after contract approval: {cal_ex}")

    if request.is_json:
        return jsonify({
            "status": "success",
            "contract_id": contract_id,
            "message": f"Contract for {vendor} approved and set to active.",
        }), 200

    flash(f"Contract for '{vendor}' has been approved and activated in TermPatrol alerts.", "success")
    return redirect(url_for("dashboard", workspace_id=contract["workspace_id"]))


@app.route("/contracts/<int:contract_id>/reject", methods=["POST"])
def reject_contract_route(contract_id: int):
    """
    Reject a Needs-Review item after user confirms it is NOT a contract (e.g. marketing newsletter).
    Keeps the rejected record in the database (`status = 'rejected'`) so future 24-month scans
    and inbound forwards automatically skip it without asking the user again.
    """
    if request.args.get("demo") == "1":
        if request.is_json:
            return jsonify({"error": "Modifications are disabled in read-only demo mode."}), 403
        flash("Action disabled: Rejections cannot be performed in read-only demo mode.", "error")
        return redirect(url_for("demo_dashboard"))

    user_email = session.get("user_email")
    if not user_email:
        if request.is_json:
            return jsonify({"error": "Authentication required"}), 401
        flash("Please sign in to manage review items.", "error")
        return redirect(url_for("auth_login"))

    contract = get_contract(contract_id)
    if not contract:
        if request.is_json:
            return jsonify({"error": f"Item #{contract_id} not found"}), 404
        flash(f"Item #{contract_id} not found.", "error")
        return redirect(url_for("dashboard"))

    ws_id = contract["workspace_id"]
    if not can_user_access_workspace(user_email, ws_id):
        if request.is_json:
            return jsonify({"error": "Access denied to workspace"}), 403
        flash("Access denied to this workspace.", "error")
        return redirect(url_for("dashboard"))

    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    reason = (payload.get("reason") or "Confirmed not a contract by user").strip()

    ok = reject_contract(contract_id=contract_id, reason=reason, user_email=user_email)
    if not ok:
        if request.is_json:
            return jsonify({"error": f"Failed to reject item #{contract_id}"}), 400
        flash(f"Could not reject item #{contract_id}.", "error")
        return redirect(url_for("dashboard", workspace_id=ws_id))

    vendor_label = contract.get("vendor_name") or contract.get("email_subject") or f"Item #{contract_id}"
    if request.is_json:
        return jsonify({
            "status": "rejected",
            "contract_id": contract_id,
            "workspace_id": ws_id,
            "message": f"Rejected '{vendor_label}' as not a contract. Future 2-year scans will skip it automatically.",
        }), 200

    flash(
        f"Rejected '{vendor_label}' as not a contract. It has been saved so future 2-year scans will skip it automatically.",
        "info",
    )
    return redirect(url_for("dashboard", workspace_id=ws_id))


# ---------------------------------------------------------------------------
# Contract History & Cancellation Routes
# ---------------------------------------------------------------------------
@app.route("/api/contracts/<int:contract_id>/history", methods=["GET"])
def contract_history_api(contract_id: int):
    """
    Retrieve chronological lifecycle history for a contract (renewals, cancellations, terms updates).
    """
    contract = get_contract(contract_id)
    if not contract:
        return jsonify({"error": f"Contract #{contract_id} not found"}), 404

    user_email = session.get("user_email")
    ws_id = contract.get("workspace_id")
    is_demo_ws = ws_id in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    if user_email and not is_demo_ws:
        if not can_user_access_workspace(user_email, ws_id):
            return jsonify({"error": "Access denied"}), 403

    history = get_contract_history(contract_id)
    return jsonify({
        "status": "success",
        "contract_id": contract_id,
        "contract": {
            "id": contract["id"],
            "vendor_name": contract["vendor_name"],
            "contract_title": contract["contract_title"],
            "status": contract["status"],
            "expiration_or_renewal_date": str(contract.get("expiration_or_renewal_date") or ""),
            "calculated_cancellation_deadline": str(contract.get("calculated_cancellation_deadline") or ""),
            "annual_spend_estimate": contract.get("annual_spend_estimate"),
            "how_to_change_summary": contract.get("how_to_change_summary"),
        },
        "history": history,
        "count": len(history),
    })


@app.route("/contracts/<int:contract_id>/cancel", methods=["POST"])
def cancel_contract_action(contract_id: int):
    """
    Move an active contract to permanently 'cancelled'.
    A cancelled contract cannot be reopened.
    """
    # Demo guard
    if request.args.get("demo") == "1":
        if request.is_json:
            return jsonify({"error": "Modifications are disabled in read-only demo mode."}), 403
        flash("Action disabled: Contracts cannot be cancelled in read-only demo mode.", "error")
        return redirect(url_for("demo_dashboard"))

    user_email = session.get("user_email")
    if not user_email:
        if request.is_json:
            return jsonify({"error": "Authentication required"}), 401
        flash("Please sign in to manage contracts.", "error")
        return redirect(url_for("auth_login"))

    contract = get_contract(contract_id)
    if not contract:
        if request.is_json:
            return jsonify({"error": f"Contract #{contract_id} not found"}), 404
        flash(f"Contract #{contract_id} not found.", "error")
        return redirect(url_for("dashboard"))

    ws_id = contract["workspace_id"]
    if not can_user_access_workspace(user_email, ws_id):
        if request.is_json:
            return jsonify({"error": "Access denied"}), 403
        flash("Access denied: You do not have permission to modify contracts in this workspace.", "error")
        return redirect(url_for("dashboard", workspace_id=ws_id))

    if contract.get("status") == "cancelled":
        flash(f"Contract #{contract_id} ({contract.get('vendor_name')}) is already cancelled.", "info")
        return redirect(url_for("dashboard", workspace_id=ws_id))

    reason = request.form.get("reason") or "Manual cancellation notice confirmed by team"
    cancel_contract(
        contract_id=contract_id,
        reason=reason,
        user_email=user_email,
        source_subject=f"Manual Cancellation Notice - {contract.get('vendor_name')}",
    )
    flash(f"Contract for {contract.get('vendor_name')} has been moved to Cancelled. It is now a permanent historical record and cannot be reopened.", "info")
    return redirect(url_for("dashboard", workspace_id=ws_id))


# ---------------------------------------------------------------------------
# Workspace Creation & Onboarding (POST /workspaces/create & /onboarding)
# ---------------------------------------------------------------------------
@app.route("/workspaces/create", methods=["POST"])
@app.route("/onboarding", methods=["GET", "POST"])
def onboarding():
    """
    Onboarding & Workspace Creation Route:
    - Default the new workspace's associated email to session['user_email'].
    - Allow user to specify custom default notice period (days).
    - Allow user to add multiple authorized email addresses under the same workspace.
    - Record all emails in workspace_members.
    - Display dedicated inbound address, filter keywords, and clear note on authorized emails.
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in before setting up or creating a workspace.", "info")
        return redirect(url_for("auth_login", vertical=request.args.get("vertical", "general_b2b")))

    user_workspaces = get_user_workspaces(user_email)
    requested_vertical = (request.args.get("vertical") or request.form.get("vertical_id") or "general_b2b").strip()
    if requested_vertical not in VERTICAL_CONFIGS:
        requested_vertical = "general_b2b"

    if request.method == "GET":
        return render_template(
            "onboarding.html",
            active_nav="onboarding",
            verticals=VERTICAL_CONFIGS,
            selected_vertical_id=requested_vertical,
            all_workspaces=user_workspaces,
            created_workspace=None,
        )

    # Process POST (either from /workspaces/create or /onboarding)
    name = (request.form.get("name") or "").strip()
    raw_id = (request.form.get("workspace_id") or "").strip()
    vertical_id = requested_vertical
    creator_email = (request.form.get("creator_email") or user_email).strip().lower()

    # Read default notice period days
    raw_notice_days = request.form.get("default_notice_period_days")
    try:
        default_notice_period_days = int(raw_notice_days) if raw_notice_days else 30
    except (ValueError, TypeError):
        default_notice_period_days = 30

    # Collect authorized emails: creator_email, user_email, secondary_email, and dynamic additional_emails[]
    member_emails = []
    for em in request.form.getlist("additional_emails[]") + request.form.getlist("additional_emails"):
        clean_em = em.strip().lower()
        if clean_em and "@" in clean_em and clean_em not in member_emails:
            member_emails.append(clean_em)

    secondary_email = (request.form.get("secondary_email") or "").strip().lower()
    if secondary_email and "@" in secondary_email and secondary_email not in member_emails:
        member_emails.append(secondary_email)

    if creator_email and creator_email not in member_emails:
        member_emails.append(creator_email)
    if user_email and user_email not in member_emails:
        member_emails.append(user_email)

    # Auto-generate clean slug if missing
    if not raw_id:
        clean_slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.lower()).strip("_")
        raw_id = f"ws_{clean_slug}" if clean_slug else f"ws_{int(datetime.now().timestamp())}"
    else:
        raw_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw_id.lower()).strip("_")

    if not name:
        name = f"Workspace {raw_id}"

    # Persist workspace and register all member emails in workspace_members
    created_ws = create_workspace(
        workspace_id=raw_id,
        name=name,
        vertical_id=vertical_id,
        creator_email=creator_email,
        default_notice_period_days=default_notice_period_days,
        member_emails=member_emails,
    )

    # Attach live OAuth tokens saved during sign-in (pending:<email>) to this newly created workspace
    providers_to_check = []
    if session.get("oauth_provider"):
        providers_to_check.append(session["oauth_provider"])
    for p in ("microsoft", "google"):
        if p not in providers_to_check:
            providers_to_check.append(p)

    for prov in providers_to_check:
        try:
            pend_conn = get_oauth_connection(f"pending:{user_email.strip().lower()[:54]}", prov)
            if pend_conn and pend_conn.get("access_token"):
                save_oauth_connection(
                    workspace_id=raw_id,
                    provider=prov,
                    email=pend_conn.get("email") or user_email,
                    access_token=pend_conn["access_token"],
                    refresh_token=pend_conn.get("refresh_token"),
                    token_expiry=pend_conn.get("token_expiry"),
                    scopes=pend_conn.get("scopes"),
                )
                break
        except Exception as po_err:
            logger.warning(f"Could not attach pending {prov} OAuth token to new workspace {raw_id}: {po_err}")

    selected_vertical = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    session["active_workspace_id"] = raw_id
    flash(f"Workspace '{name}' created successfully with vertical '{selected_vertical['display_name']}'!", "success")

    # Determine if this was an initial sign-up workspace or an additional workspace
    prior_workspaces = get_user_workspaces(user_email)
    is_initial = "1" if len(prior_workspaces) <= 1 else "0"

    # Immediately transition to dashboard with transparent 24-month mailbox scanner active
    return redirect(url_for(
        "dashboard",
        workspace_id=raw_id,
        trigger_scan="1",
        scan_email=creator_email or user_email,
        is_new_workspace="1",
        is_initial_signup=is_initial,
    ))


# ---------------------------------------------------------------------------
# Workspace Editing (POST /workspaces/<workspace_id>/edit)
# ---------------------------------------------------------------------------
@app.route("/workspaces/<workspace_id>/edit", methods=["POST"])
def edit_workspace_settings(workspace_id: str):
    """
    Update workspace settings:
    - Workspace name
    - Default notice period (days)
    - Authorized member email addresses (add/remove)
    """
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to modify workspace settings.", "info")
        return redirect(url_for("auth_login"))

    # Demo workspace cannot be edited
    if workspace_id == "ws_default" or request.args.get("demo") == "1":
        flash("Action disabled: Demo workspace cannot be modified.", "error")
        return redirect(url_for("demo_dashboard"))

    # Enforce access scoping
    if not can_user_access_workspace(user_email, workspace_id):
        flash(f"Access denied: You are not authorized to edit workspace '{workspace_id}'.", "error")
        return redirect(url_for("dashboard"))

    name = (request.form.get("name") or "").strip()
    raw_notice_days = request.form.get("default_notice_period_days")
    try:
        default_notice_period_days = int(raw_notice_days) if raw_notice_days else 30
    except (ValueError, TypeError):
        default_notice_period_days = 30

    # Collect member emails from form
    raw_emails = request.form.getlist("member_emails[]") + request.form.getlist("member_emails")
    member_emails = []
    for em in raw_emails:
        clean_em = em.strip().lower()
        if clean_em and "@" in clean_em and clean_em not in member_emails:
            member_emails.append(clean_em)

    # Ensure current user remains authorized
    if user_email and user_email not in member_emails:
        member_emails.append(user_email)

    # Identify any newly added emails before saving to trigger 24-month mailbox scan
    existing_emails = set(get_workspace_emails(workspace_id))
    newly_added_emails = [em for em in member_emails if em not in existing_emails]

    updated_ws = update_workspace(
        workspace_id=workspace_id,
        name=name,
        default_notice_period_days=default_notice_period_days,
        member_emails=member_emails,
        current_user_email=user_email,
    )

    if not updated_ws:
        flash("Failed to update workspace settings.", "error")
        return redirect(url_for("dashboard", workspace_id=workspace_id))

    # If new email address was added, trigger transparent 24-month scan for the new email!
    if newly_added_emails:
        invalidate_workspace_forwarding_cache(workspace_id)
        flash(f"Added authorized email(s): {', '.join(newly_added_emails)}. Scanning past 2 years of mailbox for contracts...", "info")
        return redirect(url_for(
            "dashboard",
            workspace_id=workspace_id,
            trigger_scan="1",
            scan_email=",".join(newly_added_emails),
            is_new_email="1",
        ))

    flash(f"Workspace '{name}' updated successfully.", "success")
    return redirect(url_for("dashboard", workspace_id=workspace_id))


def _start_stripe_checkout_for_user(user_email: str, workspace_id: Optional[str] = None, force_new_card: bool = False):
    """
    Upgrade signed-in user via Stripe:
    - If they already have a default credit card on Stripe and did not request a new card,
      subscribe immediately using their saved card without re-entering card details.
    - Otherwise, redirect to Stripe Checkout so they can enter/change their card details.
    """
    s_info = get_user_stripe_info(user_email)
    custom_p = s_info.get("custom_monthly_price")
    price_usd = float(custom_p) if custom_p is not None and float(custom_p) > 0 else 49.00
    cycle = s_info.get("billing_cycle") or "monthly"
    full_name = session.get("user_name") or s_info.get("full_name") or user_email.split("@")[0]

    # If the user is currently in 'cancelling' state (paid through next_billing_date) and is
    # rejoining Pro, defer the first Stripe charge to their next billing cycle via trial_end.
    trial_end_ts = None
    if s_info.get("plan_tier") == "pro" and (s_info.get("billing_status") or "").lower() == "cancelling":
        nbd = s_info.get("next_billing_date")
        if nbd:
            try:
                nb_date = nbd if isinstance(nbd, date) else datetime.strptime(str(nbd)[:10], "%Y-%m-%d").date()
                nb_dt = datetime(nb_date.year, nb_date.month, nb_date.day, 0, 0, 0, tzinfo=timezone.utc)
                ts_candidate = int(nb_dt.timestamp())
                # Stripe requires trial_end to be at least 48 hours or in the future; use if > now + 120
                if ts_candidate > int(datetime.now(timezone.utc).timestamp()) + 120:
                    trial_end_ts = ts_candidate
            except Exception:
                trial_end_ts = None

    if not force_new_card and trial_end_ts is None:
        saved_res = upgrade_with_saved_stripe_card(
            user_email=user_email,
            price_usd=price_usd,
            billing_cycle=cycle,
        )
        if saved_res.get("ok"):
            card_lbl = saved_res.get("card_summary") or "Card on file"
            flash(f"🎉 Payment confirmed (${price_usd:.2f}) using your {card_lbl}! Your account is now on the Pro Plan.", "success")
            if workspace_id:
                return redirect(url_for("dashboard", workspace_id=workspace_id))
            return redirect(url_for("user_profile", tab="billing"))
        if not saved_res.get("no_card") and saved_res.get("error"):
            flash(f"Saved card could not be charged ({saved_res['error']}). Please enter a valid card via Stripe Checkout.", "warning")

    base_success = url_for("stripe_checkout_success", _external=True)
    if workspace_id:
        success_url = f"{base_success}?session_id={{CHECKOUT_SESSION_ID}}&workspace_id={urllib.parse.quote(workspace_id)}"
        cancel_url = url_for("stripe_checkout_cancel", workspace_id=workspace_id, _external=True)
    else:
        success_url = f"{base_success}?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = url_for("stripe_checkout_cancel", _external=True)

    checkout_url, err = create_pro_checkout_session(
        user_email=user_email,
        full_name=full_name,
        success_url=success_url,
        cancel_url=cancel_url,
        price_usd=price_usd,
        billing_cycle=cycle,
        trial_end_ts=trial_end_ts,
    )
    if checkout_url:
        return redirect(checkout_url, code=303)
    flash(f"Could not start Stripe Checkout: {err or 'Unknown error'}", "error")
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/billing/upgrade", methods=["POST"])
def upgrade_user_tier():
    """Upgrade the signed-in user to Pro Plan (via saved Stripe card or Stripe Checkout)."""
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to manage your billing plan.", "info")
        return redirect(url_for("auth_login"))

    if is_stripe_configured():
        return _start_stripe_checkout_for_user(user_email, force_new_card=True)

    if set_user_plan(user_email, "pro"):
        flash("🎉 Successfully upgraded to Pro Plan! You now have unlimited contracts and full monitoring across your account.", "success")
    else:
        flash("Could not update subscription plan. Please try again.", "error")
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/billing/downgrade", methods=["POST"])
def downgrade_user_tier():
    """Switch the signed-in user to Free Starter tier and cancel any active Stripe subscription."""
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to manage your billing plan.", "info")
        return redirect(url_for("auth_login"))

    cancel_res = cancel_user_stripe_subscription(user_email, at_period_end=True)
    sched = schedule_user_downgrade_at_period_end(
        user_email,
        period_end_ymd=cancel_res.get("period_end_ymd"),
    )
    if sched.get("scheduled"):
        flash(
            f"Pro renewal cancelled. You will keep full Pro features through {sched['period_end_display']}, then move to Free Starter.",
            "info",
        )
    elif set_user_plan(user_email, "free"):
        flash("Your subscription plan has been switched to Free Starter.", "info")
    else:
        flash("Could not update subscription plan. Please try again.", "error")
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/billing/stripe/success", methods=["GET"])
def stripe_checkout_success():
    """Stripe Checkout success callback: verifies session, records payment, and activates Pro."""
    session_id = (request.args.get("session_id") or "").strip()
    ws_id = (request.args.get("workspace_id") or "").strip()
    user_email = session.get("user_email")
    if not session_id:
        flash("Missing Stripe checkout session ID.", "error")
        return redirect(url_for("user_profile", tab="billing"))

    res = verify_and_activate_checkout_session(session_id, expected_email=user_email)
    if res.get("ok"):
        amt = res.get("amount_usd", 49.00)
        if res.get("rejoin") and float(amt) == 0.0:
            flash("🎉 You have rejoined the Pro Plan! Your updated billing details are saved and your next billing cycle will begin on your scheduled renewal date.", "success")
        else:
            flash(f"🎉 Payment confirmed via Stripe (${amt:.2f})! Your account is now on the Pro Plan.", "success")
    else:
        flash(f"Stripe verification notice: {res.get('error', 'Could not verify payment.')}", "error")

    if ws_id:
        return redirect(url_for("dashboard", workspace_id=ws_id))
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/billing/stripe/cancel", methods=["GET"])
def stripe_checkout_cancel():
    """Stripe Checkout cancellation redirect."""
    ws_id = (request.args.get("workspace_id") or "").strip()
    flash("Stripe checkout was cancelled. Your plan was not changed and no charge was made.", "info")
    if ws_id:
        return redirect(url_for("dashboard", workspace_id=ws_id))
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/billing/stripe/portal", methods=["POST"])
def stripe_customer_portal():
    """Open Stripe Billing Portal so the user can manage cards, view Stripe invoices, or cancel."""
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to manage billing.", "info")
        return redirect(url_for("auth_login"))

    portal_url, err = create_customer_portal_session(
        user_email=user_email,
        return_url=url_for("user_profile", tab="billing", _external=True),
    )
    if portal_url:
        return redirect(portal_url, code=303)
    flash(f"Stripe Customer Portal unavailable: {err or 'No Stripe customer yet.'}", "info")
    return redirect(url_for("user_profile", tab="billing"))


@app.route("/api/webhooks/stripe", methods=["POST"])
def stripe_webhook_endpoint():
    """Stripe Webhook receiver for checkout.session.completed, invoice.paid, invoice.payment_failed, and subscription deletion."""
    payload_bytes = request.get_data()
    sig_header = request.headers.get("Stripe-Signature") or ""
    status_code, body = process_stripe_webhook(payload_bytes, sig_header)
    return jsonify(body), status_code


@app.route("/workspaces/<workspace_id>/upgrade", methods=["POST"])
def upgrade_workspace_tier(workspace_id: str):
    """Upgrade user/workspace to Pro tier ($49/month) via Stripe Checkout when configured."""
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to manage your workspace plan.", "info")
        return redirect(url_for("auth_login"))

    if not can_user_access_workspace(user_email, workspace_id) and workspace_id != "ws_default":
        flash("You do not have permission to manage subscriptions for this workspace.", "error")
        return redirect(url_for("dashboard", workspace_id=workspace_id))

    if is_stripe_configured():
        return _start_stripe_checkout_for_user(user_email, workspace_id=workspace_id, force_new_card=True)

    success = set_workspace_plan(workspace_id, "pro", user_email=user_email)
    if success:
        flash("🎉 Successfully upgraded to Pro Plan! You now have unlimited contracts, certified mail cancellation instructions, and multi-location monitoring.", "success")
    else:
        flash("Could not update subscription plan. Please try again.", "error")

    next_dest = (request.args.get("next") or "").strip().lower()
    if next_dest == "billing":
        return redirect(url_for("user_profile", tab="billing"))
    if next_dest == "admin":
        return redirect(url_for("admin_universal_view", tab="users"))
    return redirect(url_for("dashboard", workspace_id=workspace_id))


@app.route("/workspaces/<workspace_id>/downgrade", methods=["POST"])
def downgrade_workspace_tier(workspace_id: str):
    """Downgrade workspace to Free Starter tier and cancel any Stripe subscription."""
    user_email = session.get("user_email")
    if not user_email:
        flash("Please sign in to manage your workspace plan.", "info")
        return redirect(url_for("auth_login"))

    if not can_user_access_workspace(user_email, workspace_id) and workspace_id != "ws_default":
        flash("You do not have permission to manage subscriptions for this workspace.", "error")
        return redirect(url_for("dashboard", workspace_id=workspace_id))

    cancel_res = cancel_user_stripe_subscription(user_email, at_period_end=True)
    sched = schedule_user_downgrade_at_period_end(
        user_email,
        period_end_ymd=cancel_res.get("period_end_ymd"),
    )
    if sched.get("scheduled"):
        flash(
            f"Pro renewal cancelled. You will keep full Pro features through {sched['period_end_display']}, then move to Free Starter.",
            "info",
        )
    else:
        success = set_workspace_plan(workspace_id, "free", user_email=user_email)
        if success:
            flash("Workspace subscription plan switched to Free Starter.", "info")
        else:
            flash("Could not update subscription plan. Please try again.", "error")

    next_dest = (request.args.get("next") or "").strip().lower()
    if next_dest == "billing":
        return redirect(url_for("user_profile", tab="billing"))
    if next_dest == "admin":
        return redirect(url_for("admin_universal_view", tab="workspaces"))
    return redirect(url_for("dashboard", workspace_id=workspace_id))


@app.route("/pricing", methods=["GET"])
def pricing_page():
    """Redirect to the transparent two-tier pricing section on the landing page."""
    return redirect(url_for("landing_general_b2b", _anchor="pricing"))


# ---------------------------------------------------------------------------
# Contract Attachment PDF Viewer Route
# ---------------------------------------------------------------------------
@app.route("/contracts/<int:contract_id>/attachment", methods=["GET"])
def view_contract_attachment(contract_id: int):
    """
    View or download contract attachment (PDF).
    Serves existing disk file if present, or dynamically synthesizes a clean PDF
    using PyMuPDF (fitz) with contract details, risk flags, and change terms.
    """
    user_email = session.get("user_email")
    is_demo = request.args.get("demo") == "1"

    contract = get_contract(contract_id)
    if not contract:
        abort(404)

    # In non-demo mode, ensure user is authorized to access the contract's workspace
    if not is_demo and contract.get("workspace_id") != "ws_default":
        if not user_email or not can_user_access_workspace(user_email, contract["workspace_id"]):
            flash("Access denied: You are not authorized to view attachments for this workspace.", "error")
            return redirect(url_for("dashboard"))

    filename = contract.get("attachment_filename") or f"contract_{contract_id}.pdf"
    disk_path = contract.get("attachment_path")

    # If file exists on disk, stream it
    if disk_path and os.path.exists(disk_path):
        return send_file(disk_path, mimetype="application/pdf", as_attachment=False, download_name=filename)

    # Otherwise, dynamically synthesize a formatted PDF document
    pdf_bytes = generate_synthetic_contract_pdf(contract, filename)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Contract Calendar Reminder Routes (.ICS Download & Manual Sync)
# ---------------------------------------------------------------------------
@app.route("/contracts/<int:contract_id>/calendar.ics", methods=["GET"])
def download_contract_calendar_ics(contract_id: int):
    """
    Generate and serve an RFC 5545 iCalendar (.ics) event for the contract cancellation deadline.
    Users can open or import this into Apple Calendar, Google Calendar, Outlook, etc.
    """
    contract = get_contract(contract_id)
    if not contract:
        abort(404)

    if not contract.get("calendar_reminder_set"):
        from calendar_service import evaluate_reminder_eligibility
        eligible, _, _, reason = evaluate_reminder_eligibility(contract)
        if not eligible:
            flash(f"No calendar reminder available for {contract.get('vendor_name')}: {reason}.", "info")
            return redirect(url_for("dashboard", workspace_id=contract.get("workspace_id")))

    target_email = session.get("user_email") or contract.get("calendar_reminder_target_email") or "support@termpatrol.com"
    ics_body = generate_calendar_ics(contract, target_email=target_email)

    clean_vendor = re.sub(r"[^\w\-_]", "_", contract.get("vendor_name") or "Contract")
    filename = f"Cutoff_Reminder_{clean_vendor}_{contract_id}.ics"

    response = make_response(ics_body)
    response.headers["Content-Type"] = "text/calendar; charset=utf-8"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.route("/contracts/<int:contract_id>/setup-calendar-reminder", methods=["POST"])
def setup_contract_calendar_reminder_action(contract_id: int):
    """
    Manual trigger to set up or refresh calendar reminder for a critical contract.
    Uses the primary email that the user used to login.
    """
    user_email = session.get("user_email")
    contract = get_contract(contract_id)
    if not contract:
        abort(404)

    ws_id = contract.get("workspace_id")
    target_email = user_email or (get_workspace_emails(ws_id)[0] if get_workspace_emails(ws_id) else "admin@termpatrol.com")
    is_reschedule = (request.form.get("reschedule") == "1")

    res = setup_calendar_reminder_for_contract(
        contract_id,
        target_email=target_email,
        workspace_id=ws_id,
        allow_manual_reschedule=is_reschedule,
    )
    if res.get("success"):
        flash(
            f"📅 Calendar reminder scheduled for {res.get('reminder_date')} at 9:00 AM ({target_email})!",
            "success",
        )
    elif res.get("skipped"):
        flash(
            f"No calendar reminder set up for {contract.get('vendor_name')}: {res.get('error')}.",
            "info",
        )
    else:
        flash(f"Could not set up calendar reminder: {res.get('error', 'Unknown error')}", "error")

    return redirect(url_for("dashboard", workspace_id=ws_id))


# ---------------------------------------------------------------------------
# Health Check Route
# ---------------------------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint for deployment monitoring."""
    return jsonify({
        "status": "healthy",
        "service": "termpatrol",
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
        "mysql_configured": bool(os.environ.get("MYSQLHOST") or os.environ.get("MYSQL_URL")),
    }), 200


# ---------------------------------------------------------------------------
# Inbound Webhook Endpoint (Postmark-compatible)
# ---------------------------------------------------------------------------
@app.route("/api/webhooks/inbound-email", methods=["POST"])
def inbound_email_webhook():
    """
    Inbound Email Webhook endpoint accepting Postmark-style JSON payloads.
    
    Workflow:
    1. Resolve workspace_id from MailboxHash, headers, or query parameters.
    2. Clean HTML email body, strip reply chains, and extract attachments (PDF/DOCX).
    3. Look up workspace's vertical_id for vertical-specific extraction guidelines.
    4. Extract structured contract metadata using Gemini 3.5 Flash-Lite.
    5. Compute a SHA-256 fingerprint_hash from (workspace_id, vendor_name/sender, contract_title/subject, content_hash)
       to enforce deduplication via uq_workspace_fingerprint.
    6. Set status to 'needs_review' if confidence_score < 0.85 (or 'active' otherwise).
    7. Persist contract record into MySQL.
    """
    content_type = (request.headers.get("Content-Type") or "").lower()
    payload = None
    if "message/rfc822" in content_type or "text/plain" in content_type or "application/octet-stream" in content_type:
        raw_mime = request.get_data()
        if raw_mime:
            payload = convert_raw_mime_to_payload(
                raw_mime,
                envelope_from=request.headers.get("X-Envelope-From"),
                envelope_to=request.headers.get("X-Envelope-To"),
            )
    else:
        payload = request.get_json(force=True, silent=True)
        if isinstance(payload, dict) and payload.get("RawMime"):
            raw_b = payload["RawMime"].encode("utf-8") if isinstance(payload["RawMime"], str) else payload["RawMime"]
            payload = convert_raw_mime_to_payload(
                raw_b,
                envelope_from=payload.get("From") or request.headers.get("X-Envelope-From"),
                envelope_to=payload.get("To") or request.headers.get("X-Envelope-To"),
            )

    if not payload:
        return jsonify({"error": "Invalid or missing email payload"}), 400

    # Extract plus-addressing tag from To / OriginalRecipient (e.g., contracts+ws_id@termpatrol.com)
    plus_ws_id = None
    for rcpt_field in ("OriginalRecipient", "To"):
        rcpt_val = payload.get(rcpt_field) or ""
        plus_match = re.search(r"\+([a-zA-Z0-9_\-]+)@", str(rcpt_val))
        if plus_match:
            plus_ws_id = plus_match.group(1)
            break

    # 1. Resolve workspace_id (Postmark MailboxHash, plus-addressing, headers, or query parameters)
    workspace_id = (
        payload.get("MailboxHash")
        or plus_ws_id
        or request.args.get("workspace_id")
        or request.headers.get("X-Workspace-Id")
        or payload.get("workspace_id")
        or os.environ.get("DEFAULT_WORKSPACE_ID", "ws_default")
    ).strip()

    # 2. Parse email body and attachments
    try:
        parsed = parse_inbound_email(payload)
    except Exception as e:
        logger.exception("Failed to parse inbound email payload")
        return jsonify({"error": f"Payload parsing failed: {str(e)}"}), 422

    # 2b. Intercept Gmail forwarding confirmation codes or [TP-VERIFY-...] test probes,
    # and mark real forwarded emails from authorized workspace members as verified
    try:
        verify_intercept = process_inbound_forwarding_verification_or_confirmation(
            workspace_id=workspace_id,
            payload=payload,
            parsed=parsed,
        )
        if verify_intercept is not None:
            return jsonify(verify_intercept), 200
    except Exception as ver_err:
        logger.warning(f"Inbound forwarding verification check notice: {ver_err}")

    combined_text = parsed.get("combined_text", "").strip()
    if not combined_text:
        logger.warning(f"Inbound email from {parsed.get('sender_email')} contained no readable text or attachments.")
        return jsonify({
            "status": "skipped",
            "message": "Email contained no readable text body or supported attachments (PDF/DOCX)."
        }), 200

    # 2c. Pre-check if this sender/subject was already rejected as a non-contract by the user
    if is_message_or_contract_rejected(
        workspace_id=workspace_id,
        sender_email=parsed.get("sender_email"),
        email_subject=parsed.get("subject"),
    ):
        logger.info(f"Auto-skipping previously rejected email in {workspace_id}: '{parsed.get('subject')}'")
        return jsonify({
            "status": "rejected_previously",
            "message": "Email matches a previously rejected non-contract item and was skipped automatically.",
            "workspace_id": workspace_id,
        }), 200

    # 3. Retrieve workspace vertical
    vertical_id = get_workspace_vertical(workspace_id)

    # 4. Extract structured metadata using Gemini 3.5 Flash-Lite
    try:
        extraction: ContractExtractionResult = extract_contract_from_text(
            raw_text=combined_text,
            vertical_id=vertical_id,
        )
    except Exception as e:
        logger.exception(f"Gemini extraction failed for workspace {workspace_id}")
        return jsonify({"error": f"LLM contract extraction failed: {str(e)}"}), 502

    # 5. Compute deterministic SHA-256 fingerprint_hash (workspace_id, vendor_key, title_key, lifecycle_disc)
    # Includes expiration date or cancellation marker so future renewals and cancellation notices
    # are never blocked by the original contract creation's fingerprint_hash!
    from extractor import is_cancellation_message as _is_canc_msg
    vendor_key = (extraction.vendor_name or parsed["sender_email"] or "unknown_vendor").strip().lower()
    title_key = (extraction.contract_title or parsed["subject"] or "untitled_contract").strip().lower()
    is_canc_flag = bool(getattr(extraction, "is_cancellation_or_termination", False)) or _is_canc_msg(parsed.get("subject", ""), "")
    lifecycle_disc = f"cancel:{parsed.get('subject', '').strip().lower()}" if is_canc_flag else (extraction.expiration_or_renewal_date or "").strip()

    fingerprint_raw = f"{workspace_id}|{vendor_key}|{title_key}|{lifecycle_disc}"
    fingerprint_hash = hashlib.sha256(fingerprint_raw.encode("utf-8")).hexdigest()

    # 6. Deduplication check against uq_workspace_fingerprint
    if check_duplicate_fingerprint(workspace_id, fingerprint_hash):
        logger.info(f"Duplicate contract detected for workspace {workspace_id} (hash: {fingerprint_hash})")
        return jsonify({
            "status": "duplicate",
            "message": "Contract already processed (uq_workspace_fingerprint)",
            "workspace_id": workspace_id,
            "fingerprint_hash": fingerprint_hash,
            "vendor_name": extraction.vendor_name,
            "contract_title": extraction.contract_title,
        }), 200

    # 6b. Check if this vendor/title/fingerprint was previously rejected as non-contract
    if is_message_or_contract_rejected(
        workspace_id=workspace_id,
        sender_email=parsed.get("sender_email"),
        email_subject=parsed.get("subject"),
        fingerprint_hash=fingerprint_hash,
        vendor_name=extraction.vendor_name,
        contract_title=extraction.contract_title,
    ):
        logger.info(f"Auto-skipping previously rejected contract candidate '{extraction.vendor_name}' in {workspace_id}")
        return jsonify({
            "status": "rejected_previously",
            "message": "Candidate matches a previously rejected non-contract item and was skipped automatically.",
            "workspace_id": workspace_id,
        }), 200

    # 7. Determine contract status (exclude clear marketing/newsletters while preserving borderline contracts in review)
    if not extraction.is_valid_contract_or_renewal and not extraction.is_cancellation_or_termination:
        is_mktg = bool(getattr(extraction, "is_marketing_or_newsletter", False))
        conf_val = extraction.confidence_score if extraction.confidence_score is not None else 0.0
        if is_mktg or conf_val < 0.45:
            logger.info(
                f"Filtered out non-contract/marketing email in {workspace_id}: "
                f"vendor='{extraction.vendor_name}', subject='{parsed.get('subject')}', confidence={conf_val}"
            )
            return jsonify({
                "status": "skipped_non_contract",
                "message": "Email evaluated as marketing/newsletter rather than a vendor contract.",
                "workspace_id": workspace_id,
                "vendor_name": extraction.vendor_name,
                "confidence_score": conf_val,
            }), 200
        status = "needs_review"
    elif extraction.confidence_score is not None and extraction.confidence_score < 0.85:
        status = "needs_review"
    else:
        status = "active"

    # 8. Persist to MySQL database
    try:
        record = insert_contract(
            workspace_id=workspace_id,
            fingerprint_hash=fingerprint_hash,
            status=status,
            extraction=extraction,
            raw_content=combined_text,
            sender_email=parsed["sender_email"],
            email_subject=parsed["subject"],
            attachment_filename=parsed.get("primary_attachment_filename"),
            how_to_change_summary=extraction.how_to_change_summary,
        )
    except Exception as e:
        # Handle concurrent insert race condition gracefully
        if "uq_workspace_fingerprint" in str(e) or "Duplicate entry" in str(e):
            logger.info(f"Handled concurrent duplicate insert for {fingerprint_hash}")
            return jsonify({
                "status": "duplicate",
                "message": "Contract already processed (uq_workspace_fingerprint)",
                "workspace_id": workspace_id,
                "fingerprint_hash": fingerprint_hash,
            }), 200
        logger.exception("Failed to insert contract into database")
        return jsonify({"error": f"Database insertion failed: {str(e)}"}), 500

    logger.info(
        f"Successfully processed contract {record.get('id')} for workspace {workspace_id}: "
        f"vendor='{extraction.vendor_name}', status='{status}', confidence={extraction.confidence_score}"
    )

    return jsonify({
        "status": "success",
        "contract_id": record.get("id"),
        "workspace_id": workspace_id,
        "contract_status": status,
        "fingerprint_hash": fingerprint_hash,
        "vendor_name": extraction.vendor_name,
        "contract_title": extraction.contract_title,
        "category": extraction.category,
        "confidence_score": extraction.confidence_score,
        "expiration_or_renewal_date": extraction.expiration_or_renewal_date,
        "calculated_cancellation_deadline": extraction.calculated_cancellation_deadline,
        "notice_period_days": extraction.notice_period_days,
        "auto_renewal_term_months": extraction.auto_renewal_term_months,
        "annual_spend_estimate": extraction.annual_spend_estimate,
        "currency": extraction.currency,
        "key_risk_flags": extraction.key_risk_flags,
        "source_evidence_quote": extraction.source_evidence_quote,
        "how_to_change_summary": extraction.how_to_change_summary,
        "attachment_filename": parsed.get("primary_attachment_filename"),
        "is_valid_contract_or_renewal": extraction.is_valid_contract_or_renewal,
    }), 201


# ---------------------------------------------------------------------------
# Task 6 Alert Scanner & Worker Trigger Endpoints
# ---------------------------------------------------------------------------
@app.route("/api/alerts/run", methods=["POST", "GET"])
def trigger_alert_scan():
    """
    Trigger daily contract cancellation deadline alert scan via API or Cron.
    Queries contracts within vertical lead windows and records alerts into alert_logs.
    """
    from alerts import run_alert_scan
    workspace_id = request.args.get("workspace_id")
    dry_run = request.args.get("dry_run", "").lower() in ("true", "1")
    force = request.args.get("force", "").lower() in ("true", "1")

    result = run_alert_scan(workspace_id=workspace_id, dry_run=dry_run, force=force)
    if not workspace_id:
        try:
            result["billing_renewals"] = process_due_pro_renewals(dry_run=dry_run)
        except Exception as b_err:
            result["billing_renewals"] = {"error": str(b_err)}
    return jsonify(result), 200


@app.route("/api/billing/run-renewals", methods=["POST", "GET"])
def api_run_due_pro_renewals():
    """
    Daily billing-date processor: charges all Pro users whose next_billing_date <= today
    their recurring rate via Stripe, or marks them past_due if the card charge fails.
    """
    dry_run = request.args.get("dry_run", "").lower() in ("true", "1")
    res = process_due_pro_renewals(dry_run=dry_run)
    return jsonify(res), 200


@app.route("/api/alerts/history", methods=["GET"])
def alert_history():
    """Retrieve history of dispatched contract cancellation alerts."""
    from db import get_alert_logs
    workspace_id = request.args.get("workspace_id")
    limit = int(request.args.get("limit", 50))
    logs = get_alert_logs(workspace_id=workspace_id, limit=limit)
    return jsonify({
        "workspace_id": workspace_id or "all",
        "total_alerts": len(logs),
        "alerts": logs,
    }), 200


@app.route("/api/workspaces/<workspace_id>/scan-mailbox", methods=["POST"])
@app.route("/api/scan/mailbox", methods=["POST"])
def api_scan_mailbox(workspace_id: str = None):
    """
    Transparent 24-Month Mailbox Scan Endpoint.
    Initiates a transparent scan of the specified mailbox for the past 2 years of vendor contracts,
    renewal terms, and cancellation deadlines.
    Can be called for:
      - Initial sign-up workspace setup
      - Adding a new workspace
      - Adding a new email address to an existing workspace
      - Manual user-triggered transparent scan
    """
    data = request.get_json(silent=True) or request.form.to_dict() or request.args.to_dict()
    target_ws = workspace_id or data.get("workspace_id") or session.get("active_workspace_id") or "ws_default"
    
    user_email = session.get("user_email")
    email_to_scan = (data.get("email") or data.get("scan_email") or user_email or "user@workspace.com").strip().lower()

    # If comma-separated emails were passed (multiple emails added), take the first or primary
    if "," in email_to_scan:
        email_to_scan = email_to_scan.split(",")[0].strip()
    
    # Check permissions (allow if user is authorized, or if it's new workspace / demo)
    is_demo = target_ws == "ws_default" or request.args.get("demo") == "1"
    if not is_demo and user_email and not can_user_access_workspace(user_email, target_ws):
        workspace_emails = get_workspace_emails(target_ws)
        if user_email not in workspace_emails and email_to_scan not in workspace_emails:
            return jsonify({"status": "error", "message": f"Access denied to workspace '{target_ws}'."}), 403

    raw_is_new_email = data.get("is_new_email")
    is_new_email = True if raw_is_new_email in (True, "1", "true", "True") else False

    # Execute transparent 24-month scan
    scan_result = perform_24_month_mailbox_scan(
        workspace_id=target_ws,
        email_to_scan=email_to_scan,
        is_new_email=is_new_email,
    )

    return jsonify(scan_result), 200


@app.route("/api/worker/backfill", methods=["POST"])
def trigger_worker_backfill():
    """
    Trigger historical connector backfill (Microsoft Graph or Google Workspace).
    """
    from worker import MicrosoftGraphConnector, GoogleWorkspaceConnector, ingest_normalized_message
    data = request.get_json(silent=True) or request.args.to_dict()
    workspace_id = data.get("workspace_id") or "ws_default"
    connector_type = (data.get("connector") or "all").lower()
    vertical_id = get_workspace_vertical(workspace_id)

    results = []

    if connector_type in ("microsoft", "all"):
        ms_conn = MicrosoftGraphConnector(workspace_id)
        messages = ms_conn.fetch_historical_messages(vertical_id)
        for m in messages:
            res = ingest_normalized_message(workspace_id, m)
            results.append({"connector": "microsoft_graph", "result": res})

    if connector_type in ("google", "all"):
        g_conn = GoogleWorkspaceConnector(workspace_id)
        messages = g_conn.fetch_historical_messages(vertical_id)
        for m in messages:
            res = ingest_normalized_message(workspace_id, m)
            results.append({"connector": "google_workspace", "result": res})

    return jsonify({
        "workspace_id": workspace_id,
        "vertical_id": vertical_id,
        "processed_count": len(results),
        "items": results,
    }), 200


@app.route("/api/connectors/test", methods=["GET"])
def test_connectors():
    """
    Test mailbox connectivity for Microsoft Graph and Google Workspace.
    Verifies that access tokens are valid and reports the authenticated mailbox email address.
    """
    from worker import MicrosoftGraphConnector, GoogleWorkspaceConnector
    workspace_id = request.args.get("workspace_id") or "ws_default"
    provider = (request.args.get("provider") or "all").lower()
    token = request.args.get("token")
    vertical_id = get_workspace_vertical(workspace_id)

    results = {}

    if provider in ("microsoft", "all"):
        ms = MicrosoftGraphConnector(workspace_id, access_token=token)
        results["microsoft"] = ms.test_connection()
        results["microsoft"]["query_preview"] = ms.build_24_month_search_query(vertical_id)

    if provider in ("google", "all"):
        g = GoogleWorkspaceConnector(workspace_id, access_token=token)
        results["google"] = g.test_connection()
        results["google"]["query_preview"] = g.build_24_month_search_query(vertical_id)

    return jsonify({
        "workspace_id": workspace_id,
        "vertical_id": vertical_id,
        "connectors": results,
    }), 200


@app.route("/api/connectors/save", methods=["POST"])
def save_connector_token():
    """
    Store or update an encrypted OAuth connection for a workspace.
    """
    from db import save_oauth_connection
    data = request.get_json(silent=True) or request.form.to_dict()
    workspace_id = (data.get("workspace_id") or "ws_default").strip()
    provider = (data.get("provider") or "microsoft").strip().lower()
    email = (data.get("email") or "").strip()
    access_token = (data.get("access_token") or "").strip()
    refresh_token = (data.get("refresh_token") or "").strip()
    scopes = (data.get("scopes") or ("Mail.Read" if provider == "microsoft" else "https://www.googleapis.com/auth/gmail.readonly")).strip()

    if not access_token:
        return jsonify({"error": "access_token is required"}), 400

    conn_id = save_oauth_connection(
        workspace_id=workspace_id,
        provider=provider,
        email=email,
        access_token=access_token,
        refresh_token=refresh_token,
        scopes=scopes,
    )

    return jsonify({
        "status": "success",
        "connection_id": conn_id,
        "workspace_id": workspace_id,
        "provider": provider,
        "email": email,
        "message": f"Successfully saved and encrypted OAuth credentials for {provider} ({email}).",
    }), 200


@app.route("/api/admin/reset-data", methods=["GET", "POST"])
def admin_reset_data():
    """
    Maintenance route to wipe all contracts, workspaces, members, jobs, and alerts
    so testing can be conducted completely from scratch.
    Pass ?confirm=true or POST {"confirm": true}.
    """
    confirm = request.args.get("confirm", "").lower() in ("true", "1", "yes")
    if not confirm and request.is_json:
        confirm = bool((request.get_json(silent=True) or {}).get("confirm"))

    if not confirm:
        return jsonify({
            "error": "Confirmation required. Pass ?confirm=true to delete all data from contract and workspace tables.",
            "status": "pending_confirmation"
        }), 400

    deleted = reset_database_data(preserve_demo_seed=False)
    session.clear()
    return jsonify({
        "status": "success",
        "message": "All data in contract and workspace tables deleted successfully.",
        "deleted_records": deleted,
    }), 200


@app.route("/api/admin/reset-user", methods=["GET", "POST"])
def admin_reset_user():
    """
    Delete all records (profile, workspaces, contracts, history, OAuth tokens, jobs)
    for a single email address so that account can be tested from scratch.
    Pass ?email=user@domain.com&confirm=true.
    """
    data = request.get_json(silent=True) or request.form.to_dict() or request.args.to_dict()
    email = (data.get("email") or "").strip().lower()
    confirm = str(data.get("confirm", "")).lower() in ("true", "1", "yes")

    if not email or "@" not in email:
        return jsonify({"error": "Valid 'email' parameter is required."}), 400
    if not confirm:
        return jsonify({
            "error": "Confirmation required. Pass ?confirm=true to delete all records for this email.",
            "email": email,
        }), 400

    result = delete_user_account_data(email)
    if session.get("user_email", "").strip().lower() == email:
        session.clear()

    return jsonify({
        "status": "success",
        "message": f"All database records for {email} removed successfully.",
        "details": result,
    }), 200


@app.route("/workspaces/refresh", methods=["GET", "POST"])
@app.route("/api/sample-data/seed", methods=["GET", "POST"])
@app.route("/api/admin/seed-sample-workspaces", methods=["GET", "POST"])
@app.route("/api/admin/seed-apex-contracts", methods=["GET", "POST"])
def refresh_workspace_data():
    """
    Refresh contracts for sample workspaces and current workspace.
    After refresh, returns to the same workspace as before.
    """
    explicit_ws = (request.args.get("workspace_id") or "").strip()
    target_ws = explicit_ws or session.get("active_workspace_id") or "ws_apex_property_management"
    user_email = session.get("user_email") or request.args.get("email")

    sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    is_seed_endpoint = request.path != "/workspaces/refresh" or not explicit_ws
    is_sample_ws = is_seed_endpoint or (target_ws in sample_ws_ids)

    if not is_sample_ws:
        deduplicate_existing_contracts()
        invalidate_workspace_forwarding_cache(target_ws)
        checked_ws = [w for w in (session.get("forwarding_checked_workspaces") or []) if w != target_ws.lower()]
        session["forwarding_checked_workspaces"] = checked_ws
        session.modified = True
        if user_email:
            try:
                auto_setup_critical_contract_calendar_reminders(target_ws, primary_login_email=user_email)
            except Exception as cal_err:
                logger.warning(f"Calendar reminder refresh notice for {target_ws}: {cal_err}")
        active_c, review_c = get_dashboard_contracts(target_ws)
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({
                "status": "success",
                "message": f"Refreshed dashboard records for {target_ws} ({len(active_c)} active, {len(review_c)} needs review).",
                "active_count": len(active_c),
                "review_count": len(review_c),
                "target_workspace_id": target_ws,
            }), 200
        flash("Dashboard contracts refreshed.", "success")
        return redirect(url_for("dashboard", workspace_id=target_ws))

    result = seed_sample_workspaces_and_contracts(user_email=user_email if is_sample_ws else None)
    deduplicate_existing_contracts()

    if request.is_json or request.headers.get("Accept") == "application/json":
        return jsonify({
            "status": "success",
            "message": f"Successfully refreshed {result['total_contracts']} contracts across {result['workspaces_count']} workspaces.",
            "data": result,
            "target_workspace_id": target_ws,
        }), 200

    flash("Contracts refreshed successfully.", "success")
    return redirect(url_for("dashboard", workspace_id=target_ws))


# ---------------------------------------------------------------------------
# Inbound Support & Billing Email Webhook (billing@, support@, hello@, admin@)
# ---------------------------------------------------------------------------
@app.route("/api/webhooks/inbound-support-email", methods=["POST"])
def inbound_support_email_webhook():
    """
    Receives inbound emails addressed to billing@termpatrol.com, support@termpatrol.com,
    hello@termpatrol.com, or admin@termpatrol.com via Cloudflare Email Routing.
    Avoids duplicate rows when our own Contact Us relay (contact@mail.termpatrol.com) delivers,
    and records genuine external inbound emails into `contact_inquiries`.
    """
    content_type = (request.headers.get("Content-Type") or "").lower()
    envelope_from = (request.headers.get("X-Envelope-From") or "").strip().lower()
    envelope_to = (request.headers.get("X-Envelope-To") or "support@termpatrol.com").strip().lower()

    payload = None
    if "message/rfc822" in content_type or "text/plain" in content_type or "application/octet-stream" in content_type:
        raw_mime = request.get_data()
        if raw_mime:
            payload = convert_raw_mime_to_payload(
                raw_mime,
                envelope_from=envelope_from,
                envelope_to=envelope_to,
            )
    else:
        payload = request.get_json(force=True, silent=True)

    if not payload:
        return jsonify({"status": "ignored", "reason": "empty_payload"}), 200

    try:
        parsed = parse_inbound_email(payload)
    except Exception as parse_err:
        logger.warning(f"Inbound support email parse notice: {parse_err}")
        return jsonify({"status": "parse_error", "error": str(parse_err)}), 200

    sender_email = (parsed.get("sender_email") or envelope_from or "").strip().lower()
    if sender_email == "contact@mail.termpatrol.com" or "cf-bounce.mail.termpatrol.com" in envelope_from:
        logger.info(f"Inbound relay delivery confirmed at {envelope_to} from {sender_email}")
        return jsonify({"status": "relay_delivered", "to": envelope_to}), 200

    subject = (parsed.get("subject") or f"Inbound Email to {envelope_to}").strip()
    body_text = (parsed.get("clean_body") or parsed.get("combined_text") or "(No text content)").strip()
    from_header = str(payload.get("From") or sender_email)
    sender_name = from_header.split("<")[0].strip().strip('"') if "<" in from_header else ""

    lead_match = None
    try:
        lead_match = match_and_record_lead_reply(
            sender_email=sender_email,
            subject=subject,
            body_text=body_text,
            routed_to=envelope_to,
        )
    except Exception as lm_err:
        logger.warning(f"Lead reply matching notice: {lm_err}")

    if not is_relevant_customer_inquiry(sender_email, subject, body_text, delivery_status="inbound_received"):
        logger.info(f"Filtered irrelevant system/verification email from {sender_email} ({subject[:80]})")
        return jsonify({
            "status": "ignored_irrelevant",
            "routed_to": envelope_to,
            "lead_match": lead_match,
        }), 200

    inq_id = record_contact_inquiry(
        sender_name=sender_name,
        sender_email=sender_email or "unknown@external",
        topic=subject[:120],
        routed_to_email=envelope_to or "support@termpatrol.com",
        message=body_text[:8000],
        delivery_status="inbound_received",
    )
    return jsonify({
        "status": "recorded",
        "inquiry_id": inq_id,
        "routed_to": envelope_to,
        "lead_match": lead_match,
    }), 200


# ---------------------------------------------------------------------------
# Superuser Admin Universal View (Exclusively for admin@termpatrol.com)
# ---------------------------------------------------------------------------
def _guard_superuser():
    """Return a redirect/403 response unless signed in as `admin@termpatrol.com`."""
    user_email = session.get("user_email")
    if not user_email:
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({"error": "Authentication required (admin@termpatrol.com)"}), 401
        flash("Please sign in as admin@termpatrol.com to access the Admin Universal View.", "info")
        return redirect(url_for("auth_login"))
    if not is_superuser_email(user_email):
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({"error": "Superuser privileges (admin@termpatrol.com) required"}), 403
        flash("Access denied: Superuser administrative privileges (admin@termpatrol.com) are required.", "error")
        return redirect(url_for("dashboard"))
    return None


@app.route("/admin", methods=["GET"])
def admin_universal_view():
    """
    Separate Admin Universal View for `admin@termpatrol.com`:
    Displays and allows editing of all users' workspaces, billing terms, contracts, payments, and inquiries.
    """
    denied = _guard_superuser()
    if denied is not None:
        return denied

    active_tab = (request.args.get("tab") or "users").strip().lower()
    if active_tab == "workspaces":
        active_tab = "users"
    if active_tab not in ("users", "contracts", "payments", "unpaid", "cancelled", "leads", "inquiries", "visitors", "reddit", "x", "tools", "trends"):
        active_tab = "users"

    if active_tab == "leads":
        try:
            sync_resend_delivery_statuses()
        except Exception:
            pass

    snapshot = get_admin_universal_snapshot()
    return render_template(
        "admin.html",
        active_nav="admin",
        active_tab=active_tab,
        snapshot=snapshot,
        all_verticals=VERTICAL_CONFIGS,
    )


@app.route("/admin/users/update-billing", methods=["POST"])
def admin_update_user_billing_action():
    """Superuser action: update any user's plan, custom monthly rate, billing status, next billing date, or notes."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    target_email = (request.form.get("email") or "").strip().lower()
    ok = admin_update_user_billing(target_email, request.form.to_dict())
    if ok:
        flash(f"Updated billing terms for user '{target_email}'.", "success")
    else:
        flash(f"Could not update billing terms for '{target_email}'.", "error")
    return redirect(url_for("admin_universal_view", tab="users"))


@app.route("/api/admin/stripe/setup-intent", methods=["POST"])
def api_admin_stripe_setup_intent():
    """Superuser API: create a Stripe SetupIntent to validate full credit card details via Stripe Elements."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    data = request.get_json(silent=True) or {}
    target_email = (data.get("email") or "").strip().lower()
    full_name = (data.get("full_name") or "").strip()
    res = create_card_setup_intent(target_email, full_name=full_name)
    return jsonify(res), (200 if res.get("ok") else 400)


@app.route("/admin/workspaces/<workspace_id>/update-billing", methods=["POST"])
def admin_update_workspace_billing_action(workspace_id: str):
    """Superuser action: update any workspace's plan, custom monthly rate, billing status, next billing date, or notes."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    ok = admin_update_workspace_billing(workspace_id.strip(), request.form.to_dict())
    if ok:
        flash(f"Updated workspace & billing terms for '{workspace_id}'.", "success")
    else:
        flash(f"Could not update billing terms for '{workspace_id}'.", "error")
    return redirect(url_for("admin_universal_view", tab="workspaces"))


@app.route("/admin/contracts/<int:contract_id>/update", methods=["POST"])
def admin_update_contract_action(contract_id: int):
    """Superuser action: update any contract field, dates, spend, or status across any user workspace."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    ok = admin_update_any_contract(
        contract_id=contract_id,
        updates=request.form.to_dict(),
        admin_email=session.get("user_email") or SUPERUSER_ADMIN_EMAIL,
    )
    if ok:
        flash(f"Updated Contract #{contract_id}.", "success")
    else:
        flash(f"Could not update Contract #{contract_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="contracts"))


@app.route("/admin/contracts/create", methods=["POST"])
def admin_create_contract_action():
    """Superuser action: manually create a contract inside any user's workspace."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    ws_id = (request.form.get("workspace_id") or "").strip()
    new_id = admin_create_contract_for_workspace(
        workspace_id=ws_id,
        data=request.form.to_dict(),
        admin_email=session.get("user_email") or SUPERUSER_ADMIN_EMAIL,
    )
    if new_id:
        flash(f"Created Contract #{new_id} in workspace '{ws_id}'.", "success")
    else:
        flash("Could not create contract. Please check workspace and vendor name.", "error")
    return redirect(url_for("admin_universal_view", tab="contracts"))


@app.route("/admin/contracts/<int:contract_id>/delete", methods=["POST"])
def admin_delete_contract_action(contract_id: int):
    """Superuser action: permanently delete a contract row."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    if admin_delete_contract(contract_id):
        flash(f"Deleted Contract #{contract_id}.", "info")
    else:
        flash(f"Could not delete Contract #{contract_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="contracts"))


@app.route("/admin/payments/save", methods=["POST"])
def admin_save_payment_action():
    """Superuser action: record a new payment or update an existing payment entry."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    form_data = request.form.to_dict()
    saved_id = admin_save_payment(form_data)
    if saved_id:
        target_email = (form_data.get("user_email") or "").strip().lower()
        amt_str = form_data.get("amount_usd") or "49.00"
        try:
            amt_disp = f"${float(amt_str):.2f}"
        except Exception:
            amt_disp = f"${amt_str}"
        plan_note = ""
        if str(form_data.get("payment_status") or "paid").lower() == "paid" and str(form_data.get("plan_tier") or "pro").lower() == "pro":
            plan_note = f" User plan set to Pro at {amt_disp}/mo."
        stripe_note = ""
        if form_data.get("_stripe_charged"):
            stripe_note = " Charged card via Stripe."
        elif form_data.get("_stripe_no_card"):
            stripe_note = " (Recorded locally — no Stripe card on file yet; add card in Edit Billing to charge via Stripe.)"
        flash(
            f"Saved payment entry (#{saved_id}) for {target_email}.{plan_note}{stripe_note}",
            "success",
        )
    else:
        err_msg = form_data.get("_stripe_error") or "Please select a valid user email."
        flash(f"Could not process payment: {err_msg}", "error")
    return redirect(url_for("admin_universal_view", tab="payments"))


@app.route("/admin/payments/<int:payment_id>/delete", methods=["POST"])
def admin_delete_payment_action(payment_id: int):
    """Superuser action: delete a billing payment ledger record."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    if admin_delete_payment(payment_id):
        flash(f"Removed payment entry #{payment_id}.", "info")
    else:
        flash(f"Could not remove payment entry #{payment_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="payments"))


@app.route("/admin/inquiries/<int:inquiry_id>/status", methods=["POST"])
def admin_update_inquiry_status_action(inquiry_id: int):
    """Superuser action: mark a Contact/Support inquiry resolved or reopen it."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    new_status = (request.form.get("status") or "resolved").strip().lower()
    if update_contact_inquiry_status(inquiry_id, new_status):
        flash(f"Marked inquiry #{inquiry_id} as {new_status}.", "success")
    else:
        flash(f"Could not update inquiry #{inquiry_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="inquiries"))


@app.route("/admin/inquiries/<int:inquiry_id>/delete", methods=["POST"])
def admin_delete_inquiry_action(inquiry_id: int):
    """Superuser action: delete an inquiry from the Support & Billing Inbox."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    if delete_contact_inquiry(inquiry_id):
        flash(f"Deleted inquiry #{inquiry_id}.", "info")
    else:
        flash(f"Could not delete inquiry #{inquiry_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="inquiries"))


@app.route("/admin/billing/run-renewals", methods=["POST"])
def admin_run_due_renewals_action():
    """Superuser action: immediately run billing-date charges for all due Pro users."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    res = process_due_pro_renewals(dry_run=False)
    charged = res.get("charged", 0)
    failed = res.get("failed", 0)
    checked = res.get("checked", 0)
    flash(
        f"Processed due Pro renewals: {checked} due user(s) checked, {charged} charged successfully, {failed} failed.",
        "warning" if failed > 0 else "success",
    )
    return redirect(url_for("admin_universal_view", tab="unpaid" if failed > 0 else "payments"))


@app.route("/admin/billing/retry-charge", methods=["POST"])
def admin_retry_failed_charge_action():
    """Superuser action: retry charging a past-due Pro user's card on file."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    target_email = (request.form.get("email") or "").strip().lower()
    if not target_email:
        flash("Missing user email for retry.", "error")
        return redirect(url_for("admin_universal_view", tab="unpaid"))

    res = process_due_pro_renewals(dry_run=False, target_email=target_email)
    if res.get("charged", 0) > 0:
        flash(f"Successfully charged {target_email} and restored Active Pro status.", "success")
    else:
        err_detail = ""
        if res.get("details"):
            err_detail = res["details"][0].get("error") or res["details"][0].get("status") or ""
        flash(f"Retry charge failed for {target_email}: {err_detail or 'Card could not be charged.'}", "error")
    return redirect(url_for("admin_universal_view", tab="unpaid"))


@app.route("/admin/leads/generate", methods=["POST"])
def admin_generate_vertical_leads_action():
    """Superuser action: run AI Lead Agent for a vertical and persist key business contacts."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    data = request.get_json(silent=True) or request.form.to_dict()
    vertical_id = (data.get("vertical_id") or "general_b2b").strip()
    region_hint = (data.get("region_hint") or "").strip()
    try:
        req_count = max(1, min(30, int(data.get("count") or 20)))
    except Exception:
        req_count = 20
    wants_json = request.is_json or "application/json" in (request.headers.get("Accept") or "")

    existing_names = get_existing_lead_names(vertical_id)
    from leads_service import generate_leads_for_vertical
    gen_res = generate_leads_for_vertical(
        vertical_id=vertical_id,
        region_hint=region_hint,
        count=req_count,
        exclude_names=existing_names,
    )
    if not gen_res.get("ok"):
        err = gen_res.get("error") or "Lead generation failed."
        if wants_json:
            return jsonify({"ok": False, "error": err}), 400
        flash(f"Lead generation failed: {err}", "error")
        return redirect(url_for("admin_universal_view", tab="leads"))

    leads = gen_res.get("leads") or []
    saved_cnt = save_vertical_leads(vertical_id, leads, region_hint=region_hint)
    if wants_json:
        return jsonify({"ok": True, "saved_count": saved_cnt, "vertical_id": vertical_id}), 200
    flash(f"Generated and saved {saved_cnt} AI leads for {VERTICAL_CONFIGS.get(vertical_id, {}).get('display_name', vertical_id)}.", "success")
    return redirect(url_for("admin_universal_view", tab="leads"))


@app.route("/admin/leads/<int:lead_id>/delete", methods=["POST"])
def admin_delete_vertical_lead_action(lead_id: int):
    """Superuser action: delete a saved lead from the Leads tab."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    if delete_vertical_lead(lead_id):
        flash(f"Removed lead #{lead_id}.", "info")
    else:
        flash(f"Could not remove lead #{lead_id}.", "error")
    return redirect(url_for("admin_universal_view", tab="leads"))


@app.route("/admin/leads/clear-vertical", methods=["POST"])
def admin_clear_vertical_leads_action():
    """Superuser action: clear all saved leads for a vertical so admin can do a fresh pull."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    vertical_id = (request.form.get("vertical_id") or "").strip()
    removed = clear_vertical_leads(vertical_id)
    v_label = VERTICAL_CONFIGS.get(vertical_id, {}).get("display_name", vertical_id)
    flash(f"Cleared {removed} lead(s) from {v_label}.", "info")
    return redirect(url_for("admin_universal_view", tab="leads"))


@app.route("/admin/leads/prune-websites", methods=["POST"])
def admin_prune_broken_leads_action():
    """Superuser action: verify all saved lead websites are online and remove broken ones."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    res = prune_broken_lead_websites()
    flash(
        f"Website check complete: {res.get('checked', 0)} checked, {res.get('kept', 0)} online, {res.get('removed', 0)} broken removed.",
        "info" if res.get("removed", 0) > 0 else "success",
    )
    return redirect(url_for("admin_universal_view", tab="leads"))


@app.route("/admin/leads/sync-resend", methods=["POST"])
def admin_sync_resend_action():
    """Superuser action: manually sync bounced/delivered/opened statuses from Resend API."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    res = sync_resend_delivery_statuses()
    flash(
        f"Synced Resend statuses: {res.get('synced', 0)} lead(s) updated ({res.get('bounced', 0)} bounced, {res.get('opened', 0)} opened, {res.get('delivered', 0)} delivered).",
        "info",
    )
    return redirect(url_for("admin_universal_view", tab="leads"))


@app.route("/admin/leads/prepare-outreach-draft", methods=["POST"])
def admin_prepare_outreach_draft_action():
    """Superuser action: run Agent 1 (Drafting) + Agent 2 (Office-Manager Reviewer) and return reviewed draft."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    data = request.get_json(silent=True) or {}
    lead_ids = data.get("lead_ids") or []
    leads = get_leads_by_ids(lead_ids) if lead_ids else []
    vertical_id = (data.get("vertical_id") or "").strip()
    if not vertical_id and leads:
        vertical_id = (leads[0].get("vertical_id") or "general_b2b").strip()
    if not vertical_id:
        vertical_id = "general_b2b"

    from leads_service import draft_and_review_outreach_email
    res = draft_and_review_outreach_email(vertical_id=vertical_id, sample_leads=leads)
    return jsonify(res), (200 if res.get("ok") else 400)


@app.route("/api/leads/open/<int:lead_id>.gif", methods=["GET"])
def api_lead_open_pixel(lead_id: int):
    """1x1 transparent GIF tracking pixel for outreach email opens."""
    try:
        record_lead_email_open(lead_id=lead_id)
    except Exception:
        pass
    gif_1x1 = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
    resp = make_response(gif_1x1)
    resp.headers["Content-Type"] = "image/gif"
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp


@app.route("/api/webhooks/resend", methods=["POST"])
def api_resend_webhook():
    """Handle Resend delivery & open webhook events (email.opened, email.delivered, email.bounced)."""
    payload = request.get_json(force=True, silent=True) or {}
    etype = (payload.get("type") or "").strip().lower()
    data = payload.get("data") or {}
    msg_id = (data.get("email_id") or data.get("id") or "").strip()
    if msg_id and etype:
        update_lead_delivery_event(msg_id, etype)
    return jsonify({"received": True, "type": etype}), 200


@app.route("/admin/leads/send-outreach", methods=["POST"])
def admin_send_lead_outreach_action():
    """Superuser action: send personalized approved outreach emails from hello@termpatrol.com to selected leads."""
    denied = _guard_superuser()
    if denied is not None:
        return denied

    data = request.get_json(silent=True) or {}
    lead_ids = data.get("lead_ids") or []
    subj_tpl = (data.get("subject") or "").strip()
    body_tpl = (data.get("body") or "").strip()
    if not lead_ids:
        return jsonify({"ok": False, "error": "Please select at least one lead."}), 400
    if not subj_tpl or not body_tpl:
        return jsonify({"ok": False, "error": "Subject and email body are required."}), 400

    leads = get_leads_by_ids(lead_ids)
    sent_count = 0
    failed_count = 0
    errors: list = []

    for ld in leads:
        raw_em = str(ld.get("email_addresses") or "").strip()
        target_em = ""
        for part in raw_em.split(","):
            cand = part.strip()
            if "@" in cand:
                target_em = cand
                break
        if not target_em:
            failed_count += 1
            errors.append(f"{ld.get('business_name')}: No email address")
            continue

        bname = ld.get("business_name") or "your team"
        raw_dm = (ld.get("key_decision_maker") or "Team").strip()
        if any(t in raw_dm.lower() for t in ("chief", "officer", "coo", "ceo", "cfo", "president", "vp", "vice president")):
            dm = "Office Manager"
        else:
            dm = raw_dm
        why = ld.get("why_termpatrol_fits") or "Track vendor renewal deadlines and avoid unwanted auto-renewals."
        v_name = VERTICAL_CONFIGS.get(ld.get("vertical_id") or "general_b2b", {}).get("display_name", "your industry")

        pers_subj = (
            subj_tpl.replace("{business_name}", bname)
            .replace("{decision_maker}", dm)
            .replace("{vertical_name}", v_name)
        )
        pers_body = (
            body_tpl.replace("{business_name}", bname)
            .replace("{decision_maker}", dm)
            .replace("{why_termpatrol_fits}", why)
            .replace("{vertical_name}", v_name)
        )

        ok, detail = _dispatch_outreach_email(
            target_em,
            pers_subj,
            pers_body,
            tracking_lead_id=int(ld["id"]),
        )
        if ok:
            mark_lead_outreach_sent(int(ld["id"]), target_em, pers_subj, message_id=detail)
            sent_count += 1
        else:
            failed_count += 1
            errors.append(f"{bname} ({target_em}): {detail}")

    return jsonify({
        "ok": sent_count > 0 or failed_count == 0,
        "sent_count": sent_count,
        "failed_count": failed_count,
        "errors": errors[:5],
    }), 200


@app.route("/admin/reddit/scan", methods=["POST"])
def admin_reddit_scan():
    """On-demand scan of B2B subreddits with Gemini scoring, MySQL deduplication, and draft replies."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    try:
        res = scan_reddit_communities()
        if res.get("warning"):
            flash(res["warning"], "warning")
        else:
            flash(
                f"Reddit scan complete: fetched {res.get('posts_fetched', 0)} posts across {res.get('subreddits_scanned', 0)} subreddits, "
                f"skipped {res.get('duplicates_skipped', 0)} duplicates, saved {res.get('leads_saved', 0)} new high-signal leads.",
                "success",
            )
    except Exception as exc:
        logger.warning(f"Manual Reddit scan error: {exc}")
        flash(f"Reddit scan encountered an error: {exc}", "error")
    return redirect(url_for("admin_universal_view", tab="reddit"))


@app.route("/admin/reddit/send-digest", methods=["POST"])
def admin_reddit_send_digest():
    """Send the Human-in-the-Loop (HITL) Reddit email digest immediately to admin."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    res = send_daily_reddit_digest()
    if res.get("sent"):
        flash(f"Sent Reddit HITL digest with {res.get('count', 0)} lead(s) to {res.get('to')}.", "success")
    elif res.get("ok"):
        flash(res.get("message") or "No new undigested Reddit leads to email.", "info")
    else:
        flash(f"Could not send Reddit digest: {res.get('message')}", "error")
    return redirect(url_for("admin_universal_view", tab="reddit"))


@app.route("/admin/reddit/<int:lead_id>/update", methods=["POST"])
def admin_reddit_update(lead_id: int):
    """Update status ('new', 'replied', 'dismissed') and/or edited draft reply for a Reddit lead."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    new_status = (request.form.get("status") or "").strip().lower()
    new_draft = request.form.get("draft_reply")
    if new_draft is not None:
        update_reddit_lead_draft(lead_id, new_draft)
    if new_status in ("new", "replied", "dismissed"):
        update_reddit_lead_status(lead_id, new_status)
        flash(f"Reddit lead marked as {new_status}.", "success")
    else:
        flash("Saved edited Reddit draft reply.", "success")
    return redirect(url_for("admin_universal_view", tab="reddit"))


@app.route("/admin/reddit/<int:lead_id>/regenerate", methods=["POST"])
def admin_reddit_regenerate(lead_id: int):
    """Regenerate a tailored peer-tone HITL draft reply for a single saved Reddit lead."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    leads = list_reddit_leads(limit=300)
    target = next((x for x in leads if int(x.get("id") or 0) == int(lead_id)), None)
    if not target:
        flash("Reddit lead not found.", "error")
        return redirect(url_for("admin_universal_view", tab="reddit"))
    new_reply = regenerate_reddit_reply_for_lead(target)
    if new_reply:
        update_reddit_lead_draft(lead_id, new_reply)
        flash("Regenerated customized peer-tone reply.", "success")
    else:
        flash("Could not regenerate reply right now.", "warning")
    return redirect(url_for("admin_universal_view", tab="reddit"))


@app.route("/admin/reddit/<int:lead_id>/delete", methods=["POST"])
def admin_reddit_delete(lead_id: int):
    """Delete a Reddit lead from MySQL."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    delete_reddit_lead(lead_id)
    flash("Removed Reddit lead.", "info")
    return redirect(url_for("admin_universal_view", tab="reddit"))


@app.route("/admin/x/scan", methods=["POST"])
def admin_x_scan():
    """On-demand scan of public X (Twitter) posts via Serper.dev with Gemini/fallback scoring & HITL replies."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    try:
        res = scan_x_communities()
        if res.get("warning"):
            flash(res["warning"], "warning")
        else:
            flash(
                f"X scan complete: fetched {res.get('posts_fetched', 0)} posts across {res.get('queries_run', 0)} searches, "
                f"skipped {res.get('duplicates_skipped', 0)} duplicates, saved {res.get('leads_saved', 0)} new high-signal leads.",
                "success",
            )
    except Exception as exc:
        logger.warning(f"Manual X scan error: {exc}")
        flash(f"X scan encountered an error: {exc}", "error")
    return redirect(url_for("admin_universal_view", tab="x"))


@app.route("/admin/x/send-digest", methods=["POST"])
def admin_x_send_digest():
    """Send the Human-in-the-Loop (HITL) X email digest immediately to admin."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    res = send_daily_x_digest()
    if res.get("sent"):
        flash(f"Sent X HITL digest with {res.get('count', 0)} lead(s) to {res.get('to')}.", "success")
    elif res.get("ok"):
        flash(res.get("message") or "No new undigested X leads to email.", "info")
    else:
        flash(f"Could not send X digest: {res.get('message')}", "error")
    return redirect(url_for("admin_universal_view", tab="x"))


@app.route("/admin/x/<int:lead_id>/update", methods=["POST"])
def admin_x_update(lead_id: int):
    """Update status ('new', 'replied', 'dismissed') and/or edited draft reply for an X lead."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    new_status = (request.form.get("status") or "").strip().lower()
    new_draft = request.form.get("draft_reply")
    if new_draft is not None:
        update_x_lead_draft(lead_id, new_draft)
    if new_status in ("new", "replied", "dismissed"):
        update_x_lead_status(lead_id, new_status)
        flash(f"X lead marked as {new_status}.", "success")
    else:
        flash("Saved edited X draft reply.", "success")
    return redirect(url_for("admin_universal_view", tab="x"))


@app.route("/admin/x/<int:lead_id>/regenerate", methods=["POST"])
def admin_x_regenerate(lead_id: int):
    """Regenerate a tailored <240-char peer-tone reply for a single saved X lead."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    leads = list_x_leads(limit=300)
    target = next((x for x in leads if int(x.get("id") or 0) == int(lead_id)), None)
    if not target:
        flash("X lead not found.", "error")
        return redirect(url_for("admin_universal_view", tab="x"))
    new_reply = regenerate_x_reply_for_lead(target)
    if new_reply:
        update_x_lead_draft(lead_id, new_reply)
        flash("Regenerated customized X peer-tone reply.", "success")
    else:
        flash("Could not regenerate X reply right now.", "warning")
    return redirect(url_for("admin_universal_view", tab="x"))


@app.route("/admin/x/<int:lead_id>/delete", methods=["POST"])
def admin_x_delete(lead_id: int):
    """Delete an X lead from MySQL."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    delete_x_lead(lead_id)
    flash("Removed X lead.", "info")
    return redirect(url_for("admin_universal_view", tab="x"))


@app.route("/admin/trends/sync", methods=["POST"])
def admin_trends_sync():
    """Run 3-Gate deduplicated trend extraction from high-signal (score >= 70) Reddit & X leads."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    from vendor_trends_service import sync_vendor_trends_from_social
    res = sync_vendor_trends_from_social(min_score=70, max_posts=25)
    flash(res.get("message") or "Vendor trend sync completed.", "success" if res.get("ok") else "warning")
    return redirect(url_for("admin_universal_view", tab="trends"))


@app.route("/admin/trends/<int:trend_id>/update", methods=["POST"])
def admin_trends_update(trend_id: int):
    """Edit title/summary or publish/unpublish a Vendor Renewal Watch trend."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    from db import update_vendor_issue_trend
    title = request.form.get("issue_title")
    summary = request.form.get("issue_summary")
    status = request.form.get("status")
    update_vendor_issue_trend(trend_id, issue_title=title, issue_summary=summary, status=status)
    if status == "published":
        flash("Published trend live to /vendor-watch and matching cancel guide.", "success")
    elif status == "draft":
        flash("Moved trend back to draft (hidden from public pages).", "info")
    else:
        flash("Saved edits to vendor trend.", "success")
    return redirect(url_for("admin_universal_view", tab="trends"))


@app.route("/admin/trends/<int:trend_id>/delete", methods=["POST"])
def admin_trends_delete(trend_id: int):
    """Delete a Vendor Renewal Watch trend."""
    denied = _guard_superuser()
    if denied is not None:
        return denied
    from db import delete_vendor_issue_trend
    delete_vendor_issue_trend(trend_id)
    flash("Deleted vendor trend.", "info")
    return redirect(url_for("admin_universal_view", tab="trends"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
