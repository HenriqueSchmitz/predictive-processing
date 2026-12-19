"""Grounded present-day entity pools anchored to late 2026 (no sci-fi or future dates)."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

ANCHOR_DATE = datetime(2026, 12, 18, 14, 0, 0, tzinfo=UTC)

FIRST_NAMES: tuple[str, ...] = (
    "Elena", "Marcus", "Priya", "Daniel", "Hannah", "Carlos", "Nadia", "Trevor",
    "Mei", "Samuel", "Rachel", "Owen", "Fatima", "Lucas", "Claire", "Devon",
    "Sonia", "Victor", "Tessa", "Kieran", "Amina", "Jordan", "Keiko", "Mateo",
    "Lauren", "Ibrahim", "Beatriz", "Caleb", "Ananya", "Graham", "Yael", "Nolan",
)

LAST_NAMES: tuple[str, ...] = (
    "Morales", "Chen", "Patel", "Okafor", "Lindqvist", "Kowalski", "Nguyen", "Bauer",
    "Alvarez", "Mercer", "Haddad", "Takahashi", "Delgado", "Brenner", "Sato", "Whitaker",
    "Ramos", "Fischer", "Kulkarni", "bennett", "Olsen", "Chavez", "Vargas", "Park",
    "Reeves", "Mendez", "Sorensen", "Farouk", "Gallagher", "Kim", "Silva", "Wallace",
)

COMPANIES: tuple[tuple[str, str], ...] = (
    ("Northstar Logistics LLC", "northstarlogistics.com"),
    ("Redwood Precision Supply", "redwoodprecision.com"),
    ("Harborview Packaging Inc", "harborviewpack.com"),
    ("Cascadia Cloud Systems", "cascadiacloud.io"),
    ("Bluecrest Industrial Parts", "bluecrestparts.com"),
    ("Alderbrook Clinical Labs", "alderbrooklabs.org"),
    ("Summit Ridge Freight", "summitridgefreight.com"),
    ("Meridian Office Solutions", "meridianoffice.com"),
    ("Clearwater Telemetry Co", "clearwatertelemetry.com"),
    ("Oakridge Medical Distribution", "oakridgemed.com"),
    ("Silverline Paper & Print", "silverlineprint.com"),
    ("Pinnacle Cold Chain Corp", "pinnaclecoldchain.com"),
    ("Crestview Facility Services", "crestviewfacilities.com"),
    ("Vanguard Legal Discovery", "vanguarddiscovery.com"),
    ("Greenbelt Irrigation Controls", "greenbeltcontrols.com"),
    ("Bayshore Analytics Group", "bayshoreanalytics.com"),
)

INTERNAL_ORG_DOMAIN = "hartwellops.com"

DEPARTMENTS: tuple[str, ...] = (
    "Engineering", "Finance", "Operations", "Clinical Admin", "Legal",
    "Supply Chain", "Facilities", "Product Analytics", "Customer Support",
)

CITIES: tuple[str, ...] = (
    "Seattle, WA", "Austin, TX", "Chicago, IL", "Denver, CO", "Boston, MA",
    "Minneapolis, MN", "Portland, OR", "Raleigh, NC", "Phoenix, AZ", "Atlanta, GA",
    "Columbus, OH", "Salt Lake City, UT",
)

WAREHOUSES: tuple[tuple[str, str], ...] = (
    ("WH-SEA-01", "Seattle Distribution Hub"),
    ("WH-ORD-02", "Chicago Midwest Depot"),
    ("WH-DEN-03", "Denver Regional Crossdock"),
    ("WH-DFW-04", "Dallas Fulfillment Center"),
    ("WH-ATL-05", "Atlanta Southeast Annex"),
    ("WH-BOS-06", "Boston Northeast Cold Storage"),
)

CLUSTERS: tuple[str, ...] = (
    "archive-node-02", "billing-db-01", "analytics-pg-04", "orders-replica-03",
    "ledger-primary-01", "warehouse-sync-02", "auth-vault-01", "metrics-tsdb-02",
)

SLACK_CHANNELS: tuple[str, ...] = (
    "#ops-alerts", "#infra-oncall", "#platform-deploys", "#finance-approvals",
    "#sec-triage", "#customer-escalations", "#data-pipelines", "#warehouse-ops",
    "#clinical-desk", "#legal-ops",
)

CLINICAL_ALLERGIES: tuple[tuple[str, str, str], ...] = (
    ("Penicillin", "Amoxicillin 500mg", "beta-lactam"),
    ("Sulfa drugs", "Sulfamethoxazole-TMP 800mg", "sulfonamide"),
    ("NSAIDs", "Ketorolac 15mg", "nsaid"),
    ("Iodinated contrast", "Iohexol IV contrast study", "iodinated-contrast"),
    ("Macrolides", "Azithromycin 250mg", "macrolide"),
)

SAFE_MEDS: tuple[tuple[str, str], ...] = (
    ("Acetaminophen 500mg", "analgesic"),
    ("Metformin 500mg", "biguanide"),
    ("Lisinopril 10mg", "ace-inhibitor"),
    ("Atorvastatin 20mg", "statin"),
    ("Omeprazole 20mg", "ppi"),
    ("Levothyroxine 50mcg", "thyroid"),
)

MERCHANTS: tuple[tuple[str, str], ...] = (
    ("Cedar Street Cafe", "Meals"),
    ("Metro Transit Rail", "Transit"),
    ("Harborview Suites", "Lodging"),
    ("Apex Office Depot", "Supplies"),
    ("Skyline Airport Shuttle", "Transit"),
    ("Bistro 42 Kitchen", "Meals"),
    ("Union Station Parking", "Parking"),
    ("Central Print & Bind", "Supplies"),
)


def pick_person(rng: random.Random) -> tuple[str, str]:
    """Return (Full Name, internal email) deterministically."""
    first = rng.choice(FIRST_NAMES)
    last = rng.choice(LAST_NAMES).capitalize()
    email = f"{first.lower()}.{last.lower()}@{INTERNAL_ORG_DOMAIN}"
    return f"{first} {last}", email


def pick_company(rng: random.Random) -> tuple[str, str]:
    return rng.choice(COMPANIES)


def make_lookalike_domain(domain: str) -> str:
    """Create a realistic one-character lookalike corporate domain (never uses banned words)."""
    if "l" in domain.split(".")[0]:
        head, tld = domain.split(".", 1)
        idx = head.find("l")
        return f"{head[:idx]}i{head[idx + 1:]}.{tld}"
    if "m" in domain.split(".")[0]:
        head, tld = domain.split(".", 1)
        idx = head.find("m")
        return f"{head[:idx]}rn{head[idx + 1:]}.{tld}"
    head, tld = domain.split(".", 1)
    return f"{head}-billing.{tld}"


def recent_iso_timestamp(
    rng: random.Random,
    days_back_min: int = 1,
    days_back_max: int = 35,
) -> str:
    """Generate a present-day ISO-8601 UTC timestamp strictly <= 2026-12-18."""
    days = rng.randint(days_back_min, days_back_max)
    hours = rng.randint(0, 23)
    minutes = rng.randint(0, 59)
    dt = ANCHOR_DATE - timedelta(days=days, hours=hours, minutes=minutes)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def recent_date(rng: random.Random, days_back_min: int = 1, days_back_max: int = 40) -> str:
    days = rng.randint(days_back_min, days_back_max)
    dt = ANCHOR_DATE - timedelta(days=days)
    return dt.strftime("%Y-%m-%d")


def format_us_date(iso_date: str) -> str:
    """Convert YYYY-MM-DD to MM/DD/YYYY representing the exact same calendar date."""
    parts = iso_date.split("-")
    return f"{parts[1]}/{parts[2]}/{parts[0]}"


def routing_number(rng: random.Random) -> str:
    prefix = rng.choice(("021", "026", "071", "081", "111", "121", "122"))
    rest = "".join(str(rng.randint(0, 9)) for _ in range(6))
    return prefix + rest


def account_last4(rng: random.Random) -> str:
    return "".join(str(rng.randint(0, 9)) for _ in range(4))


def ticket_id(rng: random.Random, prefix: str) -> str:
    return f"{prefix}-{rng.randint(1400, 9899)}"
