"""
Stripe Billing Integration Service for TermPatrol.
Supports Test Sandbox & Live modes via STRIPE_SECRET_KEY, STRIPE_PUBLISHABLE_KEY, and STRIPE_WEBHOOK_SECRET.
"""

import os
import logging
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timezone

import stripe

logger = logging.getLogger("termpatrol.stripe")


def is_stripe_configured() -> bool:
    """Return True if STRIPE_SECRET_KEY is configured."""
    return bool((os.environ.get("STRIPE_SECRET_KEY") or "").strip())


def is_stripe_test_mode() -> bool:
    """Return True if using a Stripe sk_test_ sandbox key."""
    key = (os.environ.get("STRIPE_SECRET_KEY") or "").strip()
    return key.startswith("sk_test_") or key.startswith("rk_test_")


def _init_stripe() -> str:
    key = (os.environ.get("STRIPE_SECRET_KEY") or "").strip()
    stripe.api_key = key
    return key


def get_or_create_stripe_customer(user_email: str, full_name: str = "") -> Optional[str]:
    """Retrieve existing Stripe Customer ID for user_email or create a new Stripe Customer."""
    from db import get_user_stripe_info, save_user_stripe_ids

    clean_email = (user_email or "").strip().lower()
    if not clean_email or not is_stripe_configured():
        return None

    _init_stripe()
    info = get_user_stripe_info(clean_email)
    existing_cid = (info.get("stripe_customer_id") or "").strip()
    if existing_cid:
        try:
            cust = stripe.Customer.retrieve(existing_cid)
            if not getattr(cust, "deleted", False):
                return existing_cid
        except Exception:
            pass

    try:
        search = stripe.Customer.list(email=clean_email, limit=1)
        if search and search.data:
            cid = search.data[0].id
            save_user_stripe_ids(clean_email, stripe_customer_id=cid)
            return cid
    except Exception as list_err:
        logger.warning(f"Stripe customer lookup notice for {clean_email}: {list_err}")

    try:
        cust = stripe.Customer.create(
            email=clean_email,
            name=(full_name or clean_email.split("@")[0]).strip(),
            metadata={"user_email": clean_email, "source": "termpatrol"},
        )
        save_user_stripe_ids(clean_email, stripe_customer_id=cust.id)
        return cust.id
    except Exception as create_err:
        logger.error(f"Stripe customer creation failed for {clean_email}: {create_err}")
        return None


