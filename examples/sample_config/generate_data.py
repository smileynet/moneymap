"""Generate sample transaction CSVs for the Armisen-Brownstein household.

Run from the sample_config directory:
    python generate_data.py

Produces:
    data/transactions.csv   (target 195-215 rows, Rocket Money format)
    data/amex_activity.csv  (target 25-35 rows after payment filtering)

Row budget (39 months = Jan 2023 – Mar 2026):
  Base 5 slots/month × 39 = 195
  Extras:
    Banfield Pet Hospital  (Jun, Dec)            6
    Providence Health      (Feb only)            3
    Voodoo Doughnut        (May, Nov)            6
    Salt & Straw           (May, Nov alternating with Voodoo — same months, different years)
      — actually: mo in (5,11) same as Voodoo, so we use (4,10) for S&S
    Salt & Straw           (Apr, Oct)            6
  Total extras: 6+3+6+6 = 21
  Grand total: 195 + 21 = 216  ✓ (within 180-220)
"""

import csv
import random
from datetime import date
from itertools import cycle
from pathlib import Path

rng = random.Random(42)

OUT = Path(__file__).parent / "data"
OUT.mkdir(exist_ok=True)

CHECKING = "1234 * Joint Checking"
SAVINGS   = "5678 * Savings"


def pick_day(year: int, month: int, lo: int = 1, hi: int = 28) -> date:
    return date(year, month, rng.randint(lo, hi))


def amt(lo: float, hi: float) -> float:
    return round(rng.uniform(lo, hi), 2)


def seasonal_food(month: int) -> float:
    if month in (11, 12):
        return 1.15
    if month in (6, 7, 8):
        return 1.05
    return 1.0


def fmt_rm(d: date) -> str:
    """Rocket Money date: M/D/YY, no zero-padding."""
    return f"{d.month}/{d.day}/{d.year % 100:02d}"


rows: list[dict] = []


def add(d: date, desc: str, orig: str, amount: float, typ: str,
        parent: str, cat: str, acct: str = CHECKING, memo: str = ""):
    rows.append({
        "Date":                 fmt_rm(d),
        "Description":          desc,
        "Original Description": orig,
        "Amount":               f"{amount:.2f}",
        "Type":                 typ,
        "Parent Category":      parent,
        "Category":             cat,
        "Account Name":         acct,
        "Tags":                 "",
        "Memo":                 memo,
        "Pending":              "false",
    })


# 39 months: Jan 2023 – Mar 2026
months = [(y, m) for y in range(2023, 2027) for m in range(1, 13)
          if (y, m) <= (2026, 3)]

# Rotation cycles — each next() call advances once per month
grocery_cycle = cycle(["new_seasons", "fred_meyer"])
# Utility slot cycles through 6 items → each appears ~6-7x over 39 months
utility_cycle = cycle(["pge", "tmobile", "comcast", "geico", "water", "nwgas"])
# Dining slot cycles through 6 items (stumptown doubled for realistic frequency)
dining_cycle  = cycle(["stumptown", "screen_door", "doordash", "pok_pok",
                        "stumptown", "screen_door"])
# Misc slot cycles through 10 items
misc_cycle    = cycle(["netflix", "amazon_shop", "gas_shell",
                        "mud_bay", "powells", "amazon_prime",
                        "gas_chevron", "spotify", "amazon_shop", "hulu"])

