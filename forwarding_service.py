"""
TermPatrol - Ongoing Email Forwarding Verification Service (forwarding_service.py)

Verifies that each email address registered during workspace setup has properly configured
ongoing contract email forwarding to `contracts+<workspace_id>@termpatrol.com`:
1. Live Google Gmail API inspection (`users.settings.filters`, `users.settings.autoForwarding`, and sent probe check).
2. Live Microsoft Graph API inspection (`me/mailFolders/inbox/messageRules` and `sentitems` probe check).
3. Inbound Webhook verification (`TP-VERIFY-XXXXXXXX` test probes, forwarded headers, and Gmail confirmation code capture).
"""

import os
import re
import json
import time
import logging
import threading
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List, Tuple

logger = logging.getLogger("termpatrol.forwarding")

_WS_RECHECK_GUARD = threading.Lock()
_WS_RECHECK_LOCKS: Dict[str, threading.Lock] = {}
_WS_RECENT_RECHECK: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _get_ws_recheck_lock(workspace_id: str) -> threading.Lock:
    clean_ws = (workspace_id or "").strip().lower()
    with _WS_RECHECK_GUARD:
        lock = _WS_RECHECK_LOCKS.get(clean_ws)
        if lock is None:
            lock = threading.Lock()
            _WS_RECHECK_LOCKS[clean_ws] = lock
        return lock


def invalidate_workspace_forwarding_cache(workspace_id: str) -> None:
    clean_ws = (workspace_id or "").strip().lower()
    with _WS_RECHECK_GUARD:
        _WS_RECENT_RECHECK.pop(clean_ws, None)


def get_expected_forwarding_address(workspace_id: str) -> str:
    clean_ws = (workspace_id or "ws_default").strip().lower()
    return f"contracts+{clean_ws}@termpatrol.com"


