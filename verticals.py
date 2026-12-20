"""
Vertical Configurations for TermPatrol.
Contains domain-specific keyword dictionaries, LLM review guidelines,
and tailored landing page configurations for Task 5.
"""

VERTICAL_CONFIGS = {
    "dental_medical": {
        "display_name": "Dental & Medical Clinics",
        "route_path": "/dental-clinics",
        "default_alert_lead_days": 60,
        "headline": "Stop Overpaying on Imaging Leases & Medical Waste Auto-Rollovers",
        "subheadline": "TermPatrol automated contract intelligence for dentists, surgeons, and medical practices. Track CBCT imaging systems, autoclave service, EMR subscriptions, and biohazard pickups before strict buyout notice windows close.",
        "roi_hook": "Eliminate $18,500 in unwanted 12-month equipment lease rollovers and avoid predatory practice management termination penalties.",
        "trust_strip": "Safeguarding 250+ private practices, orthodontists, and dental service organizations nationwide.",
        "trust_badges": ["Henry Schein Verified", "Patterson Lease Verified", "HIPAA-Safe Architecture", "Biohazard Watchlist", "ADA Vendor Compatible"],
        "cta_text": "Protect Your Practice Now",
        "stat_metric": "$18,500",
        "stat_label": "Avg. Saved Per Equipment Lease Buyout",
        "traps_highlighted": [
            {
                "title": "Strict Equipment Buyout Windows",
                "desc": "Dental chair and CBCT imaging leases (Planmeca, Carestream, Dentsply) require 90–120 days advance notice to return or buy out, or automatically extend for 12 months at full payment.",
            },
            {
                "title": "Biohazard Evergreen Extensions",
                "desc": "Medical and biohazard waste contracts enforce multi-year evergreen rollovers with steep liquidated damages penalties for early exit.",
            },
            {
                "title": "EMR Data-Hostage Penalties",
                "desc": "Practice management and clinical EMR software vendors imposing surprise multi-thousand dollar data migration fees upon system replacement.",
            },
        ],
        "categories": [
            "Practice Mgmt & EMR Software",
            "Imaging & Chair Equipment Leases",
            "Biohazard & Medical Waste",
            "Lab & Clinical Supplies",
            "Linen & Sterilization",
            "IT & Managed Support",
            "Other Clinic Vendor",
        ],
        "search_keywords": [
            "renewal", "lease", "buyout", "EMR", "practice management",
            "imaging", "biohazard", "medical waste", "Henry Schein",
            "Patterson", "sterilization", "auto-renew", "notice period"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Dental & Medical Clinics
ALLOWED CATEGORIES: ["Practice Mgmt & EMR Software", "Imaging & Chair Equipment Leases", "Biohazard & Medical Waste", "Lab & Clinical Supplies", "Linen & Sterilization", "IT & Managed Support", "Other Clinic Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Dental chair, CBCT/X-ray imaging, and sterilization equipment leases frequently require 60-to-120-day written notice prior to lease end to exercise a buyout or return, otherwise auto-extending for 12 months.
- Biohazard/medical waste contracts often contain steep annual rate escalators and multi-year evergreen rollovers.
- Flag any EMR/practice management software data-export fees or termination penalties in `key_risk_flags`.
""",
    },

    "vet_clinics": {
        "display_name": "Veterinary Clinics & Animal Hospitals",
        "route_path": "/veterinary-clinics",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Vet Lab, Practice Software & Equipment Lease Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent veterinary clinics and animal hospitals. Catch 30-to-90-day cancellation cutoffs on diagnostic reference-lab agreements, vet PIMS software, X-ray & ultrasound leases, medical waste pickups, and linen laundry.",
        "roi_hook": "Save $17,800+ per clinic annually by catching unwanted reference-lab lock-ins, PIMS escalators, and imaging lease rollovers.",
        "trust_strip": "Built for independent veterinary clinics, animal hospitals, and mobile vets (1–5 locations).",
        "trust_badges": ["Reference Lab Contracts", "Vet PIMS Software", "X-Ray & Imaging Leases", "Medical Waste & Laundry", "Zero Setup Required"],
        "cta_text": "Protect Your Clinic Now",
        "stat_metric": "$17,800",
        "stat_label": "Avg. Saved Per Clinic Annually",
        "traps_highlighted": [
            {
                "title": "Diagnostic Reference-Lab Lock-Ins",
                "desc": "Lab analyzer and reference-testing agreements (IDEXX, Antech) often enforce multi-year commitments and strict volume minimums.",
            },
            {
                "title": "Vet PIMS Software & Imaging Leases",
                "desc": "Practice-management software and digital X-ray/ultrasound equipment leases auto-renew for 12–36 months if 60–90 day notices are missed.",
            },
            {
                "title": "Medical Waste, Cremation & Linen Plans",
                "desc": "Biohazard/sharps pickups, pet cremation partners, clinic linen laundry, and janitorial contracts silently raise rates every year.",
            },
        ],
        "categories": [
            "Diagnostic & Reference Lab",
            "Vet PIMS & Client Software",
            "Imaging & Surgical Equipment Leases",
            "Medical Waste & Cremation",
            "Linen, Cleaning & Supplies",
            "Liability Insurance & COI",
            "Other Veterinary Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "IDEXX", "Antech", "ezyVet", "Cornerstone",
            "AVImark", "PIMS", "X-ray", "ultrasound", "medical waste",
            "cremation", "linen", "equipment lease", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Veterinary Clinics & Animal Hospitals
ALLOWED CATEGORIES: ["Diagnostic & Reference Lab", "Vet PIMS & Client Software", "Imaging & Surgical Equipment Leases", "Medical Waste & Cremation", "Linen, Cleaning & Supplies", "Liability Insurance & COI", "Other Veterinary Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Diagnostic reference-lab and in-house analyzer contracts frequently carry multi-year terms, volume minimums, and 60-to-90-day cancellation windows.
- Veterinary PIMS software and digital X-ray/ultrasound leases often auto-renew for 12 to 36 months without advance warning.
- Biohazard/medical waste hauling, pet cremation services, clinic linen laundry, and drug/supply contracts commonly include annual price escalators.
""",
    },

    "opticians": {
        "display_name": "Opticians & Optometry Clinics",
        "route_path": "/opticians",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Retinal Scanner Lease, EMR & Optical Lab Renewal Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent opticians, optometrists, and optical boutiques. Catch 30-to-90-day cancellation cutoffs on optometry EMR/POS software, OCT/edger equipment leases, optical lab & frame-line agreements, contact-lens supplies, and clinic cleaning.",
        "roi_hook": "Save $11,800+ per clinic annually by catching unwanted OCT/edger lease rollovers and EMR price hikes.",
        "trust_strip": "Built for independent optometrists, opticians, and optical clinics (1–5 locations).",
        "trust_badges": ["OCT & Edger Leases", "Optometry EMR Alerts", "Optical Lab Agreements", "Frame & Lens Supplies", "Zero Setup Required"],
        "cta_text": "Protect Your Clinic Now",
        "stat_metric": "$11,800",
        "stat_label": "Avg. Saved Per Optical Clinic Annually",
        "traps_highlighted": [
            {
                "title": "OCT, Auto-Refractor & Edger Lease Windows",
                "desc": "Retinal scanners and in-house lens-edging equipment leases require 60–90 days advance written notice to return or buy out before auto-extending.",
            },
            {
                "title": "Optometry EMR & POS Auto-Rollovers",
                "desc": "Practice management software and payment processing agreements auto-renew for 12–36 months with compounding annual fee uplifts.",
            },
            {
                "title": "Optical Lab, Frame & Supply Contracts",
                "desc": "Lab lens agreements, frame-line commitments, contact-lens supply deliveries, and cleaning/copier contracts quietly lock in.",
            },
        ],
        "categories": [
            "Optometry EMR & POS Software",
            "OCT, Edger & Exam Equipment Leases",
            "Optical Lab & Frame Agreements",
            "Contact Lens & Clinic Supplies",
            "Cleaning, Copier & Wi-Fi",
            "Malpractice Insurance & COI",
            "Other Optical Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "RevolutionEHR", "Eyefinity", "CrystalPM", "EMR",
            "OCT", "lens edger", "equipment lease", "optical lab", "frame",
            "contact lens", "buyout", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Opticians & Optometry Clinics
ALLOWED CATEGORIES: ["Optometry EMR & POS Software", "OCT, Edger & Exam Equipment Leases", "Optical Lab & Frame Agreements", "Contact Lens & Clinic Supplies", "Cleaning, Copier & Wi-Fi", "Malpractice Insurance & COI", "Other Optical Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Retinal scanner (OCT), auto-refractor, and lens-edging equipment leases frequently enforce 60-to-90-day written buyout or return notice windows before 12-month auto-extensions.
- Optometry EMR/practice management software and POS/merchant processing contracts often auto-renew for 12 to 36 months.
- Optical lab supply contracts, frame-line volume commitments, contact-lens shipments, and copier/cleaning agreements often contain evergreen rollovers.
""",
    },

    "pharmacies": {
        "display_name": "Independent Pharmacies",
        "route_path": "/pharmacies",
        "default_alert_lead_days": 45,
        "headline": "Stop Missing Dispensing Software, Pill-Counter Lease & Waste Pickup Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent community and compounding pharmacies. Catch 30-to-90-day cancellation cutoffs on pharmacy dispensing software, pill-counting & packaging machine leases, fridge temperature monitoring, sharps/pharmaceutical waste, and vial/label supply contracts.",
        "roi_hook": "Save $11,400+ per pharmacy annually by stopping unwanted software, packaging-machine, and waste-disposal auto-renewals.",
        "trust_strip": "Built for independent community pharmacies, compounding labs, and local apothecaries (1–5 locations).",
        "trust_badges": ["Dispensing Software Alerts", "Packaging Machine Leases", "Sharps & Pharma Waste", "Cold-Chain Monitoring", "Zero Setup Required"],
        "cta_text": "Protect Your Pharmacy Now",
        "stat_metric": "$11,400",
        "stat_label": "Avg. Saved Per Pharmacy Annually",
        "traps_highlighted": [
            {
                "title": "Dispensing & POS Software Lock-Ins",
                "desc": "Pharmacy management software and POS/merchant agreements often auto-renew for 12–36 months with 60–90 day written notice windows.",
            },
            {
                "title": "Pill-Counter & Blister-Pack Leases",
                "desc": "Automated counting, blister-packaging, and compounding equipment leases auto-extend unless return/buyout notice is sent early.",
            },
            {
                "title": "Sharps Waste, Courier & Supply Rollovers",
                "desc": "Pharmaceutical/sharps waste disposal, fridge temperature monitoring, vial/label supply deliveries, and local courier contracts lock in annual hikes.",
            },
        ],
        "categories": [
            "Pharmacy Dispensing & POS Software",
            "Packaging & Compounding Leases",
            "Sharps & Pharmaceutical Waste",
            "Cold-Chain & Compliance Monitoring",
            "Vial, Label & Rx Supply Orders",
            "Courier Delivery & Insurance",
            "Other Pharmacy Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "PioneerRx", "Kroll", "BestRx", "dispensing",
            "blister pack", "pill counter", "equipment lease", "sharps", "pharmaceutical waste",
            "temperature monitoring", "courier", "vials", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Independent Pharmacies
ALLOWED CATEGORIES: ["Pharmacy Dispensing & POS Software", "Packaging & Compounding Leases", "Sharps & Pharmaceutical Waste", "Cold-Chain & Compliance Monitoring", "Vial, Label & Rx Supply Orders", "Courier Delivery & Insurance", "Other Pharmacy Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Pharmacy dispensing/management software and POS/merchant agreements frequently enforce 60-to-90-day cancellation notice windows before 12-to-36-month auto-renewals.
- Automated pill-counting, blister-packaging, and compounding machine leases often require strict advance written return or buyout notice.
- Sharps/medical waste disposal, vaccine fridge temperature monitoring, Rx vial/label supply contracts, and local courier agreements commonly contain evergreen rollovers.
""",
    },

    "rehab_therapy": {
        "display_name": "Physiotherapy, OT & Massage Clinics",
        "route_path": "/physio-rehab-clinics",
        "default_alert_lead_days": 45,
        "headline": "Stop Losing Clinic Margin to Auto-Renewed EMR, Equipment & Linen Traps",
        "subheadline": "TermPatrol automated contract intelligence for multi-practitioner physiotherapy, occupational therapy, chiropractic, and massage clinics. Catch 30-to-90-day cancellation cutoffs on clinic booking/EMR software, rehab equipment leases, towel & sheet laundry, and therapy supplies.",
        "roi_hook": "Save $9,200+ per clinic annually by catching booking software, rehab equipment, and linen auto-renewals.",
        "trust_strip": "Built for independent multi-practitioner PT, OT, chiropractic, and massage clinics (5–50 staff).",
        "trust_badges": ["EMR & Booking Alerts", "Towel & Sheet Laundry", "Rehab Equipment Leases", "Clinic Supply Orders", "Zero Setup Required"],
        "cta_text": "Protect Your Clinic Now",
        "stat_metric": "$9,200",
        "stat_label": "Avg. Saved Per Clinic Annually",
        "traps_highlighted": [
            {
                "title": "Clinic EMR & Booking Lock-Ins",
                "desc": "Clinic scheduling, billing, and EMR platforms auto-renew for 12–24 months if 30–60 day cancellation notices are missed.",
            },
            {
                "title": "Towel, Sheet & Gown Evergreen Rentals",
                "desc": "Commercial linen and laundry services hide 36-month rollover terms and automatic annual price increases.",
            },
            {
                "title": "Rehab & Laser Equipment Leases",
                "desc": "Ultrasound, shockwave, laser therapy, and motorized treatment table leases require strict buyout/return notice windows.",
            },
        ],
        "categories": [
            "Clinic EMR & Booking Software",
            "Rehab & Therapy Equipment Leases",
            "Towel, Sheet & Linen Laundry",
            "Clinic & Therapy Supplies",
            "Cleaning, Sanitation & Waste",
            "Liability Insurance & COI",
            "Other Clinic Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Jane App", "WebPT", "EMR", "booking",
            "linen", "towel", "laundry", "equipment lease", "therapy",
            "supplies", "insurance", "COI", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Physiotherapy, OT & Massage Clinics
ALLOWED CATEGORIES: ["Clinic EMR & Booking Software", "Rehab & Therapy Equipment Leases", "Towel, Sheet & Linen Laundry", "Clinic & Therapy Supplies", "Cleaning, Sanitation & Waste", "Liability Insurance & COI", "Other Clinic Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Clinic scheduling/EMR software and payment processing agreements frequently auto-renew for 12 to 24 months with 30-to-60-day notice windows.
- Commercial towel, sheet, and gown laundry contracts often enforce 36-month evergreen rollovers and annual price escalators.
- Rehab, shockwave, laser, and treatment-table equipment leases require strict advance return/buyout notice.
""",
    },

    "salons_spas": {
        "display_name": "Salons, Spas & Personal Care",
        "route_path": "/salons-spas",
        "default_alert_lead_days": 45,
        "headline": "Stop Paying for Auto-Renewed Booking Software, Linen & Salon Equipment Traps",
        "subheadline": "TermPatrol automated contract intelligence for multi-chair hair salons, nail salons, day spas, and med-spas. Catch 30-to-90-day cancellation cutoffs on booking/POS software, merchant processing, laser/aesthetic equipment leases, towel & cape laundry, and recurring beauty supplies.",
        "roi_hook": "Save $6,800+ per salon annually by stopping unwanted booking software, towel-laundry, and equipment auto-renewals.",
        "trust_strip": "Built for independent multi-chair hair salons, nail studios, barbershops, and day/med-spas.",
        "trust_badges": ["Booking & POS Alerts", "Towel & Cape Laundry", "Aesthetic Equipment", "Music Licensing", "Zero Setup Required"],
        "cta_text": "Protect Your Salon Now",
        "stat_metric": "$6,800",
        "stat_label": "Avg. Saved Per Salon Annually",
        "traps_highlighted": [
            {
                "title": "Booking & Merchant Processing Lock-Ins",
                "desc": "Salon booking platforms, POS systems, and credit-card processing agreements quietly auto-renew for 12–36 months with early exit fees.",
            },
            {
                "title": "Towel, Cape & Linen Evergreen Contracts",
                "desc": "Commercial towel and cape laundry services frequently hide 60–90 day written cancellation windows and automatic annual price increases.",
            },
            {
                "title": "Aesthetic Equipment & Music Licensing",
                "desc": "Laser/aesthetic device leases, recurring color/nail supply shipments, and commercial music licenses auto-extend if cutoffs are missed.",
            },
        ],
        "categories": [
            "Booking & POS Software",
            "Merchant & Payment Processing",
            "Towel, Cape & Linen Service",
            "Salon & Spa Equipment Leases",
            "Beauty & Nail Supply Contracts",
            "Music Licensing, Wi-Fi & Cleaning",
            "Other Salon Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "booking", "POS", "Mindbody", "Vagaro",
            "merchant", "towel", "laundry", "linen", "equipment lease",
            "laser", "supply", "music licensing", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Salons, Spas & Personal Care
ALLOWED CATEGORIES: ["Booking & POS Software", "Merchant & Payment Processing", "Towel, Cape & Linen Service", "Salon & Spa Equipment Leases", "Beauty & Nail Supply Contracts", "Music Licensing, Wi-Fi & Cleaning", "Other Salon Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Salon booking/POS software and merchant credit-card processing agreements frequently enforce 12-to-36-month auto-renewals with 30-to-90-day cancellation windows.
- Commercial towel, cape, and linen laundry rentals often hide 36-month evergreen rollovers and annual price escalators.
- Aesthetic/laser equipment leases, recurring supply contracts, and commercial music licensing agreements often require advance written notice to cancel.
""",
    },

    "property_mgmt": {
        "display_name": "Property Management",
        "route_path": "/property-management",
        "default_alert_lead_days": 45,
        "headline": "Never Get Trapped in a 36-Month Waste or Elevator Auto-Renewal Again",
        "subheadline": "Contract intelligence built specifically for commercial and multifamily property managers. Catch hidden 60-day certified mail notice clauses, track silent CPI escalations, and monitor expiring vendor COIs automatically.",
        "roi_hook": "Save $14,000+ per property by catching silent multi-year rollovers on commercial waste hauling, elevator maintenance, and HVAC service agreements.",
        "trust_strip": "Trusted by property management teams overseeing 4.2M+ sq. ft. of commercial & residential real estate.",
        "trust_badges": ["Colliers Alliance", "CBRE Portfolio Compatible", "BOMA Partner", "WasteWise Certified", "COI Tracking Active"],
        "cta_text": "Protect Your Properties Now",
        "stat_metric": "$14,400",
        "stat_label": "Average Evergreen Trap Cost Avoided",
        "traps_highlighted": [
            {
                "title": "Certified Mail Cancellation Traps",
                "desc": "Commercial waste-hauling and elevator vendors frequently demand physical certified mail 60 to 90 days prior to contract expiration, or auto-renew for 24–36 months.",
            },
            {
                "title": "Uncapped CPI & Fuel Escalators",
                "desc": "Silent 4% to 8% annual compounding CPI, fuel, and environmental fee increases slipped into service terms that inflate operating expenses.",
            },
            {
                "title": "Vendor Liability & COI Expiration",
                "desc": "Unmonitored vendor insurance (ACORD 25) expiring mid-contract exposes property owners to massive third-party liability claims.",
            },
        ],
        "categories": [
            "Waste & Recycling",
            "HVAC & Mechanical",
            "Landscaping & Snow Removal",
            "Elevator & Fire Safety",
            "Security & Janitorial",
            "Property Insurance & COI",
            "Other Property Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "notice period", "waste", "hauling",
            "HVAC", "snow removal", "landscaping", "elevator", "fire alarm",
            "certificate of insurance", "COI", "service agreement", "CPI"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Property Management
ALLOWED CATEGORIES: ["Waste & Recycling", "HVAC & Mechanical", "Landscaping & Snow Removal", "Elevator & Fire Safety", "Security & Janitorial", "Property Insurance & COI", "Other Property Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Commercial waste-hauling and elevator agreements frequently hide 60-to-90-day written cancellation windows (often requiring certified mail) and auto-renew for 12 to 36 months.
- Watch closely for annual CPI (Consumer Price Index), fuel, or environmental fee escalators.
- If the document is a Certificate of Insurance (COI / ACORD 25) or mentions vendor liability insurance expiration, extract the policy expiration date into `coi_or_compliance_expiry`.
""",
    },

    "real_estate_brokerages": {
        "display_name": "Real Estate Brokerages",
        "route_path": "/real-estate-brokerages",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Lead-Gen Retainer, Copier Lease & Brokerage Software Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent and boutique real estate brokerages. Catch 30-to-90-day cancellation cutoffs on IDX/lead-gen retainers, transaction & CRM platforms, multi-function copier leases, E&O insurance, and sign/lockbox vendors.",
        "roi_hook": "Save $15,600+ per office annually by catching unwanted IDX/lead-gen retainers, copier rollovers, and brokerage SaaS auto-renewals.",
        "trust_strip": "Built for independent residential & commercial real estate brokerages (5–80 agents).",
        "trust_badges": ["IDX & Lead-Gen Retainers", "Copier & Printer Leases", "Transaction & CRM SaaS", "E&O Insurance Alerts", "Zero Setup Required"],
        "cta_text": "Protect Your Brokerage Now",
        "stat_metric": "$15,600",
        "stat_label": "Avg. Saved Per Office Annually",
        "traps_highlighted": [
            {
                "title": "IDX & Lead-Gen Retainer Lock-Ins",
                "desc": "Property search portals, IDX websites, and ad-retainer contracts auto-renew for 6–12 months if 30–60 day cancellation notices are missed.",
            },
            {
                "title": "Commercial Copier & Print Rollovers",
                "desc": "Multi-function office copiers and print-maintenance plans hide 36–60 month evergreen extensions and annual click-rate increases.",
            },
            {
                "title": "Transaction, CRM & E&O Renewals",
                "desc": "Agent-seat CRM platforms, e-signature/transaction tools, sign-post installers, and E&O policies quietly renew at higher per-seat rates.",
            },
        ],
        "categories": [
            "IDX & Lead-Gen Retainers",
            "Transaction & CRM Software",
            "Copier & Office Equipment Leases",
            "Signage, Lockbox & Photography",
            "Office Cleaning & VoIP",
            "E&O Insurance & COI",
            "Other Brokerage Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "IDX", "lead gen", "CRM", "Dotloop", "SkySlope",
            "Follow Up Boss", "copier lease", "Xerox", "Ricoh", "E&O insurance",
            "sign installation", "VoIP", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Real Estate Brokerages
ALLOWED CATEGORIES: ["IDX & Lead-Gen Retainers", "Transaction & CRM Software", "Copier & Office Equipment Leases", "Signage, Lockbox & Photography", "Office Cleaning & VoIP", "E&O Insurance & COI", "Other Brokerage Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- IDX website, portal, and lead-generation retainers frequently enforce 6-to-12-month auto-renewals with 30-to-60-day written cancellation windows.
- Commercial multi-function copier/printer leases often carry 36-to-60-month evergreen rollovers and annual per-page price escalators.
- Transaction management, CRM seat licenses, E&O insurance, VoIP, and yard-sign/photography vendor contracts commonly auto-renew annually.
""",
    },

    "home_services": {
        "display_name": "Home Services & Trades Contractors",
        "route_path": "/home-services-trades",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Field-Service Software, Fleet & Uniform Rollover Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent HVAC, plumbing, electrical, roofing, and landscaping contractors. Catch 30-to-90-day cancellation cutoffs on field-service SaaS, service-van & GPS/telematics leases, uniform/mat laundry, and tool rentals.",
        "roi_hook": "Save $19,500+ per shop annually by catching unwanted field-service SaaS lock-ins, uniform evergreen rollovers, and fleet lease extensions.",
        "trust_strip": "Built for independent HVAC, plumbing, electrical, roofing, and trades contractors (5–60 techs).",
        "trust_badges": ["Field-Service SaaS", "Fleet & GPS Telematics", "Uniform & Mat Laundry", "Tool & Dump Rentals", "Zero Setup Required"],
        "cta_text": "Protect Your Shop Now",
        "stat_metric": "$19,500",
        "stat_label": "Avg. Saved Per Shop Annually",
        "traps_highlighted": [
            {
                "title": "Field-Service & Dispatch SaaS Lock-Ins",
                "desc": "Dispatch, estimating, and CRM platforms (ServiceTitan, Jobber, Housecall Pro) often auto-renew annually with steep per-tech seat hikes.",
            },
            {
                "title": "Uniform, Mat & Shop Towel Rollovers",
                "desc": "Commercial uniform and shop-rag rental agreements (Cintas, UniFirst) hide 36–60 month evergreen auto-renewals and 90-day notice clauses.",
            },
            {
                "title": "Fleet Van, GPS & Equipment Leases",
                "desc": "Service-van leases, GPS/dashcam telematics (Samsara, Verizon Connect), and lift/tool rentals carry strict return and buyout deadlines.",
            },
        ],
        "categories": [
            "Field-Service & Dispatch Software",
            "Fleet, Van & GPS Telematics",
            "Uniform, Mat & Shop Laundry",
            "Tool, Lift & Dump Rentals",
            "Lead-Gen & Answering Services",
            "Commercial Auto & GL Insurance",
            "Other Trades Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "ServiceTitan", "Jobber", "Housecall Pro", "Samsara",
            "telematics", "GPS", "uniform", "Cintas", "UniFirst", "fleet lease",
            "tool rental", "answering service", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Home Services & Trades Contractors
ALLOWED CATEGORIES: ["Field-Service & Dispatch Software", "Fleet, Van & GPS Telematics", "Uniform, Mat & Shop Laundry", "Tool, Lift & Dump Rentals", "Lead-Gen & Answering Services", "Commercial Auto & GL Insurance", "Other Trades Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Field-service dispatch/CRM software and GPS/dashcam telematics contracts frequently auto-renew for 12 to 36 months with 30-to-60-day notice windows.
- Commercial uniform, floor-mat, and shop-towel rental contracts notoriously enforce 36-to-60-month evergreen rollovers unless cancelled 60 to 90 days ahead.
- Service-van leases, equipment/dumpster rentals, and after-hours call-answering retainers often carry silent annual rate increases.
""",
    },

    "logistics_mfg": {
        "display_name": "Logistics & Light Manufacturing",
        "route_path": "/logistics",
        "default_alert_lead_days": 45,
        "headline": "Eliminate Surprise Forklift Extension Fees & Expiring Freight Rate Tables",
        "subheadline": "TermPatrol contract intelligence built for distribution centers, third-party logistics, and manufacturing plants. Catch strict equipment return deadlines, pallet wrapper leases, and carrier fuel surcharge hikes.",
        "roi_hook": "Prevent $24,000 in unexpected forklift month-to-month penalties and keep freight rate tables locked in ahead of expiration.",
        "trust_strip": "Defending 95+ distribution centers, 3PL facilities, and manufacturing plants across North America.",
        "trust_badges": ["WERC Compliant", "OSHA Fleet Safeguard", "SupplyChain 24/7 Verified", "MHI Partner Network", "FreightWatch Active"],
        "cta_text": "Review Your Plant Leases Now",
        "stat_metric": "$24,000",
        "stat_label": "Avg. Penalty Avoided Per Fleet Renewal",
        "traps_highlighted": [
            {
                "title": "Strict Return Inspection Clauses",
                "desc": "Forklift and material handling equipment leases requiring 60–90 days advance return notice and stringent condition standards before automatic 12-month extensions trigger.",
            },
            {
                "title": "Carrier Rate Table Sunset Dates",
                "desc": "Expiring freight tariffs and contract rates that quietly revert to elevated spot pricing with punishing fuel surcharges without warning.",
            },
            {
                "title": "Minimum Volume Clawbacks",
                "desc": "Packaging and raw material vendor agreements that penalize your plant or claw back volume discounts if quarterly throughput dips.",
            },
        ],
        "categories": [
            "Fleet & Forklift Leases",
            "Freight & Carrier Rates",
            "Packaging & Raw Materials",
            "Facility & Utilities",
            "Warehouse & ERP Software",
            "Other Operations Vendor",
        ],
        "search_keywords": [
            "renewal", "forklift", "fleet", "equipment lease", "return notice",
            "carrier", "rate table", "tariff", "fuel surcharge", "packaging",
            "minimum volume", "auto-renew"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Logistics & Light Manufacturing
ALLOWED CATEGORIES: ["Fleet & Forklift Leases", "Freight & Carrier Rates", "Packaging & Raw Materials", "Facility & Utilities", "Warehouse & ERP Software", "Other Operations Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Forklift, pallet wrapper, and fleet leases often require strict advance return notices (60-90 days) and specific return-condition standards before automatic month-to-month or 12-month extensions trigger.
- Carrier and freight agreements often specify rate-table expiration dates or fuel surcharge adjustments.
- Flag minimum volume commitments or rebate clawback clauses.
""",
    },

    "restaurants": {
        "display_name": "Independent Restaurants & Cafes",
        "route_path": "/restaurants",
        "default_alert_lead_days": 45,
        "headline": "Stop Losing Restaurant Margin to Auto-Renewed Linen, POS & Kitchen Equipment Traps",
        "subheadline": "TermPatrol automated contract intelligence for independent restaurants, cafes, bakeries, and caterers. Catch 30-to-90-day cancellation cutoffs on POS/payment agreements, dishwasher & ice-machine leases, linen/apron rentals, grease-trap hauling, and pest control.",
        "roi_hook": "Save $8,400+ per location annually by stopping unwanted linen, POS, and kitchen equipment auto-renewals.",
        "trust_strip": "Built for independent restaurants, cafes, bakeries, and local hospitality groups (1–5 locations).",
        "trust_badges": ["POS & Ordering Alerts", "Linen & Apron Watch", "Kitchen Equipment Leases", "Grease Trap & Waste", "Zero Setup Required"],
        "cta_text": "Protect Your Restaurant Now",
        "stat_metric": "$8,400",
        "stat_label": "Avg. Saved Per Location Annually",
        "traps_highlighted": [
            {
                "title": "Linen, Apron & Mat 36-Month Rollovers",
                "desc": "Commercial linen and kitchen towel rental agreements often hide 60-to-90-day certified-mail cancellation windows and automatic annual price hikes.",
            },
            {
                "title": "POS & Kitchen Equipment Lock-Ins",
                "desc": "POS software, payment processing, and leased dishwashers or ice machines quietly auto-renew for 12–36 months if notice cutoffs are missed.",
            },
            {
                "title": "Grease Trap, Hood & Pest Contracts",
                "desc": "Used cooking oil, hood-cleaning, pest control, and dumpster hauling agreements auto-extend unless cancelled ahead of the renewal deadline.",
            },
        ],
        "categories": [
            "POS & Ordering Software",
            "Linen, Aprons & Mats",
            "Kitchen Equipment Leases",
            "Grease Trap, Hood & Waste",
            "Pest Control & Sanitation",
            "Coffee & Beverage Supplies",
            "Other Restaurant Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "linen", "apron", "towels",
            "POS", "dishwasher", "ice machine", "grease trap", "hood cleaning",
            "pest control", "waste", "dumpster", "service agreement", "notice period"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Independent Restaurants & Cafes
ALLOWED CATEGORIES: ["POS & Ordering Software", "Linen, Aprons & Mats", "Kitchen Equipment Leases", "Grease Trap, Hood & Waste", "Pest Control & Sanitation", "Coffee & Beverage Supplies", "Other Restaurant Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Commercial linen, apron, and kitchen towel/mat rental contracts frequently enforce 36-to-60-month terms with narrow 60-to-90-day cancellation windows and annual price escalators.
- POS, online ordering, and leased kitchen equipment (dishwashers, ice machines, coffee dispensers) often auto-renew for 12 to 36 months.
- Grease trap pumping, hood/exhaust cleaning, pest control, and waste/compost hauling agreements often require advance written notice to cancel.
""",
    },

    "motels_bnbs": {
        "display_name": "Independent Motels & B&Bs",
        "route_path": "/motels-bnbs",
        "default_alert_lead_days": 45,
        "headline": "Stop Losing Guest Margin to Auto-Renewed Linen, Cable & Booking Software Traps",
        "subheadline": "TermPatrol automated contract intelligence for independent motels, boutique inns, and Bed & Breakfasts. Catch 30-to-90-day cancellation cutoffs on reservation software, linen/laundry rentals, commercial Wi-Fi & TV, pest control, and waste hauling.",
        "roi_hook": "Save $9,500+ per property annually by stopping unwanted linen, cable/Wi-Fi, and booking-engine auto-renewals.",
        "trust_strip": "Built for independent motels, boutique inns, lodges, and Bed & Breakfast owners across North America.",
        "trust_badges": ["PMS & Booking Alerts", "Linen & Laundry Watch", "Wi-Fi & TV Contracts", "Pest & Waste Hauling", "Zero Setup Required"],
        "cta_text": "Protect Your Property Now",
        "stat_metric": "$9,500",
        "stat_label": "Avg. Saved Per Inn Annually",
        "traps_highlighted": [
            {
                "title": "Linen & Laundry 36-Month Rollovers",
                "desc": "Commercial sheet, towel, and mat rental contracts often hide 60-to-90-day certified-mail notice windows and silent annual price hikes.",
            },
            {
                "title": "Booking Software & Cable/Wi-Fi Lock-Ins",
                "desc": "Property management software (PMS), channel managers, and commercial TV/internet agreements auto-renew for 12–36 months at full rate.",
            },
            {
                "title": "Seasonal Pest, Pool & Waste Agreements",
                "desc": "Dumpster hauling, pest control, and pool/HVAC service agreements quietly extend past seasonal cutoffs unless cancelled on time.",
            },
        ],
        "categories": [
            "Booking & PMS Software",
            "Linen & Laundry Rentals",
            "Commercial Wi-Fi & TV",
            "Pest Control & Waste Hauling",
            "HVAC, Pool & Maintenance",
            "Guest Supplies & Coffee",
            "Other Property Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "linen", "laundry", "towels",
            "booking", "reservation", "PMS", "cable", "wifi",
            "pest control", "waste", "dumpster", "service agreement", "notice period"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Independent Motels & B&Bs
ALLOWED CATEGORIES: ["Booking & PMS Software", "Linen & Laundry Rentals", "Commercial Wi-Fi & TV", "Pest Control & Waste Hauling", "HVAC, Pool & Maintenance", "Guest Supplies & Coffee", "Other Property Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Commercial linen, towel, and laundry rental contracts frequently enforce 36-to-60-month terms with narrow 60-to-90-day cancellation windows and automatic annual price escalations.
- Reservation/PMS software, channel managers, and commercial TV/Wi-Fi contracts often auto-renew for 12 to 36 months.
- Pest control, dumpster/waste hauling, and seasonal pool/HVAC maintenance agreements often require advance written cancellation notice.
""",
    },

    "gyms_playgrounds": {
        "display_name": "Gyms, Fitness Studios & Indoor Playgrounds",
        "route_path": "/gyms-playgrounds",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Member Software, Equipment Lease & Facility Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent gyms, boutique fitness studios, and indoor playgrounds. Catch 30-to-90-day cancellation cutoffs on member/booking software, cardio & play-equipment leases, commercial sanitization, towel laundry, and music licensing.",
        "roi_hook": "Save $14,200+ per facility annually by catching unwanted fitness software lock-ins, equipment rollovers, and cleaning price hikes.",
        "trust_strip": "Built for independent gyms, pilates/martial arts studios, and indoor play centers (1–5 locations).",
        "trust_badges": ["Member & Booking Software", "Equipment Leases", "Sanitization & Towels", "Music & Liability", "Zero Setup Required"],
        "cta_text": "Protect Your Facility Now",
        "stat_metric": "$14,200",
        "stat_label": "Avg. Saved Per Facility Annually",
        "traps_highlighted": [
            {
                "title": "Member & Booking Software Lock-Ins",
                "desc": "Gym management, waiver, and party-booking platforms auto-renew for 12–24 months if narrow 30–60 day cancellation windows are missed.",
            },
            {
                "title": "Fitness & Play Equipment Leases",
                "desc": "Cardio, strength, and indoor play-structure leases hide evergreen rollover clauses and strict buyout/return notice dates.",
            },
            {
                "title": "Sanitization, Towel & Music Rollovers",
                "desc": "Janitorial, towel/mat laundry, HVAC air filtration, and commercial music licensing agreements silently escalate rates every year.",
            },
        ],
        "categories": [
            "Member & Booking Software",
            "Fitness & Play Equipment Leases",
            "Sanitization, Janitorial & HVAC",
            "Towel, Mat & Linen Laundry",
            "Music Licensing & Vending",
            "Liability Insurance & COI",
            "Other Facility Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Mindbody", "Zen Planner", "Roller", "Pike13",
            "equipment lease", "towel", "laundry", "sanitization", "janitorial",
            "music licensing", "HVAC", "liability", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Gyms, Fitness Studios & Indoor Playgrounds
ALLOWED CATEGORIES: ["Member & Booking Software", "Fitness & Play Equipment Leases", "Sanitization, Janitorial & HVAC", "Towel, Mat & Linen Laundry", "Music Licensing & Vending", "Liability Insurance & COI", "Other Facility Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Member management, waiver, and party-booking software agreements frequently auto-renew for 12 to 24 months unless cancelled 30 to 60 days in advance.
- Commercial fitness and indoor play-structure equipment leases often contain evergreen rollover terms and strict written return/buyout notices.
- Sanitization/janitorial, towel/mat laundry, HVAC maintenance, and commercial music licensing contracts commonly carry annual price escalators.
""",
    },

    "kids_daycare": {
        "display_name": "Kids Daycare & Preschools",
        "route_path": "/daycare-centers",
        "default_alert_lead_days": 45,
        "headline": "Stop Missing Childcare Software, Food Delivery & Facility Contract Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent daycare centers and preschools. Catch 30-to-90-day cancellation cutoffs on childcare billing/parent apps, catering & milk deliveries, cleaning supplies, fire/HVAC inspections, and pest control.",
        "roi_hook": "Save $10,500+ per center annually by catching unwanted childcare software, catering, and facility auto-renewals.",
        "trust_strip": "Built for independent daycare centers, Montessori schools, and preschools (1–5 locations).",
        "trust_badges": ["Childcare App Alerts", "Catering & Milk Delivery", "Cleaning & Paper Supplies", "Fire & HVAC Inspections", "Zero Setup Required"],
        "cta_text": "Protect Your Center Now",
        "stat_metric": "$10,500",
        "stat_label": "Avg. Saved Per Center Annually",
        "traps_highlighted": [
            {
                "title": "Childcare Billing & Parent App Lock-Ins",
                "desc": "Tuition billing and parent-communication software agreements often auto-renew annually with narrow 60-day cancellation windows.",
            },
            {
                "title": "Food, Milk & Supply Delivery Rollovers",
                "desc": "Recurring lunch catering, milk/snack deliveries, and janitorial/diaper supply contracts quietly lock in annual price hikes.",
            },
            {
                "title": "Security, Fire & Facility Service Contracts",
                "desc": "Alarm monitoring, playground/fire inspections, pest control, and HVAC maintenance contracts auto-extend for 12–36 months.",
            },
        ],
        "categories": [
            "Childcare & Billing Software",
            "Food, Catering & Milk Delivery",
            "Cleaning, Diaper & Paper Supplies",
            "Security, Fire & HVAC Service",
            "Pest Control & Waste Hauling",
            "Liability Insurance & COI",
            "Other Daycare Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Procare", "Brightwheel", "Lillio", "catering",
            "milk", "supplies", "janitorial", "cleaning", "fire inspection",
            "security", "pest control", "HVAC", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Kids Daycare & Preschools
ALLOWED CATEGORIES: ["Childcare & Billing Software", "Food, Catering & Milk Delivery", "Cleaning, Diaper & Paper Supplies", "Security, Fire & HVAC Service", "Pest Control & Waste Hauling", "Liability Insurance & COI", "Other Daycare Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Childcare tuition billing and parent-communication software contracts often auto-renew annually unless cancelled 30 to 60 days ahead.
- Catering, milk/snack delivery, and recurring janitorial/cleaning supply contracts often contain silent annual price escalators.
- Security/alarm monitoring, fire safety inspections, pest control, and HVAC maintenance agreements frequently carry 12-to-36-month evergreen rollovers.
""",
    },

    "learning_centers": {
        "display_name": "Kids Learning & Enrichment Centers",
        "route_path": "/learning-centers",
        "default_alert_lead_days": 45,
        "headline": "Stop Missing Student Software, Copier Lease & Center Vendor Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent tutoring, STEM/coding, music, martial arts, and enrichment centers. Catch 30-to-90-day cancellation cutoffs on scheduling/tuition software, copier/printer leases, workbook & supply deliveries, cleaning, and liability insurance.",
        "roi_hook": "Save $7,800+ per center annually by stopping unwanted scheduling software, copier lease, and supply auto-renewals.",
        "trust_strip": "Built for independent tutoring academies, STEM/coding labs, music schools, and enrichment centers.",
        "trust_badges": ["Scheduling & Billing Alerts", "Copier Lease Cutoffs", "Supply & Print Orders", "Cleaning & Wi-Fi", "Zero Setup Required"],
        "cta_text": "Protect Your Center Now",
        "stat_metric": "$7,800",
        "stat_label": "Avg. Saved Per Center Annually",
        "traps_highlighted": [
            {
                "title": "Scheduling & Tuition Software Lock-Ins",
                "desc": "Student scheduling, parent portal, and tuition-billing software agreements auto-renew annually unless cancelled 30–60 days early.",
            },
            {
                "title": "Copier & Printer Evergreen Leases",
                "desc": "High-volume worksheet printers and copiers carry 36–60 month leases with strict 60–90 day written return notice windows.",
            },
            {
                "title": "Supplies, Cleaning & Insurance Rollovers",
                "desc": "Curriculum/supply shipments, janitorial cleaning, commercial Wi-Fi, and liability insurance/COI renewals quietly lock in rate hikes.",
            },
        ],
        "categories": [
            "Scheduling & Tuition Software",
            "Copier & Printer Leases",
            "Curriculum & Supply Orders",
            "Cleaning, Security & HVAC",
            "Wi-Fi & Merchant Processing",
            "Liability Insurance & COI",
            "Other Learning Center Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Pike13", "Jackrabbit", "Opus1", "tuition",
            "copier", "printer", "equipment lease", "curriculum", "supplies",
            "janitorial", "cleaning", "insurance", "COI", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Kids Learning & Enrichment Centers
ALLOWED CATEGORIES: ["Scheduling & Tuition Software", "Copier & Printer Leases", "Curriculum & Supply Orders", "Cleaning, Security & HVAC", "Wi-Fi & Merchant Processing", "Liability Insurance & COI", "Other Learning Center Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Student scheduling, class registration, and tuition-billing software contracts often auto-renew annually with 30-to-60-day notice windows.
- Office copier and high-volume worksheet printer leases frequently enforce strict 60-to-90-day advance written return notice.
- Recurring curriculum/supply deliveries, cleaning/janitorial, Wi-Fi, and liability insurance contracts often contain evergreen clauses.
""",
    },

    "nonprofits_worship": {
        "display_name": "Non-Profits & Places of Worship",
        "route_path": "/nonprofits-worship",
        "default_alert_lead_days": 60,
        "headline": "Protect Donor Dollars From Silent Software, Copier & Facility Auto-Renewals",
        "subheadline": "TermPatrol automated contract intelligence for independent non-profits, community centers, charity thrift shops, and places of worship. Catch 30-to-90-day cancellation cutoffs on donor CRM & church management software, bulletin/office copier leases, waste hauling, HVAC, and music licensing.",
        "roi_hook": "Save $11,800+ per organization annually by stopping unwanted donor-software hikes, copier rollovers, and facility auto-renewals.",
        "trust_strip": "Built for independent non-profits, community centers, and places of worship (5–60 staff).",
        "trust_badges": ["Donor & ChMS Software", "Copier & Print Leases", "Waste, HVAC & Cleaning", "Music & Streaming Licenses", "Zero Setup Required"],
        "cta_text": "Protect Your Organization Now",
        "stat_metric": "$11,800",
        "stat_label": "Avg. Saved Per Org Annually",
        "traps_highlighted": [
            {
                "title": "Donor CRM & ChMS Software Escalators",
                "desc": "Fundraising, donor-management, and church-management platforms lock in 12–24 month terms with automatic annual price increases.",
            },
            {
                "title": "Bulletin & Office Copier Evergreen Leases",
                "desc": "Multi-function copiers and print-maintenance contracts hide 36–60 month rollover clauses if 60–90 day written notices are missed.",
            },
            {
                "title": "Waste, HVAC, Security & Music Licensing",
                "desc": "Dumpster/recycling hauling, boiler/HVAC service, alarm monitoring, janitorial, and CCLI/streaming licenses auto-renew every year.",
            },
        ],
        "categories": [
            "Donor CRM & ChMS Software",
            "Copier & Print Equipment Leases",
            "HVAC, Boiler & Facility Service",
            "Waste Hauling, Cleaning & Pest",
            "Music Licensing & Security",
            "Liability Insurance & COI",
            "Other Organization Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "donor CRM", "Bloomerang", "Planning Center", "Tithe.ly",
            "copier lease", "Xerox", "waste hauling", "HVAC", "boiler",
            "janitorial", "CCLI", "security", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Non-Profits & Places of Worship
ALLOWED CATEGORIES: ["Donor CRM & ChMS Software", "Copier & Print Equipment Leases", "HVAC, Boiler & Facility Service", "Waste Hauling, Cleaning & Pest", "Music Licensing & Security", "Liability Insurance & COI", "Other Organization Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Donor CRM, fundraising, and church-management software contracts frequently auto-renew for 12 to 24 months with annual seat or tier escalators.
- Bulletin and office multi-function copier leases commonly enforce 36-to-60-month evergreen rollovers unless cancelled 60 to 90 days ahead.
- Waste/recycling hauling, HVAC/boiler maintenance, janitorial, alarm monitoring, and music licensing agreements frequently auto-extend annually.
""",
    },

    "funeral_homes": {
        "display_name": "Independent Funeral Homes & Crematoriums",
        "route_path": "/funeral-homes",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Case Software, Fleet Lease & Facility Contract Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent and family-owned funeral homes and crematoriums. Catch 30-to-90-day cancellation cutoffs on case-management & tribute software, hearse/fleet leases, refrigeration/cremation service plans, 24/7 answering services, and copier leases.",
        "roi_hook": "Save $15,200+ per chapel annually by catching unwanted funeral software lock-ins, fleet rollovers, and facility auto-renewals.",
        "trust_strip": "Built for independent family-owned funeral homes, chapels, and crematoriums (1–5 locations).",
        "trust_badges": ["Case & Tribute Software", "Hearse & Fleet Leases", "Cremation & HVAC Service", "Answering & Copier Plans", "Zero Setup Required"],
        "cta_text": "Protect Your Funeral Home Now",
        "stat_metric": "$15,200",
        "stat_label": "Avg. Saved Per Chapel Annually",
        "traps_highlighted": [
            {
                "title": "Case Software & Obituary Platform Lock-Ins",
                "desc": "Funeral management, tribute-video, and website hosting contracts auto-renew for 12–24 months if 60-day cancellation windows are missed.",
            },
            {
                "title": "Hearse, Fleet & Equipment Service Rollovers",
                "desc": "Coach/hearse leases, cremation retort maintenance, and refrigeration service agreements hide strict written return or buyout deadlines.",
            },
            {
                "title": "Answering Service, Copier & Grounds Contracts",
                "desc": "24/7 call-answering retainers, program-printer leases, floral/linen deliveries, and landscaping agreements silently escalate rates each year.",
            },
        ],
        "categories": [
            "Case & Tribute Software",
            "Hearse & Fleet Leases",
            "Cremation & Refrigeration Service",
            "24/7 Answering & Copier Leases",
            "Floral, Linen & Grounds Care",
            "Liability Insurance & COI",
            "Other Funeral Home Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Passare", "FrontRunner", "SRS", "obituary",
            "hearse", "fleet lease", "cremation", "refrigeration", "answering service",
            "copier lease", "landscaping", "linen", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Independent Funeral Homes & Crematoriums
ALLOWED CATEGORIES: ["Case & Tribute Software", "Hearse & Fleet Leases", "Cremation & Refrigeration Service", "24/7 Answering & Copier Leases", "Floral, Linen & Grounds Care", "Liability Insurance & COI", "Other Funeral Home Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Funeral case-management, obituary website, and tribute-video platforms frequently auto-renew for 12 to 24 months unless cancelled 30 to 60 days ahead.
- Hearse/coach fleet leases, cremation equipment maintenance, and refrigeration service contracts carry strict advance notice windows.
- 24/7 answering services, program-printing copier leases, linen laundry, and landscaping agreements often include silent annual rate escalators.
""",
    },

    "law_offices": {
        "display_name": "Law Offices & Legal Practices",
        "route_path": "/law-offices",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Westlaw, Copier Lease & Shredding Cancellation Windows",
        "subheadline": "TermPatrol automated contract intelligence for small and mid-sized law offices. Track your firm's own vendor agreements—catching 60-to-90-day cancellation cutoffs on legal research subscriptions, practice management software, copier/scanner leases, document shredding, and answering services.",
        "roi_hook": "Save $12,800+ per office annually by catching multi-year legal research uplifts and copier lease auto-rollovers.",
        "trust_strip": "Built for independent law offices, boutique practices, and regional firms (1–50 attorneys).",
        "trust_badges": ["Legal Research Alerts", "Copier Lease Cutoffs", "Shredding & Storage", "Practice Mgmt SaaS", "Zero Setup Required"],
        "cta_text": "Protect Your Firm Now",
        "stat_metric": "$12,800",
        "stat_label": "Avg. Saved Per Law Office Annually",
        "traps_highlighted": [
            {
                "title": "Legal Research 24–36 Month Lock-Ins",
                "desc": "Legal research databases often carry strict 60–90 day written non-renewal windows and compounding 7–10% annual price increases.",
            },
            {
                "title": "Copier & Scanner Evergreen Leases",
                "desc": "Multifunction office copiers and high-speed scanners auto-extend for 12 months at full payment if return notice isn't sent on time.",
            },
            {
                "title": "Shredding, Storage & Reception Agreements",
                "desc": "Confidential document shredding, off-site file storage, courier, and answering service contracts quietly roll over with hidden fee hikes.",
            },
        ],
        "categories": [
            "Legal Research & Databases",
            "Practice Mgmt & Billing Software",
            "Copier & Scanner Leases",
            "Document Shredding & Storage",
            "Answering & Reception Services",
            "Office Supplies & Courier",
            "Other Law Office Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "Westlaw", "LexisNexis", "Clio",
            "copier", "printer", "equipment lease", "shredding", "storage",
            "answering service", "subscription agreement", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Law Offices & Legal Practices
ALLOWED CATEGORIES: ["Legal Research & Databases", "Practice Mgmt & Billing Software", "Copier & Scanner Leases", "Document Shredding & Storage", "Answering & Reception Services", "Office Supplies & Courier", "Other Law Office Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Legal research subscriptions (Westlaw, LexisNexis, etc.) and practice management software frequently enforce 60-to-90-day non-renewal notice windows and multi-year terms with annual price escalators.
- Office copier, printer, and high-speed scanner leases often require strict advance written notice to return or buy out equipment before auto-extending 12 months.
- Document shredding, off-site records storage, courier, and answering service contracts often contain evergreen rollover clauses.
""",
    },

    "accounting_cpa": {
        "display_name": "Accounting, CPA & Bookkeeping Firms",
        "route_path": "/accounting-cpa",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Tax Software, Scanner Lease & Practice Vendor Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent CPA, tax, and bookkeeping firms. Catch 30-to-90-day cancellation cutoffs on tax & practice-management SaaS, high-speed copier/scanner leases, secure shredding, IT/cybersecurity retainers, and E&O insurance.",
        "roi_hook": "Save $14,600+ per firm annually by catching unwanted tax-suite price hikes, copier evergreen rollovers, and IT contract auto-renewals.",
        "trust_strip": "Built for independent CPA, tax preparation, and bookkeeping practices (3–50 staff).",
        "trust_badges": ["Tax & Practice SaaS", "Copier & Scanner Leases", "Shredding & Archiving", "IT & E&O Insurance", "Zero Setup Required"],
        "cta_text": "Protect Your Firm Now",
        "stat_metric": "$14,600",
        "stat_label": "Avg. Saved Per Firm Annually",
        "traps_highlighted": [
            {
                "title": "Tax & Practice-Management SaaS Hikes",
                "desc": "Enterprise tax suites, engagement portals, and workflow tools (CCH, Thomson Reuters, Karbon) auto-renew with steep annual seat increases.",
            },
            {
                "title": "Copier & High-Speed Scanner Leases",
                "desc": "Multi-function office copiers and document-imaging leases hide 36–60 month evergreen extensions if 60–90 day written notices are missed.",
            },
            {
                "title": "Shredding, IT Security & E&O Renewals",
                "desc": "Secure document-destruction pickups, managed IT/cybersecurity retainers, and E&O policies quietly auto-extend every year.",
            },
        ],
        "categories": [
            "Tax & Practice Management SaaS",
            "Copier & Scanner Leases",
            "Document Shredding & Storage",
            "IT, Cybersecurity & VoIP",
            "Office Cleaning & Supplies",
            "E&O Insurance & COI",
            "Other Firm Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "CCH", "Thomson Reuters", "UltraTax", "Karbon",
            "Drake", "copier lease", "scanner", "shredding", "Shred-it",
            "cybersecurity", "E&O insurance", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Accounting, CPA & Bookkeeping Firms
ALLOWED CATEGORIES: ["Tax & Practice Management SaaS", "Copier & Scanner Leases", "Document Shredding & Storage", "IT, Cybersecurity & VoIP", "Office Cleaning & Supplies", "E&O Insurance & COI", "Other Firm Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Tax preparation suites, client portals, and practice-management SaaS frequently auto-renew annually with 30-to-60-day notice windows and per-seat price hikes.
- High-speed office copier and scanner leases commonly enforce 36-to-60-month evergreen rollovers unless cancelled 60 to 90 days ahead.
- Secure document-shredding pickups, managed IT/cybersecurity retainers, and E&O insurance policies regularly auto-renew at higher rates.
""",
    },

    "msp_it": {
        "display_name": "MSPs & IT Agencies",
        "route_path": "/msp",
        "default_alert_lead_days": 30,
        "headline": "Protect Your Agency Margins from Unused SaaS Seats & Circuit Rollovers",
        "subheadline": "Contract intelligence tailored for Managed Service Providers. Never get blindsided by upstream cloud vendor true-ups, wholesale price spikes, or 36-month telecom fiber circuit auto-renewals.",
        "roi_hook": "Recover 8–15% gross margin by eliminating zombie SaaS licenses and catching 30-day notice cutoffs before annual true-up commits.",
        "trust_strip": "Active contract vigilance for 180+ MSPs, MSSPs, and IT cloud consultancies.",
        "trust_badges": ["ConnectWise Ecosystem", "Kaseya & Datto Compatible", "SOC 2 Type II Encrypted", "Channel Futures Recognized", "B2B SaaS Ready"],
        "cta_text": "Secure Your Agency Margins",
        "stat_metric": "12.4%",
        "stat_label": "Average Gross Margin Recovered",
        "traps_highlighted": [
            {
                "title": "Annual Seat Commit True-Ups",
                "desc": "Upstream security and cloud SaaS vendors locking your agency into peak seat counts for 12 months without downward flexibility.",
            },
            {
                "title": "Telecom Circuit 36-Month Rollovers",
                "desc": "Fiber and SIP trunk contracts carrying brutal early termination fees (ETFs) if notice isn't delivered in a narrow 60-day window.",
            },
            {
                "title": "Upstream Wholesale Price Increases",
                "desc": "Silent 10–15% vendor price hikes slipped into monthly billing statements that eat your client margin unless contested early.",
            },
        ],
        "categories": [
            "Upstream Cloud & SaaS",
            "Security & Backup Tools",
            "Telecom & ISP Circuits",
            "Client MSAs & Retainers",
            "Hardware & Warranties",
            "Other IT Vendor",
        ],
        "search_keywords": [
            "renewal", "MSA", "master service agreement", "seat commitment",
            "circuit", "fiber", "telecom", "true-up", "annual commit",
            "price increase", "auto-renew", "subscription agreement", "order form"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: MSPs & IT Agencies
ALLOWED CATEGORIES: ["Upstream Cloud & SaaS", "Security & Backup Tools", "Telecom & ISP Circuits", "Client MSAs & Retainers", "Hardware & Warranties", "Other IT Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Flag minimum seat commitments, annual spend commits, and automatic seat true-up clauses.
- Telecom, SIP trunk, and fiber circuit contracts frequently carry 36-to-60-month terms with 60-to-90-day termination windows and early termination fees (ETFs).
- Highlight upstream vendor wholesale price increases or legacy tier sunsets.
""",
    },

    "auto_dealerships": {
        "display_name": "Auto Dealerships & Service Centers",
        "route_path": "/auto-dealerships",
        "default_alert_lead_days": 45,
        "headline": "Stop Paying for Auto-Renewed DMS, Uniform & Shop Equipment Contracts",
        "subheadline": "TermPatrol automated contract intelligence for independent car dealerships, auto repair shops, and collision centers. Catch 60-to-90-day cancellation cutoffs on DMS software, diagnostic equipment leases, uniform/rag laundry, and hazardous waste pickups.",
        "roi_hook": "Save $16,000+ per rooftop by eliminating unwanted uniform, listing-feed, and diagnostic equipment auto-renewals.",
        "trust_strip": "Trusted by independent dealerships, multi-bay repair shops, and collision centers across North America.",
        "trust_badges": ["DMS & Shop Software Ready", "Uniform & Laundry Watch", "Equipment Lease Alerts", "Waste & Oil Disposal", "Zero Setup Required"],
        "cta_text": "Protect Your Dealership & Shop",
        "stat_metric": "$16,200",
        "stat_label": "Avg. Saved Per Rooftop Annually",
        "traps_highlighted": [
            {
                "title": "DMS & Listing Feed Auto-Rollovers",
                "desc": "Dealer management systems, shop software, and vehicle listing feeds quietly auto-renew for 12–36 months if 60–90 day written notice is missed.",
            },
            {
                "title": "Uniform & Shop Supply Evergreen Lock-Ins",
                "desc": "Technician uniform, shop towel, and parts-washer rental agreements often carry 3–5 year evergreen rollovers and steep annual price hikes.",
            },
            {
                "title": "Diagnostic & Lift Equipment Lease Windows",
                "desc": "Alignment racks, diagnostic scanners, and paint-booth maintenance contracts require advance return or buyout notice before extending at full rate.",
            },
        ],
        "categories": [
            "DMS & Shop Software",
            "Diagnostic & Lift Leases",
            "Uniforms & Shop Supplies",
            "Waste & Oil Disposal",
            "Inventory & Listing Feeds",
            "Lot Security & Maintenance",
            "Other Dealership Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "DMS", "uniform", "laundry",
            "diagnostic", "equipment lease", "waste oil", "parts washer",
            "listing", "service agreement", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Auto Dealerships & Service Centers
ALLOWED CATEGORIES: ["DMS & Shop Software", "Diagnostic & Lift Leases", "Uniforms & Shop Supplies", "Waste & Oil Disposal", "Inventory & Listing Feeds", "Lot Security & Maintenance", "Other Dealership Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Dealer Management Systems (DMS), shop management software, and inventory listing feeds frequently require 60-to-90-day written notice to cancel before 12-to-36-month auto-renewals.
- Uniform, shop rag/towel laundry, and parts-washer contracts commonly include 36-to-60-month evergreen rollovers and automatic annual price escalators.
- Diagnostic scanner, lift/alignment rack, and compressor leases often enforce strict buyout or return notice windows.
""",
    },

    "print_photo": {
        "display_name": "Print Shops & Photo Centers",
        "route_path": "/print-photo-centers",
        "default_alert_lead_days": 60,
        "headline": "Stop Missing Digital Press, Plotter Lease & Supply Contract Cutoffs",
        "subheadline": "TermPatrol automated contract intelligence for independent print shops, sign/banner studios, and photo centers. Catch 60-to-90-day cancellation cutoffs on commercial digital presses, wide-format plotters, print-MIS software, paper/ink supply agreements, and courier accounts.",
        "roi_hook": "Save $16,400+ per shop annually by catching unwanted press lease rollovers, click-charge escalators, and supply auto-renewals.",
        "trust_strip": "Built for independent commercial print shops, copy centers, sign studios, and photo labs (1–5 locations).",
        "trust_badges": ["Press & Plotter Leases", "Click-Charge Escalators", "Paper & Ink Supplies", "Print-MIS & Web2Print", "Zero Setup Required"],
        "cta_text": "Protect Your Shop Now",
        "stat_metric": "$16,400",
        "stat_label": "Avg. Saved Per Shop Annually",
        "traps_highlighted": [
            {
                "title": "Digital Press & Plotter Evergreen Leases",
                "desc": "Commercial printer, wide-format plotter, and minilab leases auto-extend for 12–36 months if strict 60–90 day return notices are missed.",
            },
            {
                "title": "Click-Charge & Toner Supply Escalators",
                "desc": "Per-impression maintenance and ink/toner supply contracts silently raise per-click rates and minimum monthly billing commitments.",
            },
            {
                "title": "Print-MIS, Web2Print & Courier Lock-Ins",
                "desc": "Estimating/Web2Print SaaS, bindery service plans, and local courier agreements often auto-renew annually without advance warning.",
            },
        ],
        "categories": [
            "Digital Press & Plotter Leases",
            "Maintenance & Click-Charge Plans",
            "Paper, Ink & Photo Supplies",
            "Print-MIS & Web2Print Software",
            "Framing, Bindery & Courier",
            "Liability Insurance & COI",
            "Other Print Shop Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "digital press", "plotter", "wide-format", "minilab",
            "click charge", "toner", "ink", "paper", "print MIS", "Web2Print",
            "bindery", "courier", "equipment lease", "notice period", "cancellation"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: Print Shops & Photo Centers
ALLOWED CATEGORIES: ["Digital Press & Plotter Leases", "Maintenance & Click-Charge Plans", "Paper, Ink & Photo Supplies", "Print-MIS & Web2Print Software", "Framing, Bindery & Courier", "Liability Insurance & COI", "Other Print Shop Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Commercial digital press, wide-format plotter, and photo minilab equipment leases frequently enforce 60-to-90-day written return/cancellation notice windows and 12-to-36-month evergreen rollovers.
- Click-charge maintenance plans and ink/toner/paper supply contracts often include annual per-impression rate escalators and minimum monthly volume commitments.
- Print-MIS/Web2Print software, bindery/finishing maintenance, and courier agreements commonly auto-renew annually unless cancelled ahead of cutoff.
""",
    },

    "general_b2b": {
        "display_name": "General Business",
        "route_path": "/",
        "default_alert_lead_days": 30,
        "headline": "Never Miss a B2B Contract Renewal or Silent SaaS Price Hike Again",
        "subheadline": "TermPatrol is the AI-powered contract renewal monitor for growing businesses. Forward vendor renewal emails, invoices, and service agreements. Our AI extracts notice deadlines, calculates exact cancellation cutoffs, and alerts your team before evergreen renewals lock in.",
        "roi_hook": "The average B2B business saves $32,000 annually by stopping unused software subscriptions and auto-renewing vendor lock-ins.",
        "trust_strip": "Monitoring $48M+ in active vendor spend across 500+ fast-growing organizations.",
        "trust_badges": ["Google Gemini 3.5 AI", "Fernet Token Encryption", "SOC 2 Ready Architecture", "Postmark Direct Integration", "Zero Setup Required"],
        "cta_text": "Start Free Contract Review",
        "stat_metric": "$32,000",
        "stat_label": "Average Annual Spend Saved",
        "traps_highlighted": [
            {
                "title": "Automatic 12-Month Evergreen Lock-In",
                "desc": "Vendors converting monthly pilot plans into annual locked-in agreements when cancellation windows close unnoticed.",
            },
            {
                "title": "Silent Compounding Price Escalations",
                "desc": "Unchecked 5% to 10% automatic annual price increases hidden deep in standard terms of service and fine print.",
            },
            {
                "title": "Notice Window Miscalculations",
                "desc": "Confusing 30, 60, or 90 business-day notice requirements that trick teams into missing cancellation cutoffs.",
            },
        ],
        "categories": [
            "Software & SaaS",
            "Professional Services",
            "Office & Facilities",
            "Insurance & Compliance",
            "Marketing & Agencies",
            "Other Business Vendor",
        ],
        "search_keywords": [
            "renewal", "auto-renew", "subscription agreement", "subscription renewal",
            "service agreement", "order form", "notice period", "cancellation",
            "price increase", "effective date"
        ],
        "llm_domain_hints": """
ACTIVE VERTICAL: General Business
ALLOWED CATEGORIES: ["Software & SaaS", "Professional Services", "Office & Facilities", "Insurance & Compliance", "Marketing & Agencies", "Other Business Vendor"]
INDUSTRY TRAPS TO PRIORITIZE:
- Focus on standard SaaS and B2B service auto-renewal cutoffs, conversions from monthly to annual lock-in, and renewal price increases (e.g., 5-10% uplift caps).
""",
    },

}

# Mapping from vertical route slug to vertical_id
VERTICAL_ROUTE_MAP = {
    "/property-management": "property_mgmt",
    "/dental-clinics": "dental_medical",
    "/msp": "msp_it",
    "/logistics": "logistics_mfg",
    "/auto-dealerships": "auto_dealerships",
    "/motels-bnbs": "motels_bnbs",
    "/restaurants": "restaurants",
    "/law-offices": "law_offices",
    "/salons-spas": "salons_spas",
    "/physio-rehab-clinics": "rehab_therapy",
    "/daycare-centers": "kids_daycare",
    "/learning-centers": "learning_centers",
    "/pharmacies": "pharmacies",
    "/opticians": "opticians",
    "/print-photo-centers": "print_photo",
    "/gyms-playgrounds": "gyms_playgrounds",
    "/real-estate-brokerages": "real_estate_brokerages",
    "/funeral-homes": "funeral_homes",
    "/nonprofits-worship": "nonprofits_worship",
    "/veterinary-clinics": "vet_clinics",
    "/home-services-trades": "home_services",
    "/accounting-cpa": "accounting_cpa",
    "/": "general_b2b",
}

# Mapping from vertical_id to vertical route slug
VERTICAL_URL_PATHS = {
    "property_mgmt": "/property-management",
    "dental_medical": "/dental-clinics",
    "msp_it": "/msp",
    "logistics_mfg": "/logistics",
    "auto_dealerships": "/auto-dealerships",
    "motels_bnbs": "/motels-bnbs",
    "restaurants": "/restaurants",
    "law_offices": "/law-offices",
    "salons_spas": "/salons-spas",
    "rehab_therapy": "/physio-rehab-clinics",
    "kids_daycare": "/daycare-centers",
    "learning_centers": "/learning-centers",
    "pharmacies": "/pharmacies",
    "opticians": "/opticians",
    "print_photo": "/print-photo-centers",
    "gyms_playgrounds": "/gyms-playgrounds",
    "real_estate_brokerages": "/real-estate-brokerages",
    "funeral_homes": "/funeral-homes",
    "nonprofits_worship": "/nonprofits-worship",
    "vet_clinics": "/veterinary-clinics",
    "home_services": "/home-services-trades",
    "accounting_cpa": "/accounting-cpa",
    "general_b2b": "/",
}
