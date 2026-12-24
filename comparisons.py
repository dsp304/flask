"""
Factual, fair competitor comparison data for TermPatrol SEO pages:
  - /compare (Full side-by-side matrix: TermPatrol vs. ContractSafe vs. Contract Hound vs. Trackado)
  - /compare/<slug> (Dedicated alternative pages for high-intent search traffic)
"""

from typing import Dict, Any, List, Optional


COMPETITORS: List[Dict[str, Any]] = [
    {
        "slug": "contractsafe",
        "name": "ContractSafe",
        "tagline": "Mid-Market & Enterprise CLM Repository",
        "starting_price": "~$375–$450+/mo",
        "price_detail": "Typically starts around $375/mo (billed annually) to $450+/mo, scaling to $695–$895+/mo on higher tiers. No free plan.",
        "free_tier": "No free tier (trial / demo)",
        "inbox_auto_scan": "No (manual upload / forwarding)",
        "cc_statement_discovery": "No",
        "ai_extraction": "Yes (AI data fields & OCR)",
        "notice_cutoff_alerts": "Yes (renewal reminders)",
        "cancellation_playbooks": "No (manual notes)",
        "setup_time": "Demo + onboarding setup",
        "best_for_competitor": "Mid-market & enterprise legal/procurement teams that need full OCR search across thousands of contracts, custom approval routing, redlining, and Salesforce integrations.",
        "best_for_termpatrol": "Small & mid-sized businesses (clinics, property managers, restaurants, trades, MSPs, offices) that want to automatically discover vendor renewals from their inbox or credit card statements in 2 minutes—for $0 to $49/month instead of $450+/month.",
        "annual_savings_note": "Switching or starting with TermPatrol Pro ($49/mo) instead of an entry ~$450/mo CLM plan saves roughly $4,800+ per year in software spend alone.",
        "key_differences": [
            {
                "title": "Built for SMB budgets ($0 / $49/mo vs. ~$450+/mo)",
                "detail": "ContractSafe is priced for mid-market companies with dedicated budgets. TermPatrol gives small businesses up to 5 monitored contracts free forever, and flat $49/month for unlimited contracts, workspaces, and team emails."
            },
            {
                "title": "Finds buried contracts for you automatically",
                "detail": "Instead of forcing your office manager to hunt through folders and upload every PDF by hand, TermPatrol connects read-only to Gmail or Microsoft 365 (24-month scan) and can even discover recurring vendor agreements from your last 3 months of credit card statements."
            },
            {
                "title": "Actionable cancellation steps & notice cutoff math",
                "detail": "TermPatrol calculates the exact 30-, 60-, or 90-day notice deadline before an evergreen clause locks you in and highlights whether the vendor requires email, portal cancellation, or Certified Mail."
            },
            {
                "title": "Zero raw email storage at rest",
                "detail": "Emails and attachments are processed in memory and discarded—only extracted contract metadata (vendor, dates, notice period, spend) is saved."
            }
        ],
        "faqs": [
            {
                "q": "Is TermPatrol a cheaper alternative to ContractSafe for small businesses?",
                "a": "Yes. If your primary goal is tracking vendor renewal dates, catching 60–90 day auto-renewal cutoffs, and monitoring recurring vendor spend without paying $375–$450+/month for enterprise CLM features, TermPatrol starts at $0 forever (up to 5 contracts) and $49/month flat for unlimited contracts."
            },
            {
                "q": "When should a company choose ContractSafe instead of TermPatrol?",
                "a": "If you have an in-house legal department managing thousands of custom agreements that require redlining, multi-stage legal approval workflows, Salesforce integration, and deep full-text OCR repository search, ContractSafe is purpose-built for that."
            },
            {
                "q": "Can I test TermPatrol without booking a sales demo?",
                "a": "Yes. You can test a contract immediately with our no-login Free Clause Checker (/check-contract), explore our live interactive demo (/demo), or start tracking up to 5 contracts free in 2 minutes."
            }
        ]
    },
    {
        "slug": "contract-hound",
        "name": "Contract Hound",
        "tagline": "Contract-Count SMB Repository",
        "starting_price": "$95–$190+/mo",
        "price_detail": "Starts around $95/mo for up to 50 contracts and scales up (~$190/mo for 100 contracts). Unlimited users, no free tier.",
        "free_tier": "No free tier",
        "inbox_auto_scan": "No (manual upload)",
        "cc_statement_discovery": "No",
        "ai_extraction": "Limited / manual fields",
        "notice_cutoff_alerts": "Yes (email reminders)",
        "cancellation_playbooks": "No",
        "setup_time": "Manual upload & tagging",
        "best_for_competitor": "Small teams that want a traditional manual document repository with drag-and-drop approval workflows and linear pricing tied strictly to contract counts.",
        "best_for_termpatrol": "Busy SMB owners and office managers who don't have time to manually upload and key in 50 contracts—and want flat $49/mo unlimited pricing with automatic inbox & credit card statement discovery.",
        "annual_savings_note": "At 50–100 contracts, TermPatrol Pro ($49/mo flat unlimited) costs 50%–75% less than tiered contract-count plans—saving $550 to $1,690+ per year.",
        "key_differences": [
            {
                "title": "Flat $49/mo unlimited vs. paying more as your contracts grow",
                "detail": "Contract Hound charges per block of contracts ($95/mo for 50, ~$190/mo for 100). TermPatrol starts free forever (5 contracts) and caps out at a flat $49/month for unlimited contracts across unlimited locations."
            },
            {
                "title": "Automatic inbox & credit card statement discovery",
                "detail": "With manual repositories, you only track the contracts you remember to upload. TermPatrol scans 24 months of Gmail or Microsoft 365 automatically and lets you upload 3 months of credit card statements to catch forgotten recurring vendors."
            },
            {
                "title": "AI clause & cancellation-step extraction included",
                "detail": "Instead of manually typing renewal dates and notice periods into custom fields, TermPatrol's AI reads your PDFs and emails to pull the exact cutoff date, auto-renewal term, and Certified Mail instructions automatically."
            }
        ],
        "faqs": [
            {
                "q": "How does TermPatrol pricing compare to Contract Hound?",
                "a": "Contract Hound starts around $95/month for up to 50 contracts and increases as you add more contracts. TermPatrol offers a Free Forever tier (up to 5 contracts) and a flat $49/month Pro plan with unlimited contracts and unlimited workspaces."
            },
            {
                "q": "Does TermPatrol require manual contract uploads like Contract Hound?",
                "a": "No—you can upload PDFs manually if you prefer, OR connect Gmail/Microsoft 365 read-only for an automatic 24-month scan, OR upload 3 months of credit card statements to discover recurring vendors automatically."
            }
        ]
    },
    {
        "slug": "trackado",
        "name": "Trackado",
        "tagline": "Entry-Level Contract Tracker",
        "starting_price": "$39–$159+/mo",
        "price_detail": "Limited free tier; Starter plans around $39–$49/mo, scaling to Business (~$159/mo) and Enterprise (~$369/mo) for larger teams and features.",
        "free_tier": "Limited free tier",
        "inbox_auto_scan": "No (manual upload & entry)",
        "cc_statement_discovery": "No",
        "ai_extraction": "Limited on lower tiers",
        "notice_cutoff_alerts": "Yes (milestone reminders)",
        "cancellation_playbooks": "No",
        "setup_time": "Manual upload & data entry",
        "best_for_competitor": "Freelancers and small teams looking for a manual contract repository with built-in e-signing and basic milestone reminders.",
        "best_for_termpatrol": "Small & mid-sized businesses that want zero-manual-entry contract discovery (24-month Gmail/Outlook scan + 3-month credit card statement upload), unlimited locations/contracts at $49/mo flat, and tailored cancellation playbooks.",
        "annual_savings_note": "Compared to Trackado's Business tier (~$159/mo) needed for growing multi-user teams, TermPatrol Pro ($49/mo unlimited) saves ~$1,320/year while eliminating manual data entry.",
        "key_differences": [
            {
                "title": "Zero manual data entry vs. typing every contract by hand",
                "detail": "Trackado is a solid manual tracker, but someone still has to find every PDF, read the renewal terms, and enter dates. TermPatrol scans your connected inbox automatically and extracts vendor terms, notice cutoffs, and cancellation steps via AI."
            },
            {
                "title": "Credit card statement discovery catches shadow vendors",
                "detail": "Lost the original contract PDF for a uniform, telecom, or SaaS vendor? Upload your last 3 months of credit card statements into TermPatrol to surface recurring vendor charges and lock in their renewal dates."
            },
            {
                "title": "Flat $49/mo unlimited workspaces & team emails",
                "detail": "As your business adds locations, clinics, or properties, you don't get pushed into a $159/mo or $369/mo tier—TermPatrol Pro stays a flat $49/month with unlimited workspaces and contracts."
            }
        ],
        "faqs": [
            {
                "q": "What is the main difference between TermPatrol and Trackado?",
                "a": "Trackado relies primarily on manually uploading contracts and entering metadata. TermPatrol automates discovery through a 24-month read-only Gmail/Outlook scan, 3-month credit card statement discovery, and AI PDF clause extraction—while keeping Pro pricing flat at $49/month for unlimited contracts and locations."
            },
            {
                "q": "Does TermPatrol have a free plan like Trackado?",
                "a": "Yes. TermPatrol's Starter plan is $0 forever for up to 5 active vendor contracts, including a full 24-month mailbox scan, AI extraction, and 30-day cancellation alerts."
            }
        ]
    }
]

COMPETITORS_BY_SLUG: Dict[str, Dict[str, Any]] = {c["slug"]: c for c in COMPETITORS}


def get_competitor(slug: str) -> Optional[Dict[str, Any]]:
    return COMPETITORS_BY_SLUG.get((slug or "").strip().lower())
