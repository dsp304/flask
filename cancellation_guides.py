"""
Vendor Cancellation Guides & Deterministic Fallback Clause Analyzer for TermPatrol.

Powers:
  - /cancel (Vendor Cancellation Directory)
  - /cancel/<slug> (High-intent SEO Vendor Cancellation Guides)
  - /api/public/check-contract fallback analyzer when Gemini is unavailable
"""

import re
from typing import Dict, Any, List, Optional

GUIDES_LAST_REVISED = "December 30, 2026"
GUIDES_LAST_REVISED_ISO = "2026-12-30"


VENDOR_GUIDES: List[Dict[str, Any]] = [
    {
        "slug": "cintas",
        "vendor_name": "Cintas",
        "category": "Uniforms, Linens & Facility Services",
        "vertical_id": "restaurants",
        "typical_term": "60 months (standard initial term; some agreements 36–60 months)",
        "typical_auto_renew": "Commonly auto-renews for an additional equal term (typically 60 months) unless written non-renewal notice is sent inside the exact window.",
        "typical_notice_window": "90 to 180 days prior to expiration (commonly 'not more than 180 days and not less than 90 days')",
        "cancellation_method": "Written notice via Certified Mail (Return Receipt Requested), Registered Mail, or national overnight courier to the General Manager at the local branch and corporate headquarters",
        "risk_level": "High",
        "summary": "Cintas uniform, mat, and facility agreements frequently include 60-month evergreen auto-renewal clauses, a strict 90-to-180-day cancellation window, and liquidated damages equal to 50% of remaining weekly charges for early termination. Always verify your exact signed agreement's notice window well before the 90-day cutoff.",
        "watch_outs": [
            "Strict 'not more than 180 days and not less than 90 days' cancellation window—sending notice too late (or too early) can fail to stop a full 60-month renewal.",
            "Standard liquidated damages clause charging 50% of the average weekly invoice total multiplied by the remaining weeks in the unexpired term (plus buyout of specialty/allocated garments).",
            "Notice must typically be sent via Certified Mail, Registered Mail, or overnight courier—telling your route driver or calling support rarely counts as valid legal notice.",
            "Adding new garments or mats mid-term can sometimes trigger an amendment that extends the master term."
        ],
        "steps": [
            "Locate your original signed Service Agreement (and any later addenda) to confirm the exact expiration date and notice window.",
            "Calculate your notice window (commonly between 90 and 180 days before expiration) and send notice safely inside that window.",
            "Draft a clear written Notice of Non-Renewal citing your customer account number, service address, and exact end date.",
            "Send via Certified Mail with Return Receipt Requested to both the local Cintas branch listed on your contract and Cintas Corporate Headquarters, and keep the green receipt.",
            "Schedule final garment/mat pickup and obtain a signed return receipt for all inventory to avoid replacement charges."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Cintas Corporation – Legal / Customer Service & Local Branch Manager\n"
            "Account Number: [Your Cintas Account #]\n"
            "Service Location: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal of Service Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects NOT to renew our Service Agreement upon the expiration of the current term on [Contract Expiration Date].\n\n"
            "Please confirm receipt of this notice in writing to [Your Email Address] and coordinate the final pickup of all Cintas-owned inventory on or before [Contract Expiration Date].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]\n"
            "[Your Business Name] | [Phone Number]"
        ),
        "faqs": [
            {
                "q": "Can I cancel my Cintas contract by telling my delivery driver?",
                "a": "No. Most Cintas agreements explicitly require written notice sent by Certified Mail within a specific window prior to expiration. Verbal notices to route drivers or phone agents generally do not stop auto-renewal."
            },
            {
                "q": "How far in advance do I need to notify Cintas of non-renewal?",
                "a": "Standard Cintas service agreements commonly require written notice 'no more than 180 days, but no less than 90 days' prior to the expiration of the current term, though exact windows vary by contract version and state/province."
            }
        ]
    },
    {
        "slug": "stericycle",
        "vendor_name": "Stericycle / Shred-it",
        "category": "Medical Waste & Document Shredding",
        "vertical_id": "dental_medical",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Frequently auto-renews for successive 36–60 month periods with annual price escalators.",
        "typical_notice_window": "60 to 180 days prior to expiration (commonly at least 90 days, not more than 180 days on standard multi-year schedules)",
        "cancellation_method": "Written notice sent to the designated notice address in your agreement (Certified Mail recommended)",
        "risk_level": "High",
        "summary": "Medical, dental, and veterinary clinics often get locked into multi-year Stericycle or Shred-it renewals accompanied by steep annual fee increases. Checking your notice window early gives you leverage to exit or renegotiate rates.",
        "watch_outs": [
            "Annual price increases (sometimes 10–18%+) that compound automatically if not capped or renegotiated.",
            "Strict notice windows (commonly 90–180 days, or 60–90 days on older/regional schedules) that trigger a full multi-year renewal if missed.",
            "Separate agreements for Regulated Medical Waste vs. Shred-it paper shredding—each may have a different end date.",
            "Early termination fees often tied to a percentage of remaining scheduled pickups."
        ],
        "steps": [
            "Pull every active Stericycle and Shred-it agreement (waste pickup and shredding are often separate contracts).",
            "Verify the original start date, initial term length, and any previous auto-renewal dates.",
            "Send written Notice of Non-Renewal via Certified Mail (and email your account rep as a backup) safely inside your contract's notice window (commonly 90–180 days prior).",
            "Request written confirmation of your final pickup date and container/bin retrieval.",
            "Confirm zero balance and removal of recurring autopay once final containers are collected."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Stericycle, Inc. / Shred-it – Contract Administration\n"
            "Customer / Account Number: [Your Account #]\n"
            "Clinic / Business Name: [Your Clinic Name & Address]\n\n"
            "Re: Notice of Non-Renewal – Service Agreement\n\n"
            "This letter serves as formal written notice that [Your Clinic Name] elects not to renew our Service Agreement(s) under Account #[Your Account #] upon expiration of the current term on [Expiration Date].\n\n"
            "Please provide written confirmation of non-renewal to [Your Email Address] and schedule final bin/container pickup.\n\n"
            "Sincerely,\n"
            "[Your Name], [Practice Manager / Owner]\n"
            "[Your Clinic Name]"
        ),
        "faqs": [
            {
                "q": "Why did my Stericycle bill keep going up every year?",
                "a": "Many Stericycle agreements contain annual price adjustment clauses allowing periodic increases for fuel, regulatory, or operating costs unless capped in writing."
            },
            {
                "q": "Does canceling Stericycle medical waste also cancel Shred-it?",
                "a": "Usually no. Medical waste and Shred-it shredding services are typically governed by separate account numbers and expiration dates—each requires its own non-renewal notice."
            }
        ]
    },
    {
        "slug": "aramark",
        "vendor_name": "Aramark / Vestis",
        "category": "Uniform, Linen & Mat Rentals",
        "vertical_id": "restaurants",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Standard agreements often auto-renew for a full 36–60 month cycle if notice is not sent within the window.",
        "typical_notice_window": "60 to 120 days prior to expiration (commonly not more than 120 days and not less than 60 days)",
        "cancellation_method": "Written notice via Certified Mail to the branch and corporate address specified in the agreement",
        "risk_level": "High",
        "summary": "Aramark Uniform Services (now Vestis) contracts commonly use multi-year evergreen clauses similar to other linen and uniform providers. Sending certified written notice inside the designated window is essential to avoid another 3–5 year lock-in.",
        "watch_outs": [
            "Narrow cancellation window (for example, 'not more than 120 days and not less than 60 days' prior to expiration).",
            "Buyout or liquidated damages formulas if terminated before the end of the term.",
            "Inventory loss/garment replacement fees billed at contract end if items aren't logged on a signed return sheet."
        ],
        "steps": [
            "Check your signed Service Agreement for both the 'earliest' and 'latest' date you are allowed to send non-renewal notice.",
            "Send your written non-renewal letter via Certified Mail (Return Receipt Requested) inside that exact window.",
            "Document every uniform, apron, and mat returned on the final pickup date with a driver signature.",
            "Watch your final invoice for unauthorized garment replacement charges and dispute promptly in writing."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Vestis / Aramark Uniform Services – Local Market Center & Corporate Legal\n"
            "Account Number: [Your Account #]\n"
            "Business Location: [Your Business Name & Address]\n\n"
            "Re: Notice of Non-Renewal of Uniform & Linen Service Agreement\n\n"
            "Please accept this letter as timely written notice that [Your Business Name] will not renew our Service Agreement upon completion of the current term ending [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] and coordinate final inventory count and pickup.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I send my Aramark/Vestis cancellation notice too early?",
                "a": "Some agreements specify a window such as 'no earlier than 120 days and no later than 60 days' before expiration. Sending inside the exact window avoids disputes."
            }
        ]
    },
    {
        "slug": "waste-management",
        "vendor_name": "Waste Management (WM)",
        "category": "Commercial Dumpster & Hauling",
        "vertical_id": "property_mgmt",
        "typical_term": "36 months",
        "typical_auto_renew": "Typically auto-renews for successive 12- to 36-month terms if written notice is missed.",
        "typical_notice_window": "At least 90 days, not more than 180 days prior to expiration (for terms 12+ months; at least 30 days for <12 months)",
        "cancellation_method": "Written notice via Certified Mail to the WM district office listed on the Service Agreement",
        "risk_level": "High",
        "summary": "Commercial Waste Management agreements frequently include both a 90–180 day non-renewal window and liquidated damages equal to 6 months of average billing. Property managers and restaurants should calendar the exact window months in advance.",
        "watch_outs": [
            "Strict 'between 90 and 180 days' notice window—notices sent too late (or sometimes too early) can be rejected.",
            "Liquidated damages commonly equal to the average of your last 6 monthly invoices multiplied by 6 (or by the exact remaining months if fewer than 6 months remain).",
            "Fuel, environmental, and administrative surcharges that increase total monthly spend over time."
        ],
        "steps": [
            "Review your WM Service Agreement to confirm the exact start date, term length, and notice window.",
            "Send your written Notice of Non-Renewal via Certified Mail (Return Receipt Requested) strictly inside the stated window.",
            "Include your WM Customer ID, service site address, and container sizes.",
            "Request written confirmation of container removal date and verify whether a container removal fee applies."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Waste Management – Commercial Customer Service / District Office\n"
            "Customer ID: [Your WM Customer ID]\n"
            "Service Address: [Property / Business Address]\n\n"
            "Re: Formal Notice of Non-Renewal\n\n"
            "In accordance with our Service Agreement, [Your Business Name] hereby provides formal written notice of non-renewal effective at the end of our current term on [Expiration Date].\n\n"
            "Please confirm receipt of this non-renewal notice in writing to [Your Email Address] and coordinate container removal.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I cancel Waste Management through the online portal?",
                "a": "While you can submit support tickets online, most commercial WM agreements legally require written notice sent by Certified Mail to stop an evergreen renewal."
            }
        ]
    },
    {
        "slug": "republic-services",
        "vendor_name": "Republic Services",
        "category": "Commercial Waste & Recycling",
        "vertical_id": "property_mgmt",
        "typical_term": "36 months",
        "typical_auto_renew": "Commonly auto-renews for 12–36 months unless written non-renewal notice is sent on time.",
        "typical_notice_window": "At least 60 days, not more than 180 days prior to expiration (via Certified Mail)",
        "cancellation_method": "Written notice via Certified Mail to the local Republic Services division address",
        "risk_level": "High",
        "summary": "Republic Services commercial hauling contracts often carry multi-year auto-renewals, annual rate escalators, and early termination liquidated damages. Sending certified notice inside your window is the cleanest exit.",
        "watch_outs": [
            "Narrow notice window (at least 60 days, and not more than 180 days prior to term end via Certified Mail).",
            "Standard liquidated damages equal to the average of the last 6 monthly invoices multiplied by the lesser of 6 months or the number of months remaining in the term.",
            "Right-of-first-refusal clauses in certain commercial agreements requiring you to share competing bids.",
            "Container removal and administrative closeout fees."
        ],
        "steps": [
            "Locate your signed Customer Service Agreement and check for any Right of First Refusal clause.",
            "Verify the exact expiration date (including any prior auto-renewals).",
            "Mail your signed Notice of Non-Renewal via Certified Mail with Return Receipt Requested.",
            "Confirm final pickup and dumpster removal date in writing."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Republic Services – Local Division Office\n"
            "Account Number: [Your Account #]\n"
            "Service Location: [Your Property / Business Address]\n\n"
            "Re: Notice of Non-Renewal of Customer Service Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Customer Service Agreement upon the expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] and schedule container removal.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "What is a Right of First Refusal clause in a waste contract?",
                "a": "Some commercial waste contracts require you to notify your current hauler of a competing written offer and give them a chance to match it before switching. Check your PDF carefully."
            }
        ]
    },
    {
        "slug": "pitney-bowes",
        "vendor_name": "Pitney Bowes",
        "category": "Postage Meter & Mailing Leases",
        "vertical_id": "law_offices",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Often transitions into automatic 12-month renewal terms if notice isn't received before the cutoff.",
        "typical_notice_window": "30 to 120 days prior to lease expiration",
        "cancellation_method": "Written notice / online portal cancellation case (My Account) + physical equipment return via approved carrier (RMA)",
        "risk_level": "High",
        "summary": "Law offices, CPA firms, and medical offices frequently overlook postage meter leases that auto-renew for another full year even when the machine is barely used. Equipment must also be returned promptly to stop billing.",
        "watch_outs": [
            "Lease agreements are often non-cancelable during the initial term and auto-renew annually if notice is missed.",
            "Even after giving notice, billing can continue if the meter isn't physically returned with proof of delivery.",
            "Property tax, ValueMAX insurance, and ink/supply auto-shipments may be billed separately."
        ],
        "steps": [
            "Check your Pitney Bowes Lease Agreement for the exact maturity date and non-renewal notice period (commonly 30–120 days).",
            "Submit written notice of non-renewal (Certified Mail + online account ticket) and request a Return Merchandise Authorization (RMA).",
            "Cancel any linked ink/supply auto-ship plans or ValueMAX add-ons in the same notice.",
            "Ship the equipment back using trackable insured shipping and keep the delivery confirmation permanently."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Pitney Bowes Global Financial Services – Lease End Department\n"
            "Lease / Account Number: [Your Lease #]\n"
            "Equipment Serial Number: [Meter Serial #]\n\n"
            "Re: Notice of Lease Non-Renewal & Equipment Return Request\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew Lease #[Your Lease #] upon its maturity date of [Expiration Date].\n\n"
            "Please send written confirmation and equipment return (RMA) instructions to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Does returning the Pitney Bowes meter automatically cancel my lease?",
                "a": "No. You must submit formal non-renewal notice within the lease's notice window AND follow their equipment return authorization (RMA) process."
            }
        ]
    },
    {
        "slug": "konica-minolta",
        "vendor_name": "Konica Minolta (Copier Leases)",
        "category": "Multifunction Printer & Copier Leases",
        "vertical_id": "accounting_cpa",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Copier leases frequently auto-renew for 12-month periods unless written notice is sent to the leasing finance company.",
        "typical_notice_window": "60 to 120 days prior to lease end (up to 150 days on some master lease agreements)",
        "cancellation_method": "Written notice (Certified Mail) to the financing lessor (often a third-party finance company) + separate notice for maintenance",
        "risk_level": "High",
        "summary": "Office copier leases are notorious for splitting into two separate contracts: the hardware finance lease and the dealer maintenance/toner agreement. Missing the 60–90 day window can lock your office into another year of lease payments.",
        "watch_outs": [
            "Two separate contracts: canceling with the local copier dealer does NOT cancel the third-party leasing company (e.g., DLL, GreatAmerica, Wells Fargo, or Konica Minolta Premier Finance).",
            "Strict 'letter of intent' window (often 60–120 days before maturity) to return equipment.",
            "Return shipping costs and end-of-lease inspection charges if the machine isn't returned to the designated warehouse."
        ],
        "steps": [
            "Identify BOTH the hardware finance lessor and the local service/maintenance vendor on your invoices.",
            "Check the exact 'End of Term Notice' window on the finance lease (commonly 60–120 days prior, up to 150 days on some master leases).",
            "Send separate written Non-Renewal / Letter of Intent notices via Certified Mail to BOTH the finance company and the service dealer.",
            "Request written return shipping instructions and keep the signed Bill of Lading when the copier is picked up."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: [Leasing Finance Company Name / Konica Minolta Premier Finance]\n"
            "Lease Agreement Number: [Your Lease #]\n"
            "Equipment Model & Serial #: [Model & Serial #]\n\n"
            "Re: Formal Letter of Intent – Non-Renewal & Equipment Return\n\n"
            "Pursuant to our Equipment Lease Agreement #[Your Lease #], [Your Business Name] hereby provides formal written notice of our intent NOT to renew the lease upon expiration on [Expiration Date] and to return the equipment.\n\n"
            "Please provide written confirmation and return shipping instructions to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Why am I still being billed after telling my copier salesperson I'm canceling?",
                "a": "Copier hardware is usually financed through a separate leasing bank. You must send formal written notice directly to the finance company listed on the lease agreement."
            }
        ]
    },
    {
        "slug": "adt-commercial",
        "vendor_name": "ADT Commercial / Everon",
        "category": "Business Alarm & Security Monitoring",
        "vertical_id": "property_mgmt",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Commercial alarm monitoring contracts often auto-renew annually (or for multi-year terms) if written notice isn't sent.",
        "typical_notice_window": "30 to 60 days prior to expiration",
        "cancellation_method": "Written notice (Certified Mail recommended) + account verification",
        "risk_level": "High",
        "summary": "Commercial security and fire-alarm monitoring agreements typically renew automatically and carry steep buyouts (often 75%–90% of remaining months) if canceled mid-term. Always verify your exact renewal date before switching providers.",
        "watch_outs": [
            "High early termination buyouts (often 75%–90% of remaining contract value) if canceled before the term ends.",
            "Separate contracts for burglar alarm monitoring, fire panel inspection, and camera/access control.",
            "Proprietary panels or communicator locks that may require hardware replacement when switching."
        ],
        "steps": [
            "Pull your signed Commercial Alarm Services Agreement and check the initial term and renewal clause.",
            "Verify whether fire monitoring and intrusion monitoring are on separate schedules.",
            "Send written Notice of Non-Renewal at least 45–60 days before expiration via Certified Mail and keep confirmation.",
            "Coordinate cutover with your new monitoring provider before the termination date to avoid a lapse in insurance compliance."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: ADT Commercial / Everon – Contract Administration\n"
            "Account / Site Number: [Your Account #]\n"
            "Monitored Location: [Your Business Address]\n\n"
            "Re: Notice of Non-Renewal – Commercial Security Services Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Commercial Services Agreement for Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and final billing date in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I cancel ADT Commercial over the phone?",
                "a": "Commercial agreements almost always require written notice to legally stop an auto-renewal. Always back up any phone call with Certified Mail or written confirmation."
            }
        ]
    },
    {
        "slug": "toast",
        "vendor_name": "Toast POS",
        "category": "Restaurant Point-of-Sale & Software",
        "vertical_id": "restaurants",
        "typical_term": "24 to 36 months",
        "typical_auto_renew": "SaaS subscriptions commonly auto-renew for successive 12-month periods unless canceled before the notice cutoff.",
        "typical_notice_window": "At least 30 days prior to the end of the current term",
        "cancellation_method": "Written notice via Toast Support / designated notice email in your Merchant Agreement",
        "risk_level": "Medium",
        "summary": "Independent restaurants using Toast POS often face multi-year SaaS commitments, hardware financing balances, and automatic 12-month renewals across add-on modules (online ordering, loyalty, payroll).",
        "watch_outs": [
            "Add-on modules added later can sometimes carry separate renewal dates or co-term rules.",
            "Early termination before the initial 24–36 month term ends typically triggers remaining SaaS fees.",
            "Payment processing hardware is proprietary to Toast and cannot be reused with another processor."
        ],
        "steps": [
            "Download your Toast Merchant Agreement and Order Form(s) from your Toast Web portal.",
            "Check the expiration date of your primary POS subscription AND any add-on modules.",
            "Submit written non-renewal notice at least 30–45 days before expiration and request a written ticket confirmation.",
            "Export your menu, customer loyalty list, and historical sales reports before your termination date."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Toast, Inc. – Account Management & Legal Notices\n"
            "Restaurant Name & Location: [Your Restaurant Name & Address]\n"
            "Toast Account / GUID: [Your Account ID]\n\n"
            "Re: Formal Notice of Non-Renewal – Toast Merchant Agreement\n\n"
            "Please accept this written notice that [Your Restaurant Name] elects not to renew our Toast Merchant Agreement and associated software subscriptions upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] along with final billing details.\n\n"
            "Sincerely,\n"
            "[Your Name], [Owner / GM]"
        ),
        "faqs": [
            {
                "q": "When do I need to notify Toast to avoid auto-renewal?",
                "a": "Most Toast agreements require written notice at least 30 days before the end of your current term, though you should always confirm your exact Order Form."
            }
        ]
    },
    {
        "slug": "mindbody",
        "vendor_name": "Mindbody",
        "category": "Salon, Spa & Fitness Studio Software",
        "vertical_id": "salons_spas",
        "typical_term": "12 months",
        "typical_auto_renew": "Annual subscriptions typically auto-renew for another 12 months unless notice is submitted in time.",
        "typical_notice_window": "At least 30 days prior to renewal date",
        "cancellation_method": "Written cancellation request through Mindbody Support / account owner verification",
        "risk_level": "Medium",
        "summary": "Salons, spas, and boutique gyms frequently get caught by Mindbody's 30-day advance cancellation notice and data-migration lead times. Planning your exit 60 days ahead protects your client and autopay records.",
        "watch_outs": [
            "Missing the 30-day notice window often triggers an extra billing cycle or full annual renewal.",
            "Exporting client credit card tokens (PCI data migration) to a new platform requires advance coordination.",
            "Branded mobile apps and ClassPass/marketing add-ons may need to be canceled separately."
        ],
        "steps": [
            "Check your Mindbody billing dashboard and original Order Form for your exact renewal date.",
            "Submit your written non-renewal request from the registered Account Owner email at least 35–45 days before renewal.",
            "Request written confirmation with a cancellation ticket number.",
            "Initiate client list and payment-token export before your account closes."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Mindbody Support / Account Cancellations\n"
            "Business Name: [Your Studio / Salon Name]\n"
            "Site ID: [Your Mindbody Site ID]\n\n"
            "Re: Written Notice of Non-Renewal & Subscription Cancellation\n\n"
            "As the authorized account owner, I am providing written notice that [Your Studio Name] elects not to renew our Mindbody subscription (Site ID: [Site ID]) upon completion of our current term on [Expiration Date].\n\n"
            "Please confirm receipt and provide our final billing date in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], Owner"
        ),
        "faqs": [
            {
                "q": "How much notice does Mindbody require to cancel?",
                "a": "Mindbody generally requires at least 30 days' written notice from the account owner prior to the next renewal or billing date."
            }
        ]
    },
    {
        "slug": "henry-schein",
        "vendor_name": "Henry Schein / Dentrix",
        "category": "Dental Software & Equipment Service",
        "vertical_id": "dental_medical",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Software support plans (Customer Service Plans) and eServices commonly auto-renew annually.",
        "typical_notice_window": "60 to 90 days prior to renewal date (commonly 60 days on standard support agreements)",
        "cancellation_method": "Written notice via email or Certified Mail per your Customer Service Plan / eServices terms",
        "risk_level": "Medium",
        "summary": "Dental practices often carry multiple overlapping Henry Schein One agreements—Dentrix support, eClaims, eReminders, and equipment maintenance—each with its own renewal window.",
        "watch_outs": [
            "Core Dentrix support and add-on eServices (patient reminders, online booking, eClaims) can have separate renewal dates.",
            "Annual support plan increases that take effect automatically upon renewal.",
            "Data export and migration planning if switching Practice Management Systems."
        ],
        "steps": [
            "List every active Henry Schein One / Dentrix subscription and equipment maintenance plan.",
            "Check each Order Form for its exact notice cutoff (commonly 60–90 days).",
            "Send written non-renewal notice citing your practice account number and each specific module.",
            "Request written confirmation so individual eServices don't keep billing after core cancellation."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Henry Schein One / Dentrix Customer Support & Billing\n"
            "Practice Name: [Your Dental Clinic Name]\n"
            "Customer / Account ID: [Your Account ID]\n\n"
            "Re: Notice of Non-Renewal – Support & eServices Agreements\n\n"
            "Please accept this written notice that [Your Dental Clinic Name] elects not to renew our [Dentrix Support Plan / eServices modules] effective at the end of our current term on [Expiration Date].\n\n"
            "Please confirm receipt and itemized cancellation of all associated modules in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Practice Manager / DDS]"
        ),
        "faqs": [
            {
                "q": "Do Dentrix eServices cancel automatically if I cancel my main support plan?",
                "a": "Not always. List every active add-on module explicitly in your written non-renewal notice and ask for itemized confirmation."
            }
        ]
    },
    {
        "slug": "otis-elevator",
        "vendor_name": "Otis Elevator",
        "category": "Commercial Elevator Maintenance",
        "vertical_id": "property_mgmt",
        "typical_term": "60 months (5 years)",
        "typical_auto_renew": "Elevator maintenance contracts are famous for 5-year evergreen auto-renewals if the 90-day window is missed.",
        "typical_notice_window": "90 to 180 days prior to expiration (commonly 90–120 days; varies by executed agreement)",
        "cancellation_method": "Written notice via Certified Mail (Return Receipt Requested) to the Otis office specified in the contract",
        "risk_level": "High",
        "summary": "Commercial elevator maintenance agreements are one of the costliest evergreen traps in property management—missing a 90-day notice window can lock a building into another 5-year contract worth tens of thousands of dollars.",
        "watch_outs": [
            "Full 5-year (60-month) automatic renewal terms if notice arrives after the 90-day cutoff.",
            "Annual labor/material price escalation clauses (often 4%–8% per year).",
            "Strict requirement for Certified Mail sent to a specific regional or legal notice address."
        ],
        "steps": [
            "Pull the original executed Elevator Maintenance Agreement (and confirm whether a prior 5-year auto-renewal already occurred).",
            "Calendar a hard reminder 150 days before expiration so you have time to collect competing bids.",
            "Send formal Notice of Non-Renewal via Certified Mail (Return Receipt Requested) inside the 90–120 day window.",
            "Verify state/municipal elevator inspection compliance continuity during vendor transition."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Otis Elevator Company – Branch Manager & Contract Administration\n"
            "Contract / Machine Number(s): [Contract # / Elevator IDs]\n"
            "Building Address: [Property Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Elevator Maintenance Agreement\n\n"
            "Pursuant to our Maintenance Agreement, [Property Owner / Management Company] hereby provides timely written notice of non-renewal effective upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt of this notice in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Property Manager / Owner]"
        ),
        "faqs": [
            {
                "q": "How long do commercial elevator contracts typically auto-renew for?",
                "a": "Many OEM elevator maintenance agreements auto-renew for an additional 5 years (60 months) unless written notice is received inside the 90–120 day (or 90–180 day) window before expiration."
            }
        ]
    },
    {
        "slug": "iron-mountain",
        "vendor_name": "Iron Mountain",
        "category": "Document Storage & Shredding",
        "vertical_id": "law_offices",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Storage and shredding schedules commonly auto-renew annually unless written notice is sent in advance.",
        "typical_notice_window": "At least 30 days prior to expiration (up to 90 days on some enterprise schedules)",
        "cancellation_method": "Written notice via Certified Mail / designated legal notice address",
        "risk_level": "High",
        "summary": "Law offices, clinics, and accounting firms often discover that canceling Iron Mountain storage requires not only timely written notice, but also budgeting for permanent withdrawal (box retrieval) fees.",
        "watch_outs": [
            "Permanent withdrawal / box retrieval fees per carton when moving physical records out.",
            "Separate schedules for off-site carton storage vs. recurring shredding bins.",
            "Automatic annual storage rate escalations."
        ],
        "steps": [
            "Review your Master Customer Agreement and active Service Schedules for notice windows and permanent withdrawal fee schedules.",
            "Request a complete box inventory report so you know exact retrieval or destruction costs.",
            "Send written Notice of Non-Renewal via Certified Mail at least 30 days prior to expiration (or up to 90 days on enterprise schedules).",
            "Obtain Certificates of Destruction (if shredding) or signed transfer manifests (if retrieving boxes)."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Certified Mail – Return Receipt Requested\n\n"
            "To: Iron Mountain Information Management – Contract Administration\n"
            "Customer ID: [Your Customer ID]\n"
            "Business Name: [Your Firm / Business Name]\n\n"
            "Re: Formal Notice of Non-Renewal\n\n"
            "Please accept this letter as formal written notice that [Your Firm Name] elects not to renew our Service Agreement / Schedule under Customer ID [Your Customer ID] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and provide account closeout procedures in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Why does Iron Mountain charge fees when I cancel box storage?",
                "a": "Most off-site records storage contracts include per-box permanent withdrawal or destruction fees in the original fee schedule. Check your PDF before initiating closeout."
            }
        ]
    },
    {
        "slug": "kaseya",
        "vendor_name": "Kaseya / Datto",
        "category": "MSP & IT Platform Agreements",
        "vertical_id": "msp_it",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Multi-year MSP platform contracts frequently auto-renew for full 12- or 36-month terms if the notice cutoff is missed.",
        "typical_notice_window": "At least 30 days prior to the end of the Committed Service Term (check your Order Form)",
        "cancellation_method": "Written non-renewal notice via KaseyaOne portal ticket AND written notice per Master Agreement",
        "risk_level": "High",
        "summary": "MSPs and IT service providers frequently manage multiple Kaseya/Datto modules (RMM, PSA, Backup, IT Glue) with staggered renewal dates and strict 30-day advance notice cutoffs.",
        "watch_outs": [
            "Co-terming or adding seats mid-contract can sometimes reset or extend the renewal term.",
            "Separate SKU renewal dates across Datto, IT Glue, Autotask, and VSA.",
            "Strict requirement to submit non-renewal via the exact designated portal/email before the cutoff."
        ],
        "steps": [
            "Review every active Kaseya/Datto SKU and Order Form for its individual renewal date.",
            "Submit written non-renewal notice both through KaseyaOne's digital auto-renewal opt-out / support portal AND to the legal notice address in your Master Agreement at least 30 days (ideally 45 days) before expiration.",
            "Save timestamped screenshots and confirmation emails of every non-renewal ticket.",
            "Verify final invoice accuracy and disable autopay once confirmed closed."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Kaseya US LLC – Account Management & Legal Notices\n"
            "Company Name: [Your MSP Name]\n"
            "Account / Order Form #: [Your Order Form #]\n\n"
            "Re: Formal Notice of Non-Renewal\n\n"
            "Pursuant to our Master Agreement and Order Form #[Your Order Form #], [Your MSP Name] hereby provides formal written notice of non-renewal for the following subscriptions: [List SKUs/Modules], effective upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt of this non-renewal notice in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Does adding a new Kaseya module extend my existing renewal date?",
                "a": "Some Kaseya order forms co-term or extend existing subscriptions when new modules are added. Always inspect the renewal language on every new order form."
            }
        ]
    },
    {
        "slug": "servicetitan",
        "vendor_name": "ServiceTitan",
        "category": "HVAC, Plumbing & Home Services Software",
        "vertical_id": "home_services",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Typically auto-renews for successive 12-month periods with annual price escalators unless notice is sent on time.",
        "typical_notice_window": "At least 30 days prior to expiration (check Order Form; renewal notices often sent 90 days prior)",
        "cancellation_method": "Written notice sent to the designated legal/notices email specified in your Order Form",
        "risk_level": "Medium",
        "summary": "HVAC, plumbing, and electrical contractors pay significant monthly per-technician fees on ServiceTitan. Catching the 30-day notice cutoff (and checking any 90-day renewal notices) lets you renegotiate technician minimums or switch cleanly.",
        "watch_outs": [
            "Minimum technician seat commitments that stay locked in for the full renewal cycle.",
            "Annual subscription price uplifts (often 5%–10%) upon auto-renewal.",
            "Add-ons like Marketing Pro, Phones Pro, or Fleet Pro may have separate commitments."
        ],
        "steps": [
            "Locate your signed ServiceTitan Order Form and Master Subscription Agreement.",
            "Check your exact renewal date and required advance notice period (typically at least 30 days; check your Order Form).",
            "Send written non-renewal notice to the official notices email listed in your agreement (and copy your CSM).",
            "Export customer history, job records, and active membership lists before the final day."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: ServiceTitan, Inc. – Legal Notices & Account Management\n"
            "Company Name: [Your Trades Company Name]\n"
            "Account ID: [Your Account ID]\n\n"
            "Re: Formal Notice of Non-Renewal – ServiceTitan Subscription\n\n"
            "Please accept this written notice that [Your Trades Company Name] elects not to renew our ServiceTitan Subscription Agreement and associated add-ons upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Owner / Operations Manager]"
        ),
        "faqs": [
            {
                "q": "Can I reduce my ServiceTitan technician seats mid-contract?",
                "a": "Most ServiceTitan agreements lock in a minimum seat count for the duration of the term. Your best leverage to adjust seat minimums is during the 30-to-90 day pre-renewal window."
            }
        ]
    },
    # -------------------------------------------------------------------------
    # Canadian High-Intent SMB Vendor Cancellation Guides (17 Guides)
    # -------------------------------------------------------------------------
    {
        "slug": "rogers-business",
        "vendor_name": "Rogers Business",
        "category": "Canadian Business Telecom, Internet & VoIP",
        "vertical_id": "msp_it",
        "typical_term": "24 to 36 months",
        "typical_auto_renew": "Business wireline, fiber, and phone bundles often auto-renew or jump to high month-to-month rack rates if not renegotiated or canceled in writing.",
        "typical_notice_window": "60 days prior to expiration for fixed-term agreements (30 days for month-to-month)",
        "cancellation_method": "Written notice via Rogers Business Support / Account Manager + port-out coordination",
        "risk_level": "High",
        "summary": "Canadian businesses on Rogers Business fiber, internet, mobility, or VoIP bundles frequently face steep early cancellation fees (ECFs) and automatic rate increases at contract maturity. Coordinating your written notice and number port-out avoids service drops and extra billing cycles.",
        "watch_outs": [
            "Early Cancellation Fees (ECFs) on multi-year fiber or business internet contracts can equal 50%–100% of remaining monthly fees.",
            "Canceling a phone line before porting your business numbers to a new carrier can permanently lose your published phone numbers.",
            "Separate expiration dates for Business Internet vs. Business Mobility vs. Business Phone add-ons.",
            "Modem/router equipment must be returned promptly to avoid unreturned hardware charges."
        ],
        "steps": [
            "Review your Rogers Business Service Agreement and latest invoice to confirm the exact end date for each service (Internet, Mobility, VoIP).",
            "If switching phone providers, initiate the number port-out with your new carrier FIRST before canceling the Rogers voice lines.",
            "Submit written Notice of Non-Renewal / Cancellation at least 60 days before expiration for fixed-term agreements (30 days for month-to-month) and save your interaction/case ID.",
            "Return all Rogers-owned modems or gateways via tracked courier/drop-off and keep the serial number return receipt."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Rogers Business – Account Management & Cancellations\n"
            "Account Number: [Your Rogers Business Account #]\n"
            "Business Name & Service Address: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Rogers Business Services\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Rogers Business [Internet / Phone / Mobility] service agreement under Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] along with equipment return instructions and final billing date.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Should I cancel Rogers Business phone before porting my number?",
                "a": "Never cancel first. Keep the line active until your new provider completes the number port; canceling early can release your business number."
            },
            {
                "q": "Does Rogers Business charge early termination fees on 3-year fiber contracts?",
                "a": "Yes. Multi-year Canadian commercial telecom agreements typically carry liquidated damages or early cancellation fees if terminated before maturity."
            }
        ]
    },
    {
        "slug": "bell-business",
        "vendor_name": "Bell Business (Bell Canada)",
        "category": "Canadian Business Telecom, Internet & VoIP",
        "vertical_id": "msp_it",
        "typical_term": "36 months",
        "typical_auto_renew": "Many Bell Business fiber and Total Connect agreements auto-renew for successive 12–36 month periods or revert to much higher standard tariff rates.",
        "typical_notice_window": "30 to 60 days prior to expiration (30 days for month-to-month)",
        "cancellation_method": "Written non-renewal notice to Bell Business Account Management / designated legal notice address",
        "risk_level": "High",
        "summary": "Bell Canada commercial fiber, Total Connect VoIP, and business mobility contracts often carry 36-month commitments with strict written notice windows and early termination charges. Tracking your exact contract end date gives you leverage to renegotiate or switch cleanly.",
        "watch_outs": [
            "Liquidated damages on early cancellation of Bell Business Fiber or Total Connect seats.",
            "Separate service schedules for internet circuits, static IPs, VoIP handsets, and mobility lines.",
            "Unreturned Bell Business modems, switches, or VoIP handsets billed at full replacement cost."
        ],
        "steps": [
            "Pull your Bell Business Master Services Agreement and individual Service Schedules to verify exact maturity dates.",
            "Coordinate any telephone number port-outs with your new carrier before disconnecting Bell voice lines.",
            "Send written Notice of Non-Renewal at least 45–60 days before the term ends and obtain a written Bell reference number.",
            "Return all leased Bell hardware with tracking and check the next 1–2 billing cycles for residual charges."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Bell Canada – Bell Business Customer Care & Contract Administration\n"
            "Account / Billing Number: [Your Bell Account #]\n"
            "Business Name & Address: [Your Business Name & Service Address]\n\n"
            "Re: Written Notice of Non-Renewal – Bell Business Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Bell Business service schedule(s) under Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please send written confirmation, hardware return instructions, and final invoice details to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "How much notice does Bell Business require to avoid auto-renewal?",
                "a": "Most Bell Business commercial agreements require 30 to 60 days' written notice prior to the end of the term. Check your signed Service Schedule for the exact cutoff."
            }
        ]
    },
    {
        "slug": "telus-business",
        "vendor_name": "TELUS Business",
        "category": "Canadian Business Telecom, Internet & VoIP",
        "vertical_id": "msp_it",
        "typical_term": "24 to 36 months",
        "typical_auto_renew": "Business Connect, PureFibre, and commercial mobility plans frequently auto-renew or step up to full non-discounted rates upon expiration.",
        "typical_notice_window": "At least 30 days prior to expiration",
        "cancellation_method": "Written notice via TELUS Business support / Account Manager (with port-out coordination for voice)",
        "risk_level": "Medium",
        "summary": "TELUS Business agreements across Western Canada and Ontario often bundle PureFibre internet, TELUS Business Connect VoIP, and mobile devices under staggered end dates. Reviewing every schedule 60 days early prevents unwanted renewals and device balance surprises.",
        "watch_outs": [
            "Remaining device financing or Easy Payment balances become due immediately upon early cancellation.",
            "TELUS Business Connect (powered by RingCentral) may have a separate renewal cycle from your internet circuit.",
            "Promotional multi-year credits expire automatically if not renewed or canceled on time."
        ],
        "steps": [
            "Check your TELUS Business portal and original Service Agreement for each service's exact end date.",
            "Port any active phone numbers to your new carrier before requesting cancellation.",
            "Submit written non-renewal notice at least 30 days (ideally 45 days) before expiration and record your confirmation number.",
            "Return any TELUS-owned modems or network hardware via the provided return shipping label."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: TELUS Business – Account Management & Cancellations\n"
            "Account Number: [Your TELUS Account #]\n"
            "Business Name & Address: [Your Business Name & Address]\n\n"
            "Re: Notice of Non-Renewal – TELUS Business Services\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our TELUS Business services under Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and provide hardware return instructions in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Are TELUS Business Internet and TELUS Business Connect canceled together?",
                "a": "Often they sit on separate service schedules. Specify every account and service ID explicitly in your written non-renewal notice."
            }
        ]
    },
    {
        "slug": "ringcentral-canada",
        "vendor_name": "RingCentral Canada",
        "category": "Canadian Business Telecom, Internet & VoIP",
        "vertical_id": "msp_it",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Notorious for automatic 12- to 36-month renewals if written notice is not submitted at least 30 days prior to expiration.",
        "typical_notice_window": "At least 30 days prior to renewal date (up to 60 days on some enterprise agreements)",
        "cancellation_method": "Written notice via RingCentral Account Support / designated legal notice email before the cutoff",
        "risk_level": "High",
        "summary": "Small offices across Canada using RingCentral VoIP frequently get locked into another full multi-year commitment by missing the 30-day advance notice window. Always confirm your renewal cutoff and port out your phone numbers before canceling.",
        "watch_outs": [
            "Strict 30-day (sometimes 60-day) advance written notice window—missing by 1 day can renew the entire multi-year term.",
            "Phone number porting takes 7–14 business days; do not cancel the account until porting completes.",
            "Leased desk phones or add-on fax/toll-free numbers may carry separate charges."
        ],
        "steps": [
            "Check your RingCentral Admin Portal and signed Order Form for the exact Contract End Date and notice requirement.",
            "Submit written non-renewal notice at least 45 days before expiration and request written confirmation with a ticket ID.",
            "Initiate porting of all business and toll-free numbers to your new VoIP provider before the termination date.",
            "Verify final invoice and removal of recurring credit card billing once porting completes."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: RingCentral, Inc. – Account Cancellations & Legal Notices\n"
            "Account / Main Company Number: [Your RingCentral Account # / Phone #]\n"
            "Company Name: [Your Business Name]\n\n"
            "Re: Formal Notice of Non-Renewal – RingCentral Agreement\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our RingCentral subscription and associated lines upon expiration of the current term on [Expiration Date].\n\n"
            "Please keep our numbers active solely to complete outbound porting and confirm non-renewal in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I cancel RingCentral Canada mid-term without penalty?",
                "a": "Usually no—multi-year RingCentral agreements typically require paying the remaining balance of the term unless you cancel cleanly at renewal with timely notice."
            }
        ]
    },
    {
        "slug": "moneris",
        "vendor_name": "Moneris",
        "category": "Canadian Payment Processing & POS",
        "vertical_id": "restaurants",
        "typical_term": "36 months",
        "typical_auto_renew": "Merchant processing agreements commonly auto-renew for successive 12- to 36-month terms unless written notice is received on time.",
        "typical_notice_window": "At least 45 calendar days prior to expiration (70-day penalty-free window after fee-increase notices under the Canadian Payment Card Code of Conduct)",
        "cancellation_method": "Written notice to Moneris Merchant Services + physical return of rented POS terminals",
        "risk_level": "High",
        "summary": "As Canada's largest payment processor, Moneris is used by thousands of clinics, restaurants, and retail shops. Missing the 45-day non-renewal window—or forgetting to return rented terminals—can trigger early termination fees and steep unreturned-equipment charges.",
        "watch_outs": [
            "Under Canada's updated Code of Conduct for the Payment Card Industry, certain fee increases give you a 70-calendar-day right to cancel without penalty—watch your merchant statements for rate-change notices.",
            "Early termination fees can apply per merchant ID (MID) if canceled before the 3-year term matures.",
            "Rented debit/credit terminals must be returned via Moneris's RMA process to stop monthly terminal rental fees and avoid $300–$800+ non-return charges."
        ],
        "steps": [
            "Locate your Moneris Merchant Agreement and confirm your Merchant ID (MID), start date, and notice window.",
            "Check recent Moneris statements for any rate-increase notice (which may allow penalty-free cancellation under the Canadian Payment Card Code of Conduct).",
            "Send written Notice of Non-Renewal / Account Closure well ahead of your cutoff and request a Return Authorization for all rented terminals.",
            "Ship terminals back with tracked delivery, save the receipt, and verify your final merchant statement shows a $0 balance."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Moneris Solutions Corporation – Merchant Account Closures\n"
            "Merchant ID (MID): [Your Moneris MID]\n"
            "Business Legal / DBA Name: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal & Account Closure\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Moneris Merchant Agreement (MID: [Your MID]) upon expiration on [Expiration Date].\n\n"
            "Please send written confirmation of account closure and terminal return (RMA) instructions to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Owner / Authorized Signatory]"
        ),
        "faqs": [
            {
                "q": "Can I cancel Moneris without penalty if they raise my processing rates?",
                "a": "Under Canada's updated Code of Conduct for the Payment Card Industry (and Moneris's Merchant Agreement), merchants generally have 70 calendar days after receiving notice of a fee increase or new fee to cancel without early termination penalty. Check your statement notices carefully."
            }
        ]
    },
    {
        "slug": "global-payments-canada",
        "vendor_name": "Global Payments Canada",
        "category": "Canadian Payment Processing & POS",
        "vertical_id": "restaurants",
        "typical_term": "36 months",
        "typical_auto_renew": "Standard commercial merchant agreements often auto-renew for successive 1- to 3-year terms unless written notice is sent in advance.",
        "typical_notice_window": "30 to 90 days prior to expiration (varies by Merchant Agreement)",
        "cancellation_method": "Written notice via email/Certified Mail to Global Payments Canada + terminal return",
        "risk_level": "High",
        "summary": "Global Payments Canada merchant agreements frequently pair 3-year processing terms with automatic renewals and separate hardware rental schedules. Sending written non-renewal notice inside your 30–90 day window protects you from another multi-year lock-in.",
        "watch_outs": [
            "Early termination / liquidated damages fees if closed outside the renewal window (unless triggered by an unaccepted fee increase—Canada's updated Payment Card Code of Conduct gives merchants 70 calendar days to cancel without penalty after a fee-increase notice).",
            "Separate hardware lease or rental contract that continues billing if equipment is not returned with tracking.",
            "Monthly PCI non-compliance or statement fees continuing if account closure isn't confirmed in writing."
        ],
        "steps": [
            "Review your Global Payments Merchant Application & Terms for the exact expiration date and notice period.",
            "Submit written Notice of Non-Renewal inside your agreement's 30–90 day notice window before maturity and request a written closure reference number.",
            "Return all leased/rented POS terminals using tracked shipping and keep proof of delivery.",
            "Monitor your business bank account for 60 days post-closure to confirm monthly debits have stopped."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Global Payments Direct, Inc. (Canada) – Merchant Cancellations\n"
            "Merchant ID (MID): [Your Merchant ID]\n"
            "Business Name: [Your Business Name & Address]\n\n"
            "Re: Written Notice of Non-Renewal – Merchant Processing Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Merchant Agreement (MID: [Your MID]) upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and provide terminal return instructions in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Does closing my Global Payments merchant account cancel my terminal lease?",
                "a": "Not if the terminal was financed through a separate leasing company. Check whether your hardware is rented from Global Payments or leased via a third-party lessor."
            }
        ]
    },
    {
        "slug": "clover-canada",
        "vendor_name": "Clover Canada (Fiserv)",
        "category": "Canadian Payment Processing & POS",
        "vertical_id": "restaurants",
        "typical_term": "36 to 48 months",
        "typical_auto_renew": "Merchant processing and Clover SaaS plans commonly auto-renew annually; bundled third-party hardware leases are typically non-cancelable during the initial term.",
        "typical_notice_window": "30 to 60 days prior to expiration",
        "cancellation_method": "Written notice to your ISO/Fiserv merchant processor AND separate notice to any hardware leasing company",
        "risk_level": "High",
        "summary": "Canadian restaurants, salons, and retail shops using Clover often discover they signed two separate agreements: a Fiserv/ISO merchant processing contract and a 36–48 month non-cancelable Clover hardware lease.",
        "watch_outs": [
            "Clover hardware is frequently locked to the specific processor/ISO that sold it and cannot simply be reprogrammed for a new processor.",
            "Third-party equipment leases (e.g., First Data Global Leasing) continue billing even if you cancel payment processing.",
            "Monthly Clover Software / App Market subscriptions must be canceled alongside the merchant account."
        ],
        "steps": [
            "Confirm whether you bought your Clover hardware outright, rented it, or signed a separate 36–48 month equipment lease.",
            "Check both your Merchant Processing Agreement and your Equipment Lease for exact end dates and notice windows.",
            "Send written non-renewal notices to BOTH the payment processor/ISO and the equipment leasing company.",
            "Export your sales, tax, and customer reports from the Clover dashboard before deactivation."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Fiserv / Clover Canada Merchant Services [& Equipment Lessor if applicable]\n"
            "Merchant ID (MID): [Your MID]   |   Lease # (if any): [Lease #]\n"
            "Business Name: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Clover POS & Merchant Account\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Clover software, merchant processing agreement, and associated schedules upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and equipment return instructions in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I reuse my Clover terminal with another Canadian payment processor?",
                "a": "Generally no. Clover hardware is typically encrypted and locked to the original processor/ISO, so plan replacement hardware before switching."
            }
        ]
    },
    {
        "slug": "lightspeed-commerce",
        "vendor_name": "Lightspeed Commerce",
        "category": "Canadian Payment Processing & POS",
        "vertical_id": "restaurants",
        "typical_term": "12 to 24 months",
        "typical_auto_renew": "Annual Lightspeed Retail and Restaurant subscriptions typically auto-renew for another full 12 months unless notice is submitted in time.",
        "typical_notice_window": "At least 30 days prior to next billing / renewal date",
        "cancellation_method": "Written non-renewal request via Lightspeed Support / Account Manager from the account owner",
        "risk_level": "Medium",
        "summary": "Montreal-based Lightspeed powers thousands of Canadian restaurants, golf courses, and retail boutiques. Annual SaaS plans and Lightspeed Payments commitments require advance written notice to prevent automatic 12-month renewals.",
        "watch_outs": [
            "Missing the 30-day renewal window can lock in another full annual SaaS subscription.",
            "Lightspeed Payments rate commitments or subsidized hardware agreements may carry early exit fees if terminated mid-term.",
            "Add-on modules (Accounting, eCom, Loyalty, Advanced Insights) should be listed explicitly in your cancellation notice."
        ],
        "steps": [
            "Check your Lightspeed billing portal and signed Order Form for your exact renewal date and notice period.",
            "Submit written non-renewal notice at least 45 days before expiration and save your support ticket confirmation.",
            "Export your inventory catalog, customer database, gift card balances, and sales history before the final day.",
            "Verify that all Lightspeed Payments and add-on module subscriptions are included in the written closure confirmation."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Lightspeed Commerce Inc. – Account Management & Cancellations\n"
            "Account ID: [Your Lightspeed Account ID]\n"
            "Business Name: [Your Business Name]\n\n"
            "Re: Written Notice of Non-Renewal – Lightspeed Subscription\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Lightspeed POS subscription and all associated add-on modules upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt and final billing date in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Owner / Authorized Contact]"
        ),
        "faqs": [
            {
                "q": "How far ahead should I notify Lightspeed before my annual renewal?",
                "a": "Aim to submit written non-renewal notice at least 35–45 days before your renewal date (most agreements require at least 30 days' prior written notice)."
            }
        ]
    },
    {
        "slug": "gfl-environmental",
        "vendor_name": "GFL Environmental",
        "category": "Canadian Commercial Waste & Uniforms",
        "vertical_id": "property_mgmt",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Commercial hauling contracts frequently auto-renew for successive 36–60 month terms unless written notice is sent inside the exact window.",
        "typical_notice_window": "At least 90 days, not more than 180 days prior to expiration (check your Service Agreement)",
        "cancellation_method": "Written notice via Registered / Certified Mail to the GFL branch and legal notice address on your contract",
        "risk_level": "High",
        "summary": "Headquartered in the GTA and operating across Canada, GFL Environmental commercial waste and recycling contracts commonly feature multi-year evergreen clauses, strict 90–180 day notice windows, and liquidated damages.",
        "watch_outs": [
            "Strict notice window (often 'not more than 180 days and not less than 90 days' prior to expiration).",
            "Liquidated damages commonly equal to 6 months of average monthly service charges for early cancellation.",
            "Environmental, fuel, and administrative surcharges that can increase total monthly billing significantly over the term.",
            "Container removal fees billed upon contract termination."
        ],
        "steps": [
            "Locate your signed GFL Commercial Service Agreement (including any agreements inherited from acquired local haulers).",
            "Confirm the exact expiration date and the earliest/latest dates allowed for your written Notice of Non-Renewal.",
            "Send your signed non-renewal letter via Canada Post Registered Mail (signature required) strictly inside the stated window.",
            "Request written confirmation of final pickup and bin removal date so you can coordinate your replacement hauler."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail – Signature Required\n\n"
            "To: GFL Environmental Inc. – Local Branch Manager & Contract Administration\n"
            "Customer / Account Number: [Your GFL Account #]\n"
            "Service Location: [Your Property / Business Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Commercial Waste Service Agreement\n\n"
            "Pursuant to our Commercial Service Agreement, [Your Business Name] hereby provides timely written notice of non-renewal effective at the end of our current term on [Expiration Date].\n\n"
            "Please confirm receipt of this notice in writing to [Your Email Address] and coordinate container removal.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "My old local waste hauler was bought by GFL—which contract rules apply?",
                "a": "Your original signed agreement usually remains in force unless you signed a new GFL amendment. Check the original notice window and send Registered Mail to both the local GFL branch and head office."
            }
        ]
    },
    {
        "slug": "canadian-linen",
        "vendor_name": "Canadian Linen & Uniform Service (Alsco Canada)",
        "category": "Canadian Commercial Waste & Uniforms",
        "vertical_id": "restaurants",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Standard agreements commonly auto-renew for another full 36–60 month term if written notice is not received in time.",
        "typical_notice_window": "60 to 120 days prior to expiration (commonly 60–90 days; check your Service Agreement)",
        "cancellation_method": "Written notice via Registered / Certified Mail to the local branch and corporate office listed on the agreement",
        "risk_level": "High",
        "summary": "Canadian Linen & Uniform Service (Alsco Canada) supplies uniforms, floor mats, and kitchen linens to Canadian restaurants, auto shops, and clinics under multi-year evergreen agreements with strict written notice windows.",
        "watch_outs": [
            "Full 3- to 5-year automatic renewal if written notice arrives after the cutoff.",
            "Liquidated damages formulas for early exit before term maturity.",
            "Garment and linen replacement charges at contract closeout if returned items are not counted and signed for by the driver."
        ],
        "steps": [
            "Pull your signed Canadian Linen / Alsco Service Agreement to confirm the exact expiration date and notice window.",
            "Send written Notice of Non-Renewal via Canada Post Registered Mail (signature required) inside the required window.",
            "Obtain written confirmation of your final service date.",
            "Count every uniform, towel, and floor mat returned on the final pickup and get a signed driver receipt."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail – Signature Required\n\n"
            "To: Canadian Linen & Uniform Service (Alsco Canada) – Branch Manager & Legal\n"
            "Account Number: [Your Account #]\n"
            "Service Location: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Linen & Uniform Service Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Service Agreement upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] and coordinate final inventory count and pickup.\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Can I cancel Canadian Linen by emailing my sales rep?",
                "a": "Email alone may not satisfy the contract's legal notice clause. Always send formal written notice via Canada Post Registered Mail to the address listed in your agreement."
            }
        ]
    },
    {
        "slug": "ecolab-canada",
        "vendor_name": "Ecolab Canada",
        "category": "Canadian Commercial Waste & Uniforms",
        "vertical_id": "restaurants",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Commercial dishmachine leases, sanitation programs, and pest-elimination agreements frequently auto-renew annually unless canceled in writing.",
        "typical_notice_window": "At least 30 days prior to expiration",
        "cancellation_method": "Written notice to Ecolab Canada Customer Service / Account Rep + scheduled equipment removal",
        "risk_level": "Medium",
        "summary": "Canadian restaurants, hotels, motels, and care facilities rely on Ecolab for dishmachine rentals, chemical dispensers, and pest control—often across separate agreements with automatic renewals and equipment retrieval rules.",
        "watch_outs": [
            "Separate agreements for Dishmachine Lease vs. Chemical Supply vs. Ecolab Pest Elimination.",
            "Dishmachine de-installation and pickup must be scheduled with Ecolab technicians to stop monthly rental billing.",
            "Minimum monthly chemical purchase commitments in some commercial leases."
        ],
        "steps": [
            "Identify every active Ecolab agreement (dishmachine rental, sanitation chemicals, pest control) and its end date.",
            "Send written Notice of Non-Renewal at least 30 days (ideally 45 days) before expiration covering each specific account/agreement number.",
            "Schedule Ecolab's technician for equipment de-installation and pickup, and obtain a signed removal receipt.",
            "Confirm replacement dishmachine installation timing so your kitchen has zero downtime."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Ecolab Co. (Canada) – Contract Administration & Territory Manager\n"
            "Customer / Account Number: [Your Ecolab Account #]\n"
            "Location: [Your Restaurant / Facility Name & Address]\n\n"
            "Re: Notice of Non-Renewal & Equipment Pickup Request\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Ecolab [Dishmachine Rental / Sanitation / Pest Elimination] agreement(s) under Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and schedule equipment removal by contacting [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Does canceling my Ecolab dishmachine rental also cancel Ecolab pest control?",
                "a": "No—dishmachine leases and Ecolab Pest Elimination are typically separate divisions and agreements. Reference each account number explicitly in your notice."
            }
        ]
    },
    {
        "slug": "telus-business-security",
        "vendor_name": "TELUS Business Security (formerly ADT Canada)",
        "category": "Canadian Security & Monitoring",
        "vertical_id": "property_mgmt",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Legacy ADT Canada and TELUS Business Security monitoring agreements commonly auto-renew annually or for multi-year periods if written notice is missed.",
        "typical_notice_window": "At least 30 days prior to expiration (30–60 days on some legacy ADT Canada agreements)",
        "cancellation_method": "Written notice via Registered Mail / TELUS Business Security Cancellations (account verification required)",
        "risk_level": "High",
        "summary": "Following TELUS's acquisition of ADT Canada, thousands of Canadian offices, clinics, and commercial properties hold 36–60 month alarm and fire monitoring agreements with steep early buyouts and automatic renewals.",
        "watch_outs": [
            "Early termination buyouts often equal 75%–90% of remaining monthly monitoring fees.",
            "Separate contracts for burglary monitoring, ULC fire-panel monitoring, and video surveillance.",
            "Insurance policies often require uninterrupted ULC/central-station monitoring—line up your new provider before disconnect."
        ],
        "steps": [
            "Locate your original ADT Canada or TELUS Business Security agreement to verify the exact end date and renewal clause.",
            "Confirm whether fire monitoring and intrusion monitoring share the same contract number.",
            "Send written Notice of Non-Renewal at least 30 days before expiration (or 60 days on legacy ADT Canada agreements) via Registered Mail and email/portal ticket.",
            "Activate your replacement monitoring service prior to the final termination date to avoid any insurance compliance gap."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail – Signature Required\n\n"
            "To: TELUS Business Security (formerly ADT Canada) – Account Cancellations\n"
            "Account / Site Number: [Your Account #]\n"
            "Monitored Premises: [Your Business Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Commercial Security Monitoring Agreement\n\n"
            "Please accept this letter as formal written notice that [Your Business Name] elects not to renew our Commercial Security Monitoring Agreement for Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and final billing date in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "My original contract says ADT Canada—who do I send my cancellation notice to?",
                "a": "ADT Canada was acquired by TELUS. Send your written non-renewal notice to TELUS Business Security using your current account number on your monthly invoice."
            }
        ]
    },
    {
        "slug": "gardaworld-paladin",
        "vendor_name": "GardaWorld / Paladin Security",
        "category": "Canadian Security & Monitoring",
        "vertical_id": "property_mgmt",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Commercial guard, mobile patrol, and alarm-response agreements commonly auto-renew for successive 12-month terms without timely written notice.",
        "typical_notice_window": "60 to 90 days prior to expiration",
        "cancellation_method": "Written notice via Registered Mail or email to the designated contract notice contact",
        "risk_level": "Medium",
        "summary": "Canadian commercial plazas, condo corporations, and property managers frequently use GardaWorld or Paladin Security for mobile patrols and on-site guards under 1–3 year agreements with 60–90 day non-renewal clauses.",
        "watch_outs": [
            "Annual minimum-wage / statutory holiday rate pass-through escalations.",
            "Key-holding and access-card return procedures required at termination.",
            "Non-solicitation clauses restricting hiring assigned security guards directly."
        ],
        "steps": [
            "Review your Security Services Agreement for the exact notice window (commonly 60–90 days) and notice address.",
            "Send formal written Notice of Non-Renewal via Registered Mail and email your account manager.",
            "Schedule return of all site keys, fobs, and access codes on the final shift with a signed handover sheet.",
            "Verify final invoice hours and holiday/overtime adjustments before closing the vendor account."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail\n\n"
            "To: [GardaWorld Security Services / Paladin Security] – Branch & Contract Administration\n"
            "Client / Site ID: [Your Client ID]\n"
            "Property Address: [Your Property Address]\n\n"
            "Re: Notice of Non-Renewal – Commercial Security Services Agreement\n\n"
            "In accordance with our Security Services Agreement, [Your Company / Condo Corp Name] hereby provides formal written notice of non-renewal effective upon expiration of the current term on [Expiration Date].\n\n"
            "Please confirm receipt in writing to [Your Email Address] and coordinate site key/fob return.\n\n"
            "Sincerely,\n"
            "[Your Name], [Property Manager / Director]"
        ),
        "faqs": [
            {
                "q": "How much notice is usually needed to switch commercial security guard providers in Canada?",
                "a": "Most Canadian commercial security guard and patrol contracts require 60 to 90 days' advance written notice prior to the term end date."
            }
        ]
    },
    {
        "slug": "ricoh-xerox-canada",
        "vendor_name": "Ricoh Canada / Xerox Canada",
        "category": "Canadian Office Equipment & Leasing",
        "vertical_id": "accounting_cpa",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Office copier leases frequently auto-renew for 12-month periods unless a formal Letter of Intent is mailed to the leasing finance company inside the notice window.",
        "typical_notice_window": "Ricoh: 30 to 120 days prior; Xerox Financial Services: 60 to 150 days prior to lease maturity",
        "cancellation_method": "Written Letter of Intent via Registered Mail to BOTH the leasing finance company and the maintenance/toner dealer",
        "risk_level": "High",
        "summary": "Canadian law firms, CPA offices, and clinics routinely get caught by the two-contract copier trap: notifying your Ricoh or Xerox sales rep does NOT cancel the underlying 60-month finance lease.",
        "watch_outs": [
            "Two separate contracts: hardware finance lease (e.g., Ricoh Canada Financial Services, Xerox Financial Services, RCAP, or DLL) AND the local service/toner click-charge agreement.",
            "Strict 'End of Term Letter of Intent' window (Ricoh commonly 30–120 days prior; Xerox Financial Services commonly 60–150 days prior)—missing it triggers an automatic renewal.",
            "End-of-lease return shipping, hard-drive wipe/data sanitization, and inspection fees."
        ],
        "steps": [
            "Locate both your Equipment Lease Agreement and your Maintenance/Supplies Agreement.",
            "Calendar your exact Letter of Intent window (commonly 30–120 days for Ricoh leases or 60–150 days for Xerox Financial Services).",
            "Send formal written Non-Renewal / Return Intent letters via Canada Post Registered Mail to BOTH the finance lessor and the service vendor.",
            "Request written return authorization, wipe the copier hard drive before pickup, and keep the signed Bill of Lading."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail – Signature Required\n\n"
            "To: [Ricoh Canada Financial Services / Xerox Financial Services / Leasing Company]\n"
            "Lease Agreement Number: [Your Lease #]\n"
            "Equipment Model & Serial #: [Model & Serial #]\n\n"
            "Re: Formal Letter of Intent – Lease Non-Renewal & Equipment Return\n\n"
            "Pursuant to our Equipment Lease Agreement #[Your Lease #], [Your Business Name] hereby gives formal written notice of our intent NOT to renew the lease upon expiration on [Expiration Date] and to return the equipment.\n\n"
            "Please send written confirmation and return shipping instructions to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Why did my copier lease renew after I emailed my account rep?",
                "a": "In Canada, copier leases are usually held by a separate financial services entity that requires formal written notice (often Registered Mail) inside a strict window—commonly 30–120 days for Ricoh or 60–150 days for Xerox Financial Services."
            }
        ]
    },
    {
        "slug": "adp-canada",
        "vendor_name": "ADP Canada",
        "category": "Canadian Payroll & HR Software",
        "vertical_id": "accounting_cpa",
        "typical_term": "12 to 36 months",
        "typical_auto_renew": "Commercial payroll and HR agreements (TeamPay / Workforce Now) commonly auto-renew annually unless written notice is provided ahead of cutoff.",
        "typical_notice_window": "60 to 90 days prior to anniversary / expiration (30 days on some small-business plans)",
        "cancellation_method": "Written notice sent to ADP Canada Legal / Account Management per the Notices clause",
        "risk_level": "Medium",
        "summary": "Canadian businesses running payroll on ADP Canada should time any switch carefully around calendar year-end (T4 / ROE filings) and send written non-renewal notice 60–90 days before the contract anniversary.",
        "watch_outs": [
            "Switching mid-year requires careful Year-to-Date (YTD) CPP/EI/tax balance migration and clarifying who files year-end T4s and RL-1s.",
            "Multi-year Workforce Now contracts often require 60–90 days' written notice to avoid automatic renewal.",
            "Separate fees for year-end tax filing packages if canceled right before December/January."
        ],
        "steps": [
            "Review your ADP Canada Services Agreement to confirm the exact renewal date and required notice window.",
            "Download all historical payroll registers, ROEs, T4 summaries, and employee profiles before termination.",
            "Send formal written Notice of Non-Renewal at least 60–90 days before expiration and confirm who is responsible for year-end CRA/T4 filings.",
            "Verify pre-authorized debit (PAD) authorization is terminated after your final payroll run settles."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: ADP Canada Co. – Client Services & Contract Administration\n"
            "Client / Company Code: [Your ADP Company Code]\n"
            "Business Name: [Your Business Name]\n\n"
            "Re: Written Notice of Non-Renewal – ADP Canada Payroll Services\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our ADP Canada Services Agreement (Company Code: [Code]) upon expiration of our current term on [Expiration Date].\n\n"
            "Please confirm receipt, final payroll processing date, and year-end T4/ROE responsibilities in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "What is the cleanest time of year to cancel ADP Canada?",
                "a": "Starting a new payroll provider on January 1 (after year-end T4s are finalized) is cleanest—just make sure your written non-renewal notice meets your contract's 60–90 day cutoff (or 30 days on small-business plans)."
            }
        ]
    },
    {
        "slug": "rcap-econolease",
        "vendor_name": "RCAP Leasing / Econolease",
        "category": "Canadian Office Equipment & Leasing",
        "vertical_id": "dental_medical",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Commercial equipment leases frequently auto-renew month-to-month or for 12-month periods unless a formal End-of-Term notice is sent on time.",
        "typical_notice_window": "60 to 120 days prior to lease maturity",
        "cancellation_method": "Written End-of-Term Notice (Buyout or Return) via Registered Mail to the lessor",
        "risk_level": "High",
        "summary": "RCAP Leasing and Econolease are two of Canada's largest commercial equipment financiers behind dental chairs, restaurant kitchen gear, POS terminals, and office copiers. Missing the End-of-Term notice window can keep monthly lease payments running well past the original term.",
        "watch_outs": [
            "Commercial equipment leases in Canada are typically 'hell or high water' (non-cancelable during the initial term), even if the equipment vendor goes out of business.",
            "If you have a Fair Market Value (FMV) or $10 buyout option, failing to notify the lessor 60–120 days before maturity can trigger automatic renewal billing.",
            "Loss & Damage Waiver (equipment insurance) charges often appear monthly unless you provide a Certificate of Insurance (COI) naming the lessor as loss payee."
        ],
        "steps": [
            "Pull your signed RCAP Leasing or Econolease contract and check your Maturity Date, Buyout Option ($10 vs. FMV), and Notice Window.",
            "Decide at least 120 days before maturity whether you will exercise your purchase buyout or return the equipment.",
            "Send formal written End-of-Term Notice via Canada Post Registered Mail inside the required window.",
            "Request a formal Payout / Bill of Sale letter (if buying out) or Return Authorization (if returning) and keep it permanently."
        ],
        "notice_template": (
            "Date: [Today's Date]\n"
            "Via Canada Post Registered Mail – Signature Required\n\n"
            "To: [RCAP Leasing Inc. / Econolease Financial Services] – End of Term Department\n"
            "Lease Agreement Number: [Your Lease #]\n"
            "Lessee Business Name: [Your Business Name & Address]\n\n"
            "Re: Formal End-of-Term Notice – Lease #[Your Lease #]\n\n"
            "Pursuant to Lease Agreement #[Your Lease #] maturing on [Maturity Date], [Your Business Name] hereby provides timely written notice that we elect NOT to renew the lease and intend to [exercise our end-of-term purchase buyout / return the leased equipment].\n\n"
            "Please send written confirmation and exact payout or return instructions to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Your Title]"
        ),
        "faqs": [
            {
                "q": "Why am I still being charged after making all 60 payments on my Canadian equipment lease?",
                "a": "Many commercial leases automatically extend into renewal billing unless the lessee submits written End-of-Term notice (buyout or return) 60–120 days before maturity."
            }
        ]
    },
    {
        "slug": "yellow-pages-canada",
        "vendor_name": "Yellow Pages Canada (YP)",
        "category": "Canadian Digital Ads & Directory",
        "vertical_id": "home_services",
        "typical_term": "12 months",
        "typical_auto_renew": "YP digital advertising, website, and directory packages commonly auto-renew for another full 12-month term unless canceled in writing before the cutoff.",
        "typical_notice_window": "30 to 90 days (up to 3 months) prior to expiration (check your Advertising Order)",
        "cancellation_method": "Written notice via email/Registered Mail to Yellow Pages Customer Care before the renewal cutoff",
        "risk_level": "High",
        "summary": "Canadian tradespeople, clinics, salons, and local shops frequently get locked into another 12 months of Yellow Pages (YP) digital advertising or hosted websites after missing a 30–90 day (up to 3 months) written notice window.",
        "watch_outs": [
            "Automatic 12-month renewal across bundled digital products (YP listings, SEM/Google Ads management, and hosted websites).",
            "If YP registered your domain name or hosts your website, transfer your domain out BEFORE canceling so your site doesn't go offline.",
            "Verbal requests to sales reps during renewal calls may not stop auto-renewal without written confirmation."
        ],
        "steps": [
            "Check your Yellow Pages Advertising Order and latest invoice for your exact contract end date and bundled products.",
            "If YP controls your business domain or website, secure your domain transfer/EPP code first.",
            "Send written Notice of Non-Renewal well ahead of your cutoff (up to 90 days / 3 months before expiration on many orders) and request a written cancellation confirmation email.",
            "Verify recurring credit card or pre-authorized bank debits stop after your final billing cycle."
        ],
        "notice_template": (
            "Date: [Today's Date]\n\n"
            "To: Yellow Pages Digital & Media Solutions Limited – Customer Care & Cancellations\n"
            "Account / Customer ID: [Your YP Account #]\n"
            "Business Name: [Your Business Name & Address]\n\n"
            "Re: Formal Notice of Non-Renewal – Advertising & Digital Services\n\n"
            "Please accept this written notice that [Your Business Name] elects not to renew our Yellow Pages advertising, directory, and digital service agreements under Account #[Your Account #] upon expiration on [Expiration Date].\n\n"
            "Please confirm receipt and final billing date in writing to [Your Email Address].\n\n"
            "Sincerely,\n"
            "[Your Name], [Owner / Authorized Contact]"
        ),
        "faqs": [
            {
                "q": "Will canceling Yellow Pages Canada take down my business website?",
                "a": "Only if YP built or hosts your site/domain. Confirm who owns your domain registrar account and back up your site before your cancellation takes effect."
            }
        ]
    },
]