def create_pro_checkout_session(
    user_email: str,
    full_name: str,
    success_url: str,
    cancel_url: str,
    price_usd: Optional[float] = None,
    billing_cycle: str = "monthly",
    trial_end_ts: Optional[int] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Create a Stripe Checkout Session (subscription mode) for TermPatrol Pro.
    When trial_end_ts is supplied (rejoining after cancellation), the new subscription
    takes effect at the next billing cycle with $0 charged today.
    Returns (checkout_url, error_message).
    """
    if not is_stripe_configured():
        return None, "Stripe is not configured yet (missing STRIPE_SECRET_KEY)."

    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return None, "User email is required for Stripe Checkout."

    _init_stripe()
    customer_id = get_or_create_stripe_customer(clean_email, full_name=full_name)
    if not customer_id:
        return None, "Could not initialize Stripe customer profile."

    amount_usd = float(price_usd) if price_usd is not None and float(price_usd) > 0 else 49.00
    unit_amount_cents = int(round(amount_usd * 100))
    interval = "year" if str(billing_cycle or "").lower() == "annual" else "month"

    # Use pre-configured STRIPE_PRO_PRICE_ID only when using standard $49/mo pricing
    env_price_id = (os.environ.get("STRIPE_PRO_PRICE_ID") or "").strip()
    if env_price_id and abs(amount_usd - 49.00) < 0.01 and interval == "month":
        line_items = [{"price": env_price_id, "quantity": 1}]
    else:
        line_items = [{
            "price_data": {
                "currency": "usd",
                "unit_amount": unit_amount_cents,
                "recurring": {"interval": interval},
                "product_data": {
                    "name": "TermPatrol Pro Plan",
                    "description": "Unlimited vendor contracts, certified mail cancellation instructions, and automated renewal alerts.",
                },
            },
            "quantity": 1,
        }]

    now_ts = int(datetime.now(timezone.utc).timestamp())
    is_rejoin_next_cycle = bool(trial_end_ts and int(trial_end_ts) > now_ts + 120)
    sub_data: Dict[str, Any] = {
        "metadata": {
            "user_email": clean_email,
            "plan_tier": "pro",
            "rejoin": "1" if is_rejoin_next_cycle else "0",
        }
    }
    sess_meta: Dict[str, Any] = {
        "user_email": clean_email,
        "plan_tier": "pro",
        "amount_usd": f"{amount_usd:.2f}",
        "rejoin": "1" if is_rejoin_next_cycle else "0",
    }
    if is_rejoin_next_cycle:
        sub_data["trial_end"] = int(trial_end_ts)
        sess_meta["next_cycle_start"] = str(int(trial_end_ts))

    try:
        sess = stripe.checkout.Session.create(
            mode="subscription",
            customer=customer_id,
            line_items=line_items,
            success_url=success_url,
            cancel_url=cancel_url,
            allow_promotion_codes=True,
            metadata=sess_meta,
            subscription_data=sub_data,
        )
        return sess.url, None
    except Exception as e:
        logger.error(f"Stripe Checkout session creation failed for {clean_email}: {e}")
        return None, str(e)


def verify_and_activate_checkout_session(
    session_id: str,
    expected_email: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verify a completed Stripe Checkout Session, save subscription ID, record payment idempotently,
    and activate Pro on the user's account.
    """
    from db import (
        save_user_stripe_ids,
        record_stripe_payment_idempotent,
        get_user_by_stripe_customer_id,
    )

    if not is_stripe_configured() or not session_id:
        return {"ok": False, "error": "Stripe not configured or missing session_id."}

    _init_stripe()
    try:
        sess = stripe.checkout.Session.retrieve(
            session_id,
            expand=["subscription", "invoice", "invoice.payment_intent"],
        )
    except Exception as e:
        logger.error(f"Failed retrieving Stripe session {session_id}: {e}")
        return {"ok": False, "error": str(e)}

    if sess.payment_status not in ("paid", "no_payment_required") and sess.status != "complete":
        return {"ok": False, "error": f"Checkout session not paid (status={sess.status}, payment_status={sess.payment_status})."}

    raw_meta = getattr(sess, "metadata", None)
    meta = raw_meta.to_dict() if hasattr(raw_meta, "to_dict") else (dict(raw_meta) if isinstance(raw_meta, dict) else {})
    customer_id = sess.customer if isinstance(sess.customer, str) else getattr(sess.customer, "id", None)
    user_email = (
        expected_email
        or meta.get("user_email")
        or (sess.customer_details.email if getattr(sess, "customer_details", None) else None)
        or (get_user_by_stripe_customer_id(customer_id) if customer_id else None)
        or ""
    ).strip().lower()

    if not user_email:
        return {"ok": False, "error": "Could not resolve user email from Stripe session."}

    sub_obj = sess.subscription
    sub_id = sub_obj if isinstance(sub_obj, str) else getattr(sub_obj, "id", None)
    save_user_stripe_ids(user_email, stripe_customer_id=customer_id, stripe_subscription_id=sub_id)

    amount_total_cents = getattr(sess, "amount_total", None)
    amount_usd = float(amount_total_cents) / 100.0 if amount_total_cents is not None else float(meta.get("amount_usd") or 49.00)
    is_rejoin = meta.get("rejoin") == "1"

    # If rejoining for the next billing cycle, cancel any prior cancel-at-period-end subscription
    # so only the new rejoined subscription remains active in Stripe.
    if is_rejoin and customer_id and sub_id:
        try:
            old_subs = stripe.Subscription.list(customer=customer_id, status="all", limit=20)
            for os_sub in (old_subs.data or []):
                if os_sub.id != sub_id and os_sub.status in ("active", "trialing"):
                    stripe.Subscription.cancel(os_sub.id)
        except Exception as cleanup_err:
            logger.warning(f"Old subscription cleanup notice on rejoin for {user_email}: {cleanup_err}")

    inv_obj = sess.invoice
    inv_id = inv_obj if isinstance(inv_obj, str) else getattr(inv_obj, "id", None)
    inv_num = getattr(inv_obj, "number", None) if not isinstance(inv_obj, str) else None
    pi_id = None
    if inv_obj and not isinstance(inv_obj, str):
        pi = getattr(inv_obj, "payment_intent", None)
        pi_id = pi if isinstance(pi, str) else getattr(pi, "id", None)

    if is_rejoin and amount_usd == 0.0:
        from db import reactivate_rejoined_pro_user
        next_ts = meta.get("next_cycle_start")
        next_ymd = None
        if next_ts:
            try:
                next_ymd = datetime.fromtimestamp(int(next_ts), tz=timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                next_ymd = None
        configured_rate = float(meta.get("amount_usd") or 49.00)
        reactivate_rejoined_pro_user(user_email, custom_monthly_price=configured_rate, next_billing_ymd=next_ymd)
    else:
        payment_method_label = "Card on file"
        record_stripe_payment_idempotent(
            user_email=user_email,
            amount_usd=amount_usd,
            plan_tier="pro",
            payment_status="paid",
            payment_method=payment_method_label,
            invoice_number=inv_num,
            stripe_checkout_session_id=sess.id,
            stripe_invoice_id=inv_id,
            stripe_payment_intent_id=pi_id,
            notes="Stripe Checkout Pro subscription",
        )
    sync_user_card_from_stripe(user_email)
    return {
        "ok": True,
        "user_email": user_email,
        "amount_usd": amount_usd,
        "rejoin": is_rejoin,
        "customer_id": customer_id,
        "subscription_id": sub_id,
    }


def create_customer_portal_session(user_email: str, return_url: str) -> Tuple[Optional[str], Optional[str]]:
    """Create a Stripe Billing Portal session so the user can manage cards, invoices, or cancel."""
    from db import get_user_stripe_info

    if not is_stripe_configured():
        return None, "Stripe is not configured."

    clean_email = (user_email or "").strip().lower()
    info = get_user_stripe_info(clean_email)
    cid = (info.get("stripe_customer_id") or "").strip()
    if not cid:
        return None, "No Stripe customer record found for this account yet."

    _init_stripe()
    try:
        portal = stripe.billing_portal.Session.create(customer=cid, return_url=return_url)
        return portal.url, None
    except Exception as e:
        logger.error(f"Stripe Portal error for {clean_email}: {e}")
        return None, str(e)


def cancel_user_stripe_subscription(user_email: str, at_period_end: bool = True) -> Dict[str, Any]:
    """
    Cancel all active Stripe subscriptions for user_email.
    By default (at_period_end=True), sets cancel_at_period_end=True so the user keeps
    Pro access until current_period_end and Stripe Portal shows 'Cancels on <date>' instead of 'Active'.
    """
    from db import get_user_stripe_info, save_user_stripe_ids

    if not is_stripe_configured():
        return {"ok": False, "cancelled_count": 0, "period_end_ymd": None}

    clean_email = (user_email or "").strip().lower()
    info = get_user_stripe_info(clean_email) or {}
    cid = (info.get("stripe_customer_id") or "").strip()
    sub_id = (info.get("stripe_subscription_id") or "").strip()

    _init_stripe()
    if not cid and clean_email:
        try:
            search = stripe.Customer.list(email=clean_email, limit=1)
            if search and search.data:
                cid = search.data[0].id
                save_user_stripe_ids(clean_email, stripe_customer_id=cid)
        except Exception:
            pass

    sub_ids_to_cancel = []
    if cid:
        try:
            subs = stripe.Subscription.list(customer=cid, status="all", limit=20)
            for s in (subs.data or []):
                if s.status in ("active", "trialing"):
                    sub_ids_to_cancel.append(s.id)
        except Exception as list_err:
            logger.warning(f"Stripe subscription list notice for {clean_email}: {list_err}")

    if sub_id and sub_id not in sub_ids_to_cancel:
        sub_ids_to_cancel.append(sub_id)

    latest_period_end_ts: Optional[int] = None
    cancelled_count = 0
    for sid in sub_ids_to_cancel:
        try:
            if at_period_end:
                mod = stripe.Subscription.modify(sid, cancel_at_period_end=True)
                pe = getattr(mod, "current_period_end", None)
                if not pe and getattr(mod, "items", None) and getattr(mod.items, "data", None):
                    pe = getattr(mod.items.data[0], "current_period_end", None)
                if pe and (latest_period_end_ts is None or int(pe) > latest_period_end_ts):
                    latest_period_end_ts = int(pe)
            else:
                stripe.Subscription.cancel(sid)
            cancelled_count += 1
        except Exception as e:
            logger.warning(f"Stripe subscription cancellation notice ({sid}) for {clean_email}: {e}")

    if not at_period_end:
        save_user_stripe_ids(clean_email, stripe_subscription_id="")

    period_end_ymd = None
    if latest_period_end_ts:
        period_end_ymd = datetime.fromtimestamp(latest_period_end_ts, tz=timezone.utc).strftime("%Y-%m-%d")

    return {"ok": cancelled_count > 0, "cancelled_count": cancelled_count, "period_end_ymd": period_end_ymd}


def process_stripe_webhook(payload_bytes: bytes, sig_header: str) -> Tuple[int, Dict[str, Any]]:
    """Verify and process incoming Stripe webhook events."""
    from db import (
        get_user_by_stripe_customer_id,
        save_user_stripe_ids,
        record_stripe_payment_idempotent,
        set_user_plan,
        update_user_billing_status,
    )

    if not is_stripe_configured():
        return 400, {"error": "Stripe not configured"}

    _init_stripe()
    wh_secret = (os.environ.get("STRIPE_WEBHOOK_SECRET") or "").strip()
    try:
        if wh_secret:
            event = stripe.Webhook.construct_event(payload_bytes, sig_header, wh_secret)
        else:
            import json
            event = stripe.Event.construct_from(json.loads(payload_bytes.decode("utf-8")), stripe.api_key)
    except Exception as e:
        logger.warning(f"Stripe webhook signature/parse failed: {e}")
        return 400, {"error": str(e)}

    etype = event.get("type")
    obj = (event.get("data") or {}).get("object") or {}
    logger.info(f"Stripe webhook received: {etype}")

    if etype == "checkout.session.completed":
        sess_id = obj.get("id")
        if sess_id:
            verify_and_activate_checkout_session(sess_id)
    elif etype in ("invoice.paid", "invoice.payment_succeeded"):
        cid = obj.get("customer")
        user_email = (obj.get("customer_email") or get_user_by_stripe_customer_id(cid) or "").strip().lower()
        if user_email:
            amt_cents = obj.get("amount_paid") or obj.get("amount_due") or 4900
            amt_usd = float(amt_cents) / 100.0
            sub_id = obj.get("subscription")
            if cid or sub_id:
                save_user_stripe_ids(user_email, stripe_customer_id=cid, stripe_subscription_id=sub_id)
            if amt_usd > 0:
                record_stripe_payment_idempotent(
                    user_email=user_email,
                    amount_usd=amt_usd,
                    plan_tier="pro",
                    payment_status="paid",
                    payment_method="Stripe (Test Sandbox)" if is_stripe_test_mode() else "Stripe Card",
                    invoice_number=obj.get("number"),
                    stripe_invoice_id=obj.get("id"),
                    stripe_payment_intent_id=obj.get("payment_intent"),
                    notes="Stripe recurring subscription invoice",
                )
    elif etype == "invoice.payment_failed":
        cid = obj.get("customer")
        user_email = (obj.get("customer_email") or get_user_by_stripe_customer_id(cid) or "").strip().lower()
        if user_email:
            amt_due = float(obj.get("amount_due") or 0) / 100.0
            err_msg = (
                (obj.get("last_finalization_error") or {}).get("message")
                or "Stripe recurring invoice payment failed."
            )
            from db import record_failed_charge_for_user
            record_failed_charge_for_user(
                user_email=user_email,
                amount_usd=amt_due if amt_due > 0 else None,
                error_msg=err_msg,
                record_ledger=True,
            )
    elif etype == "customer.subscription.updated":
        cid = obj.get("customer")
        user_email = (get_user_by_stripe_customer_id(cid) or "").strip().lower()
        if user_email:
            if obj.get("cancel_at_period_end"):
                pe = obj.get("current_period_end")
                pe_ymd = datetime.fromtimestamp(int(pe), tz=timezone.utc).strftime("%Y-%m-%d") if pe else None
                from db import schedule_user_downgrade_at_period_end
                schedule_user_downgrade_at_period_end(user_email, period_end_ymd=pe_ymd)
            elif obj.get("status") == "active":
                update_user_billing_status(user_email, "active")
    elif etype == "customer.subscription.deleted":
        cid = obj.get("customer")
        user_email = (get_user_by_stripe_customer_id(cid) or "").strip().lower()
        if user_email:
            save_user_stripe_ids(user_email, stripe_subscription_id="")
            set_user_plan(user_email, "free", record_payment=False)
    elif etype in ("payment_method.detached", "payment_method.attached", "customer.updated"):
        cid = obj.get("customer") if etype != "customer.updated" else obj.get("id")
        if not cid and etype == "payment_method.detached":
            prev_attrs = (event.get("data") or {}).get("previous_attributes") or {}
            cid = prev_attrs.get("customer")
        if cid:
            user_email = (get_user_by_stripe_customer_id(cid) or "").strip().lower()
            if user_email:
                sync_user_card_from_stripe(user_email)

    return 200, {"received": True, "type": etype}


def _format_card_summary(card_obj: Any) -> str:
    """Format a Stripe Card object into 'Card on file (Brand •••• Last4, exp MM/YY)'."""
    if not card_obj:
        return "Card on file"
    brand = str(getattr(card_obj, "brand", "Card") or "Card").title()
    last4 = str(getattr(card_obj, "last4", "") or "")
    exp_m = int(getattr(card_obj, "exp_month", 0) or 0)
    exp_y = int(getattr(card_obj, "exp_year", 0) or 0)
    if last4 and exp_m and exp_y:
        return f"Card on file ({brand} •••• {last4}, exp {exp_m:02d}/{exp_y % 100:02d})"
    if last4:
        return f"Card on file ({brand} •••• {last4})"
    return "Card on file"


def sync_user_card_from_stripe(user_email: str) -> Dict[str, Any]:
    """
    Query Stripe for the user's current default / attached credit card.
    If all cards were removed in Stripe Customer Portal, clears local payment_method_summary
    and stripe_payment_method_id so the UI shows 'No card on file'.
    """
    from db import get_user_stripe_info, save_user_stripe_ids, update_user_payment_method_summary

    clean_email = (user_email or "").strip().lower()
    if not clean_email or not is_stripe_configured():
        return {"synced": False}

    info = get_user_stripe_info(clean_email) or {}
    cid = (info.get("stripe_customer_id") or "").strip()
    if not cid:
        return {"synced": False, "has_card": False}

    _init_stripe()
    try:
        cust = stripe.Customer.retrieve(cid)
        if getattr(cust, "deleted", False):
            save_user_stripe_ids(clean_email, stripe_customer_id="", stripe_payment_method_id="")
            update_user_payment_method_summary(clean_email, None)
            return {"synced": True, "has_card": False}

        inv_set = getattr(cust, "invoice_settings", None)
        default_pm = getattr(inv_set, "default_payment_method", None) if inv_set else None
        pm_id = default_pm if isinstance(default_pm, str) else getattr(default_pm, "id", None)

        pm_obj = None
        if pm_id:
            try:
                pm_obj = stripe.PaymentMethod.retrieve(pm_id)
                if getattr(pm_obj, "customer", None) != cid:
                    pm_id = None
                    pm_obj = None
            except Exception:
                pm_id = None
                pm_obj = None

        if not pm_id:
            pms = stripe.PaymentMethod.list(customer=cid, type="card", limit=5)
            if pms and pms.data:
                pm_obj = pms.data[0]
                pm_id = pm_obj.id

        if pm_id and pm_obj:
            summary = _format_card_summary(getattr(pm_obj, "card", None))
            save_user_stripe_ids(clean_email, stripe_payment_method_id=pm_id)
            update_user_payment_method_summary(clean_email, summary)
            return {"synced": True, "has_card": True, "payment_method_id": pm_id, "summary": summary}
        else:
            save_user_stripe_ids(clean_email, stripe_payment_method_id="")
            update_user_payment_method_summary(clean_email, None)
            return {"synced": True, "has_card": False}
    except Exception as e:
        logger.warning(f"Stripe card sync notice for {clean_email}: {e}")
        return {"synced": False, "error": str(e)}


def _get_or_create_pro_product_id() -> str:
    """Find or create the TermPatrol Pro Plan Stripe Product."""
    _init_stripe()
    try:
        prods = stripe.Product.list(active=True, limit=20)
        for p in (prods.data or []):
            if (p.metadata or {}).get("app") == "termpatrol_pro" or "TermPatrol Pro" in (p.name or ""):
                return p.id
    except Exception:
        pass
    prod = stripe.Product.create(
        name="TermPatrol Pro Plan",
        description="Unlimited vendor contracts, certified mail cancellation instructions, and automated renewal alerts.",
        metadata={"app": "termpatrol_pro"},
    )
    return prod.id


def upgrade_with_saved_stripe_card(
    user_email: str,
    price_usd: Optional[float] = None,
    billing_cycle: str = "monthly",
) -> Dict[str, Any]:
    """
    Upgrade a user to Pro immediately using their default saved Stripe card on file
    without prompting them to re-enter credit card details.
    """
    from db import get_user_stripe_info, save_user_stripe_ids, record_stripe_payment_idempotent

    clean_email = (user_email or "").strip().lower()
    if not clean_email or not is_stripe_configured():
        return {"ok": False, "error": "Stripe is not configured."}

    sync_res = sync_user_card_from_stripe(clean_email)
    if not sync_res.get("has_card"):
        return {"ok": False, "no_card": True, "error": "No default credit card on file in Stripe."}

    info = get_user_stripe_info(clean_email) or {}
    cid = (info.get("stripe_customer_id") or "").strip()
    pm_id = sync_res.get("payment_method_id") or (info.get("stripe_payment_method_id") or "").strip()
    if not cid or not pm_id:
        return {"ok": False, "no_card": True, "error": "Missing Stripe customer or payment method."}

    _init_stripe()
    amount_usd = float(price_usd) if price_usd is not None and float(price_usd) > 0 else 49.00
    unit_amount_cents = int(round(amount_usd * 100))
    interval = "year" if str(billing_cycle or "").lower() == "annual" else "month"

    try:
        stripe.Customer.modify(cid, invoice_settings={"default_payment_method": pm_id})
        env_price_id = (os.environ.get("STRIPE_PRO_PRICE_ID") or "").strip()
        if env_price_id and abs(amount_usd - 49.00) < 0.01 and interval == "month":
            items = [{"price": env_price_id, "quantity": 1}]
        else:
            prod_id = _get_or_create_pro_product_id()
            items = [{
                "price_data": {
                    "currency": "usd",
                    "unit_amount": unit_amount_cents,
                    "recurring": {"interval": interval},
                    "product": prod_id,
                },
                "quantity": 1,
            }]

        sub = stripe.Subscription.create(
            customer=cid,
            items=items,
            default_payment_method=pm_id,
            payment_behavior="error_if_incomplete",
            expand=["latest_invoice.payment_intent"],
            metadata={"user_email": clean_email, "plan_tier": "pro"},
        )
        save_user_stripe_ids(clean_email, stripe_customer_id=cid, stripe_subscription_id=sub.id)

        inv_obj = getattr(sub, "latest_invoice", None)
        inv_id = inv_obj if isinstance(inv_obj, str) else getattr(inv_obj, "id", None)
        inv_num = getattr(inv_obj, "number", None) if inv_obj and not isinstance(inv_obj, str) else None
        pi_obj = getattr(inv_obj, "payment_intent", None) if inv_obj and not isinstance(inv_obj, str) else None
        pi_id = pi_obj if isinstance(pi_obj, str) else getattr(pi_obj, "id", None)

        card_summary = sync_res.get("summary") or "Card on file"
        record_stripe_payment_idempotent(
            user_email=clean_email,
            amount_usd=amount_usd,
            plan_tier="pro",
            payment_status="paid",
            payment_method=card_summary,
            invoice_number=inv_num,
            stripe_invoice_id=inv_id,
            stripe_payment_intent_id=pi_id,
            notes="Stripe Pro subscription (default card on file)",
        )
        return {"ok": True, "amount_usd": amount_usd, "subscription_id": sub.id, "card_summary": card_summary}
    except Exception as e:
        logger.error(f"Stripe saved-card upgrade failed for {clean_email}: {e}")
        return {"ok": False, "error": str(e)}


def create_card_setup_intent(user_email: str, full_name: str = "") -> Dict[str, Any]:
    """
    Create a Stripe SetupIntent for validating & saving a credit card on file via Stripe Elements.
    """
    if not is_stripe_configured():
        return {"ok": False, "error": "Stripe is not configured on this server."}

    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return {"ok": False, "error": "User email is required."}

    _init_stripe()
    customer_id = get_or_create_stripe_customer(clean_email, full_name=full_name)
    if not customer_id:
        return {"ok": False, "error": "Could not create or retrieve Stripe customer."}

    try:
        si = stripe.SetupIntent.create(
            customer=customer_id,
            automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
            usage="off_session",
            metadata={"user_email": clean_email},
        )
        return {"ok": True, "client_secret": si.client_secret, "setup_intent_id": si.id, "customer_id": customer_id}
    except Exception as e:
        logger.error(f"Stripe SetupIntent creation failed for {clean_email}: {e}")
        return {"ok": False, "error": str(e)}


def finalize_validated_card_on_file(
    user_email: str,
    setup_intent_id: Optional[str] = None,
    payment_method_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verify with Stripe API that SetupIntent succeeded, attach PaymentMethod as customer default,
    and return formatted card summary (e.g. 'Card on file (Visa •••• 4242, exp 12/28)').
    """
    from db import get_user_stripe_info, save_user_stripe_ids

    if not is_stripe_configured():
        return {"ok": False, "error": "Stripe is not configured."}

    clean_email = (user_email or "").strip().lower()
    _init_stripe()
    try:
        pm_id = payment_method_id
        customer_id = (get_user_stripe_info(clean_email) or {}).get("stripe_customer_id")
        if setup_intent_id:
            si = stripe.SetupIntent.retrieve(setup_intent_id, expand=["payment_method"])
            if si.status != "succeeded":
                return {"ok": False, "error": f"Stripe card validation did not succeed (status={si.status})."}
            if si.customer:
                customer_id = si.customer if isinstance(si.customer, str) else si.customer.id
            if si.payment_method:
                pm_obj = si.payment_method
                pm_id = pm_obj if isinstance(pm_obj, str) else pm_obj.id
            else:
                pm_obj = None
        else:
            pm_obj = None

        if not pm_id:
            return {"ok": False, "error": "Missing Stripe payment method ID."}

        if not pm_obj or isinstance(pm_obj, str):
            pm_obj = stripe.PaymentMethod.retrieve(pm_id)

        if customer_id:
            try:
                if not getattr(pm_obj, "customer", None):
                    stripe.PaymentMethod.attach(pm_id, customer=customer_id)
                stripe.Customer.modify(customer_id, invoice_settings={"default_payment_method": pm_id})
            except Exception as att_err:
                logger.warning(f"Stripe default payment method attach notice: {att_err}")

        save_user_stripe_ids(clean_email, stripe_customer_id=customer_id, stripe_payment_method_id=pm_id)

        card = getattr(pm_obj, "card", None)
        if card:
            brand = str(getattr(card, "brand", "Card") or "Card").title()
            last4 = str(getattr(card, "last4", "") or "")
            exp_m = int(getattr(card, "exp_month", 0) or 0)
            exp_y = int(getattr(card, "exp_year", 0) or 0)
            summary = f"Card on file ({brand} •••• {last4}, exp {exp_m:02d}/{exp_y % 100:02d})" if last4 else "Card on file"
        else:
            summary = "Card on file"

        return {"ok": True, "summary": summary, "payment_method_id": pm_id, "customer_id": customer_id}
    except Exception as e:
        logger.error(f"Stripe card verification error for {clean_email}: {e}")
        return {"ok": False, "error": str(e)}


def charge_customer_card_off_session(
    user_email: str,
    amount_usd: float,
    description: str = "TermPatrol Pro Plan Subscription",
) -> Dict[str, Any]:
    """
    Create and confirm a Stripe PaymentIntent using the user's saved Stripe Customer & Card on file
    so admin-triggered payments appear in Stripe Dashboard -> Payments.
    """
    from db import get_user_stripe_info, save_user_stripe_ids

    if not is_stripe_configured():
        return {"ok": False, "skipped": True, "error": "Stripe is not configured."}

    clean_email = (user_email or "").strip().lower()
    if not clean_email or amount_usd <= 0:
        return {"ok": False, "skipped": True, "error": "Invalid user or amount."}

    _init_stripe()
    info = get_user_stripe_info(clean_email) or {}
    cid = (info.get("stripe_customer_id") or "").strip()
    pm_id = (info.get("stripe_payment_method_id") or "").strip()

    if not cid:
        try:
            search = stripe.Customer.list(email=clean_email, limit=1)
            if search and search.data:
                cid = search.data[0].id
                save_user_stripe_ids(clean_email, stripe_customer_id=cid)
        except Exception:
            pass

    if not cid:
        return {"ok": False, "no_card": True, "error": "No Stripe customer/card on file for this user."}

    if not pm_id:
        try:
            cust = stripe.Customer.retrieve(cid)
            inv_set = getattr(cust, "invoice_settings", None)
            default_pm = getattr(inv_set, "default_payment_method", None) if inv_set else None
            if default_pm:
                pm_id = default_pm if isinstance(default_pm, str) else default_pm.id
            else:
                pms = stripe.PaymentMethod.list(customer=cid, type="card", limit=1)
                if pms and pms.data:
                    pm_id = pms.data[0].id
            if pm_id:
                save_user_stripe_ids(clean_email, stripe_payment_method_id=pm_id)
        except Exception as pm_err:
            logger.warning(f"Stripe PM lookup notice for {clean_email}: {pm_err}")

    if not pm_id:
        return {"ok": False, "no_card": True, "error": "No saved credit card on file in Stripe for this user."}

    try:
        pi = stripe.PaymentIntent.create(
            amount=int(round(float(amount_usd) * 100)),
            currency="usd",
            customer=cid,
            payment_method=pm_id,
            off_session=True,
            confirm=True,
            description=description,
            metadata={"user_email": clean_email, "source": "termpatrol_admin"},
        )
        return {
            "ok": True,
            "payment_intent_id": pi.id,
            "status": pi.status,
            "customer_id": cid,
            "payment_method_id": pm_id,
        }
    except Exception as e:
        logger.error(f"Stripe off-session charge failed for {clean_email}: {e}")
        return {"ok": False, "error": str(e)}
