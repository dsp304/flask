"""
TermPatrol - Calendar Reminder Service (calendar_service.py)
Automated calendar reminder creation, Google / Microsoft Calendar syncing,
and RFC 5545 iCalendar (.ics) generation for contracts in critical stages.

Scheduling Rules:
- Reminders are scheduled for the NEXT BUSINESS DAY (Mon–Fri) at 9:00 AM local time.
- NO reminder is set up if:
  1. The cancellation deadline has already passed (deadline < today), OR
  2. Today is the cancellation deadline (deadline == today), OR
  3. The next business day is on or after the cancellation deadline (deadline <= next_business_day).
"""

import os
import json
import logging
import urllib.parse
import urllib.request
import urllib.error
from datetime import date, datetime, timedelta
from typing import Optional, Dict, Any, List, Tuple
from zoneinfo import ZoneInfo

logger = logging.getLogger("termpatrol.calendar")

IANA_TO_WINDOWS_TZ = {
    "America/New_York": "Eastern Standard Time",
    "US/Eastern": "Eastern Standard Time",
    "America/Detroit": "Eastern Standard Time",
    "America/Indiana/Indianapolis": "US Eastern Standard Time",
    "America/Chicago": "Central Standard Time",
    "US/Central": "Central Standard Time",
    "America/Denver": "Mountain Standard Time",
    "US/Mountain": "Mountain Standard Time",
    "America/Phoenix": "US Mountain Standard Time",
    "America/Los_Angeles": "Pacific Standard Time",
    "US/Pacific": "Pacific Standard Time",
    "America/Anchorage": "Alaskan Standard Time",
    "Pacific/Honolulu": "Hawaiian Standard Time",
    "America/Toronto": "Eastern Standard Time",
    "America/Vancouver": "Pacific Standard Time",
    "Europe/London": "GMT Standard Time",
    "Europe/Paris": "Romance Standard Time",
    "Europe/Berlin": "W. Europe Standard Time",
    "Asia/Kolkata": "India Standard Time",
    "Asia/Calcutta": "India Standard Time",
    "Asia/Tokyo": "Tokyo Standard Time",
    "Australia/Sydney": "AUS Eastern Standard Time",
    "UTC": "UTC",
}


def resolve_user_timezone(explicit_tz: Optional[str] = None) -> str:
    """Resolve active IANA timezone from explicit arg, Flask request cookie, or APP_TIMEZONE."""
    candidates = []
    if explicit_tz:
        candidates.append(explicit_tz)
    try:
        from flask import has_request_context, request
        if has_request_context():
            cookie_tz = urllib.parse.unquote(request.cookies.get("tz", "")).strip()
            if cookie_tz:
                candidates.append(cookie_tz)
    except Exception:
        pass
    candidates.append(os.environ.get("APP_TIMEZONE", "America/New_York"))

    for tz_str in candidates:
        if tz_str:
            try:
                ZoneInfo(tz_str)
                return tz_str
            except Exception:
                continue
    return "America/New_York"


def get_local_now(tz_name: Optional[str] = None) -> datetime:
    """Return current naive local datetime in the resolved user timezone."""
    iana = resolve_user_timezone(tz_name)
    try:
        return datetime.now(ZoneInfo(iana)).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def get_next_business_day(ref_date: Optional[date] = None) -> date:
    """
    Compute the next Monday–Friday business day strictly after ref_date.
    - Mon..Thu -> +1 day (Tue..Fri)
    - Fri      -> +3 days (Mon)
    - Sat      -> +2 days (Mon)
    - Sun      -> +1 day (Mon)
    """
    base = ref_date or get_local_now().date()
    candidate = base + timedelta(days=1)
    while candidate.weekday() >= 5:  # 5 = Saturday, 6 = Sunday
        candidate += timedelta(days=1)
    return candidate