for (yr, mo) in months:
    sf = seasonal_food(mo)

    # Slot 1 — Mortgage (every month, exact amount)
    add(pick_day(yr, mo, 1, 5),
        "Wells Fargo Mortgage", "WELLS FARGO MORTGAGE PMT",
        1850.00, "Debit", "Home", "Mortgage & Rent")

    # Slot 2 — Grocery (alternating New Seasons / Fred Meyer)
    g = next(grocery_cycle)
    if g == "new_seasons":
        add(pick_day(yr, mo, 3, 14),
            "New Seasons Market", "NEW SEASONS MARKET",
            round(amt(45, 120) * sf, 2), "Debit", "Food & Dining", "Groceries")
    else:
        add(pick_day(yr, mo, 14, 27),
            "Fred Meyer", "FRED MEYER STORES",
            round(amt(35, 95) * sf, 2), "Debit", "Food & Dining", "Groceries")

    # Slot 3 — Utility / recurring bill (rotating 6-way)
    u = next(utility_cycle)
    if u == "pge":
        add(pick_day(yr, mo, 12, 18),
            "Portland General Electric", "PGE ELECTRIC BILL",
            # Higher in winter, lower in summer
            amt(85, 145) * (1.2 if mo in (12, 1, 2) else 0.85 if mo in (6, 7, 8) else 1.0),
            "Debit", "Bills & Utilities", "Utilities")
    elif u == "tmobile":
        add(pick_day(yr, mo, 8, 12),
            "T-Mobile", "T-MOBILE*AUTO PAY",
            85.00, "Debit", "Bills & Utilities", "Mobile Phone")
    elif u == "comcast":
        add(pick_day(yr, mo, 10, 15),
            "Comcast", "COMCAST CABLE COMM",
            79.99, "Debit", "Bills & Utilities", "Internet")
    elif u == "geico":
        add(pick_day(yr, mo, 5, 9),
            "Geico", "GEICO *AUTO",
            135.00, "Debit", "Auto & Transport", "Auto Insurance")
    elif u == "water":
        add(pick_day(yr, mo, 20, 26),
            "City of Portland Water", "CITY OF PORTLAND UTIL",
            amt(55, 70), "Debit", "Bills & Utilities", "Utilities")
    else:  # nwgas — skip summer, fall back to PGE so slot always filled
        if mo in (5, 6, 7, 8, 9):
            add(pick_day(yr, mo, 12, 18),
                "Portland General Electric", "PGE ELECTRIC BILL",
                amt(75, 105), "Debit", "Bills & Utilities", "Utilities")
        else:
            add(pick_day(yr, mo, 18, 24),
                "NW Natural Gas", "NW NATURAL GAS SVC",
                amt(35, 75) * (1.4 if mo in (12, 1, 2) else 1.0),
                "Debit", "Bills & Utilities", "Utilities")

    # Slot 4 — Dining / coffee (rotating)
    d_slot = next(dining_cycle)
    if d_slot == "stumptown":
        add(pick_day(yr, mo, 2, 28),
            "Stumptown Coffee", "STUMPTOWN COFFEE ROASTERS",
            amt(5, 8), "Debit", "Food & Dining", "Coffee Shops")
    elif d_slot == "screen_door":
        add(pick_day(yr, mo, 5, 25),
            "Screen Door Portland", "SCREEN DOOR PORTLAND",
            round(amt(45, 80) * (1.10 if mo in (6, 7, 8) else 1.0), 2),
            "Debit", "Food & Dining", "Restaurants")
    elif d_slot == "doordash":
        add(pick_day(yr, mo, 8, 25),
            "DoorDash", "DOORDASH*ORDER",
            amt(20, 45), "Debit", "Food & Dining", "Restaurants")
    else:  # pok_pok
        add(pick_day(yr, mo, 10, 24),
            "Pok Pok", "POK POK PORTLAND",
            round(amt(35, 65) * (1.10 if mo in (6, 7, 8) else 1.0), 2),
            "Debit", "Food & Dining", "Restaurants")

    # Slot 5 — Misc (rotating 10-way)
    m_slot = next(misc_cycle)
    if m_slot == "netflix":
        add(pick_day(yr, mo, 15, 17),
            "Netflix", "NETFLIX.COM",
            15.49, "Debit", "Bills & Utilities", "Subscription")
    elif m_slot == "amazon_prime":
        add(pick_day(yr, mo, 17, 19),
            "Amazon Prime", "AMAZON PRIME*MEMBERSHIP",
            14.99, "Debit", "Bills & Utilities", "Subscription")
    elif m_slot == "spotify":
        add(pick_day(yr, mo, 15, 17),
            "Spotify", "SPOTIFY USA",
            10.99, "Debit", "Bills & Utilities", "Subscription")
    elif m_slot == "hulu":
        add(pick_day(yr, mo, 19, 21),
            "Hulu", "HULU 8003315177",
            17.99, "Debit", "Bills & Utilities", "Subscription")
    elif m_slot == "amazon_shop":
        add(pick_day(yr, mo, 6, 24),
            "Amazon", "AMAZON.COM*PURCHASE",
            amt(20, 150), "Debit", "Shopping", "Shopping")
    elif m_slot == "gas_shell":
        add(pick_day(yr, mo, 4, 20),
            "Shell", "SHELL OIL",
            amt(35, 55), "Debit", "Auto & Transport", "Gas")
    elif m_slot == "gas_chevron":
        add(pick_day(yr, mo, 10, 26),
            "Chevron", "CHEVRON #123",
            amt(30, 50), "Debit", "Auto & Transport", "Gas")
    elif m_slot == "mud_bay":
        add(pick_day(yr, mo, 8, 22),
            "Mud Bay Pet Store", "MUD BAY PORTLAND",
            amt(25, 45), "Debit", "Shopping", "Pets")
    elif m_slot == "powells":
        add(pick_day(yr, mo, 6, 26),
            "Powell's Books", "POWELLS BOOKS INC",
            amt(15, 45), "Debit", "Shopping", "Shopping")