VENDOR_GUIDES_BY_SLUG: Dict[str, Dict[str, Any]] = {g["slug"]: g for g in VENDOR_GUIDES}


def get_vendor_guide(slug: str) -> Optional[Dict[str, Any]]:
    return VENDOR_GUIDES_BY_SLUG.get((slug or "").strip().lower())


def analyze_contract_text_fallback(raw_text: str, filename: str = "") -> Dict[str, Any]:
    """
    Deterministic regex/keyword fallback analyzer when Gemini API is unavailable or rate-limited.
    Always returns a clean, structured dictionary matching the public Clause Checker schema.
    """
    text = raw_text or ""
    lower = text.lower()

    # 1. Notice period detection (e.g., "60 days", "ninety (90) days")
    notice_days = None
    m_notice = re.search(
        r"(?:at least|minimum of|not less than|prior to|written notice[^.]{0,60}?)\b(\d{1,3})\s*(?:calendar\s+|business\s+)?days",
        lower,
    )
    if not m_notice:
        m_notice = re.search(r"\b(\d{1,3})\s*(?:calendar\s+|business\s+)?days['\s]+(?:prior\s+)?(?:written\s+)?notice", lower)
    if m_notice:
        try:
            val = int(m_notice.group(1))
            if 5 <= val <= 365:
                notice_days = val
        except ValueError:
            pass

    # 2. Auto-renewal / evergreen detection
    auto_renew_detected = any(
        kw in lower
        for kw in (
            "automatically renew",
            "auto-renew",
            "auto renew",
            "automatic renewal",
            "successive terms",
            "evergreen",
            "shall renew for an additional",
            "will renew automatically",
        )
    )

    auto_renew_months = None
    if auto_renew_detected:
        m_yr = re.search(r"(?:renew|renewal|successive)[^.]{0,80}?\b(\d{1,2})\s*(?:year|yr)", lower)
        m_mo = re.search(r"(?:renew|renewal|successive)[^.]{0,80}?\b(\d{1,2})\s*month", lower)
        if m_mo:
            auto_renew_months = int(m_mo.group(1))
        elif m_yr:
            auto_renew_months = int(m_yr.group(1)) * 12

    # 3. Date detection (ISO or Month DD, YYYY)
    exp_date = None
    m_iso = re.search(r"\b(202\d-\d{2}-\d{2})\b", text)
    if m_iso:
        exp_date = m_iso.group(1)

    # 4. Cancellation method detection
    method_notes = []
    if "certified mail" in lower or "return receipt" in lower:
        method_notes.append("Certified Mail (Return Receipt Requested) appears to be required.")
    if "written notice" in lower:
        method_notes.append("Formal written notice is required to prevent renewal.")
    if "liquidated damages" in lower or "early termination fee" in lower:
        method_notes.append("Early termination fee or liquidated damages language detected.")
    how_to_change = " ".join(method_notes) if method_notes else "Review the Termination / Renewal section of your agreement for exact written notice instructions."

    # 5. Risk flags
    flags = []
    if auto_renew_detected:
        flags.append("Auto-renewal / evergreen clause detected — verify notice cutoff carefully.")
    if notice_days:
        flags.append(f"Advance notice window of approximately {notice_days} days detected.")
    if "certified mail" in lower:
        flags.append("Certified mail requirement detected — email or phone cancellation may not be valid.")
    if "liquidated damages" in lower or "early termination" in lower:
        flags.append("Early termination penalty / liquidated damages language detected.")
    if any(w in lower for w in ("price increase", "escalat", "cpi", "consumer price index")):
        flags.append("Price escalation / annual rate increase language detected.")
    if not flags:
        flags.append("Standard agreement text detected — review renewal dates and termination clauses manually.")

    # 6. Verbatim evidence sentence
    evidence = ""
    for sent in re.split(r"(?<=[.!?])\s+", text):
        sl = sent.lower()
        if any(k in sl for k in ("renew", "terminat", "cancel", "notice", "expir")):
            clean_s = " ".join(sent.split())
            if 25 <= len(clean_s) <= 360:
                evidence = clean_s
                break
    if not evidence:
        evidence = " ".join(text.split())[:260]

    # 7. Vendor guess from known guides or filename
    vendor_name = "Vendor Agreement"
    for g in VENDOR_GUIDES:
        short = g["vendor_name"].split("/")[0].split("(")[0].strip().lower()
        if short and short in lower:
            vendor_name = g["vendor_name"]
            break
    if vendor_name == "Vendor Agreement" and filename:
        vendor_name = re.sub(r"\.(pdf|docx|txt)$", "", filename, flags=re.IGNORECASE).replace("_", " ").replace("-", " ").strip()[:60] or "Vendor Agreement"

    risk_level = "High" if (auto_renew_detected and (notice_days and notice_days >= 60 or "certified mail" in lower or "liquidated damages" in lower)) else ("Medium" if auto_renew_detected or notice_days else "Standard")

    return {
        "vendor_name": vendor_name,
        "contract_title": filename or "Uploaded Vendor Agreement",
        "category": "Vendor Contract",
        "expiration_or_renewal_date": exp_date,
        "notice_period_days": notice_days,
        "calculated_cancellation_deadline": None,
        "auto_renewal_term_months": auto_renew_months,
        "auto_renewal_detected": auto_renew_detected,
        "annual_spend_estimate": None,
        "currency": "USD",
        "price_escalation_summary": "Price escalation language detected — verify annual cap." if any(w in lower for w in ("price increase", "escalat", "cpi")) else None,
        "how_to_change_summary": how_to_change,
        "key_risk_flags": flags,
        "source_evidence_quote": evidence,
        "risk_level": risk_level,
        "confidence_score": 0.62,
        "analysis_mode": "keyword_fallback",
    }