def parse_deadline_date(deadline: Any) -> Optional[date]:
    """Safely parse a contract deadline value into a datetime.date."""
    if not deadline:
        return None
    if isinstance(deadline, datetime):
        return deadline.date()
    if isinstance(deadline, date):
        return deadline
    if isinstance(deadline, str) and len(deadline) >= 10:
        try:
            return datetime.strptime(deadline[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def evaluate_reminder_eligibility(
    contract: Dict[str, Any],
    ref_date: Optional[date] = None,
) -> Tuple[bool, Optional[date], Optional[date], str]:
    """
    Determine whether a contract should have a calendar reminder scheduled,
    and return (is_eligible, scheduled_reminder_date, deadline_date, reason).

    Strict Rules:
    1. Must have a valid calculated_cancellation_deadline.
    2. If deadline < today (already passed) -> NOT eligible.
    3. If deadline == today -> NOT eligible.
    4. If deadline <= next_business_day (next business day is or passes the deadline) -> NOT eligible.
    5. Must be in critical stage (days_left <= 45 or urgency == 'critical').
    """
    if not contract:
        return False, None, None, "Contract missing"

    if str(contract.get("status") or "").lower() == "cancelled":
        return False, None, None, "Contract is cancelled"

    deadline_date = parse_deadline_date(contract.get("calculated_cancellation_deadline"))
    if not deadline_date:
        return False, None, None, "No cancellation deadline found"

    today = ref_date or get_local_now().date()
    next_bday = get_next_business_day(today)

    if deadline_date < today:
        return False, None, deadline_date, "Cancellation deadline has already passed"
    if deadline_date == today:
        return False, None, deadline_date, "Today is the cancellation deadline"
    if deadline_date <= next_bday:
        return False, None, deadline_date, "Next business day is the cancellation deadline"

    days_left = (deadline_date - today).days
    urgency = str(contract.get("urgency") or "").lower()
    if days_left > 45 and urgency != "critical":
        return False, None, deadline_date, "Contract is not yet in the critical stage"

    return True, next_bday, deadline_date, "Eligible"


def is_contract_in_critical_stage(contract: Dict[str, Any]) -> bool:
    """
    Backward-compatible helper checking whether contract is eligible for critical stage reminder.
    """
    eligible, _, _, _ = evaluate_reminder_eligibility(contract)
    return eligible


def generate_calendar_ics(contract: Dict[str, Any], target_email: str) -> str:
    """
    Generate a standard RFC 5545 iCalendar (.ics) event scheduled for 9:00 AM – 9:30 AM
    on the contract's scheduled reminder date (next business day).
    """
    vendor_name = contract.get("vendor_name") or "Contract Vendor"
    contract_title = contract.get("contract_title") or "Service Agreement"
    contract_id = contract.get("id") or "0"

    deadline_dt = parse_deadline_date(contract.get("calculated_cancellation_deadline"))
    readable_deadline = deadline_dt.strftime("%B %d, %Y") if deadline_dt else "Not specified"

    rem_dt = parse_deadline_date(contract.get("calendar_reminder_date")) or get_next_business_day()
    rem_ymd = rem_dt.strftime("%Y%m%d")

    notice_days = contract.get("notice_period_days") or 30
    spend = contract.get("annual_spend_estimate")
    spend_str = f"${float(spend):,.2f}" if spend else "Not specified"
    how_change = contract.get("how_to_change_summary") or "Refer to service agreement for cancellation instructions."
    flags = contract.get("key_risk_flags") or []
    if isinstance(flags, list):
        flags_text = ", ".join(flags) if flags else "None recorded"
    else:
        flags_text = str(flags)

    now_utc = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    clean_target_email = (target_email or "support@termpatrol.com").strip().lower()

    description_lines = [
        f"CRITICAL CONTRACT CANCELLATION REMINDER",
        f"Vendor: {vendor_name}",
        f"Agreement: {contract_title}",
        f"Cancellation Cutoff Deadline: {readable_deadline}",
        f"Required Notice Period: {notice_days} days prior to renewal",
        f"Annual Spend: {spend_str}",
        f"Key Risk Flags: {flags_text}",
        f"",
        f"HOW TO CANCEL OR MAKE CHANGES:",
        f"{how_change}",
        f"",
        f"Primary Contact / Recipient: {clean_target_email}",
        f"Automated notification by TermPatrol (termpatrol.com)",
    ]
    description = "\\n".join(description_lines).replace("\r", "")

    ics_content = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//TermPatrol//Calendar Reminder Service//EN
CALSCALE:GREGORIAN
METHOD:REQUEST
BEGIN:VEVENT
UID:termpatrol-reminder-{contract_id}-{rem_ymd}@termpatrol.com
DTSTAMP:{now_utc}
DTSTART:{rem_ymd}T090000
DTEND:{rem_ymd}T093000
SUMMARY:🚨 Contract Cancellation Reminder: {vendor_name} (Cutoff: {readable_deadline})
DESCRIPTION:{description}
ORGANIZER;CN=TermPatrol:mailto:support@termpatrol.com
ATTENDEE;ROLE=REQ-PARTICIPANT;PARTSTAT=ACCEPTED;CN={clean_target_email}:mailto:{clean_target_email}
STATUS:CONFIRMED
TRANSP:OPAQUE
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:Contract cancellation action required for {vendor_name} (Cutoff: {readable_deadline})
TRIGGER:-PT15M
END:VALARM
END:VEVENT
END:VCALENDAR"""
    return ics_content


def generate_web_calendar_links(contract: Dict[str, Any], target_email: str) -> Dict[str, str]:
    """
    Generate direct one-click URLs to add this 9:00 AM next-business-day reminder event
    into Google Calendar and Microsoft 365 / Outlook Web.
    """
    vendor_name = contract.get("vendor_name") or "Contract Vendor"
    contract_title = contract.get("contract_title") or "Agreement"
    contract_id = contract.get("id") or 0

    deadline_dt = parse_deadline_date(contract.get("calculated_cancellation_deadline"))
    cutoff_display = deadline_dt.strftime("%Y-%m-%d") if deadline_dt else "Upcoming"
    title = f"🚨 Cancellation Reminder: {vendor_name} (Cutoff: {cutoff_display})"

    rem_dt = parse_deadline_date(contract.get("calendar_reminder_date")) or get_next_business_day()
    rem_ymd = rem_dt.strftime("%Y%m%d")
    rem_dash = rem_dt.strftime("%Y-%m-%d")

    notice = contract.get("notice_period_days") or 30
    spend = contract.get("annual_spend_estimate")
    spend_text = f"${float(spend):,.2f}" if spend else "N/A"
    how_change = contract.get("how_to_change_summary") or "Submit formal notice in writing."

    details = (
        f"CRITICAL CONTRACT CANCELLATION REMINDER\n"
        f"Vendor: {vendor_name}\n"
        f"Agreement: {contract_title}\n"
        f"Cancellation Cutoff Deadline: {cutoff_display}\n"
        f"Notice Required: {notice} days\n"
        f"Annual Spend: {spend_text}\n\n"
        f"HOW TO CANCEL OR AMEND:\n{how_change}\n\n"
        f"Primary User Email: {target_email}\n"
        f"Monitored by TermPatrol (termpatrol.com)"
    )

    google_url = (
        f"https://calendar.google.com/calendar/render?action=TEMPLATE&"
        f"text={urllib.parse.quote(title)}&"
        f"dates={rem_ymd}T090000/{rem_ymd}T093000&"
        f"details={urllib.parse.quote(details)}&"
        f"add={urllib.parse.quote(target_email or '')}"
    )

    outlook_url = (
        f"https://outlook.live.com/calendar/0/deeplink/compose?"
        f"subject={urllib.parse.quote(title)}&"
        f"body={urllib.parse.quote(details)}&"
        f"startdt={rem_dash}T09:00:00&enddt={rem_dash}T09:30:00"
    )

    return {
        "google": google_url,
        "outlook": outlook_url,
        "ics": f"/contracts/{contract_id}/calendar.ics",
    }


def setup_calendar_reminder_for_contract(
    contract_id: int,
    target_email: str,
    workspace_id: Optional[str] = None,
    user_timezone: Optional[str] = None,
    allow_manual_reschedule: bool = False,
) -> Dict[str, Any]:
    """
    Setup a calendar reminder for a critical contract on the NEXT BUSINESS DAY at 9:00 AM:
    1. Enforces strict eligibility: skips if deadline <= next_business_day (passed, today, or next business day).
    2. Syncs 9:00 AM – 9:30 AM event with live Google / Microsoft Calendar API when OAuth is connected.
    3. Persists reminder setup timestamp, target email, scheduled reminder date (next business day), and status.
    """
    from db import (
        get_contract,
        update_contract_calendar_reminder,
        clear_contract_calendar_reminder,
        get_oauth_connection,
    )

    contract = get_contract(contract_id)
    if not contract:
        logger.warning(f"Contract #{contract_id} not found for calendar reminder setup.")
        return {"success": False, "error": "Contract not found"}

    iana_tz = resolve_user_timezone(user_timezone)
    local_now = get_local_now(iana_tz)
    eligible, reminder_date, deadline_date, reason = evaluate_reminder_eligibility(
        contract, ref_date=local_now.date()
    )

    if not eligible or not reminder_date or not deadline_date:
        if allow_manual_reschedule and str(contract.get("status") or "").lower() != "cancelled":
            reminder_date = get_next_business_day(local_now.date())
            deadline_date = deadline_date or reminder_date
        else:
            if contract.get("calendar_reminder_set"):
                clear_contract_calendar_reminder(contract_id)
            logger.info(f"Skipping calendar reminder for Contract #{contract_id}: {reason}")
            return {"success": False, "skipped": True, "error": reason}

    clean_email = (target_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        clean_email = contract.get("sender_email") or "support@termpatrol.com"

    ws_id = workspace_id or contract.get("workspace_id")
    api_sync_status = "simulated"

    rem_date_str = reminder_date.strftime("%Y-%m-%d")
    deadline_str = deadline_date.strftime("%Y-%m-%d")
    vendor_name = contract.get("vendor_name") or "Vendor"
    contract_title = contract.get("contract_title") or "Agreement"
    how_change = contract.get("how_to_change_summary") or "Submit written notice prior to the cancellation cutoff."

    event_summary = f"🚨 Contract Cancellation Reminder: {vendor_name} (Cutoff: {deadline_str})"
    event_description = (
        f"CRITICAL CONTRACT CANCELLATION REMINDER\n"
        f"Vendor: {vendor_name}\n"
        f"Agreement: {contract_title}\n"
        f"Final Cancellation Cutoff Date: {deadline_str}\n\n"
        f"HOW TO CANCEL OR AMEND:\n{how_change}\n\n"
        f"Scheduled automatically by TermPatrol (termpatrol.com)"
    )

    # Attempt Live API Sync if workspace has active Google or Microsoft OAuth connection
    if ws_id:
        try:
            google_conn = get_oauth_connection(ws_id, "google")
            if google_conn and google_conn.get("access_token"):
                access_token = google_conn["access_token"]
                logger.info(
                    f"Creating live Google Calendar event for contract #{contract_id} on {rem_date_str} at 09:00 ({iana_tz})..."
                )
                event_payload = {
                    "summary": event_summary,
                    "description": event_description,
                    "start": {
                        "dateTime": f"{rem_date_str}T09:00:00",
                        "timeZone": iana_tz,
                    },
                    "end": {
                        "dateTime": f"{rem_date_str}T09:30:00",
                        "timeZone": iana_tz,
                    },
                    "attendees": [{"email": clean_email}],
                    "reminders": {
                        "useDefault": False,
                        "overrides": [
                            {"method": "popup", "minutes": 15},
                            {"method": "email", "minutes": 30},
                        ],
                    },
                }

                req = urllib.request.Request(
                    "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                    data=json.dumps(event_payload).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        if resp.status in (200, 201):
                            api_sync_status = "google_synced"
                            logger.info(f"Live Google Calendar 9:00 AM event created for contract #{contract_id}.")
                except Exception as gcal_err:
                    logger.info(f"Live Google Calendar API call note: {gcal_err}")

            # Check Microsoft Graph Calendar API connection
            ms_conn = get_oauth_connection(ws_id, "microsoft")
            if api_sync_status == "simulated" and ms_conn and ms_conn.get("access_token"):
                access_token = ms_conn["access_token"]
                ms_tz = IANA_TO_WINDOWS_TZ.get(iana_tz, "Eastern Standard Time")
                logger.info(
                    f"Creating live Microsoft Calendar event for contract #{contract_id} on {rem_date_str} at 09:00 ({ms_tz})..."
                )
                ms_event_payload = {
                    "subject": event_summary,
                    "body": {
                        "contentType": "Text",
                        "content": event_description,
                    },
                    "start": {
                        "dateTime": f"{rem_date_str}T09:00:00",
                        "timeZone": ms_tz,
                    },
                    "end": {
                        "dateTime": f"{rem_date_str}T09:30:00",
                        "timeZone": ms_tz,
                    },
                    "reminderMinutesBeforeStart": 15,
                    "isReminderOn": True,
                }
                ms_req = urllib.request.Request(
                    "https://graph.microsoft.com/v1.0/me/events",
                    data=json.dumps(ms_event_payload).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(ms_req, timeout=5) as resp:
                        if resp.status in (200, 201):
                            api_sync_status = "microsoft_synced"
                            logger.info(f"Live Microsoft Calendar 9:00 AM event created for contract #{contract_id}.")
                except Exception as mscal_err:
                    logger.info(f"Live Microsoft Calendar API call note: {mscal_err}")
        except Exception as oauth_err:
            logger.debug(f"OAuth check notice: {oauth_err}")

    # Persist calendar reminder setup to database (storing next business day as reminder_date)
    success = update_contract_calendar_reminder(
        contract_id=contract_id,
        target_email=clean_email,
        reminder_date=reminder_date,
        reminder_status=api_sync_status,
        reminder_set_at=local_now,
    )

    formatted_time = local_now.strftime("%b %d, %Y at %I:%M %p")
    logger.info(
        f"Calendar reminder setup for Contract #{contract_id} ({vendor_name}): "
        f"Scheduled For={rem_date_str} 09:00 AM, Target={clean_email}, Status={api_sync_status}"
    )

    return {
        "success": success,
        "contract_id": contract_id,
        "target_email": clean_email,
        "reminder_date": rem_date_str,
        "reminder_set_at": local_now,
        "reminder_set_at_display": formatted_time,
        "status": api_sync_status,
        "deadline": deadline_str,
    }


def auto_setup_critical_contract_calendar_reminders(
    workspace_id: str,
    primary_login_email: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Automated TermPatrol scanner for critical stage contracts:
    - Evaluates each active contract against next-business-day eligibility rules.
    - If deadline <= next_business_day (passed, today, or next business day), ensures NO reminder is set.
    - If eligible (critical stage and deadline > next_business_day), schedules reminder for next business day at 9:00 AM.
    """
    if not workspace_id:
        return []

    from db import (
        get_dashboard_contracts,
        get_oauth_connection,
        clear_contract_calendar_reminder,
    )

    clean_email = (primary_login_email or "").strip().lower()
    if not clean_email or "@" not in clean_email or clean_email.startswith("demo@"):
        clean_email = primary_login_email or "admin@termpatrol.com"

    is_sample_ws = workspace_id in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    has_live_oauth = False
    if not is_sample_ws:
        try:
            has_live_oauth = bool(
                (get_oauth_connection(workspace_id, "google") or {}).get("access_token")
                or (get_oauth_connection(workspace_id, "microsoft") or {}).get("access_token")
            )
        except Exception:
            has_live_oauth = False

    try:
        active_contracts, _ = get_dashboard_contracts(workspace_id)
    except Exception as e:
        logger.warning(f"Error fetching active contracts for calendar reminder setup: {e}")
        return []

    iana_tz = resolve_user_timezone()
    local_today = get_local_now(iana_tz).date()

    scheduled_results = []
    for c in active_contracts:
        contract_id = c.get("id")
        if not contract_id:
            continue

        already_set = bool(c.get("calendar_reminder_set"))
        existing_rem_dt = parse_deadline_date(c.get("calendar_reminder_date"))
        eligible, next_bday, deadline_dt, _ = evaluate_reminder_eligibility(c, ref_date=local_today)

        if not eligible:
            # Ensure no invalid/legacy reminder remains if contract has no deadline or reminder wasn't prior to deadline
            if already_set and (deadline_dt is None or existing_rem_dt is None or existing_rem_dt >= deadline_dt):
                clear_contract_calendar_reminder(contract_id)
            continue

        has_set_at = bool(c.get("calendar_reminder_set_at"))
        current_target = (c.get("calendar_reminder_target_email") or "").strip().lower()
        current_status = (c.get("calendar_reminder_status") or "").strip().lower()

        needs_setup = False
        if not already_set or not has_set_at or not existing_rem_dt:
            needs_setup = True
        elif existing_rem_dt >= deadline_dt:
            # Upgrade legacy reminder that was scheduled on or after the deadline date instead of next business day
            needs_setup = True
        elif has_live_oauth and current_status == "simulated":
            needs_setup = True
        elif clean_email and "@" in clean_email and not clean_email.startswith("demo@") and current_target in ("demo@termpatrol.com", "demo@contractwatchdog.com", "admin@contractwatchdog.com", "user@workspace.com", ""):
            needs_setup = True

        if needs_setup:
            res = setup_calendar_reminder_for_contract(
                contract_id=contract_id,
                target_email=clean_email,
                workspace_id=workspace_id,
                user_timezone=iana_tz,
            )
            if res.get("success"):
                scheduled_results.append(res)

    if scheduled_results:
        logger.info(f"Auto-scheduled {len(scheduled_results)} next-business-day 9:00 AM reminder(s) for workspace '{workspace_id}' (email: {clean_email}).")

    return scheduled_results