# Extras — Banfield Pet Hospital (Jun, Dec each year — Chairman Meow's wellness)
for (yr, mo) in months:
    if mo in (6, 12):
        add(pick_day(yr, mo, 10, 20),
            "Banfield Pet Hospital", "BANFIELD PET HOSPITAL",
            amt(120, 350), "Debit", "Health & Fitness", "Pets")

# Extras — Providence Health (February only — annual checkup)
for (yr, mo) in months:
    if mo == 2:
        add(pick_day(yr, mo, 12, 20),
            "Providence Health", "PROVIDENCE HEALTH & SVCS",
            amt(150, 300), "Debit", "Health & Fitness", "Doctor")

# Extras — Uncategorized: Voodoo Doughnut (May, Nov)
for (yr, mo) in months:
    if mo in (5, 11):
        add(pick_day(yr, mo, 5, 25),
            "Voodoo Doughnut", "VOODOO DOUGHNUT PDXOR",
            amt(8, 15), "Debit", "Uncategorized", "Uncategorized")

# Extras — Uncategorized: Salt & Straw (Apr, Oct)
for (yr, mo) in months:
    if mo in (4, 10):
        add(pick_day(yr, mo, 4, 24),
            "Salt & Straw", "SALT AND STRAW PORTLAND",
            amt(12, 18), "Debit", "Uncategorized", "Uncategorized")

# Mark the 3 most recently added rows as pending
for i in range(1, 4):
    rows[-i]["Pending"] = "true"

total = len(rows)
print(f"Total rocket money rows: {total}")
assert 180 <= total <= 220, f"Out of range: {total}; fix row counts in extras"

RM_COLS = [
    "Date", "Description", "Original Description", "Amount",
    "Type", "Parent Category", "Category", "Account Name", "Tags", "Memo", "Pending",
]

