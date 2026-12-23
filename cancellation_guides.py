"""
Vendor Cancellation Guides & Deterministic Fallback Clause Analyzer for TermPatrol.

Powers:
  - /cancel (Vendor Cancellation Directory)
  - /cancel/<slug> (High-intent SEO Vendor Cancellation Guides)
  - /api/public/check-contract fallback analyzer when Gemini is unavailable
"""

import re
from typing import Dict, Any, List, Optional


VENDOR_GUIDES: List[Dict[str, Any]] = [
    {
        "slug": "cintas",
        "vendor_name": "Cintas",
        "category": "Uniforms, Linens & Facility Services",
        "vertical_id": "restaurants",
        "typical_term": "36 to 60 months",
        "typical_auto_renew": "Commonly auto-renews for an additional 36–60 month term unless written non-renewal notice is sent in time.",
        "typical_notice_window": "90 to 120 days prior to expiration (varies by agreement)",
        "cancellation_method": "Written notice via Certified Mail (Return Receipt Requested) to the local branch and corporate headquarters",
        "risk_level": "High",
        "summary": "Cintas uniform, mat, and facility agreements frequently include multi-year evergreen auto-renewal clauses and liquidated damages for early termination. Always verify your exact signed agreement's notice window before the 90-day mark.",
        "watch_outs": [
            "Long evergreen renewal cycles (often another full 36–60 months) if notice arrives even 1 day late.",
            "Liquidated damages clauses that can charge a percentage of the remaining weekly billing.",
            "Notice must typically be sent via Certified Mail—telling your route driver or calling support rarely counts as valid legal notice.",
            "Adding new garments or mats mid-term can sometimes trigger an amendment that extends the master term."
        ],
        "steps": [
            "Locate your original signed Service Agreement (and any later addenda) to confirm the exact expiration date and notice window.",
            "Calculate your notice cutoff date (commonly 90–120 days before expiration) and send notice at least 2 weeks earlier.",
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
                "a": "Many Cintas contracts require 90 to 120 days' advance written notice before the end of the current term, though exact windows vary by contract version and state/province."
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
        "typical_notice_window": "60 to 90 days before expiration (check your specific service schedule)",
        "cancellation_method": "Written notice sent to the designated notice address in your agreement (Certified Mail recommended)",
        "risk_level": "High",
        "summary": "Medical, dental, and veterinary clinics often get locked into multi-year Stericycle or Shred-it renewals accompanied by steep annual fee increases. Checking your notice window early gives you leverage to exit or renegotiate rates.",
        "watch_outs": [
            "Annual price increases (sometimes 10–18%+) that compound automatically if not capped or renegotiated.",
            "Strict notice windows (often 60–90 days prior to the term end date) that trigger a full multi-year renewal if missed.",
            "Separate agreements for Regulated Medical Waste vs. Shred-it paper shredding—each may have a different end date.",
            "Early termination fees often tied to a percentage of remaining scheduled pickups."
        ],
        "steps": [
            "Pull every active Stericycle and Shred-it agreement (waste pickup and shredding are often separate contracts).",
            "Verify the original start date, initial term length, and any previous auto-renewal dates.",
            "Send written Notice of Non-Renewal via Certified Mail (and email your account rep as a backup) well ahead of the 60–90 day cutoff.",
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
        "typical_notice_window": "60 to 90 days before expiration",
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
        "typical_notice_window": "90 to 180 days before expiration (often a specific window like 90–180 days prior)",
        "cancellation_method": "Written notice via Certified Mail to the WM district office listed on the Service Agreement",
        "risk_level": "High",
        "summary": "Commercial Waste Management agreements frequently include both a 90–180 day non-renewal window and liquidated damages equal to 6 months of average billing. Property managers and restaurants should calendar the exact window months in advance.",
        "watch_outs": [
            "Strict 'between 90 and 180 days' notice window—notices sent too late (or sometimes too early) can be rejected.",
            "Liquidated damages commonly equal to 6 months of average monthly charges for early termination.",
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
        "typical_notice_window": "60 to 180 days prior to expiration (varies by contract)",
        "cancellation_method": "Written notice via Certified Mail to the local Republic Services division address",
        "risk_level": "High",
        "summary": "Republic Services commercial hauling contracts often carry multi-year auto-renewals, annual rate escalators, and early termination liquidated damages. Sending certified notice inside your window is the cleanest exit.",
        "watch_outs": [
            "Narrow notice window (often at least 60 days, and sometimes between 60 and 180 days prior to term end).",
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
        "typical_notice_window": "30 to 90 days before lease expiration",
        "cancellation_method": "Written notice / lease termination request + physical equipment return via approved carrier",
        "risk_level": "High",
        "summary": "Law offices, CPA firms, and medical offices frequently overlook postage meter leases that auto-renew for another full year even when the machine is barely used. Equipment must also be returned promptly to stop billing.",
        "watch_outs": [
            "Lease agreements are often non-cancelable during the initial term and auto-renew annually if notice is missed.",
            "Even after giving notice, billing can continue if the meter isn't physically returned with proof of delivery.",
            "Property tax, ValueMAX insurance, and ink/supply auto-shipments may be billed separately."
        ],
        "steps": [
            "Check your Pitney Bowes Lease Agreement for the exact maturity date and non-renewal notice period (commonly 30–90 days).",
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
        "typical_notice_window": "60 to 90 days (sometimes 90–150 days) prior to lease end",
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
            "Check the exact 'End of Term Notice' window on the finance lease (often 60–90 days prior).",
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
        "typical_notice_window": "30 days prior to the end of the current term",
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
        "typical_notice_window": "30 days prior to renewal date",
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
        "typical_notice_window": "30 to 60 days before renewal date",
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
            "Check each Order Form for its exact notice cutoff (commonly 30–60 days).",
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
        "typical_notice_window": "90 to 120 days prior to expiration",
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
                "a": "Many OEM elevator maintenance agreements auto-renew for an additional 5 years (60 months) unless written notice is received 90–120 days before expiration."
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
        "typical_notice_window": "30 to 90 days prior to expiration",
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
            "Send written Notice of Non-Renewal via Certified Mail ahead of the 30–90 day window.",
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
        "typical_notice_window": "30 to 60 days prior to expiration (check your Master Agreement)",
        "cancellation_method": "Written non-renewal notice via KaseyaOne portal ticket AND written notice per Master Agreement",
        "risk_level": "High",
        "summary": "MSPs and IT service providers frequently manage multiple Kaseya/Datto modules (RMM, PSA, Backup, IT Glue) with staggered renewal dates and strict 30–60 day notice cutoffs.",
        "watch_outs": [
            "Co-terming or adding seats mid-contract can sometimes reset or extend the renewal term.",
            "Separate SKU renewal dates across Datto, IT Glue, Autotask, and VSA.",
            "Strict requirement to submit non-renewal via the exact designated portal/email before the cutoff."
        ],
        "steps": [
            "Review every active Kaseya/Datto SKU and Order Form for its individual renewal date.",
            "Submit written non-renewal notice both through your KaseyaOne portal AND to the legal notice address in your Master Agreement at least 45–60 days before expiration.",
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
        "typical_notice_window": "30 to 60 days prior to expiration",
        "cancellation_method": "Written notice sent to the designated legal/notices email specified in your Order Form",
        "risk_level": "Medium",
        "summary": "HVAC, plumbing, and electrical contractors pay significant monthly per-technician fees on ServiceTitan. Catching the 30–60 day notice cutoff early lets you renegotiate technician minimums or switch cleanly.",
        "watch_outs": [
            "Minimum technician seat commitments that stay locked in for the full renewal cycle.",
            "Annual subscription price uplifts (often 5%–10%) upon auto-renewal.",
            "Add-ons like Marketing Pro, Phones Pro, or Fleet Pro may have separate commitments."
        ],
        "steps": [
            "Locate your signed ServiceTitan Order Form and Master Subscription Agreement.",
            "Check your exact renewal date and required advance notice period (typically 30–60 days).",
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
                "a": "Most ServiceTitan agreements lock in a minimum seat count for the duration of the term. Your best leverage to adjust seat minimums is during the 30–60 day pre-renewal window."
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
