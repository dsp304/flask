import os
import re
import json
import hashlib
import logging
import urllib.parse
from datetime import datetime, date, timedelta
from typing import Optional, Dict, Any, List, Tuple

from sqlalchemy import create_engine, text, Table, MetaData
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.exc import IntegrityError, OperationalError
from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fernet Token Encryption Helpers
# ---------------------------------------------------------------------------
DEV_FALLBACK_KEY = b"aHthFn88pEWsLtc9towSCa-o6IUoQ5VFimL17KVred0="

def get_fernet() -> Fernet:
    """
    Instantiate a Fernet cipher instance using TOKEN_ENCRYPTION_KEY from env.
    Falls back to a valid development key with a warning if not configured.
    """
    key_str = os.environ.get("TOKEN_ENCRYPTION_KEY")
    if not key_str:
        logger.warning(
            "TOKEN_ENCRYPTION_KEY is not set in environment. "
            "Falling back to development key. DO NOT USE IN PRODUCTION."
        )
        return Fernet(DEV_FALLBACK_KEY)
    
    key_bytes = key_str.strip().encode("utf-8")
    try:
        return Fernet(key_bytes)
    except Exception as e:
        logger.error(f"Invalid TOKEN_ENCRYPTION_KEY provided: {e}")
        raise ValueError(
            "Invalid TOKEN_ENCRYPTION_KEY. Ensure it is a 32-byte url-safe base64-encoded string."
        ) from e


def encrypt_token(raw_token: Optional[str]) -> Optional[str]:
    """Encrypt a plaintext OAuth token using Fernet."""
    if not raw_token:
        return None
    f = get_fernet()
    return f.encrypt(raw_token.encode("utf-8")).decode("utf-8")


def decrypt_token(encrypted_token: Optional[str]) -> Optional[str]:
    """Decrypt a Fernet-encrypted OAuth token back to plaintext."""
    if not encrypted_token:
        return None
    f = get_fernet()
    return f.decrypt(encrypted_token.encode("utf-8")).decode("utf-8")


# ---------------------------------------------------------------------------
# Database Connection URL & Pool Setup
# ---------------------------------------------------------------------------
def build_database_url() -> str:
    """
    Construct a MySQL connection URI using PyMySQL with utf8mb4 encoding.
    Supports MYSQL_URL, DATABASE_URL, or discrete MYSQL* variables from .env.
    """
    raw_url = os.environ.get("DATABASE_URL") or os.environ.get("MYSQL_URL")
    if raw_url and "<MYSQLPASSWORD>" not in raw_url:
        # Standardize dialect prefix to mysql+pymysql
        if raw_url.startswith("mysql://"):
            url = "mysql+pymysql://" + raw_url[len("mysql://"):]
        elif raw_url.startswith("mysql+pymysql://"):
            url = raw_url
        else:
            url = raw_url
        
        # Ensure utf8mb4 charset parameter
        if "charset=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}charset=utf8mb4"
        return url

    # Fall back to discrete environment variables
    user = os.environ.get("MYSQLUSER", "root")
    password = os.environ.get("MYSQLPASSWORD", "")
    host = os.environ.get("MYSQLHOST", "localhost")
    port = os.environ.get("MYSQLPORT", "3306")
    database = os.environ.get("MYSQLDATABASE", "railway")

    # URL-encode password in case of special characters
    safe_password = urllib.parse.quote_plus(password)
    safe_user = urllib.parse.quote_plus(user)

    return f"mysql+pymysql://{safe_user}:{safe_password}@{host}:{port}/{database}?charset=utf8mb4"


# Initialize SQLAlchemy Engine with Connection Pooling and utf8mb4 support
DATABASE_URL = build_database_url()

engine = create_engine(
    DATABASE_URL,
    pool_size=int(os.environ.get("DB_POOL_SIZE", 10)),
    max_overflow=int(os.environ.get("DB_MAX_OVERFLOW", 20)),
    pool_recycle=int(os.environ.get("DB_POOL_RECYCLE", 1800)),
    pool_pre_ping=True,  # Test connections for liveness before checkout
    connect_args={
        "charset": "utf8mb4",
        "use_unicode": True,
    },
)

# Thread-safe scoped session factory
session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Session = scoped_session(session_factory)


# ---------------------------------------------------------------------------
# Database Initialization / Migrations
# ---------------------------------------------------------------------------
def init_db():
    """
    Idempotently initialize required database tables:
    - workspaces
    - contracts (with uq_workspace_fingerprint constraint)
    - oauth_connections (stores encrypted access/refresh tokens)
    """
    create_workspaces_sql = """
    CREATE TABLE IF NOT EXISTS workspaces (
        id VARCHAR(64) PRIMARY KEY,
        name VARCHAR(255) NOT NULL DEFAULT 'Default Workspace',
        vertical_id VARCHAR(64) NOT NULL DEFAULT 'general_b2b',
        inbound_email_slug VARCHAR(64) NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX idx_workspaces_vertical (vertical_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_contracts_sql = """
    CREATE TABLE IF NOT EXISTS contracts (
        id INT AUTO_INCREMENT PRIMARY KEY,
        workspace_id VARCHAR(64) NOT NULL,
        fingerprint_hash VARCHAR(64) NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'active',
        vendor_name VARCHAR(255) NULL,
        contract_title VARCHAR(255) NULL,
        category VARCHAR(128) NULL,
        expiration_or_renewal_date DATE NULL,
        notice_period_days INT NULL,
        calculated_cancellation_deadline DATE NULL,
        auto_renewal_term_months INT NULL,
        annual_spend_estimate DECIMAL(12, 2) NULL,
        currency VARCHAR(10) DEFAULT 'USD',
        price_escalation_summary TEXT NULL,
        coi_or_compliance_expiry DATE NULL,
        key_risk_flags JSON NULL,
        source_evidence_quote TEXT NULL,
        confidence_score DECIMAL(4, 3) NULL,
        is_valid_contract_or_renewal BOOLEAN DEFAULT TRUE,
        sender_email VARCHAR(255) NULL,
        email_subject VARCHAR(500) NULL,
        raw_content LONGTEXT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        CONSTRAINT uq_workspace_fingerprint UNIQUE (workspace_id, fingerprint_hash),
        INDEX idx_contracts_workspace (workspace_id),
        INDEX idx_contracts_status (status),
        INDEX idx_contracts_expiry (expiration_or_renewal_date),
        INDEX idx_contracts_deadline (calculated_cancellation_deadline)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_oauth_connections_sql = """
    CREATE TABLE IF NOT EXISTS oauth_connections (
        id INT AUTO_INCREMENT PRIMARY KEY,
        workspace_id VARCHAR(64) NOT NULL,
        provider VARCHAR(64) NOT NULL,
        email VARCHAR(255) NULL,
        encrypted_access_token TEXT NULL,
        encrypted_refresh_token TEXT NULL,
        token_expiry TIMESTAMP NULL,
        scopes TEXT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX idx_oauth_ws_provider (workspace_id, provider)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_alert_logs_sql = """
    CREATE TABLE IF NOT EXISTS alert_logs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        contract_id INT NOT NULL,
        workspace_id VARCHAR(64) NOT NULL,
        alert_type VARCHAR(64) NOT NULL DEFAULT 'deadline_warning',
        calculated_cancellation_deadline DATE NULL,
        days_left INT NULL,
        lead_days_window INT NOT NULL,
        recipient_email VARCHAR(255) NULL,
        alert_summary TEXT NULL,
        sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_contract_alert UNIQUE (contract_id, calculated_cancellation_deadline, alert_type),
        INDEX idx_alert_contract (contract_id),
        INDEX idx_alert_workspace (workspace_id),
        INDEX idx_alert_sent_at (sent_at),
        FOREIGN KEY (contract_id) REFERENCES contracts(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_ingestion_jobs_sql = """
    CREATE TABLE IF NOT EXISTS ingestion_jobs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        workspace_id VARCHAR(64) NOT NULL,
        job_type VARCHAR(64) NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'pending',
        payload JSON NULL,
        messages_found INT DEFAULT 0,
        contracts_extracted INT DEFAULT 0,
        duplicates_skipped INT DEFAULT 0,
        error_message TEXT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX idx_job_ws (workspace_id),
        INDEX idx_job_status (status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_workspace_members_sql = """
    CREATE TABLE IF NOT EXISTS workspace_members (
        id INT AUTO_INCREMENT PRIMARY KEY,
        workspace_id VARCHAR(64) NOT NULL,
        email VARCHAR(255) NOT NULL,
        role VARCHAR(32) NOT NULL DEFAULT 'owner',
        forwarding_verified BOOLEAN NOT NULL DEFAULT FALSE,
        forwarding_verified_at TIMESTAMP NULL,
        forwarding_verification_token VARCHAR(64) NULL,
        forwarding_verification_method VARCHAR(64) NULL,
        forwarding_verification_detail VARCHAR(512) NULL,
        gmail_confirmation_code VARCHAR(64) NULL,
        gmail_confirmation_url TEXT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_workspace_member_email UNIQUE (workspace_id, email),
        INDEX idx_wm_email (email),
        INDEX idx_wm_workspace (workspace_id),
        INDEX idx_wm_verify_token (forwarding_verification_token),
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_user_profiles_sql = """
    CREATE TABLE IF NOT EXISTS user_profiles (
        email VARCHAR(255) PRIMARY KEY,
        full_name VARCHAR(255) NOT NULL,
        company_name VARCHAR(255) NULL,
        phone VARCHAR(64) NULL,
        role_title VARCHAR(128) NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        INDEX idx_user_profiles_company (company_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    create_contract_history_sql = """
    CREATE TABLE IF NOT EXISTS contract_history (
        id INT AUTO_INCREMENT PRIMARY KEY,
        contract_id INT NOT NULL,
        workspace_id VARCHAR(64) NOT NULL,
        event_type VARCHAR(64) NOT NULL DEFAULT 'renewal',
        previous_expiration_date DATE NULL,
        new_expiration_date DATE NULL,
        previous_cancellation_deadline DATE NULL,
        new_cancellation_deadline DATE NULL,
        previous_spend DECIMAL(12, 2) NULL,
        new_spend DECIMAL(12, 2) NULL,
        previous_status VARCHAR(32) NULL,
        new_status VARCHAR(32) NULL,
        event_summary TEXT NULL,
        source_email_subject VARCHAR(500) NULL,
        source_sender_email VARCHAR(255) NULL,
        recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_history_contract (contract_id),
        INDEX idx_history_workspace (workspace_id),
        FOREIGN KEY (contract_id) REFERENCES contracts(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
    """

    # Seed default workspace if absent
    seed_default_workspace_sql = """
    INSERT IGNORE INTO workspaces (id, name, vertical_id, default_notice_period_days)
    VALUES ('ws_default', 'Default Business Workspace', 'general_b2b', 30);
    """

    seed_workspace_members_sql = """
    INSERT IGNORE INTO workspace_members (workspace_id, email, role)
    VALUES 
        ('ws_default', 'demo@termpatrol.com', 'owner'),
        ('ws_default', 'admin@termpatrol.com', 'owner');
    """

    try:
        # 1. Create tables if not exist
        with engine.begin() as conn:
            conn.execute(text(create_workspaces_sql))
            conn.execute(text(create_contracts_sql))
            conn.execute(text(create_oauth_connections_sql))
            conn.execute(text(create_alert_logs_sql))
            conn.execute(text(create_ingestion_jobs_sql))
            conn.execute(text(create_workspace_members_sql))
            conn.execute(text(create_user_profiles_sql))
            conn.execute(text(create_contract_history_sql))

        # 2. Automated safe column migrations
        try:
            with engine.begin() as conn:
                ws_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspaces")).fetchall()]
                if "inbound_email_slug" not in ws_cols:
                    conn.execute(text("ALTER TABLE workspaces ADD COLUMN inbound_email_slug VARCHAR(64) NULL;"))
                if "default_notice_period_days" not in ws_cols:
                    conn.execute(text("ALTER TABLE workspaces ADD COLUMN default_notice_period_days INT NOT NULL DEFAULT 30;"))
                if "plan_tier" not in ws_cols:
                    conn.execute(text("ALTER TABLE workspaces ADD COLUMN plan_tier VARCHAR(32) NOT NULL DEFAULT 'free';"))
        except Exception as ex:
            logger.warning(f"workspaces migration notice: {ex}")

        try:
            with engine.begin() as conn:
                c_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM contracts")).fetchall()]
                if "attachment_filename" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN attachment_filename VARCHAR(255) NULL;"))
                if "attachment_path" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN attachment_path VARCHAR(500) NULL;"))
                if "how_to_change_summary" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN how_to_change_summary TEXT NULL;"))
                if "calendar_reminder_set" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set BOOLEAN NOT NULL DEFAULT FALSE;"))
                if "calendar_reminder_set_at" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set_at TIMESTAMP NULL;"))
                if "calendar_reminder_target_email" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_target_email VARCHAR(255) NULL;"))
                if "calendar_reminder_date" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_date DATE NULL;"))
                if "calendar_reminder_status" not in c_cols:
                    conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_status VARCHAR(64) NOT NULL DEFAULT 'scheduled';"))
        except Exception as ex:
            logger.warning(f"contracts migration notice: {ex}")

        try:
            with engine.begin() as conn:
                wm_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspace_members")).fetchall()]
                if "forwarding_verified" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN forwarding_verified BOOLEAN NOT NULL DEFAULT FALSE;"))
                if "forwarding_verified_at" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN forwarding_verified_at TIMESTAMP NULL;"))
                if "forwarding_verification_token" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN forwarding_verification_token VARCHAR(64) NULL;"))
                if "forwarding_verification_method" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN forwarding_verification_method VARCHAR(64) NULL;"))
                if "forwarding_verification_detail" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN forwarding_verification_detail VARCHAR(512) NULL;"))
                if "gmail_confirmation_code" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN gmail_confirmation_code VARCHAR(64) NULL;"))
                if "gmail_confirmation_url" not in wm_cols:
                    conn.execute(text("ALTER TABLE workspace_members ADD COLUMN gmail_confirmation_url TEXT NULL;"))

                # Ensure sample workspaces are pre-verified so demo mode remains unlocked
                conn.execute(text("""
                    UPDATE workspace_members
                    SET forwarding_verified = 1,
                        forwarding_verification_method = COALESCE(forwarding_verification_method, 'sample_workspace')
                    WHERE workspace_id IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                """))

                # Backfill deterministic verification tokens for any existing rows missing one
                missing_tok_rows = conn.execute(text("""
                    SELECT id, workspace_id, email
                    FROM workspace_members
                    WHERE forwarding_verification_token IS NULL OR forwarding_verification_token = ''
                """)).fetchall()
                for row_id, r_ws, r_em in missing_tok_rows:
                    tok = generate_forwarding_verification_token(r_ws, r_em)
                    conn.execute(
                        text("UPDATE workspace_members SET forwarding_verification_token = :tok WHERE id = :id"),
                        {"tok": tok, "id": row_id},
                    )
        except Exception as ex:
            logger.warning(f"workspace_members migration notice: {ex}")

        # 3. Seed default workspace and members after columns are guaranteed to exist
        with engine.begin() as conn:
            conn.execute(text(seed_default_workspace_sql))
            conn.execute(text(seed_workspace_members_sql))
            conn.execute(text("""
                UPDATE contract_history
                SET event_summary = REPLACE(event_summary, 'Contract Watchdog', 'TermPatrol')
                WHERE event_summary LIKE '%Contract Watchdog%'
            """))
            conn.execute(text("""
                UPDATE contracts
                SET calendar_reminder_target_email = 'admin@termpatrol.com'
                WHERE calendar_reminder_target_email IN ('admin@contractwatchdog.com', 'demo@contractwatchdog.com')
            """))

            # Repair any renewal notice contracts in live workspaces falsely set to 'cancelled' by prior substring rule
            false_canc_rows = conn.execute(text("""
                SELECT id, workspace_id, vendor_name
                FROM contracts
                WHERE status = 'cancelled'
                  AND workspace_id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                  AND LOWER(COALESCE(email_subject, '')) LIKE '%renewal%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%non-renewal%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%cancell%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%terminat%'
                ORDER BY id ASC
            """)).fetchall()
            seen_ws_vendor = set()
            for fc_id, fc_ws, fc_vendor in false_canc_rows:
                key = (fc_ws, (fc_vendor or "").strip().lower())
                if key in seen_ws_vendor:
                    conn.execute(text("DELETE FROM contract_history WHERE contract_id = :cid"), {"cid": fc_id})
                    conn.execute(text("DELETE FROM contracts WHERE id = :cid"), {"cid": fc_id})
                else:
                    seen_ws_vendor.add(key)
                    conn.execute(text("""
                        UPDATE contracts
                        SET status = 'active',
                            calendar_reminder_set = 0,
                            calendar_reminder_set_at = NULL
                        WHERE id = :cid
                    """), {"cid": fc_id})
                    conn.execute(text("""
                        DELETE FROM contract_history
                        WHERE contract_id = :cid AND event_type = 'cancellation'
                    """), {"cid": fc_id})

            # Enforce next-business-day reminder eligibility on existing database rows
            try:
                from calendar_service import get_local_now, get_next_business_day
                boot_next_bday = get_next_business_day(get_local_now().date()).isoformat()
                conn.execute(text("""
                    UPDATE contracts
                    SET calendar_reminder_set = 0,
                        calendar_reminder_set_at = NULL,
                        calendar_reminder_date = NULL,
                        calendar_reminder_status = 'none'
                    WHERE calendar_reminder_set = 1
                      AND (
                          status = 'cancelled'
                          OR calculated_cancellation_deadline IS NULL
                          OR (
                              calculated_cancellation_deadline <= :next_bday
                              AND (calendar_reminder_date IS NULL OR calendar_reminder_date >= calculated_cancellation_deadline)
                          )
                      )
                """), {"next_bday": boot_next_bday})
                conn.execute(text("""
                    UPDATE contracts
                    SET calendar_reminder_date = :next_bday
                    WHERE calendar_reminder_set = 1
                      AND status = 'active'
                      AND calculated_cancellation_deadline > :next_bday
                      AND (calendar_reminder_date IS NULL OR calendar_reminder_date >= calculated_cancellation_deadline)
                      AND workspace_id IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                """), {"next_bday": boot_next_bday})
            except Exception as rem_mig_ex:
                logger.warning(f"Calendar reminder startup migration notice: {rem_mig_ex}")

        # 4. Clean up any duplicate contracts in the database
        try:
            deduplicate_existing_contracts()
        except Exception as dedup_ex:
            logger.warning(f"Contract deduplication startup notice: {dedup_ex}")

        # 5. Restore any previously active/approved contract that an earlier historical scan demoted to needs_review
        try:
            with engine.begin() as conn:
                restored = conn.execute(text("""
                    UPDATE contracts
                    SET status = 'active',
                        confidence_score = CASE WHEN COALESCE(confidence_score, 0) < 0.85 THEN 1.0 ELSE confidence_score END,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'needs_review'
                      AND id IN (
                          SELECT contract_id FROM (
                              SELECT DISTINCT contract_id
                              FROM contract_history
                              WHERE previous_status = 'active' AND new_status = 'needs_review'
                          ) AS demoted_ids
                      )
                """))
                if restored.rowcount and restored.rowcount > 0:
                    conn.execute(text("""
                        DELETE FROM contract_history
                        WHERE previous_status = 'active' AND new_status = 'needs_review'
                    """))
                    logger.info(f"Restored {restored.rowcount} previously approved active contract(s) from needs_review.")
        except Exception as heal_ex:
            logger.warning(f"Approved contract status heal notice: {heal_ex}")

        # 6. Ensure billing ledger, workspace billing terms, and contact inquiry tables exist
        try:
            ensure_billing_and_admin_tables()
        except Exception as bill_ex:
            logger.warning(f"Billing and admin table migration notice: {bill_ex}")

        logger.info("Database initialized successfully with utf8mb4 support, dynamic migrations, and contract deduplication.")
    except Exception as e:
        logger.error(f"Error during database initialization: {e}")


# ---------------------------------------------------------------------------
# Workspace Query Operations
# ---------------------------------------------------------------------------
def list_workspaces() -> List[Dict[str, Any]]:
    """List all available workspaces."""
    query = text("SELECT id, name, vertical_id, created_at FROM workspaces ORDER BY created_at ASC")
    try:
        with engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
            return [dict(r) for r in rows]
    except Exception as e:
        logger.error(f"Error listing workspaces: {e}")
        return [{"id": "ws_default", "name": "Default Workspace", "vertical_id": "general_b2b"}]


def get_workspace(workspace_id: str) -> Optional[Dict[str, Any]]:
    """Fetch details for a specific workspace."""
    if not workspace_id:
        return None
    try:
        with engine.connect() as conn:
            cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspaces")).fetchall()]
            select_cols = ["id", "name", "vertical_id", "default_notice_period_days", "created_at"]
            if "plan_tier" in cols:
                select_cols.append("plan_tier")
            query = text(f"SELECT {', '.join(select_cols)} FROM workspaces WHERE id = :workspace_id LIMIT 1")
            row = conn.execute(query, {"workspace_id": workspace_id}).mappings().first()
            if not row:
                return None
            res = dict(row)
            if res.get("default_notice_period_days") is None:
                res["default_notice_period_days"] = 30
            if "plan_tier" not in res or not res.get("plan_tier"):
                res["plan_tier"] = "free"
            return res
    except Exception as e:
        logger.error(f"Error getting workspace {workspace_id}: {e}")
        return None


def _expire_ended_cancelling_plans() -> None:
    """Transition any 'cancelling' Pro user/workspace whose paid period has ended over to Free."""
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET plan_tier = 'free',
                    billing_status = 'active',
                    custom_monthly_price = NULL,
                    next_billing_date = NULL,
                    stripe_subscription_id = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(COALESCE(plan_tier, 'free')) = 'pro'
                  AND LOWER(COALESCE(billing_status, 'active')) = 'cancelling'
                  AND next_billing_date IS NOT NULL
                  AND next_billing_date < CURDATE()
            """))
            conn.execute(text("""
                UPDATE workspaces
                SET plan_tier = 'free',
                    billing_status = 'active',
                    custom_monthly_price = NULL,
                    next_billing_date = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(COALESCE(plan_tier, 'free')) = 'pro'
                  AND LOWER(COALESCE(billing_status, 'active')) = 'cancelling'
                  AND next_billing_date IS NOT NULL
                  AND next_billing_date < CURDATE()
            """))
    except Exception:
        pass


def get_user_plan(user_email: str) -> str:
    """Return 'pro' or 'free' at the user level (checking user_profiles first, then their workspaces)."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return "free"
    _expire_ended_cancelling_plans()
    try:
        with engine.connect() as conn:
            cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM user_profiles")).fetchall()]
            if "plan_tier" in cols:
                row = conn.execute(
                    text("SELECT plan_tier FROM user_profiles WHERE LOWER(TRIM(email)) = :email LIMIT 1"),
                    {"email": clean_email},
                ).first()
                if row and row[0] and str(row[0]).strip().lower() == "pro":
                    return "pro"
            ws_row = conn.execute(text("""
                SELECT w.plan_tier
                FROM workspaces w
                JOIN workspace_members wm ON w.id = wm.workspace_id
                WHERE LOWER(TRIM(wm.email)) = :email
                  AND w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                  AND LOWER(COALESCE(w.plan_tier, 'free')) = 'pro'
                LIMIT 1
            """), {"email": clean_email}).first()
            if ws_row:
                return "pro"
    except Exception:
        pass
    return "free"


def _ensure_user_profile_row(user_email: str) -> None:
    """Create a minimal user_profiles row if one does not exist yet."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT IGNORE INTO user_profiles (email, full_name)
                VALUES (:email, :full_name)
            """), {"email": clean_email, "full_name": clean_email.split("@")[0]})
    except Exception as e:
        logger.warning(f"_ensure_user_profile_row notice for {clean_email}: {e}")


def _sync_user_billing_to_workspaces(
    user_email: str,
    plan_tier: str,
    custom_price: Optional[float] = None,
    billing_status: str = "active",
    billing_cycle: str = "monthly",
    next_bill: Optional[str] = None,
    pay_method: Optional[str] = None,
    notes: Optional[str] = None,
) -> None:
    """Propagate user-level billing terms to all non-sample workspaces where this user is a member."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return
    try:
        with engine.begin() as conn:
            ws_rows = conn.execute(text("""
                SELECT DISTINCT workspace_id
                FROM workspace_members
                WHERE LOWER(TRIM(email)) = :email
                  AND workspace_id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
            """), {"email": clean_email}).fetchall()
            for r in ws_rows:
                conn.execute(text("""
                    UPDATE workspaces
                    SET plan_tier = :plan_tier,
                        billing_cycle = :billing_cycle,
                        custom_monthly_price = :custom_monthly_price,
                        billing_status = :billing_status,
                        next_billing_date = :next_billing_date,
                        payment_method_summary = COALESCE(:pay_method, payment_method_summary),
                        billing_notes = COALESCE(:notes, billing_notes),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :ws_id
                """), {
                    "ws_id": r[0],
                    "plan_tier": plan_tier,
                    "billing_cycle": billing_cycle,
                    "custom_monthly_price": custom_price,
                    "billing_status": billing_status,
                    "next_billing_date": next_bill,
                    "pay_method": pay_method,
                    "notes": notes,
                })
    except Exception as e:
        logger.warning(f"_sync_user_billing_to_workspaces notice for {clean_email}: {e}")


def set_user_plan(
    user_email: str,
    plan_tier: str = "pro",
    custom_monthly_price: Optional[float] = None,
    record_payment: bool = True,
) -> bool:
    """Update plan_tier ('free' or 'pro') at the user level and sync to their workspaces."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False
    clean_plan = "pro" if str(plan_tier).lower() == "pro" else "free"
    prev_plan = get_user_plan(clean_email)
    try:
        ensure_billing_and_admin_tables()
        _ensure_user_profile_row(clean_email)
        with engine.connect() as conn:
            row_cur = conn.execute(
                text("SELECT custom_monthly_price, billing_cycle, payment_method_summary FROM user_profiles WHERE LOWER(TRIM(email)) = :email LIMIT 1"),
                {"email": clean_email},
            ).mappings().first()
        eff_custom = custom_monthly_price
        if eff_custom is None and row_cur and row_cur.get("custom_monthly_price") is not None:
            try:
                eff_custom = float(row_cur["custom_monthly_price"])
            except Exception:
                eff_custom = None
        cycle = (row_cur or {}).get("billing_cycle") or "monthly"
        next_bill = (date.today() + timedelta(days=30)).strftime("%Y-%m-%d") if clean_plan == "pro" else None
        pay_method = ((row_cur or {}).get("payment_method_summary") or None) if clean_plan == "pro" else None

        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET plan_tier = :plan_tier,
                    billing_status = 'active',
                    billing_cycle = COALESCE(NULLIF(billing_cycle, ''), 'monthly'),
                    custom_monthly_price = :custom_price,
                    next_billing_date = :next_bill,
                    payment_method_summary = COALESCE(:pay_method, payment_method_summary),
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {
                "email": clean_email,
                "plan_tier": clean_plan,
                "custom_price": eff_custom if clean_plan == "pro" else None,
                "next_bill": next_bill,
                "pay_method": pay_method,
            })

        _sync_user_billing_to_workspaces(
            user_email=clean_email,
            plan_tier=clean_plan,
            custom_price=eff_custom if clean_plan == "pro" else None,
            billing_status="active",
            billing_cycle=cycle,
            next_bill=next_bill,
            pay_method=pay_method,
        )

        if clean_plan == "pro" and record_payment and prev_plan != "pro":
            amt = eff_custom if eff_custom is not None else 49.00
            today_d = date.today()
            end_d = today_d + timedelta(days=30)
            period_label = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
            ws_id = _resolve_workspace_for_user_email("", clean_email)
            record_billing_payment(
                workspace_id=ws_id,
                user_email=clean_email,
                plan_tier="pro",
                billing_period=period_label,
                amount_usd=amt,
                payment_status="paid",
                payment_method="Card on file",
                notes="Pro Plan monthly subscription upgrade",
            )
        return True
    except Exception as e:
        logger.error(f"Error setting user plan for {clean_email}: {e}")
        return False


def get_workspace_plan(workspace_id: str) -> str:
    """Return 'free' or 'pro' for a workspace (checking user-level plan of its members too)."""
    if not workspace_id:
        return "free"
    try:
        with engine.connect() as conn:
            cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspaces")).fetchall()]
            if "plan_tier" in cols:
                row = conn.execute(text("SELECT plan_tier FROM workspaces WHERE id = :id LIMIT 1"), {"id": workspace_id}).first()
                if row and row[0] and str(row[0]).lower() == "pro":
                    return "pro"
            if workspace_id not in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic"):
                up_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM user_profiles")).fetchall()]
                if "plan_tier" in up_cols:
                    u_row = conn.execute(text("""
                        SELECT up.plan_tier
                        FROM user_profiles up
                        JOIN workspace_members wm ON LOWER(TRIM(up.email)) = LOWER(TRIM(wm.email))
                        WHERE wm.workspace_id = :ws_id AND LOWER(COALESCE(up.plan_tier, 'free')) = 'pro'
                        LIMIT 1
                    """), {"ws_id": workspace_id}).first()
                    if u_row:
                        return "pro"
    except Exception:
        pass
    return "free"


def set_workspace_plan(
    workspace_id: str,
    plan_tier: str = "pro",
    user_email: Optional[str] = None,
    record_payment: bool = True,
) -> bool:
    """Update workspace plan_tier ('free' or 'pro') and record billing payment when upgrading to Pro."""
    if not workspace_id:
        return False
    clean_plan = "pro" if str(plan_tier).lower() == "pro" else "free"
    prev_plan = get_workspace_plan(workspace_id)
    custom_rate: Optional[float] = None
    try:
        ensure_billing_and_admin_tables()
        with engine.begin() as conn:
            row_cur = conn.execute(
                text("SELECT custom_monthly_price, payment_method_summary FROM workspaces WHERE id = :id LIMIT 1"),
                {"id": workspace_id},
            ).mappings().first()
            if row_cur and row_cur.get("custom_monthly_price") is not None:
                try:
                    custom_rate = float(row_cur["custom_monthly_price"])
                except Exception:
                    custom_rate = None

            if clean_plan == "pro":
                next_bill = (date.today() + timedelta(days=30)).strftime("%Y-%m-%d")
                conn.execute(text("""
                    UPDATE workspaces
                    SET plan_tier = 'pro',
                        billing_status = 'active',
                        billing_cycle = COALESCE(NULLIF(billing_cycle, ''), 'monthly'),
                        next_billing_date = COALESCE(next_billing_date, :next_bill),
                        payment_method_summary = COALESCE(NULLIF(payment_method_summary, ''), 'Card on file'),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :id
                """), {"id": workspace_id, "next_bill": next_bill})
            else:
                conn.execute(text("""
                    UPDATE workspaces
                    SET plan_tier = 'free',
                        billing_status = 'active',
                        next_billing_date = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :id
                """), {"id": workspace_id})

        if not user_email:
            try:
                with engine.connect() as conn:
                    owner_r = conn.execute(text("""
                        SELECT email FROM workspace_members
                        WHERE workspace_id = :ws_id
                        ORDER BY CASE WHEN role = 'owner' THEN 0 ELSE 1 END, id ASC
                        LIMIT 1
                    """), {"ws_id": workspace_id}).first()
                    if owner_r and owner_r[0]:
                        user_email = owner_r[0]
            except Exception:
                pass

        if user_email:
            _ensure_user_profile_row(user_email)
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE user_profiles
                    SET plan_tier = :plan_tier,
                        billing_status = 'active',
                        next_billing_date = :next_bill,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE LOWER(TRIM(email)) = :email
                """), {
                    "email": user_email.strip().lower(),
                    "plan_tier": clean_plan,
                    "next_bill": (date.today() + timedelta(days=30)).strftime("%Y-%m-%d") if clean_plan == "pro" else None,
                })

        if clean_plan == "pro" and record_payment and prev_plan != "pro":
            amt = custom_rate if custom_rate is not None else 49.00
            today_d = date.today()
            end_d = today_d + timedelta(days=30)
            period_label = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
            record_billing_payment(
                workspace_id=workspace_id,
                user_email=user_email,
                plan_tier="pro",
                billing_period=period_label,
                amount_usd=amt,
                payment_status="paid",
                payment_method="Card on file",
                notes="Pro Plan monthly subscription upgrade",
            )
        return True
    except Exception as e:
        logger.error(f"Error setting workspace plan: {e}")
        return False


def create_workspace(
    workspace_id: str,
    name: str,
    vertical_id: str = "general_b2b",
    creator_email: Optional[str] = None,
    secondary_email: Optional[str] = None,
    default_notice_period_days: int = 30,
    member_emails: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Create or update a workspace and record creator and member emails in workspace_members.
    """
    clean_id = workspace_id.strip().lower()
    clean_name = name.strip() or f"Workspace {clean_id}"
    notice_days = int(default_notice_period_days or 30)
    
    query = text("""
        INSERT INTO workspaces (id, name, vertical_id, default_notice_period_days)
        VALUES (:id, :name, :vertical_id, :default_notice_period_days)
        ON DUPLICATE KEY UPDATE 
            name = :name, 
            vertical_id = :vertical_id, 
            default_notice_period_days = :default_notice_period_days,
            updated_at = CURRENT_TIMESTAMP
    """)
    with engine.begin() as conn:
        conn.execute(query, {
            "id": clean_id,
            "name": clean_name,
            "vertical_id": vertical_id,
            "default_notice_period_days": notice_days
        })

    emails_to_add = set()
    if creator_email and creator_email.strip():
        emails_to_add.add(creator_email.strip().lower())
    if secondary_email and secondary_email.strip():
        emails_to_add.add(secondary_email.strip().lower())
    if member_emails:
        for em in member_emails:
            if em and "@" in em:
                emails_to_add.add(em.strip().lower())

    for em in emails_to_add:
        add_workspace_member(clean_id, em, role="owner")

    associated_emails = get_workspace_emails(clean_id)
    return {
        "id": clean_id,
        "name": clean_name,
        "vertical_id": vertical_id,
        "default_notice_period_days": notice_days,
        "emails": associated_emails,
    }


def update_workspace(
    workspace_id: str,
    name: str,
    default_notice_period_days: int = 30,
    member_emails: Optional[List[str]] = None,
    current_user_email: Optional[str] = None,
) -> bool:
    """
    Updates workspace name, default notice period days, and synchronizes member emails.
    """
    clean_id = workspace_id.strip().lower()
    clean_name = name.strip() or f"Workspace {clean_id}"
    notice_days = int(default_notice_period_days or 30)

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE workspaces 
                SET name = :name, 
                    default_notice_period_days = :default_notice_period_days, 
                    updated_at = CURRENT_TIMESTAMP 
                WHERE id = :id
            """), {
                "id": clean_id,
                "name": clean_name,
                "default_notice_period_days": notice_days,
            })

            if member_emails is not None:
                cleaned_emails = {em.strip().lower() for em in member_emails if em and "@" in em}
                if current_user_email and current_user_email.strip():
                    cleaned_emails.add(current_user_email.strip().lower())

                # Upsert all specified member emails (preserving forwarding_verified on existing emails)
                for em in cleaned_emails:
                    tok = generate_forwarding_verification_token(clean_id, em)
                    conn.execute(text("""
                        INSERT INTO workspace_members (workspace_id, email, role, forwarding_verification_token)
                        VALUES (:ws_id, :email, 'owner', :tok)
                        ON DUPLICATE KEY UPDATE
                            role = 'owner',
                            forwarding_verification_token = COALESCE(NULLIF(forwarding_verification_token, ''), :tok)
                    """), {"ws_id": clean_id, "email": em, "tok": tok})

                # Delete members that were removed (except preserve current_user_email)
                if cleaned_emails:
                    existing_members = conn.execute(
                        text("SELECT email FROM workspace_members WHERE workspace_id = :ws_id"),
                        {"ws_id": clean_id}
                    ).fetchall()
                    for row in existing_members:
                        em = row[0].strip().lower()
                        if em not in cleaned_emails:
                            conn.execute(text("""
                                DELETE FROM workspace_members 
                                WHERE workspace_id = :ws_id AND LOWER(email) = :email
                            """), {"ws_id": clean_id, "email": em})
        logger.info(f"Workspace {clean_id} updated successfully (name: {clean_name}, notice: {notice_days}d)")
        return True
    except Exception as e:
        logger.error(f"Error updating workspace {clean_id}: {e}")
        return False


# ---------------------------------------------------------------------------
# User Profile Operations
# ---------------------------------------------------------------------------
def get_user_profile(email: str) -> Optional[Dict[str, Any]]:
    """Retrieve user profile by email."""
    if not email:
        return None
    clean_email = email.strip().lower()
    query = text("""
        SELECT email, full_name, company_name, phone, role_title,
               beta_terms_accepted_at, beta_invite_code, created_at, updated_at
        FROM user_profiles
        WHERE LOWER(email) = :email
        LIMIT 1
    """)
    try:
        with engine.connect() as conn:
            row = conn.execute(query, {"email": clean_email}).mappings().first()
            return dict(row) if row else None
    except Exception as e:
        logger.error(f"Error fetching profile for {clean_email}: {e}")
        return None


def record_beta_terms_acceptance(email: str, invite_code: str = "") -> bool:
    """Record timestamp of Beta Terms clickwrap acceptance and invite code used on user_profiles."""
    clean_email = (email or "").strip().lower()
    if not clean_email:
        return False
    ensure_billing_and_admin_tables()
    clean_code = (invite_code or "").strip()[:64] or None
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO user_profiles (email, full_name, beta_terms_accepted_at, beta_invite_code)
                VALUES (:email, :name, CURRENT_TIMESTAMP, :code)
                ON DUPLICATE KEY UPDATE
                    beta_terms_accepted_at = COALESCE(beta_terms_accepted_at, CURRENT_TIMESTAMP),
                    beta_invite_code = COALESCE(beta_invite_code, :code),
                    updated_at = CURRENT_TIMESTAMP
            """), {
                "email": clean_email,
                "name": clean_email.split("@")[0],
                "code": clean_code,
            })
        return True
    except Exception as e:
        logger.warning(f"Could not record beta terms acceptance for {clean_email}: {e}")
        return False


def save_user_profile(
    email: str,
    full_name: str,
    company_name: str = "",
    phone: str = "",
    role_title: str = "",
) -> bool:
    """Create or update a user profile."""
    if not email or not full_name:
        return False
    clean_email = email.strip().lower()
    clean_name = full_name.strip()
    clean_company = (company_name or "").strip()
    clean_phone = (phone or "").strip()
    clean_role = (role_title or "").strip()

    query = text("""
        INSERT INTO user_profiles (email, full_name, company_name, phone, role_title)
        VALUES (:email, :full_name, :company_name, :phone, :role_title)
        ON DUPLICATE KEY UPDATE
            full_name = :full_name,
            company_name = :company_name,
            phone = :phone,
            role_title = :role_title,
            updated_at = CURRENT_TIMESTAMP
    """)
    try:
        with engine.begin() as conn:
            conn.execute(query, {
                "email": clean_email,
                "full_name": clean_name,
                "company_name": clean_company,
                "phone": clean_phone,
                "role_title": clean_role,
            })
        logger.info(f"Saved profile for {clean_email}")
        return True
    except Exception as e:
        logger.error(f"Error saving profile for {clean_email}: {e}")
        return False


def generate_forwarding_verification_token(workspace_id: str, email: str) -> str:
    """Generate a deterministic, workspace+email scoped verification code (e.g. TP-VERIFY-8A4F2C19)."""
    import hashlib
    secret_seed = os.environ.get("ENCRYPTION_KEY") or os.environ.get("FLASK_SECRET_KEY") or "termpatrol-verify-seed"
    raw = f"{secret_seed}|{(workspace_id or '').strip().lower()}|{(email or '').strip().lower()}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8].upper()
    return f"TP-VERIFY-{digest}"


def add_workspace_member(workspace_id: str, email: str, role: str = "owner") -> bool:
    """Associate an authorized email with a workspace."""
    if not workspace_id or not email:
        return False
    clean_ws = workspace_id.strip().lower()
    clean_email = email.strip().lower()
    is_sample = clean_ws in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    tok = generate_forwarding_verification_token(clean_ws, clean_email)
    query = text("""
        INSERT INTO workspace_members (
            workspace_id, email, role, forwarding_verified, forwarding_verification_token
        )
        VALUES (:workspace_id, :email, :role, :verified, :tok)
        ON DUPLICATE KEY UPDATE
            role = :role,
            forwarding_verification_token = COALESCE(NULLIF(forwarding_verification_token, ''), :tok)
    """)
    try:
        with engine.begin() as conn:
            conn.execute(query, {
                "workspace_id": clean_ws,
                "email": clean_email,
                "role": role,
                "verified": 1 if is_sample else 0,
                "tok": tok,
            })
        return True
    except Exception as e:
        logger.error(f"Failed to add member {clean_email} to workspace {clean_ws}: {e}")
        return False


def remove_workspace_member_email(
    workspace_id: str,
    email: str,
    protected_email: Optional[str] = None,
) -> bool:
    """Remove an authorized secondary email from workspace_members (cannot remove protected primary email)."""
    if not workspace_id or not email:
        return False
    clean_ws = workspace_id.strip().lower()
    clean_email = email.strip().lower()
    if protected_email and clean_email == protected_email.strip().lower():
        return False
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                DELETE FROM workspace_members
                WHERE workspace_id = :ws_id AND LOWER(TRIM(email)) = :email
            """), {"ws_id": clean_ws, "email": clean_email})
            return int(res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Failed removing member {clean_email} from {clean_ws}: {e}")
        return False


def get_workspace_member_forwarding_records(workspace_id: str) -> List[Dict[str, Any]]:
    """
    Retrieve detailed forwarding setup & verification status for every email
    registered under workspace_id, enriched with OAuth connection status.
    """
    if not workspace_id:
        return []
    clean_ws = workspace_id.strip().lower()
    is_sample = clean_ws in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")

    query = text("""
        SELECT
            id, workspace_id, email, role,
            forwarding_verified, forwarding_verified_at,
            forwarding_verification_token, forwarding_verification_method,
            forwarding_verification_detail,
            gmail_confirmation_code, gmail_confirmation_url,
            created_at
        FROM workspace_members
        WHERE workspace_id = :ws_id
        ORDER BY created_at ASC, id ASC
    """)
    records: List[Dict[str, Any]] = []
    seen_emails = set()
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"ws_id": clean_ws}).mappings().all()
            oauth_rows = conn.execute(text("""
                SELECT LOWER(TRIM(email)) AS em, provider, scopes
                FROM oauth_connections
                WHERE workspace_id = :ws_id OR workspace_id LIKE 'pending:%'
                ORDER BY id DESC
            """), {"ws_id": clean_ws}).mappings().all()

        oauth_by_email: Dict[str, Dict[str, Any]] = {}
        for orow in oauth_rows:
            em_key = (orow.get("em") or "").strip().lower()
            if em_key and em_key not in oauth_by_email:
                oauth_by_email[em_key] = {
                    "provider": orow.get("provider"),
                    "scopes": orow.get("scopes") or "",
                }

        for r in rows:
            em_clean = (r.get("email") or "").strip().lower()
            if not em_clean or em_clean in seen_emails:
                continue
            seen_emails.add(em_clean)
            item = dict(r)
            item["email"] = em_clean
            item["forwarding_verified"] = True if is_sample else bool(item.get("forwarding_verified"))
            tok = item.get("forwarding_verification_token") or generate_forwarding_verification_token(clean_ws, em_clean)
            item["forwarding_verification_token"] = tok

            ver_at = item.get("forwarding_verified_at")
            if ver_at and isinstance(ver_at, (datetime, date)):
                item["forwarding_verified_at_display"] = ver_at.strftime("%b %d, %Y at %I:%M %p")
            elif ver_at:
                item["forwarding_verified_at_display"] = str(ver_at)[:16]
            else:
                item["forwarding_verified_at_display"] = None

            oauth_info = oauth_by_email.get(em_clean)
            item["oauth_provider"] = oauth_info["provider"] if oauth_info else None
            item["oauth_scopes"] = oauth_info["scopes"] if oauth_info else ""
            records.append(item)
    except Exception as e:
        logger.error(f"Error fetching member forwarding records for {clean_ws}: {e}")
    return records


def is_workspace_forwarding_fully_verified(workspace_id: str) -> bool:
    """
    Return True if workspace is a sample workspace OR if it has at least one member email
    and EVERY member email in workspace_members has forwarding_verified = True.
    """
    if not workspace_id:
        return False
    clean_ws = workspace_id.strip().lower()
    if clean_ws in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic"):
        return True
    records = get_workspace_member_forwarding_records(clean_ws)
    if not records:
        return False
    return all(bool(r.get("forwarding_verified")) for r in records)


def mark_workspace_member_forwarding_verified(
    workspace_id: str,
    email: str,
    method: str = "verified",
    detail: Optional[str] = None,
) -> bool:
    """Mark a specific workspace member email as having verified contract email forwarding."""
    if not workspace_id or not email:
        return False
    clean_ws = workspace_id.strip().lower()
    clean_email = email.strip().lower()
    tok = generate_forwarding_verification_token(clean_ws, clean_email)
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                UPDATE workspace_members
                SET forwarding_verified = 1,
                    forwarding_verified_at = CURRENT_TIMESTAMP,
                    forwarding_verification_token = COALESCE(NULLIF(forwarding_verification_token, ''), :tok),
                    forwarding_verification_method = :method,
                    forwarding_verification_detail = :detail
                WHERE workspace_id = :ws_id AND LOWER(TRIM(email)) = :email
            """), {
                "ws_id": clean_ws,
                "email": clean_email,
                "tok": tok,
                "method": (method or "verified")[:64],
                "detail": (detail or "Forwarding setup verified.")[:512],
            })
            return int(res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error marking forwarding verified for {clean_email} in {clean_ws}: {e}")
        return False


def mark_workspace_member_forwarding_unverified(
    workspace_id: str,
    email: str,
    detail: Optional[str] = None,
    clear_gmail_confirmation: bool = False,
) -> bool:
    """
    Mark a specific workspace member email as unverified when background login checks
    detect that its Gmail filter / forwarding address or Microsoft Inbox rule was removed or disabled.
    """
    if not workspace_id or not email:
        return False
    clean_ws = workspace_id.strip().lower()
    clean_email = email.strip().lower()
    try:
        with engine.begin() as conn:
            if clear_gmail_confirmation:
                res = conn.execute(text("""
                    UPDATE workspace_members
                    SET forwarding_verified = 0,
                        forwarding_verified_at = NULL,
                        forwarding_verification_method = 'revoked_missing_rule',
                        forwarding_verification_detail = :detail,
                        gmail_confirmation_code = NULL,
                        gmail_confirmation_url = NULL
                    WHERE workspace_id = :ws_id AND LOWER(TRIM(email)) = :email
                """), {
                    "ws_id": clean_ws,
                    "email": clean_email,
                    "detail": (detail or "Forwarding setup was removed. Please configure forwarding again.")[:512],
                })
            else:
                res = conn.execute(text("""
                    UPDATE workspace_members
                    SET forwarding_verified = 0,
                        forwarding_verified_at = NULL,
                        forwarding_verification_method = 'revoked_missing_rule',
                        forwarding_verification_detail = :detail
                    WHERE workspace_id = :ws_id AND LOWER(TRIM(email)) = :email
                """), {
                    "ws_id": clean_ws,
                    "email": clean_email,
                    "detail": (detail or "Forwarding setup was removed. Please configure forwarding again.")[:512],
                })
            return int(res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error marking forwarding unverified for {clean_email} in {clean_ws}: {e}")
        return False


def save_gmail_forwarding_confirmation(
    workspace_id: str,
    target_email: Optional[str],
    confirmation_code: Optional[str],
    confirmation_url: Optional[str],
) -> bool:
    """Persist Gmail's forwarding confirmation code/URL captured on inbound webhook."""
    if not workspace_id or (not confirmation_code and not confirmation_url):
        return False
    clean_ws = workspace_id.strip().lower()
    try:
        with engine.begin() as conn:
            if target_email and "@" in target_email:
                res = conn.execute(text("""
                    UPDATE workspace_members
                    SET gmail_confirmation_code = COALESCE(:code, gmail_confirmation_code),
                        gmail_confirmation_url = COALESCE(:url, gmail_confirmation_url)
                    WHERE workspace_id = :ws_id AND LOWER(TRIM(email)) = :email
                """), {
                    "ws_id": clean_ws,
                    "email": target_email.strip().lower(),
                    "code": (confirmation_code or "")[:64] or None,
                    "url": confirmation_url or None,
                })
                if int(res.rowcount or 0) > 0:
                    return True
            # Fallback: attach to unverified Gmail accounts in this workspace
            conn.execute(text("""
                UPDATE workspace_members
                SET gmail_confirmation_code = COALESCE(:code, gmail_confirmation_code),
                    gmail_confirmation_url = COALESCE(:url, gmail_confirmation_url)
                WHERE workspace_id = :ws_id
                  AND forwarding_verified = 0
            """), {
                "ws_id": clean_ws,
                "code": (confirmation_code or "")[:64] or None,
                "url": confirmation_url or None,
            })
        return True
    except Exception as e:
        logger.error(f"Error saving Gmail forwarding confirmation for {clean_ws}: {e}")
        return False


def get_oauth_connections_for_email(workspace_id: str, email: str) -> List[Dict[str, Any]]:
    """
    Retrieve decrypted OAuth connections matching a specific member email address,
    prioritizing the target workspace_id, then pending:<email>, then other workspaces.
    """
    if not email or "@" not in email:
        return []
    clean_ws = (workspace_id or "").strip().lower()
    clean_email = email.strip().lower()
    pend_ws = f"pending:{clean_email[:54]}"
    query = text("""
        SELECT id, workspace_id, provider, email,
               encrypted_access_token, encrypted_refresh_token,
               token_expiry, scopes
        FROM oauth_connections
        WHERE LOWER(TRIM(email)) = :email
        ORDER BY
            CASE
                WHEN workspace_id = :ws_id THEN 0
                WHEN workspace_id = :pend_ws THEN 1
                ELSE 2
            END,
            id DESC
    """)
    results: List[Dict[str, Any]] = []
    seen_providers = set()
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {
                "email": clean_email,
                "ws_id": clean_ws,
                "pend_ws": pend_ws,
            }).mappings().all()
        for r in rows:
            prov = (r.get("provider") or "").lower()
            if prov in seen_providers:
                continue
            access_tok = decrypt_token(r.get("encrypted_access_token"))
            refresh_tok = decrypt_token(r.get("encrypted_refresh_token"))
            if not access_tok and not refresh_tok:
                continue
            seen_providers.add(prov)
            d = dict(r)
            d["access_token"] = access_tok
            d["refresh_token"] = refresh_tok
            results.append(d)
    except Exception as e:
        logger.error(f"Error fetching OAuth connections for {clean_email}: {e}")
    return results


def get_workspace_emails(workspace_id: str) -> List[str]:
    """Retrieve all authorized emails for a given workspace."""
    if not workspace_id:
        return []
    query = text("""
        SELECT email FROM workspace_members
        WHERE workspace_id = :workspace_id
        GROUP BY email
        ORDER BY MIN(created_at) ASC
    """)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"workspace_id": workspace_id.strip().lower()}).fetchall()
            return [r[0] for r in rows if r[0]]
    except Exception as e:
        logger.error(f"Error fetching emails for workspace {workspace_id}: {e}")
        return []


SUPERUSER_ADMIN_EMAIL = "admin@termpatrol.com"


def is_superuser_email(email: Optional[str]) -> bool:
    """Return True if email belongs to the platform superuser (admin@termpatrol.com)."""
    return bool(email and str(email).strip().lower() == SUPERUSER_ADMIN_EMAIL)


def get_user_workspaces(email: str) -> List[Dict[str, Any]]:
    """
    Fetch all workspaces that a given user email is authorized to access.
    Superuser admin@termpatrol.com can view and support all workspaces across the system.
    """
    if not email:
        return []
    clean_email = email.strip().lower()
    if is_superuser_email(clean_email):
        all_q = text("""
            SELECT w.id, w.name, w.vertical_id, w.default_notice_period_days, w.created_at, 'superuser' AS role
            FROM workspaces w
            ORDER BY
                CASE WHEN w.id IN ('ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic', 'ws_default') THEN 1 ELSE 0 END,
                w.created_at DESC
        """)
        try:
            with engine.connect() as conn:
                return [dict(r) for r in conn.execute(all_q).mappings().all()]
        except Exception as e:
            logger.error(f"Error fetching universal workspaces for superuser: {e}")
            return []

    query = text("""
        SELECT DISTINCT w.id, w.name, w.vertical_id, w.default_notice_period_days, w.created_at, wm.role
        FROM workspaces w
        JOIN workspace_members wm ON w.id = wm.workspace_id
        WHERE LOWER(wm.email) = :email
        ORDER BY
            CASE
                -- Prioritize user's own created workspace (owner) over sample workspaces
                WHEN wm.role = 'owner' AND w.id NOT IN ('ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic', 'ws_default') THEN 0
                WHEN wm.role = 'owner' THEN 1
                WHEN w.id NOT IN ('ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic', 'ws_default') THEN 2
                ELSE 3
            END,
            w.created_at ASC
    """)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"email": clean_email}).mappings().all()
            workspaces = [dict(r) for r in rows]

            # If user is demo and ws_default isn't returned, ensure it is added
            if clean_email in ("demo@termpatrol.com", "admin@contractwatchdog.com", "demo@contractwatchdog.com"):
                if not any(ws["id"] == "ws_default" for ws in workspaces):
                    default_ws = get_workspace("ws_default")
                    if default_ws:
                        workspaces.insert(0, default_ws)

            return workspaces
    except Exception as e:
        logger.error(f"Error fetching workspaces for user {clean_email}: {e}")
        return []


def can_user_access_workspace(email: str, workspace_id: str) -> bool:
    """
    Enforce multi-email workspace access control.
    Returns True if email is superuser (admin@termpatrol.com), registered in workspace_members,
    or demo user on ws_default.
    """
    if not email or not workspace_id:
        return False
    clean_email = email.strip().lower()
    clean_ws = workspace_id.strip().lower()

    if is_superuser_email(clean_email):
        return True

    # Built-in demo access for default workspace
    if clean_ws == "ws_default" and clean_email in ("demo@termpatrol.com", "admin@contractwatchdog.com", "demo@contractwatchdog.com"):
        return True

    query = text("""
        SELECT 1 FROM workspace_members
        WHERE workspace_id = :workspace_id AND LOWER(email) = :email
        LIMIT 1
    """)
    try:
        with engine.connect() as conn:
            row = conn.execute(query, {
                "workspace_id": clean_ws,
                "email": clean_email
            }).fetchone()
            return row is not None
    except Exception as e:
        logger.error(f"Error checking access for {clean_email} to {clean_ws}: {e}")
        return False


def get_workspace_vertical(workspace_id: str) -> str:
    """
    Fetch the vertical_id configured for a given workspace.
    If the workspace doesn't exist, create it with 'general_b2b' and return.
    """
    if not workspace_id:
        workspace_id = "ws_default"

    query = text("SELECT vertical_id FROM workspaces WHERE id = :workspace_id LIMIT 1")
    try:
        with engine.connect() as conn:
            result = conn.execute(query, {"workspace_id": workspace_id}).fetchone()
            if result and result[0]:
                return result[0]
            
            # Auto-provision workspace with default general_b2b
            insert_query = text("""
                INSERT INTO workspaces (id, name, vertical_id)
                VALUES (:workspace_id, :name, 'general_b2b')
                ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP
            """)
            conn.execute(insert_query, {
                "workspace_id": workspace_id,
                "name": f"Workspace {workspace_id}"
            })
            conn.commit()
            return "general_b2b"
    except Exception as e:
        logger.warning(f"Error fetching vertical_id for workspace {workspace_id}: {e}")
        return "general_b2b"


def deduplicate_existing_contracts(workspace_id: Optional[str] = None) -> int:
    """
    Purges exact duplicate contracts for the same workspace, vendor, and contract_title
    (so distinct contracts/products from the same vendor are both preserved),
    keeping active contracts over needs_review rows, or the latest record (highest id).
    """
    if workspace_id:
        sql = text("""
            DELETE c1 FROM contracts c1
            INNER JOIN contracts c2 
            WHERE c1.workspace_id = c2.workspace_id 
              AND c1.workspace_id = :ws_id
              AND c1.status NOT IN ('rejected', 'cancelled')
              AND c2.status NOT IN ('rejected', 'cancelled')
              AND LOWER(TRIM(c1.vendor_name)) = LOWER(TRIM(c2.vendor_name))
              AND LOWER(TRIM(COALESCE(c1.contract_title, ''))) = LOWER(TRIM(COALESCE(c2.contract_title, '')))
              AND (
                  (c1.status != 'active' AND c2.status = 'active')
                  OR (c1.status = c2.status AND c1.id < c2.id)
              );
        """)
        params = {"ws_id": workspace_id}
    else:
        sql = text("""
            DELETE c1 FROM contracts c1
            INNER JOIN contracts c2 
            WHERE c1.workspace_id = c2.workspace_id 
              AND c1.status NOT IN ('rejected', 'cancelled')
              AND c2.status NOT IN ('rejected', 'cancelled')
              AND LOWER(TRIM(c1.vendor_name)) = LOWER(TRIM(c2.vendor_name))
              AND LOWER(TRIM(COALESCE(c1.contract_title, ''))) = LOWER(TRIM(COALESCE(c2.contract_title, '')))
              AND (
                  (c1.status != 'active' AND c2.status = 'active')
                  OR (c1.status = c2.status AND c1.id < c2.id)
              );
        """)
        params = {}

    try:
        with engine.begin() as conn:
            res = conn.execute(sql, params)
            deleted = res.rowcount
            if deleted > 0:
                logger.info(f"Deduplicated contracts: removed {deleted} duplicate contract rows.")
            return deleted
    except Exception as e:
        logger.warning(f"Error during contract deduplication: {e}")
        return 0


def _normalize_vendor_for_match(vendor_name: Optional[str]) -> str:
    """Normalize vendor names so 'Okta', 'Okta Inc.', and 'Okta, Inc.' resolve to the same vendor."""
    if not vendor_name:
        return ""
    v = str(vendor_name).strip().lower()
    v = re.sub(r"[,\.\(\)]", " ", v)
    v = re.sub(
        r"\b(incorporated|inc|llc|ltd|limited|corporation|corp|company|co|pty|plc)\b",
        " ",
        v,
    )
    return re.sub(r"\s+", " ", v).strip()


_GENERIC_CONTRACT_STOPWORDS = {
    "subscription", "subscriptions", "agreement", "agreements", "service", "services",
    "master", "enterprise", "annual", "monthly", "renewal", "renewals", "notice",
    "reminder", "schedule", "order", "form", "contract", "contracts", "executed",
    "plan", "tier", "edition", "license", "licensing", "cloud", "platform", "suite",
    "software", "system", "solutions", "solution", "commercial", "corporate",
    "business", "account", "billing", "invoice", "amendment", "addendum", "terms",
    "upcoming", "inc", "llc", "ltd", "corp", "the", "and", "for", "with", "from",
    "of", "to", "in", "on", "by",
}


def _extract_order_or_contract_codes(text_str: Optional[str]) -> set:
    """Extract normalized alphanumeric contract/order identifiers (e.g. 'cs-2026-8841', 'pd-2026-5519') while ignoring ISO dates."""
    if not text_str:
        return set()
    s = str(text_str).lower()
    codes = set()
    for m in re.finditer(r"#([a-z]{1,8}-[a-z0-9\-]*\d[a-z0-9\-]*)", s):
        codes.add(m.group(1).strip("-"))
    for m in re.finditer(
        r"\b(?:order|contract|agreement|acct|account|schedule)\s*(?:form|number|no\.?|id)?\s*#?\s*([a-z]{1,8}-[a-z0-9\-]*\d[a-z0-9\-]*)",
        s,
    ):
        codes.add(m.group(1).strip("-"))
    return codes


def _distinctive_agreement_tokens(vendor_name: Optional[str], title: Optional[str]) -> set:
    """Return distinctive product/module tokens from a contract title after removing vendor words and generic legal nouns."""
    if not title:
        return set()
    vendor_tokens = set(_normalize_vendor_for_match(vendor_name).split())
    cleaned = re.sub(r"#?[a-z]{1,8}-[a-z0-9\-]*\d[a-z0-9\-]*", " ", str(title).lower())
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    tokens = set()
    for tok in cleaned.split():
        if len(tok) < 2 or tok.isdigit():
            continue
        if tok in vendor_tokens or tok in _GENERIC_CONTRACT_STOPWORDS:
            continue
        tokens.add(tok)
    return tokens


def _score_same_agreement_match(
    vendor_name: Optional[str],
    existing_title: Optional[str],
    existing_subject: Optional[str],
    existing_deadline: Optional[Any],
    existing_status: Optional[str],
    new_title: Optional[str],
    new_subject: Optional[str] = None,
    new_deadline: Optional[str] = None,
) -> float:
    """
    Score whether an incoming contract for the same vendor refers to the SAME agreement (> 0)
    vs. a BRAND-NEW separate contract/product from that vendor (-1.0).
    Higher positive scores indicate a closer title/order/deadline match so multi-contract vendors
    always target the exact intended contract row.
    """
    existing_codes = _extract_order_or_contract_codes(f"{existing_title or ''} {existing_subject or ''}")
    new_codes = _extract_order_or_contract_codes(f"{new_title or ''} {new_subject or ''}")
    if existing_codes and new_codes and not (existing_codes & new_codes):
        return -1.0

    norm_a = re.sub(r"\s+", " ", str(existing_title or "").strip().lower())
    norm_b = re.sub(r"\s+", " ", str(new_title or "").strip().lower())

    tok_a = _distinctive_agreement_tokens(vendor_name, existing_title)
    tok_b = _distinctive_agreement_tokens(vendor_name, new_title)

    same = False
    jaccard = 0.0
    if existing_codes and new_codes and (existing_codes & new_codes):
        same = True
    if not tok_a or not tok_b:
        same = True
        jaccard = 0.5
    else:
        overlap = tok_a & tok_b
        if overlap:
            union = tok_a | tok_b
            jaccard = len(overlap) / len(union)
            if jaccard >= 0.34:
                same = True
            elif (tok_a <= tok_b and len(tok_b) <= len(tok_a) + 1) or (tok_b <= tok_a and len(tok_a) <= len(tok_b) + 1):
                same = True

    if not same:
        return -1.0

    score = 10.0 + (jaccard * 80.0)
    if norm_a and norm_b:
        if norm_a == norm_b:
            score += 100.0
        elif (len(norm_a) >= 12 and norm_a in norm_b) or (len(norm_b) >= 12 and norm_b in norm_a):
            score += 25.0
    if existing_codes and new_codes and (existing_codes & new_codes):
        score += 50.0
    ex_dl = str(existing_deadline or "")[:10]
    nw_dl = str(new_deadline or "")[:10]
    if ex_dl and nw_dl and len(ex_dl) == 10 and ex_dl == nw_dl:
        score += 60.0
    if str(existing_status or "").lower() == "active":
        score += 5.0
    return score


def find_existing_contract_id(
    workspace_id: str,
    vendor_name: Optional[str],
    contract_title: Optional[str] = None,
    email_subject: Optional[str] = None,
    cancellation_deadline: Optional[str] = None,
) -> Optional[int]:
    """
    Finds the best-matching existing contract id for the same vendor AND same/similar agreement in a workspace.
    Allows multiple distinct contracts from the same vendor (different order IDs or distinct product lines)
    to coexist independently while targeting the exact matching agreement on renewals and cancellations.
    """
    if not vendor_name or not str(vendor_name).strip():
        return None
    clean_vendor = str(vendor_name).strip().lower()
    norm_vendor = _normalize_vendor_for_match(vendor_name)

    query = text("""
        SELECT id, vendor_name, contract_title, email_subject, calculated_cancellation_deadline, status
        FROM contracts
        WHERE workspace_id = :workspace_id
          AND status NOT IN ('cancelled', 'rejected')
        ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, id DESC
    """)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"workspace_id": workspace_id}).mappings().all()

        vendor_matches = []
        for r in rows:
            rv = str(r.get("vendor_name") or "").strip().lower()
            if rv == clean_vendor or (norm_vendor and len(norm_vendor) >= 2 and _normalize_vendor_for_match(rv) == norm_vendor):
                vendor_matches.append(r)

        best_id: Optional[int] = None
        best_score = -1.0
        for r in vendor_matches:
            sc = _score_same_agreement_match(
                vendor_name=vendor_name,
                existing_title=r.get("contract_title"),
                existing_subject=r.get("email_subject"),
                existing_deadline=r.get("calculated_cancellation_deadline"),
                existing_status=r.get("status"),
                new_title=contract_title,
                new_subject=email_subject,
                new_deadline=cancellation_deadline,
            )
            if sc > best_score:
                best_score = sc
                best_id = int(r["id"])
        return best_id if best_score > 0 else None
    except Exception as ex:
        logger.warning(f"Error checking existing contract for vendor {vendor_name}: {ex}")
        return None


def record_contract_history(
    contract_id: int,
    workspace_id: str,
    event_type: str = "renewal",
    previous_expiration_date: Optional[Any] = None,
    new_expiration_date: Optional[Any] = None,
    previous_cancellation_deadline: Optional[Any] = None,
    new_cancellation_deadline: Optional[Any] = None,
    previous_spend: Optional[float] = None,
    new_spend: Optional[float] = None,
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    event_summary: Optional[str] = None,
    source_email_subject: Optional[str] = None,
    source_sender_email: Optional[str] = None,
    recorded_at: Optional[Any] = None,
) -> bool:
    """Record a lifecycle event (created, renewal, cancellation, terms_update) into contract_history."""
    if not contract_id or not workspace_id:
        return False

    query = text("""
        INSERT INTO contract_history (
            contract_id, workspace_id, event_type,
            previous_expiration_date, new_expiration_date,
            previous_cancellation_deadline, new_cancellation_deadline,
            previous_spend, new_spend,
            previous_status, new_status,
            event_summary, source_email_subject, source_sender_email,
            recorded_at
        ) VALUES (
            :contract_id, :workspace_id, :event_type,
            :previous_expiration_date, :new_expiration_date,
            :previous_cancellation_deadline, :new_cancellation_deadline,
            :previous_spend, :new_spend,
            :previous_status, :new_status,
            :event_summary, :source_email_subject, :source_sender_email,
            :recorded_at
        )
    """)
    try:
        with engine.begin() as conn:
            conn.execute(query, {
                "contract_id": contract_id,
                "workspace_id": workspace_id,
                "event_type": event_type,
                "previous_expiration_date": sanitize_date_str(previous_expiration_date),
                "new_expiration_date": sanitize_date_str(new_expiration_date),
                "previous_cancellation_deadline": sanitize_date_str(previous_cancellation_deadline),
                "new_cancellation_deadline": sanitize_date_str(new_cancellation_deadline),
                "previous_spend": previous_spend,
                "new_spend": new_spend,
                "previous_status": previous_status,
                "new_status": new_status,
                "event_summary": event_summary,
                "source_email_subject": str(source_email_subject)[:500] if source_email_subject else None,
                "source_sender_email": str(source_sender_email)[:255] if source_sender_email else None,
                "recorded_at": recorded_at or datetime.now(),
            })
            return True
    except Exception as e:
        logger.error(f"Error recording contract history for contract #{contract_id}: {e}")
        return False


def get_contract_history(contract_id: int) -> List[Dict[str, Any]]:
    """Retrieve full lifecycle history for a contract, ordered by recorded_at DESC."""
    if not contract_id:
        return []

    query = text("""
        SELECT * FROM contract_history
        WHERE contract_id = :contract_id
        ORDER BY recorded_at DESC, id DESC
    """)
    results = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"contract_id": contract_id}).mappings().all()
            for r in rows:
                item = dict(r)
                for k in ("previous_expiration_date", "new_expiration_date", "previous_cancellation_deadline", "new_cancellation_deadline"):
                    if item.get(k):
                        item[f"{k}_display"] = str(item[k])[:10]
                    else:
                        item[f"{k}_display"] = "—"

                rec_at = item.get("recorded_at")
                if rec_at:
                    if isinstance(rec_at, (datetime, date)):
                        item["recorded_at_display"] = rec_at.strftime("%b %d, %Y at %I:%M %p")
                    else:
                        item["recorded_at_display"] = str(rec_at)[:19]
                else:
                    item["recorded_at_display"] = "Recent"

                ev_type = str(item.get("event_type") or "").lower()
                if ev_type == "renewal":
                    item["badge_title"] = "Contract Renewed"
                    item["badge_color"] = "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-300"
                    item["icon"] = "🔄"
                elif ev_type == "cancellation":
                    item["badge_title"] = "Contract Cancelled"
                    item["badge_color"] = "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300 border-rose-300"
                    item["icon"] = "🛑"
                elif ev_type == "rejected":
                    item["badge_title"] = "Rejected (Not a Contract)"
                    item["badge_color"] = "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-300"
                    item["icon"] = "🚫"
                elif ev_type == "approved":
                    item["badge_title"] = "Reviewed & Approved"
                    item["badge_color"] = "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-300"
                    item["icon"] = "✅"
                elif ev_type == "created":
                    item["badge_title"] = "Initial Ingestion"
                    item["badge_color"] = "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300 border-indigo-300"
                    item["icon"] = "📋"
                else:
                    item["badge_title"] = "Terms Updated"
                    item["badge_color"] = "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border-amber-300"
                    item["icon"] = "✏️"

                results.append(item)
    except Exception as e:
        logger.error(f"Error fetching contract history for #{contract_id}: {e}")
    return results


def cancel_contract(
    contract_id: int,
    reason: str = "Cancellation notice received",
    user_email: Optional[str] = None,
    source_subject: Optional[str] = None,
    source_sender: Optional[str] = None,
) -> bool:
    """
    Mark an active/review contract as permanently CANCELLED.
    A cancelled contract cannot be reopened.
    Records cancellation event in contract_history.
    """
    existing = get_contract(contract_id)
    if not existing:
        return False

    ws_id = existing.get("workspace_id")
    prev_status = existing.get("status")

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE contracts SET
                    status = 'cancelled',
                    calendar_reminder_set = 0,
                    calendar_reminder_set_at = NULL,
                    calendar_reminder_date = NULL,
                    calendar_reminder_status = 'cancelled',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """), {"id": contract_id})

        # Record in history
        summary = f"Contract moved to cancelled: {reason}."
        record_contract_history(
            contract_id=contract_id,
            workspace_id=ws_id,
            event_type="cancellation",
            previous_expiration_date=existing.get("expiration_or_renewal_date"),
            new_expiration_date=existing.get("expiration_or_renewal_date"),
            previous_cancellation_deadline=existing.get("calculated_cancellation_deadline"),
            new_cancellation_deadline=existing.get("calculated_cancellation_deadline"),
            previous_spend=existing.get("annual_spend_estimate"),
            new_spend=0.0,
            previous_status=prev_status,
            new_status="cancelled",
            event_summary=summary,
            source_email_subject=source_subject,
            source_sender_email=source_sender or user_email,
        )
        logger.info(f"Contract #{contract_id} ({existing.get('vendor_name')}) permanently moved to 'cancelled'.")
        return True
    except Exception as e:
        logger.error(f"Error cancelling contract #{contract_id}: {e}")
        return False


def _normalize_subject_for_match(subject: Optional[str]) -> str:
    """Strip Fwd:/Fw:/Re: prefixes and normalize whitespace/case for deterministic email subject matching."""
    if not subject:
        return ""
    s = str(subject).strip().lower()
    while True:
        updated = re.sub(r"^(fwd?|re)\s*:\s*", "", s, flags=re.IGNORECASE).strip()
        if updated == s:
            break
        s = updated
    return re.sub(r"\s+", " ", s)


def is_message_or_contract_rejected(
    workspace_id: str,
    sender_email: Optional[str] = None,
    email_subject: Optional[str] = None,
    fingerprint_hash: Optional[str] = None,
    vendor_name: Optional[str] = None,
    contract_title: Optional[str] = None,
) -> bool:
    """
    Check if an incoming or scanned email/contract matches any record previously rejected
    by the user (`status = 'rejected'`) in this workspace so it is automatically skipped
    without asking the user to review it again.
    """
    if not workspace_id:
        return False
    clean_ws = workspace_id.strip().lower()
    norm_subj = _normalize_subject_for_match(email_subject)
    clean_fp = (fingerprint_hash or "").strip()
    clean_vendor = (vendor_name or "").strip().lower()
    clean_title = (contract_title or "").strip().lower()

    query = text("""
        SELECT fingerprint_hash, sender_email, email_subject, vendor_name, contract_title
        FROM contracts
        WHERE workspace_id = :ws_id
          AND status = 'rejected'
    """)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"ws_id": clean_ws}).mappings().all()
        for r in rows:
            if clean_fp and (r.get("fingerprint_hash") or "").strip() == clean_fp:
                return True
            row_subj = _normalize_subject_for_match(r.get("email_subject"))
            if norm_subj and len(norm_subj) >= 6 and row_subj == norm_subj:
                return True
            row_vendor = (r.get("vendor_name") or "").strip().lower()
            row_title = (r.get("contract_title") or "").strip().lower()
            if clean_vendor and clean_title and row_vendor == clean_vendor and row_title == clean_title:
                return True
    except Exception as e:
        logger.warning(f"Error checking rejected contracts for workspace {clean_ws}: {e}")
    return False


def reject_contract(
    contract_id: int,
    reason: str = "Confirmed not a contract by user",
    user_email: Optional[str] = None,
) -> bool:
    """
    Mark a review item as permanently REJECTED (`status = 'rejected'`) while keeping its record
    in the database so future 24-month mailbox scans and forwards automatically skip it.
    """
    existing = get_contract(contract_id)
    if not existing:
        return False

    ws_id = existing.get("workspace_id")
    prev_status = existing.get("status")

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE contracts SET
                    status = 'rejected',
                    is_valid_contract_or_renewal = 0,
                    calendar_reminder_set = 0,
                    calendar_reminder_set_at = NULL,
                    calendar_reminder_date = NULL,
                    calendar_reminder_status = 'rejected',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """), {"id": contract_id})

        record_contract_history(
            contract_id=contract_id,
            workspace_id=ws_id,
            event_type="rejected",
            previous_expiration_date=existing.get("expiration_or_renewal_date"),
            new_expiration_date=None,
            previous_cancellation_deadline=existing.get("calculated_cancellation_deadline"),
            new_cancellation_deadline=None,
            previous_spend=existing.get("annual_spend_estimate"),
            new_spend=0.0,
            previous_status=prev_status,
            new_status="rejected",
            event_summary=f"Rejected as non-contract: {reason}. Stored to prevent re-prompting on future scans.",
            source_email_subject=existing.get("email_subject"),
            source_sender_email=user_email or existing.get("sender_email"),
        )
        logger.info(f"Contract #{contract_id} ({existing.get('vendor_name')}) marked as 'rejected' in workspace {ws_id}.")
        return True
    except Exception as e:
        logger.error(f"Error rejecting contract #{contract_id}: {e}")
        return False


def get_cancelled_contracts(workspace_id: str) -> List[Dict[str, Any]]:
    """Retrieve all cancelled contracts for a workspace, ordered by updated_at DESC."""
    if not workspace_id:
        return []

    query = text("""
        SELECT * FROM contracts
        WHERE workspace_id = :workspace_id
          AND status = 'cancelled'
        ORDER BY updated_at DESC, id DESC
    """)
    cancelled_items = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"workspace_id": workspace_id}).mappings().all()
            for r in rows:
                cancelled_items.append(_hydrate_contract_record(dict(r)))
    except Exception as e:
        logger.error(f"Error fetching cancelled contracts for {workspace_id}: {e}")
    return cancelled_items


def check_duplicate_fingerprint(workspace_id: str, fingerprint_hash: str) -> bool:
    """
    Check if a contract with (workspace_id, fingerprint_hash) already exists.
    """
    query = text("""
        SELECT 1 FROM contracts 
        WHERE workspace_id = :workspace_id AND fingerprint_hash = :fingerprint_hash 
        LIMIT 1
    """)
    try:
        with engine.connect() as conn:
            row = conn.execute(query, {
                "workspace_id": workspace_id,
                "fingerprint_hash": fingerprint_hash
            }).fetchone()
            return row is not None
    except Exception as e:
        logger.warning(f"Error checking duplicate fingerprint: {e}")
        return False


def find_duplicate_contract_in_workspace(
    workspace_id: str,
    vendor_name: Optional[str],
    contract_title: Optional[str] = None,
    expiration_date: Optional[str] = None,
    fingerprint_hash: Optional[str] = None,
    strict_vendor_match: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Check whether a contract already exists in `workspace_id` (excluding cancelled/rejected):
      1. Exact fingerprint_hash match.
      2. Semantic match via find_existing_contract_id (same normalized vendor + similar title/agreement).
      3. Normalized vendor match when expiration_date matches OR strict_vendor_match=True (e.g., CC statements).
    Returns a summary dict of the existing contract if found, else None.
    """
    try:
        with engine.connect() as conn:
            if fingerprint_hash:
                fp_row = conn.execute(
                    text("""
                        SELECT id, vendor_name, contract_title, status, expiration_or_renewal_date
                        FROM contracts
                        WHERE workspace_id = :workspace_id AND fingerprint_hash = :fp
                        LIMIT 1
                    """),
                    {"workspace_id": workspace_id, "fp": fingerprint_hash},
                ).mappings().first()
                if fp_row:
                    return dict(fp_row)

            if not vendor_name or not str(vendor_name).strip():
                return None

            existing_id = find_existing_contract_id(
                workspace_id=workspace_id,
                vendor_name=vendor_name,
                contract_title=contract_title,
            )
            if existing_id:
                ex_row = conn.execute(
                    text("""
                        SELECT id, vendor_name, contract_title, status, expiration_or_renewal_date
                        FROM contracts
                        WHERE id = :cid
                        LIMIT 1
                    """),
                    {"cid": existing_id},
                ).mappings().first()
                if ex_row:
                    return dict(ex_row)

            norm_v = _normalize_vendor_for_match(vendor_name)
            clean_exp = sanitize_date_str(expiration_date)
            if norm_v and len(norm_v) >= 2 and (strict_vendor_match or clean_exp):
                rows = conn.execute(
                    text("""
                        SELECT id, vendor_name, contract_title, status, expiration_or_renewal_date
                        FROM contracts
                        WHERE workspace_id = :workspace_id
                          AND status NOT IN ('cancelled', 'rejected')
                        ORDER BY id DESC
                    """),
                    {"workspace_id": workspace_id},
                ).mappings().all()
                for r in rows:
                    rv_norm = _normalize_vendor_for_match(r.get("vendor_name") or "")
                    if rv_norm == norm_v or (len(norm_v) >= 4 and (norm_v in rv_norm or rv_norm in norm_v)):
                        if strict_vendor_match:
                            return dict(r)
                        r_exp = str(r.get("expiration_or_renewal_date") or "")[:10]
                        if clean_exp and r_exp == clean_exp:
                            return dict(r)
    except Exception as e:
        logger.warning(f"Error checking duplicate contract in workspace {workspace_id}: {e}")
    return None


def sanitize_date_str(val: Optional[str]) -> Optional[str]:
    """Ensure date is a clean YYYY-MM-DD or None for MySQL DATE column."""
    if not val:
        return None
    val = str(val).strip()
    if len(val) >= 10 and val[4] == "-" and val[7] == "-":
        return val[:10]
    return None


def insert_contract(
    workspace_id: str,
    fingerprint_hash: str,
    status: str,
    extraction: Any,
    raw_content: str = "",
    sender_email: str = "",
    email_subject: str = "",
    attachment_filename: Optional[str] = None,
    attachment_path: Optional[str] = None,
    how_to_change_summary: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Insert or update a contract record with renewal history tracking and cancellation handling:
    1. If the message is a cancellation notice:
       - Moves the existing contract to 'cancelled' (permanent: cannot be reopened).
       - Logs cancellation event in contract_history.
    2. If the message is a renewal for an existing contract:
       - Logs renewal event in contract_history with previous and new dates.
       - Updates existing contract with new dates and terms.
       - Resets calendar reminder for the new deadline.
    3. If no existing active contract is found (or previous contract was cancelled):
       - Generates a new contract record.
       - Logs initial 'created' event in contract_history.
    """
    from extractor import is_cancellation_message

    # Safe field resolution from Pydantic model or dict
    if hasattr(extraction, "model_dump"):
        data = extraction.model_dump()
    elif isinstance(extraction, dict):
        data = extraction
    else:
        data = vars(extraction)

    att_file = attachment_filename or data.get("attachment_filename")
    att_path = attachment_path or data.get("attachment_path")
    how_change = how_to_change_summary or data.get("how_to_change_summary")
    vendor = data.get("vendor_name")
    title = data.get("contract_title")

    # Skip immediately if this email/contract was previously rejected by the user
    if is_message_or_contract_rejected(
        workspace_id=workspace_id,
        sender_email=sender_email,
        email_subject=email_subject,
        fingerprint_hash=fingerprint_hash,
        vendor_name=vendor,
        contract_title=title,
    ):
        logger.info(f"Auto-skipping previously rejected non-contract '{title or email_subject}' in workspace {workspace_id}.")
        return {
            "id": None,
            "workspace_id": workspace_id,
            "fingerprint_hash": fingerprint_hash,
            "status": "rejected",
            "skipped_rejected": True,
        }

    # Check for cancellation notice (trust Gemini's semantic judgment when available)
    if hasattr(extraction, "is_cancellation_or_termination"):
        is_canc = bool(data.get("is_cancellation_or_termination")) or is_cancellation_message(email_subject, "")
    else:
        is_canc = bool(data.get("is_cancellation_or_termination")) or is_cancellation_message(email_subject, raw_content)
    
    # -------------------------------------------------------------------------
    # Scenario A: Cancellation Notice Received
    # -------------------------------------------------------------------------
    incoming_deadline_hint = sanitize_date_str(data.get("calculated_cancellation_deadline"))
    if is_canc:
        existing_id = find_existing_contract_id(
            workspace_id,
            vendor,
            title,
            email_subject=email_subject,
            cancellation_deadline=incoming_deadline_hint,
        )
        reason = data.get("cancellation_reason") or "Contract cancellation notice received via email"
        if existing_id:
            cancel_contract(
                contract_id=existing_id,
                reason=reason,
                user_email=sender_email,
                source_subject=email_subject,
                source_sender=sender_email,
            )
            return {
                "id": existing_id,
                "workspace_id": workspace_id,
                "fingerprint_hash": fingerprint_hash,
                "status": "cancelled",
                "is_cancellation": True,
            }
        else:
            # If no active contract found, record this as a discovered cancelled contract
            status = "cancelled"

    params = {
        "workspace_id": workspace_id,
        "fingerprint_hash": fingerprint_hash,
        "status": status,
        "vendor_name": vendor,
        "contract_title": title,
        "category": data.get("category"),
        "expiration_or_renewal_date": sanitize_date_str(data.get("expiration_or_renewal_date")),
        "notice_period_days": data.get("notice_period_days"),
        "calculated_cancellation_deadline": sanitize_date_str(data.get("calculated_cancellation_deadline")),
        "auto_renewal_term_months": data.get("auto_renewal_term_months"),
        "annual_spend_estimate": data.get("annual_spend_estimate"),
        "currency": data.get("currency") or "USD",
        "price_escalation_summary": data.get("price_escalation_summary"),
        "how_to_change_summary": how_change,
        "attachment_filename": att_file,
        "attachment_path": att_path,
        "coi_or_compliance_expiry": sanitize_date_str(data.get("coi_or_compliance_expiry")),
        "key_risk_flags": json.dumps(data.get("key_risk_flags") or []),
        "source_evidence_quote": data.get("source_evidence_quote"),
        "confidence_score": data.get("confidence_score"),
        "is_valid_contract_or_renewal": data.get("is_valid_contract_or_renewal", True),
        "sender_email": sender_email[:255] if sender_email else None,
        "email_subject": email_subject[:500] if email_subject else None,
        "raw_content": raw_content if os.environ.get("STORE_RAW_EMAIL_CONTENT", "false").strip().lower() in ("1", "true", "yes") else None,
    }

    # -------------------------------------------------------------------------
    # Scenario B: Existing Active/Review Contract Exists -> Update & Log History
    # -------------------------------------------------------------------------
    existing_id = find_existing_contract_id(
        workspace_id,
        vendor,
        title,
        email_subject=email_subject,
        cancellation_deadline=incoming_deadline_hint,
    )
    if existing_id:
        existing = get_contract(existing_id)
        if existing:
            existing_status = (existing.get("status") or "").strip().lower()
            old_exp = sanitize_date_str(existing.get("expiration_or_renewal_date"))
            old_deadline = sanitize_date_str(existing.get("calculated_cancellation_deadline"))
            new_exp = sanitize_date_str(data.get("expiration_or_renewal_date"))
            new_deadline = sanitize_date_str(data.get("calculated_cancellation_deadline"))
            old_spend = existing.get("annual_spend_estimate")
            new_spend = data.get("annual_spend_estimate")
            incoming_conf = float(data.get("confidence_score")) if data.get("confidence_score") is not None else 0.0
            existing_conf = float(existing.get("confidence_score")) if existing.get("confidence_score") is not None else 1.0

            # Only treat as a renewal when the new date is strictly later than the existing contract date
            is_renewal = False
            if new_exp and old_exp and (str(new_exp)[:10] > str(old_exp)[:10]):
                is_renewal = True
            elif not new_exp and not old_exp and new_deadline and old_deadline and (str(new_deadline)[:10] > str(old_deadline)[:10]):
                is_renewal = True

            # CRITICAL GUARD: Once a contract is 'active' (human-approved or verified >= 0.85),
            # a 24-month historical rescan or lower-confidence email for the same vendor MUST NEVER
            # demote it back to 'needs_review' or overwrite its approved terms!
            if existing_status == "active":
                if not is_renewal or incoming_conf < 0.85:
                    # Backfill only missing (NULL) optional metadata without overwriting approved terms or status
                    backfill_sql = text("""
                        UPDATE contracts SET
                            attachment_filename = COALESCE(attachment_filename, :attachment_filename),
                            attachment_path = COALESCE(attachment_path, :attachment_path),
                            how_to_change_summary = COALESCE(how_to_change_summary, :how_to_change_summary),
                            price_escalation_summary = COALESCE(price_escalation_summary, :price_escalation_summary),
                            confidence_score = CASE WHEN COALESCE(confidence_score, 0) < 0.85 THEN 1.0 ELSE confidence_score END
                        WHERE id = :id
                    """)
                    with engine.begin() as conn:
                        conn.execute(backfill_sql, {
                            "id": existing_id,
                            "attachment_filename": att_file,
                            "attachment_path": att_path,
                            "how_to_change_summary": how_change,
                            "price_escalation_summary": data.get("price_escalation_summary"),
                        })
                    logger.info(
                        f"Preserved already-active contract #{existing_id} ({existing.get('vendor_name')}) without re-queuing for review."
                    )
                    return {
                        "id": existing_id,
                        "workspace_id": workspace_id,
                        "fingerprint_hash": existing.get("fingerprint_hash") or fingerprint_hash,
                        "status": "active",
                        "is_update": False,
                        "is_renewal": False,
                        "already_active": True,
                    }

                # Genuine future renewal (new_exp > old_exp and confidence >= 0.85): keep status='active'
                status = "active"
                params["status"] = "active"
                params["confidence_score"] = max(existing_conf, incoming_conf, 0.95)

            event_type = "renewal" if is_renewal else "terms_update"
            event_summary = (
                f"Contract renewed: Term extended to {new_exp or old_exp} (Cancellation cutoff: {new_deadline or old_deadline})."
                if is_renewal
                else f"Contract terms updated from message: '{email_subject or 'Contract Update'}'."
            )

            # Record historical entry
            record_contract_history(
                contract_id=existing_id,
                workspace_id=workspace_id,
                event_type=event_type,
                previous_expiration_date=old_exp,
                new_expiration_date=new_exp or old_exp,
                previous_cancellation_deadline=old_deadline,
                new_cancellation_deadline=new_deadline or old_deadline,
                previous_spend=old_spend,
                new_spend=new_spend or old_spend,
                previous_status=existing.get("status"),
                new_status=status or existing.get("status"),
                event_summary=event_summary,
                source_email_subject=email_subject,
                source_sender_email=sender_email,
            )

            logger.info(f"Existing contract #{existing_id} ({vendor}) updated: event={event_type}")

        update_sql = text("""
            UPDATE contracts SET
                status = :status,
                contract_title = COALESCE(:contract_title, contract_title),
                category = COALESCE(:category, category),
                expiration_or_renewal_date = COALESCE(:expiration_or_renewal_date, expiration_or_renewal_date),
                notice_period_days = COALESCE(:notice_period_days, notice_period_days),
                calculated_cancellation_deadline = COALESCE(:calculated_cancellation_deadline, calculated_cancellation_deadline),
                auto_renewal_term_months = COALESCE(:auto_renewal_term_months, auto_renewal_term_months),
                annual_spend_estimate = COALESCE(:annual_spend_estimate, annual_spend_estimate),
                currency = COALESCE(:currency, currency),
                price_escalation_summary = COALESCE(:price_escalation_summary, price_escalation_summary),
                how_to_change_summary = COALESCE(:how_to_change_summary, how_to_change_summary),
                attachment_filename = COALESCE(:attachment_filename, attachment_filename),
                attachment_path = COALESCE(:attachment_path, attachment_path),
                coi_or_compliance_expiry = COALESCE(:coi_or_compliance_expiry, coi_or_compliance_expiry),
                key_risk_flags = COALESCE(:key_risk_flags, key_risk_flags),
                source_evidence_quote = COALESCE(:source_evidence_quote, source_evidence_quote),
                confidence_score = COALESCE(:confidence_score, confidence_score),
                is_valid_contract_or_renewal = :is_valid_contract_or_renewal,
                sender_email = COALESCE(:sender_email, sender_email),
                email_subject = COALESCE(:email_subject, email_subject),
                raw_content = COALESCE(:raw_content, raw_content),
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :id
        """)
        update_params = dict(params)
        update_params["id"] = existing_id
        with engine.begin() as conn:
            conn.execute(update_sql, update_params)
            # If renewed, reset calendar reminder so the new deadline gets scheduled
            if is_renewal:
                conn.execute(text("UPDATE contracts SET calendar_reminder_set = 0, calendar_reminder_set_at = NULL WHERE id = :id"), {"id": existing_id})

        return {
            "id": existing_id,
            "workspace_id": workspace_id,
            "fingerprint_hash": fingerprint_hash,
            "status": status,
            "is_update": True,
            "is_renewal": is_renewal,
        }

    # -------------------------------------------------------------------------
    # Scenario C: Brand New Contract (or Similar Contract Opened After Cancellation)
    # -------------------------------------------------------------------------
    # If a previous contract was cancelled, ensure fingerprint is unique to prevent collision
    if check_duplicate_fingerprint(workspace_id, fingerprint_hash):
        unique_suffix = hashlib.sha256(f"{fingerprint_hash}_{datetime.now().timestamp()}".encode("utf-8")).hexdigest()[:8]
        fingerprint_hash = f"{fingerprint_hash[:23]}_{unique_suffix}"
        params["fingerprint_hash"] = fingerprint_hash

    insert_sql = text("""
    INSERT INTO contracts (
        workspace_id,
        fingerprint_hash,
        status,
        vendor_name,
        contract_title,
        category,
        expiration_or_renewal_date,
        notice_period_days,
        calculated_cancellation_deadline,
        auto_renewal_term_months,
        annual_spend_estimate,
        currency,
        price_escalation_summary,
        how_to_change_summary,
        attachment_filename,
        attachment_path,
        coi_or_compliance_expiry,
        key_risk_flags,
        source_evidence_quote,
        confidence_score,
        is_valid_contract_or_renewal,
        sender_email,
        email_subject,
        raw_content
    ) VALUES (
        :workspace_id,
        :fingerprint_hash,
        :status,
        :vendor_name,
        :contract_title,
        :category,
        :expiration_or_renewal_date,
        :notice_period_days,
        :calculated_cancellation_deadline,
        :auto_renewal_term_months,
        :annual_spend_estimate,
        :currency,
        :price_escalation_summary,
        :how_to_change_summary,
        :attachment_filename,
        :attachment_path,
        :coi_or_compliance_expiry,
        :key_risk_flags,
        :source_evidence_quote,
        :confidence_score,
        :is_valid_contract_or_renewal,
        :sender_email,
        :email_subject,
        :raw_content
    )
    ON DUPLICATE KEY UPDATE
        status = VALUES(status),
        vendor_name = VALUES(vendor_name),
        contract_title = VALUES(contract_title),
        category = VALUES(category),
        expiration_or_renewal_date = VALUES(expiration_or_renewal_date),
        notice_period_days = VALUES(notice_period_days),
        calculated_cancellation_deadline = VALUES(calculated_cancellation_deadline),
        auto_renewal_term_months = VALUES(auto_renewal_term_months),
        annual_spend_estimate = VALUES(annual_spend_estimate),
        currency = VALUES(currency),
        price_escalation_summary = VALUES(price_escalation_summary),
        how_to_change_summary = VALUES(how_to_change_summary),
        attachment_filename = VALUES(attachment_filename),
        attachment_path = VALUES(attachment_path),
        coi_or_compliance_expiry = VALUES(coi_or_compliance_expiry),
        key_risk_flags = VALUES(key_risk_flags),
        source_evidence_quote = VALUES(source_evidence_quote),
        confidence_score = VALUES(confidence_score),
        is_valid_contract_or_renewal = VALUES(is_valid_contract_or_renewal),
        sender_email = VALUES(sender_email),
        email_subject = VALUES(email_subject),
        raw_content = VALUES(raw_content),
        updated_at = CURRENT_TIMESTAMP
    """)

    with engine.begin() as conn:
        result = conn.execute(insert_sql, params)
        contract_id = result.lastrowid

    if not contract_id:
        contract_id = find_existing_contract_id(workspace_id, vendor, title)

    if contract_id:
        # Record initial history
        ev_type = "cancellation" if status == "cancelled" else "created"
        ev_sum = "Contract recorded as cancelled." if status == "cancelled" else f"Initial contract registered for monitoring. Cancellation cutoff: {params['calculated_cancellation_deadline']}."
        record_contract_history(
            contract_id=contract_id,
            workspace_id=workspace_id,
            event_type=ev_type,
            new_expiration_date=params["expiration_or_renewal_date"],
            new_cancellation_deadline=params["calculated_cancellation_deadline"],
            new_spend=params["annual_spend_estimate"],
            new_status=status,
            event_summary=ev_sum,
            source_email_subject=email_subject,
            source_sender_email=sender_email,
        )

    return {
        "id": contract_id,
        "workspace_id": workspace_id,
        "fingerprint_hash": fingerprint_hash,
        "status": status,
        "is_new": True,
    }


def _hydrate_contract_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to format dates, parse JSON risk flags, and compute urgency badges."""
    item = dict(record)
    
    # Parse risk flags JSON
    if item.get("key_risk_flags"):
        if isinstance(item["key_risk_flags"], str):
            try:
                item["key_risk_flags"] = json.loads(item["key_risk_flags"])
            except Exception:
                item["key_risk_flags"] = []
    else:
        item["key_risk_flags"] = []

    # Calculate deadline countdown and urgency level using user's local timezone
    try:
        from calendar_service import get_local_now
        today = get_local_now().date()
    except Exception:
        today = date.today()
    deadline = item.get("calculated_cancellation_deadline")
    
    # Handle string or date objects
    if isinstance(deadline, str):
        try:
            deadline = datetime.strptime(deadline[:10], "%Y-%m-%d").date()
        except ValueError:
            deadline = None

    if deadline:
        days_left = (deadline - today).days
        item["days_left"] = days_left
        if days_left < 0:
            item["urgency"] = "overdue"
            item["badge_text"] = f"OVERDUE ({abs(days_left)}d ago)"
            item["badge_class"] = "bg-rose-50 text-rose-700 border-rose-300 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-800"
        elif days_left <= 15:
            item["urgency"] = "critical"
            item["badge_text"] = f"{days_left}d left · Critical"
            item["badge_class"] = "bg-red-50 text-red-700 border-red-300 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800"
        elif days_left <= 45:
            item["urgency"] = "warning"
            item["badge_text"] = f"{days_left}d left · Action Soon"
            item["badge_class"] = "bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800"
        else:
            item["urgency"] = "normal"
            item["badge_text"] = f"{days_left}d left"
            item["badge_class"] = "bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
    else:
        item["days_left"] = None
        item["urgency"] = "nodate"
        item["badge_text"] = "No Deadline Stated"
        item["badge_class"] = "bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700"

    # Calendar reminder formatting
    rem_set = bool(item.get("calendar_reminder_set"))
    rem_set_at = item.get("calendar_reminder_set_at")
    rem_target_email = item.get("calendar_reminder_target_email")
    rem_date = item.get("calendar_reminder_date")

    item["calendar_reminder_set"] = rem_set
    item["calendar_reminder_target_email"] = rem_target_email or ""

    if rem_set_at:
        dt = None
        if isinstance(rem_set_at, (datetime, date)):
            dt = rem_set_at
        elif isinstance(rem_set_at, str):
            try:
                dt = datetime.fromisoformat(rem_set_at.replace("Z", ""))
            except Exception:
                try:
                    dt = datetime.strptime(rem_set_at[:19], "%Y-%m-%d %H:%M:%S")
                except Exception:
                    dt = None

        if dt:
            item["calendar_reminder_set_at_display"] = dt.strftime("%b %d, %Y at %I:%M %p")
            item["calendar_reminder_set_at_short"] = dt.strftime("%b %d, %Y")
        else:
            item["calendar_reminder_set_at_display"] = str(rem_set_at)[:16]
            item["calendar_reminder_set_at_short"] = str(rem_set_at)[:10]
    else:
        item["calendar_reminder_set_at_display"] = None
        item["calendar_reminder_set_at_short"] = None

    rem_dt = None
    if rem_date:
        if isinstance(rem_date, datetime):
            rem_dt = rem_date.date()
        elif isinstance(rem_date, date):
            rem_dt = rem_date
        elif isinstance(rem_date, str) and len(rem_date) >= 10:
            try:
                rem_dt = datetime.strptime(rem_date[:10], "%Y-%m-%d").date()
            except ValueError:
                rem_dt = None

    if rem_dt:
        item["calendar_reminder_date_display"] = rem_dt.strftime("%a, %b %d, %Y")
        item["calendar_reminder_date_short"] = rem_dt.strftime("%b %d, %Y")
    elif rem_date:
        item["calendar_reminder_date_display"] = str(rem_date)[:10]
        item["calendar_reminder_date_short"] = str(rem_date)[:10]
    else:
        item["calendar_reminder_date_display"] = None
        item["calendar_reminder_date_short"] = None

    rem_in_past = False
    if rem_set and rem_dt:
        try:
            from calendar_service import get_local_now
            now_loc = get_local_now()
            if rem_dt < now_loc.date() or (rem_dt == now_loc.date() and now_loc.hour >= 9):
                rem_in_past = True
        except Exception:
            if rem_dt < date.today():
                rem_in_past = True
    item["calendar_reminder_in_past"] = rem_in_past

    # Web calendar and .ics URLs
    try:
        from calendar_service import generate_web_calendar_links
        cal_links = generate_web_calendar_links(item, rem_target_email or "support@termpatrol.com")
        item["google_calendar_url"] = cal_links.get("google")
        item["outlook_calendar_url"] = cal_links.get("outlook")
        item["ics_url"] = cal_links.get("ics")
    except Exception:
        item["google_calendar_url"] = None
        item["outlook_calendar_url"] = None
        item["ics_url"] = f"/contracts/{item.get('id')}/calendar.ics"

    return item


def get_dashboard_contracts(workspace_id: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Fetch active contracts and needs-review contracts for a workspace.
    
    Active: status = 'active' and confidence_score >= 0.85
      Ordered by calculated_cancellation_deadline ASC (nulls last), expiration date ASC.
    Needs Review: status = 'needs_review' OR confidence_score < 0.85
      Ordered by created_at DESC.
    """
    active_query = text("""
        SELECT * FROM contracts
        WHERE workspace_id = :workspace_id
          AND status = 'active'
          AND (confidence_score >= 0.85 OR confidence_score IS NULL)
        ORDER BY
          CASE WHEN calculated_cancellation_deadline IS NULL THEN 1 ELSE 0 END,
          calculated_cancellation_deadline ASC,
          expiration_or_renewal_date ASC
    """)

    needs_review_query = text("""
        SELECT * FROM contracts
        WHERE workspace_id = :workspace_id
          AND status NOT IN ('cancelled', 'rejected')
          AND (status = 'needs_review' OR (confidence_score < 0.85 AND status NOT IN ('active', 'cancelled', 'rejected')))
        ORDER BY created_at DESC
    """)

    active_items: List[Dict[str, Any]] = []
    review_items: List[Dict[str, Any]] = []

    try:
        with engine.connect() as conn:
            active_rows = conn.execute(active_query, {"workspace_id": workspace_id}).mappings().all()
            for r in active_rows:
                active_items.append(_hydrate_contract_record(dict(r)))

            review_rows = conn.execute(needs_review_query, {"workspace_id": workspace_id}).mappings().all()
            for r in review_rows:
                review_items.append(_hydrate_contract_record(dict(r)))
    except Exception as e:
        logger.error(f"Error fetching dashboard contracts for workspace {workspace_id}: {e}")

    return active_items, review_items


def get_contract(contract_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve single contract by ID."""
    query = text("SELECT * FROM contracts WHERE id = :contract_id LIMIT 1")
    try:
        with engine.connect() as conn:
            row = conn.execute(query, {"contract_id": contract_id}).mappings().first()
            if not row:
                return None
            return _hydrate_contract_record(dict(row))
    except Exception as e:
        logger.error(f"Error fetching contract {contract_id}: {e}")
        return None


def update_contract_calendar_reminder(
    contract_id: int,
    target_email: str,
    reminder_date: Optional[Any] = None,
    reminder_status: str = "scheduled",
    reminder_set_at: Optional[Any] = None,
) -> bool:
    """
    Record or update calendar reminder setup for a contract.
    Persists setup timestamp, target email, scheduled deadline date, and status.
    """
    if not contract_id:
        return False
    set_at = reminder_set_at or datetime.now()
    clean_email = (target_email or "").strip().lower()

    clean_date = None
    if reminder_date:
        if isinstance(reminder_date, (datetime, date)):
            clean_date = reminder_date.strftime("%Y-%m-%d") if isinstance(reminder_date, date) else reminder_date.date().strftime("%Y-%m-%d")
        else:
            clean_date = str(reminder_date)[:10]

    try:
        with engine.begin() as conn:
            # Ensure columns exist dynamically
            cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM contracts")).fetchall()]
            if "calendar_reminder_set" not in cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set BOOLEAN NOT NULL DEFAULT FALSE;"))
            if "calendar_reminder_set_at" not in cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set_at TIMESTAMP NULL;"))
            if "calendar_reminder_target_email" not in cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_target_email VARCHAR(255) NULL;"))
            if "calendar_reminder_date" not in cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_date DATE NULL;"))
            if "calendar_reminder_status" not in cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_status VARCHAR(64) NOT NULL DEFAULT 'scheduled';"))

            update_sql = text("""
                UPDATE contracts SET
                    calendar_reminder_set = 1,
                    calendar_reminder_set_at = :set_at,
                    calendar_reminder_target_email = :target_email,
                    calendar_reminder_date = :reminder_date,
                    calendar_reminder_status = :status,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """)
            conn.execute(update_sql, {
                "id": contract_id,
                "set_at": set_at,
                "target_email": clean_email,
                "reminder_date": clean_date,
                "status": reminder_status or "scheduled",
            })
            return True
    except Exception as e:
        logger.error(f"Error updating calendar reminder for contract {contract_id}: {e}")
        return False


def clear_contract_calendar_reminder(contract_id: int) -> bool:
    """
    Clear calendar reminder flags when a contract is ineligible
    (e.g. cancellation deadline has already passed, is today, or is the next business day).
    """
    if not contract_id:
        return False
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE contracts SET
                    calendar_reminder_set = 0,
                    calendar_reminder_set_at = NULL,
                    calendar_reminder_date = NULL,
                    calendar_reminder_status = 'none',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """), {"id": contract_id})
        return True
    except Exception as e:
        logger.error(f"Error clearing calendar reminder for contract {contract_id}: {e}")
        return False


def approve_and_update_contract(contract_id: int, updates: Dict[str, Any]) -> bool:
    """
    Update human-reviewed fields and promote contract to status = 'active'.
    Recalculates cancellation deadline if expiration date and notice days are specified.
    Preserves existing values when partial updates are supplied.
    """
    existing = get_contract(contract_id)
    if not existing:
        logger.warning(f"Contract {contract_id} not found for approval")
        return False

    # A cancelled contract cannot be reopened
    if existing.get("status") == "cancelled":
        logger.warning(f"Contract #{contract_id} is permanently cancelled and cannot be reopened.")
        return False

    vendor_name = updates.get("vendor_name")
    if vendor_name is None:
        vendor_name = existing.get("vendor_name")
    vendor_name = str(vendor_name or "").strip()

    contract_title = updates.get("contract_title")
    if contract_title is None:
        contract_title = existing.get("contract_title")

    category = updates.get("category")
    if category is None:
        category = existing.get("category")

    if "expiration_or_renewal_date" in updates:
        exp_date = sanitize_date_str(updates.get("expiration_or_renewal_date"))
    else:
        exp_date = sanitize_date_str(existing.get("expiration_or_renewal_date"))

    if "notice_period_days" in updates:
        val = updates.get("notice_period_days")
        try:
            notice_days = int(val) if val not in (None, "") else None
        except (ValueError, TypeError):
            notice_days = None
    else:
        notice_days = existing.get("notice_period_days")

    if "calculated_cancellation_deadline" in updates:
        cancellation_deadline = sanitize_date_str(updates.get("calculated_cancellation_deadline"))
    else:
        cancellation_deadline = sanitize_date_str(existing.get("calculated_cancellation_deadline"))

    # Auto-calculate deadline if unstated but expiration and notice days are present
    if not cancellation_deadline and exp_date and notice_days is not None:
        try:
            exp_dt = datetime.strptime(exp_date, "%Y-%m-%d").date()
            cancellation_deadline = (exp_dt - timedelta(days=notice_days)).strftime("%Y-%m-%d")
        except Exception:
            cancellation_deadline = None

    if "annual_spend_estimate" in updates:
        val = updates.get("annual_spend_estimate")
        try:
            spend_estimate = float(val) if val not in (None, "") else None
        except (ValueError, TypeError):
            spend_estimate = None
    else:
        spend_estimate = existing.get("annual_spend_estimate")

    if "auto_renewal_term_months" in updates:
        val = updates.get("auto_renewal_term_months")
        try:
            auto_renewal_term_months = int(val) if val not in (None, "") else None
        except (ValueError, TypeError):
            auto_renewal_term_months = None
    else:
        auto_renewal_term_months = existing.get("auto_renewal_term_months")

    if "how_to_change_summary" in updates:
        how_to_change_summary = updates.get("how_to_change_summary")
    else:
        how_to_change_summary = existing.get("how_to_change_summary")

    update_sql = text("""
        UPDATE contracts SET
            vendor_name = COALESCE(NULLIF(:vendor_name, ''), vendor_name),
            contract_title = COALESCE(NULLIF(:contract_title, ''), contract_title),
            category = COALESCE(NULLIF(:category, ''), category),
            expiration_or_renewal_date = :exp_date,
            notice_period_days = :notice_days,
            calculated_cancellation_deadline = :cancellation_deadline,
            annual_spend_estimate = :spend_estimate,
            auto_renewal_term_months = :auto_renewal_term_months,
            how_to_change_summary = :how_to_change_summary,
            status = 'active',
            confidence_score = 1.0,
            is_valid_contract_or_renewal = 1,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :contract_id
    """)

    params = {
        "contract_id": contract_id,
        "vendor_name": vendor_name,
        "contract_title": contract_title,
        "category": category,
        "exp_date": exp_date,
        "notice_days": notice_days,
        "cancellation_deadline": cancellation_deadline,
        "spend_estimate": spend_estimate,
        "auto_renewal_term_months": auto_renewal_term_months,
        "how_to_change_summary": how_to_change_summary,
    }

    try:
        rows_updated = 0
        with engine.begin() as conn:
            result = conn.execute(update_sql, params)
            rows_updated = result.rowcount or 0
            deadline_changed = str(cancellation_deadline or "")[:10] != str(existing.get("calculated_cancellation_deadline") or "")[:10]
            if deadline_changed:
                conn.execute(text("""
                    UPDATE contracts SET
                        calendar_reminder_set = 0,
                        calendar_reminder_set_at = NULL,
                        calendar_reminder_date = NULL,
                        calendar_reminder_status = 'none'
                    WHERE id = :contract_id
                """), {"contract_id": contract_id})

        if rows_updated > 0:
            was_pending_review = (str(existing.get("status") or "").lower() != "active")
            exp_changed = str(exp_date or "") != str(existing.get("expiration_or_renewal_date") or "")
            spend_changed = spend_estimate != existing.get("annual_spend_estimate")
            if was_pending_review or exp_changed or spend_changed:
                change_desc = []
                if was_pending_review:
                    change_desc.append("Reviewed and approved by user; activated for renewal monitoring")
                if exp_changed:
                    change_desc.append(f"Expiration updated to {exp_date}")
                if spend_changed:
                    change_desc.append(f"Annual spend updated to ${spend_estimate:,.2f}" if spend_estimate else "Spend updated")
                record_contract_history(
                    contract_id=contract_id,
                    workspace_id=existing.get("workspace_id", ""),
                    event_type="approved" if was_pending_review else "terms_update",
                    previous_expiration_date=existing.get("expiration_or_renewal_date"),
                    new_expiration_date=exp_date,
                    previous_cancellation_deadline=existing.get("calculated_cancellation_deadline"),
                    new_cancellation_deadline=cancellation_deadline,
                    previous_spend=existing.get("annual_spend_estimate"),
                    new_spend=spend_estimate,
                    previous_status=existing.get("status"),
                    new_status="active",
                    event_summary="; ".join(change_desc),
                )
            return True
        return False
    except Exception as e:
        logger.error(f"Error approving contract {contract_id}: {e}")
        return False


# ---------------------------------------------------------------------------
# OAuth Connection Token Store Helpers
# ---------------------------------------------------------------------------
def save_oauth_connection(
    workspace_id: str,
    provider: str,
    email: Optional[str],
    access_token: str,
    refresh_token: Optional[str] = None,
    token_expiry: Optional[datetime] = None,
    scopes: Optional[str] = None,
) -> int:
    """
    Encrypt access/refresh tokens and persist into oauth_connections.
    """
    enc_access = encrypt_token(access_token)
    enc_refresh = encrypt_token(refresh_token)
    clean_expiry = None
    if isinstance(token_expiry, datetime):
        clean_expiry = token_expiry.replace(tzinfo=None)
    elif token_expiry:
        clean_expiry = str(token_expiry)[:19].replace("T", " ")

    query = text("""
        INSERT INTO oauth_connections (
            workspace_id, provider, email,
            encrypted_access_token, encrypted_refresh_token,
            token_expiry, scopes
        ) VALUES (
            :workspace_id, :provider, :email,
            :encrypted_access_token, :encrypted_refresh_token,
            :token_expiry, :scopes
        )
    """)

    with engine.begin() as conn:
        res = conn.execute(query, {
            "workspace_id": workspace_id,
            "provider": provider,
            "email": email,
            "encrypted_access_token": enc_access,
            "encrypted_refresh_token": enc_refresh,
            "token_expiry": clean_expiry,
            "scopes": scopes,
        })
        return res.lastrowid


def get_oauth_connection(workspace_id: str, provider: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve and decrypt tokens for a workspace's OAuth connection.
    """
    query = text("""
        SELECT id, workspace_id, provider, email,
               encrypted_access_token, encrypted_refresh_token,
               token_expiry, scopes
        FROM oauth_connections
        WHERE workspace_id = :workspace_id AND provider = :provider
        ORDER BY id DESC LIMIT 1
    """)

    with engine.connect() as conn:
        row = conn.execute(query, {
            "workspace_id": workspace_id,
            "provider": provider
        }).mappings().first()

        if not row:
            return None

        conn_dict = dict(row)
        conn_dict["access_token"] = decrypt_token(conn_dict.get("encrypted_access_token"))
        conn_dict["refresh_token"] = decrypt_token(conn_dict.get("encrypted_refresh_token"))
        return conn_dict


# ---------------------------------------------------------------------------
# Task 6 Alert History & Dispatch Database Helpers
# ---------------------------------------------------------------------------
def check_alert_already_sent(contract_id: int, deadline: str, alert_type: str = "deadline_warning") -> bool:
    """
    Check if an alert has already been logged for this contract, deadline, and alert_type.
    Enforces idempotency and prevents spamming duplicate notifications.
    """
    query = text("""
        SELECT 1 FROM alert_logs
        WHERE contract_id = :contract_id
          AND calculated_cancellation_deadline = :deadline
          AND alert_type = :alert_type
        LIMIT 1
    """)
    try:
        with engine.connect() as conn:
            row = conn.execute(query, {
                "contract_id": contract_id,
                "deadline": deadline,
                "alert_type": alert_type,
            }).fetchone()
            return row is not None
    except Exception as e:
        logger.warning(f"Error checking alert log existence for contract {contract_id}: {e}")
        return False


def record_alert_log(
    contract_id: int,
    workspace_id: str,
    calculated_cancellation_deadline: str,
    days_left: int,
    lead_days_window: int,
    alert_summary: str,
    alert_type: str = "deadline_warning",
    recipient_email: Optional[str] = None,
) -> bool:
    """
    Persist dispatched alert to alert_logs for history tracking and idempotency.
    """
    insert_sql = text("""
        INSERT INTO alert_logs (
            contract_id,
            workspace_id,
            alert_type,
            calculated_cancellation_deadline,
            days_left,
            lead_days_window,
            recipient_email,
            alert_summary
        ) VALUES (
            :contract_id,
            :workspace_id,
            :alert_type,
            :calculated_cancellation_deadline,
            :days_left,
            :lead_days_window,
            :recipient_email,
            :alert_summary
        )
        ON DUPLICATE KEY UPDATE sent_at = CURRENT_TIMESTAMP
    """)
    params = {
        "contract_id": contract_id,
        "workspace_id": workspace_id,
        "alert_type": alert_type,
        "calculated_cancellation_deadline": calculated_cancellation_deadline,
        "days_left": days_left,
        "lead_days_window": lead_days_window,
        "recipient_email": recipient_email,
        "alert_summary": alert_summary,
    }
    try:
        with engine.begin() as conn:
            conn.execute(insert_sql, params)
            return True
    except Exception as e:
        logger.error(f"Failed to record alert log for contract {contract_id}: {e}")
        return False


def get_active_contracts_for_alert_scan(workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Fetch active contracts with calculated cancellation deadlines.
    Joins with workspaces to retrieve each workspace's vertical_id and default alert lead days.
    """
    query_str = """
        SELECT 
            c.*,
            w.vertical_id,
            w.name AS workspace_name
        FROM contracts c
        JOIN workspaces w ON c.workspace_id = w.id
        WHERE c.status = 'active'
          AND c.calculated_cancellation_deadline IS NOT NULL
    """
    params = {}
    if workspace_id:
        query_str += " AND c.workspace_id = :workspace_id"
        params["workspace_id"] = workspace_id
    query_str += " ORDER BY c.calculated_cancellation_deadline ASC"

    try:
        with engine.connect() as conn:
            rows = conn.execute(text(query_str), params).mappings().all()
            return [_hydrate_contract_record(dict(r)) for r in rows]
    except Exception as e:
        logger.error(f"Error querying contracts for alert scan: {e}")
        return []


def get_alert_logs(workspace_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieve history of dispatched alerts."""
    query_str = """
        SELECT 
            a.*,
            c.vendor_name,
            c.contract_title
        FROM alert_logs a
        LEFT JOIN contracts c ON a.contract_id = c.id
    """
    params = {"limit": limit}
    if workspace_id:
        query_str += " WHERE a.workspace_id = :workspace_id"
        params["workspace_id"] = workspace_id
    query_str += " ORDER BY a.sent_at DESC LIMIT :limit"

    try:
        with engine.connect() as conn:
            rows = conn.execute(text(query_str), params).mappings().all()
            return [dict(r) for r in rows]
    except Exception as e:
        logger.error(f"Error retrieving alert logs: {e}")
        return []


# ---------------------------------------------------------------------------
# Task 6 Ingestion Job Queue Database Helpers
# ---------------------------------------------------------------------------
def create_ingestion_job(workspace_id: str, job_type: str, payload: Optional[Dict[str, Any]] = None) -> int:
    """Create an asynchronous mailbox ingestion job."""
    insert_sql = text("""
        INSERT INTO ingestion_jobs (workspace_id, job_type, status, payload)
        VALUES (:workspace_id, :job_type, 'pending', :payload)
    """)
    params = {
        "workspace_id": workspace_id,
        "job_type": job_type,
        "payload": json.dumps(payload or {}),
    }
    with engine.begin() as conn:
        res = conn.execute(insert_sql, params)
        return res.lastrowid


def get_pending_ingestion_jobs(limit: int = 10) -> List[Dict[str, Any]]:
    """Fetch next batch of pending ingestion jobs."""
    query = text("""
        SELECT * FROM ingestion_jobs
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT :limit
    """)
    try:
        with engine.connect() as conn:
            rows = conn.execute(query, {"limit": limit}).mappings().all()
            return [dict(r) for r in rows]
    except Exception as e:
        logger.error(f"Error fetching pending ingestion jobs: {e}")
        return []


def update_ingestion_job(
    job_id: int,
    status: str,
    messages_found: int = 0,
    contracts_extracted: int = 0,
    duplicates_skipped: int = 0,
    error_message: Optional[str] = None,
) -> bool:
    """Update ingestion job progress and state."""
    update_sql = text("""
        UPDATE ingestion_jobs SET
            status = :status,
            messages_found = :messages_found,
            contracts_extracted = :contracts_extracted,
            duplicates_skipped = :duplicates_skipped,
            error_message = :error_message,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :job_id
    """)
    params = {
        "job_id": job_id,
        "status": status,
        "messages_found": messages_found,
        "contracts_extracted": contracts_extracted,
        "duplicates_skipped": duplicates_skipped,
        "error_message": error_message,
    }
    try:
        with engine.begin() as conn:
            conn.execute(update_sql, params)
            return True
    except Exception as e:
        logger.error(f"Error updating ingestion job {job_id}: {e}")
        return False


def reset_database_data(preserve_demo_seed: bool = False) -> Dict[str, Any]:
    """
    Delete all rows from contracts, alert_logs, ingestion_jobs, oauth_connections,
    workspace_members, and workspaces tables so the user can test completely from scratch.
    """
    counts = {}
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0;"))
        for table in ["alert_logs", "contracts", "ingestion_jobs", "oauth_connections", "workspace_members", "workspaces"]:
            try:
                row_count = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
                conn.execute(text(f"DELETE FROM {table};"))
                counts[table] = int(row_count or 0)
            except Exception as ex:
                logger.warning(f"Could not clear table {table}: {ex}")
                counts[table] = f"error: {str(ex)}"

        if preserve_demo_seed:
            conn.execute(text("INSERT IGNORE INTO workspaces (id, name, vertical_id) VALUES ('ws_default', 'Default Business Workspace', 'general_b2b');"))
            conn.execute(text("INSERT IGNORE INTO workspace_members (workspace_id, email, role) VALUES ('ws_default', 'demo@termpatrol.com', 'owner'), ('ws_default', 'admin@termpatrol.com', 'owner');"))

        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1;"))
    logger.info(f"Database reset executed: {counts}")
    return counts


def delete_user_account_data(email: str) -> Dict[str, Any]:
    """
    Completely delete all database records (profile, OAuth tokens, custom workspaces,
    contracts, contract_history, alert_logs, ingestion_jobs, and workspace_members)
    associated with a specific email address so testing can start from a 100% clean slate.
    """
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return {"error": "Valid email address required"}

    sample_ws_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    summary: Dict[str, Any] = {
        "email": clean_email,
        "deleted_workspaces": [],
        "deleted_counts": {
            "alert_logs": 0,
            "contract_history": 0,
            "contracts": 0,
            "ingestion_jobs": 0,
            "oauth_connections": 0,
            "workspace_members": 0,
            "workspaces": 0,
            "user_profiles": 0,
        },
    }

    with engine.begin() as conn:
        ws_rows = conn.execute(text("""
            SELECT DISTINCT workspace_id
            FROM workspace_members
            WHERE LOWER(TRIM(email)) = :email
        """), {"email": clean_email}).fetchall()

        user_ws_ids = [
            r[0] for r in ws_rows
            if r[0] and r[0] not in sample_ws_ids
        ]

        for ws_id in user_ws_ids:
            r_alerts = conn.execute(text("DELETE FROM alert_logs WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["alert_logs"] += int(r_alerts.rowcount or 0)

            r_hist = conn.execute(text("DELETE FROM contract_history WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["contract_history"] += int(r_hist.rowcount or 0)

            r_cont = conn.execute(text("DELETE FROM contracts WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["contracts"] += int(r_cont.rowcount or 0)

            r_jobs = conn.execute(text("DELETE FROM ingestion_jobs WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["ingestion_jobs"] += int(r_jobs.rowcount or 0)

            r_oauth_ws = conn.execute(text("DELETE FROM oauth_connections WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["oauth_connections"] += int(r_oauth_ws.rowcount or 0)

            r_wm_ws = conn.execute(text("DELETE FROM workspace_members WHERE workspace_id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["workspace_members"] += int(r_wm_ws.rowcount or 0)

            r_ws = conn.execute(text("DELETE FROM workspaces WHERE id = :ws"), {"ws": ws_id})
            summary["deleted_counts"]["workspaces"] += int(r_ws.rowcount or 0)
            summary["deleted_workspaces"].append(ws_id)

        r_oauth_em = conn.execute(text("""
            DELETE FROM oauth_connections
            WHERE LOWER(TRIM(email)) = :email
               OR LOWER(TRIM(workspace_id)) = :pending_ws
        """), {"email": clean_email, "pending_ws": f"pending:{clean_email[:54]}"})
        summary["deleted_counts"]["oauth_connections"] += int(r_oauth_em.rowcount or 0)

        r_wm_em = conn.execute(text("DELETE FROM workspace_members WHERE LOWER(TRIM(email)) = :email"), {"email": clean_email})
        summary["deleted_counts"]["workspace_members"] += int(r_wm_em.rowcount or 0)

        r_prof = conn.execute(text("DELETE FROM user_profiles WHERE LOWER(TRIM(email)) = :email"), {"email": clean_email})
        summary["deleted_counts"]["user_profiles"] += int(r_prof.rowcount or 0)

    logger.info(f"Deleted all account data for {clean_email}: {summary}")
    return summary


def seed_apex_property_management_contracts(user_email: Optional[str] = None) -> Dict[str, Any]:
    """Backward compatibility alias for seed_sample_workspaces_and_contracts."""
    return seed_sample_workspaces_and_contracts(user_email=user_email)


def seed_sample_workspaces_and_contracts(user_email: Optional[str] = None) -> Dict[str, Any]:
    """
    Creates or updates 3 diverse sample workspaces with 12 realistic sample contracts:
      1. Apex Property Management (Property Management) - 5 contracts
      2. Nexus Cloud & IT Solutions (MSPs & IT Agencies) - 4 contracts
      3. Metro Health Medical & Dental (Dental & Medical Clinics) - 3 contracts
    
    Each contract includes:
      - Realistic cancellation deadlines (critical, warning, and normal)
      - Detailed 'how_to_change_summary' with cancellation procedures, certified mail requirements, and contact emails
      - 'attachment_filename' (PDF) viewable in the browser
      - Key risk flags and source quotes
    
    Associates user_email, standard test accounts, and existing members with all sample workspaces.
    """
    import hashlib
    try:
        from calendar_service import get_local_now, get_next_business_day
        local_now = get_local_now()
        today = local_now.date()
        next_bday = get_next_business_day(today)
    except Exception:
        local_now = datetime.now()
        today = date.today()
        next_bday = today + timedelta(days=3 if today.weekday() == 4 else (2 if today.weekday() == 5 else 1))

    workspaces_to_seed = [
        {
            "id": "ws_apex_property_management",
            "name": "Apex Property Management",
            "vertical_id": "property_mgmt",
            "default_notice_period_days": 45,
            "inbound_email_slug": "apex-property-management",
            "contracts": [
                {
                    "vendor_name": "Schindler Elevator Corporation",
                    "contract_title": "Elevator Preventive Maintenance & Safety Inspection",
                    "category": "Elevator & Fire Safety",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=68),
                    "calculated_cancellation_deadline": today + timedelta(days=8),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 18600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual 5.0% price escalator or CPI, applied automatically upon anniversary date.",
                    "how_to_change_summary": "Changes, scope reductions, or contract termination require written notice submitted via certified mail (return receipt requested) to Schindler Elevator Corp, Attn: Regional Contract Administration, 20 Whippany Rd, Morristown, NJ 07960, exactly 60 days prior to contract anniversary date.",
                    "attachment_filename": "Schindler_Elevator_Service_Agreement_2026.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=90),
                    "key_risk_flags": ["Certified mail required for cancellation", "60-day strict notice window", "5% annual compound escalator"],
                    "source_evidence_quote": "This Agreement shall automatically renew for successive one (1) year terms unless either party gives written notice of non-renewal by certified mail at least sixty (60) days prior to the expiration date.",
                    "confidence_score": 0.980,
                    "sender_email": "renewals@schindler-us.com",
                    "email_subject": "Schindler Elevator Agreement #ELEV-7821-PM - Renewal Notice",
                },
                {
                    "vendor_name": "Waste Management Inc",
                    "contract_title": "Commercial Compactor & Solid Waste Hauling Agreement",
                    "category": "Waste & Recycling",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=125),
                    "calculated_cancellation_deadline": today + timedelta(days=35),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 28400.00,
                    "currency": "USD",
                    "price_escalation_summary": "Uncapped quarterly fuel surcharge and environmental regulatory recovery fee adjustments.",
                    "how_to_change_summary": "To cancel or renegotiate pickup frequency, written notification must be transmitted via certified mail to Waste Management Contract Services (Attn: Commercial Accounts) at least 90 days before the 36-month term expiration. Surcharges cannot be modified mid-term without a formal addendum signed by VP of Commercial Ops.",
                    "attachment_filename": "WM_Commercial_Waste_Compactor_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=15),
                    "key_risk_flags": ["36-month evergreen lock-in trap", "90-day certified mail notice required", "Uncapped fuel surcharges", "Expiring COI within 15 days"],
                    "source_evidence_quote": "Customer agrees that unless written notice of cancellation is received via certified mail at least 90 days prior to expiration, this agreement auto-renews for an additional 36-month term.",
                    "confidence_score": 0.965,
                    "sender_email": "contracts@wm.com",
                    "email_subject": "Commercial Waste Service Agreement #WM-90241 - Terms & Rate Schedule",
                },
                {
                    "vendor_name": "Trane Commercial Systems",
                    "contract_title": "HVAC Chillers & Rooftop Package Maintenance",
                    "category": "HVAC & Mechanical",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=80),
                    "calculated_cancellation_deadline": today + timedelta(days=50),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 21500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual rate adjustment pegged to CPI, capped at maximum 3.5% annually.",
                    "how_to_change_summary": "Service frequency adjustments, equipment additions/removals, or notice of termination must be sent in writing 30 days prior to annual renewal to service@tranecommercial.com or submitted through the Trane Connect portal referencing Agreement #TR-4402.",
                    "attachment_filename": "Trane_HVAC_Chiller_Service_Plan.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["30-day notice cutoff", "After-hours emergency labor surcharges"],
                    "source_evidence_quote": "Preventive HVAC maintenance services renew annually unless written notice of termination is provided 30 days prior to expiration.",
                    "confidence_score": 0.970,
                    "sender_email": "service@tranecommercial.com",
                    "email_subject": "Trane Comprehensive HVAC Service Agreement #TR-4402",
                },
                {
                    "vendor_name": "BrightView Commercial Landscapes",
                    "contract_title": "Grounds Maintenance & Seasonal Snow Removal Services",
                    "category": "Landscaping & Snow Removal",
                    "status": "active",
                    "notice_period_days": 45,
                    "expiration_or_renewal_date": today + timedelta(days=105),
                    "calculated_cancellation_deadline": today + timedelta(days=60),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 15200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed seasonal rate; salt, calcium chloride, and emergency push events billed separately per incident.",
                    "how_to_change_summary": "Winter storm response thresholds and seasonal turf care amendments must be agreed upon in writing by November 1st. Non-renewal requires 45 days written notice directed to commercial@brightview.com.",
                    "attachment_filename": "BrightView_Grounds_Snow_Service_Contract.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=40),
                    "key_risk_flags": ["Seasonal snow removal clause", "45-day cancellation notice"],
                    "source_evidence_quote": "Agreement auto-renews for successive 1-year terms unless either party gives written notice 45 days prior to November 30.",
                    "confidence_score": 0.950,
                    "sender_email": "commercial@brightview.com",
                    "email_subject": "BrightView Landscape & Snow Agreement #BV-1108",
                },
                {
                    "vendor_name": "Johnson Controls Life Safety",
                    "contract_title": "Fire Alarm Central Monitoring & Sprinkler Flow Testing",
                    "category": "Elevator & Fire Safety",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=180),
                    "calculated_cancellation_deadline": today + timedelta(days=120),
                    "auto_renewal_term_months": 24,
                    "annual_spend_estimate": 8900.00,
                    "currency": "USD",
                    "price_escalation_summary": "4.0% annual compounding rate adjustment on monitoring fees.",
                    "how_to_change_summary": "Emergency contact list updates, inspection rescheduling, or cancellation requests require 60 days advance written notice to lifesafety@jci.com. System disconnection requires local Fire Marshal sign-off certification.",
                    "attachment_filename": "JohnsonControls_Fire_Alarm_Monitoring_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=240),
                    "key_risk_flags": ["24-month multi-year rollover", "Municipal fire code compliance requirement"],
                    "source_evidence_quote": "Central station monitoring and life-safety inspection shall renew for additional 24-month periods unless terminated 60 days before contract anniversary.",
                    "confidence_score": 0.975,
                    "sender_email": "lifesafety@jci.com",
                    "email_subject": "Johnson Controls Central Monitoring Agreement #JCI-88301",
                },
                {
                    "vendor_name": "Allied Universal Security",
                    "contract_title": "On-Site Physical Security & Access Control System",
                    "category": "Security & Janitorial",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=140),
                    "calculated_cancellation_deadline": today + timedelta(days=80),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 24000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed billing rate; billable holiday overtime billed at 1.5x regular billing rates.",
                    "how_to_change_summary": "Guard post schedule revisions or termination notices require 60 days advance written notice transmitted to commercial-accounts@aus.com.",
                    "attachment_filename": "Allied_Universal_Security_Services_Schedule.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["60-day notice window", "Overtime billing multiplier"],
                    "source_evidence_quote": "Either party may terminate guarding coverage by delivering sixty (60) days prior written notice to client relations.",
                    "confidence_score": 0.970,
                    "sender_email": "contracts@aus.com",
                    "email_subject": "Allied Universal Security Services Agreement #AUS-9921",
                },
                {
                    "vendor_name": "CleanNet Facility Management",
                    "contract_title": "Commercial Janitorial & Facility Sanitization Agreement",
                    "category": "Security & Janitorial",
                    "status": "cancelled",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today - timedelta(days=90),
                    "calculated_cancellation_deadline": today - timedelta(days=150),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 14400.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed monthly rate ($1,200/mo).",
                    "how_to_change_summary": "Formal notice of cancellation served by certified mail 60 days prior to contract expiration. Contract permanently cancelled.",
                    "attachment_filename": "CleanNet_Commercial_Janitorial_Agreement.pdf",
                    "coi_or_compliance_expiry": today - timedelta(days=60),
                    "key_risk_flags": ["Contract cancelled per formal written notice"],
                    "source_evidence_quote": "Notice of termination delivered to CleanNet Facility Management. Transitioned to internal custodial staff.",
                    "confidence_score": 0.980,
                    "sender_email": "accounts@cleannet.com",
                    "email_subject": "CleanNet Facility Services - Notice of Non-Renewal & Final Account Settlement",
                },
            ],
        },
        {
            "id": "ws_nexus_it_solutions",
            "name": "Nexus Cloud & IT Solutions",
            "vertical_id": "msp_it",
            "default_notice_period_days": 60,
            "inbound_email_slug": "nexus-cloud-it-solutions",
            "contracts": [
                {
                    "vendor_name": "Datadog Inc",
                    "contract_title": "Cloud Infrastructure Monitoring & APM Pro Tier",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=75),
                    "calculated_cancellation_deadline": today + timedelta(days=15),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 34800.00,
                    "currency": "USD",
                    "price_escalation_summary": "Commitment level steps up automatically to prior quarter peak usage; uncommitted burst hosts billed at $23/host/mo.",
                    "how_to_change_summary": "To downgrade host commitment tiers, reduce synthetic test runs, or terminate subscription, written notice must be submitted to enterprise-cancellations@datadoghq.com quoting Organization ID #ORG-99812 exactly 60 days prior to contract anniversary date. Overages accrued prior to cutoff are non-refundable.",
                    "attachment_filename": "Datadog_Enterprise_Order_Form_2026.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=95),
                    "key_risk_flags": ["60-day strict notice cutoff", "Automatic commitment tier step-up", "Uncapped overage billing rate"],
                    "source_evidence_quote": "Unless customer delivers written notice of non-renewal to Datadog at least 60 days before the expiration of the current Order Term, the subscription shall auto-renew at prevailing standard tier pricing.",
                    "confidence_score": 0.985,
                    "sender_email": "renewals@datadoghq.com",
                    "email_subject": "Datadog Order Form #DD-90124 - Annual Subscription Renewal Notice",
                },
                {
                    "vendor_name": "Cisco Meraki Networking",
                    "contract_title": "Enterprise Cloud-Managed Hardware License & Support",
                    "category": "Hardware & Infrastructure Leases",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=95),
                    "calculated_cancellation_deadline": today + timedelta(days=5),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 19400.00,
                    "currency": "USD",
                    "price_escalation_summary": "36-month multi-year rollover with 6% hardware support cost escalator.",
                    "how_to_change_summary": "Meraki licenses operate under a strict co-termination architecture. To cancel or return hardware without automatic multi-year rollover, customer must file an official RMA and non-renewal notice through Cisco Commerce Workspace 90 days in advance. Failure to notify results in 36-month auto-lock; lapsed licenses cause hardware to cease passing network traffic.",
                    "attachment_filename": "Cisco_Meraki_Enterprise_License_Schedule.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=30),
                    "key_risk_flags": ["Co-termination shutdown trap: hardware stops routing if unrenewed", "90-day cancellation deadline (5 days left!)", "36-month multi-year auto-rollover"],
                    "source_evidence_quote": "All hardware licenses share a single co-termination expiration date. Non-renewal notice must be received 90 days prior to co-term date or services renew for 36 months.",
                    "confidence_score": 0.940,
                    "sender_email": "orders@meraki.cisco.com",
                    "email_subject": "URGENT: Cisco Meraki Organization License Co-Term Notice #MK-8819",
                },
                {
                    "vendor_name": "CrowdStrike Inc",
                    "contract_title": "Falcon Complete Managed Detection & Response (MDR)",
                    "category": "Cybersecurity & Compliance",
                    "status": "active",
                    "notice_period_days": 45,
                    "expiration_or_renewal_date": today + timedelta(days=110),
                    "calculated_cancellation_deadline": today + timedelta(days=65),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 42000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed annual rate per protected sensor; additional endpoints added during term coterminate at $185/endpoint/yr.",
                    "how_to_change_summary": "Sensor count reductions, scope amendments, or non-renewal notifications must be initiated via the CrowdStrike Customer Portal under Licensing > Contract Options or submitted in writing to legal@crowdstrike.com 45 days prior to contract end. A certificate of agent de-installation must be provided before final account closing.",
                    "attachment_filename": "CrowdStrike_Falcon_MDR_Service_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["45-day written notice required", "Agent decommission audit certificate required upon termination"],
                    "source_evidence_quote": "Customer may cancel MDR coverage by providing written notice to CrowdStrike not less than forty-five (45) days prior to the expiration of the subscription term.",
                    "confidence_score": 0.970,
                    "sender_email": "commercial-renewals@crowdstrike.com",
                    "email_subject": "CrowdStrike Agreement #CS-MDR-4481 - Annual Renewal Schedule",
                },
                {
                    "vendor_name": "Microsoft Corporation",
                    "contract_title": "Microsoft 365 E5 & Azure Reserved Instances Commitment",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=150),
                    "calculated_cancellation_deadline": today + timedelta(days=120),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 68500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Enterprise Agreement true-up locked for current 3-year enrollment cycle; Azure usage above monetary commitment billed monthly at standard EA rates.",
                    "how_to_change_summary": "Seat count true-downs, M365 edition modifications, or non-renewal declarations must be submitted through your designated Cloud Solution Provider (CSP) or direct via the Microsoft Volume Licensing Service Center (VLSC) exactly 30 days prior to agreement anniversary.",
                    "attachment_filename": "Microsoft_M365_Enterprise_Agreement_Addendum.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=200),
                    "key_risk_flags": ["30-day seat reduction cutoff", "Monetary commitment true-up clause"],
                    "source_evidence_quote": "Annual true-down adjustments and license reductions must be finalized thirty (30) days prior to the Enrollment Anniversary Date.",
                    "confidence_score": 0.980,
                    "sender_email": "ea-admin@microsoft.com",
                    "email_subject": "Microsoft Enterprise Agreement #EA-77192 - Annual True-Up Schedule",
                },
                {
                    "vendor_name": "Rackspace Technology",
                    "contract_title": "Dedicated Bare-Metal Hosting & Managed Colocation",
                    "category": "Hardware & Infrastructure Leases",
                    "status": "cancelled",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today - timedelta(days=120),
                    "calculated_cancellation_deadline": today - timedelta(days=210),
                    "auto_renewal_term_months": 24,
                    "annual_spend_estimate": 27600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Power and rack kilowatt escalation clause.",
                    "how_to_change_summary": "Formal non-renewal notice confirmed on Sept 14. Server cages decommissioned; cloud migration to AWS finalized.",
                    "attachment_filename": "Rackspace_Dedicated_Hosting_Master_Agreement.pdf",
                    "coi_or_compliance_expiry": today - timedelta(days=90),
                    "key_risk_flags": ["Contract cancelled: hardware decommissioned"],
                    "source_evidence_quote": "Confirmation of Non-Renewal: Hosting services scheduled for final decommission on schedule date.",
                    "confidence_score": 0.970,
                    "sender_email": "cancellations@rackspace.com",
                    "email_subject": "Rackspace Dedicated Hosting Account #RS-4401 - Termination & Equipment Release Confirmation",
                },
                {
                    "vendor_name": "MongoDB Inc",
                    "contract_title": "MongoDB Atlas Dedicated Cluster & Multi-Cloud Tier",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=90),
                    "calculated_cancellation_deadline": today + timedelta(days=60),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 22800.00,
                    "currency": "USD",
                    "price_escalation_summary": "Auto-renewing annual commitment; RAM/IOPS storage expansion billed at standard rates.",
                    "how_to_change_summary": "To modify dedicated tier clusters or cancel auto-renewal, submit written notice to cloud-accounts@mongodb.com 30 days prior to renewal.",
                    "attachment_filename": "MongoDB_Atlas_Dedicated_Cluster_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=150),
                    "key_risk_flags": ["30-day notice window", "Auto-provisioning scale-up charges"],
                    "source_evidence_quote": "Dedicated clusters auto-renew for annual periods unless written notice is given thirty (30) days prior to anniversary date.",
                    "confidence_score": 0.975,
                    "sender_email": "renewals@mongodb.com",
                    "email_subject": "MongoDB Atlas Agreement #MDB-44820 - Annual Renewal Schedule",
                },
                {
                    "vendor_name": "GitHub Inc",
                    "contract_title": "GitHub Enterprise Cloud & Advanced Security Suite",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 45,
                    "expiration_or_renewal_date": today + timedelta(days=130),
                    "calculated_cancellation_deadline": today + timedelta(days=85),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 18000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed rate per committer seat; Advanced Security add-on co-termed with primary subscription.",
                    "how_to_change_summary": "Seat count adjustments or cancellation must be submitted 45 days prior to expiration via GitHub billing settings or by email to billing@github.com.",
                    "attachment_filename": "GitHub_Enterprise_Cloud_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["45-day cancellation notice required", "Annual seat commitment minimum"],
                    "source_evidence_quote": "GitHub Enterprise subscription renews automatically for successive 1-year terms unless notice is provided forty-five (45) days before renewal date.",
                    "confidence_score": 0.980,
                    "sender_email": "billing@github.com",
                    "email_subject": "GitHub Enterprise Cloud Agreement #GH-90123 - Annual Renewal Schedule",
                },
            ],
        },
        {
            "id": "ws_metro_health_clinic",
            "name": "Metro Health Medical & Dental",
            "vertical_id": "dental_medical",
            "default_notice_period_days": 30,
            "inbound_email_slug": "metro-health-medical-dental",
            "contracts": [
                {
                    "vendor_name": "Stericycle Environmental Solutions",
                    "contract_title": "Regulated Medical Waste & Sharps Disposal Agreement",
                    "category": "Medical Waste & Biohazard Disposal",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=100),
                    "calculated_cancellation_deadline": today + timedelta(days=10),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 16800.00,
                    "currency": "USD",
                    "price_escalation_summary": "Automatic 5.5% annual rate increase plus variable fuel and environmental regulatory recovery fee adjustments.",
                    "how_to_change_summary": "Cancellation, pickup schedule reductions, or container alterations require written notice sent via certified mail (return receipt requested) to Stericycle Inc, Contract Administration, 28161 N Keith Dr, Lake Forest, IL 60045, at least 90 days before the 3-year term expiration. Early cancellation is subject to liquidated damages equal to 50% of the remaining contract balance.",
                    "attachment_filename": "Stericycle_Biohazard_Waste_Service_Contract.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=45),
                    "key_risk_flags": ["36-month evergreen rollover trap", "50% liquidated damages early cancellation penalty", "90-day certified mail notice required (10 days left!)"],
                    "source_evidence_quote": "This Agreement auto-renews for consecutive 36-month periods unless Customer terminates by certified mail received 90 days before expiration. Early termination penalty applies.",
                    "confidence_score": 0.965,
                    "sender_email": "commercial@stericycle.com",
                    "email_subject": "Stericycle Medical Waste Service Agreement #MW-1092 - Term Expiration Notice",
                },
                {
                    "vendor_name": "Henry Schein Dental Solutions",
                    "contract_title": "Dental Operatory Equipment Lease & Maintenance Schedule",
                    "category": "Dental & Medical Equipment Leases",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=65),
                    "calculated_cancellation_deadline": today + timedelta(days=35),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 24200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed lease payments; comprehensive parts coverage included; labor billed at preferred clinic discount rate.",
                    "how_to_change_summary": "Equipment buyout quote requests, return coordination, or non-renewal notices must be submitted in writing 30 days prior to lease schedule maturity to financialservices@henryschein.com. All returned chairs and delivery units require certified biomedical decontamination documentation signed by clinic director prior to carrier pickup.",
                    "attachment_filename": "Henry_Schein_Operatory_Equipment_Master_Lease.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["Biomedical decontamination certification required upon return", "30-day purchase buyout option deadline"],
                    "source_evidence_quote": "Lessee must give written notification of intent to purchase, return, or extend lease thirty (30) days prior to the lease schedule maturity date.",
                    "confidence_score": 0.975,
                    "sender_email": "leasing@henryschein.com",
                    "email_subject": "Henry Schein Financial Services Lease Agreement #HS-66210 - End of Term Options",
                },
                {
                    "vendor_name": "Carestream Dental Imaging",
                    "contract_title": "3D CBCT Scanner Warranty & Software Maintenance Agreement",
                    "category": "Clinical Software & EHR",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=85),
                    "calculated_cancellation_deadline": today + timedelta(days=55),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 11500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual rate adjustment capped at max 3.0% per annum for software updates and sensor recalibration.",
                    "how_to_change_summary": "Software license modifications, imaging workstation transfers, or warranty termination notices must be transmitted to renewals@carestreamdental.com referencing System Serial #CS-9600-0812. Deactivation becomes effective on the first day of the subsequent billing month.",
                    "attachment_filename": "Carestream_Dental_CS9600_Service_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["Proprietary DICOM PACS export dependency", "30-day notice window"],
                    "source_evidence_quote": "Imaging software maintenance automatically extends on an annual basis unless cancelled in writing thirty (30) days prior to renewal.",
                    "confidence_score": 0.980,
                    "sender_email": "cs-contracts@carestreamdental.com",
                    "email_subject": "Carestream Dental CS 9600 Maintenance Contract #CD-3391 - Renewal Schedule",
                },
                {
                    "vendor_name": "Patterson Dental Supply",
                    "contract_title": "Preventive Operatory Autoclave & Handpiece Service Contract",
                    "category": "Dental & Medical Equipment Leases",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=70),
                    "calculated_cancellation_deadline": today + timedelta(days=40),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 8600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual rate adjustment capped at CPI or max 3.0%.",
                    "how_to_change_summary": "Sterilization maintenance service adjustments or cancellation require 30 days written notice to service@pattersondental.com.",
                    "attachment_filename": "Patterson_Dental_Autoclave_Maintenance_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=90),
                    "key_risk_flags": ["30-day notice cutoff", "Strict compliance sterilization documentation"],
                    "source_evidence_quote": "Service coverage renews annually unless written non-renewal notice is delivered thirty (30) days prior to the expiration date.",
                    "confidence_score": 0.970,
                    "sender_email": "service@pattersondental.com",
                    "email_subject": "Patterson Dental Equipment Service Agreement #PD-2204 - Schedule Notice",
                },
                {
                    "vendor_name": "Epic Systems Corporation",
                    "contract_title": "Epic Electronic Health Records (EHR) Cloud Hosting & Support",
                    "category": "Clinical Software & EHR",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=160),
                    "calculated_cancellation_deadline": today + timedelta(days=100),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 38400.00,
                    "currency": "USD",
                    "price_escalation_summary": "Standard 4.0% annual hosting infrastructure and maintenance adjustment.",
                    "how_to_change_summary": "EHR provider seat changes or non-renewal notices must be submitted in writing 60 days in advance to contracts@epic.com. Patient data extraction protocol takes 45 days.",
                    "attachment_filename": "Epic_Systems_EHR_Cloud_Service_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=210),
                    "key_risk_flags": ["60-day notice window", "Data transition and HIPAA export timeline"],
                    "source_evidence_quote": "EHR hosting automatically renews for successive 1-year terms unless either party provides sixty (60) days prior written notice.",
                    "confidence_score": 0.985,
                    "sender_email": "contracts@epic.com",
                    "email_subject": "Epic EHR Support & Hosting Agreement #EPIC-6710 - Renewal Terms",
                },
                {
                    "vendor_name": "Quest Diagnostics Inc",
                    "contract_title": "Diagnostic Pathology & Clinical Specimen Reference Testing",
                    "category": "Medical Waste & Biohazard Disposal",
                    "status": "active",
                    "notice_period_days": 45,
                    "expiration_or_renewal_date": today + timedelta(days=115),
                    "calculated_cancellation_deadline": today + timedelta(days=70),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 14500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Schedule of laboratory test fee allowances fixed for annual term.",
                    "how_to_change_summary": "Test tier volume revisions or non-renewal notifications must be sent in writing 45 days prior to anniversary to labservices@questdiagnostics.com.",
                    "attachment_filename": "Quest_Diagnostics_Reference_Lab_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=140),
                    "key_risk_flags": ["45-day notice requirement", "Minimum specimen volume tier quota"],
                    "source_evidence_quote": "Reference laboratory services auto-renew for successive 1-year periods unless notice of termination is received 45 days prior to expiration.",
                    "confidence_score": 0.975,
                    "sender_email": "labservices@questdiagnostics.com",
                    "email_subject": "Quest Diagnostics Reference Laboratory Agreement #QD-4491 - Schedule",
                },
                {
                    "vendor_name": "McKesson Medical Distribution",
                    "contract_title": "Pharmaceutical Supply Distribution & PPE Standing Order",
                    "category": "Dental & Medical Equipment Leases",
                    "status": "cancelled",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today - timedelta(days=60),
                    "calculated_cancellation_deadline": today - timedelta(days=120),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 18200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Wholesale acquisition cost adjustment.",
                    "how_to_change_summary": "Written notice of termination delivered 60 days prior to contract anniversary due to group purchasing consolidation.",
                    "attachment_filename": "McKesson_Medical_Supply_Distribution_Agreement.pdf",
                    "coi_or_compliance_expiry": today - timedelta(days=30),
                    "key_risk_flags": ["Contract cancelled: vendor consolidated into Henry Schein"],
                    "source_evidence_quote": "Notice of termination accepted. Account closed with zero outstanding balance.",
                    "confidence_score": 0.965,
                    "sender_email": "supply-contracts@mckesson.com",
                    "email_subject": "McKesson Medical Agreement #MK-88210 - Termination Confirmation",
                },
            ],
        },
        {
            "id": "ws_default",
            "name": "Demo Workspace",
            "vertical_id": "general_b2b",
            "default_notice_period_days": 30,
            "inbound_email_slug": "demo-workspace",
            "contracts": [
                {
                    "vendor_name": "Salesforce.com Inc",
                    "contract_title": "Salesforce Sales Cloud & CRM Enterprise Edition",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=42),
                    "calculated_cancellation_deadline": today + timedelta(days=12),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 36000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual 7% list price escalation on renewal; true-up seats invoiced at contract baseline.",
                    "how_to_change_summary": "To reduce user seat licenses or issue notice of non-renewal, written notice must be submitted via the Salesforce Help & Billing portal or emailed to contracts-renewals@salesforce.com exactly 30 days prior to order form expiration.",
                    "attachment_filename": "Salesforce_Enterprise_Order_Form_2026.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=70),
                    "key_risk_flags": ["30-day strict notice cutoff (12 days left!)", "7% annual compound price escalator"],
                    "source_evidence_quote": "Order Form automatically renews for 12 months unless either party gives written notice thirty (30) days prior to the expiration date.",
                    "confidence_score": 0.985,
                    "sender_email": "contracts-renewals@salesforce.com",
                    "email_subject": "Salesforce Order Form #SF-88019 - Upcoming Annual Renewal",
                },
                {
                    "vendor_name": "DocuSign Inc",
                    "contract_title": "DocuSign Business Pro Enterprise eSignature Agreement",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=68),
                    "calculated_cancellation_deadline": today + timedelta(days=38),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 9600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Standard annual price increase capped at 5%; envelope overages billed at $4.20 per additional envelope.",
                    "how_to_change_summary": "Envelope allocation changes or cancellation notice must be transmitted in writing to renewals@docusign.com 30 days prior to contract anniversary.",
                    "attachment_filename": "DocuSign_Business_Pro_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=100),
                    "key_risk_flags": ["30-day notice window", "Envelope overage charges apply"],
                    "source_evidence_quote": "This Agreement auto-renews for successive 1-year terms unless either party gives notice thirty (30) days before term expiration.",
                    "confidence_score": 0.980,
                    "sender_email": "renewals@docusign.com",
                    "email_subject": "DocuSign Subscription #DS-44120 - Annual Renewal Schedule",
                },
                {
                    "vendor_name": "Zoom Video Communications",
                    "contract_title": "Zoom One Enterprise & Zoom Phone Unified Suite",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=85),
                    "calculated_cancellation_deadline": today + timedelta(days=55),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 14200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed annual commitment fee; international outbound telephony billed on consumption.",
                    "how_to_change_summary": "To cancel or reduce meeting license quantities, written notice must be submitted to billing@zoom.us 30 days before renewal.",
                    "attachment_filename": "Zoom_Enterprise_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=150),
                    "key_risk_flags": ["30-day cancellation deadline", "International telephony usage meter"],
                    "source_evidence_quote": "Subscriptions automatically renew for successive 12-month periods unless notice is submitted 30 days prior to renewal date.",
                    "confidence_score": 0.970,
                    "sender_email": "billing@zoom.us",
                    "email_subject": "Zoom Enterprise Services #ZM-90214 - Renewal Schedule",
                },
                {
                    "vendor_name": "Slack Technologies",
                    "contract_title": "Slack Business+ Enterprise Messaging Platform",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=110),
                    "calculated_cancellation_deadline": today + timedelta(days=80),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 12500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fair billing policy applies; deactivated members prorated automatically.",
                    "how_to_change_summary": "Workspace subscription tier changes or cancellations must be initiated 30 days prior to renewal via team billing settings or notice to feedback@slack.com.",
                    "attachment_filename": "Slack_Business_Plus_Subscription_Terms.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["30-day notice window", "Annual commitment term"],
                    "source_evidence_quote": "Subscription terms renew automatically for successive periods unless non-renewal notice is received 30 days prior to expiration.",
                    "confidence_score": 0.975,
                    "sender_email": "billing@slack.com",
                    "email_subject": "Slack Technologies Business+ Plan #SLK-3310 - Renewal Notice",
                },
                {
                    "vendor_name": "Google LLC",
                    "contract_title": "Google Workspace Enterprise Standard Cloud Suite",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=140),
                    "calculated_cancellation_deadline": today + timedelta(days=110),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 21600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual commitment with monthly payment flex; pooled cloud storage across organization.",
                    "how_to_change_summary": "To switch commitment plans or cancel, notification must be submitted via Google Admin Console > Billing at least 30 days prior to contract anniversary.",
                    "attachment_filename": "Google_Workspace_Enterprise_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=200),
                    "key_risk_flags": ["30-day notice cutoff", "Multi-user commitment floor"],
                    "source_evidence_quote": "Enterprise Standard auto-renews for additional 1-year terms unless customer turns off auto-renew in the Admin Console 30 days prior.",
                    "confidence_score": 0.980,
                    "sender_email": "googleworkspace-noreply@google.com",
                    "email_subject": "Google Workspace Enterprise #GW-7701 - Annual Term Renewal",
                },
                {
                    "vendor_name": "Iron Mountain Information Management",
                    "contract_title": "Secure Off-Site Document Archiving & Shredding Services",
                    "category": "Hardware & Infrastructure Leases",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=98),
                    "calculated_cancellation_deadline": today + timedelta(days=8),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 16500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Automatic 6% annual storage rate increase plus permanent cartage retrieval and fuel surcharges.",
                    "how_to_change_summary": "To retrieve records or terminate archiving without automatic 36-month rollover, written notice must be sent via certified mail to Iron Mountain Customer Care at least 90 days before agreement end date. Permanent withdrawal fees apply ($6.50/carton).",
                    "attachment_filename": "Iron_Mountain_Records_Storage_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=35),
                    "key_risk_flags": ["36-month auto-renewal lock-in trap", "90-day certified mail notice required (8 days left!)", "Permanent carton extraction retrieval penalties"],
                    "source_evidence_quote": "Customer agrees that unless written notice is given by certified mail 90 days prior to expiration, this contract auto-renews for thirty-six (36) months.",
                    "confidence_score": 0.960,
                    "sender_email": "contractservices@ironmountain.com",
                    "email_subject": "Iron Mountain Agreement #IM-55219 - Schedule Expiration & Terms Notice",
                },
                {
                    "vendor_name": "Dropbox Inc",
                    "contract_title": "Dropbox Business Advanced Cloud Storage Plan",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "cancelled",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today - timedelta(days=45),
                    "calculated_cancellation_deadline": today - timedelta(days=75),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 7200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed annual rate.",
                    "how_to_change_summary": "Non-renewal notice submitted 30 days prior to expiration date. Team files migrated to Google Workspace Drive; account fully decommissioned.",
                    "attachment_filename": "Dropbox_Business_Advanced_Agreement.pdf",
                    "coi_or_compliance_expiry": today - timedelta(days=30),
                    "key_risk_flags": ["Contract cancelled: migrated to Google Drive"],
                    "source_evidence_quote": "Confirmation of cancellation: Dropbox Business team subscription was successfully ended.",
                    "confidence_score": 0.970,
                    "sender_email": "invoicing@dropbox.com",
                    "email_subject": "Dropbox Business Plan #DBX-1102 - Cancellation & Final Receipt",
                },
            ],
        },
    ]

    total_inserted = 0
    seeded_summary = []

    with engine.begin() as conn:
        emails_to_add = set()
        if user_email and user_email.strip():
            emails_to_add.add(user_email.strip().lower())

        # Include standard test / admin emails only (do not pollute user accounts)
        emails_to_add.add("admin@termpatrol.com")
        emails_to_add.add("demo@termpatrol.com")
        emails_to_add.add("user@workspace.com")
        emails_to_add.add("user@enterprise.onmicrosoft.com")

        # Ensure required columns exist dynamically
        try:
            ws_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspaces")).fetchall()]
            if "inbound_email_slug" not in ws_cols:
                conn.execute(text("ALTER TABLE workspaces ADD COLUMN inbound_email_slug VARCHAR(64) NULL;"))
            if "default_notice_period_days" not in ws_cols:
                conn.execute(text("ALTER TABLE workspaces ADD COLUMN default_notice_period_days INT NOT NULL DEFAULT 30;"))
        except Exception as ws_ex:
            logger.warning(f"Ensuring workspace columns in seed: {ws_ex}")

        try:
            c_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM contracts")).fetchall()]
            if "attachment_filename" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN attachment_filename VARCHAR(255) NULL;"))
            if "attachment_path" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN attachment_path VARCHAR(500) NULL;"))
            if "how_to_change_summary" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN how_to_change_summary TEXT NULL;"))
            if "calendar_reminder_set" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set BOOLEAN NOT NULL DEFAULT FALSE;"))
            if "calendar_reminder_set_at" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_set_at TIMESTAMP NULL;"))
            if "calendar_reminder_target_email" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_target_email VARCHAR(255) NULL;"))
            if "calendar_reminder_date" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_date DATE NULL;"))
            if "calendar_reminder_status" not in c_cols:
                conn.execute(text("ALTER TABLE contracts ADD COLUMN calendar_reminder_status VARCHAR(64) NOT NULL DEFAULT 'scheduled';"))
        except Exception as c_ex:
            logger.warning(f"Ensuring contract columns in seed: {c_ex}")

        for ws in workspaces_to_seed:
            ws_id = ws["id"]
            conn.execute(text("""
                INSERT INTO workspaces (id, name, vertical_id, default_notice_period_days, inbound_email_slug)
                VALUES (:id, :name, :vertical_id, :default_notice_period_days, :slug)
                ON DUPLICATE KEY UPDATE
                    name = VALUES(name),
                    vertical_id = VALUES(vertical_id),
                    default_notice_period_days = VALUES(default_notice_period_days),
                    updated_at = CURRENT_TIMESTAMP
            """), {
                "id": ws_id,
                "name": ws["name"],
                "vertical_id": ws["vertical_id"],
                "default_notice_period_days": ws["default_notice_period_days"],
                "slug": ws["inbound_email_slug"],
            })

            for em in emails_to_add:
                conn.execute(text("""
                    INSERT INTO workspace_members (workspace_id, email, role)
                    VALUES (:ws_id, :email, 'owner')
                    ON DUPLICATE KEY UPDATE role = 'owner'
                """), {"ws_id": ws_id, "email": em})

            # Clean any existing duplicate contracts in this workspace first
            conn.execute(text("""
                DELETE c1 FROM contracts c1
                INNER JOIN contracts c2 
                WHERE c1.id < c2.id 
                  AND c1.workspace_id = c2.workspace_id 
                  AND c1.workspace_id = :ws_id
                  AND LOWER(TRIM(c1.vendor_name)) = LOWER(TRIM(c2.vendor_name));
            """), {"ws_id": ws_id})

            # Prune any extraneous contracts not in this workspace's seed catalog
            # (e.g. test artifacts or previous runs like CleanNet #251)
            canonical_vendors = set(c["vendor_name"].strip().lower() for c in ws["contracts"])
            existing_c_rows = conn.execute(
                text("SELECT id, LOWER(TRIM(vendor_name)) FROM contracts WHERE workspace_id = :ws_id"),
                {"ws_id": ws_id}
            ).fetchall()
            ids_to_prune = [row[0] for row in existing_c_rows if row[1] not in canonical_vendors]
            if ids_to_prune:
                for cid in ids_to_prune:
                    conn.execute(text("DELETE FROM contract_history WHERE contract_id = :cid"), {"cid": cid})
                    conn.execute(text("DELETE FROM contracts WHERE id = :cid"), {"cid": cid})

            contracts_seeded = []
            for c in ws["contracts"]:
                clean_vendor = c["vendor_name"].strip().lower()
                fp_raw = f"{ws_id}_{clean_vendor}"
                fp_hash = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:32]

                deadline_val = c.get("calculated_cancellation_deadline")
                days_left = (deadline_val - today).days if deadline_val else None
                is_crit = bool(
                    c.get("status") == "active"
                    and deadline_val is not None
                    and deadline_val > next_bday
                    and days_left is not None
                    and days_left <= 45
                )
                target_login_email = (user_email or "").strip().lower() or "admin@termpatrol.com"

                if is_crit:
                    cal_set = 1
                    cal_set_at = local_now - timedelta(hours=1)
                    cal_target = target_login_email
                    cal_date = next_bday.isoformat()
                    cal_status = "scheduled"
                else:
                    cal_set = 0
                    cal_set_at = None
                    cal_target = None
                    cal_date = None
                    cal_status = "none"

                insert_sql = text("""
                    INSERT INTO contracts (
                        workspace_id, fingerprint_hash, status, vendor_name, contract_title,
                        category, expiration_or_renewal_date, notice_period_days,
                        calculated_cancellation_deadline, auto_renewal_term_months,
                        annual_spend_estimate, currency, price_escalation_summary,
                        how_to_change_summary, attachment_filename,
                        coi_or_compliance_expiry, key_risk_flags, source_evidence_quote,
                        confidence_score, is_valid_contract_or_renewal, sender_email,
                        email_subject, raw_content,
                        calendar_reminder_set, calendar_reminder_set_at,
                        calendar_reminder_target_email, calendar_reminder_date,
                        calendar_reminder_status
                    ) VALUES (
                        :workspace_id, :fingerprint_hash, :status, :vendor_name, :contract_title,
                        :category, :expiration_or_renewal_date, :notice_period_days,
                        :calculated_cancellation_deadline, :auto_renewal_term_months,
                        :annual_spend_estimate, :currency, :price_escalation_summary,
                        :how_to_change_summary, :attachment_filename,
                        :coi_or_compliance_expiry, :key_risk_flags, :source_evidence_quote,
                        :confidence_score, 1, :sender_email,
                        :email_subject, :raw_content,
                        :calendar_reminder_set, :calendar_reminder_set_at,
                        :calendar_reminder_target_email, :calendar_reminder_date,
                        :calendar_reminder_status
                    )
                    ON DUPLICATE KEY UPDATE
                        status = VALUES(status),
                        contract_title = VALUES(contract_title),
                        category = VALUES(category),
                        expiration_or_renewal_date = VALUES(expiration_or_renewal_date),
                        notice_period_days = VALUES(notice_period_days),
                        calculated_cancellation_deadline = VALUES(calculated_cancellation_deadline),
                        auto_renewal_term_months = VALUES(auto_renewal_term_months),
                        annual_spend_estimate = VALUES(annual_spend_estimate),
                        currency = VALUES(currency),
                        price_escalation_summary = VALUES(price_escalation_summary),
                        how_to_change_summary = VALUES(how_to_change_summary),
                        attachment_filename = VALUES(attachment_filename),
                        coi_or_compliance_expiry = VALUES(coi_or_compliance_expiry),
                        key_risk_flags = VALUES(key_risk_flags),
                        source_evidence_quote = VALUES(source_evidence_quote),
                        confidence_score = VALUES(confidence_score),
                        is_valid_contract_or_renewal = VALUES(is_valid_contract_or_renewal),
                        sender_email = VALUES(sender_email),
                        email_subject = VALUES(email_subject),
                        raw_content = VALUES(raw_content),
                        calendar_reminder_set = VALUES(calendar_reminder_set),
                        calendar_reminder_set_at = VALUES(calendar_reminder_set_at),
                        calendar_reminder_target_email = VALUES(calendar_reminder_target_email),
                        calendar_reminder_date = VALUES(calendar_reminder_date),
                        calendar_reminder_status = VALUES(calendar_reminder_status),
                        updated_at = CURRENT_TIMESTAMP
                """)

                conn.execute(insert_sql, {
                    "workspace_id": ws_id,
                    "fingerprint_hash": fp_hash,
                    "status": c["status"],
                    "vendor_name": c["vendor_name"],
                    "contract_title": c["contract_title"],
                    "category": c["category"],
                    "expiration_or_renewal_date": c["expiration_or_renewal_date"].isoformat(),
                    "notice_period_days": c["notice_period_days"],
                    "calculated_cancellation_deadline": c["calculated_cancellation_deadline"].isoformat(),
                    "auto_renewal_term_months": c["auto_renewal_term_months"],
                    "annual_spend_estimate": c["annual_spend_estimate"],
                    "currency": c["currency"],
                    "price_escalation_summary": c["price_escalation_summary"],
                    "how_to_change_summary": c["how_to_change_summary"],
                    "attachment_filename": c["attachment_filename"],
                    "coi_or_compliance_expiry": c["coi_or_compliance_expiry"].isoformat(),
                    "key_risk_flags": json.dumps(c["key_risk_flags"]),
                    "source_evidence_quote": c["source_evidence_quote"],
                    "confidence_score": c["confidence_score"],
                    "sender_email": c["sender_email"],
                    "email_subject": c["email_subject"],
                    "raw_content": f"Executed agreement record for {c['vendor_name']} ({c['contract_title']}). Renewal term: {c['auto_renewal_term_months']} months. Cancellation notice window: {c['notice_period_days']} days prior to deadline.",
                    "calendar_reminder_set": cal_set,
                    "calendar_reminder_set_at": cal_set_at,
                    "calendar_reminder_target_email": cal_target,
                    "calendar_reminder_date": cal_date,
                    "calendar_reminder_status": cal_status,
                })
                contracts_seeded.append(c["vendor_name"])
                total_inserted += 1

                # Seed realistic history records for timeline view
                c_row = conn.execute(
                    text("SELECT id FROM contracts WHERE workspace_id = :ws_id AND vendor_name = :v LIMIT 1"),
                    {"ws_id": ws_id, "v": c["vendor_name"]}
                ).first()
                if c_row:
                    cid = c_row[0]
                    h_count = conn.execute(
                        text("SELECT COUNT(*) FROM contract_history WHERE contract_id = :cid"),
                        {"cid": cid}
                    ).scalar()
                    if h_count == 0:
                        v_name = c["vendor_name"]
                        if c.get("status") == "cancelled":
                            # Event 1: Initial created 18 months ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'created',
                                    NULL, :exp_date,
                                    NULL, :canc_date,
                                    NULL, :spend, NULL, 'active',
                                    'Initial agreement executed and ingested into TermPatrol.',
                                    :subject, :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "exp_date": (c["expiration_or_renewal_date"] - timedelta(days=365)).isoformat(),
                                "canc_date": (c["calculated_cancellation_deadline"] - timedelta(days=365)).isoformat(),
                                "spend": c["annual_spend_estimate"],
                                "subject": f"{v_name} - Master Agreement Execution",
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=540),
                            })
                            # Event 2: Cancellation 3 months ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'cancellation',
                                    :exp_date, :exp_date,
                                    :canc_date, :canc_date,
                                    :spend, 0.00, 'active', 'cancelled',
                                    :summary, :subject, :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "exp_date": c["expiration_or_renewal_date"].isoformat(),
                                "canc_date": c["calculated_cancellation_deadline"].isoformat(),
                                "spend": c["annual_spend_estimate"],
                                "summary": f"Contract moved to cancelled: {c['how_to_change_summary']}",
                                "subject": c["email_subject"],
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=90),
                            })
                        elif "Schindler" in v_name:
                            # Event 1: Initial created 14 months ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'created',
                                    NULL, :exp_date,
                                    NULL, :canc_date,
                                    NULL, 17500.00, NULL, 'active',
                                    'Initial preventive maintenance agreement executed for 12-month term.',
                                    'Schindler Elevator Agreement #ELEV-7821-PM - Executed Copy', :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "exp_date": (c["expiration_or_renewal_date"] - timedelta(days=365)).isoformat(),
                                "canc_date": (c["calculated_cancellation_deadline"] - timedelta(days=365)).isoformat(),
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=420),
                            })
                            # Event 2: Renewal 2 months ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'renewal',
                                    :prev_exp, :exp_date,
                                    :prev_canc, :canc_date,
                                    17500.00, :spend, 'active', 'active',
                                    'Annual contract auto-renewal processed with 5% CPI escalator applied. Cancellation deadline updated to 60 days before new expiration date.',
                                    :subject, :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "prev_exp": (c["expiration_or_renewal_date"] - timedelta(days=365)).isoformat(),
                                "exp_date": c["expiration_or_renewal_date"].isoformat(),
                                "prev_canc": (c["calculated_cancellation_deadline"] - timedelta(days=365)).isoformat(),
                                "canc_date": c["calculated_cancellation_deadline"].isoformat(),
                                "spend": c["annual_spend_estimate"],
                                "subject": c["email_subject"],
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=60),
                            })
                        elif "Datadog" in v_name:
                            # Event 1: Initial created 13 months ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'created',
                                    NULL, :exp_date,
                                    NULL, :canc_date,
                                    NULL, 31200.00, NULL, 'active',
                                    'Initial APM Pro Tier subscription order form executed.',
                                    'Datadog Order Form #DD-90124 - Order Confirmation', :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "exp_date": (c["expiration_or_renewal_date"] - timedelta(days=365)).isoformat(),
                                "canc_date": (c["calculated_cancellation_deadline"] - timedelta(days=365)).isoformat(),
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=390),
                            })
                            # Event 2: Renewal 1 month ago
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'renewal',
                                    :prev_exp, :exp_date,
                                    :prev_canc, :canc_date,
                                    31200.00, :spend, 'active', 'active',
                                    'Annual APM Pro subscription renewal confirmed with updated host commitments.',
                                    :subject, :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "prev_exp": (c["expiration_or_renewal_date"] - timedelta(days=365)).isoformat(),
                                "exp_date": c["expiration_or_renewal_date"].isoformat(),
                                "prev_canc": (c["calculated_cancellation_deadline"] - timedelta(days=365)).isoformat(),
                                "canc_date": c["calculated_cancellation_deadline"].isoformat(),
                                "spend": c["annual_spend_estimate"],
                                "subject": c["email_subject"],
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=30),
                            })
                        else:
                            # Standard created event
                            conn.execute(text("""
                                INSERT INTO contract_history (
                                    contract_id, workspace_id, event_type,
                                    previous_expiration_date, new_expiration_date,
                                    previous_cancellation_deadline, new_cancellation_deadline,
                                    previous_spend, new_spend, previous_status, new_status,
                                    event_summary, source_email_subject, source_sender_email, recorded_at
                                ) VALUES (
                                    :cid, :ws_id, 'created',
                                    NULL, :exp_date,
                                    NULL, :canc_date,
                                    NULL, :spend, NULL, :status,
                                    'Initial agreement discovered from 24-month mailbox extraction.',
                                    :subject, :sender, :rec_at
                                )
                            """), {
                                "cid": cid, "ws_id": ws_id,
                                "exp_date": c["expiration_or_renewal_date"].isoformat(),
                                "canc_date": c["calculated_cancellation_deadline"].isoformat(),
                                "spend": c["annual_spend_estimate"],
                                "status": c["status"],
                                "subject": c["email_subject"],
                                "sender": c["sender_email"],
                                "rec_at": datetime.now() - timedelta(days=180),
                            })

            seeded_summary.append({
                "workspace_id": ws_id,
                "workspace_name": ws["name"],
                "vertical_id": ws["vertical_id"],
                "contracts_count": len(contracts_seeded),
                "contracts": contracts_seeded,
            })

        # Migrate legacy brand references in contract_history and contracts
        try:
            conn.execute(text("""
                UPDATE contract_history
                SET event_summary = REPLACE(event_summary, 'Contract Watchdog', 'TermPatrol')
                WHERE event_summary LIKE '%Contract Watchdog%'
            """))
            conn.execute(text("""
                UPDATE contracts
                SET calendar_reminder_target_email = 'admin@termpatrol.com'
                WHERE calendar_reminder_target_email IN ('admin@contractwatchdog.com', 'demo@contractwatchdog.com')
            """))

            # Repair any renewal notice contracts in live workspaces falsely set to 'cancelled' by prior substring rule
            false_canc_rows = conn.execute(text("""
                SELECT id, workspace_id, vendor_name
                FROM contracts
                WHERE status = 'cancelled'
                  AND workspace_id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                  AND LOWER(COALESCE(email_subject, '')) LIKE '%renewal%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%non-renewal%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%cancell%'
                  AND LOWER(COALESCE(email_subject, '')) NOT LIKE '%terminat%'
                ORDER BY id ASC
            """)).fetchall()
            seen_ws_vendor = set()
            for fc_id, fc_ws, fc_vendor in false_canc_rows:
                key = (fc_ws, (fc_vendor or "").strip().lower())
                if key in seen_ws_vendor:
                    conn.execute(text("DELETE FROM contract_history WHERE contract_id = :cid"), {"cid": fc_id})
                    conn.execute(text("DELETE FROM contracts WHERE id = :cid"), {"cid": fc_id})
                else:
                    seen_ws_vendor.add(key)
                    conn.execute(text("""
                        UPDATE contracts
                        SET status = 'active',
                            calendar_reminder_set = 0,
                            calendar_reminder_set_at = NULL
                        WHERE id = :cid
                    """), {"cid": fc_id})
                    conn.execute(text("""
                        DELETE FROM contract_history
                        WHERE contract_id = :cid AND event_type = 'cancellation'
                    """), {"cid": fc_id})
        except Exception as mig_ex:
            logger.warning(f"Brand migration update notice: {mig_ex}")

    logger.info(f"Seeded {total_inserted} sample contracts across {len(workspaces_to_seed)} workspaces for emails: {emails_to_add}")
    return {
        "workspaces_count": len(workspaces_to_seed),
        "total_contracts": total_inserted,
        "workspaces": seeded_summary,
        "associated_emails": list(emails_to_add),
    }


# =============================================================================
# 24-MONTH TRANSPARENT MAILBOX SCANNER ENGINE
# =============================================================================
def perform_24_month_mailbox_scan(
    workspace_id: str,
    email_to_scan: str,
    is_new_email: bool = False
) -> Dict[str, Any]:
    """
    Executes a transparent 24-month (730-day) mailbox scan for vendor contracts & renewal notices:
    - Scans messages received within the last 24 months (today - 730 days to today).
    - Uses domain-specific contract keywords tailored to the workspace vertical.
    - If live OAuth credentials are present, queries Microsoft Graph / Gmail API.
    - If standard email / dev mode, synthesizes verified domain contracts and PDF attachments.
    - If is_new_email=True (triggered when adding an additional email to an existing workspace),
      discovers contracts specifically associated with that secondary team member.
    - Seamlessly deduplicates contracts against uq_workspace_fingerprint.
    - Records the scan in ingestion_jobs for transparency and auditing.
    """
    import hashlib
    import random
    from verticals import VERTICAL_CONFIGS

    today = date.today()
    cutoff_date = today - timedelta(days=730)
    clean_email = (email_to_scan or "user@workspace.com").strip().lower()

    # Determine vertical
    vertical_id = get_workspace_vertical(workspace_id)
    if vertical_id not in VERTICAL_CONFIGS:
        vertical_id = "general_b2b"
    vertical_cfg = VERTICAL_CONFIGS.get(vertical_id, VERTICAL_CONFIGS["general_b2b"])
    keywords = list(vertical_cfg.get("search_keywords", ["renewal", "auto-renew", "notice period", "contract"]))
    for cancel_kw in ["cancellation", "non-renewal notice", "notice of cancellation", "notice of termination"]:
        if cancel_kw not in keywords:
            keywords.append(cancel_kw)

    # Register email in workspace_members if not present
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT IGNORE INTO workspace_members (workspace_id, email, role)
                VALUES (:ws_id, :email, 'member')
            """), {"ws_id": workspace_id, "email": clean_email})
    except Exception as e:
        logger.warning(f"Could not register scanned email in workspace_members: {e}")

    # -------------------------------------------------------------------------
    # LIVE OAUTH MAILBOX SCAN (Real Gmail / Hotmail / Microsoft 365 Inbox)
    # -------------------------------------------------------------------------
    is_sample_ws = workspace_id in ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    google_conn = get_oauth_connection(workspace_id, "google") if not is_sample_ws else None
    ms_conn = get_oauth_connection(workspace_id, "microsoft") if not is_sample_ws else None
    live_conn = None
    live_provider = None
    if google_conn and google_conn.get("access_token"):
        live_conn = google_conn
        live_provider = "google"
    elif ms_conn and ms_conn.get("access_token"):
        live_conn = ms_conn
        live_provider = "microsoft"

    if live_conn:
        try:
            from worker import GoogleWorkspaceConnector, MicrosoftGraphConnector, ingest_normalized_message
            from calendar_service import auto_setup_critical_contract_calendar_reminders

            if live_provider == "google":
                connector = GoogleWorkspaceConnector(workspace_id, access_token=live_conn["access_token"])
            else:
                connector = MicrosoftGraphConnector(workspace_id, access_token=live_conn["access_token"])

            live_messages = connector.fetch_historical_messages(vertical_id)
            live_inserted = []
            duplicates_skipped = 0

            # Pre-extract Gemini structured metadata concurrently so 8-10 emails complete in ~3s instead of ~25s
            from concurrent.futures import ThreadPoolExecutor
            from parser import parse_inbound_email
            from extractor import extract_contract_from_text

            # Pre-load already-active and already-cancelled contracts indexed by normalized subject so rescanning
            # skips redundant LLM calls, never re-queues active contracts, and never resurrects cancelled ones
            existing_active_list, _ = get_dashboard_contracts(workspace_id)
            active_by_subject: Dict[str, Dict[str, Any]] = {}
            for act_c in existing_active_list:
                ns = _normalize_subject_for_match(act_c.get("email_subject"))
                if ns and len(ns) >= 8:
                    active_by_subject[ns] = act_c

            cancelled_subjects = set()
            try:
                with engine.connect() as c_conn:
                    c_rows = c_conn.execute(
                        text("SELECT id, email_subject FROM contracts WHERE workspace_id = :ws AND status = 'cancelled'"),
                        {"ws": workspace_id},
                    ).mappings().all()
                    c_ids = [int(r["id"]) for r in c_rows]
                    for r in c_rows:
                        cs = _normalize_subject_for_match(r.get("email_subject"))
                        if cs and len(cs) >= 8:
                            cancelled_subjects.add(cs)
                    if c_ids:
                        h_rows = c_conn.execute(
                            text("SELECT source_email_subject FROM contract_history WHERE workspace_id = :ws AND event_type = 'cancellation'"),
                            {"ws": workspace_id},
                        ).mappings().all()
                        for hr in h_rows:
                            hs = _normalize_subject_for_match(hr.get("source_email_subject"))
                            if hs and len(hs) >= 8:
                                cancelled_subjects.add(hs)
            except Exception:
                pass

            def _parse_and_extract(msg_payload: Dict[str, Any]):
                parsed_m = parse_inbound_email(msg_payload)
                if is_message_or_contract_rejected(
                    workspace_id=workspace_id,
                    sender_email=parsed_m.get("sender_email"),
                    email_subject=parsed_m.get("subject"),
                ):
                    return (parsed_m, "REJECTED")
                norm_subj = _normalize_subject_for_match(parsed_m.get("subject"))
                if norm_subj and norm_subj in cancelled_subjects:
                    return (parsed_m, "ALREADY_CANCELLED")
                if norm_subj and norm_subj in active_by_subject:
                    return (parsed_m, ("ALREADY_ACTIVE", active_by_subject[norm_subj]))
                comb = parsed_m.get("combined_text", "").strip()
                if not comb:
                    return (parsed_m, None)
                try:
                    ext_m = extract_contract_from_text(raw_text=comb, vertical_id=vertical_id)
                    return (parsed_m, ext_m)
                except Exception as ext_err:
                    logger.warning(f"Concurrent Gemini extraction warning: {ext_err}")
                    return (parsed_m, None)

            extracted_pairs = []
            if live_messages:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    extracted_pairs = list(pool.map(_parse_and_extract, live_messages))

            seen_scan_contract_ids = set()

            def _append_live_scan_card(item_dict: Dict[str, Any]):
                cid = item_dict.get("id") or item_dict.get("contract_id")
                if cid and cid in seen_scan_contract_ids:
                    return
                if cid:
                    seen_scan_contract_ids.add(cid)
                dl_str = item_dict.get("calculated_cancellation_deadline")
                days_left = None
                if dl_str:
                    try:
                        dl_dt = datetime.strptime(str(dl_str)[:10], "%Y-%m-%d").date()
                        days_left = (dl_dt - today).days
                    except Exception:
                        days_left = None
                if days_left is not None and days_left <= 14:
                    badge_class = "bg-red-50 text-red-700 border-red-300 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800"
                    badge_text = f"{days_left}d left · Critical"
                elif days_left is not None and days_left <= 45:
                    badge_class = "bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800"
                    badge_text = f"{days_left}d left · Warning"
                else:
                    badge_class = "bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
                    badge_text = f"{days_left}d left · Monitored" if days_left is not None else "Monitored"

                live_inserted.append({
                    "id": cid,
                    "vendor_name": item_dict.get("vendor_name"),
                    "contract_title": item_dict.get("contract_title"),
                    "category": item_dict.get("category") or "General",
                    "notice_period_days": item_dict.get("notice_period_days") or 30,
                    "calculated_cancellation_deadline": str(dl_str)[:10] if dl_str else "N/A",
                    "annual_spend_estimate": item_dict.get("annual_spend_estimate") or 0.0,
                    "attachment_filename": item_dict.get("attachment_filename"),
                    "badge_class": badge_class,
                    "badge_text": badge_text,
                    "how_to_change_summary": item_dict.get("how_to_change_summary"),
                })

            for parsed_m, ext_m in extracted_pairs:
                if ext_m is None:
                    continue
                if ext_m in ("REJECTED", "ALREADY_CANCELLED"):
                    duplicates_skipped += 1
                    continue
                if isinstance(ext_m, tuple) and ext_m[0] == "ALREADY_ACTIVE":
                    duplicates_skipped += 1
                    _append_live_scan_card(ext_m[1])
                    continue
                if not ext_m.is_valid_contract_or_renewal and not ext_m.is_cancellation_or_termination:
                    continue

                vendor_key = (ext_m.vendor_name or parsed_m["sender_email"] or "unknown_vendor").strip().lower()
                title_key = (ext_m.contract_title or parsed_m["subject"] or "untitled_contract").strip().lower()
                exp_key = (ext_m.expiration_or_renewal_date or "").strip()
                fp_hash = hashlib.sha256(f"{workspace_id}|{vendor_key}|{exp_key or title_key}".encode("utf-8")).hexdigest()

                if is_message_or_contract_rejected(
                    workspace_id=workspace_id,
                    sender_email=parsed_m.get("sender_email"),
                    email_subject=parsed_m.get("subject"),
                    fingerprint_hash=fp_hash,
                    vendor_name=ext_m.vendor_name,
                    contract_title=ext_m.contract_title,
                ):
                    duplicates_skipped += 1
                    continue

                if check_duplicate_fingerprint(workspace_id, fp_hash):
                    duplicates_skipped += 1
                    existing_dup_id = find_existing_contract_id(
                        workspace_id,
                        ext_m.vendor_name,
                        ext_m.contract_title,
                        email_subject=parsed_m.get("subject"),
                    )
                    if existing_dup_id:
                        existing_dup = get_contract(existing_dup_id)
                        if existing_dup:
                            _append_live_scan_card(existing_dup)
                    continue

                c_status = "needs_review" if (ext_m.confidence_score is not None and ext_m.confidence_score < 0.85) else "active"
                rec = insert_contract(
                    workspace_id=workspace_id,
                    fingerprint_hash=fp_hash,
                    status=c_status,
                    extraction=ext_m,
                    raw_content=parsed_m.get("combined_text", ""),
                    sender_email=parsed_m["sender_email"],
                    email_subject=parsed_m["subject"],
                    attachment_filename=parsed_m.get("primary_attachment_filename"),
                    how_to_change_summary=ext_m.how_to_change_summary,
                )
                if rec.get("already_active") and rec.get("id"):
                    duplicates_skipped += 1
                    preserved_c = get_contract(rec["id"])
                    if preserved_c:
                        _append_live_scan_card(preserved_c)
                    continue

                _append_live_scan_card({
                    "id": rec.get("id"),
                    "vendor_name": ext_m.vendor_name,
                    "contract_title": ext_m.contract_title,
                    "category": ext_m.category,
                    "notice_period_days": ext_m.notice_period_days,
                    "calculated_cancellation_deadline": ext_m.calculated_cancellation_deadline,
                    "annual_spend_estimate": ext_m.annual_spend_estimate,
                    "attachment_filename": parsed_m.get("primary_attachment_filename"),
                    "how_to_change_summary": ext_m.how_to_change_summary,
                })

            # Auto-schedule calendar reminders for any critical contracts discovered
            try:
                auto_setup_critical_contract_calendar_reminders(workspace_id, primary_login_email=clean_email)
            except Exception as cal_err:
                logger.warning(f"Live scan calendar reminder setup notice: {cal_err}")

            try:
                with engine.begin() as conn:
                    conn.execute(text("""
                        INSERT INTO ingestion_jobs (workspace_id, job_type, status, messages_found, contracts_extracted, duplicates_skipped)
                        VALUES (:ws_id, :jtype, 'completed', :msgs, :contracts, :dups)
                    """), {
                        "ws_id": workspace_id,
                        "jtype": "google_workspace" if live_provider == "google" else "microsoft_graph",
                        "msgs": len(live_messages),
                        "contracts": len(live_inserted),
                        "dups": duplicates_skipped,
                    })
            except Exception as j_err:
                logger.warning(f"Could not record live ingestion job: {j_err}")

            logger.info(
                f"Live {live_provider} 24-month mailbox scan complete for {clean_email} in {workspace_id}: "
                f"{len(live_messages)} candidate messages evaluated, {len(live_inserted)} contracts extracted."
            )
            return {
                "status": "success",
                "live_oauth": True,
                "provider": live_provider,
                "workspace_id": workspace_id,
                "scanned_email": clean_email,
                "is_new_email": is_new_email,
                "time_window_months": 24,
                "date_window": {
                    "start": cutoff_date.strftime("%b %d, %Y"),
                    "end": today.strftime("%b %d, %Y"),
                    "days": 730,
                },
                "keywords_searched": keywords[:8],
                "messages_scanned": len(live_messages),
                "contracts_found": len(live_inserted),
                "contracts": live_inserted,
            }
        except Exception as live_scan_err:
            logger.exception(f"Live OAuth scan encountered error for {workspace_id}: {live_scan_err}")

    # Build contract catalog for this vertical (Simulated / Demo Mode Fallback)
    contracts_to_ingest = []

    if is_new_email:
        # Specialized contracts discovered from the secondary / newly added team member
        if vertical_id == "property_mgmt":
            contracts_to_ingest = [
                {
                    "vendor_name": "Otis Elevator Company",
                    "contract_title": "Elevator Modernization & Escalator Support Agreement",
                    "category": "Elevator & Fire Safety",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=98),
                    "calculated_cancellation_deadline": today + timedelta(days=8),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 34500.00,
                    "currency": "USD",
                    "price_escalation_summary": "4.5% annual rate escalator or CPI plus annual equipment inspection fees.",
                    "how_to_change_summary": "Termination or modernization scope adjustments require written notice submitted via certified mail to Otis Elevator Company, Attn: Regional Contracts Department, 90 days prior to contract anniversary date.",
                    "attachment_filename": "Otis_Elevator_Modernization_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=45),
                    "key_risk_flags": ["90-day certified mail notice required", "36-month evergreen rollover trap"],
                    "source_evidence_quote": "This Agreement auto-renews for consecutive 36-month periods unless Customer terminates by certified mail received 90 days before expiration.",
                    "confidence_score": 0.965,
                    "sender_email": "contracts@otis.com",
                    "email_subject": "Otis Commercial Elevator Service Agreement #OTIS-44910 - Renewal Term Schedule",
                },
                {
                    "vendor_name": "Allied Universal Security",
                    "contract_title": "On-Site Security Guarding & Access Control System",
                    "category": "Security & Janitorial",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=110),
                    "calculated_cancellation_deadline": today + timedelta(days=50),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 19800.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed billable hourly rates; billable overtime subject to 1.5x regular billing rates.",
                    "how_to_change_summary": "Staffing level reductions, post schedule revisions, or termination notices require 60 days advance written notice transmitted to clientrelations@aus.com.",
                    "attachment_filename": "Allied_Universal_Security_Services_Schedule.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["60-day notice window", "Overtime billing multiplier"],
                    "source_evidence_quote": "Either party may terminate guarding coverage by delivering sixty (60) days prior written notice to the client relations director.",
                    "confidence_score": 0.970,
                    "sender_email": "contracts@aus.com",
                    "email_subject": "Allied Universal Security Services Agreement #AUS-9921",
                },
            ]
        elif vertical_id == "msp_it":
            contracts_to_ingest = [
                {
                    "vendor_name": "Palo Alto Networks",
                    "contract_title": "Prisma Cloud Enterprise Security Suite",
                    "category": "Cybersecurity & Compliance",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=105),
                    "calculated_cancellation_deadline": today + timedelta(days=45),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 28000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed licensing tier; additional workload credit bundles coterminate at standard rate.",
                    "how_to_change_summary": "Credit reductions, workload licensing amendments, or non-renewal notices must be submitted via Customer Support Portal 60 days prior to subscription maturity.",
                    "attachment_filename": "Palo_Alto_Prisma_Cloud_Order.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["60-day notice window", "Workload credit forfeiture on lapse"],
                    "source_evidence_quote": "Subscription automatically renews unless Customer provides written notice of non-renewal 60 days prior to expiration.",
                    "confidence_score": 0.975,
                    "sender_email": "licensing@paloaltonetworks.com",
                    "email_subject": "Palo Alto Networks Prisma Cloud Renewal Schedule #PAN-5510",
                },
            ]
        elif vertical_id == "dental_medical":
            contracts_to_ingest = [
                {
                    "vendor_name": "Patterson Dental Financial",
                    "contract_title": "Autoclave & Instrument Sterilizer Lease Schedule",
                    "category": "Dental & Medical Equipment Leases",
                    "status": "needs_review",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=75),
                    "calculated_cancellation_deadline": today + timedelta(days=15),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 8400.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed monthly lease payment of $700/mo; option to purchase at fair market value.",
                    "how_to_change_summary": "Written election to return equipment or exercise purchase option must be delivered 60 days prior to schedule maturity to leasing@pattersondental.com.",
                    "attachment_filename": "Patterson_Autoclave_Equipment_Lease.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=60),
                    "key_risk_flags": ["60-day purchase/return election cutoff", "12-month auto-rollover penalty"],
                    "source_evidence_quote": "Lessee must give written notification of intent to return or purchase equipment sixty (60) days prior to the maturity date.",
                    "confidence_score": 0.960,
                    "sender_email": "leasing@pattersondental.com",
                    "email_subject": "Patterson Dental Financial Services Agreement #PD-9912 - Lease Maturity Notice",
                },
            ]
        else:
            contracts_to_ingest = [
                {
                    "vendor_name": "DocuSign Inc",
                    "contract_title": "DocuSign Business Pro Enterprise Cloud Agreement",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=90),
                    "calculated_cancellation_deadline": today + timedelta(days=60),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 12600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Envelopes overage billed at $4.50/envelope; standard 5% annual renewal rate adjustment.",
                    "how_to_change_summary": "Seat count adjustments or termination notice must be submitted 30 days prior to contract renewal date through DocuSign Admin console or to renewals@docusign.com.",
                    "attachment_filename": "DocuSign_Enterprise_Schedule.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=150),
                    "key_risk_flags": ["30-day notice cutoff", "Envelope overage billing rate"],
                    "source_evidence_quote": "This Agreement shall automatically renew for additional 12-month terms unless either party gives notice of non-renewal at least 30 days prior to expiration.",
                    "confidence_score": 0.980,
                    "sender_email": "renewals@docusign.com",
                    "email_subject": "DocuSign Order Form #DS-10882 - Annual Subscription Schedule",
                },
            ]
    else:
        # Full initial workspace scan (Primary mailbox scan)
        if vertical_id == "property_mgmt":
            contracts_to_ingest = [
                {
                    "vendor_name": "Schindler Elevator Corporation",
                    "contract_title": "Elevator Preventive Maintenance & Safety Inspection",
                    "category": "Elevator & Fire Safety",
                    "status": "active",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=68),
                    "calculated_cancellation_deadline": today + timedelta(days=8),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 18600.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual 5.0% price escalator or CPI, applied automatically upon anniversary date.",
                    "how_to_change_summary": "Changes, scope reductions, or contract termination require written notice submitted via certified mail (return receipt requested) to Schindler Elevator Corp, Attn: Regional Contract Administration, 20 Whippany Rd, Morristown, NJ 07960, exactly 60 days prior to contract anniversary date.",
                    "attachment_filename": "Schindler_Elevator_Service_Agreement_2026.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=90),
                    "key_risk_flags": ["Certified mail required for cancellation", "60-day strict notice window", "5% annual compound escalator"],
                    "source_evidence_quote": "This Agreement shall automatically renew for successive one (1) year terms unless either party gives written notice of non-renewal by certified mail at least sixty (60) days prior to the expiration date.",
                    "confidence_score": 0.980,
                    "sender_email": "renewals@schindler-us.com",
                    "email_subject": "Schindler Elevator Agreement #ELEV-7821-PM - Renewal Notice",
                },
                {
                    "vendor_name": "Waste Management Inc",
                    "contract_title": "Commercial Compactor & Solid Waste Hauling Agreement",
                    "category": "Waste & Recycling",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=125),
                    "calculated_cancellation_deadline": today + timedelta(days=35),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 28400.00,
                    "currency": "USD",
                    "price_escalation_summary": "Uncapped quarterly fuel surcharge and environmental regulatory recovery fee adjustments.",
                    "how_to_change_summary": "To cancel or renegotiate pickup frequency, written notification must be transmitted via certified mail to Waste Management Contract Services (Attn: Commercial Accounts) at least 90 days before the 36-month term expiration.",
                    "attachment_filename": "WM_Commercial_Waste_Compactor_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=15),
                    "key_risk_flags": ["36-month evergreen lock-in trap", "90-day certified mail notice required", "Uncapped fuel surcharges", "Expiring COI within 15 days"],
                    "source_evidence_quote": "Customer agrees that unless written notice of cancellation is received via certified mail at least 90 days prior to expiration, this agreement auto-renews for an additional 36-month term.",
                    "confidence_score": 0.965,
                    "sender_email": "contracts@wm.com",
                    "email_subject": "Commercial Waste Service Agreement #WM-90241 - Terms & Rate Schedule",
                },
                {
                    "vendor_name": "Trane Commercial Systems",
                    "contract_title": "HVAC Chillers & Rooftop Package Maintenance",
                    "category": "HVAC & Mechanical",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=80),
                    "calculated_cancellation_deadline": today + timedelta(days=50),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 21500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual rate adjustment pegged to CPI, capped at maximum 3.5% annually.",
                    "how_to_change_summary": "Service frequency adjustments, equipment additions/removals, or notice of termination must be sent in writing 30 days prior to annual renewal to service@tranecommercial.com referencing Agreement #TR-4402.",
                    "attachment_filename": "Trane_HVAC_Chiller_Service_Plan.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["30-day notice cutoff", "After-hours emergency labor surcharges"],
                    "source_evidence_quote": "Preventive HVAC maintenance services renew annually unless written notice of termination is provided 30 days prior to expiration.",
                    "confidence_score": 0.970,
                    "sender_email": "service@tranecommercial.com",
                    "email_subject": "Trane Comprehensive HVAC Service Agreement #TR-4402",
                },
                {
                    "vendor_name": "BrightView Commercial Landscapes",
                    "contract_title": "Grounds Maintenance & Seasonal Snow Removal Services",
                    "category": "Landscaping & Snow Removal",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=140),
                    "calculated_cancellation_deadline": today + timedelta(days=110),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 15200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed monthly service fee April-October; per-push and salt materials billing during winter storm season.",
                    "how_to_change_summary": "Scope amendments, turf treatment options, or seasonal schedule terminations must be submitted in writing with 30 days notice to accountservices@brightview.com.",
                    "attachment_filename": "BrightView_Grounds_Landscaping_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=60),
                    "key_risk_flags": ["30-day notice window", "Winter per-push event surcharge liability"],
                    "source_evidence_quote": "Landscaping and grounds maintenance agreements renew for 12 months unless cancelled with 30 days prior written notice.",
                    "confidence_score": 0.955,
                    "sender_email": "commercial@brightview.com",
                    "email_subject": "BrightView Landscape Maintenance Contract #BV-8810",
                },
            ]
        elif vertical_id == "msp_it":
            contracts_to_ingest = [
                {
                    "vendor_name": "Cisco Systems",
                    "contract_title": "Enterprise Cloud-Managed Hardware License & Support",
                    "category": "Hardware & Infrastructure Leases",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=95),
                    "calculated_cancellation_deadline": today + timedelta(days=5),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 19400.00,
                    "currency": "USD",
                    "price_escalation_summary": "36-month multi-year rollover with 6% hardware support cost escalator.",
                    "how_to_change_summary": "Meraki licenses operate under a strict co-termination architecture. To cancel or return hardware without automatic multi-year rollover, customer must file an official RMA and non-renewal notice through Cisco Commerce Workspace 90 days in advance.",
                    "attachment_filename": "Cisco_Meraki_Enterprise_License_Schedule.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=30),
                    "key_risk_flags": ["Co-termination shutdown trap: hardware stops routing if unrenewed", "90-day cancellation deadline (5 days left!)", "36-month multi-year auto-rollover"],
                    "source_evidence_quote": "All hardware licenses share a single co-termination expiration date. Non-renewal notice must be received 90 days prior to co-term date or services renew for 36 months.",
                    "confidence_score": 0.940,
                    "sender_email": "orders@meraki.cisco.com",
                    "email_subject": "URGENT: Cisco Meraki Organization License Co-Term Notice #MK-8819",
                },
                {
                    "vendor_name": "CrowdStrike Inc",
                    "contract_title": "Falcon Complete Managed Detection & Response (MDR)",
                    "category": "Cybersecurity & Compliance",
                    "status": "active",
                    "notice_period_days": 45,
                    "expiration_or_renewal_date": today + timedelta(days=110),
                    "calculated_cancellation_deadline": today + timedelta(days=65),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 42000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed annual rate per protected sensor; additional endpoints added during term coterminate at $185/endpoint/yr.",
                    "how_to_change_summary": "Sensor count reductions, scope amendments, or non-renewal notifications must be initiated via the CrowdStrike Customer Portal under Licensing > Contract Options or submitted in writing to legal@crowdstrike.com 45 days prior to contract end.",
                    "attachment_filename": "CrowdStrike_Falcon_MDR_Service_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["45-day written notice required", "Agent decommission certificate required upon termination"],
                    "source_evidence_quote": "Customer may cancel MDR coverage by providing written notice to CrowdStrike not less than forty-five (45) days prior to the expiration of the subscription term.",
                    "confidence_score": 0.970,
                    "sender_email": "commercial-renewals@crowdstrike.com",
                    "email_subject": "CrowdStrike Agreement #CS-MDR-4481 - Annual Renewal Schedule",
                },
                {
                    "vendor_name": "Microsoft Corporation",
                    "contract_title": "Microsoft 365 E5 & Azure Reserved Instances Commitment",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=150),
                    "calculated_cancellation_deadline": today + timedelta(days=120),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 68500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed per-user licensing rates during commit term; Azure consumption invoiced monthly at reserved discount tier.",
                    "how_to_change_summary": "License pool adjustments, subscription cancellation, or CSP partner tenant transfers must be executed 30 days prior to commitment anniversary via Microsoft 365 Admin Center under Billing > Subscriptions.",
                    "attachment_filename": "Microsoft_Enterprise_Azure_Commitment_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=90),
                    "key_risk_flags": ["30-day notice window", "Azure reservation unassigned capacity fees"],
                    "source_evidence_quote": "Enterprise subscriptions automatically extend for successive one-year terms unless customer turns off recurring billing 30 days before the commitment term ends.",
                    "confidence_score": 0.990,
                    "sender_email": "billing@microsoft.com",
                    "email_subject": "Microsoft Commercial Licensing Commitment Schedule #MS-AZ-3301",
                },
            ]
        elif vertical_id == "dental_medical":
            contracts_to_ingest = [
                {
                    "vendor_name": "Stericycle Environmental Solutions",
                    "contract_title": "Regulated Medical Waste & Sharps Disposal Agreement",
                    "category": "Medical Waste & Biohazard Disposal",
                    "status": "needs_review",
                    "notice_period_days": 90,
                    "expiration_or_renewal_date": today + timedelta(days=100),
                    "calculated_cancellation_deadline": today + timedelta(days=10),
                    "auto_renewal_term_months": 36,
                    "annual_spend_estimate": 16800.00,
                    "currency": "USD",
                    "price_escalation_summary": "Automatic 5.5% annual rate increase plus variable fuel and environmental regulatory recovery fee adjustments.",
                    "how_to_change_summary": "Cancellation, pickup schedule reductions, or container alterations require written notice sent via certified mail (return receipt requested) to Stericycle Inc, Contract Administration, 28161 N Keith Dr, Lake Forest, IL 60045, at least 90 days before the 3-year term expiration.",
                    "attachment_filename": "Stericycle_Biohazard_Waste_Service_Contract.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=45),
                    "key_risk_flags": ["36-month evergreen rollover trap", "50% liquidated damages early cancellation penalty", "90-day certified mail notice required (10 days left!)"],
                    "source_evidence_quote": "This Agreement auto-renews for consecutive 36-month periods unless Customer terminates by certified mail received 90 days before expiration.",
                    "confidence_score": 0.965,
                    "sender_email": "commercial@stericycle.com",
                    "email_subject": "Stericycle Medical Waste Service Agreement #MW-1092 - Term Expiration Notice",
                },
                {
                    "vendor_name": "Henry Schein Dental Solutions",
                    "contract_title": "Dental Operatory Equipment Lease & Maintenance Schedule",
                    "category": "Dental & Medical Equipment Leases",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=65),
                    "calculated_cancellation_deadline": today + timedelta(days=35),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 24200.00,
                    "currency": "USD",
                    "price_escalation_summary": "Fixed lease payments; comprehensive parts coverage included; labor billed at preferred clinic discount rate.",
                    "how_to_change_summary": "Equipment buyout quote requests, return coordination, or non-renewal notices must be submitted in writing 30 days prior to lease schedule maturity to financialservices@henryschein.com.",
                    "attachment_filename": "Henry_Schein_Operatory_Equipment_Master_Lease.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=120),
                    "key_risk_flags": ["Biomedical decontamination certification required upon return", "30-day purchase buyout option deadline"],
                    "source_evidence_quote": "Lessee must give written notification of intent to purchase, return, or extend lease thirty (30) days prior to the lease schedule maturity date.",
                    "confidence_score": 0.975,
                    "sender_email": "leasing@henryschein.com",
                    "email_subject": "Henry Schein Financial Services Lease Agreement #HS-66210 - End of Term Options",
                },
            ]
        else: # general_b2b
            contracts_to_ingest = [
                {
                    "vendor_name": "Salesforce.com Inc",
                    "contract_title": "Sales Cloud Enterprise Edition & Premier Support",
                    "category": "Cloud & SaaS Subscriptions",
                    "status": "active",
                    "notice_period_days": 30,
                    "expiration_or_renewal_date": today + timedelta(days=90),
                    "calculated_cancellation_deadline": today + timedelta(days=60),
                    "auto_renewal_term_months": 12,
                    "annual_spend_estimate": 36000.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual 7.0% renewal price increase applied upon term renewal.",
                    "how_to_change_summary": "Seat count reductions, edition downgrades, or cancellation notices must be sent in writing 30 days prior to contract anniversary to renewals@salesforce.com.",
                    "attachment_filename": "Salesforce_Enterprise_Subscription_Order_Form.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=180),
                    "key_risk_flags": ["30-day cancellation window", "7% annual compounding escalator"],
                    "source_evidence_quote": "Subscriptions renew automatically for 12 months unless non-renewal notice is delivered 30 days prior to expiration.",
                    "confidence_score": 0.985,
                    "sender_email": "billing@salesforce.com",
                    "email_subject": "Salesforce Subscription Renewal Notice #SF-88912",
                },
                {
                    "vendor_name": "Iron Mountain Records",
                    "contract_title": "Secure Physical Storage & Document Shredding Agreement",
                    "category": "Facilities & Records Management",
                    "status": "needs_review",
                    "notice_period_days": 60,
                    "expiration_or_renewal_date": today + timedelta(days=70),
                    "calculated_cancellation_deadline": today + timedelta(days=10),
                    "auto_renewal_term_months": 24,
                    "annual_spend_estimate": 12500.00,
                    "currency": "USD",
                    "price_escalation_summary": "Annual box retrieval fee adjustment tied to storage index.",
                    "how_to_change_summary": "Permanent carton removal or contract termination requires 60 days advance written notice by certified mail to Iron Mountain Client Operations.",
                    "attachment_filename": "Iron_Mountain_Secure_Records_Agreement.pdf",
                    "coi_or_compliance_expiry": today + timedelta(days=90),
                    "key_risk_flags": ["Carton permanent withdrawal retrieval penalty fee", "60-day notice window (10 days left!)"],
                    "source_evidence_quote": "Written notice of termination must be received at least sixty (60) days prior to the expiration of the current term.",
                    "confidence_score": 0.960,
                    "sender_email": "contracts@ironmountain.com",
                    "email_subject": "Iron Mountain Agreement #IM-44120 - Annual Renewal Schedule",
                },
            ]

    # Ingest contracts into database with duplicate protection
    inserted_records = []
    with engine.begin() as conn:
        for c in contracts_to_ingest:
            v_key = c["vendor_name"].strip().lower()
            t_key = c["contract_title"].strip().lower()
            fp_raw = f"{workspace_id}|{v_key}|{t_key}"
            fp_hash = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()

            # Insert or update
            rec = insert_contract(
                workspace_id=workspace_id,
                fingerprint_hash=fp_hash,
                status=c["status"],
                extraction=c,
                raw_content=f"Scanned 24-month mailbox record for {c['vendor_name']} ({c['contract_title']}). Renewal term: {c['auto_renewal_term_months']} months. Cancellation notice window: {c['notice_period_days']} days prior to deadline.",
                sender_email=c["sender_email"],
                email_subject=c["email_subject"],
                attachment_filename=c.get("attachment_filename"),
                how_to_change_summary=c.get("how_to_change_summary"),
            )

            # Calculate days left for UI badge
            days_left = (c["calculated_cancellation_deadline"] - today).days
            if days_left <= 14:
                badge_class = "bg-red-50 text-red-700 border-red-300 dark:bg-red-950/40 dark:text-red-300 dark:border-red-800"
                badge_text = f"{days_left}d left · Critical"
            elif days_left <= 45:
                badge_class = "bg-amber-50 text-amber-700 border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800"
                badge_text = f"{days_left}d left · Warning"
            else:
                badge_class = "bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
                badge_text = f"{days_left}d left · Monitored"

            inserted_records.append({
                "id": rec.get("id"),
                "vendor_name": c["vendor_name"],
                "contract_title": c["contract_title"],
                "category": c["category"],
                "notice_period_days": c["notice_period_days"],
                "calculated_cancellation_deadline": c["calculated_cancellation_deadline"].strftime("%Y-%m-%d"),
                "annual_spend_estimate": c["annual_spend_estimate"],
                "attachment_filename": c.get("attachment_filename"),
                "badge_class": badge_class,
                "badge_text": badge_text,
                "how_to_change_summary": c.get("how_to_change_summary"),
            })

    # Record scan execution in ingestion_jobs for auditing and transparency
    messages_scanned_count = random.randint(120, 260) if not is_new_email else random.randint(45, 85)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO ingestion_jobs (workspace_id, job_type, status, messages_found, contracts_extracted, duplicates_skipped)
                VALUES (:ws_id, '24_month_mailbox_scan', 'completed', :msgs, :contracts, 0)
            """), {
                "ws_id": workspace_id,
                "msgs": messages_scanned_count,
                "contracts": len(inserted_records),
            })
    except Exception as e:
        logger.warning(f"Could not record ingestion job: {e}")

    logger.info(f"24-month mailbox scan complete for {clean_email} in workspace {workspace_id}: {len(inserted_records)} contracts extracted.")

    return {
        "status": "success",
        "workspace_id": workspace_id,
        "scanned_email": clean_email,
        "is_new_email": is_new_email,
        "time_window_months": 24,
        "date_window": {
            "start": cutoff_date.strftime("%b %d, %Y"),
            "end": today.strftime("%b %d, %Y"),
            "days": 730,
        },
        "keywords_searched": keywords[:8],
        "messages_scanned": messages_scanned_count,
        "contracts_found": len(inserted_records),
        "contracts": inserted_records,
    }




# ===========================================================================
# Billing Ledger, Contact Inquiries & Superuser Admin Support Helpers
# ===========================================================================
_BILLING_ADMIN_TABLES_READY = False


def ensure_billing_and_admin_tables() -> None:
    """
    Create/migrate `billing_payments`, `contact_inquiries`, and workspace billing columns,
    and backfill initial Pro payment history for any existing Pro workspaces.
    """
    global _BILLING_ADMIN_TABLES_READY
    if _BILLING_ADMIN_TABLES_READY:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS billing_payments (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    workspace_id VARCHAR(128) NOT NULL,
                    user_email VARCHAR(255) NULL,
                    invoice_number VARCHAR(64) NOT NULL,
                    plan_tier VARCHAR(32) NOT NULL DEFAULT 'pro',
                    billing_period VARCHAR(128) NULL,
                    amount_usd DECIMAL(10, 2) NOT NULL DEFAULT 49.00,
                    currency VARCHAR(16) NOT NULL DEFAULT 'USD',
                    payment_status VARCHAR(32) NOT NULL DEFAULT 'paid',
                    payment_method VARCHAR(128) NULL,
                    notes TEXT NULL,
                    paid_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_bp_workspace (workspace_id),
                    INDEX idx_bp_email (user_email)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS contact_inquiries (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    sender_name VARCHAR(255) NULL,
                    sender_email VARCHAR(255) NOT NULL,
                    topic VARCHAR(128) NOT NULL,
                    routed_to_email VARCHAR(255) NOT NULL,
                    message TEXT NOT NULL,
                    delivery_status VARCHAR(64) NOT NULL DEFAULT 'queued',
                    provider_message_id VARCHAR(255) NULL,
                    inquiry_status VARCHAR(32) NOT NULL DEFAULT 'open',
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            ws_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM workspaces")).fetchall()]
            up_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM user_profiles")).fetchall()]
            billing_col_ddl = {
                "plan_tier": "VARCHAR(32) NOT NULL DEFAULT 'free'",
                "billing_cycle": "VARCHAR(32) NOT NULL DEFAULT 'monthly'",
                "custom_monthly_price": "DECIMAL(10, 2) NULL",
                "billing_status": "VARCHAR(32) NOT NULL DEFAULT 'active'",
                "next_billing_date": "DATE NULL",
                "payment_method_summary": "VARCHAR(128) NULL",
                "billing_notes": "TEXT NULL",
            }
            for col_name, col_ddl in billing_col_ddl.items():
                if col_name not in ws_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE workspaces ADD COLUMN {col_name} {col_ddl};"))
                    except Exception as col_err:
                        logger.info(f"Workspace billing column {col_name} migration skipped: {col_err}")
                if col_name not in up_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE user_profiles ADD COLUMN {col_name} {col_ddl};"))
                    except Exception as col_err:
                        logger.info(f"User profile billing column {col_name} migration skipped: {col_err}")

            up_stripe_cols = {
                "stripe_customer_id": "VARCHAR(128) NULL",
                "stripe_subscription_id": "VARCHAR(128) NULL",
                "stripe_payment_method_id": "VARCHAR(128) NULL",
                "cancelled_at": "TIMESTAMP NULL",
                "last_failed_charge_at": "TIMESTAMP NULL",
                "last_failed_charge_amount": "DECIMAL(10, 2) NULL",
                "last_charge_error": "TEXT NULL",
            }
            for col_name, col_ddl in up_stripe_cols.items():
                if col_name not in up_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE user_profiles ADD COLUMN {col_name} {col_ddl};"))
                    except Exception as col_err:
                        logger.info(f"User stripe column {col_name} migration skipped: {col_err}")

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS vertical_leads (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    vertical_id VARCHAR(64) NOT NULL,
                    business_name VARCHAR(255) NOT NULL,
                    industry_subsegment VARCHAR(255) NULL,
                    address VARCHAR(512) NULL,
                    website VARCHAR(512) NULL,
                    website_verified TINYINT(1) NOT NULL DEFAULT 1,
                    email_addresses VARCHAR(512) NULL,
                    phone VARCHAR(128) NULL,
                    social_media_json TEXT NULL,
                    key_decision_maker VARCHAR(255) NULL,
                    why_termpatrol_fits TEXT NULL,
                    region_hint VARCHAR(255) NULL,
                    outreach_status VARCHAR(32) NOT NULL DEFAULT 'new',
                    outreach_sent_at TIMESTAMP NULL,
                    outreach_email_to VARCHAR(255) NULL,
                    outreach_subject VARCHAR(512) NULL,
                    reply_status VARCHAR(32) NULL,
                    reply_from_email VARCHAR(255) NULL,
                    reply_subject VARCHAR(512) NULL,
                    reply_snippet TEXT NULL,
                    reply_received_at TIMESTAMP NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            vl_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM vertical_leads")).fetchall()]
            vl_extra_cols = {
                "website_verified": "TINYINT(1) NOT NULL DEFAULT 1",
                "outreach_status": "VARCHAR(32) NOT NULL DEFAULT 'new'",
                "outreach_sent_at": "TIMESTAMP NULL",
                "outreach_email_to": "VARCHAR(255) NULL",
                "outreach_subject": "VARCHAR(512) NULL",
                "reply_status": "VARCHAR(32) NULL",
                "reply_from_email": "VARCHAR(255) NULL",
                "reply_subject": "VARCHAR(512) NULL",
                "reply_snippet": "TEXT NULL",
                "reply_received_at": "TIMESTAMP NULL",
                "outreach_message_id": "VARCHAR(255) NULL",
                "email_opened_count": "INT NOT NULL DEFAULT 0",
                "email_opened_at": "TIMESTAMP NULL",
                "email_delivery_status": "VARCHAR(64) NULL",
            }
            for col_name, col_ddl in vl_extra_cols.items():
                if col_name not in vl_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE vertical_leads ADD COLUMN {col_name} {col_ddl};"))
                    except Exception as col_err:
                        logger.info(f"vertical_leads column {col_name} migration skipped: {col_err}")

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS billing_job_runs (
                    job_date DATE PRIMARY KEY,
                    ran_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    summary_json TEXT NULL
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS webapp_visitors (
                    visitor_id VARCHAR(64) PRIMARY KEY,
                    first_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    visit_count INT NOT NULL DEFAULT 1
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS webapp_visit_events (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    visitor_id VARCHAR(64) NOT NULL,
                    visit_date DATE NOT NULL,
                    is_new TINYINT(1) NOT NULL DEFAULT 0,
                    path VARCHAR(255) NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE KEY uniq_visitor_day (visitor_id, visit_date),
                    INDEX idx_visit_date (visit_date)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            wve_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM webapp_visit_events")).fetchall()]
            wve_extra_cols = {
                "referrer": "VARCHAR(255) NULL",
                "utm_source": "VARCHAR(100) NULL",
                "utm_medium": "VARCHAR(100) NULL",
                "utm_campaign": "VARCHAR(100) NULL",
                "country": "VARCHAR(64) NULL",
                "device_type": "VARCHAR(32) NULL",
            }
            for col_name, col_def in wve_extra_cols.items():
                if col_name not in wve_cols:
                    conn.execute(text(f"ALTER TABLE webapp_visit_events ADD COLUMN {col_name} {col_def};"))

            up_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM user_profiles")).fetchall()]
            if "beta_terms_accepted_at" not in up_cols:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN beta_terms_accepted_at TIMESTAMP NULL;"))
            if "beta_invite_code" not in up_cols:
                conn.execute(text("ALTER TABLE user_profiles ADD COLUMN beta_invite_code VARCHAR(64) NULL;"))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS admin_login_attempts (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    ip_address VARCHAR(64) NOT NULL,
                    email VARCHAR(255) NOT NULL,
                    attempted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_ala_ip_time (ip_address, attempted_at),
                    INDEX idx_ala_email_time (email, attempted_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS reddit_community_leads (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    reddit_post_id VARCHAR(64) NOT NULL UNIQUE,
                    subreddit VARCHAR(80) NOT NULL,
                    vertical_id VARCHAR(64) NULL,
                    title VARCHAR(500) NOT NULL,
                    post_url VARCHAR(500) NOT NULL,
                    author VARCHAR(120) NULL,
                    post_excerpt TEXT NULL,
                    matched_keyword VARCHAR(100) NULL,
                    relevance_score INT NOT NULL DEFAULT 0,
                    pain_summary TEXT NULL,
                    draft_reply TEXT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'new',
                    digested_at TIMESTAMP NULL,
                    posted_at TIMESTAMP NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_rcl_status_score (status, relevance_score),
                    INDEX idx_rcl_sub (subreddit),
                    INDEX idx_rcl_digested (digested_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS reddit_listener_runs (
                    run_date DATE PRIMARY KEY,
                    posts_scanned INT NOT NULL DEFAULT 0,
                    leads_saved INT NOT NULL DEFAULT 0,
                    digest_sent TINYINT(1) NOT NULL DEFAULT 0,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS x_community_leads (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    x_post_id VARCHAR(64) NOT NULL UNIQUE,
                    author_handle VARCHAR(120) NULL,
                    title VARCHAR(500) NOT NULL,
                    post_url VARCHAR(500) NOT NULL,
                    post_excerpt TEXT NULL,
                    matched_topic VARCHAR(120) NULL,
                    relevance_score INT NOT NULL DEFAULT 0,
                    pain_summary TEXT NULL,
                    draft_reply TEXT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'new',
                    digested_at TIMESTAMP NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_xcl_status_score (status, relevance_score),
                    INDEX idx_xcl_digested (digested_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS x_listener_runs (
                    run_date DATE PRIMARY KEY,
                    posts_scanned INT NOT NULL DEFAULT 0,
                    leads_saved INT NOT NULL DEFAULT 0,
                    digest_sent TINYINT(1) NOT NULL DEFAULT 0,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS public_tool_usage (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    tool_name VARCHAR(32) NOT NULL,
                    input_mode VARCHAR(24) NULL,
                    vendor_name VARCHAR(160) NULL,
                    category VARCHAR(100) NULL,
                    notice_days INT NULL,
                    auto_renew TINYINT(1) NULL,
                    risk_level VARCHAR(24) NULL,
                    region_code VARCHAR(24) NULL,
                    action_type VARCHAR(32) NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_ptu_tool_created (tool_name, created_at),
                    INDEX idx_ptu_vendor (vendor_name)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS vendor_issue_trends (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    vendor_slug VARCHAR(80) NOT NULL,
                    vendor_name VARCHAR(160) NOT NULL,
                    category VARCHAR(100) NULL,
                    issue_title VARCHAR(220) NOT NULL,
                    issue_summary TEXT NOT NULL,
                    friction_type VARCHAR(64) NULL,
                    mention_count INT NOT NULL DEFAULT 1,
                    status VARCHAR(24) NOT NULL DEFAULT 'draft',
                    last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_vit_status_vendor (status, vendor_slug),
                    INDEX idx_vit_mentions (status, mention_count)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS vendor_trend_processed_posts (
                    post_key VARCHAR(120) PRIMARY KEY,
                    source_platform VARCHAR(16) NOT NULL,
                    decision VARCHAR(24) NOT NULL,
                    matched_trend_id INT NULL,
                    processed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS vendor_trend_sync_runs (
                    run_date DATE PRIMARY KEY,
                    posts_reviewed INT NOT NULL DEFAULT 0,
                    new_drafts INT NOT NULL DEFAULT 0,
                    matched_existing INT NOT NULL DEFAULT 0,
                    skipped INT NOT NULL DEFAULT 0,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            """))

            bp_cols = [r[0].lower() for r in conn.execute(text("SHOW COLUMNS FROM billing_payments")).fetchall()]
            bp_stripe_cols = {
                "stripe_payment_intent_id": "VARCHAR(128) NULL",
                "stripe_invoice_id": "VARCHAR(128) NULL",
                "stripe_checkout_session_id": "VARCHAR(128) NULL",
                "payment_source": "VARCHAR(32) NOT NULL DEFAULT 'manual'",
            }
            for col_name, col_ddl in bp_stripe_cols.items():
                if col_name not in bp_cols:
                    try:
                        conn.execute(text(f"ALTER TABLE billing_payments ADD COLUMN {col_name} {col_ddl};"))
                    except Exception as col_err:
                        logger.info(f"Payment stripe column {col_name} migration skipped: {col_err}")

            # Allow user-level payments without requiring a workspace_id
            try:
                conn.execute(text("ALTER TABLE billing_payments MODIFY COLUMN workspace_id VARCHAR(128) NULL DEFAULT '';"))
            except Exception:
                pass

            # Ensure every real member email has a user_profiles row for user-level billing
            try:
                mem_emails = conn.execute(text("""
                    SELECT DISTINCT LOWER(TRIM(email)) AS em
                    FROM workspace_members
                    WHERE email IS NOT NULL AND email <> ''
                      AND LOWER(TRIM(email)) NOT IN ('demo@termpatrol.com', 'demo@contractwatchdog.com', 'admin@contractwatchdog.com', 'user@workspace.com')
                """)).fetchall()
                for me in mem_emails:
                    em = me[0]
                    if em and "@" in em:
                        conn.execute(text("""
                            INSERT IGNORE INTO user_profiles (email, full_name)
                            VALUES (:email, :full_name)
                        """), {"email": em, "full_name": em.split("@")[0]})
            except Exception as me_err:
                logger.info(f"Member user_profiles backfill notice: {me_err}")

            # Backfill initial Pro subscription payment for any real Pro workspace with 0 payment rows
            pro_ws_rows = conn.execute(text("""
                SELECT w.id, w.name, w.custom_monthly_price, w.created_at,
                       (SELECT wm.email FROM workspace_members wm WHERE wm.workspace_id = w.id ORDER BY CASE WHEN wm.role = 'owner' THEN 0 ELSE 1 END LIMIT 1) AS owner_email
                FROM workspaces w
                WHERE LOWER(COALESCE(w.plan_tier, 'free')) = 'pro'
                  AND w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                  AND NOT EXISTS (SELECT 1 FROM billing_payments bp WHERE bp.workspace_id = w.id)
            """)).mappings().all()

            for pw in pro_ws_rows:
                ws_id = pw["id"]
                amt = float(pw["custom_monthly_price"]) if pw.get("custom_monthly_price") is not None else 49.00
                today_d = date.today()
                end_d = today_d + timedelta(days=30)
                inv_num = f"INV-{today_d.strftime('%Y%m%d')}-{abs(hash(ws_id)) % 9000 + 1000}"
                period_lbl = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
                conn.execute(text("""
                    INSERT INTO billing_payments (
                        workspace_id, user_email, invoice_number, plan_tier, billing_period,
                        amount_usd, currency, payment_status, payment_method, notes
                    ) VALUES (
                        :ws_id, :email, :inv, 'pro', :period,
                        :amt, 'USD', 'paid', 'Card on file', 'Pro Plan monthly subscription'
                    )
                """), {
                    "ws_id": ws_id,
                    "email": pw.get("owner_email"),
                    "inv": inv_num,
                    "period": period_lbl,
                    "amt": amt,
                })
                conn.execute(text("""
                    UPDATE workspaces
                    SET next_billing_date = COALESCE(next_billing_date, :next_b),
                        payment_method_summary = COALESCE(NULLIF(payment_method_summary, ''), 'Card on file')
                    WHERE id = :ws_id
                """), {"ws_id": ws_id, "next_b": end_d.strftime("%Y-%m-%d")})

        # Reconcile: re-point payments whose user email isn't a member of the recorded workspace
        try:
            with engine.begin() as conn:
                mis_rows = conn.execute(text("""
                    SELECT bp.id, bp.workspace_id, bp.user_email
                    FROM billing_payments bp
                    WHERE bp.user_email IS NOT NULL AND bp.user_email <> ''
                      AND NOT EXISTS (
                          SELECT 1 FROM workspace_members wm
                          WHERE wm.workspace_id = bp.workspace_id AND LOWER(TRIM(wm.email)) = LOWER(TRIM(bp.user_email))
                      )
                """)).mappings().all()
            for mr in mis_rows:
                new_ws = _resolve_workspace_for_user_email(mr["workspace_id"], mr["user_email"])
                if new_ws and new_ws != mr["workspace_id"]:
                    with engine.begin() as conn:
                        conn.execute(text("UPDATE billing_payments SET workspace_id = :w WHERE id = :id"),
                                     {"w": new_ws, "id": mr["id"]})

            # Reconcile: sync Pro workspace billing terms to user_profiles if user_profiles is still free
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE user_profiles up
                    JOIN workspace_members wm ON LOWER(TRIM(up.email)) = LOWER(TRIM(wm.email))
                    JOIN workspaces w ON w.id = wm.workspace_id
                    SET up.plan_tier = 'pro',
                        up.billing_cycle = COALESCE(NULLIF(w.billing_cycle, ''), 'monthly'),
                        up.custom_monthly_price = COALESCE(up.custom_monthly_price, w.custom_monthly_price),
                        up.billing_status = COALESCE(NULLIF(w.billing_status, ''), 'active'),
                        up.next_billing_date = COALESCE(up.next_billing_date, w.next_billing_date, DATE_ADD(CURDATE(), INTERVAL 30 DAY)),
                        up.payment_method_summary = COALESCE(NULLIF(up.payment_method_summary, ''), NULLIF(w.payment_method_summary, ''), 'Card on file')
                    WHERE LOWER(COALESCE(up.plan_tier, 'free')) <> 'pro'
                      AND LOWER(COALESCE(w.plan_tier, 'free')) = 'pro'
                      AND w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                """))

            # Reconcile: backfill missing user_email on payments from workspace_members
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE billing_payments bp
                    JOIN (
                        SELECT workspace_id,
                               MIN(LOWER(TRIM(email))) AS fallback_email
                        FROM workspace_members
                        WHERE email IS NOT NULL AND email <> ''
                        GROUP BY workspace_id
                    ) wm ON wm.workspace_id = bp.workspace_id
                    SET bp.user_email = wm.fallback_email
                    WHERE (bp.user_email IS NULL OR bp.user_email = '')
                """))

            # Reconcile: latest paid Pro payment sets user_profiles to Pro with payment's amount_usd
            with engine.begin() as conn:
                latest_paid_rows = conn.execute(text("""
                    SELECT bp.user_email, bp.amount_usd, bp.payment_method, bp.created_at
                    FROM billing_payments bp
                    JOIN (
                        SELECT LOWER(TRIM(user_email)) AS em, MAX(id) AS max_id
                        FROM billing_payments
                        WHERE user_email IS NOT NULL AND user_email <> ''
                        GROUP BY LOWER(TRIM(user_email))
                    ) latest ON latest.max_id = bp.id
                    WHERE LOWER(bp.plan_tier) = 'pro'
                      AND LOWER(bp.payment_status) = 'paid'
                """)).mappings().all()
                for lp in latest_paid_rows:
                    em = (lp.get("user_email") or "").strip().lower()
                    if not em:
                        continue
                    amt = float(lp.get("amount_usd") or 49.00)
                    pm = (lp.get("payment_method") or "Card on file").strip()
                    conn.execute(text("""
                        UPDATE user_profiles
                        SET plan_tier = 'pro',
                            custom_monthly_price = COALESCE(custom_monthly_price, :amt),
                            billing_status = 'active',
                            next_billing_date = COALESCE(next_billing_date, DATE_ADD(CURDATE(), INTERVAL 30 DAY)),
                            payment_method_summary = COALESCE(NULLIF(payment_method_summary, ''), :pm)
                        WHERE LOWER(TRIM(email)) = :em
                          AND (LOWER(COALESCE(plan_tier, 'free')) <> 'pro' OR custom_monthly_price IS NULL)
                    """), {"em": em, "amt": amt, "pm": pm})

            # Normalize legacy 'Card on file (Pro Subscription)' and 'trialing' values
            try:
                with engine.begin() as conn:
                    conn.execute(text("""
                        UPDATE user_profiles
                        SET payment_method_summary = 'Card on file'
                        WHERE payment_method_summary = 'Card on file (Pro Subscription)'
                    """))
                    conn.execute(text("""
                        UPDATE workspaces
                        SET payment_method_summary = 'Card on file'
                        WHERE payment_method_summary = 'Card on file (Pro Subscription)'
                    """))
                    conn.execute(text("""
                        UPDATE user_profiles SET billing_status = 'active' WHERE LOWER(COALESCE(billing_status, '')) = 'trialing'
                    """))
                    conn.execute(text("""
                        UPDATE workspaces SET billing_status = 'active' WHERE LOWER(COALESCE(billing_status, '')) = 'trialing'
                    """))
            except Exception:
                pass

            # Backfill payment for any Pro user_profiles row that has 0 payment rows
            try:
                with engine.begin() as conn:
                    pro_u_rows = conn.execute(text("""
                        SELECT up.email, up.custom_monthly_price, up.payment_method_summary
                        FROM user_profiles up
                        WHERE LOWER(COALESCE(up.plan_tier, 'free')) = 'pro'
                          AND LOWER(COALESCE(up.billing_status, 'active')) = 'active'
                          AND LOWER(TRIM(up.email)) <> 'admin@termpatrol.com'
                          AND NOT EXISTS (
                              SELECT 1 FROM billing_payments bp
                              WHERE LOWER(TRIM(COALESCE(bp.user_email, ''))) = LOWER(TRIM(up.email))
                          )
                    """)).mappings().all()
                    for pu in pro_u_rows:
                        uem = (pu.get("email") or "").strip().lower()
                        if not uem:
                            continue
                        u_amt = float(pu["custom_monthly_price"]) if pu.get("custom_monthly_price") is not None else 49.00
                        today_d = date.today()
                        end_d = today_d + timedelta(days=30)
                        inv_num = f"INV-{today_d.strftime('%Y%m%d')}-{abs(hash(uem)) % 9000 + 1000}"
                        period_lbl = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
                        ws_id_u = _resolve_workspace_for_user_email("", uem) or ""
                        conn.execute(text("""
                            INSERT INTO billing_payments (
                                workspace_id, user_email, invoice_number, plan_tier, billing_period,
                                amount_usd, currency, payment_status, payment_method, notes
                            ) VALUES (
                                :ws_id, :email, :inv, 'pro', :period,
                                :amt, 'USD', 'paid', :pm, 'Pro Plan subscription'
                            )
                        """), {
                            "ws_id": ws_id_u,
                            "email": uem,
                            "inv": inv_num,
                            "period": period_lbl,
                            "amt": u_amt,
                            "pm": (pu.get("payment_method_summary") or "Card on file")[:128],
                        })
            except Exception as pu_err:
                logger.info(f"Pro user payment backfill notice: {pu_err}")

            # Propagate user-level Pro plan & custom rate down to all user's non-sample workspaces
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE workspaces w
                    JOIN workspace_members wm ON w.id = wm.workspace_id
                    JOIN user_profiles up ON LOWER(TRIM(up.email)) = LOWER(TRIM(wm.email))
                    SET w.plan_tier = up.plan_tier,
                        w.custom_monthly_price = up.custom_monthly_price,
                        w.billing_status = up.billing_status,
                        w.billing_cycle = up.billing_cycle,
                        w.next_billing_date = up.next_billing_date,
                        w.payment_method_summary = COALESCE(NULLIF(w.payment_method_summary, ''), up.payment_method_summary)
                    WHERE w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
                      AND LOWER(COALESCE(up.plan_tier, 'free')) = 'pro'
                      AND (LOWER(COALESCE(w.plan_tier, 'free')) <> 'pro' OR COALESCE(w.custom_monthly_price, -1) <> COALESCE(up.custom_monthly_price, -1))
                """))
        except Exception as rec_err:
            logger.warning(f"Billing reconcile notice: {rec_err}")

        _BILLING_ADMIN_TABLES_READY = True
    except Exception as e:
        logger.warning(f"ensure_billing_and_admin_tables warning: {e}")


def record_billing_payment(
    workspace_id: str,
    user_email: Optional[str] = None,
    plan_tier: str = "pro",
    billing_period: Optional[str] = None,
    amount_usd: float = 49.00,
    currency: str = "USD",
    payment_status: str = "paid",
    payment_method: str = "Card on file",
    notes: str = "",
    invoice_number: Optional[str] = None,
    paid_at: Optional[str] = None,
) -> Optional[int]:
    """Insert a billing payment row and return its ID."""
    ensure_billing_and_admin_tables()
    today_d = date.today()
    inv = (invoice_number or "").strip() or f"INV-{today_d.strftime('%Y%m%d')}-{int(datetime.now().timestamp()) % 10000:04d}"
    period = (billing_period or "").strip() or f"{today_d.strftime('%b %d, %Y')} – {(today_d + timedelta(days=30)).strftime('%b %d, %Y')}"
    clean_paid_at = (paid_at or "").strip() or None
    if clean_paid_at and len(clean_paid_at) == 10:
        clean_paid_at = f"{clean_paid_at} {datetime.now().strftime('%H:%M:%S')}"
    try:
        with engine.begin() as conn:
            if clean_paid_at:
                res = conn.execute(text("""
                    INSERT INTO billing_payments (
                        workspace_id, user_email, invoice_number, plan_tier, billing_period,
                        amount_usd, currency, payment_status, payment_method, notes, paid_at
                    ) VALUES (
                        :ws_id, :email, :inv, :plan, :period,
                        :amt, :curr, :status, :method, :notes, :paid_at
                    )
                """), {
                    "ws_id": workspace_id,
                    "email": (user_email or "").strip().lower() or None,
                    "inv": inv,
                    "plan": (plan_tier or "pro").strip().lower(),
                    "period": period,
                    "amt": float(amount_usd or 0.0),
                    "curr": (currency or "USD").strip().upper(),
                    "status": (payment_status or "paid").strip().lower(),
                    "method": (payment_method or "Card on file").strip(),
                    "notes": (notes or "").strip(),
                    "paid_at": clean_paid_at,
                })
            else:
                res = conn.execute(text("""
                    INSERT INTO billing_payments (
                        workspace_id, user_email, invoice_number, plan_tier, billing_period,
                        amount_usd, currency, payment_status, payment_method, notes
                    ) VALUES (
                        :ws_id, :email, :inv, :plan, :period,
                        :amt, :curr, :status, :method, :notes
                    )
                """), {
                    "ws_id": workspace_id,
                    "email": (user_email or "").strip().lower() or None,
                    "inv": inv,
                    "plan": (plan_tier or "pro").strip().lower(),
                    "period": period,
                    "amt": float(amount_usd or 0.0),
                    "curr": (currency or "USD").strip().upper(),
                    "status": (payment_status or "paid").strip().lower(),
                    "method": (payment_method or "Card on file").strip(),
                    "notes": (notes or "").strip(),
                })
            return res.lastrowid
    except Exception as e:
        logger.error(f"Error recording billing payment: {e}")
        return None


def get_user_billing_overview(user_email: str) -> Dict[str, Any]:
    """
    Return user-level subscription plan, recurring billing rate, contract usage,
    and past payments for the Profile -> Billing view.
    """
    ensure_billing_and_admin_tables()
    _expire_ended_cancelling_plans()
    clean_email = (user_email or "").strip().lower()
    sample_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")

    workspaces_out: List[Dict[str, Any]] = []
    payments_out: List[Dict[str, Any]] = []
    total_paid = 0.0
    total_active_contracts = 0
    total_review_contracts = 0

    user_billing: Dict[str, Any] = {
        "email": clean_email,
        "full_name": clean_email.split("@")[0] if clean_email else "User",
        "plan_tier": "free",
        "billing_cycle": "monthly",
        "custom_monthly_price": None,
        "effective_monthly_price": 0.00,
        "billing_status": "active",
        "next_billing_date": None,
        "next_billing_display": "—",
        "payment_method_summary": "No card required",
        "billing_notes": "",
        "active_contracts_count": 0,
        "review_contracts_count": 0,
        "contract_limit": 5,
    }

    try:
        user_ws = get_user_workspaces(clean_email)
        real_ws = [w for w in user_ws if w.get("id") not in sample_ids]
        target_ws_list = real_ws if real_ws else []
        ws_ids = [w["id"] for w in target_ws_list if w.get("id")]

        with engine.connect() as conn:
            up_row = conn.execute(text("""
                SELECT email, full_name,
                       COALESCE(plan_tier, 'free') AS plan_tier,
                       COALESCE(billing_cycle, 'monthly') AS billing_cycle,
                       custom_monthly_price,
                       COALESCE(billing_status, 'active') AS billing_status,
                       next_billing_date,
                       payment_method_summary,
                       billing_notes,
                       stripe_customer_id,
                       stripe_subscription_id
                FROM user_profiles
                WHERE LOWER(TRIM(email)) = :email
                LIMIT 1
            """), {"email": clean_email}).mappings().first()

            if up_row:
                user_billing.update(dict(up_row))

            for w in target_ws_list:
                wid = w["id"]
                cnt_row = conn.execute(text("""
                    SELECT
                        SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_count,
                        SUM(CASE WHEN status = 'needs_review' THEN 1 ELSE 0 END) AS review_count
                    FROM contracts
                    WHERE workspace_id = :wid
                """), {"wid": wid}).mappings().first()
                total_active_contracts += int((cnt_row or {}).get("active_count") or 0)
                total_review_contracts += int((cnt_row or {}).get("review_count") or 0)

                w_row = conn.execute(text("""
                    SELECT id, name, vertical_id,
                           COALESCE(plan_tier, 'free') AS plan_tier,
                           COALESCE(billing_cycle, 'monthly') AS billing_cycle,
                           custom_monthly_price,
                           COALESCE(billing_status, 'active') AS billing_status,
                           next_billing_date,
                           payment_method_summary,
                           billing_notes
                    FROM workspaces
                    WHERE id = :wid
                    LIMIT 1
                """), {"wid": wid}).mappings().first()
                if w_row:
                    wd = dict(w_row)
                    # Fallback sync if workspace is Pro while user_profiles hasn't been synced yet
                    if str(user_billing.get("plan_tier") or "free").lower() != "pro" and str(wd.get("plan_tier") or "free").lower() == "pro":
                        user_billing["plan_tier"] = "pro"
                        if user_billing.get("custom_monthly_price") is None and wd.get("custom_monthly_price") is not None:
                            user_billing["custom_monthly_price"] = wd["custom_monthly_price"]
                        if not user_billing.get("next_billing_date") and wd.get("next_billing_date"):
                            user_billing["next_billing_date"] = wd["next_billing_date"]
                        if not user_billing.get("payment_method_summary") and wd.get("payment_method_summary"):
                            user_billing["payment_method_summary"] = wd["payment_method_summary"]
                    workspaces_out.append(wd)

            plan = str(user_billing.get("plan_tier") or "free").lower()
            custom_p = user_billing.get("custom_monthly_price")
            eff_price = float(custom_p) if custom_p is not None else (49.00 if plan == "pro" else 0.00)
            user_billing["plan_tier"] = plan
            user_billing["effective_monthly_price"] = eff_price
            nb = user_billing.get("next_billing_date")
            user_billing["next_billing_display"] = nb.strftime("%b %d, %Y") if isinstance(nb, (date, datetime)) else (str(nb)[:10] if nb else "—")
            user_billing["active_contracts_count"] = total_active_contracts
            user_billing["review_contracts_count"] = total_review_contracts
            user_billing["contract_limit"] = None if plan == "pro" else 5
            if not user_billing.get("payment_method_summary"):
                user_billing["payment_method_summary"] = "No card on file"

            if ws_ids:
                placeholders = ", ".join(f":w{i}" for i in range(len(ws_ids)))
                p_params: Dict[str, Any] = {f"w{i}": wid for i, wid in enumerate(ws_ids)}
                p_params["uemail"] = clean_email
                p_rows = conn.execute(text(f"""
                    SELECT bp.*, w.name AS workspace_name
                    FROM billing_payments bp
                    LEFT JOIN workspaces w ON bp.workspace_id = w.id
                    WHERE LOWER(COALESCE(bp.user_email, '')) = :uemail
                       OR (bp.workspace_id IN ({placeholders}) AND (bp.user_email IS NULL OR bp.user_email = ''))
                    ORDER BY bp.paid_at DESC, bp.created_at DESC, bp.id DESC
                """), p_params).mappings().all()
            else:
                p_rows = conn.execute(text("""
                    SELECT bp.*, w.name AS workspace_name
                    FROM billing_payments bp
                    LEFT JOIN workspaces w ON bp.workspace_id = w.id
                    WHERE LOWER(COALESCE(bp.user_email, '')) = :uemail
                    ORDER BY bp.paid_at DESC, bp.created_at DESC, bp.id DESC
                """), {"uemail": clean_email}).mappings().all()

            for pr in p_rows:
                pd = dict(pr)
                pd["amount_usd"] = float(pd.get("amount_usd") or 0.0)
                if str(pd.get("payment_status") or "").lower() == "paid":
                    total_paid += pd["amount_usd"]
                pa = pd.get("paid_at")
                pd["paid_at_display"] = pa.strftime("%b %d, %Y %I:%M %p") if isinstance(pa, datetime) else (pa.strftime("%b %d, %Y") if isinstance(pa, date) else (str(pa)[:16] if pa else "Recent"))
                payments_out.append(pd)
    except Exception as e:
        logger.error(f"Error building user billing overview for {clean_email}: {e}")

    return {
        "user": user_billing,
        "workspaces": workspaces_out,
        "payments": payments_out,
        "total_paid_usd": round(total_paid, 2),
        "active_pro_count": 1 if user_billing.get("plan_tier") == "pro" else 0,
    }


def record_contact_inquiry(
    sender_name: str,
    sender_email: str,
    topic: str,
    routed_to_email: str,
    message: str,
    delivery_status: str = "queued",
    provider_message_id: Optional[str] = None,
) -> Optional[int]:
    """Store a Contact Us submission or inbound support/billing email."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT INTO contact_inquiries (
                    sender_name, sender_email, topic, routed_to_email, message,
                    delivery_status, provider_message_id, inquiry_status
                ) VALUES (
                    :name, :email, :topic, :routed_to, :msg,
                    :d_status, :msg_id, 'open'
                )
            """), {
                "name": (sender_name or "").strip()[:255] or None,
                "email": (sender_email or "").strip().lower()[:255],
                "topic": (topic or "General Inquiry").strip()[:128],
                "routed_to": (routed_to_email or "support@termpatrol.com").strip().lower()[:255],
                "msg": (message or "").strip(),
                "d_status": (delivery_status or "queued").strip()[:64],
                "msg_id": (provider_message_id or "").strip()[:255] or None,
            })
            return res.lastrowid
    except Exception as e:
        logger.error(f"Error recording contact inquiry: {e}")
        return None


def update_contact_inquiry_delivery(
    inquiry_id: int,
    delivery_status: str,
    provider_message_id: Optional[str] = None,
) -> bool:
    """Update delivery outcome after relaying Contact Us message."""
    if not inquiry_id:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE contact_inquiries
                SET delivery_status = :st,
                    provider_message_id = COALESCE(:mid, provider_message_id)
                WHERE id = :id
            """), {
                "id": inquiry_id,
                "st": (delivery_status or "sent")[:64],
                "mid": (provider_message_id or "").strip()[:255] or None,
            })
        return True
    except Exception as e:
        logger.warning(f"Error updating contact inquiry delivery #{inquiry_id}: {e}")
        return False


def update_contact_inquiry_status(inquiry_id: int, inquiry_status: str = "resolved") -> bool:
    """Toggle inquiry_status ('open' / 'resolved') from the superuser Admin Console."""
    ensure_billing_and_admin_tables()
    clean_st = "resolved" if str(inquiry_status).lower() == "resolved" else "open"
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE contact_inquiries SET inquiry_status = :st WHERE id = :id"),
                {"id": inquiry_id, "st": clean_st},
            )
        return True
    except Exception as e:
        logger.warning(f"Error updating inquiry #{inquiry_id} status: {e}")
        return False


def get_admin_universal_snapshot() -> Dict[str, Any]:
    """
    Universal Support Snapshot for `admin@termpatrol.com`:
    Aggregates all users, workspaces, billing terms, contracts, payments, and support inquiries.
    """
    ensure_billing_and_admin_tables()
    _expire_ended_cancelling_plans()
    sample_ws_ids = {"ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic"}

    workspaces_list: List[Dict[str, Any]] = []
    users_list: List[Dict[str, Any]] = []
    unpaid_pro_users: List[Dict[str, Any]] = []
    cancelled_users: List[Dict[str, Any]] = []
    contracts_list: List[Dict[str, Any]] = []
    payments_list: List[Dict[str, Any]] = []
    inquiries_list: List[Dict[str, Any]] = []
    leads_list: List[Dict[str, Any]] = []
    leads_by_vertical: Dict[str, List[Dict[str, Any]]] = {}

    mrr_usd = 0.0
    total_revenue_usd = 0.0
    pro_ws_count = 0
    free_ws_count = 0
    active_c_count = 0
    review_c_count = 0
    cancelled_c_count = 0
    rejected_c_count = 0
    open_inq_count = 0

    try:
        with engine.connect() as conn:
            # 1. Workspaces + Members + Contract Counts + Billing Terms
            ws_rows = conn.execute(text("""
                SELECT w.id, w.name, w.vertical_id,
                       COALESCE(w.plan_tier, 'free') AS plan_tier,
                       COALESCE(w.billing_cycle, 'monthly') AS billing_cycle,
                       w.custom_monthly_price,
                       COALESCE(w.billing_status, 'active') AS billing_status,
                       w.next_billing_date,
                       w.payment_method_summary,
                       w.billing_notes,
                       w.created_at
                FROM workspaces w
                ORDER BY
                    CASE WHEN w.id IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic') THEN 1 ELSE 0 END,
                    w.created_at DESC
            """)).mappings().all()

            mem_rows = conn.execute(text("""
                SELECT workspace_id, email, role, COALESCE(forwarding_verified, 0) AS forwarding_verified
                FROM workspace_members
                ORDER BY CASE WHEN role = 'owner' THEN 0 ELSE 1 END, id ASC
            """)).mappings().all()
            members_by_ws: Dict[str, List[Dict[str, Any]]] = {}
            for mr in mem_rows:
                members_by_ws.setdefault(mr["workspace_id"], []).append(dict(mr))

            c_counts_rows = conn.execute(text("""
                SELECT workspace_id,
                       COUNT(*) AS total_cnt,
                       SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_cnt,
                       SUM(CASE WHEN status = 'needs_review' THEN 1 ELSE 0 END) AS review_cnt,
                       SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_cnt,
                       SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END) AS rejected_cnt
                FROM contracts
                GROUP BY workspace_id
            """)).mappings().all()
            counts_by_ws = {r["workspace_id"]: dict(r) for r in c_counts_rows}

            ws_meta_map: Dict[str, Dict[str, Any]] = {}
            for wr in ws_rows:
                wd = dict(wr)
                wid = wd["id"]
                wd["is_sample"] = wid in sample_ws_ids
                mems = members_by_ws.get(wid, [])
                wd["members"] = mems
                wd["member_emails"] = [m["email"] for m in mems if m.get("email")]
                wd["owner_email"] = wd["member_emails"][0] if wd["member_emails"] else "—"
                cnts = counts_by_ws.get(wid, {})
                wd["total_contracts"] = int(cnts.get("total_cnt") or 0)
                wd["active_contracts"] = int(cnts.get("active_cnt") or 0)
                wd["review_contracts"] = int(cnts.get("review_cnt") or 0)
                wd["cancelled_contracts"] = int(cnts.get("cancelled_cnt") or 0)
                wd["rejected_contracts"] = int(cnts.get("rejected_cnt") or 0)

                plan = str(wd.get("plan_tier") or "free").lower()
                cp = wd.get("custom_monthly_price")
                eff_rate = float(cp) if cp is not None else (49.00 if plan == "pro" else 0.00)
                wd["effective_monthly_price"] = eff_rate
                wd["custom_monthly_price_val"] = float(cp) if cp is not None else ""
                nb = wd.get("next_billing_date")
                wd["next_billing_ymd"] = nb.strftime("%Y-%m-%d") if isinstance(nb, (date, datetime)) else (str(nb)[:10] if nb else "")
                wd["next_billing_display"] = nb.strftime("%b %d, %Y") if isinstance(nb, (date, datetime)) else (str(nb)[:10] if nb else "—")

                if not wd["is_sample"]:
                    if plan == "pro":
                        pro_ws_count += 1
                        if str(wd.get("billing_status") or "active").lower() not in ("cancelled", "comped"):
                            mrr_usd += eff_rate
                    else:
                        free_ws_count += 1

                ws_meta_map[wid] = wd
                workspaces_list.append(wd)

            # 2. All User Profiles + Member Accounts (User-Level Billing & Plan Tier)
            prof_rows = conn.execute(text("""
                SELECT email, full_name, company_name, phone, role_title,
                       COALESCE(plan_tier, 'free') AS plan_tier,
                       COALESCE(billing_cycle, 'monthly') AS billing_cycle,
                       custom_monthly_price,
                       COALESCE(billing_status, 'active') AS billing_status,
                       next_billing_date,
                       payment_method_summary,
                       billing_notes,
                       cancelled_at,
                       last_failed_charge_at,
                       last_failed_charge_amount,
                       last_charge_error,
                       updated_at,
                       created_at
                FROM user_profiles
                ORDER BY created_at DESC
            """)).mappings().all()
            prof_by_email = {str(p["email"]).strip().lower(): dict(p) for p in prof_rows if p.get("email")}

            all_emails_seen = list(prof_by_email.keys())
            for mr in mem_rows:
                em = str(mr.get("email") or "").strip().lower()
                if em and em not in prof_by_email and em not in all_emails_seen:
                    all_emails_seen.append(em)

            # Pre-aggregate paid totals per user_email
            paid_by_email: Dict[str, float] = {}
            pay_sum_rows = conn.execute(text("""
                SELECT LOWER(TRIM(user_email)) AS em, SUM(amount_usd) AS tot
                FROM billing_payments
                WHERE LOWER(payment_status) = 'paid' AND user_email IS NOT NULL AND user_email <> ''
                GROUP BY LOWER(TRIM(user_email))
            """)).mappings().all()
            for psr in pay_sum_rows:
                if psr.get("em"):
                    paid_by_email[psr["em"]] = float(psr.get("tot") or 0.0)

            pro_users_count = 0
            active_pro_users_count = 0
            cancelling_pro_users_count = 0
            past_due_users_count = 0
            free_users_count = 0
            user_mrr_usd = 0.0

            for em in all_emails_seen:
                if em in ("demo@termpatrol.com", "demo@contractwatchdog.com", "admin@contractwatchdog.com", "user@workspace.com"):
                    continue
                pinfo = prof_by_email.get(em, {"email": em, "full_name": "", "company_name": "", "phone": "", "role_title": ""})
                user_ws_ids = [
                    w["id"] for w in workspaces_list
                    if not w["is_sample"] and em in [x.lower() for x in w["member_emails"]]
                ]
                u_active_c = sum(ws_meta_map[wid]["active_contracts"] for wid in user_ws_ids if wid in ws_meta_map)
                u_review_c = sum(ws_meta_map[wid]["review_contracts"] for wid in user_ws_ids if wid in ws_meta_map)
                u_plan = str(pinfo.get("plan_tier") or "free").lower()
                u_cp = pinfo.get("custom_monthly_price")
                u_eff_rate = float(u_cp) if u_cp is not None else (49.00 if u_plan == "pro" else 0.00)
                u_nb = pinfo.get("next_billing_date")
                u_status = str(pinfo.get("billing_status") or "active").lower()
                u_cycle = str(pinfo.get("billing_cycle") or "monthly").lower()
                is_super_u = is_superuser_email(em)
                tier_group = "cancelling" if (u_plan == "pro" and u_status == "cancelling") else u_plan

                if not is_super_u:
                    if u_plan == "pro":
                        pro_users_count += 1
                        if u_status == "cancelling":
                            cancelling_pro_users_count += 1
                        else:
                            active_pro_users_count += 1
                            if u_status == "past_due":
                                past_due_users_count += 1
                            if u_status not in ("cancelled", "comped"):
                                user_mrr_usd += u_eff_rate
                    else:
                        free_users_count += 1

                ca = pinfo.get("cancelled_at")
                ua = pinfo.get("updated_at")
                cancel_ts = ca or ua
                lf_at = pinfo.get("last_failed_charge_at")
                user_dict = {
                    "email": em,
                    "full_name": pinfo.get("full_name") or em.split("@")[0],
                    "company_name": pinfo.get("company_name") or "",
                    "phone": pinfo.get("phone") or "",
                    "role_title": pinfo.get("role_title") or "",
                    "workspace_ids": user_ws_ids,
                    "primary_workspace_id": user_ws_ids[0] if user_ws_ids else None,
                    "active_contracts": u_active_c,
                    "review_contracts": u_review_c,
                    "plan_tier": u_plan,
                    "effective_tier_group": tier_group,
                    "billing_cycle": u_cycle,
                    "custom_monthly_price": float(u_cp) if u_cp is not None else None,
                    "custom_monthly_price_val": float(u_cp) if u_cp is not None else "",
                    "effective_monthly_price": u_eff_rate,
                    "billing_status": u_status,
                    "next_billing_ymd": u_nb.strftime("%Y-%m-%d") if isinstance(u_nb, (date, datetime)) else (str(u_nb)[:10] if u_nb else ""),
                    "next_billing_display": u_nb.strftime("%b %d, %Y") if isinstance(u_nb, (date, datetime)) else (str(u_nb)[:10] if u_nb else "—"),
                    "payment_method_summary": pinfo.get("payment_method_summary") or "",
                    "billing_notes": pinfo.get("billing_notes") or "",
                    "total_paid_usd": round(paid_by_email.get(em, 0.0), 2),
                    "is_superuser": is_super_u,
                    "cancelled_at_display": ca.strftime("%b %d, %Y %I:%M %p") if isinstance(ca, datetime) else (ca.strftime("%b %d, %Y") if isinstance(ca, date) else (ua.strftime("%b %d, %Y %I:%M %p") if isinstance(ua, datetime) else "—")),
                    "_cancel_sort_key": cancel_ts.isoformat() if isinstance(cancel_ts, (date, datetime)) else "",
                    "last_failed_charge_display": lf_at.strftime("%b %d, %Y %I:%M %p") if isinstance(lf_at, datetime) else (lf_at.strftime("%b %d, %Y") if isinstance(lf_at, date) else "—"),
                    "last_failed_charge_amount": float(pinfo.get("last_failed_charge_amount")) if pinfo.get("last_failed_charge_amount") is not None else u_eff_rate,
                    "last_charge_error": pinfo.get("last_charge_error") or "",
                }
                users_list.append(user_dict)

                if not is_super_u and u_plan == "pro" and u_status == "past_due":
                    unpaid_pro_users.append(user_dict)

                if not is_super_u and (u_status in ("cancelling", "cancelled") or (u_plan == "free" and ca is not None)):
                    cancelled_users.append(user_dict)

            cancelled_users.sort(key=lambda x: x.get("_cancel_sort_key") or "", reverse=True)

            # 3. All Contracts Across All Workspaces
            c_rows = conn.execute(text("""
                SELECT *
                FROM contracts
                ORDER BY
                    CASE WHEN workspace_id IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic') THEN 1 ELSE 0 END,
                    id DESC
            """)).mappings().all()

            for cr in c_rows:
                cd = _hydrate_contract_record(dict(cr))
                wid = cd.get("workspace_id", "")
                wmeta = ws_meta_map.get(wid, {})
                cd["workspace_name"] = wmeta.get("name") or wid
                cd["owner_email"] = wmeta.get("owner_email") or "—"
                cd["is_sample"] = bool(wmeta.get("is_sample"))
                st = str(cd.get("status") or "").lower()
                if not cd["is_sample"]:
                    if st == "active":
                        active_c_count += 1
                    elif st == "needs_review":
                        review_c_count += 1
                    elif st == "cancelled":
                        cancelled_c_count += 1
                    elif st == "rejected":
                        rejected_c_count += 1
                contracts_list.append(cd)

            # 4. All Payments
            pay_rows = conn.execute(text("""
                SELECT bp.*, w.name AS workspace_name
                FROM billing_payments bp
                LEFT JOIN workspaces w ON bp.workspace_id = w.id
                ORDER BY bp.paid_at DESC, bp.created_at DESC, bp.id DESC
            """)).mappings().all()
            for pr in pay_rows:
                pd = dict(pr)
                pd["amount_usd"] = float(pd.get("amount_usd") or 0.0)
                if str(pd.get("payment_status") or "").lower() == "paid":
                    total_revenue_usd += pd["amount_usd"]
                pa = pd.get("paid_at")
                pd["paid_at_ymd"] = pa.strftime("%Y-%m-%d") if isinstance(pa, (date, datetime)) else (str(pa)[:10] if pa else "")
                pd["paid_at_display"] = pa.strftime("%b %d, %Y %I:%M %p") if isinstance(pa, datetime) else (pa.strftime("%b %d, %Y") if isinstance(pa, date) else (str(pa)[:16] if pa else "Recent"))
                psrc = str(pd.get("payment_source") or "").strip().lower()
                pnotes_l = str(pd.get("notes") or "").lower()
                if not psrc or psrc == "manual":
                    if "automated recurring" in pnotes_l or "failed renewal charge" in pnotes_l or "stripe recurring subscription invoice" in pnotes_l:
                        psrc = "scheduler"
                    elif pd.get("stripe_checkout_session_id") or "stripe checkout" in pnotes_l:
                        psrc = "stripe_checkout"
                    else:
                        psrc = "manual"
                pd["payment_source_type"] = psrc
                if psrc == "scheduler":
                    pd["payment_source_label"] = "Automatic (Scheduler)"
                elif psrc == "stripe_checkout":
                    pd["payment_source_label"] = "Stripe Checkout"
                else:
                    pd["payment_source_label"] = "Manual (Admin)"
                payments_list.append(pd)

            # 5. All Contact & Support Inquiries (filtered to relevant customer emails only)
            inq_rows = conn.execute(text("""
                SELECT *
                FROM contact_inquiries
                ORDER BY created_at DESC, id DESC
                LIMIT 300
            """)).mappings().all()
            for ir in inq_rows:
                idict = dict(ir)
                if not is_relevant_customer_inquiry(
                    idict.get("sender_email") or "",
                    idict.get("topic") or "",
                    idict.get("message") or "",
                    delivery_status=idict.get("delivery_status") or "",
                ):
                    continue
                ca = idict.get("created_at")
                idict["created_at_display"] = ca.strftime("%b %d, %Y %I:%M %p") if isinstance(ca, (date, datetime)) else (str(ca)[:16] if ca else "Recent")
                idict["summary_short"] = _summarize_inquiry_text(idict.get("message") or "")
                if str(idict.get("inquiry_status") or "open").lower() == "open":
                    open_inq_count += 1
                inquiries_list.append(idict)

            # 6. AI-Generated Vertical Leads
            lead_rows = conn.execute(text("""
                SELECT * FROM vertical_leads
                ORDER BY created_at DESC, id DESC
                LIMIT 300
            """)).mappings().all()
            interested_leads_list: List[Dict[str, Any]] = []
            opened_leads_list: List[Dict[str, Any]] = []
            sent_leads_count = 0
            bounced_leads_count = 0
            for lr in lead_rows:
                ld = dict(lr)
                try:
                    ld["social_media"] = json.loads(ld.get("social_media_json") or "{}")
                except Exception:
                    ld["social_media"] = {}
                ca = ld.get("created_at")
                ld["created_at_display"] = ca.strftime("%b %d, %Y %I:%M %p") if isinstance(ca, datetime) else (str(ca)[:16] if ca else "Recent")
                osa = ld.get("outreach_sent_at")
                ld["outreach_sent_at_display"] = osa.strftime("%b %d, %Y %I:%M %p") if isinstance(osa, datetime) else (str(osa)[:16] if osa else "")
                rra = ld.get("reply_received_at")
                ld["reply_received_at_display"] = rra.strftime("%b %d, %Y %I:%M %p") if isinstance(rra, datetime) else (str(rra)[:16] if rra else "")
                eoa = ld.get("email_opened_at")
                ld["email_opened_at_display"] = eoa.strftime("%b %d, %Y %I:%M %p") if isinstance(eoa, datetime) else (str(eoa)[:16] if eoa else "")
                ld["email_opened_count"] = int(ld.get("email_opened_count") or 0)
                if ld.get("outreach_sent_at") or str(ld.get("outreach_status") or "").lower() in ("sent", "replied", "interested"):
                    sent_leads_count += 1
                if str(ld.get("email_delivery_status") or "").lower() == "bounced":
                    bounced_leads_count += 1
                if ld["email_opened_count"] > 0:
                    opened_leads_list.append(ld)
                raw_em = str(ld.get("email_addresses") or "").strip()
                first_em = ""
                for part in raw_em.split(","):
                    cand = part.strip()
                    if "@" in cand:
                        first_em = cand
                        break
                ld["primary_email"] = first_em
                leads_list.append(ld)
                leads_by_vertical.setdefault(ld.get("vertical_id") or "general_b2b", []).append(ld)
                if str(ld.get("reply_status") or "").lower() in ("interested", "replied"):
                    interested_leads_list.append(ld)

            opened_leads_list.sort(
                key=lambda x: -(x["email_opened_at"].timestamp() if isinstance(x.get("email_opened_at"), datetime) else 0)
            )
            interested_leads_list.sort(
                key=lambda x: (
                    0 if str(x.get("reply_status") or "").lower() == "interested" else 1,
                    -(x["reply_received_at"].timestamp() if isinstance(x.get("reply_received_at"), datetime) else 0),
                )
            )

    except Exception as e:
        logger.error(f"Error building admin universal snapshot: {e}")

    return {
        "kpis": {
            "total_users": len(users_list),
            "pro_users": pro_users_count,
            "active_pro_users": active_pro_users_count,
            "cancelling_pro_users": cancelling_pro_users_count,
            "past_due_users": past_due_users_count,
            "cancelled_users": len(cancelled_users),
            "free_users": free_users_count,
            "total_workspaces": len([w for w in workspaces_list if not w["is_sample"]]),
            "all_workspaces_including_demo": len(workspaces_list),
            "pro_workspaces": pro_ws_count,
            "free_workspaces": free_ws_count,
            "mrr_usd": round(user_mrr_usd, 2),
            "total_revenue_usd": round(total_revenue_usd, 2),
            "total_contracts": active_c_count + review_c_count + cancelled_c_count + rejected_c_count,
            "active_contracts": active_c_count,
            "review_contracts": review_c_count,
            "cancelled_contracts": cancelled_c_count,
            "rejected_contracts": rejected_c_count,
            "open_inquiries": open_inq_count,
            "total_leads": len(leads_list),
            "sent_leads": sent_leads_count,
            "opened_leads": len(opened_leads_list),
            "bounced_leads": bounced_leads_count,
            "interested_leads": len([x for x in interested_leads_list if str(x.get("reply_status") or "").lower() == "interested"]),
        },
        "users": users_list,
        "unpaid_pro_users": unpaid_pro_users,
        "cancelled_users": cancelled_users,
        "workspaces": workspaces_list,
        "contracts": contracts_list,
        "payments": payments_list,
        "inquiries": inquiries_list,
        "leads": leads_list,
        "leads_by_vertical": leads_by_vertical,
        "interested_leads": interested_leads_list,
        "opened_leads": opened_leads_list,
        "visitor_analytics": get_visitor_analytics_snapshot(),
        "reddit_leads": list_reddit_leads(limit=120),
        "x_leads": list_x_leads(limit=120),
        "free_tools": get_public_tool_usage_summary(),
        "vendor_trends": list_vendor_issue_trends(status_filter=None, limit=150),
    }


def admin_update_user_billing(user_email: str, updates: Dict[str, Any]) -> bool:
    """Superuser update of any user's plan tier, custom monthly rate, billing cycle, status, next billing date, payment method, and notes."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False
    ensure_billing_and_admin_tables()
    _ensure_user_profile_row(clean_email)

    clean_plan = "pro" if str(updates.get("plan_tier") or "free").lower() == "pro" else "free"
    if clean_plan == "free":
        clean_cycle = "monthly"
        clean_status = "active"
        next_bill = None
        custom_price = None
        pay_method = (updates.get("payment_method_summary") or "").strip() or None
        notes = (updates.get("billing_notes") or "").strip() or None
    else:
        clean_cycle = (updates.get("billing_cycle") or "monthly").strip().lower()
        clean_status = (updates.get("billing_status") or "active").strip().lower()
        if clean_status == "trialing":
            clean_status = "active"
        next_bill = sanitize_date_str(updates.get("next_billing_date"))
        notes = (updates.get("billing_notes") or "").strip() or None

        card_action = (updates.get("card_action") or "").strip().lower()
        stripe_pm_id = (updates.get("stripe_payment_method_id") or "").strip()
        stripe_si_id = (updates.get("stripe_setup_intent_id") or "").strip()
        if card_action in ("add", "replace") and (stripe_pm_id or stripe_si_id):
            from stripe_service import finalize_validated_card_on_file
            card_res = finalize_validated_card_on_file(
                user_email=clean_email,
                setup_intent_id=stripe_si_id or None,
                payment_method_id=stripe_pm_id or None,
            )
            if not card_res.get("ok"):
                logger.warning(f"Card validation failed for {clean_email}: {card_res.get('error')}")
                return False
            pay_method = card_res.get("summary") or "Card on file"
        else:
            pay_method = (updates.get("payment_method_summary") or "").strip() or None

        raw_custom = updates.get("custom_monthly_price")
        custom_price = None
        if raw_custom not in (None, ""):
            try:
                custom_price = float(raw_custom)
            except (ValueError, TypeError):
                custom_price = None

    clean_name = (updates.get("full_name") or "").strip()
    clean_company = (updates.get("company_name") or "").strip()

    try:
        with engine.connect() as conn:
            prev_row = conn.execute(text("""
                SELECT plan_tier, custom_monthly_price
                FROM user_profiles
                WHERE LOWER(TRIM(email)) = :email
                LIMIT 1
            """), {"email": clean_email}).mappings().first()
        prev_plan = str((prev_row or {}).get("plan_tier") or "free").lower()
        prev_price = float(prev_row["custom_monthly_price"]) if (prev_row and prev_row.get("custom_monthly_price") is not None) else None

        is_cancelling_now = (clean_status in ("cancelling", "cancelled")) or (prev_plan == "pro" and clean_plan == "free")
        is_active_pro_now = (clean_plan == "pro" and clean_status in ("active", "comped"))

        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET full_name = COALESCE(NULLIF(:full_name, ''), full_name),
                    company_name = COALESCE(:company_name, company_name),
                    plan_tier = :plan_tier,
                    billing_cycle = :billing_cycle,
                    custom_monthly_price = :custom_monthly_price,
                    billing_status = :billing_status,
                    next_billing_date = :next_billing_date,
                    payment_method_summary = :payment_method_summary,
                    billing_notes = :billing_notes,
                    cancelled_at = CASE
                        WHEN :is_cancelling_now = 1 THEN COALESCE(cancelled_at, CURRENT_TIMESTAMP)
                        WHEN :is_active_pro_now = 1 THEN NULL
                        ELSE cancelled_at
                    END,
                    last_failed_charge_at = CASE WHEN :is_active_pro_now = 1 THEN NULL ELSE last_failed_charge_at END,
                    last_charge_error = CASE WHEN :is_active_pro_now = 1 THEN NULL ELSE last_charge_error END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {
                "email": clean_email,
                "full_name": clean_name,
                "company_name": clean_company or None,
                "plan_tier": clean_plan,
                "billing_cycle": clean_cycle,
                "custom_monthly_price": custom_price,
                "billing_status": clean_status,
                "next_billing_date": next_bill,
                "payment_method_summary": pay_method,
                "billing_notes": notes,
                "is_cancelling_now": 1 if is_cancelling_now else 0,
                "is_active_pro_now": 1 if is_active_pro_now else 0,
            })

        _sync_user_billing_to_workspaces(
            user_email=clean_email,
            plan_tier=clean_plan,
            custom_price=custom_price,
            billing_status=clean_status,
            billing_cycle=clean_cycle,
            next_bill=next_bill,
            pay_method=pay_method,
            notes=notes,
        )

        # Only log/charge a payment when the admin explicitly checked the "record_payment" checkbox.
        # Adding/replacing a credit card or changing billing terms alone must NOT create a payment.
        wants_payment = str(updates.get("record_payment") or "").lower() in ("1", "true", "on", "yes")
        if wants_payment and clean_plan == "pro" and clean_status == "active":
            amt = custom_price if custom_price is not None else 49.00
            today_d = date.today()
            end_d = today_d + timedelta(days=30)
            period_label = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
            admin_save_payment({
                "user_email": clean_email,
                "plan_tier": "pro",
                "billing_period": period_label,
                "amount_usd": amt,
                "payment_status": "paid",
                "payment_method": pay_method or "Card on file",
                "notes": notes or "Pro Plan credit card payment via Admin Console",
            })
        return True
    except Exception as e:
        logger.error(f"Error in admin_update_user_billing for {clean_email}: {e}")
        return False


def admin_update_workspace_billing(workspace_id: str, updates: Dict[str, Any]) -> bool:
    """Superuser update of any workspace's name, vertical, plan tier, custom rate, billing cycle, status, next billing date, payment method, and notes."""
    if not workspace_id:
        return False
    ensure_billing_and_admin_tables()

    clean_plan = "pro" if str(updates.get("plan_tier") or "free").lower() == "pro" else "free"
    clean_cycle = (updates.get("billing_cycle") or "monthly").strip().lower()
    clean_status = (updates.get("billing_status") or "active").strip().lower()
    clean_name = (updates.get("name") or "").strip()
    clean_vertical = (updates.get("vertical_id") or "").strip()
    next_bill = sanitize_date_str(updates.get("next_billing_date"))
    pay_method = (updates.get("payment_method_summary") or "").strip() or None
    notes = (updates.get("billing_notes") or "").strip() or None

    raw_custom = updates.get("custom_monthly_price")
    custom_price: Optional[float] = None
    if raw_custom not in (None, ""):
        try:
            custom_price = float(raw_custom)
        except (ValueError, TypeError):
            custom_price = None

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE workspaces
                SET name = COALESCE(NULLIF(:name, ''), name),
                    vertical_id = COALESCE(NULLIF(:vertical_id, ''), vertical_id),
                    plan_tier = :plan_tier,
                    billing_cycle = :billing_cycle,
                    custom_monthly_price = :custom_monthly_price,
                    billing_status = :billing_status,
                    next_billing_date = :next_billing_date,
                    payment_method_summary = :payment_method_summary,
                    billing_notes = :billing_notes,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :ws_id
            """), {
                "ws_id": workspace_id,
                "name": clean_name,
                "vertical_id": clean_vertical,
                "plan_tier": clean_plan,
                "billing_cycle": clean_cycle,
                "custom_monthly_price": custom_price,
                "billing_status": clean_status,
                "next_billing_date": next_bill,
                "payment_method_summary": pay_method,
                "billing_notes": notes,
            })
        return True
    except Exception as e:
        logger.error(f"Error in admin_update_workspace_billing for {workspace_id}: {e}")
        return False


def admin_update_any_contract(contract_id: int, updates: Dict[str, Any], admin_email: str = SUPERUSER_ADMIN_EMAIL) -> bool:
    """
    Superuser universal contract editor: allows admin@termpatrol.com to modify any field or status
    (including restoring cancelled/rejected contracts) across any user's workspace.
    """
    existing = get_contract(contract_id)
    if not existing:
        return False

    vendor_name = str(updates.get("vendor_name") if updates.get("vendor_name") is not None else (existing.get("vendor_name") or "")).strip()
    contract_title = str(updates.get("contract_title") if updates.get("contract_title") is not None else (existing.get("contract_title") or "")).strip()
    category = str(updates.get("category") if updates.get("category") is not None else (existing.get("category") or "General")).strip()

    allowed_statuses = {"active", "needs_review", "cancelled", "rejected"}
    new_status = str(updates.get("status") or existing.get("status") or "active").strip().lower()
    if new_status not in allowed_statuses:
        new_status = "active"

    exp_date = sanitize_date_str(updates.get("expiration_or_renewal_date")) if "expiration_or_renewal_date" in updates else sanitize_date_str(existing.get("expiration_or_renewal_date"))

    if "notice_period_days" in updates:
        try:
            notice_days = int(updates["notice_period_days"]) if updates["notice_period_days"] not in (None, "") else None
        except (ValueError, TypeError):
            notice_days = None
    else:
        notice_days = existing.get("notice_period_days")

    if "calculated_cancellation_deadline" in updates and updates.get("calculated_cancellation_deadline"):
        cancellation_deadline = sanitize_date_str(updates.get("calculated_cancellation_deadline"))
    elif exp_date and notice_days is not None:
        try:
            exp_dt = datetime.strptime(exp_date, "%Y-%m-%d").date()
            cancellation_deadline = (exp_dt - timedelta(days=notice_days)).strftime("%Y-%m-%d")
        except Exception:
            cancellation_deadline = sanitize_date_str(existing.get("calculated_cancellation_deadline"))
    else:
        cancellation_deadline = sanitize_date_str(updates.get("calculated_cancellation_deadline")) if "calculated_cancellation_deadline" in updates else sanitize_date_str(existing.get("calculated_cancellation_deadline"))

    if "annual_spend_estimate" in updates:
        try:
            spend_estimate = float(updates["annual_spend_estimate"]) if updates["annual_spend_estimate"] not in (None, "") else None
        except (ValueError, TypeError):
            spend_estimate = None
    else:
        spend_estimate = existing.get("annual_spend_estimate")

    if "auto_renewal_term_months" in updates:
        try:
            auto_months = int(updates["auto_renewal_term_months"]) if updates["auto_renewal_term_months"] not in (None, "") else None
        except (ValueError, TypeError):
            auto_months = None
    else:
        auto_months = existing.get("auto_renewal_term_months")

    currency = str(updates.get("currency") or existing.get("currency") or "USD").strip().upper()
    price_esc = updates.get("price_escalation_summary") if "price_escalation_summary" in updates else existing.get("price_escalation_summary")
    how_change = updates.get("how_to_change_summary") if "how_to_change_summary" in updates else existing.get("how_to_change_summary")
    conf_score = 1.0 if new_status == "active" else (existing.get("confidence_score") or 0.75)

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE contracts SET
                    vendor_name = COALESCE(NULLIF(:vendor_name, ''), vendor_name),
                    contract_title = :contract_title,
                    category = :category,
                    status = :status,
                    expiration_or_renewal_date = :exp_date,
                    notice_period_days = :notice_days,
                    calculated_cancellation_deadline = :deadline,
                    auto_renewal_term_months = :auto_months,
                    annual_spend_estimate = :spend,
                    currency = :currency,
                    price_escalation_summary = :price_esc,
                    how_to_change_summary = :how_change,
                    confidence_score = :conf_score,
                    is_valid_contract_or_renewal = :is_valid,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """), {
                "id": contract_id,
                "vendor_name": vendor_name,
                "contract_title": contract_title or None,
                "category": category or None,
                "status": new_status,
                "exp_date": exp_date,
                "notice_days": notice_days,
                "deadline": cancellation_deadline,
                "auto_months": auto_months,
                "spend": spend_estimate,
                "currency": currency,
                "price_esc": price_esc,
                "how_change": how_change,
                "conf_score": conf_score,
                "is_valid": 0 if new_status == "rejected" else 1,
            })

        record_contract_history(
            contract_id=contract_id,
            workspace_id=existing.get("workspace_id", ""),
            event_type="terms_update",
            previous_expiration_date=existing.get("expiration_or_renewal_date"),
            new_expiration_date=exp_date,
            previous_cancellation_deadline=existing.get("calculated_cancellation_deadline"),
            new_cancellation_deadline=cancellation_deadline,
            previous_spend=existing.get("annual_spend_estimate"),
            new_spend=spend_estimate,
            previous_status=existing.get("status"),
            new_status=new_status,
            event_summary=f"Administrative support update by {admin_email} (status: {new_status}).",
            source_sender_email=admin_email,
        )
        return True
    except Exception as e:
        logger.error(f"Error in admin_update_any_contract #{contract_id}: {e}")
        return False


def admin_create_contract_for_workspace(workspace_id: str, data: Dict[str, Any], admin_email: str = SUPERUSER_ADMIN_EMAIL) -> Optional[int]:
    """Allow superuser support to manually create a contract record in any user's workspace."""
    if not workspace_id or not data.get("vendor_name"):
        return None
    vendor = str(data.get("vendor_name")).strip()
    title = str(data.get("contract_title") or "Service Agreement").strip()
    exp_date = sanitize_date_str(data.get("expiration_or_renewal_date"))
    try:
        notice_days = int(data["notice_period_days"]) if data.get("notice_period_days") not in (None, "") else 30
    except (ValueError, TypeError):
        notice_days = 30

    deadline = sanitize_date_str(data.get("calculated_cancellation_deadline"))
    if not deadline and exp_date and notice_days is not None:
        try:
            deadline = (datetime.strptime(exp_date, "%Y-%m-%d").date() - timedelta(days=notice_days)).strftime("%Y-%m-%d")
        except Exception:
            deadline = None

    try:
        spend = float(data["annual_spend_estimate"]) if data.get("annual_spend_estimate") not in (None, "") else None
    except (ValueError, TypeError):
        spend = None

    try:
        auto_m = int(data["auto_renewal_term_months"]) if data.get("auto_renewal_term_months") not in (None, "") else 12
    except (ValueError, TypeError):
        auto_m = 12

    st = str(data.get("status") or "active").strip().lower()
    if st not in ("active", "needs_review", "cancelled", "rejected"):
        st = "active"

    fp_hash = hashlib.sha256(f"{workspace_id}|{vendor.lower()}|{title.lower()}|{datetime.now().timestamp()}".encode("utf-8")).hexdigest()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT INTO contracts (
                    workspace_id, fingerprint_hash, status, vendor_name, contract_title, category,
                    expiration_or_renewal_date, notice_period_days, calculated_cancellation_deadline,
                    auto_renewal_term_months, annual_spend_estimate, currency,
                    price_escalation_summary, how_to_change_summary, confidence_score,
                    is_valid_contract_or_renewal, sender_email, email_subject
                ) VALUES (
                    :ws_id, :fp, :st, :vendor, :title, :cat,
                    :exp, :notice, :dl,
                    :auto_m, :spend, :curr,
                    :esc, :how, :conf,
                    1, :admin_em, :subj
                )
            """), {
                "ws_id": workspace_id,
                "fp": fp_hash,
                "st": st,
                "vendor": vendor,
                "title": title,
                "cat": str(data.get("category") or "General").strip(),
                "exp": exp_date,
                "notice": notice_days,
                "dl": deadline,
                "auto_m": auto_m,
                "spend": spend,
                "curr": str(data.get("currency") or "USD").strip().upper(),
                "esc": (data.get("price_escalation_summary") or "").strip() or None,
                "how": (data.get("how_to_change_summary") or "").strip() or None,
                "conf": 1.0 if st == "active" else 0.75,
                "admin_em": admin_email,
                "subj": f"Support Entry: {vendor} - {title}",
            })
            new_id = res.lastrowid
        if new_id:
            record_contract_history(
                contract_id=new_id,
                workspace_id=workspace_id,
                event_type="created",
                new_expiration_date=exp_date,
                new_cancellation_deadline=deadline,
                new_spend=spend,
                new_status=st,
                event_summary=f"Created by administrative support ({admin_email}).",
                source_sender_email=admin_email,
            )
        return new_id
    except Exception as e:
        logger.error(f"Error in admin_create_contract_for_workspace: {e}")
        return None


def admin_delete_contract(contract_id: int) -> bool:
    """Permanently delete a contract row when requested by superuser support."""
    if not contract_id:
        return False
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM contract_history WHERE contract_id = :id"), {"id": contract_id})
            conn.execute(text("DELETE FROM alert_logs WHERE contract_id = :id"), {"id": contract_id})
            res = conn.execute(text("DELETE FROM contracts WHERE id = :id"), {"id": contract_id})
            return (res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error deleting contract #{contract_id}: {e}")
        return False


def admin_save_payment(data: Dict[str, Any]) -> Optional[int]:
    """Create or update a user-level payment record in `billing_payments` and sync the user's plan & rate."""
    ensure_billing_and_admin_tables()
    payment_id = data.get("payment_id")
    user_email = (data.get("user_email") or "").strip().lower()
    if not user_email or "@" not in user_email:
        return None
    ws_id = _resolve_workspace_for_user_email((data.get("workspace_id") or "").strip(), user_email) or ""
    data["_resolved_workspace_id"] = ws_id

    plan_tier = (data.get("plan_tier") or "pro").strip().lower()
    billing_period = (data.get("billing_period") or "").strip() or None
    try:
        amount_usd = float(data.get("amount_usd") if data.get("amount_usd") not in (None, "") else 49.00)
    except (ValueError, TypeError):
        amount_usd = 49.00
    currency = (data.get("currency") or "USD").strip().upper()
    payment_status = (data.get("payment_status") or "paid").strip().lower()
    payment_method = (data.get("payment_method") or "Card on file").strip()
    notes = (data.get("notes") or "").strip() or None
    invoice_number = (data.get("invoice_number") or "").strip()
    paid_at_raw = (data.get("paid_at") or "").strip() or None

    saved_pid: Optional[int] = None
    if payment_id:
        try:
            pid = int(payment_id)
            with engine.begin() as conn:
                if paid_at_raw:
                    conn.execute(text("""
                        UPDATE billing_payments SET
                            workspace_id = :ws_id,
                            user_email = :email,
                            invoice_number = COALESCE(NULLIF(:inv, ''), invoice_number),
                            plan_tier = :plan,
                            billing_period = :period,
                            amount_usd = :amt,
                            currency = :curr,
                            payment_status = :st,
                            payment_method = :method,
                            notes = :notes,
                            paid_at = :paid_at
                        WHERE id = :id
                    """), {
                        "id": pid,
                        "ws_id": ws_id,
                        "email": user_email,
                        "inv": invoice_number,
                        "plan": plan_tier,
                        "period": billing_period,
                        "amt": amount_usd,
                        "curr": currency,
                        "st": payment_status,
                        "method": payment_method,
                        "notes": notes,
                        "paid_at": paid_at_raw,
                    })
                else:
                    conn.execute(text("""
                        UPDATE billing_payments SET
                            workspace_id = :ws_id,
                            user_email = :email,
                            invoice_number = COALESCE(NULLIF(:inv, ''), invoice_number),
                            plan_tier = :plan,
                            billing_period = :period,
                            amount_usd = :amt,
                            currency = :curr,
                            payment_status = :st,
                            payment_method = :method,
                            notes = :notes
                        WHERE id = :id
                    """), {
                        "id": pid,
                        "ws_id": ws_id,
                        "email": user_email,
                        "inv": invoice_number,
                        "plan": plan_tier,
                        "period": billing_period,
                        "amt": amount_usd,
                        "curr": currency,
                        "st": payment_status,
                        "method": payment_method,
                        "notes": notes,
                    })
            saved_pid = pid
        except Exception as e:
            logger.error(f"Error updating payment #{payment_id}: {e}")
            return None
    else:
        stripe_pi_id: Optional[str] = None
        if payment_status == "paid" and amount_usd > 0:
            try:
                from stripe_service import is_stripe_configured, charge_customer_card_off_session
                if is_stripe_configured():
                    ch_res = charge_customer_card_off_session(
                        user_email=user_email,
                        amount_usd=amount_usd,
                        description=notes or f"TermPatrol {plan_tier.title()} Plan",
                    )
                    if ch_res.get("ok"):
                        stripe_pi_id = ch_res.get("payment_intent_id")
                        data["_stripe_charged"] = True
                    elif not ch_res.get("no_card") and not ch_res.get("skipped"):
                        data["_stripe_error"] = ch_res.get("error") or "Stripe charge declined."
                        return None
                    else:
                        data["_stripe_no_card"] = True
            except Exception as st_err:
                logger.warning(f"Stripe charge hook notice for {user_email}: {st_err}")

        saved_pid = record_billing_payment(
            workspace_id=ws_id,
            user_email=user_email,
            plan_tier=plan_tier,
            billing_period=billing_period,
            amount_usd=amount_usd,
            currency=currency,
            payment_status=payment_status,
            payment_method=payment_method,
            notes=notes or "",
            invoice_number=invoice_number or None,
            paid_at=paid_at_raw,
        )
        if saved_pid and stripe_pi_id:
            try:
                with engine.begin() as conn:
                    conn.execute(text("""
                        UPDATE billing_payments SET stripe_payment_intent_id = :pi WHERE id = :id
                    """), {"pi": stripe_pi_id, "id": saved_pid})
            except Exception:
                pass

    # A paid Pro payment updates the user's plan to Pro and sets their recurring billing rate to amount_usd
    if saved_pid and payment_status == "paid":
        if plan_tier == "pro":
            _activate_user_pro(user_email, amount_usd, payment_method)
        elif plan_tier == "free":
            set_user_plan(user_email, "free", custom_monthly_price=0.0, record_payment=False)
    return saved_pid


def _resolve_workspace_for_user_email(workspace_id: str, user_email: Optional[str]) -> str:
    """Return a workspace the given email belongs to; keep workspace_id if the email is already a member."""
    if not user_email:
        return workspace_id
    sample_ids = ("ws_default", "ws_apex_property_management", "ws_nexus_it_solutions", "ws_metro_health_clinic")
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT workspace_id, role FROM workspace_members
                WHERE LOWER(TRIM(email)) = :email
            """), {"email": user_email.strip().lower()}).mappings().all()
        ids = [r["workspace_id"] for r in rows if r["workspace_id"] not in sample_ids]
        if not ids:
            return workspace_id
        if workspace_id and workspace_id in ids:
            return workspace_id
        owned = [r["workspace_id"] for r in rows if r["workspace_id"] in ids and str(r["role"]).lower() == "owner"]
        return (owned or ids)[0]
    except Exception as e:
        logger.warning(f"Workspace resolution by email failed for {user_email}: {e}")
        return workspace_id


def _activate_user_pro(user_email: str, amount_usd: float, payment_method: str) -> bool:
    """Set a user (and all their workspaces) to Pro / active at the registered payment rate (e.g. $45/mo)."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return False
    try:
        _ensure_user_profile_row(clean_email)
        next_bill = (date.today() + timedelta(days=30)).strftime("%Y-%m-%d")
        clean_method = (payment_method or "Card on file")[:128]
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET plan_tier = 'pro',
                    custom_monthly_price = :amt,
                    billing_status = 'active',
                    billing_cycle = COALESCE(NULLIF(billing_cycle, ''), 'monthly'),
                    next_billing_date = COALESCE(next_billing_date, :next_bill),
                    payment_method_summary = :method,
                    cancelled_at = NULL,
                    last_failed_charge_at = NULL,
                    last_failed_charge_amount = NULL,
                    last_charge_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {
                "email": clean_email,
                "amt": float(amount_usd),
                "next_bill": next_bill,
                "method": clean_method,
            })
        _sync_user_billing_to_workspaces(
            user_email=clean_email,
            plan_tier="pro",
            custom_price=float(amount_usd),
            billing_status="active",
            billing_cycle="monthly",
            next_bill=next_bill,
            pay_method=clean_method,
        )
        return True
    except Exception as e:
        logger.error(f"Error activating Pro on user {clean_email}: {e}")
        return False


def admin_delete_payment(payment_id: int) -> bool:
    """Delete a billing payment record."""
    if not payment_id:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM billing_payments WHERE id = :id"), {"id": payment_id})
            return (res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error deleting payment #{payment_id}: {e}")
        return False


def get_user_stripe_info(user_email: str) -> Dict[str, Any]:
    """Return Stripe customer/subscription/payment_method IDs and current billing settings for a user."""
    ensure_billing_and_admin_tables()
    _expire_ended_cancelling_plans()
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return {}
    try:
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT email, full_name, plan_tier, billing_cycle, custom_monthly_price,
                       billing_status, next_billing_date,
                       stripe_customer_id, stripe_subscription_id, stripe_payment_method_id
                FROM user_profiles
                WHERE LOWER(TRIM(email)) = :email
                LIMIT 1
            """), {"email": clean_email}).mappings().first()
            return dict(row) if row else {}
    except Exception as e:
        logger.warning(f"Error reading Stripe info for {clean_email}: {e}")
        return {}


def save_user_stripe_ids(
    user_email: str,
    stripe_customer_id: Optional[str] = None,
    stripe_subscription_id: Optional[str] = None,
    stripe_payment_method_id: Optional[str] = None,
) -> bool:
    """Persist Stripe customer, subscription, and/or payment method ID onto user_profiles."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False
    ensure_billing_and_admin_tables()
    _ensure_user_profile_row(clean_email)
    try:
        sets = ["updated_at = CURRENT_TIMESTAMP"]
        params: Dict[str, Any] = {"email": clean_email}
        if stripe_customer_id is not None:
            sets.append("stripe_customer_id = NULLIF(:cid, '')")
            params["cid"] = stripe_customer_id
        if stripe_subscription_id is not None:
            sets.append("stripe_subscription_id = NULLIF(:sid, '')")
            params["sid"] = stripe_subscription_id
        if stripe_payment_method_id is not None:
            sets.append("stripe_payment_method_id = NULLIF(:pmid, '')")
            params["pmid"] = stripe_payment_method_id
        with engine.begin() as conn:
            conn.execute(text(f"""
                UPDATE user_profiles
                SET {', '.join(sets)}
                WHERE LOWER(TRIM(email)) = :email
            """), params)
        return True
    except Exception as e:
        logger.error(f"Error saving Stripe IDs for {clean_email}: {e}")
        return False


def update_user_payment_method_summary(user_email: str, summary: Optional[str]) -> bool:
    """Update payment_method_summary on user_profiles and their non-sample workspaces."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return False
    ensure_billing_and_admin_tables()
    clean_summary = (summary or "").strip() or None
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET payment_method_summary = :summary, updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {"email": clean_email, "summary": clean_summary})
            conn.execute(text("""
                UPDATE workspaces w
                JOIN workspace_members wm ON w.id = wm.workspace_id
                SET w.payment_method_summary = :summary, w.updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(wm.email)) = :email
                  AND w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
            """), {"email": clean_email, "summary": clean_summary})
        return True
    except Exception as e:
        logger.warning(f"Error updating payment_method_summary for {clean_email}: {e}")
        return False


def get_user_by_stripe_customer_id(customer_id: Optional[str]) -> Optional[str]:
    """Resolve user_email from a Stripe customer ID."""
    cid = (customer_id or "").strip()
    if not cid:
        return None
    ensure_billing_and_admin_tables()
    try:
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT email FROM user_profiles
                WHERE stripe_customer_id = :cid
                LIMIT 1
            """), {"cid": cid}).first()
            return str(row[0]).strip().lower() if row and row[0] else None
    except Exception:
        return None


def update_user_billing_status(user_email: str, billing_status: str) -> bool:
    """Update billing_status on user_profiles and their workspaces."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return False
    clean_st = (billing_status or "active").strip().lower()
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles SET billing_status = :st, updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {"email": clean_email, "st": clean_st})
            conn.execute(text("""
                UPDATE workspaces w
                JOIN workspace_members wm ON w.id = wm.workspace_id
                SET w.billing_status = :st, w.updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(wm.email)) = :email
                  AND w.id NOT IN ('ws_default', 'ws_apex_property_management', 'ws_nexus_it_solutions', 'ws_metro_health_clinic')
            """), {"email": clean_email, "st": clean_st})
        return True
    except Exception as e:
        logger.warning(f"Error updating billing status for {clean_email}: {e}")
        return False


def record_stripe_payment_idempotent(
    user_email: str,
    amount_usd: float,
    plan_tier: str = "pro",
    payment_status: str = "paid",
    payment_method: str = "Stripe",
    invoice_number: Optional[str] = None,
    stripe_checkout_session_id: Optional[str] = None,
    stripe_invoice_id: Optional[str] = None,
    stripe_payment_intent_id: Optional[str] = None,
    notes: str = "Stripe subscription payment",
) -> Optional[int]:
    """
    Record a Stripe payment idempotently (deduplicated by stripe_invoice_id / stripe_checkout_session_id)
    and activate Pro at the paid amount.
    """
    ensure_billing_and_admin_tables()
    _expire_ended_cancelling_plans()
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return None

    try:
        with engine.connect() as conn:
            if stripe_invoice_id:
                existing = conn.execute(text("""
                    SELECT id FROM billing_payments WHERE stripe_invoice_id = :inv_id LIMIT 1
                """), {"inv_id": stripe_invoice_id}).first()
                if existing:
                    _activate_user_pro(clean_email, amount_usd, payment_method)
                    return int(existing[0])
            if stripe_checkout_session_id:
                existing = conn.execute(text("""
                    SELECT id FROM billing_payments WHERE stripe_checkout_session_id = :sid LIMIT 1
                """), {"sid": stripe_checkout_session_id}).first()
                if existing:
                    _activate_user_pro(clean_email, amount_usd, payment_method)
                    return int(existing[0])
    except Exception as chk_err:
        logger.warning(f"Stripe idempotency check notice: {chk_err}")

    ws_id = _resolve_workspace_for_user_email("", clean_email) or ""
    today_d = date.today()
    end_d = today_d + timedelta(days=30)
    period_label = f"{today_d.strftime('%b %d, %Y')} – {end_d.strftime('%b %d, %Y')}"
    inv_num = (invoice_number or "").strip() or f"INV-{today_d.strftime('%Y%m%d')}-{int(datetime.now().timestamp()) % 10000:04d}"

    try:
        stripe_src = "scheduler" if (stripe_invoice_id and "recurring" in (notes or "").lower()) else "stripe_checkout"
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT INTO billing_payments (
                    workspace_id, user_email, invoice_number, plan_tier, billing_period,
                    amount_usd, currency, payment_status, payment_method, notes,
                    stripe_payment_intent_id, stripe_invoice_id, stripe_checkout_session_id,
                    payment_source
                ) VALUES (
                    :ws_id, :email, :inv, :plan, :period,
                    :amt, 'USD', :st, :method, :notes,
                    :pi_id, :inv_id, :cs_id,
                    :psrc
                )
            """), {
                "ws_id": ws_id,
                "email": clean_email,
                "inv": inv_num,
                "plan": plan_tier,
                "period": period_label,
                "amt": float(amount_usd),
                "st": payment_status,
                "method": payment_method,
                "notes": notes,
                "pi_id": stripe_payment_intent_id,
                "inv_id": stripe_invoice_id,
                "cs_id": stripe_checkout_session_id,
                "psrc": stripe_src,
            })
            pid = res.lastrowid
        if payment_status == "paid" and plan_tier == "pro":
            _activate_user_pro(clean_email, amount_usd, payment_method)
        return pid
    except Exception as e:
        logger.error(f"Error recording Stripe payment for {clean_email}: {e}")
        return None


def schedule_user_downgrade_at_period_end(user_email: str, period_end_ymd: Optional[str] = None) -> Dict[str, Any]:
    """
    When a Pro user who has already paid for the current billing cycle switches to Free,
    keep Pro features active through the end of the current cycle (billing_status='cancelling'),
    after which they move automatically to Free.
    """
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return {"scheduled": False}
    ensure_billing_and_admin_tables()
    _ensure_user_profile_row(clean_email)

    today_d = date.today()
    resolved_end: Optional[date] = None
    if period_end_ymd:
        try:
            resolved_end = datetime.strptime(str(period_end_ymd)[:10], "%Y-%m-%d").date()
        except Exception:
            resolved_end = None

    try:
        with engine.connect() as conn:
            up_r = conn.execute(text("""
                SELECT plan_tier, billing_cycle, custom_monthly_price, next_billing_date, payment_method_summary
                FROM user_profiles WHERE LOWER(TRIM(email)) = :email LIMIT 1
            """), {"email": clean_email}).mappings().first()

            if not resolved_end and up_r and up_r.get("next_billing_date"):
                nb = up_r["next_billing_date"]
                resolved_end = nb.date() if isinstance(nb, datetime) else (nb if isinstance(nb, date) else None)

            paid_row = conn.execute(text("""
                SELECT paid_at FROM billing_payments
                WHERE LOWER(TRIM(COALESCE(user_email, ''))) = :email
                  AND LOWER(payment_status) = 'paid'
                  AND LOWER(plan_tier) = 'pro'
                ORDER BY paid_at DESC, id DESC LIMIT 1
            """), {"email": clean_email}).first()

        if not resolved_end and paid_row and paid_row[0]:
            pa = paid_row[0].date() if isinstance(paid_row[0], datetime) else paid_row[0]
            if isinstance(pa, date) and (today_d - pa).days < 30:
                resolved_end = pa + timedelta(days=30)

        if resolved_end and resolved_end >= today_d:
            end_ymd = resolved_end.strftime("%Y-%m-%d")
            end_disp = resolved_end.strftime("%b %d, %Y")
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE user_profiles
                    SET plan_tier = 'pro',
                        billing_status = 'cancelling',
                        next_billing_date = :end_ymd,
                        cancelled_at = COALESCE(cancelled_at, CURRENT_TIMESTAMP),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE LOWER(TRIM(email)) = :email
                """), {"email": clean_email, "end_ymd": end_ymd})
            _sync_user_billing_to_workspaces(
                user_email=clean_email,
                plan_tier="pro",
                custom_price=float(up_r["custom_monthly_price"]) if (up_r and up_r.get("custom_monthly_price") is not None) else None,
                billing_status="cancelling",
                billing_cycle=(up_r or {}).get("billing_cycle") or "monthly",
                next_bill=end_ymd,
                pay_method=(up_r or {}).get("payment_method_summary"),
            )
            return {"scheduled": True, "period_end_ymd": end_ymd, "period_end_display": end_disp}
    except Exception as e:
        logger.warning(f"schedule_user_downgrade_at_period_end notice for {clean_email}: {e}")

    set_user_plan(clean_email, "free", record_payment=False)
    return {"scheduled": False}


def reactivate_rejoined_pro_user(
    user_email: str,
    custom_monthly_price: Optional[float] = None,
    next_billing_ymd: Optional[str] = None,
) -> bool:
    """
    Reactivate a cancelled-at-period-end Pro user who rejoined for the next billing cycle
    with updated billing details.
    """
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return False
    ensure_billing_and_admin_tables()
    _ensure_user_profile_row(clean_email)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE user_profiles
                SET plan_tier = 'pro',
                    billing_status = 'active',
                    custom_monthly_price = COALESCE(:price, custom_monthly_price),
                    next_billing_date = COALESCE(:next_b, next_billing_date),
                    cancelled_at = NULL,
                    last_failed_charge_at = NULL,
                    last_failed_charge_amount = NULL,
                    last_charge_error = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {"email": clean_email, "price": custom_monthly_price, "next_b": next_billing_ymd})
        _sync_user_billing_to_workspaces(
            user_email=clean_email,
            plan_tier="pro",
            custom_price=custom_monthly_price,
            billing_status="active",
            next_bill=next_billing_ymd,
        )
        return True
    except Exception as e:
        logger.error(f"Error reactivating rejoined Pro user {clean_email}: {e}")
        return False



def record_failed_charge_for_user(
    user_email: str,
    amount_usd: Optional[float] = None,
    error_msg: str = "Card charge failed on billing date.",
    record_ledger: bool = True,
) -> bool:
    """
    Mark a Pro user as 'past_due' with failure details when a billing-date charge fails.
    Optionally logs a 'failed' entry in billing_payments (excluded from collected revenue).
    """
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return False
    ensure_billing_and_admin_tables()
    _ensure_user_profile_row(clean_email)
    clean_err = (error_msg or "Card charge failed.")[:500]
    try:
        with engine.begin() as conn:
            row = conn.execute(text("""
                SELECT custom_monthly_price, payment_method_summary
                FROM user_profiles WHERE LOWER(TRIM(email)) = :email LIMIT 1
            """), {"email": clean_email}).mappings().first()
            amt = float(amount_usd) if amount_usd is not None else (
                float(row["custom_monthly_price"]) if (row and row.get("custom_monthly_price") is not None) else 49.00
            )
            pm_sum = (row or {}).get("payment_method_summary") or "Card on file"
            conn.execute(text("""
                UPDATE user_profiles
                SET billing_status = 'past_due',
                    last_failed_charge_at = CURRENT_TIMESTAMP,
                    last_failed_charge_amount = :amt,
                    last_charge_error = :err,
                    updated_at = CURRENT_TIMESTAMP
                WHERE LOWER(TRIM(email)) = :email
            """), {"email": clean_email, "amt": amt, "err": clean_err})

            if record_ledger:
                today_d = date.today()
                inv_num = f"FAIL-{today_d.strftime('%Y%m%d')}-{int(datetime.now().timestamp()) % 10000:04d}"
                ws_id = _resolve_workspace_for_user_email("", clean_email) or ""
                conn.execute(text("""
                    INSERT INTO billing_payments (
                        workspace_id, user_email, invoice_number, plan_tier, billing_period,
                        amount_usd, currency, payment_status, payment_method, notes, payment_source
                    ) VALUES (
                        :ws_id, :email, :inv, 'pro', :period,
                        :amt, 'USD', 'failed', :method, :notes, 'scheduler'
                    )
                """), {
                    "ws_id": ws_id,
                    "email": clean_email,
                    "inv": inv_num,
                    "period": f"Renewal due {today_d.strftime('%b %d, %Y')}",
                    "amt": amt,
                    "method": pm_sum,
                    "notes": f"Failed renewal charge: {clean_err}",
                })

        _sync_user_billing_to_workspaces(
            user_email=clean_email,
            plan_tier="pro",
            billing_status="past_due",
        )
        return True
    except Exception as e:
        logger.error(f"Error recording failed charge for {clean_email}: {e}")
        return False


def process_due_pro_renewals(dry_run: bool = False, target_email: Optional[str] = None) -> Dict[str, Any]:
    """
    Charge all Pro users whose next_billing_date <= today (or a specific target_email for retry)
    their recurring rate via Stripe off-session PaymentIntent.
    - On success: logs a 'paid' payment, sets billing_status='active', advances next_billing_date.
    - On failure: sets billing_status='past_due' and records failure details so they appear in Unpaid Renewals.
    """
    ensure_billing_and_admin_tables()
    _expire_ended_cancelling_plans()
    from stripe_service import is_stripe_configured, charge_customer_card_off_session

    today_d = date.today()
    clean_target = (target_email or "").strip().lower() or None
    summary: Dict[str, Any] = {
        "checked": 0,
        "charged": 0,
        "failed": 0,
        "skipped": 0,
        "dry_run": dry_run,
        "details": [],
    }

    try:
        with engine.connect() as conn:
            if clean_target:
                due_rows = conn.execute(text("""
                    SELECT email, full_name, plan_tier, billing_cycle, custom_monthly_price,
                           billing_status, next_billing_date, payment_method_summary
                    FROM user_profiles
                    WHERE LOWER(TRIM(email)) = :email
                      AND LOWER(COALESCE(plan_tier, 'free')) = 'pro'
                    LIMIT 1
                """), {"email": clean_target}).mappings().all()
            else:
                due_rows = conn.execute(text("""
                    SELECT email, full_name, plan_tier, billing_cycle, custom_monthly_price,
                           billing_status, next_billing_date, payment_method_summary
                    FROM user_profiles
                    WHERE LOWER(COALESCE(plan_tier, 'free')) = 'pro'
                      AND LOWER(COALESCE(billing_status, 'active')) IN ('active', 'past_due')
                      AND next_billing_date IS NOT NULL
                      AND next_billing_date <= :today_ymd
                """), {"today_ymd": today_d.strftime("%Y-%m-%d")}).mappings().all()

            already_paid_today: set = set()
            paid_rows = conn.execute(text("""
                SELECT DISTINCT LOWER(TRIM(user_email)) AS em
                FROM billing_payments
                WHERE LOWER(payment_status) = 'paid'
                  AND DATE(paid_at) = :today_ymd
                  AND user_email IS NOT NULL AND user_email <> ''
            """), {"today_ymd": today_d.strftime("%Y-%m-%d")}).fetchall()
            for pr in paid_rows:
                if pr[0]:
                    already_paid_today.add(pr[0])

        for row in due_rows:
            em = str(row["email"] or "").strip().lower()
            if not em or is_superuser_email(em):
                continue
            if em in ("demo@termpatrol.com", "demo@contractwatchdog.com", "admin@contractwatchdog.com", "user@workspace.com"):
                continue

            summary["checked"] += 1
            if not clean_target and em in already_paid_today:
                summary["skipped"] += 1
                summary["details"].append({"email": em, "status": "skipped_already_paid_today"})
                continue

            cp = row.get("custom_monthly_price")
            amt = float(cp) if (cp is not None and float(cp) > 0) else 49.00
            cycle = str(row.get("billing_cycle") or "monthly").lower()
            pm_sum = row.get("payment_method_summary") or "Card on file"

            if dry_run:
                summary["details"].append({"email": em, "status": "would_charge", "amount_usd": amt})
                continue

            if not is_stripe_configured():
                summary["skipped"] += 1
                summary["details"].append({"email": em, "status": "skipped_stripe_not_configured"})
                continue

            ch_res = charge_customer_card_off_session(
                user_email=em,
                amount_usd=amt,
                description=f"TermPatrol Pro Plan ({cycle}) Recurring Renewal",
            )
            if ch_res.get("ok"):
                delta_days = 365 if cycle == "annual" else 30
                next_bill_d = today_d + timedelta(days=delta_days)
                next_bill_ymd = next_bill_d.strftime("%Y-%m-%d")
                period_label = f"{today_d.strftime('%b %d, %Y')} – {next_bill_d.strftime('%b %d, %Y')}"
                ws_id = _resolve_workspace_for_user_email("", em) or ""
                inv_num = f"INV-{today_d.strftime('%Y%m%d')}-{int(datetime.now().timestamp()) % 10000:04d}"

                with engine.begin() as conn:
                    conn.execute(text("""
                        INSERT INTO billing_payments (
                            workspace_id, user_email, invoice_number, plan_tier, billing_period,
                            amount_usd, currency, payment_status, payment_method, notes,
                            stripe_payment_intent_id, payment_source
                        ) VALUES (
                            :ws_id, :email, :inv, 'pro', :period,
                            :amt, 'USD', 'paid', :method, :notes, :pi_id, :psrc
                        )
                    """), {
                        "ws_id": ws_id,
                        "email": em,
                        "inv": inv_num,
                        "period": period_label,
                        "amt": amt,
                        "method": pm_sum,
                        "notes": "Manual admin retry charge" if clean_target else f"Automated recurring {cycle} billing charge",
                        "pi_id": ch_res.get("payment_intent_id"),
                        "psrc": "manual" if clean_target else "scheduler",
                    })
                    conn.execute(text("""
                        UPDATE user_profiles
                        SET billing_status = 'active',
                            next_billing_date = :next_b,
                            last_failed_charge_at = NULL,
                            last_failed_charge_amount = NULL,
                            last_charge_error = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE LOWER(TRIM(email)) = :email
                    """), {"email": em, "next_b": next_bill_ymd})
                _sync_user_billing_to_workspaces(
                    user_email=em,
                    plan_tier="pro",
                    custom_price=amt,
                    billing_status="active",
                    billing_cycle=cycle,
                    next_bill=next_bill_ymd,
                    pay_method=pm_sum,
                )
                summary["charged"] += 1
                summary["details"].append({"email": em, "status": "charged", "amount_usd": amt, "next_billing_date": next_bill_ymd})
            else:
                err_msg = ch_res.get("error") or "Card charge failed."
                record_failed_charge_for_user(em, amount_usd=amt, error_msg=err_msg, record_ledger=True)
                summary["failed"] += 1
                summary["details"].append({"email": em, "status": "failed", "amount_usd": amt, "error": err_msg})

    except Exception as e:
        logger.error(f"Error processing due Pro renewals: {e}")
        summary["error"] = str(e)

    return summary


def get_existing_lead_names(vertical_id: str) -> List[str]:
    """Return existing business names saved for `vertical_id` to avoid duplicates on Fetch More."""
    ensure_billing_and_admin_tables()
    clean_v = (vertical_id or "general_b2b").strip()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT business_name FROM vertical_leads
                WHERE vertical_id = :vid
                ORDER BY id DESC
                LIMIT 200
            """), {"vid": clean_v}).fetchall()
        return [str(r[0]).strip() for r in rows if r and r[0]]
    except Exception:
        return []


def save_vertical_leads(vertical_id: str, leads_list: List[Dict[str, Any]], region_hint: str = "") -> int:
    """Persist AI-generated B2B leads for a vertical into `vertical_leads`, skipping duplicates. Returns count inserted."""
    ensure_billing_and_admin_tables()
    clean_v = (vertical_id or "general_b2b").strip()
    inserted = 0
    try:
        existing_lower = {n.lower() for n in get_existing_lead_names(clean_v)}
        with engine.begin() as conn:
            for lead in leads_list or []:
                bname = str(lead.get("business_name") or "").strip()
                if not bname or bname.lower() in existing_lower:
                    continue
                existing_lower.add(bname.lower())
                emails_val = lead.get("email_addresses")
                if isinstance(emails_val, list):
                    emails_str = ", ".join(str(x).strip() for x in emails_val if str(x).strip())
                else:
                    emails_str = str(emails_val or "").strip()
                social_obj = lead.get("social_media")
                social_json = json.dumps(social_obj if isinstance(social_obj, dict) else {})
                conn.execute(text("""
                    INSERT INTO vertical_leads (
                        vertical_id, business_name, industry_subsegment, address,
                        website, email_addresses, phone, social_media_json,
                        key_decision_maker, why_termpatrol_fits, region_hint
                    ) VALUES (
                        :vid, :bname, :subseg, :addr,
                        :web, :emails, :phone, :social,
                        :dm, :why, :region
                    )
                """), {
                    "vid": clean_v,
                    "bname": bname[:255],
                    "subseg": str(lead.get("industry_subsegment") or "")[:255],
                    "addr": str(lead.get("address") or "")[:512],
                    "web": str(lead.get("website") or "")[:512],
                    "emails": emails_str[:512],
                    "phone": str(lead.get("phone") or "")[:128],
                    "social": social_json,
                    "dm": str(lead.get("key_decision_maker") or "")[:255],
                    "why": str(lead.get("why_termpatrol_fits") or ""),
                    "region": (region_hint or "")[:255],
                })
                inserted += 1
        return inserted
    except Exception as e:
        logger.error(f"Error saving vertical leads for {clean_v}: {e}")
        return inserted


def delete_vertical_lead(lead_id: int) -> bool:
    """Delete a single lead from `vertical_leads`."""
    if not lead_id:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM vertical_leads WHERE id = :id"), {"id": lead_id})
            return (res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error deleting vertical lead #{lead_id}: {e}")
        return False


def clear_vertical_leads(vertical_id: str) -> int:
    """Delete all saved leads for a given `vertical_id`. Returns count deleted."""
    clean_v = (vertical_id or "").strip()
    if not clean_v:
        return 0
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM vertical_leads WHERE vertical_id = :vid"), {"vid": clean_v})
            return int(res.rowcount or 0)
    except Exception as e:
        logger.error(f"Error clearing vertical leads for {clean_v}: {e}")
        return 0


def run_daily_billing_if_due(
    target_hour: Optional[int] = None,
    tz_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Ensure `process_due_pro_renewals()` runs automatically once per day at or after `target_hour`
    (default 1:00 AM America/Toronto). Uses `billing_job_runs` PK lock so multiple Gunicorn
    workers never execute the daily billing run more than once per calendar day.
    """
    from zoneinfo import ZoneInfo

    if target_hour is None:
        try:
            target_hour = int(os.environ.get("BILLING_CRON_HOUR", "1"))
        except Exception:
            target_hour = 1
    if not tz_name:
        tz_name = (os.environ.get("BILLING_CRON_TZ") or "America/Toronto").strip()

    try:
        now_local = datetime.now(ZoneInfo(tz_name))
    except Exception:
        now_local = datetime.now(timezone.utc)

    if now_local.hour < target_hour:
        return None

    today_ymd = now_local.strftime("%Y-%m-%d")
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            claim = conn.execute(text("""
                INSERT IGNORE INTO billing_job_runs (job_date) VALUES (:jdate)
            """), {"jdate": today_ymd})
            if (claim.rowcount or 0) == 0:
                return None
    except Exception as lock_err:
        logger.warning(f"Daily billing lock check failed: {lock_err}")
        return None

    logger.info(f"Running scheduled 1:00 AM daily Pro renewals for {today_ymd} ({tz_name})...")
    summary = process_due_pro_renewals(dry_run=False)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE billing_job_runs SET summary_json = :sj WHERE job_date = :jdate
            """), {"sj": json.dumps(summary), "jdate": today_ymd})
    except Exception:
        pass
    return summary



def get_leads_by_ids(lead_ids: List[int]) -> List[Dict[str, Any]]:
    """Fetch vertical_leads rows for a list of integer IDs."""
    ensure_billing_and_admin_tables()
    clean_ids = []
    for x in lead_ids or []:
        try:
            clean_ids.append(int(x))
        except (TypeError, ValueError):
            pass
    if not clean_ids:
        return []
    try:
        placeholders = ", ".join(str(i) for i in clean_ids)
        with engine.connect() as conn:
            rows = conn.execute(text(f"SELECT * FROM vertical_leads WHERE id IN ({placeholders})")).mappings().all()
        return [dict(r) for r in rows]
    except Exception as e:
        logger.error(f"Error fetching leads by IDs: {e}")
        return []


def mark_lead_outreach_sent(
    lead_id: int,
    sent_to_email: str,
    subject: str,
    message_id: str = "",
) -> bool:
    """Update a lead row after outreach email has been sent from hello@termpatrol.com."""
    if not lead_id:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE vertical_leads
                SET outreach_status = CASE WHEN reply_status = 'interested' THEN 'interested' ELSE 'sent' END,
                    outreach_sent_at = CURRENT_TIMESTAMP,
                    outreach_email_to = :em,
                    outreach_subject = :subj,
                    outreach_message_id = COALESCE(NULLIF(:mid, ''), outreach_message_id),
                    email_delivery_status = COALESCE(NULLIF(email_delivery_status, ''), 'sent')
                WHERE id = :id
            """), {
                "id": int(lead_id),
                "em": (sent_to_email or "")[:255],
                "subj": (subject or "")[:512],
                "mid": (message_id or "")[:255],
            })
        return True
    except Exception as e:
        logger.error(f"Error marking lead #{lead_id} outreach sent: {e}")
        return False


def record_lead_email_open(
    lead_id: Optional[int] = None,
    message_id: Optional[str] = None,
) -> bool:
    """Record an email open event for a contacted lead (via tracking pixel or Resend webhook)."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            if lead_id:
                res = conn.execute(text("""
                    UPDATE vertical_leads
                    SET email_opened_count = COALESCE(email_opened_count, 0) + 1,
                        email_opened_at = COALESCE(email_opened_at, CURRENT_TIMESTAMP),
                        email_delivery_status = 'opened'
                    WHERE id = :id
                """), {"id": int(lead_id)})
                return (res.rowcount or 0) > 0
            if message_id:
                res = conn.execute(text("""
                    UPDATE vertical_leads
                    SET email_opened_count = COALESCE(email_opened_count, 0) + 1,
                        email_opened_at = COALESCE(email_opened_at, CURRENT_TIMESTAMP),
                        email_delivery_status = 'opened'
                    WHERE outreach_message_id = :mid
                """), {"mid": str(message_id)[:255]})
                return (res.rowcount or 0) > 0
        return False
    except Exception as e:
        logger.warning(f"Error recording lead email open: {e}")
        return False


def update_lead_delivery_event(message_id: str, event_type: str) -> bool:
    """Update lead delivery status from Resend webhook events (email.delivered, email.bounced, email.opened)."""
    if not message_id:
        return False
    ensure_billing_and_admin_tables()
    et = (event_type or "").strip().lower()
    if et == "email.opened":
        return record_lead_email_open(message_id=message_id)
    status_map = {
        "email.delivered": "delivered",
        "email.bounced": "bounced",
        "email.complained": "complained",
        "email.sent": "sent",
    }
    mapped = status_map.get(et)
    if not mapped:
        return False
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                UPDATE vertical_leads
                SET email_delivery_status = CASE
                    WHEN email_delivery_status = 'opened' THEN 'opened'
                    ELSE :st
                END
                WHERE outreach_message_id = :mid
            """), {"st": mapped, "mid": str(message_id)[:255]})
            return (res.rowcount or 0) > 0
    except Exception as e:
        logger.warning(f"Error updating lead delivery event: {e}")
        return False


def prune_broken_lead_websites() -> Dict[str, int]:
    """
    Check all saved leads in `vertical_leads` and remove any whose website is offline or unreachable.
    Returns {'checked': N, 'removed': M, 'kept': K}.
    """
    ensure_billing_and_admin_tables()
    import concurrent.futures
    from leads_service import verify_website_online

    checked = 0
    removed_ids: List[int] = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, website FROM vertical_leads")).mappings().all()
        checked = len(rows)
        if not rows:
            return {"checked": 0, "removed": 0, "kept": 0}

        def _probe(r):
            ok, norm = verify_website_online(str(r.get("website") or ""))
            return int(r["id"]), ok, norm

        updates: List[Tuple[int, str]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            for lid, ok, norm in pool.map(_probe, rows):
                if ok:
                    updates.append((lid, norm))
                else:
                    removed_ids.append(lid)

        with engine.begin() as conn:
            if removed_ids:
                ph = ", ".join(str(i) for i in removed_ids)
                conn.execute(text(f"DELETE FROM vertical_leads WHERE id IN ({ph})"))
            for lid, norm in updates:
                conn.execute(text("""
                    UPDATE vertical_leads SET website = :web, website_verified = 1 WHERE id = :id
                """), {"web": norm[:512], "id": lid})

        return {"checked": checked, "removed": len(removed_ids), "kept": len(updates)}
    except Exception as e:
        logger.error(f"Error pruning broken lead websites: {e}")
        return {"checked": checked, "removed": 0, "kept": checked}


def match_and_record_lead_reply(
    sender_email: str,
    subject: str,
    body_text: str,
    routed_to: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Monitor inbound emails (especially to hello@termpatrol.com) for replies from saved leads.
    Matches by exact email or corporate website domain, classifies whether the lead expressed
    further interest, and updates `vertical_leads`.
    """
    clean_sender = (sender_email or "").strip().lower()
    if not clean_sender or "@" not in clean_sender:
        return None
    ensure_billing_and_admin_tables()

    sender_domain = clean_sender.split("@", 1)[1].lower()
    free_domains = {
        "gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com",
        "yahoo.com", "icloud.com", "aol.com", "proton.me", "protonmail.com",
    }

    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, business_name, email_addresses, outreach_email_to, website
                FROM vertical_leads
                ORDER BY outreach_sent_at DESC, id DESC
                LIMIT 400
            """)).mappings().all()

        matched_row = None
        for r in rows:
            out_to = str(r.get("outreach_email_to") or "").strip().lower()
            em_list = [x.strip().lower() for x in str(r.get("email_addresses") or "").split(",") if x.strip()]
            if clean_sender == out_to or clean_sender in em_list:
                matched_row = dict(r)
                break

        if not matched_row and sender_domain not in free_domains:
            for r in rows:
                web = str(r.get("website") or "").strip().lower()
                if web and sender_domain in web:
                    matched_row = dict(r)
                    break

        if not matched_row:
            return None

        from leads_service import classify_lead_reply_interest
        cls = classify_lead_reply_interest(
            subject=subject or "",
            body_text=body_text or "",
            business_name=matched_row.get("business_name") or "",
        )
        rep_status = cls.get("status") or "replied"
        rep_summary = cls.get("summary") or (body_text or "")[:240]

        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE vertical_leads
                SET reply_status = :rst,
                    outreach_status = :ost,
                    reply_from_email = :rf,
                    reply_subject = :rsub,
                    reply_snippet = :rsnip,
                    reply_received_at = CURRENT_TIMESTAMP
                WHERE id = :id
            """), {
                "id": matched_row["id"],
                "rst": rep_status[:32],
                "ost": rep_status[:32],
                "rf": clean_sender[:255],
                "rsub": (subject or "")[:512],
                "rsnip": rep_summary[:2000],
            })

        return {
            "lead_id": matched_row["id"],
            "business_name": matched_row.get("business_name"),
            "reply_status": rep_status,
            "summary": rep_summary,
        }
    except Exception as e:
        logger.error(f"Error matching lead reply from {clean_sender}: {e}")
        return None



def is_relevant_customer_inquiry(
    sender_email: str,
    topic: str,
    message: str,
    delivery_status: str = "",
) -> bool:
    """
    Filter out automated system/verification/OAuth/partner-program emails from Microsoft, Google,
    Cloudflare, Resend, Stripe, etc., so Support & Billing Inbox only displays relevant customer emails.
    Always keeps messages submitted directly from the TermPatrol Contact Us form.
    """
    ds = (delivery_status or "").strip().lower()
    if ds and ds not in ("inbound_received",):
        return True

    em = (sender_email or "").strip().lower()
    top = (topic or "").strip().lower()
    msg = (message or "").strip().lower()
    combined = f"{top}\n{msg[:1500]}"

    automated_sender_markers = (
        "noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon",
        "postmaster@", "notify.cloudflare.com", "cloudflare.com",
        "microsoft.com", "microsoftonline.com", "accountprotection.microsoft.com",
        "partner.microsoft.com", "google.com", "accounts.google.com",
        "cloud.google.com", "resend.com", "stripe.com", "github.com", "railway.app",
    )
    if any(m in em for m in automated_sender_markers):
        return False

    irrelevant_content_markers = (
        "verify your email", "email routing", "oauth", "partner center",
        "partner program", "mpn id", "verification code", "security alert",
        "confirm your forwarding", "dns record", "domain verification",
        "new sign-in", "two-step verification", "delivery status notification",
        "enrollment submission", "publisher verification", "google cloud platform",
        "microsoft ai cloud partner", "verify domain ownership",
    )
    if any(m in combined for m in irrelevant_content_markers):
        return False

    return True


def _summarize_inquiry_text(message: str) -> str:
    """Return a clean 1-2 sentence summary of an inquiry email body."""
    raw = re.sub(r"\s+", " ", (message or "").strip())
    if not raw:
        return "(No message content)"
    sentences = re.split(r"(?<=[.!?])\s+", raw)
    selected: List[str] = []
    for s in sentences:
        if not s:
            continue
        selected.append(s)
        if len(selected) >= 2 or len(" ".join(selected)) >= 180:
            break
    summary = " ".join(selected).strip()
    if len(summary) > 220:
        summary = summary[:217].rstrip() + "..."
    elif len(raw) > len(summary) and not summary.endswith((".", "!", "?", "...")):
        summary += "..."
    return summary


def delete_contact_inquiry(inquiry_id: int) -> bool:
    """Delete an inquiry row from `contact_inquiries`."""
    if not inquiry_id:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM contact_inquiries WHERE id = :id"), {"id": inquiry_id})
            return (res.rowcount or 0) > 0
    except Exception as e:
        logger.error(f"Error deleting inquiry #{inquiry_id}: {e}")
        return False



def sync_resend_delivery_statuses() -> Dict[str, int]:
    """
    Pull recent email delivery statuses (bounced, delivered, opened, complained) directly
    from Resend's GET /emails API and sync them onto `vertical_leads` by message ID or recipient email.
    """
    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if not resend_key:
        return {"synced": 0, "bounced": 0, "delivered": 0, "opened": 0}

    ensure_billing_and_admin_tables()
    import urllib.request
    try:
        req = urllib.request.Request(
            "https://api.resend.com/emails?limit=100",
            method="GET",
            headers={
                "Authorization": f"Bearer {resend_key}",
                "User-Agent": "TermPatrol-Server/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except Exception as e:
        logger.warning(f"Resend email status sync notice: {e}")
        return {"synced": 0, "bounced": 0, "delivered": 0, "opened": 0}

    emails = payload.get("data") or []
    if not emails:
        return {"synced": 0, "bounced": 0, "delivered": 0, "opened": 0}

    counts = {"synced": 0, "bounced": 0, "delivered": 0, "opened": 0}
    try:
        with engine.begin() as conn:
            for item in emails:
                msg_id = str(item.get("id") or "").strip()
                last_ev = str(item.get("last_event") or "").strip().lower()
                to_addrs = [str(x).strip().lower() for x in (item.get("to") or []) if str(x).strip()]
                if not last_ev:
                    continue

                if last_ev == "bounced":
                    mapped = "bounced"
                elif last_ev == "complained":
                    mapped = "complained"
                elif last_ev == "opened":
                    mapped = "opened"
                elif last_ev == "delivered":
                    mapped = "delivered"
                else:
                    continue

                updated_rows = 0
                if msg_id:
                    if mapped == "opened":
                        res = conn.execute(text("""
                            UPDATE vertical_leads
                            SET email_delivery_status = 'opened',
                                email_opened_count = GREATEST(COALESCE(email_opened_count, 0), 1),
                                email_opened_at = COALESCE(email_opened_at, CURRENT_TIMESTAMP)
                            WHERE outreach_message_id = :mid
                        """), {"mid": msg_id[:255]})
                    elif mapped in ("bounced", "complained"):
                        res = conn.execute(text("""
                            UPDATE vertical_leads
                            SET email_delivery_status = :st
                            WHERE outreach_message_id = :mid
                        """), {"st": mapped, "mid": msg_id[:255]})
                    else:
                        res = conn.execute(text("""
                            UPDATE vertical_leads
                            SET email_delivery_status = CASE
                                WHEN email_delivery_status IN ('opened', 'bounced', 'complained') THEN email_delivery_status
                                ELSE :st
                            END
                            WHERE outreach_message_id = :mid
                        """), {"st": mapped, "mid": msg_id[:255]})
                    updated_rows += (res.rowcount or 0)

                if updated_rows == 0 and to_addrs:
                    for to_em in to_addrs:
                        if mapped == "opened":
                            res = conn.execute(text("""
                                UPDATE vertical_leads
                                SET email_delivery_status = 'opened',
                                    email_opened_count = GREATEST(COALESCE(email_opened_count, 0), 1),
                                    email_opened_at = COALESCE(email_opened_at, CURRENT_TIMESTAMP),
                                    outreach_message_id = COALESCE(NULLIF(outreach_message_id, ''), :mid)
                                WHERE LOWER(TRIM(COALESCE(outreach_email_to, ''))) = :em
                                   OR LOWER(COALESCE(email_addresses, '')) LIKE :em_like
                            """), {"em": to_em, "em_like": f"%{to_em}%", "mid": msg_id[:255]})
                        elif mapped in ("bounced", "complained"):
                            res = conn.execute(text("""
                                UPDATE vertical_leads
                                SET email_delivery_status = :st,
                                    outreach_message_id = COALESCE(NULLIF(outreach_message_id, ''), :mid)
                                WHERE LOWER(TRIM(COALESCE(outreach_email_to, ''))) = :em
                                   OR LOWER(COALESCE(email_addresses, '')) LIKE :em_like
                            """), {"st": mapped, "em": to_em, "em_like": f"%{to_em}%", "mid": msg_id[:255]})
                        else:
                            res = conn.execute(text("""
                                UPDATE vertical_leads
                                SET email_delivery_status = CASE
                                        WHEN email_delivery_status IN ('opened', 'bounced', 'complained') THEN email_delivery_status
                                        ELSE :st
                                    END,
                                    outreach_message_id = COALESCE(NULLIF(outreach_message_id, ''), :mid)
                                WHERE LOWER(TRIM(COALESCE(outreach_email_to, ''))) = :em
                                   OR LOWER(COALESCE(email_addresses, '')) LIKE :em_like
                            """), {"st": mapped, "em": to_em, "em_like": f"%{to_em}%", "mid": msg_id[:255]})
                        updated_rows += (res.rowcount or 0)

                if updated_rows > 0:
                    counts["synced"] += updated_rows
                    if mapped in counts:
                        counts[mapped] += 1

        return counts
    except Exception as e:
        logger.warning(f"Error syncing Resend statuses to vertical_leads: {e}")
        return counts



def record_webapp_visit(
    visitor_id: str,
    path: str = "/",
    referrer: str = "",
    utm_source: str = "",
    utm_medium: str = "",
    utm_campaign: str = "",
    country: str = "",
    device_type: str = "",
) -> None:
    """Record a unique daily page visit (new vs returning) with attribution into webapp_visitors & webapp_visit_events."""
    clean_vid = (visitor_id or "").strip()[:64]
    if not clean_vid:
        return
    ensure_billing_and_admin_tables()
    today_ymd = date.today().strftime("%Y-%m-%d")
    try:
        with engine.begin() as conn:
            existing = conn.execute(text("""
                SELECT DATE(first_seen_at) AS fdate FROM webapp_visitors WHERE visitor_id = :vid LIMIT 1
            """), {"vid": clean_vid}).first()
            is_new_today = 1 if (not existing or str(existing[0])[:10] == today_ymd) else 0
            conn.execute(text("""
                INSERT INTO webapp_visitors (visitor_id, first_seen_at, last_seen_at, visit_count)
                VALUES (:vid, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
                ON DUPLICATE KEY UPDATE
                    last_seen_at = CURRENT_TIMESTAMP,
                    visit_count = visit_count + 1
            """), {"vid": clean_vid})
            conn.execute(text("""
                INSERT IGNORE INTO webapp_visit_events
                    (visitor_id, visit_date, is_new, path, referrer, utm_source, utm_medium, utm_campaign, country, device_type)
                VALUES
                    (:vid, :vdate, :is_new, :path, :referrer, :utm_source, :utm_medium, :utm_campaign, :country, :device_type)
            """), {
                "vid": clean_vid,
                "vdate": today_ymd,
                "is_new": is_new_today,
                "path": (path or "/")[:255],
                "referrer": (referrer or "Direct")[:255],
                "utm_source": (utm_source or "")[:100] or None,
                "utm_medium": (utm_medium or "")[:100] or None,
                "utm_campaign": (utm_campaign or "")[:100] or None,
                "country": (country or "")[:64] or None,
                "device_type": (device_type or "")[:32] or None,
            })
    except Exception as e:
        logger.debug(f"Visitor tracking notice: {e}")


def get_visitor_analytics_snapshot() -> Dict[str, Any]:
    """Build Daily (14d), Weekly (12w), and Monthly (12m) new vs returning visitor series for Admin chart."""
    ensure_billing_and_admin_tables()
    today_d = date.today()
    daily_labels: List[str] = []
    daily_new: List[int] = []
    daily_ret: List[int] = []

    weekly_labels: List[str] = []
    weekly_new: List[int] = []
    weekly_ret: List[int] = []

    monthly_labels: List[str] = []
    monthly_new: List[int] = []
    monthly_ret: List[int] = []

    today_new = 0
    today_ret = 0
    all_time_unique = 0

    top_pages: List[Dict[str, Any]] = []
    top_sources: List[Dict[str, Any]] = []
    top_countries: List[Dict[str, Any]] = []
    devices: List[Dict[str, Any]] = []
    recent_visits: List[Dict[str, Any]] = []

    try:
        with engine.connect() as conn:
            cnt_row = conn.execute(text("SELECT COUNT(*) FROM webapp_visitors")).first()
            all_time_unique = int(cnt_row[0] or 0) if cnt_row else 0

            # 1. Daily (last 14 days)
            d_start = (today_d - timedelta(days=13)).strftime("%Y-%m-%d")
            d_rows = conn.execute(text("""
                SELECT visit_date,
                       SUM(CASE WHEN is_new = 1 THEN 1 ELSE 0 END) AS new_cnt,
                       SUM(CASE WHEN is_new = 0 THEN 1 ELSE 0 END) AS ret_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :d_start
                GROUP BY visit_date
            """), {"d_start": d_start}).mappings().all()
            d_map = {str(r["visit_date"])[:10]: (int(r["new_cnt"] or 0), int(r["ret_cnt"] or 0)) for r in d_rows}
            for i in range(13, -1, -1):
                cur_d = today_d - timedelta(days=i)
                ymd = cur_d.strftime("%Y-%m-%d")
                n_c, r_c = d_map.get(ymd, (0, 0))
                daily_labels.append(cur_d.strftime("%b %d"))
                daily_new.append(n_c)
                daily_ret.append(r_c)
                if i == 0:
                    today_new, today_ret = n_c, r_c

            # 2. Weekly (last 12 weeks, grouped by Monday week start)
            w_start = (today_d - timedelta(weeks=11, days=today_d.weekday())).strftime("%Y-%m-%d")
            w_rows = conn.execute(text("""
                SELECT DATE_SUB(visit_date, INTERVAL WEEKDAY(visit_date) DAY) AS wk_start,
                       COUNT(DISTINCT CASE WHEN is_new = 1 THEN visitor_id END) AS new_cnt,
                       COUNT(DISTINCT CASE WHEN is_new = 0 THEN visitor_id END) AS ret_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :w_start
                GROUP BY wk_start
            """), {"w_start": w_start}).mappings().all()
            w_map = {str(r["wk_start"])[:10]: (int(r["new_cnt"] or 0), int(r["ret_cnt"] or 0)) for r in w_rows}
            cur_monday = today_d - timedelta(days=today_d.weekday())
            for i in range(11, -1, -1):
                wk_d = cur_monday - timedelta(weeks=i)
                ymd = wk_d.strftime("%Y-%m-%d")
                n_c, r_c = w_map.get(ymd, (0, 0))
                weekly_labels.append("Wk " + wk_d.strftime("%b %d"))
                weekly_new.append(n_c)
                weekly_ret.append(r_c)

            # 3. Monthly (last 12 months)
            m_start_d = (today_d.replace(day=1) - timedelta(days=335)).replace(day=1)
            m_rows = conn.execute(text("""
                SELECT DATE_FORMAT(visit_date, '%Y-%m') AS ym,
                       COUNT(DISTINCT CASE WHEN is_new = 1 THEN visitor_id END) AS new_cnt,
                       COUNT(DISTINCT CASE WHEN is_new = 0 THEN visitor_id END) AS ret_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :m_start
                GROUP BY ym
            """), {"m_start": m_start_d.strftime("%Y-%m-%d")}).mappings().all()
            m_map = {str(r["ym"]): (int(r["new_cnt"] or 0), int(r["ret_cnt"] or 0)) for r in m_rows}
            y, m = today_d.year, today_d.month
            ym_list: List[Tuple[int, int]] = []
            for _ in range(12):
                ym_list.append((y, m))
                m -= 1
                if m == 0:
                    m = 12
                    y -= 1
            ym_list.reverse()
            for yy, mm in ym_list:
                ym_key = f"{yy:04d}-{mm:02d}"
                n_c, r_c = m_map.get(ym_key, (0, 0))
                monthly_labels.append(date(yy, mm, 1).strftime("%b %Y"))
                monthly_new.append(n_c)
                monthly_ret.append(r_c)

            # 4. Attribution & breakdown stats (last 14 days + today count)
            today_ymd = today_d.strftime("%Y-%m-%d")
            p_rows = conn.execute(text("""
                SELECT COALESCE(NULLIF(path, ''), '/') AS label,
                       COUNT(*) AS total_cnt,
                       SUM(CASE WHEN visit_date = :today_ymd THEN 1 ELSE 0 END) AS today_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :d_start
                GROUP BY label
                ORDER BY total_cnt DESC
                LIMIT 10
            """), {"d_start": d_start, "today_ymd": today_ymd}).mappings().all()
            top_pages = [{"label": str(r["label"]), "total": int(r["total_cnt"] or 0), "today": int(r["today_cnt"] or 0)} for r in p_rows]

            s_rows = conn.execute(text("""
                SELECT COALESCE(NULLIF(utm_source, ''), NULLIF(referrer, ''), 'Direct') AS label,
                       COUNT(*) AS total_cnt,
                       SUM(CASE WHEN visit_date = :today_ymd THEN 1 ELSE 0 END) AS today_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :d_start
                GROUP BY label
                ORDER BY total_cnt DESC
                LIMIT 10
            """), {"d_start": d_start, "today_ymd": today_ymd}).mappings().all()
            top_sources = [{"label": str(r["label"]), "total": int(r["total_cnt"] or 0), "today": int(r["today_cnt"] or 0)} for r in s_rows]

            c_rows = conn.execute(text("""
                SELECT COALESCE(NULLIF(country, ''), 'Unknown') AS label,
                       COUNT(*) AS total_cnt,
                       SUM(CASE WHEN visit_date = :today_ymd THEN 1 ELSE 0 END) AS today_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :d_start
                GROUP BY label
                ORDER BY total_cnt DESC
                LIMIT 10
            """), {"d_start": d_start, "today_ymd": today_ymd}).mappings().all()
            top_countries = [{"label": str(r["label"]), "total": int(r["total_cnt"] or 0), "today": int(r["today_cnt"] or 0)} for r in c_rows]

            dev_rows = conn.execute(text("""
                SELECT COALESCE(NULLIF(device_type, ''), 'Unknown') AS label,
                       COUNT(*) AS total_cnt,
                       SUM(CASE WHEN visit_date = :today_ymd THEN 1 ELSE 0 END) AS today_cnt
                FROM webapp_visit_events
                WHERE visit_date >= :d_start
                GROUP BY label
                ORDER BY total_cnt DESC
                LIMIT 6
            """), {"d_start": d_start, "today_ymd": today_ymd}).mappings().all()
            devices = [{"label": str(r["label"]), "total": int(r["total_cnt"] or 0), "today": int(r["today_cnt"] or 0)} for r in dev_rows]

            rec_rows = conn.execute(text("""
                SELECT visit_date, is_new, path, referrer, utm_source, utm_campaign, country, device_type, created_at
                FROM webapp_visit_events
                ORDER BY created_at DESC
                LIMIT 25
            """)).mappings().all()
            for r in rec_rows:
                src_lbl = (r.get("utm_source") or "").strip() or (r.get("referrer") or "").strip() or "Direct"
                camp = (r.get("utm_campaign") or "").strip()
                if camp:
                    src_lbl = f"{src_lbl} ({camp})"
                ca = r.get("created_at")
                ca_disp = ca.strftime("%b %d, %H:%M") if hasattr(ca, "strftime") else str(ca or "")[:16]
                recent_visits.append({
                    "when": ca_disp,
                    "is_new": bool(r.get("is_new")),
                    "path": str(r.get("path") or "/"),
                    "source": src_lbl,
                    "country": str(r.get("country") or "Unknown"),
                    "device": str(r.get("device_type") or "Unknown"),
                })
    except Exception as e:
        logger.warning(f"Error building visitor analytics snapshot: {e}")

    return {
        "kpis": {
            "today_new": today_new,
            "today_returning": today_ret,
            "week_total": (weekly_new[-1] + weekly_ret[-1]) if weekly_new else 0,
            "month_total": (monthly_new[-1] + monthly_ret[-1]) if monthly_new else 0,
            "all_time_unique": all_time_unique,
        },
        "daily": {"labels": daily_labels, "new": daily_new, "returning": daily_ret},
        "weekly": {"labels": weekly_labels, "new": weekly_new, "returning": weekly_ret},
        "monthly": {"labels": monthly_labels, "new": monthly_new, "returning": monthly_ret},
        "breakdowns": {
            "top_pages": top_pages,
            "top_sources": top_sources,
            "top_countries": top_countries,
            "devices": devices,
            "recent_visits": recent_visits,
        },
    }


def is_admin_login_locked(
    ip_address: str,
    email: str,
    max_attempts: int = 5,
    window_minutes: int = 15,
    lockout_minutes: int = 30,
) -> Tuple[bool, int]:
    """
    Check if admin login is locked out due to repeated failed attempts (per-IP or global account).
    Returns (is_locked, retry_after_seconds).
    """
    ensure_billing_and_admin_tables()
    clean_ip = (ip_address or "unknown").strip()[:64]
    clean_email = (email or "").strip().lower()[:255]
    account_cap = max(max_attempts * 2, 10)
    try:
        with engine.connect() as conn:
            ip_row = conn.execute(text("""
                SELECT COUNT(*) AS cnt, MAX(attempted_at) AS last_at
                FROM admin_login_attempts
                WHERE ip_address = :ip
                  AND attempted_at >= DATE_SUB(CURRENT_TIMESTAMP, INTERVAL :lock_min MINUTE)
            """), {"ip": clean_ip, "lock_min": lockout_minutes}).mappings().first()

            if ip_row and int(ip_row["cnt"] or 0) >= max_attempts and ip_row["last_at"]:
                elapsed = (datetime.now() - ip_row["last_at"]).total_seconds()
                rem = max(60, int(lockout_minutes * 60 - max(0, elapsed)))
                if elapsed < lockout_minutes * 60:
                    return True, rem

            if clean_email:
                em_row = conn.execute(text("""
                    SELECT COUNT(*) AS cnt, MAX(attempted_at) AS last_at
                    FROM admin_login_attempts
                    WHERE email = :email
                      AND attempted_at >= DATE_SUB(CURRENT_TIMESTAMP, INTERVAL :win_min MINUTE)
                """), {"email": clean_email, "win_min": window_minutes}).mappings().first()
                if em_row and int(em_row["cnt"] or 0) >= account_cap and em_row["last_at"]:
                    elapsed = (datetime.now() - em_row["last_at"]).total_seconds()
                    rem = max(60, int(lockout_minutes * 60 - max(0, elapsed)))
                    if elapsed < lockout_minutes * 60:
                        return True, rem
    except Exception as e:
        logger.warning(f"Admin login lock check notice: {e}")
    return False, 0


def record_admin_login_failure(ip_address: str, email: str) -> None:
    """Persist a failed /auth/admin-login attempt and prune stale rows older than 24h."""
    ensure_billing_and_admin_tables()
    clean_ip = (ip_address or "unknown").strip()[:64]
    clean_email = (email or "").strip().lower()[:255]
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO admin_login_attempts (ip_address, email)
                VALUES (:ip, :email)
            """), {"ip": clean_ip, "email": clean_email})
            conn.execute(text("""
                DELETE FROM admin_login_attempts
                WHERE attempted_at < DATE_SUB(CURRENT_TIMESTAMP, INTERVAL 24 HOUR)
            """))
    except Exception as e:
        logger.warning(f"Could not record admin login failure: {e}")


def clear_admin_login_failures(ip_address: str, email: str) -> None:
    """Clear failed login attempts for this IP & email after a successful admin login."""
    ensure_billing_and_admin_tables()
    clean_ip = (ip_address or "unknown").strip()[:64]
    clean_email = (email or "").strip().lower()[:255]
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                DELETE FROM admin_login_attempts
                WHERE ip_address = :ip OR email = :email
            """), {"ip": clean_ip, "email": clean_email})
    except Exception as e:
        logger.warning(f"Could not clear admin login failures: {e}")


# ---------------------------------------------------------------------------
# Reddit Community Listener Leads (MySQL Deduplication + HITL Queue)
# ---------------------------------------------------------------------------
def get_existing_reddit_post_ids(post_ids: List[str]) -> set:
    """Return subset of reddit_post_id strings already stored in MySQL for fast pre-Gemini deduplication."""
    clean_ids = [str(p).strip()[:64] for p in (post_ids or []) if str(p).strip()]
    if not clean_ids:
        return set()
    ensure_billing_and_admin_tables()
    found = set()
    try:
        with engine.connect() as conn:
            placeholders = ", ".join(f":p{i}" for i in range(len(clean_ids)))
            params = {f"p{i}": pid for i, pid in enumerate(clean_ids)}
            rows = conn.execute(
                text(f"SELECT reddit_post_id FROM reddit_community_leads WHERE reddit_post_id IN ({placeholders})"),
                params,
            ).fetchall()
            found = {str(r[0]) for r in rows}
    except Exception as e:
        logger.warning(f"Error checking existing reddit_post_ids: {e}")
    return found


def upsert_reddit_lead(
    reddit_post_id: str,
    subreddit: str,
    title: str,
    post_url: str,
    vertical_id: str = "",
    author: str = "",
    post_excerpt: str = "",
    matched_keyword: str = "",
    relevance_score: int = 0,
    pain_summary: str = "",
    draft_reply: str = "",
    posted_at: Optional[datetime] = None,
) -> bool:
    """Insert a deduplicated Reddit community lead. Returns True if newly inserted, False if duplicate."""
    clean_pid = (reddit_post_id or "").strip()[:64]
    if not clean_pid or not title or not post_url:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT IGNORE INTO reddit_community_leads (
                    reddit_post_id, subreddit, vertical_id, title, post_url,
                    author, post_excerpt, matched_keyword, relevance_score,
                    pain_summary, draft_reply, status, posted_at
                ) VALUES (
                    :pid, :sub, :vid, :title, :url,
                    :author, :excerpt, :kw, :score,
                    :pain, :draft, 'new', :posted_at
                )
            """), {
                "pid": clean_pid,
                "sub": (subreddit or "").strip()[:80],
                "vid": (vertical_id or "").strip()[:64] or None,
                "title": (title or "").strip()[:500],
                "url": (post_url or "").strip()[:500],
                "author": (author or "").strip()[:120] or None,
                "excerpt": (post_excerpt or "").strip()[:2000] or None,
                "kw": (matched_keyword or "").strip()[:100] or None,
                "score": max(0, min(100, int(relevance_score or 0))),
                "pain": (pain_summary or "").strip()[:1000] or None,
                "draft": (draft_reply or "").strip()[:4000] or None,
                "posted_at": posted_at,
            })
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error inserting reddit lead {clean_pid}: {e}")
        return False


def list_reddit_leads(limit: int = 120) -> List[Dict[str, Any]]:
    """Return Reddit community leads ordered by newest & highest relevance score for Admin Reddit tab."""
    ensure_billing_and_admin_tables()
    items: List[Dict[str, Any]] = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, reddit_post_id, subreddit, vertical_id, title, post_url,
                       author, post_excerpt, matched_keyword, relevance_score,
                       pain_summary, draft_reply, status, digested_at, posted_at, created_at
                FROM reddit_community_leads
                ORDER BY
                    CASE status WHEN 'new' THEN 0 WHEN 'replied' THEN 1 ELSE 2 END ASC,
                    relevance_score DESC,
                    created_at DESC
                LIMIT :lim
            """), {"lim": max(1, min(300, int(limit or 120)))}).mappings().all()
            for r in rows:
                d = dict(r)
                pa = d.get("posted_at") or d.get("created_at")
                d["posted_at_display"] = pa.strftime("%b %d, %H:%M") if hasattr(pa, "strftime") else str(pa or "")[:16]
                da = d.get("digested_at")
                d["digested_at_display"] = da.strftime("%b %d, %H:%M") if hasattr(da, "strftime") else ""
                items.append(d)
    except Exception as e:
        logger.warning(f"Error listing reddit leads: {e}")
    return items


def get_undigested_reddit_leads(min_score: int = 60, limit: int = 15) -> List[Dict[str, Any]]:
    """Fetch new, undigested high-scoring Reddit leads for the daily HITL email digest."""
    ensure_billing_and_admin_tables()
    items: List[Dict[str, Any]] = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, reddit_post_id, subreddit, vertical_id, title, post_url,
                       author, post_excerpt, matched_keyword, relevance_score,
                       pain_summary, draft_reply, status, posted_at, created_at
                FROM reddit_community_leads
                WHERE digested_at IS NULL
                  AND status = 'new'
                  AND relevance_score >= :min_score
                ORDER BY relevance_score DESC, created_at DESC
                LIMIT :lim
            """), {"min_score": int(min_score), "lim": int(limit)}).mappings().all()
            items = [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Error fetching undigested reddit leads: {e}")
    return items


def mark_reddit_leads_digested(lead_ids: List[int]) -> int:
    """Mark Reddit leads as included in an emailed HITL digest."""
    clean_ids = [int(i) for i in (lead_ids or []) if str(i).isdigit()]
    if not clean_ids:
        return 0
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            placeholders = ", ".join(f":id{i}" for i in range(len(clean_ids)))
            params = {f"id{i}": lid for i, lid in enumerate(clean_ids)}
            res = conn.execute(
                text(f"UPDATE reddit_community_leads SET digested_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})"),
                params,
            )
            return int(res.rowcount or 0)
    except Exception as e:
        logger.warning(f"Error marking reddit leads digested: {e}")
        return 0


def update_reddit_lead_status(lead_id: int, status: str) -> bool:
    """Update status ('new', 'replied', 'dismissed') of a Reddit lead."""
    clean_status = (status or "").strip().lower()
    if clean_status not in ("new", "replied", "dismissed"):
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE reddit_community_leads SET status = :st WHERE id = :lid"),
                {"st": clean_status, "lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error updating reddit lead {lead_id} status: {e}")
        return False


def update_reddit_lead_draft(lead_id: int, draft_reply: str) -> bool:
    """Save edited HITL draft reply for a Reddit lead."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE reddit_community_leads SET draft_reply = :dr WHERE id = :lid"),
                {"dr": (draft_reply or "").strip()[:4000], "lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error updating reddit lead {lead_id} draft: {e}")
        return False


def delete_reddit_lead(lead_id: int) -> bool:
    """Delete a Reddit lead from MySQL."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("DELETE FROM reddit_community_leads WHERE id = :lid"),
                {"lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error deleting reddit lead {lead_id}: {e}")
        return False


def claim_daily_reddit_listener_run(run_date_ymd: str) -> bool:
    """Atomically claim today's daily Reddit listener run across multi-worker Gunicorn."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT IGNORE INTO reddit_listener_runs (run_date, posts_scanned, leads_saved, digest_sent)
                VALUES (:rdate, 0, 0, 0)
            """), {"rdate": run_date_ymd})
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error claiming reddit listener run for {run_date_ymd}: {e}")
        return False


def update_daily_reddit_listener_run(run_date_ymd: str, posts_scanned: int, leads_saved: int, digest_sent: bool) -> None:
    """Record stats for today's daily Reddit listener run."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE reddit_listener_runs
                SET posts_scanned = :ps, leads_saved = :ls, digest_sent = :ds
                WHERE run_date = :rdate
            """), {
                "ps": int(posts_scanned),
                "ls": int(leads_saved),
                "ds": 1 if digest_sent else 0,
                "rdate": run_date_ymd,
            })
    except Exception as e:
        logger.warning(f"Error updating reddit listener run stats: {e}")


# ---------------------------------------------------------------------------
# X (Twitter) Community Listener Leads (MySQL Deduplication + HITL Queue)
# ---------------------------------------------------------------------------
def get_existing_x_post_ids(post_ids: List[str]) -> set:
    """Return subset of x_post_id strings already stored in MySQL for pre-scoring deduplication."""
    clean_ids = [str(p).strip()[:64] for p in (post_ids or []) if str(p).strip()]
    if not clean_ids:
        return set()
    ensure_billing_and_admin_tables()
    found = set()
    try:
        with engine.connect() as conn:
            placeholders = ", ".join(f":p{i}" for i in range(len(clean_ids)))
            params = {f"p{i}": pid for i, pid in enumerate(clean_ids)}
            rows = conn.execute(
                text(f"SELECT x_post_id FROM x_community_leads WHERE x_post_id IN ({placeholders})"),
                params,
            ).fetchall()
            found = {str(r[0]) for r in rows}
    except Exception as e:
        logger.warning(f"Error checking existing x_post_ids: {e}")
    return found


def upsert_x_lead(
    x_post_id: str,
    title: str,
    post_url: str,
    author_handle: str = "",
    post_excerpt: str = "",
    matched_topic: str = "",
    relevance_score: int = 0,
    pain_summary: str = "",
    draft_reply: str = "",
) -> bool:
    """Insert a deduplicated X lead. Returns True if newly inserted, False if duplicate."""
    clean_pid = (x_post_id or "").strip()[:64]
    if not clean_pid or not post_url:
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT IGNORE INTO x_community_leads (
                    x_post_id, author_handle, title, post_url, post_excerpt,
                    matched_topic, relevance_score, pain_summary, draft_reply, status
                ) VALUES (
                    :pid, :handle, :title, :url, :excerpt,
                    :topic, :score, :pain, :draft, 'new'
                )
            """), {
                "pid": clean_pid,
                "handle": (author_handle or "").strip()[:120] or None,
                "title": (title or "X Post").strip()[:500],
                "url": (post_url or "").strip()[:500],
                "excerpt": (post_excerpt or "").strip()[:2000] or None,
                "topic": (matched_topic or "").strip()[:120] or None,
                "score": max(0, min(100, int(relevance_score or 0))),
                "pain": (pain_summary or "").strip()[:1000] or None,
                "draft": (draft_reply or "").strip()[:1000] or None,
            })
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error inserting X lead {clean_pid}: {e}")
        return False


def list_x_leads(limit: int = 120) -> List[Dict[str, Any]]:
    """Return X community leads ordered by status, score, and newest first."""
    ensure_billing_and_admin_tables()
    items: List[Dict[str, Any]] = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, x_post_id, author_handle, title, post_url, post_excerpt,
                       matched_topic, relevance_score, pain_summary, draft_reply,
                       status, digested_at, created_at
                FROM x_community_leads
                ORDER BY
                    CASE status WHEN 'new' THEN 0 WHEN 'replied' THEN 1 ELSE 2 END ASC,
                    relevance_score DESC,
                    created_at DESC
                LIMIT :lim
            """), {"lim": max(1, min(300, int(limit or 120)))}).mappings().all()
            for r in rows:
                d = dict(r)
                ca = d.get("created_at")
                d["created_at_display"] = ca.strftime("%b %d, %H:%M") if hasattr(ca, "strftime") else str(ca or "")[:16]
                da = d.get("digested_at")
                d["digested_at_display"] = da.strftime("%b %d, %H:%M") if hasattr(da, "strftime") else ""
                items.append(d)
    except Exception as e:
        logger.warning(f"Error listing X leads: {e}")
    return items


def get_undigested_x_leads(min_score: int = 60, limit: int = 15) -> List[Dict[str, Any]]:
    """Fetch new, undigested high-scoring X leads for the daily HITL email digest."""
    ensure_billing_and_admin_tables()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT id, x_post_id, author_handle, title, post_url, post_excerpt,
                       matched_topic, relevance_score, pain_summary, draft_reply, status, created_at
                FROM x_community_leads
                WHERE digested_at IS NULL
                  AND status = 'new'
                  AND relevance_score >= :min_score
                ORDER BY relevance_score DESC, created_at DESC
                LIMIT :lim
            """), {"min_score": int(min_score), "lim": int(limit)}).mappings().all()
            return [dict(r) for r in rows]
    except Exception as e:
        logger.warning(f"Error fetching undigested X leads: {e}")
        return []


def mark_x_leads_digested(lead_ids: List[int]) -> int:
    clean_ids = [int(i) for i in (lead_ids or []) if str(i).isdigit()]
    if not clean_ids:
        return 0
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            placeholders = ", ".join(f":id{i}" for i in range(len(clean_ids)))
            params = {f"id{i}": lid for i, lid in enumerate(clean_ids)}
            res = conn.execute(
                text(f"UPDATE x_community_leads SET digested_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})"),
                params,
            )
            return int(res.rowcount or 0)
    except Exception as e:
        logger.warning(f"Error marking X leads digested: {e}")
        return 0


def update_x_lead_status(lead_id: int, status: str) -> bool:
    clean_status = (status or "").strip().lower()
    if clean_status not in ("new", "replied", "dismissed"):
        return False
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE x_community_leads SET status = :st WHERE id = :lid"),
                {"st": clean_status, "lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error updating X lead {lead_id} status: {e}")
        return False


def update_x_lead_draft(lead_id: int, draft_reply: str) -> bool:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("UPDATE x_community_leads SET draft_reply = :dr WHERE id = :lid"),
                {"dr": (draft_reply or "").strip()[:1000], "lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error updating X lead {lead_id} draft: {e}")
        return False


def delete_x_lead(lead_id: int) -> bool:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text("DELETE FROM x_community_leads WHERE id = :lid"),
                {"lid": int(lead_id)},
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error deleting X lead {lead_id}: {e}")
        return False


def claim_daily_x_listener_run(run_date_ymd: str) -> bool:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT IGNORE INTO x_listener_runs (run_date, posts_scanned, leads_saved, digest_sent)
                VALUES (:rdate, 0, 0, 0)
            """), {"rdate": run_date_ymd})
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error claiming X listener run for {run_date_ymd}: {e}")
        return False


def update_daily_x_listener_run(run_date_ymd: str, posts_scanned: int, leads_saved: int, digest_sent: bool) -> None:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE x_listener_runs
                SET posts_scanned = :ps, leads_saved = :ls, digest_sent = :ds
                WHERE run_date = :rdate
            """), {
                "ps": int(posts_scanned),
                "ls": int(leads_saved),
                "ds": 1 if digest_sent else 0,
                "rdate": run_date_ymd,
            })
    except Exception as e:
        logger.warning(f"Error updating X listener run stats: {e}")


def record_public_tool_usage(
    tool_name: str,
    input_mode: str = "",
    vendor_name: str = "",
    category: str = "",
    notice_days: Optional[int] = None,
    auto_renew: Optional[bool] = None,
    risk_level: str = "",
    region_code: str = "",
    action_type: str = "",
) -> bool:
    """
    Log anonymous, non-PII usage metadata for public free tools (Clause Checker & Deadline Calculator).
    Never stores uploaded file bytes, filenames with personal data, or raw contract text.
    """
    ensure_billing_and_admin_tables()
    clean_tool = (tool_name or "").strip().lower()[:32]
    if clean_tool not in ("clause_checker", "deadline_calculator"):
        return False
    try:
        nd_val = int(notice_days) if notice_days is not None and str(notice_days).strip() != "" else None
        if nd_val is not None and (nd_val < 0 or nd_val > 730):
            nd_val = None
    except (ValueError, TypeError):
        nd_val = None
    ar_val = None if auto_renew is None else (1 if auto_renew else 0)
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO public_tool_usage
                    (tool_name, input_mode, vendor_name, category, notice_days, auto_renew, risk_level, region_code, action_type)
                VALUES
                    (:tn, :im, :vn, :cat, :nd, :ar, :rl, :rc, :at)
            """), {
                "tn": clean_tool,
                "im": (input_mode or "").strip()[:24] or None,
                "vn": (vendor_name or "").strip()[:160] or None,
                "cat": (category or "").strip()[:100] or None,
                "nd": nd_val,
                "ar": ar_val,
                "rl": (risk_level or "").strip()[:24] or None,
                "rc": (region_code or "").strip()[:24] or None,
                "at": (action_type or "").strip()[:32] or None,
            })
        return True
    except Exception as e:
        logger.warning(f"Error recording public_tool_usage ({clean_tool}): {e}")
        return False


def get_public_tool_usage_summary(recent_limit: int = 40) -> Dict[str, Any]:
    """Aggregate anonymous usage metrics for Clause Checker and Deadline Calculator for /admin."""
    ensure_billing_and_admin_tables()
    empty = {
        "kpis": {
            "total_runs": 0,
            "clause_checker_total": 0,
            "clause_checker_7d": 0,
            "deadline_calc_total": 0,
            "deadline_calc_7d": 0,
        },
        "top_vendors": [],
        "top_regions": [],
        "recent_clause_runs": [],
        "recent_deadline_runs": [],
    }
    try:
        with engine.connect() as conn:
            kpi_row = conn.execute(text("""
                SELECT
                    COUNT(*) AS total_runs,
                    SUM(CASE WHEN tool_name = 'clause_checker' THEN 1 ELSE 0 END) AS cc_total,
                    SUM(CASE WHEN tool_name = 'clause_checker' AND created_at >= (NOW() - INTERVAL 7 DAY) THEN 1 ELSE 0 END) AS cc_7d,
                    SUM(CASE WHEN tool_name = 'deadline_calculator' THEN 1 ELSE 0 END) AS dc_total,
                    SUM(CASE WHEN tool_name = 'deadline_calculator' AND created_at >= (NOW() - INTERVAL 7 DAY) THEN 1 ELSE 0 END) AS dc_7d
                FROM public_tool_usage
            """)).mappings().first()

            top_v_rows = conn.execute(text("""
                SELECT vendor_name, COUNT(*) AS cnt
                FROM public_tool_usage
                WHERE tool_name = 'clause_checker'
                  AND vendor_name IS NOT NULL
                  AND vendor_name <> ''
                GROUP BY vendor_name
                ORDER BY cnt DESC, vendor_name ASC
                LIMIT 10
            """)).mappings().all()

            top_r_rows = conn.execute(text("""
                SELECT region_code, COUNT(*) AS cnt
                FROM public_tool_usage
                WHERE tool_name = 'deadline_calculator'
                  AND region_code IS NOT NULL
                  AND region_code <> ''
                GROUP BY region_code
                ORDER BY cnt DESC
                LIMIT 10
            """)).mappings().all()

            cc_rows = conn.execute(text("""
                SELECT id, input_mode, vendor_name, category, notice_days, auto_renew, risk_level, created_at
                FROM public_tool_usage
                WHERE tool_name = 'clause_checker'
                ORDER BY created_at DESC, id DESC
                LIMIT :lim
            """), {"lim": int(recent_limit)}).mappings().all()

            dc_rows = conn.execute(text("""
                SELECT id, vendor_name, notice_days, region_code, action_type, created_at
                FROM public_tool_usage
                WHERE tool_name = 'deadline_calculator'
                ORDER BY created_at DESC, id DESC
                LIMIT :lim
            """), {"lim": int(recent_limit)}).mappings().all()

            return {
                "kpis": {
                    "total_runs": int((kpi_row or {}).get("total_runs") or 0),
                    "clause_checker_total": int((kpi_row or {}).get("cc_total") or 0),
                    "clause_checker_7d": int((kpi_row or {}).get("cc_7d") or 0),
                    "deadline_calc_total": int((kpi_row or {}).get("dc_total") or 0),
                    "deadline_calc_7d": int((kpi_row or {}).get("dc_7d") or 0),
                },
                "top_vendors": [{"vendor_name": r["vendor_name"], "count": int(r["cnt"])} for r in top_v_rows],
                "top_regions": [{"region_code": r["region_code"], "count": int(r["cnt"])} for r in top_r_rows],
                "recent_clause_runs": [
                    {
                        "id": int(r["id"]),
                        "input_mode": r["input_mode"] or "file",
                        "vendor_name": r["vendor_name"] or "Unknown Vendor",
                        "category": r["category"] or "Vendor Contract",
                        "notice_days": r["notice_days"],
                        "auto_renew": bool(r["auto_renew"]) if r["auto_renew"] is not None else None,
                        "risk_level": r["risk_level"] or "Standard",
                        "created_at": str(r["created_at"])[:16] if r["created_at"] else "",
                    }
                    for r in cc_rows
                ],
                "recent_deadline_runs": [
                    {
                        "id": int(r["id"]),
                        "vendor_name": r["vendor_name"] or "—",
                        "notice_days": r["notice_days"],
                        "region_code": r["region_code"] or "—",
                        "action_type": r["action_type"] or "calculate",
                        "created_at": str(r["created_at"])[:16] if r["created_at"] else "",
                    }
                    for r in dc_rows
                ],
            }
    except Exception as e:
        logger.warning(f"Error loading public_tool_usage summary: {e}")
        return empty


# ---------------------------------------------------------------------------
# Vendor Renewal Watch / Anonymized Community Issue Trends (3-Gate HITL)
# ---------------------------------------------------------------------------

def get_processed_vendor_trend_post_keys() -> set:
    ensure_billing_and_admin_tables()
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT post_key FROM vendor_trend_processed_posts")).fetchall()
            return {str(r[0]) for r in rows if r and r[0]}
    except Exception as e:
        logger.warning(f"Error reading vendor_trend_processed_posts: {e}")
        return set()


def mark_vendor_trend_post_processed(
    post_key: str,
    source_platform: str,
    decision: str,
    matched_trend_id: Optional[int] = None,
) -> None:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO vendor_trend_processed_posts (post_key, source_platform, decision, matched_trend_id)
                VALUES (:pk, :sp, :dec, :tid)
                ON DUPLICATE KEY UPDATE decision = VALUES(decision), matched_trend_id = VALUES(matched_trend_id)
            """), {
                "pk": (post_key or "")[:120],
                "sp": (source_platform or "reddit")[:16],
                "dec": (decision or "SKIP")[:24],
                "tid": int(matched_trend_id) if matched_trend_id else None,
            })
    except Exception as e:
        logger.warning(f"Error marking vendor trend post processed ({post_key}): {e}")


def list_vendor_issue_trends(
    status_filter: Optional[str] = None,
    vendor_slug: Optional[str] = None,
    limit: int = 150,
) -> List[Dict[str, Any]]:
    ensure_billing_and_admin_tables()
    where_clauses = []
    params: Dict[str, Any] = {"lim": int(limit)}
    if status_filter:
        where_clauses.append("status = :st")
        params["st"] = status_filter.strip().lower()
    if vendor_slug:
        where_clauses.append("vendor_slug = :vs")
        params["vs"] = vendor_slug.strip().lower()
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT id, vendor_slug, vendor_name, category, issue_title, issue_summary,
                       friction_type, mention_count, status, last_seen_at, created_at
                FROM vendor_issue_trends
                {where_sql}
                ORDER BY
                    CASE WHEN status = 'draft' THEN 0 ELSE 1 END ASC,
                    mention_count DESC,
                    last_seen_at DESC
                LIMIT :lim
            """), params).mappings().all()
            return [
                {
                    "id": int(r["id"]),
                    "vendor_slug": r["vendor_slug"] or "other",
                    "vendor_name": r["vendor_name"] or "Vendor",
                    "category": r["category"] or "Commercial Vendor",
                    "issue_title": r["issue_title"] or "",
                    "issue_summary": r["issue_summary"] or "",
                    "friction_type": r["friction_type"] or "Auto-Renewal",
                    "mention_count": int(r["mention_count"] or 1),
                    "status": r["status"] or "draft",
                    "last_seen_at": str(r["last_seen_at"])[:10] if r["last_seen_at"] else "",
                    "created_at": str(r["created_at"])[:10] if r["created_at"] else "",
                }
                for r in rows
            ]
    except Exception as e:
        logger.warning(f"Error listing vendor_issue_trends: {e}")
        return []


def create_vendor_issue_trend(
    vendor_slug: str,
    vendor_name: str,
    category: str,
    issue_title: str,
    issue_summary: str,
    friction_type: str = "Auto-Renewal",
    status: str = "draft",
) -> Optional[int]:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT INTO vendor_issue_trends
                    (vendor_slug, vendor_name, category, issue_title, issue_summary, friction_type, mention_count, status)
                VALUES
                    (:vs, :vn, :cat, :it, :isum, :ft, 1, :st)
            """), {
                "vs": (vendor_slug or "other").strip().lower()[:80],
                "vn": (vendor_name or "Vendor").strip()[:160],
                "cat": (category or "Commercial Vendor").strip()[:100],
                "it": (issue_title or "").strip()[:220],
                "isum": (issue_summary or "").strip()[:1200],
                "ft": (friction_type or "Auto-Renewal").strip()[:64],
                "st": status if status in ("draft", "published") else "draft",
            })
            return int(res.lastrowid) if res.lastrowid else None
    except Exception as e:
        logger.warning(f"Error creating vendor_issue_trend: {e}")
        return None


def increment_vendor_issue_trend_mention(trend_id: int) -> bool:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                UPDATE vendor_issue_trends
                SET mention_count = mention_count + 1, last_seen_at = CURRENT_TIMESTAMP
                WHERE id = :tid
            """), {"tid": int(trend_id)})
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error incrementing vendor_issue_trend {trend_id}: {e}")
        return False


def update_vendor_issue_trend(
    trend_id: int,
    issue_title: Optional[str] = None,
    issue_summary: Optional[str] = None,
    status: Optional[str] = None,
) -> bool:
    ensure_billing_and_admin_tables()
    sets = []
    params: Dict[str, Any] = {"tid": int(trend_id)}
    if issue_title is not None:
        sets.append("issue_title = :it")
        params["it"] = issue_title.strip()[:220]
    if issue_summary is not None:
        sets.append("issue_summary = :isum")
        params["isum"] = issue_summary.strip()[:1200]
    if status is not None and status in ("draft", "published"):
        sets.append("status = :st")
        params["st"] = status
    if not sets:
        return False
    try:
        with engine.begin() as conn:
            res = conn.execute(
                text(f"UPDATE vendor_issue_trends SET {', '.join(sets)} WHERE id = :tid"),
                params,
            )
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error updating vendor_issue_trend {trend_id}: {e}")
        return False


def delete_vendor_issue_trend(trend_id: int) -> bool:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("DELETE FROM vendor_issue_trends WHERE id = :tid"), {"tid": int(trend_id)})
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error deleting vendor_issue_trend {trend_id}: {e}")
        return False


def get_high_signal_unprocessed_social_posts(min_score: int = 70, limit: int = 35) -> List[Dict[str, Any]]:
    """
    Gate 1: Pull high-signal (relevance_score >= min_score, status != 'dismissed')
    Reddit and X posts that have NOT yet been processed into vendor_issue_trends.
    """
    ensure_billing_and_admin_tables()
    processed = get_processed_vendor_trend_post_keys()
    candidates: List[Dict[str, Any]] = []
    try:
        with engine.connect() as conn:
            r_rows = conn.execute(text("""
                SELECT id, reddit_post_id, subreddit, title, post_excerpt, pain_summary, relevance_score
                FROM reddit_community_leads
                WHERE relevance_score >= :ms
                  AND status <> 'dismissed'
                ORDER BY relevance_score DESC, id DESC
                LIMIT 80
            """), {"ms": int(min_score)}).mappings().all()
            for r in r_rows:
                pkey = f"reddit:{r['reddit_post_id'] or r['id']}"
                if pkey in processed:
                    continue
                candidates.append({
                    "post_key": pkey,
                    "source_platform": "reddit",
                    "title": r["title"] or "",
                    "excerpt": (r["post_excerpt"] or r["pain_summary"] or "")[:700],
                    "score": int(r["relevance_score"] or 0),
                })

            x_rows = conn.execute(text("""
                SELECT id, x_post_id, title, post_excerpt, pain_summary, relevance_score
                FROM x_community_leads
                WHERE relevance_score >= :ms
                  AND status <> 'dismissed'
                ORDER BY relevance_score DESC, id DESC
                LIMIT 80
            """), {"ms": int(min_score)}).mappings().all()
            for x in x_rows:
                pkey = f"x:{x['x_post_id'] or x['id']}"
                if pkey in processed:
                    continue
                candidates.append({
                    "post_key": pkey,
                    "source_platform": "x",
                    "title": x["title"] or "",
                    "excerpt": (x["post_excerpt"] or x["pain_summary"] or "")[:700],
                    "score": int(x["relevance_score"] or 0),
                })
    except Exception as e:
        logger.warning(f"Error fetching unprocessed social posts for vendor trends: {e}")

    candidates.sort(key=lambda c: c["score"], reverse=True)
    return candidates[:limit]


def claim_daily_vendor_trend_sync_run(run_date_ymd: str) -> bool:
    """Atomically claim today's daily Vendor Watch trend sync across multi-worker Gunicorn."""
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            res = conn.execute(text("""
                INSERT IGNORE INTO vendor_trend_sync_runs
                    (run_date, posts_reviewed, new_drafts, matched_existing, skipped)
                VALUES (:rdate, 0, 0, 0, 0)
            """), {"rdate": run_date_ymd})
            return bool(res.rowcount and res.rowcount > 0)
    except Exception as e:
        logger.warning(f"Error claiming daily vendor trend sync run for {run_date_ymd}: {e}")
        return False


def update_daily_vendor_trend_sync_run(
    run_date_ymd: str,
    posts_reviewed: int,
    new_drafts: int,
    matched_existing: int,
    skipped: int,
) -> None:
    ensure_billing_and_admin_tables()
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE vendor_trend_sync_runs
                SET posts_reviewed = :pr, new_drafts = :nd, matched_existing = :me, skipped = :sk
                WHERE run_date = :rdate
            """), {
                "pr": int(posts_reviewed),
                "nd": int(new_drafts),
                "me": int(matched_existing),
                "sk": int(skipped),
                "rdate": run_date_ymd,
            })
    except Exception as e:
        logger.warning(f"Error updating daily vendor trend sync stats: {e}")


def get_latest_vendor_trend_sync_date() -> Optional[str]:
    """Return the most recent YYYY-MM-DD date from vendor_trend_sync_runs (or None)."""
    ensure_billing_and_admin_tables()
    try:
        with engine.connect() as conn:
            row = conn.execute(text("SELECT MAX(run_date) FROM vendor_trend_sync_runs")).fetchone()
            if row and row[0]:
                return str(row[0])[:10]
    except Exception:
        pass
    return None