def _refresh_oauth_token(conn: Dict[str, Any], target_workspace_id: str) -> Optional[str]:
    """Refresh an expired Google or Microsoft OAuth access token using its refresh_token."""
    from db import save_oauth_connection

    provider = (conn.get("provider") or "").lower()
    refresh_token = conn.get("refresh_token")
    email = (conn.get("email") or "").strip().lower()
    if not refresh_token or not provider:
        return None

    try:
        if provider == "google":
            client_id = os.environ.get("GOOGLE_CLIENT_ID")
            client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
            if not client_id or not client_secret:
                return None
            token_url = "https://oauth2.googleapis.com/token"
            form_data = urllib.parse.urlencode({
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }).encode("utf-8")
        elif provider == "microsoft":
            client_id = os.environ.get("MICROSOFT_CLIENT_ID")
            client_secret = os.environ.get("MICROSOFT_CLIENT_SECRET")
            if not client_id or not client_secret:
                return None
            token_url = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
            form_data = urllib.parse.urlencode({
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }).encode("utf-8")
        else:
            return None

        req = urllib.request.Request(
            token_url,
            data=form_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            new_access = payload.get("access_token")
            new_refresh = payload.get("refresh_token") or refresh_token
            expires_in = int(payload.get("expires_in") or 3600)
            new_expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

            if new_access:
                save_oauth_connection(
                    workspace_id=target_workspace_id or conn.get("workspace_id") or f"pending:{email[:54]}",
                    provider=provider,
                    email=email,
                    access_token=new_access,
                    refresh_token=new_refresh,
                    token_expiry=new_expiry,
                    scopes=conn.get("scopes"),
                )
                return new_access
    except Exception as err:
        logger.info(f"OAuth token refresh note for {provider} ({email}): {err}")
    return None


def _ensure_valid_access_token(conn: Dict[str, Any], workspace_id: str) -> Optional[str]:
    """Return valid access_token, refreshing proactively if token_expiry has passed."""
    access_token = conn.get("access_token")
    expiry = conn.get("token_expiry")
    now_naive_utc = datetime.now(timezone.utc).replace(tzinfo=None)

    is_expired = False
    if isinstance(expiry, datetime):
        exp_naive = expiry.replace(tzinfo=None)
        if exp_naive <= now_naive_utc + timedelta(minutes=2):
            is_expired = True

    if is_expired or not access_token:
        refreshed = _refresh_oauth_token(conn, workspace_id)
        if refreshed:
            return refreshed
    return access_token


def _authorized_json_request(
    method: str,
    url: str,
    conn: Dict[str, Any],
    workspace_id: str,
    body_obj: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Optional[Dict[str, Any]], str]:
    """Perform authenticated JSON HTTP request with automatic token refresh on 401."""
    token = _ensure_valid_access_token(conn, workspace_id)
    if not token:
        return 401, None, "Missing or expired OAuth access token"

    encoded_body = json.dumps(body_obj).encode("utf-8") if body_obj is not None else None
    for attempt in (1, 2):
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        if encoded_body is not None:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(
            url,
            data=encoded_body,
            headers=headers,
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw_resp = resp.read().decode("utf-8")
                stripped = raw_resp.strip()
                if not stripped:
                    return resp.status, {}, ""
                parsed = json.loads(stripped)
                return resp.status, (parsed if isinstance(parsed, dict) else {"items": parsed}), ""
        except urllib.error.HTTPError as http_err:
            err_body = ""
            try:
                err_body = http_err.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            if http_err.code == 401 and attempt == 1 and conn.get("refresh_token"):
                refreshed = _refresh_oauth_token(conn, workspace_id)
                if refreshed:
                    token = refreshed
                    continue
            return http_err.code, None, err_body or str(http_err)
        except Exception as ex:
            logger.warning(f"OAuth request parse/network error on {method} {url}: {ex}")
            return 0, None, str(ex)
    return 401, None, "Authentication failed"


def _authorized_json_get(
    url: str,
    conn: Dict[str, Any],
    workspace_id: str,
) -> Tuple[int, Optional[Dict[str, Any]], str]:
    """Perform GET with Bearer token, retrying once with token refresh on 401."""
    return _authorized_json_request("GET", url, conn, workspace_id)


def _verify_via_gmail_api(
    workspace_id: str,
    email: str,
    verification_token: str,
    conn: Dict[str, Any],
    previous_method: str = "",
) -> Dict[str, Any]:
    """Inspect Gmail Filters, Forwarding Addresses, Auto-Forwarding, and Sent Probes."""
    expected_addr = get_expected_forwarding_address(workspace_id)
    diagnostics: List[str] = []
    is_gmail_consumer = email.endswith("@gmail.com") or email.endswith("@googlemail.com")
    was_rule_verified = previous_method in (
        "gmail_filter_verified",
        "gmail_filter_auto_created",
        "gmail_autoforward_verified",
        "revoked_missing_rule",
    )

    # Pre-check of forwardingAddresses status (pending vs accepted vs removed)
    fwd_status_map: Dict[str, str] = {}
    st_code, fwd_data, st_err = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/forwardingAddresses",
        conn,
        workspace_id,
    )
    st_ok = st_code in (200, 204)
    if st_ok and isinstance(fwd_data, dict):
        for entry in fwd_data.get("forwardingAddresses") or []:
            f_em = (entry.get("forwardingEmail") or "").strip().lower()
            v_st = (entry.get("verificationStatus") or "").strip().lower()
            if f_em:
                fwd_status_map[f_em] = v_st

    # 1. Check Gmail Message Filters (`users.settings.filters.list`)
    f_status, filters_payload, f_err = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
        conn,
        workspace_id,
    )
    f_ok = f_status in (200, 204)
    logger.info(
        f"Gmail forwarding check [{workspace_id}] {email}: "
        f"fwd_addrs_http={st_code} (state={fwd_status_map.get(expected_addr)}), filters_http={f_status}"
    )

    # In Gmail, neither a filter nor auto-forwarding can deliver mail unless `expected_addr`
    # is currently present in `forwardingAddresses` with verificationStatus == 'accepted'.
    if st_ok and (is_gmail_consumer or was_rule_verified):
        addr_state = fwd_status_map.get(expected_addr)
        if addr_state == "pending":
            return {
                "verified": False,
                "provider": "google",
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": False,
                "message": (
                    f"Forwarding address '{expected_addr}' was added in Gmail and is awaiting confirmation. "
                    f"Click 'Approve Gmail Forwarding' in Step 2 and click Confirm on Google's page."
                ),
            }
        if addr_state != "accepted":
            return {
                "verified": False,
                "provider": "google",
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": True,
                "message": (
                    f"Forwarding address '{expected_addr}' was removed or is not configured in {email}'s Gmail Forwarding Settings. "
                    f"Follow Steps 1–3 above to add & confirm '{expected_addr}' and create your contract filter."
                ),
            }

    matched_filter_desc: Optional[str] = None
    if f_ok and isinstance(filters_payload, dict):
        filters_list = filters_payload.get("filter") or []
        wrong_tag_found = False
        for flt in filters_list:
            action = flt.get("action") or {}
            forward_to = (action.get("forward") or "").strip().lower()
            if forward_to == expected_addr:
                if st_ok and fwd_status_map.get(expected_addr) != "accepted":
                    return {
                        "verified": False,
                        "provider": "google",
                        "authoritative_rule_missing": True,
                        "clear_gmail_confirmation": (expected_addr not in fwd_status_map),
                        "message": (
                            f"Found a Gmail filter for {expected_addr}, but '{expected_addr}' is not confirmed in Gmail Forwarding Settings. "
                            f"Please add and confirm '{expected_addr}' in Step 1 & Step 2."
                        ),
                    }

                # Ensure filter NEVER deletes ('TRASH') or archives ('INBOX' removal) original emails
                add_lbls = [str(x).upper() for x in (action.get("addLabelIds") or [])]
                rem_lbls = [str(x).upper() for x in (action.get("removeLabelIds") or [])]
                if "TRASH" in add_lbls or "INBOX" in rem_lbls:
                    safe_add = [lbl for lbl in (action.get("addLabelIds") or []) if str(lbl).upper() != "TRASH"]
                    safe_rem = [lbl for lbl in (action.get("removeLabelIds") or []) if str(lbl).upper() != "INBOX"]
                    if "SPAM" not in [str(x).upper() for x in safe_rem]:
                        safe_rem.append("SPAM")
                    repaired_action: Dict[str, Any] = {
                        "forward": expected_addr,
                        "removeLabelIds": safe_rem,
                    }
                    if safe_add:
                        repaired_action["addLabelIds"] = safe_add
                    repaired_criteria = flt.get("criteria") or {
                        "query": '(contract OR renewal OR "service agreement" OR "subscription agreement" OR invoice) -category:social -category:forums'
                    }
                    rep_status, _, rep_err = _authorized_json_request(
                        "POST",
                        "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
                        conn,
                        workspace_id,
                        body_obj={"criteria": repaired_criteria, "action": repaired_action},
                    )
                    if rep_status in (200, 201):
                        if flt.get("id"):
                            _authorized_json_request(
                                "DELETE",
                                f"https://gmail.googleapis.com/gmail/v1/users/me/settings/filters/{flt['id']}",
                                conn,
                                workspace_id,
                            )
                        logger.info(
                            f"Auto-repaired destructive Gmail filter for {email} [{workspace_id}] so original emails remain in Inbox."
                        )
                    else:
                        logger.warning(f"Could not auto-repair destructive Gmail filter ({rep_status}): {rep_err}")
                        return {
                            "verified": False,
                            "provider": "google",
                            "authoritative_rule_missing": True,
                            "clear_gmail_confirmation": False,
                            "message": (
                                f"⚠️ Your Gmail filter for {expected_addr} had 'Delete it' or 'Skip the Inbox' checked, which removes original emails from your Inbox. "
                                f"Click '⚡ Auto-Create Gmail Filter' in Step 3 to replace it so original emails stay in your Inbox!"
                            ),
                        }

                criteria = flt.get("criteria") or {}
                crit_desc = criteria.get("query") or criteria.get("subject") or "contract filter"
                matched_filter_desc = str(crit_desc)[:80]
                break
            if forward_to == "contracts@termpatrol.com":
                wrong_tag_found = True

        if not matched_filter_desc and wrong_tag_found:
            return {
                "verified": False,
                "provider": "google",
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": False,
                "message": (
                    f"Found a Gmail filter forwarding to 'contracts@termpatrol.com' without your workspace tag. "
                    f"Please update the forwarding address to '{expected_addr}'."
                ),
            }
    elif f_status in (401, 403):
        if is_gmail_consumer or was_rule_verified:
            return {
                "verified": False,
                "provider": "google",
                "needs_reauth": True,
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": False,
                "message": (
                    f"Google permission is required to verify whether Gmail forwarding rules are active in {email}. "
                    f"Click 'Reconnect Google' on this card (or sign out and sign in with Google once) to verify your forwarding setup."
                ),
            }
        diagnostics.append("Google authorization needs to be refreshed to inspect Gmail filters.")

    # 2. Check Account-Wide Gmail Auto-Forwarding (`users.settings.autoForwarding`)
    # Also ensure global auto-forwarding is NOT deleting ('trash') or archiving ('archive') original emails!
    af_status, af_payload, _ = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/autoForwarding",
        conn,
        workspace_id,
    )
    if af_status in (200, 204) and isinstance(af_payload, dict):
        af_enabled = bool(af_payload.get("enabled"))
        af_addr = (af_payload.get("emailAddress") or "").strip().lower()
        af_disp = (af_payload.get("disposition") or "").strip().lower()
        if af_enabled and (af_addr == expected_addr or "termpatrol.com" in af_addr) and af_disp in ("trash", "archive"):
            disp_label = "deleting (moving to Trash)" if af_disp == "trash" else "archiving out of your Inbox"
            return {
                "verified": False,
                "provider": "google",
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": False,
                "message": (
                    f"⚠️ Gmail's global 'Forwarding and POP/IMAP' setting is currently {disp_label} your original emails! "
                    f"Open Gmail Settings → See all settings → Forwarding and POP/IMAP, select '◉ Disable forwarding' "
                    f"(or 'keep Gmail's copy in the Inbox'), click 'Save Changes' at the bottom of Gmail, then click Verify."
                ),
            }
        if not matched_filter_desc and af_enabled and af_addr == expected_addr:
            if (not st_ok) or fwd_status_map.get(expected_addr) == "accepted":
                return {
                    "verified": True,
                    "provider": "google",
                    "method": "gmail_autoforward_verified",
                    "detail": f"Verified active Gmail auto-forwarding to {expected_addr} (original emails kept in Inbox).",
                }

    if matched_filter_desc:
        return {
            "verified": True,
            "provider": "google",
            "method": "gmail_filter_verified",
            "detail": f"Verified active Gmail filter ({matched_filter_desc}) forwarding to {expected_addr} (original emails kept in Inbox).",
        }

    # If Gmail Settings API responded 200/204 OK and neither a filter nor auto-forwarding is active, forwarding is off/removed
    if f_ok:
        if is_gmail_consumer or was_rule_verified:
            addr_state = fwd_status_map.get(expected_addr) if st_ok else None
            if addr_state == "accepted":
                msg = (
                    f"Forwarding address '{expected_addr}' is confirmed in Gmail, "
                    f"but your Gmail filter forwarding contracts to it was removed. "
                    f"Click '⚡ Auto-Create Gmail Filter' in Step 3 (or recreate it manually) to restore forwarding!"
                )
                clear_conf = False
            else:
                msg = (
                    f"No active Gmail forwarding setup to '{expected_addr}' was found in {email}. "
                    f"Follow Steps 1–3 above to add & confirm '{expected_addr}' and create your contract filter."
                )
                clear_conf = (st_ok and expected_addr not in fwd_status_map)
            return {
                "verified": False,
                "provider": "google",
                "authoritative_rule_missing": True,
                "clear_gmail_confirmation": clear_conf,
                "message": msg,
            }
        diagnostics.append(
            f"Checked Gmail filters in {email}; none forward to {expected_addr} yet."
        )

    # 3. Check Sent / Forwarded Verification Probe (`TP-VERIFY-...`) for custom Workspace domains / server-level routing
    q_str = urllib.parse.quote(f'to:{expected_addr} "{verification_token}"')
    m_status, msg_payload, _ = _authorized_json_get(
        f"https://gmail.googleapis.com/gmail/v1/users/me/messages?maxResults=5&q={q_str}",
        conn,
        workspace_id,
    )
    if m_status == 200 and isinstance(msg_payload, dict):
        msgs = msg_payload.get("messages") or []
        if len(msgs) > 0:
            return {
                "verified": True,
                "provider": "google",
                "method": "gmail_probe_verified",
                "detail": f"Verified test forwarding message [{verification_token}] sent from {email} to {expected_addr}.",
            }

    return {
        "verified": False,
        "provider": "google",
        "needs_reauth": f_status in (401, 403),
        "message": " ".join(diagnostics) if diagnostics else (
            f"No active Gmail forwarding filter to {expected_addr} was detected for {email}."
        ),
    }


