"""Sample data so the app can be tested before real company data is uploaded.

Everything here is fictional and generated deterministically (fixed random
seed) relative to today's date, so "this month" and "today" always have data.
Admins can remove it from the Data Management page ("Clear sample data").
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    AppSetting, ChatMessage, Conversation, Customer, Product, Role, Sale, Salesperson, Target, Team,
    Upload, User,
)
from ..security import hash_password
from .analytics import add_months, month_start

TEAMS = [("Dhaka", "Dhaka Division"), ("Chattogram", "Chattogram Division"),
         ("Sylhet", "Sylhet Division"), ("Khulna", "Khulna Division")]

SALESPEOPLE = {
    "Dhaka": ["Rahim Ahmed", "Nusrat Jahan", "Tanvir Hossain", "Farzana Akter", "Imran Kabir"],
    "Chattogram": ["Sabbir Rahman", "Mithila Chowdhury", "Arif Uddin", "Shirin Sultana"],
    "Sylhet": ["Kamal Hasan", "Ayesha Siddiqa", "Jahid Islam"],
    "Khulna": ["Rubel Mia", "Tania Parvin", "Shakil Ahmed"],
}
SKILL = {  # relative performance multipliers so rankings are meaningful
    "Rahim Ahmed": 1.35, "Nusrat Jahan": 1.2, "Tanvir Hossain": 0.95, "Farzana Akter": 1.05,
    "Imran Kabir": 0.7, "Sabbir Rahman": 1.25, "Mithila Chowdhury": 0.9, "Arif Uddin": 0.8,
    "Shirin Sultana": 1.0, "Kamal Hasan": 1.1, "Ayesha Siddiqa": 0.85, "Jahid Islam": 0.75,
    "Rubel Mia": 0.95, "Tania Parvin": 1.15, "Shakil Ahmed": 0.65,
}

PRODUCTS = [
    ("SKU-1001", "Enterprise Router X200", "Networking", 85000),
    ("SKU-1002", "Managed Switch 48P", "Networking", 62000),
    ("SKU-1003", "WiFi 6 Access Point", "Networking", 18500),
    ("SKU-1004", "Fiber Modem F1", "Networking", 4200),
    ("SKU-2001", "Business Laptop Pro 14", "Devices", 98000),
    ("SKU-2002", "Smartphone S12", "Devices", 32000),
    ("SKU-2003", "Tablet T10", "Devices", 27500),
    ("SKU-2004", "4G Pocket Router", "Devices", 3900),
    ("SKU-3001", "Cloud Backup 1TB (yearly)", "Cloud Services", 24000),
    ("SKU-3002", "Managed Firewall (yearly)", "Cloud Services", 72000),
    ("SKU-3003", "Business Email Suite (yearly)", "Cloud Services", 9600),
    ("SKU-4001", "Corporate Data SIM Pack", "Connectivity", 5500),
    ("SKU-4002", "Dedicated Internet 100 Mbps (monthly)", "Connectivity", 45000),
    ("SKU-4003", "IoT Connectivity Bundle", "Connectivity", 15000),
    ("SKU-5001", "Installation & Setup Service", "Services", 12000),
    ("SKU-5002", "Annual Support Contract", "Services", 36000),
]
PRODUCT_POPULARITY = [6, 4, 8, 12, 3, 9, 5, 10, 5, 2, 7, 14, 3, 4, 6, 3]

CUSTOMER_WORDS = ["Apex", "Bengal", "Delta", "Green", "Meghna", "Padma", "Jamuna", "Royal", "Star",
                  "Unity", "Crescent", "Summit", "Blue Bay", "Golden", "Prime", "Rupali", "Eastern",
                  "Silver", "Horizon", "Nova"]
CUSTOMER_KINDS = ["Traders", "Textiles", "Pharma", "Foods", "Logistics", "Builders", "Agro", "Tech",
                  "Garments", "Electronics", "Hospital", "Bank Branch", "School", "Steel"]
CITY_BY_TEAM = {"Dhaka": ["Dhaka", "Gazipur", "Narayanganj"], "Chattogram": ["Chattogram", "Cox's Bazar", "Cumilla"],
                "Sylhet": ["Sylhet", "Moulvibazar"], "Khulna": ["Khulna", "Jashore"]}
SEGMENTS = ["Enterprise", "SME", "SME", "Retail", "Government"]

DEMO_PASSWORD = "Demo@123"


def is_seeded(db: Session) -> bool:
    return db.scalar(select(func.count(User.id))) > 0


def ensure_admin(db: Session) -> None:
    if db.scalar(select(User).where(User.email == settings.admin_email)) is None:
        db.add(User(email=settings.admin_email, full_name="System Admin",
                    hashed_password=hash_password(settings.admin_password), role=Role.admin))
        db.commit()


def seed_sample_data(db: Session, today: date | None = None, months: int = 18) -> dict:
    today = today or date.today()
    rng = random.Random(42)

    teams = {}
    for name, region in TEAMS:
        t = Team(name=name, region=region)
        db.add(t)
        teams[name] = t
    db.flush()
    sps: dict[str, Salesperson] = {}
    for team, names in SALESPEOPLE.items():
        for n in names:
            email = n.lower().replace(" ", ".") + "@company.com"
            sp = Salesperson(name=n, email=email, team_id=teams[team].id)
            db.add(sp)
            sps[n] = sp
    products = []
    for sku, name, cat, price in PRODUCTS:
        p = Product(sku=sku, name=name, category=cat, unit_price=Decimal(price))
        db.add(p)
        products.append(p)
    customers_by_team: dict[str, list[Customer]] = {t: [] for t in teams}
    used = set()
    for team in teams:
        for _ in range(30):
            while True:
                n = f"{rng.choice(CUSTOMER_WORDS)} {rng.choice(CUSTOMER_KINDS)}"
                if n not in used:
                    used.add(n)
                    break
            c = Customer(name=n, city=rng.choice(CITY_BY_TEAM[team]), segment=rng.choice(SEGMENTS))
            db.add(c)
            customers_by_team[team].append(c)
    db.flush()

    # Each salesperson has a set of regular customers (big accounts buy more often).
    sp_customers = {}
    for team, names in SALESPEOPLE.items():
        pool = customers_by_team[team]
        for n in names:
            sp_customers[n] = rng.sample(pool, k=min(len(pool), 12))

    start = month_start(add_months(today, -(months - 1)))
    rows = []
    order_no = 100000
    d = start
    while d <= today:
        months_from_start = (d.year - start.year) * 12 + d.month - start.month
        growth = 1 + 0.025 * months_from_start  # ~2.5% monthly growth trend
        season = {1: 0.9, 2: 0.95, 3: 1.1, 4: 1.0, 5: 0.95, 6: 1.15, 7: 0.9, 8: 0.95,
                  9: 1.0, 10: 1.05, 11: 1.1, 12: 1.25}[d.month]
        weekday_factor = 0.25 if d.weekday() == 4 else 0.6 if d.weekday() == 5 else 1.0  # Fri/Sat weekend
        for team, names in SALESPEOPLE.items():
            for n in names:
                expected_orders = 0.9 * SKILL[n] * growth * season * weekday_factor
                k = sum(1 for _ in range(4) if rng.random() < expected_orders / 4)
                for _ in range(k):
                    order_no += 1
                    cust = rng.choice(sp_customers[n])
                    n_lines = rng.choices([1, 2, 3], weights=[6, 3, 1])[0]
                    chosen = set()
                    for _ in range(n_lines):
                        p_idx = rng.choices(range(len(products)), weights=PRODUCT_POPULARITY)[0]
                        if p_idx in chosen:
                            continue
                        chosen.add(p_idx)
                        p = products[p_idx]
                        qty = rng.choices([1, 2, 3, 5, 10, 20], weights=[30, 20, 12, 8, 4, 2])[0]
                        if p.category == "Connectivity" and rng.random() < 0.4:
                            qty *= 5
                        price = Decimal(PRODUCTS[p_idx][3])
                        gross = price * qty
                        disc = (gross * Decimal(rng.choice([0, 0, 0, 2, 5, 10])) / 100).quantize(Decimal("0.01"))
                        rows.append(dict(
                            order_id=f"SO-{order_no}", sale_date=d, salesperson_id=sps[n].id,
                            team_id=teams[team].id, customer_id=cust.id, product_id=p.id,
                            quantity=Decimal(qty), unit_price=price, discount=disc, amount=gross - disc,
                        ))
        d += timedelta(days=1)
    db.execute(Sale.__table__.insert(), rows)

    # Monthly targets per salesperson: based on ability and growth plan, so some
    # people beat their target and others miss it.
    m = start
    while m <= month_start(add_months(today, 2)):
        months_from_start = (m.year - start.year) * 12 + m.month - start.month
        for n, sp in sps.items():
            base = 2_400_000 * (0.6 + 0.5 * SKILL[n]) * (1 + 0.03 * months_from_start)
            db.add(Target(month=m, salesperson_id=sp.id, amount=Decimal(round(base, -4))))
        m = add_months(m, 1)

    # Demo logins for each role.
    pw = hash_password(DEMO_PASSWORD)
    db.add(User(email="manager.dhaka@company.com", full_name="Dhaka Sales Manager", hashed_password=pw,
                role=Role.manager, team_id=teams["Dhaka"].id))
    db.add(User(email="manager.chattogram@company.com", full_name="Chattogram Sales Manager",
                hashed_password=pw, role=Role.manager, team_id=teams["Chattogram"].id))
    for n in ("Rahim Ahmed", "Imran Kabir", "Sabbir Rahman"):
        db.add(User(email=sps[n].email, full_name=n, hashed_password=pw, role=Role.salesperson,
                    salesperson_id=sps[n].id))
    db.merge(AppSetting(key="sample_data_loaded", value="true"))
    db.commit()
    return {"sales_rows": len(rows), "salespeople": len(sps), "products": len(products)}


def clear_sales_data(db: Session) -> None:
    """Remove all sales, targets and dimension data (keeps the admin users)."""
    db.execute(delete(ChatMessage))
    db.execute(delete(Conversation))
    db.execute(delete(Sale))
    db.execute(delete(Target))
    db.execute(delete(Upload))
    db.execute(delete(User).where(User.role != Role.admin))
    db.execute(delete(Product))
    db.execute(delete(Customer))
    db.execute(delete(Salesperson))
    db.execute(delete(Team))
    db.execute(delete(AppSetting).where(AppSetting.key == "sample_data_loaded"))
    db.commit()


def import_seed_file(db: Session, path) -> dict:
    """Import a company sales file on first start, recorded as an upload like any other."""
    from pathlib import Path

    from .importer import import_sales, read_table

    path = Path(path)
    df = read_table(path.name, path.read_bytes())
    upload = Upload(filename=path.name, kind="sales", status="processing")
    db.add(upload)
    db.flush()
    result = import_sales(db, df, upload=upload)
    upload.status = "completed"
    upload.rows_total, upload.rows_imported = result.rows_total, result.rows_imported
    upload.rows_skipped, upload.rows_rejected = result.rows_skipped, result.rows_rejected
    upload.errors = result.errors
    db.commit()
    return {"rows_total": result.rows_total, "rows_imported": result.rows_imported,
            "rows_rejected": result.rows_rejected}