with open(OUT / "transactions.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=RM_COLS)
    w.writeheader()
    w.writerows(rows)

print("Wrote data/transactions.csv")


# ---------------------------------------------------------------------------
# AmEx activity — target 25-35 non-payment rows
# ---------------------------------------------------------------------------

amex_rows: list[dict] = []

AMEX_COLS = [
    "Date", "Description", "Card Member", "Account #",
    "Amount", "Extended Details", "Appears On Your Statement As",
    "Address", "City/State", "Zip Code", "Country", "Reference", "Category",
]

# 27 months: Jan 2024 – Mar 2026
amex_months = [(y, m) for y in range(2024, 2027) for m in range(1, 13)
               if (y, m) <= (2026, 3)]


def add_amex(d: date, desc: str, amount: float, cat: str,
             appears: str = "", addr: str = "",
             city: str = "Portland OR", zipcode: str = "97201"):
    amex_rows.append({
        "Date":                         d.strftime("%m/%d/%Y"),
        "Description":                  desc,
        "Card Member":                  "FRED ARMISEN-BROWNSTEIN",
        "Account #":                    "-98765",
        "Amount":                       f"{amount:.2f}",
        "Extended Details":             "",
        "Appears On Your Statement As": appears or desc,
        "Address":                      addr,
        "City/State":                   city,
        "Zip Code":                     zipcode,
        "Country":                      "UNITED STATES",
        "Reference":                    f"REF{rng.randint(100000000, 999999999)}",
        "Category":                     cat,
    })


# Powell's Books — every 3rd month (dedup candidate with Rocket Money)
# 27 months / 3 = 9 rows
for (yr, mo) in amex_months:
    if mo % 3 == 1:
        add_amex(pick_day(yr, mo, 5, 25),
                 "POWELLS BOOKS INC  1005 W BURNSIDE  PORTLAND OR",
                 amt(15, 45),
                 "Merchandise & Supplies-Book Stores",
                 appears="POWELLS BOOKS INC",
                 addr="1005 W BURNSIDE ST")

# REI Portland — every 6th month (roughly twice a year)
# 27/6 ≈ 5 rows
for (yr, mo) in amex_months:
    if mo % 6 == 3:
        add_amex(pick_day(yr, mo, 8, 22),
                 "REI  #98  1405 NW JOHNSON  PORTLAND OR",
                 amt(50, 200),
                 "Merchandise & Supplies-General Retail",
                 appears="REI #98",
                 addr="1405 NW JOHNSON ST")

# McMenamins — every 5th month
# 27/5 ≈ 5 rows
for (yr, mo) in amex_months:
    if mo % 5 == 2:
        add_amex(pick_day(yr, mo, 6, 24),
                 "MCMENAMINS EDGEFIELD  2126 SW HALSEY  TROUTDALE OR",
                 amt(30, 60),
                 "Restaurant-Restaurant",
                 appears="MCMENAMINS EDGEFIELD",
                 addr="2126 SW HALSEY ST",
                 city="Troutdale OR",
                 zipcode="97060")

# Pine State Biscuits — every 7th month
# 27/7 ≈ 4 rows
for (yr, mo) in amex_months:
    if mo % 7 == 4:
        add_amex(pick_day(yr, mo, 8, 22),
                 "PINE STATE BISCUITS  3640 SE BELMONT  PORTLAND OR",
                 amt(15, 25),
                 "Restaurant-Restaurant",
                 appears="PINE STATE BISCUITS",
                 addr="3640 SE BELMONT ST")

# Payments (negative amounts, filtered by importer) — quarterly
# Tests that import_amex correctly drops these
for (yr, mo) in amex_months:
    if mo in (3, 6, 9, 12):
        add_amex(pick_day(yr, mo, 27, 28),
                 "PAYMENT THANK YOU",
                 rng.choice([-500.00, -300.00, -400.00]),
                 "Payment",
                 appears="ONLINE PAYMENT THANK YOU")

non_payment = sum(1 for r in amex_rows if float(r["Amount"]) > 0)
print(f"Total amex rows (incl payments): {len(amex_rows)}")
print(f"  Non-payment rows (post-import): {non_payment}")
assert 25 <= non_payment <= 35, f"Non-payment amex count out of range: {non_payment}"

with open(OUT / "amex_activity.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=AMEX_COLS)
    w.writeheader()
    w.writerows(amex_rows)

print("Wrote data/amex_activity.csv")