def _verify_via_microsoft_graph(
    workspace_id: str,
    email: str,
    verification_token: str,
    conn: Dict[str, Any],
    previous_method: str = "",
) -> Dict[str, Any]:
    """Inspect Outlook / Hotmail / Microsoft 365 Inbox Rules (`messageRules`) and `sentitems` probe."""
    expected_addr = get_expected_forwarding_address(workspace_id)
    diagnostics: List[str] = []
    needs_rule_scope = False

    # 1. Inspect Inbox Rules (`/v1.0/me/mailFolders/inbox/messageRules`)
    r_status, rules_payload, r_err = _authorized_json_get(
        "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules",
        conn,
        workspace_id,
    )
    if r_status == 200 and isinstance(rules_payload, dict):
        rules_list = rules_payload.get("value") or []
        wrong_tag_found = False
        for rule in rules_list:
            rule_name = rule.get("displayName") or "Forwarding Rule"
            actions = rule.get("actions") or {}
            recipient_objs = (
                (actions.get("forwardTo") or [])
                + (actions.get("redirectTo") or [])
                + (actions.get("forwardAsAttachmentTo") or [])
            )
            target_addrs = [
                (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                for rec in recipient_objs
                if isinstance(rec, dict)
            ]
            if expected_addr in target_addrs:
                if rule.get("isEnabled") is False:
                    return {
                        "verified": False,
                        "provider": "microsoft",
                        "authoritative_rule_missing": True,
                        "message": (
                            f"Found Outlook/Hotmail rule '{rule_name}' pointing to {expected_addr}, "
                            f"but the rule is currently turned OFF. Click '⚡ Auto-Create Rule' to re-enable it in 1 click, or turn it ON in Settings → Mail → Rules."
                        ),
                    }
                conds = rule.get("conditions") or {}
                kw_lists = (
                    (conds.get("bodyOrSubjectContains") or [])
                    + (conds.get("subjectContains") or [])
                    + (conds.get("bodyContains") or [])
                )
                bad_or_chip = next((kw for kw in kw_lists if isinstance(kw, str) and " or " in kw.lower()), None)
                if bad_or_chip:
                    return {
                        "verified": False,
                        "provider": "microsoft",
                        "authoritative_rule_missing": True,
                        "message": (
                            f"Outlook rule '{rule_name}' has 'OR' inside a single keyword tag ('{bad_or_chip[:50]}...'). "
                            f"Click '⚡ Auto-Create Rule' to fix it automatically, or enter each keyword as a separate tag."
                        ),
                    }

                # Ensure rule NEVER deletes, moves, or redirects original emails out of user's Inbox
                fwd_only_addrs = [
                    (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                    for rec in ((actions.get("forwardTo") or []) + (actions.get("forwardAsAttachmentTo") or []))
                    if isinstance(rec, dict)
                ]
                redir_only_addrs = [
                    (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                    for rec in (actions.get("redirectTo") or [])
                    if isinstance(rec, dict)
                ]
                deletes_or_moves = bool(
                    actions.get("delete")
                    or actions.get("permanentDelete")
                    or actions.get("moveToFolder")
                    or (expected_addr in redir_only_addrs and expected_addr not in fwd_only_addrs)
                )
                if deletes_or_moves:
                    clean_fwd_action = {
                        "forwardTo": [
                            {
                                "emailAddress": {
                                    "name": "TermPatrol",
                                    "address": expected_addr,
                                }
                            }
                        ],
                        "redirectTo": [],
                        "delete": False,
                        "permanentDelete": False,
                        "stopProcessingRules": False,
                    }
                    repaired_ok = False
                    if actions.get("moveToFolder"):
                        rep_status, _, _ = _authorized_json_request(
                            "POST",
                            "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules",
                            conn,
                            workspace_id,
                            body_obj={
                                "displayName": rule_name,
                                "sequence": 1,
                                "isEnabled": True,
                                "conditions": conds or {"bodyOrSubjectContains": ["contract", "renewal", "service agreement", "invoice"]},
                                "actions": {
                                    "forwardTo": clean_fwd_action["forwardTo"],
                                    "stopProcessingRules": False,
                                },
                            },
                        )
                        if rep_status in (200, 201):
                            repaired_ok = True
                            if rule.get("id"):
                                _authorized_json_request(
                                    "DELETE",
                                    f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules/{rule['id']}",
                                    conn,
                                    workspace_id,
                                )
                    elif rule.get("id"):
                        rep_status, _, _ = _authorized_json_request(
                            "PATCH",
                            f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules/{rule['id']}",
                            conn,
                            workspace_id,
                            body_obj={"actions": clean_fwd_action},
                        )
                        repaired_ok = rep_status in (200, 201)

                    if repaired_ok:
                        logger.info(
                            f"Auto-repaired destructive Microsoft rule '{rule_name}' for {email} [{workspace_id}] so original emails remain in Inbox."
                        )
                    else:
                        return {
                            "verified": False,
                            "provider": "microsoft",
                            "authoritative_rule_missing": True,
                            "message": (
                                f"⚠️ Outlook rule '{rule_name}' is set to delete, move, or redirect original emails instead of keeping them in your Inbox. "
                                f"Click '⚡ Auto-Create Rule' to fix it in 1 click so original emails stay in your Inbox!"
                            ),
                        }

                return {
                    "verified": True,
                    "provider": "microsoft",
                    "method": "microsoft_rule_verified",
                    "detail": f"Verified enabled Microsoft inbox rule '{rule_name}' forwarding to {expected_addr} (original emails kept in Inbox).",
                }
            if "contracts@termpatrol.com" in target_addrs:
                wrong_tag_found = True

        if wrong_tag_found:
            return {
                "verified": False,
                "provider": "microsoft",
                "authoritative_rule_missing": True,
                "message": (
                    f"Found an Outlook rule forwarding to 'contracts@termpatrol.com' without your workspace tag. "
                    f"Please update the rule's forward address to '{expected_addr}'."
                ),
            }

        is_ms_consumer = any(d in email for d in ("@hotmail.", "@outlook.", "@live.", "@msn."))
        was_rule_verified = previous_method in ("microsoft_rule_verified", "microsoft_rule_auto_created", "revoked_missing_rule")
        if is_ms_consumer or was_rule_verified:
            return {
                "verified": False,
                "provider": "microsoft",
                "authoritative_rule_missing": True,
                "message": (
                    f"No active Hotmail/Outlook forwarding rule to '{expected_addr}' was found in {email}. "
                    f"Click '⚡ Auto-Create Rule' to set it up in 1 click, or follow the 4-step guide above."
                ),
            }

        diagnostics.append(
            f"Checked {len(rules_list)} inbox rule(s) in {email}; none forward to {expected_addr} yet. "
            f"Add the rule in Outlook Settings → Mail → Rules → Forward to {expected_addr}, then click Verify."
        )
    elif r_status == 403:
        needs_rule_scope = True
        diagnostics.append(
            f"To automatically inspect Outlook/Hotmail inbox rules on {email}, click 'Authorize Microsoft Rule Check' "
            f"(or send the test verification email with [{verification_token}] below)."
        )
    elif r_status == 401:
        needs_rule_scope = True
        diagnostics.append(f"Microsoft session for {email} expired — please reconnect Microsoft to verify rules.")

    # 2. Check Sent Items for Auto-Forwarded / Sent Test Probe (`[TP-VERIFY-...]`)
    s_status, sent_payload, _ = _authorized_json_get(
        "https://graph.microsoft.com/v1.0/me/mailFolders/sentitems/messages?$top=25&$select=subject,bodyPreview,toRecipients,sentDateTime",
        conn,
        workspace_id,
    )
    if s_status == 200 and isinstance(sent_payload, dict):
        for msg in sent_payload.get("value") or []:
            recips = [
                (r.get("emailAddress", {}).get("address") or "").strip().lower()
                for r in (msg.get("toRecipients") or [])
                if isinstance(r, dict)
            ]
            combined_preview = f"{msg.get('subject') or ''} {msg.get('bodyPreview') or ''}"
            if expected_addr in recips and verification_token.upper() in combined_preview.upper():
                return {
                    "verified": True,
                    "provider": "microsoft",
                    "method": "microsoft_probe_verified",
                    "detail": f"Verified forwarded test message [{verification_token}] from {email} to {expected_addr}.",
                }

    return {
        "verified": False,
        "provider": "microsoft",
        "needs_reauth": needs_rule_scope,
        "message": " ".join(diagnostics) if diagnostics else (
            f"No active Outlook/Hotmail forwarding rule to {expected_addr} was found in {email}."
        ),
    }


def verify_workspace_member_forwarding(
    workspace_id: str,
    email: str,
    force_live_check: bool = False,
) -> Dict[str, Any]:
    """
    Verify whether a specific workspace member email has configured email forwarding
    to `contracts+<workspace_id>@termpatrol.com`.
    When `force_live_check=True` (such as background login checks or manual re-checks),
    authoritative missing-rule responses unmark `forwarding_verified` for that specific email.
    """
    from db import (
        get_workspace_member_forwarding_records,
        get_oauth_connections_for_email,
        mark_workspace_member_forwarding_verified,
        mark_workspace_member_forwarding_unverified,
        is_workspace_forwarding_fully_verified,
        generate_forwarding_verification_token,
    )

    clean_ws = (workspace_id or "").strip().lower()
    clean_email = (email or "").strip().lower()
    expected_addr = get_expected_forwarding_address(clean_ws)

    records = get_workspace_member_forwarding_records(clean_ws)
    target_rec = next((r for r in records if r.get("email") == clean_email), None)
    if not target_rec:
        return {
            "verified": False,
            "email": clean_email,
            "error": f"Email '{clean_email}' is not registered in this workspace.",
        }

    was_verified = bool(target_rec.get("forwarding_verified"))
    prev_method = (target_rec.get("forwarding_verification_method") or "").strip().lower()
    tok = target_rec.get("forwarding_verification_token") or generate_forwarding_verification_token(clean_ws, clean_email)

    # If already verified and not forcing a live re-check, return verified state
    if was_verified and not force_live_check:
        all_done = is_workspace_forwarding_fully_verified(clean_ws)
        return {
            "verified": True,
            "email": clean_email,
            "method": target_rec.get("forwarding_verification_method") or "verified",
            "detail": target_rec.get("forwarding_verification_detail") or f"Forwarding verified to {expected_addr}.",
            "all_workspace_emails_verified": all_done,
        }

    oauth_conns = get_oauth_connections_for_email(clean_ws, clean_email)
    messages: List[str] = []
    needs_reauth_provider: Optional[str] = None
    authoritative_missing = False
    clear_gmail_conf = False

    for conn in oauth_conns:
        prov = (conn.get("provider") or "").lower()
        if prov == "google":
            res = _verify_via_gmail_api(clean_ws, clean_email, tok, conn, previous_method=prev_method)
        elif prov == "microsoft":
            res = _verify_via_microsoft_graph(clean_ws, clean_email, tok, conn, previous_method=prev_method)
        else:
            continue

        if res.get("verified"):
            mark_workspace_member_forwarding_verified(
                workspace_id=clean_ws,
                email=clean_email,
                method=res.get("method") or f"{prov}_verified",
                detail=res.get("detail") or f"Forwarding verified via {prov.title()}.",
            )
            invalidate_workspace_forwarding_cache(clean_ws)
            all_done = is_workspace_forwarding_fully_verified(clean_ws)
            return {
                "verified": True,
                "email": clean_email,
                "provider": prov,
                "method": res.get("method"),
                "detail": res.get("detail"),
                "all_workspace_emails_verified": all_done,
            }

        if res.get("authoritative_rule_missing"):
            authoritative_missing = True
            if res.get("clear_gmail_confirmation"):
                clear_gmail_conf = True
        if res.get("needs_reauth"):
            needs_reauth_provider = prov
        if res.get("message"):
            messages.append(res["message"])

    # If live API confirmed the forwarding rule was removed or turned off, revoke verification for THIS email
    if force_live_check and authoritative_missing:
        reason_msg = " ".join(messages) or f"Forwarding setup to {expected_addr} was removed or disabled for {clean_email}."
        if was_verified or prev_method != "revoked_missing_rule":
            mark_workspace_member_forwarding_unverified(
                workspace_id=clean_ws,
                email=clean_email,
                detail=reason_msg,
                clear_gmail_confirmation=clear_gmail_conf,
            )
        return {
            "verified": False,
            "revoked": was_verified,
            "email": clean_email,
            "needs_reauth_provider": needs_reauth_provider,
            "message": reason_msg,
            "all_workspace_emails_verified": False,
        }

    # If OAuth check was inconclusive (e.g. token expired or non-OAuth corporate mailbox) and email was already verified, preserve verified state
    if was_verified:
        all_done = is_workspace_forwarding_fully_verified(clean_ws)
        return {
            "verified": True,
            "email": clean_email,
            "method": target_rec.get("forwarding_verification_method") or "verified",
            "detail": target_rec.get("forwarding_verification_detail") or f"Forwarding verified to {expected_addr}.",
            "all_workspace_emails_verified": all_done,
        }

    # Re-read DB record in case an inbound webhook probe arrived concurrently
    refreshed_records = get_workspace_member_forwarding_records(clean_ws)
    refreshed_rec = next((r for r in refreshed_records if r.get("email") == clean_email), None)
    if refreshed_rec and refreshed_rec.get("forwarding_verified"):
        all_done = is_workspace_forwarding_fully_verified(clean_ws)
        return {
            "verified": True,
            "email": clean_email,
            "method": refreshed_rec.get("forwarding_verification_method") or "inbound_webhook_verified",
            "detail": refreshed_rec.get("forwarding_verification_detail") or f"Inbound forwarding verified for {clean_email}.",
            "all_workspace_emails_verified": all_done,
        }

    if not oauth_conns:
        messages.append(
            f"'{clean_email}' is not connected via Google or Microsoft OAuth yet, and no test forward with code "
            f"[{tok}] has been received at {expected_addr}. Connect Google/Microsoft on this card for instant rule "
            f"verification, or forward a test email containing [{tok}] from {clean_email} to {expected_addr}."
        )

    return {
        "verified": False,
        "email": clean_email,
        "needs_reauth_provider": needs_reauth_provider,
        "message": " ".join(messages),
        "all_workspace_emails_verified": False,
    }


def recheck_workspace_forwarding_rules(workspace_id: str, max_cache_age_sec: float = 15.0) -> Dict[str, Any]:
    """
    Live-verify forwarding rules across ALL member emails of a workspace (used in the background at login).
    If a user removed or turned off forwarding for any email, ONLY that email is unmarked so the user
    only has to re-complete setup for the removed email.
    """
    from db import (
        get_workspace_member_forwarding_records,
        is_workspace_forwarding_fully_verified,
    )

    clean_ws = (workspace_id or "").strip().lower()
    sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    if not clean_ws or clean_ws in sample_ws_ids:
        return {
            "workspace_id": clean_ws,
            "all_verified": True,
            "revoked_emails": [],
            "unverified_emails": [],
        }

    lock = _get_ws_recheck_lock(clean_ws)
    with lock:
        now_ts = time.time()
        with _WS_RECHECK_GUARD:
            cached = _WS_RECENT_RECHECK.get(clean_ws)
            if cached and (now_ts - cached[0]) < max_cache_age_sec:
                return dict(cached[1])

        records = get_workspace_member_forwarding_records(clean_ws)
        revoked_emails: List[str] = []
        unverified_emails: List[str] = []

        for rec in records:
            em = (rec.get("email") or "").strip().lower()
            if not em:
                continue
            was_ver = bool(rec.get("forwarding_verified"))
            res = verify_workspace_member_forwarding(clean_ws, em, force_live_check=True)
            if not res.get("verified"):
                unverified_emails.append(em)
                if was_ver or res.get("revoked"):
                    revoked_emails.append(em)

        all_ok = is_workspace_forwarding_fully_verified(clean_ws)
        summary = {
            "workspace_id": clean_ws,
            "all_verified": all_ok,
            "revoked_emails": revoked_emails,
            "unverified_emails": unverified_emails,
        }
        with _WS_RECHECK_GUARD:
            _WS_RECENT_RECHECK[clean_ws] = (time.time(), dict(summary))
        return summary


def start_background_login_forwarding_check(user_email: str) -> None:
    """
    Launch a non-blocking daemon thread at sign-in to verify that forwarding rules are still
    in place for ALL emails across the user's workspaces.
    """
    clean_user = (user_email or "").strip().lower()
    if not clean_user or "@" not in clean_user:
        return

    def _worker() -> None:
        try:
            from db import get_user_workspaces
            sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
            for ws in get_user_workspaces(clean_user):
                ws_id = (ws.get("id") or "").strip().lower()
                if ws_id and ws_id not in sample_ws_ids:
                    try:
                        recheck_workspace_forwarding_rules(ws_id)
                    except Exception as ws_err:
                        logger.warning(f"Background login forwarding check error for {ws_id}: {ws_err}")
        except Exception as err:
            logger.warning(f"Background login forwarding worker error for {clean_user}: {err}")

    t = threading.Thread(target=_worker, name=f"login-fwd-check-{clean_user[:20]}", daemon=True)
    t.start()


def auto_create_microsoft_forwarding_rule(
    workspace_id: str,
    email: str,
    keywords: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    1-Click Microsoft Graph Inbox Rule Provisioner (`MailboxSettings.ReadWrite`):
    Creates (or repairs & enables) a clean 'TermPatrol Contract Forwarding' rule on the user's
    Hotmail / Outlook / Microsoft 365 Inbox with separate keyword tags (never 'OR' syntax)
    forwarding to `contracts+<workspace_id>@termpatrol.com`, then immediately marks the email verified.
    """
    from db import (
        get_oauth_connections_for_email,
        mark_workspace_member_forwarding_verified,
        is_workspace_forwarding_fully_verified,
    )

    clean_ws = (workspace_id or "").strip().lower()
    clean_email = (email or "").strip().lower()
    expected_addr = get_expected_forwarding_address(clean_ws)
    reauth_url = f"/auth/connect-member/microsoft?workspace_id={urllib.parse.quote(clean_ws)}&email={urllib.parse.quote(clean_email)}&auto_create=1"

    oauth_conns = get_oauth_connections_for_email(clean_ws, clean_email)
    ms_conn = next((c for c in oauth_conns if (c.get("provider") or "").lower() == "microsoft"), None)
    if not ms_conn:
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": f"Connect {clean_email} with Microsoft to create the forwarding rule automatically.",
        }

    # Build clean individual keyword tags (strip quotes, exclude boolean OR and overly broad bare 'subscription')
    base_terms = ["contract", "renewal", "auto-renew", "service agreement", "subscription agreement", "notice period", "cancellation", "invoice"]
    if keywords:
        for kw in keywords:
            cleaned = str(kw or "").strip().strip('"').strip("'").lower()
            if cleaned == "subscription":
                cleaned = "subscription agreement"
            if cleaned and " or " not in cleaned and cleaned not in base_terms:
                base_terms.append(cleaned)
    clean_keywords = base_terms[:10]

    # 1. Inspect existing rules first so we never create duplicates and can repair broken/destructive rules
    r_status, rules_payload, _ = _authorized_json_get(
        "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules",
        ms_conn,
        clean_ws,
    )
    if r_status in (401, 403):
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": "Microsoft permission needed to create your Inbox rule automatically.",
        }

    existing_rule_id = None
    existing_rule_has_move = False
    max_seq = 0
    if r_status == 200 and isinstance(rules_payload, dict):
        for rule in rules_payload.get("value") or []:
            try:
                max_seq = max(max_seq, int(rule.get("sequence") or 0))
            except Exception:
                pass
            actions = rule.get("actions") or {}
            recipient_objs = (
                (actions.get("forwardTo") or [])
                + (actions.get("redirectTo") or [])
                + (actions.get("forwardAsAttachmentTo") or [])
            )
            target_addrs = [
                (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                for rec in recipient_objs
                if isinstance(rec, dict)
            ]
            if expected_addr in target_addrs:
                conds = rule.get("conditions") or {}
                kw_lists = (
                    (conds.get("bodyOrSubjectContains") or [])
                    + (conds.get("subjectContains") or [])
                    + (conds.get("bodyContains") or [])
                )
                has_bad_or = any(isinstance(k, str) and " or " in k.lower() for k in kw_lists)
                has_bare_sub = any(isinstance(k, str) and k.strip().lower() == "subscription" for k in kw_lists)
                fwd_only = [
                    (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                    for rec in ((actions.get("forwardTo") or []) + (actions.get("forwardAsAttachmentTo") or []))
                    if isinstance(rec, dict)
                ]
                redir_only = [
                    (rec.get("emailAddress", {}).get("address") or "").strip().lower()
                    for rec in (actions.get("redirectTo") or [])
                    if isinstance(rec, dict)
                ]
                deletes_original = bool(
                    actions.get("delete")
                    or actions.get("permanentDelete")
                    or actions.get("moveToFolder")
                    or (expected_addr in redir_only and expected_addr not in fwd_only)
                )
                if (
                    rule.get("isEnabled") is not False
                    and not has_bad_or
                    and not has_bare_sub
                    and not deletes_original
                    and len(kw_lists) > 0
                ):
                    detail_msg = f"Verified active Outlook/Hotmail rule '{rule.get('displayName', 'TermPatrol')}' forwarding to {expected_addr} (original emails kept in Inbox)."
                    mark_workspace_member_forwarding_verified(
                        workspace_id=clean_ws,
                        email=clean_email,
                        method="microsoft_rule_verified",
                        detail=detail_msg,
                    )
                    invalidate_workspace_forwarding_cache(clean_ws)
                    return {
                        "success": True,
                        "verified": True,
                        "email": clean_email,
                        "detail": detail_msg,
                        "all_workspace_emails_verified": is_workspace_forwarding_fully_verified(clean_ws),
                    }
                existing_rule_id = rule.get("id")
                existing_rule_has_move = bool(actions.get("moveToFolder"))
                break

    next_seq = max(1, max_seq + 1)
    fwd_recipient = [{"emailAddress": {"address": expected_addr}}]
    rule_body = {
        "displayName": "TermPatrol Contract Forwarding",
        "sequence": next_seq,
        "isEnabled": True,
        "conditions": {
            "bodyOrSubjectContains": clean_keywords,
        },
        "actions": {
            "forwardTo": fwd_recipient,
        },
    }

    w_status, w_err = 0, ""
    if existing_rule_id and not existing_rule_has_move:
        w_status, _, w_err = _authorized_json_request(
            "PATCH",
            f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules/{existing_rule_id}",
            ms_conn,
            clean_ws,
            body_obj={
                "isEnabled": True,
                "conditions": {"bodyOrSubjectContains": clean_keywords},
                "actions": {
                    "forwardTo": fwd_recipient,
                },
            },
        )
        if w_status == 400:
            # Replace instead of patching if Graph rejects modifying an existing rule's actions
            _authorized_json_request(
                "DELETE",
                f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules/{existing_rule_id}",
                ms_conn,
                clean_ws,
            )
            existing_rule_id = None

    if w_status not in (200, 201):
        w_status, _, w_err = _authorized_json_request(
            "POST",
            "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules",
            ms_conn,
            clean_ws,
            body_obj=rule_body,
        )
        if w_status == 400:
            # Fallback POST: omit sequence, use unique displayName, and fewer keywords
            fallback_body = {
                "displayName": f"TermPatrol Forwarding {int(datetime.now().timestamp()) % 10000}",
                "sequence": 1,
                "isEnabled": True,
                "conditions": {
                    "bodyOrSubjectContains": clean_keywords[:5],
                },
                "actions": {
                    "forwardTo": fwd_recipient,
                },
            }
            w_status, _, w_err = _authorized_json_request(
                "POST",
                "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules",
                ms_conn,
                clean_ws,
                body_obj=fallback_body,
            )
        if w_status in (200, 201) and existing_rule_id:
            _authorized_json_request(
                "DELETE",
                f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules/{existing_rule_id}",
                ms_conn,
                clean_ws,
            )

    if w_status in (200, 201):
        detail_msg = (
            f"Automatically configured & verified Outlook/Hotmail rule 'TermPatrol Contract Forwarding' "
            f"({len(clean_keywords)} separate keyword tags → {expected_addr})."
        )
        mark_workspace_member_forwarding_verified(
            workspace_id=clean_ws,
            email=clean_email,
            method="microsoft_rule_auto_created",
            detail=detail_msg,
        )
        invalidate_workspace_forwarding_cache(clean_ws)
        return {
            "success": True,
            "verified": True,
            "email": clean_email,
            "detail": detail_msg,
            "all_workspace_emails_verified": is_workspace_forwarding_fully_verified(clean_ws),
        }

    if w_status in (401, 403):
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": "Please approve Microsoft rule-creation permission to set up the forwarding rule automatically.",
        }

    logger.warning(f"Auto-create Microsoft rule returned {w_status}: {w_err}")
    err_hint = f" ({w_err[:160]})" if w_err else ""
    return {
        "success": False,
        "verified": False,
        "message": f"Could not auto-create rule (HTTP {w_status}{err_hint}). Please follow the 4-step visual guide above and click Verify.",
    }


def auto_create_gmail_forwarding_filter(
    workspace_id: str,
    email: str,
    query_string: str,
) -> Dict[str, Any]:
    """
    1-Click Gmail Contract Filter Provisioner (`gmail.settings.basic`):
    Once the user has added & confirmed `contracts+<workspace_id>@termpatrol.com` in Gmail
    Forwarding Settings (Steps 1–2), automatically creates the Gmail filter (`Has the words` ->
    `Forward it to` + `Never send to Spam`) and marks the email verified immediately.
    """
    from db import (
        get_oauth_connections_for_email,
        mark_workspace_member_forwarding_verified,
        is_workspace_forwarding_fully_verified,
    )

    clean_ws = (workspace_id or "").strip().lower()
    clean_email = (email or "").strip().lower()
    expected_addr = get_expected_forwarding_address(clean_ws)
    reauth_url = f"/auth/connect-member/google?workspace_id={urllib.parse.quote(clean_ws)}&email={urllib.parse.quote(clean_email)}&auto_create=1"

    oauth_conns = get_oauth_connections_for_email(clean_ws, clean_email)
    g_conn = next((c for c in oauth_conns if (c.get("provider") or "").lower() == "google"), None)
    if not g_conn:
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": f"Connect {clean_email} with Google to create your Gmail contract filter automatically.",
        }

    # 1. Confirm forwarding address is accepted in Gmail
    st_code, fwd_data, _ = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/forwardingAddresses",
        g_conn,
        clean_ws,
    )
    if st_code in (401, 403):
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": "Google filter permission needed to create your Gmail filter automatically.",
        }

    fwd_status_map: Dict[str, str] = {}
    if st_code in (200, 204) and isinstance(fwd_data, dict):
        for entry in fwd_data.get("forwardingAddresses") or []:
            f_em = (entry.get("forwardingEmail") or "").strip().lower()
            v_st = (entry.get("verificationStatus") or "").strip().lower()
            if f_em:
                fwd_status_map[f_em] = v_st

    addr_state = fwd_status_map.get(expected_addr)
    if addr_state == "pending":
        return {
            "success": False,
            "verified": False,
            "message": (
                f"Almost ready! '{expected_addr}' was added in Gmail and is awaiting confirmation. "
                f"Click the green '🔑 Approve Gmail Forwarding ↗' button in Step 2 first, then click '⚡ Auto-Create Gmail Filter'!"
            ),
        }
    if addr_state != "accepted":
        return {
            "success": False,
            "verified": False,
            "message": (
                f"Complete Step 1 & Step 2 first: add '{expected_addr}' in Gmail Forwarding Settings and click Approve in Step 2. "
                f"Once confirmed, click '⚡ Auto-Create Gmail Filter' to finish in 1 click!"
            ),
        }

    # 2. Check global autoForwarding so we can warn if Gmail's 'delete/archive Gmail's copy' is enabled
    af_status, af_payload, _ = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/autoForwarding",
        g_conn,
        clean_ws,
    )
    af_destructive_disp = ""
    if af_status in (200, 204) and isinstance(af_payload, dict):
        af_enabled = bool(af_payload.get("enabled"))
        af_addr = (af_payload.get("emailAddress") or "").strip().lower()
        af_disp = (af_payload.get("disposition") or "").strip().lower()
        if af_enabled and (af_addr == expected_addr or "termpatrol.com" in af_addr) and af_disp in ("trash", "archive"):
            af_destructive_disp = af_disp

    # 3. Check if filter already exists (and replace any filter that deletes/archives originals or uses old bare 'subscription')
    f_status, filters_payload, _ = _authorized_json_get(
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
        g_conn,
        clean_ws,
    )
    if f_status in (401, 403):
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": "Google filter permission needed to create your Gmail filter automatically.",
        }

    stale_filter_ids: List[str] = []
    has_clean_filter = False
    if f_status in (200, 204) and isinstance(filters_payload, dict):
        for flt in filters_payload.get("filter") or []:
            action = flt.get("action") or {}
            if (action.get("forward") or "").strip().lower() == expected_addr:
                add_lbls = [str(x).upper() for x in (action.get("addLabelIds") or [])]
                rem_lbls = [str(x).upper() for x in (action.get("removeLabelIds") or [])]
                q_existing = str((flt.get("criteria") or {}).get("query") or "").lower()
                is_destructive = ("TRASH" in add_lbls) or ("INBOX" in rem_lbls)
                has_legacy_bare_sub = ("subscription" in q_existing) and ("subscription agreement" not in q_existing)
                if not is_destructive and not has_legacy_bare_sub and not has_clean_filter:
                    has_clean_filter = True
                elif flt.get("id"):
                    stale_filter_ids.append(flt["id"])

    if has_clean_filter and not stale_filter_ids:
        if af_destructive_disp:
            disp_label = "deleting (moving to Trash)" if af_destructive_disp == "trash" else "archiving out of your Inbox"
            return {
                "success": False,
                "verified": False,
                "message": (
                    f"Your Gmail contract filter is ready, but Gmail's global 'Forwarding and POP/IMAP' setting is {disp_label} original emails! "
                    f"Open Gmail Settings → Forwarding and POP/IMAP, select '◉ Disable forwarding', click 'Save Changes' at the bottom of Gmail, then click Verify."
                ),
            }
        detail_msg = f"Verified active Gmail filter forwarding contracts to {expected_addr} (original emails kept in Inbox)."
        mark_workspace_member_forwarding_verified(
            workspace_id=clean_ws,
            email=clean_email,
            method="gmail_filter_verified",
            detail=detail_msg,
        )
        invalidate_workspace_forwarding_cache(clean_ws)
        return {
            "success": True,
            "verified": True,
            "email": clean_email,
            "detail": detail_msg,
            "all_workspace_emails_verified": is_workspace_forwarding_fully_verified(clean_ws),
        }

    clean_query = (
        query_string
        or '(contract OR renewal OR "service agreement" OR "subscription agreement" OR invoice) -category:social -category:forums'
    ).strip()

    if not has_clean_filter:
        c_status, _, c_err = _authorized_json_request(
            "POST",
            "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
            g_conn,
            clean_ws,
            body_obj={
                "criteria": {"query": clean_query},
                "action": {
                    "forward": expected_addr,
                    "removeLabelIds": ["SPAM"],
                },
            },
        )
    else:
        c_status, c_err = 200, ""

    if c_status in (200, 201):
        for old_fid in stale_filter_ids:
            _authorized_json_request(
                "DELETE",
                f"https://gmail.googleapis.com/gmail/v1/users/me/settings/filters/{old_fid}",
                g_conn,
                clean_ws,
            )
        if af_destructive_disp:
            disp_label = "deleting (moving to Trash)" if af_destructive_disp == "trash" else "archiving out of your Inbox"
            return {
                "success": False,
                "verified": False,
                "message": (
                    f"Created your clean Gmail contract filter, ONLY one step left: Gmail's global 'Forwarding and POP/IMAP' setting is {disp_label} original emails! "
                    f"Open Gmail Settings → Forwarding and POP/IMAP, select '◉ Disable forwarding', click 'Save Changes' at the bottom of Gmail, then click Verify."
                ),
            }
        detail_msg = f"Automatically created & verified Gmail contract filter forwarding to {expected_addr} (original emails kept in Inbox)."
        mark_workspace_member_forwarding_verified(
            workspace_id=clean_ws,
            email=clean_email,
            method="gmail_filter_auto_created",
            detail=detail_msg,
        )
        invalidate_workspace_forwarding_cache(clean_ws)
        return {
            "success": True,
            "verified": True,
            "email": clean_email,
            "detail": detail_msg,
            "all_workspace_emails_verified": is_workspace_forwarding_fully_verified(clean_ws),
        }

    if c_status in (401, 403):
        return {
            "success": False,
            "verified": False,
            "needs_oauth": True,
            "auth_url": reauth_url,
            "message": "Google filter permission needed to create your Gmail filter automatically.",
        }

    logger.warning(f"Auto-create Gmail filter returned {c_status}: {c_err}")
    return {
        "success": False,
        "verified": False,
        "message": f"Could not auto-create Gmail filter (HTTP {c_status}). Please paste the filter query manually in Step 3 and click Verify.",
    }


def _extract_gmail_confirmation_url(text_body: str, html_body: str) -> Optional[str]:
    """
    Extract the unbroken Gmail forwarding confirmation URL across any *.google.com subdomain
    (including isolated.mail.google.com, mail-settings.google.com, and mail.google.com),
    unwrapping RFC 5322 76-character line wraps in plain-text bodies and ignoring /uf- cancel links.
    """
    import html as _html

    # 1. Check HTML anchor hrefs first (never line-wrapped)
    if html_body:
        for m in re.finditer(r'href=["\'](https://[a-zA-Z0-9.\-]*google\.com/[^"\'\s<>]+)["\']', html_body, re.IGNORECASE):
            candidate = _html.unescape(m.group(1).strip())
            low = candidate.lower()
            if "/vf-" in low:
                return candidate
        for m in re.finditer(r'href=["\'](https://[a-zA-Z0-9.\-]*google\.com/[^"\'\s<>]+)["\']', html_body, re.IGNORECASE):
            candidate = _html.unescape(m.group(1).strip())
            low = candidate.lower()
            if "/uf-" not in low and "support.google.com" not in low and "accounts.google.com/TOS" not in candidate:
                return candidate

    # 2. Unwrap multi-line URLs in plain-text body (stop before cancellation section)
    if text_body:
        cutoff_idx = len(text_body)
        for cancel_marker in ("accidentally clicked", "cancel this verification", "/mail/uf-"):
            pos = text_body.lower().find(cancel_marker.lower())
            if pos != -1 and pos < cutoff_idx:
                cutoff_idx = pos
        confirm_section = text_body[:cutoff_idx]
        lines = confirm_section.splitlines()

        for i, line in enumerate(lines):
            stripped = line.strip().lstrip("<")
            url_start = stripped.find("https://")
            if url_start == -1:
                continue
            first_chunk = stripped[url_start:].rstrip(">")
            if "google.com/" not in first_chunk.lower():
                continue
            if "support.google.com" in first_chunk.lower() or "/uf-" in first_chunk.lower():
                continue

            parts = [first_chunk.split()[0].rstrip(">")]
            j = i + 1
            while j < len(lines):
                nxt = lines[j].strip().rstrip(">")
                if not nxt or " " in nxt or "\t" in nxt or nxt.lower().startswith("http") or nxt.endswith(":"):
                    break
                parts.append(nxt)
                j += 1

            full_url = "".join(parts).rstrip(".,;>")
            if "/vf-" in full_url.lower() or "isolated.mail.google.com" in full_url.lower() or "mail-settings.google.com" in full_url.lower():
                return full_url

        # Broad fallback within confirmation section
        for m in re.finditer(r"(https://[a-zA-Z0-9.\-]*google\.com/[^\s\"'<>]+)", confirm_section, re.IGNORECASE):
            cand = m.group(1).rstrip(".,;>")
            if "support.google.com" not in cand.lower() and "/uf-" not in cand.lower():
                return cand

    return None


def process_inbound_forwarding_verification_or_confirmation(
    workspace_id: str,
    payload: Dict[str, Any],
    parsed: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Inspect inbound webhook messages BEFORE contract extraction to:
    1. Capture Gmail forwarding confirmation codes/URLs (`forwarding-noreply@google.com`) so users can confirm in 1 click.
    2. Mark matching workspace member emails as `forwarding_verified = 1` when either:
       - Their unique `[TP-VERIFY-XXXXXXXX]` token arrives (returns early without creating a dummy contract), OR
       - A real forwarded email arrives from that member email (marks verified and returns None so contract ingestion proceeds).
    """
    from db import (
        get_workspace_member_forwarding_records,
        mark_workspace_member_forwarding_verified,
        save_gmail_forwarding_confirmation,
    )

    clean_ws = (workspace_id or "").strip().lower()
    if not clean_ws:
        return None

    sender = (parsed.get("sender_email") or "").strip().lower()
    subject = parsed.get("subject") or ""
    text_body = payload.get("TextBody") or ""
    html_body = payload.get("HtmlBody") or ""
    raw_text = f"{subject}\n{text_body}\n{html_body}"

    # 1. Detect Gmail Forwarding Confirmation system email
    if "forwarding-noreply@google.com" in sender or "gmail forwarding confirmation" in subject.lower():
        code_match = re.search(r"Confirmation\s+code\s*[:#]?\s*(\d{6,12})", raw_text, re.IGNORECASE)
        conf_code = code_match.group(1) if code_match else None
        conf_url = _extract_gmail_confirmation_url(text_body, html_body)

        em_match = re.search(r"Receive Mail from\s+([a-zA-Z0-9_.+\-]+@[a-zA-Z0-9\-]+\.[a-zA-Z0-9\-.]+)", subject, re.IGNORECASE)
        if not em_match:
            em_match = re.search(r"([a-zA-Z0-9_.+\-]+@[a-zA-Z0-9\-]+\.[a-zA-Z0-9\-.]+)\s+has requested to automatically forward", raw_text, re.IGNORECASE)
        target_gmail = em_match.group(1).strip().lower() if em_match else None

        saved = save_gmail_forwarding_confirmation(
            workspace_id=clean_ws,
            target_email=target_gmail,
            confirmation_code=conf_code,
            confirmation_url=conf_url,
        )
        logger.info(
            f"Captured Gmail forwarding confirmation for workspace {clean_ws} "
            f"(email={target_gmail}, code={conf_code}, url_prefix={(conf_url or '')[:65]}, saved={saved})"
        )
        return {
            "status": "gmail_confirmation_captured",
            "workspace_id": clean_ws,
            "target_email": target_gmail,
            "confirmation_code_captured": bool(conf_code),
            "confirmation_url_captured": bool(conf_url),
        }

    # 2. Check against workspace member verification tokens & addresses
    member_records = get_workspace_member_forwarding_records(clean_ws)
    if not member_records:
        return None

    # Gather forwarding header hints if present in Postmark payload
    header_blobs: List[str] = [sender]
    for h in payload.get("Headers") or []:
        if isinstance(h, dict):
            h_name = (h.get("Name") or "").lower()
            if h_name in ("x-forwarded-for", "x-forwarded-to", "resent-from", "x-original-sender", "return-path"):
                header_blobs.append(str(h.get("Value") or "").lower())
    headers_combined = " ".join(header_blobs)

    is_test_probe = "TP-VERIFY-" in raw_text.upper()
    matched_emails: List[str] = []

    for rec in member_records:
        m_email = (rec.get("email") or "").strip().lower()
        m_tok = (rec.get("forwarding_verification_token") or "").strip().upper()
        if m_tok and m_tok in raw_text.upper():
            mark_workspace_member_forwarding_verified(
                workspace_id=clean_ws,
                email=m_email,
                method="inbound_webhook_verified",
                detail=f"Inbound test email [{m_tok}] received at {get_expected_forwarding_address(clean_ws)}.",
            )
            matched_emails.append(m_email)
        elif m_email and (m_email == sender or m_email in headers_combined):
            if not rec.get("forwarding_verified"):
                mark_workspace_member_forwarding_verified(
                    workspace_id=clean_ws,
                    email=m_email,
                    method="inbound_webhook_verified",
                    detail=f"Inbound forwarded email received from {m_email} at {get_expected_forwarding_address(clean_ws)}.",
                )
            matched_emails.append(m_email)

    if is_test_probe:
        return {
            "status": "forwarding_verified",
            "workspace_id": clean_ws,
            "verified_emails": matched_emails,
        }

    return None
