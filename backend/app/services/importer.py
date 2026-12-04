"""Excel / CSV import with validation.

Sales file columns (header names are matched flexibly, case-insensitive):

    Required: Date, Order ID, Salesperson, Customer, Product, and either Amount
              or Quantity + Unit Price
    Optional: Team, SKU, Category, Quantity, Unit Price, Discount, Customer City,
              Customer Segment, Salesperson Email

Targets file columns:

    Month (YYYY-MM or a date), Target, and either Salesperson or Team

Rules
-----
* Rows with missing required values, unparseable dates or negative numbers are
  rejected and reported with their row number; valid rows are still imported.
* Re-uploading the same file is safe: an order line (Order ID + Product) that
  already exists is skipped, never duplicated.
* Unknown teams / salespeople / products / customers are created automatically.
* Nothing is guessed: if Amount is missing it is computed as
  Quantity × Unit Price − Discount, and that is recorded in the summary.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Customer, Product, Sale, Salesperson, Target, Team, Upload

SALES_ALIASES: dict[str, list[str]] = {
    "sale_date": ["date", "sale date", "order date", "invoice date", "transaction date", "sales date"],
    "order_id": ["order id", "order", "order no", "order number", "invoice", "invoice no",
                 "invoice number", "invoice id", "transaction id", "bill no"],
    "salesperson": ["salesperson", "sales person", "sales rep", "rep", "sales representative",
                    "sales executive", "employee", "agent", "seller", "salesman"],
    "salesperson_email": ["salesperson email", "rep email", "email"],
    "team": ["team", "sales team", "region team", "branch", "division", "zone"],
    "customer": ["customer", "customer name", "client", "client name", "account", "buyer"],
    "customer_city": ["city", "customer city", "location", "area"],
    "customer_segment": ["segment", "customer segment", "customer type", "channel"],
    "product": ["product", "product name", "item", "item name", "description"],
    "sku": ["sku", "product code", "item code", "product id"],
    "category": ["category", "product category", "item category", "product group"],
    "quantity": ["quantity", "qty", "units", "unit sold", "units sold"],
    "unit_price": ["unit price", "price", "rate", "unit rate"],
    "discount": ["discount", "discount amount"],
    "amount": ["amount", "total", "sales", "sales amount", "net amount", "revenue", "total amount",
               "line total", "net sales", "value"],
}
SALES_REQUIRED = ["sale_date", "order_id", "salesperson", "customer", "product"]

TARGET_ALIASES: dict[str, list[str]] = {
    "month": ["month", "period", "target month", "date"],
    "salesperson": SALES_ALIASES["salesperson"],
    "team": SALES_ALIASES["team"],
    "amount": ["target", "target amount", "amount", "sales target", "goal", "quota"],
}

MAX_REPORTED_ERRORS = 200


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def map_columns(columns: list[str], aliases: dict[str, list[str]]) -> dict[str, str]:
    """Return {canonical_field: original_column}."""
    normed = {_norm(c): c for c in columns}
    mapping: dict[str, str] = {}
    for fieldname, names in aliases.items():
        for n in [fieldname.replace("_", " ")] + names:
            if _norm(n) in normed and normed[_norm(n)] not in mapping.values():
                mapping[fieldname] = normed[_norm(n)]
                break
    return mapping


def read_table(filename: str, content: bytes) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith((".xlsx", ".xlsm", ".xls")):
            df = pd.read_excel(io.BytesIO(content), dtype=object)
        elif name.endswith((".csv", ".txt")):
            try:
                df = pd.read_csv(io.BytesIO(content), dtype=object, encoding="utf-8-sig")
            except UnicodeDecodeError:
                df = pd.read_csv(io.BytesIO(content), dtype=object, encoding="latin-1")
        else:
            raise ValueError("Unsupported file type. Upload .xlsx, .xls or .csv.")
    except ValueError:
        raise
    except Exception as exc:  # pandas raises many types for corrupt files
        raise ValueError(f"Could not read the file: {exc}") from exc
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or (isinstance(v, str) and not v.strip()) or v is pd.NaT


def _text(v: Any) -> str | None:
    if _blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def _num(v: Any, name: str) -> Decimal | None:
    if _blank(v):
        return None
    s = str(v).replace(",", "").replace("৳", "").replace("$", "").strip()
    s = re.sub(r"^(bdt|tk|usd)\s*", "", s, flags=re.I)
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"{name} '{v}' is not a number")
    if d.is_nan() or d.is_infinite():
        raise ValueError(f"{name} '{v}' is not a number")
    return d


def _date(v: Any) -> date:
    if _blank(v):
        raise ValueError("date is missing")
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # Excel serial date
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(v))).date()
    s = str(v).strip()
    for dayfirst in (False, True) if re.match(r"^\d{4}", s) else (True,):
        try:
            ts = pd.to_datetime(s, dayfirst=dayfirst)
            if not pd.isna(ts):
                return ts.date()
        except (ValueError, OverflowError):
            continue
    raise ValueError(f"date '{v}' could not be read (use YYYY-MM-DD)")


@dataclass
class ImportResult:
    rows_total: int = 0
    rows_imported: int = 0
    rows_skipped: int = 0
    rows_rejected: int = 0
    errors: list[dict] = field(default_factory=list)
    column_mapping: dict[str, str] = field(default_factory=dict)
    created: dict[str, list[str]] = field(default_factory=lambda: {
        "teams": [], "salespeople": [], "products": [], "customers": []})
    notes: list[str] = field(default_factory=list)

    def reject(self, row: int, msg: str) -> None:
        self.rows_rejected += 1
        if len(self.errors) < MAX_REPORTED_ERRORS:
            self.errors.append({"row": row, "error": msg})


def name_from_email(email: str) -> str:
    """'tania.parvin@demo.com' -> 'Tania Parvin' (used when a file gives only the email)."""
    local = email.split("@")[0]
    words = [w for w in re.split(r"[._\-+]+", local) if w and not w.isdigit()]
    return " ".join(w.capitalize() for w in words) or email


class _Cache:
    """Get-or-create dimension rows without a query per row."""

    def __init__(self, db: Session, result: ImportResult):
        self.db, self.r = db, result
        self.teams = {t.name.lower(): t for t in db.scalars(select(Team))}
        self.sps = {s.name.lower(): s for s in db.scalars(select(Salesperson))}
        self.sp_emails = {s.email.lower(): s for s in self.sps.values() if s.email}
        self.products = {p.name.lower(): p for p in db.scalars(select(Product))}
        self.skus = {p.sku.lower(): p for p in self.products.values() if p.sku}
        self.customers = {c.name.lower(): c for c in db.scalars(select(Customer))}

    def team(self, name: str | None) -> Team | None:
        if not name:
            return None
        t = self.teams.get(name.lower())
        if t is None:
            t = Team(name=name)
            self.db.add(t)
            self.db.flush()
            self.teams[name.lower()] = t
            self.r.created["teams"].append(name)
        return t

    def salesperson(self, name: str | None, team: Team | None, email: str | None) -> Salesperson:
        s = self.sp_emails.get(email.lower()) if email else None
        if s is None and not name:
            name = name_from_email(email or "")
        if s is None:
            s = self.sps.get(name.lower())
        if s is None:
            s = Salesperson(name=name, team_id=team.id if team else None, email=email)
            self.db.add(s)
            self.db.flush()
            self.sps[name.lower()] = s
            if email:
                self.sp_emails[email.lower()] = s
            self.r.created["salespeople"].append(name)
        elif team and s.team_id is None:
            s.team_id = team.id
        return s

    def product(self, name: str, sku: str | None, category: str | None, price: Decimal | None) -> Product:
        p = self.skus.get(sku.lower()) if sku else None
        p = p or self.products.get(name.lower())
        if p is None:
            p = Product(name=name, sku=sku, category=category, unit_price=price)
            self.db.add(p)
            self.db.flush()
            self.products[name.lower()] = p
            if sku:
                self.skus[sku.lower()] = p
            self.r.created["products"].append(name)
        elif category and not p.category:
            p.category = category
        return p

    def customer(self, name: str, city: str | None, segment: str | None) -> Customer:
        c = self.customers.get(name.lower())
        if c is None:
            c = Customer(name=name, city=city, segment=segment)
            self.db.add(c)
            self.db.flush()
            self.customers[name.lower()] = c
            self.r.created["customers"].append(name)
        return c


def import_sales(db: Session, df: pd.DataFrame, upload: Upload | None = None, dry_run: bool = False) -> ImportResult:
    r = ImportResult(rows_total=len(df))
    mapping = map_columns(list(df.columns), SALES_ALIASES)
    r.column_mapping = mapping
    missing = [f for f in SALES_REQUIRED if f not in mapping
               and not (f == "salesperson" and "salesperson_email" in mapping)]
    if "amount" not in mapping and not {"quantity", "unit_price"} <= set(mapping):
        missing.append("amount (or quantity + unit price)")
    if missing:
        raise ValueError(
            "Missing required column(s): " + ", ".join(m.replace("_", " ") for m in missing)
            + f". Found columns: {', '.join(df.columns)}"
        )
    cache = _Cache(db, r)
    existing = {
        (o, p) for o, p in db.execute(select(Sale.order_id, Sale.product_id))
    }
    seen_in_file: set[tuple[str, int]] = set()
    computed_amount = 0

    def get(row, key):
        col = mapping.get(key)
        return row[col] if col else None

    for idx, row in enumerate(df.to_dict("records")):
        line = idx + 2  # +1 header, +1 one-based
        try:
            sale_date = _date(get(row, "sale_date"))
            order_id = _text(get(row, "order_id"))
            sp_name = _text(get(row, "salesperson"))
            sp_email = _text(get(row, "salesperson_email"))
            cust_name = _text(get(row, "customer"))
            prod_name = _text(get(row, "product"))
            for label, val in (("order id", order_id), ("salesperson", sp_name or sp_email),
                               ("customer", cust_name), ("product", prod_name)):
                if not val:
                    raise ValueError(f"{label} is missing")
            qty = _num(get(row, "quantity"), "quantity")
            price = _num(get(row, "unit_price"), "unit price")
            discount = _num(get(row, "discount"), "discount") or Decimal(0)
            amount = _num(get(row, "amount"), "amount")
            if amount is None:
                if qty is None or price is None:
                    raise ValueError("amount is missing and cannot be computed (need quantity and unit price)")
                amount = qty * price - discount
                computed_amount += 1
            if qty is None:
                qty = Decimal(1)
            if price is None:
                price = (amount + discount) / qty if qty else amount
            for label, val in (("quantity", qty), ("unit price", price), ("discount", discount), ("amount", amount)):
                if val < 0:
                    raise ValueError(f"{label} cannot be negative ({val}); record returns as a separate process")
            if sale_date.year < 2000 or sale_date > date.today().replace(year=date.today().year + 1):
                raise ValueError(f"date {sale_date} is out of the accepted range")
        except ValueError as exc:
            r.reject(line, str(exc))
            continue

        team = cache.team(_text(get(row, "team")))
        sp = cache.salesperson(sp_name, team, sp_email)
        prod = cache.product(prod_name, _text(get(row, "sku")), _text(get(row, "category")), price)
        cust = cache.customer(cust_name, _text(get(row, "customer_city")), _text(get(row, "customer_segment")))
        key = (order_id, prod.id)
        if key in existing:
            r.rows_skipped += 1
            continue
        if key in seen_in_file:
            r.reject(line, f"duplicate line: order {order_id} already has product '{prod.name}' in this file")
            continue
        seen_in_file.add(key)
        db.add(Sale(
            order_id=order_id, sale_date=sale_date, salesperson_id=sp.id,
            team_id=team.id if team else sp.team_id, customer_id=cust.id, product_id=prod.id,
            quantity=qty, unit_price=price.quantize(Decimal("0.01")), discount=discount,
            amount=amount.quantize(Decimal("0.01")), upload_id=upload.id if upload else None,
        ))
        r.rows_imported += 1

    if computed_amount:
        r.notes.append(f"Amount was computed as quantity × unit price − discount for {computed_amount} row(s).")
    if r.rows_skipped:
        r.notes.append(f"{r.rows_skipped} row(s) were already in the database and were skipped (no duplicates).")
    if dry_run:
        db.rollback()
    else:
        db.flush()
    return r


def import_targets(db: Session, df: pd.DataFrame, dry_run: bool = False) -> ImportResult:
    r = ImportResult(rows_total=len(df))
    mapping = map_columns(list(df.columns), TARGET_ALIASES)
    r.column_mapping = mapping
    if "month" not in mapping or "amount" not in mapping or not ({"salesperson", "team"} & set(mapping)):
        raise ValueError("Targets file needs columns: Month, Target, and Salesperson or Team.")
    teams = {t.name.lower(): t for t in db.scalars(select(Team))}
    sps = {s.name.lower(): s for s in db.scalars(select(Salesperson))}
    for idx, row in enumerate(df.to_dict("records")):
        line = idx + 2
        try:
            raw_month = row[mapping["month"]]
            text = _text(raw_month) or ""
            if re.fullmatch(r"\d{4}-\d{1,2}", text):
                y, m = text.split("-")
                month = date(int(y), int(m), 1)
            else:
                month = _date(raw_month).replace(day=1)
            amount = _num(row[mapping["amount"]], "target")
            if amount is None or amount < 0:
                raise ValueError("target must be a non-negative number")
            sp_name = _text(row[mapping["salesperson"]]) if "salesperson" in mapping else None
            team_name = _text(row[mapping["team"]]) if "team" in mapping else None
            sp = team = None
            if sp_name:
                sp = sps.get(sp_name.lower())
                if sp is None:
                    raise ValueError(f"salesperson '{sp_name}' does not exist; import sales or add them first")
            elif team_name:
                team = teams.get(team_name.lower())
                if team is None:
                    raise ValueError(f"team '{team_name}' does not exist")
            else:
                raise ValueError("salesperson or team is required")
        except ValueError as exc:
            r.reject(line, str(exc))
            continue
        upsert_target(db, month, amount, salesperson_id=sp.id if sp else None, team_id=team.id if team else None)
        r.rows_imported += 1
    if dry_run:
        db.rollback()
    else:
        db.flush()
    return r


def upsert_target(db: Session, month: date, amount: Decimal, salesperson_id=None, team_id=None) -> Target:
    month = month.replace(day=1)
    t = db.scalar(select(Target).where(
        Target.month == month,
        Target.salesperson_id.is_(None) if salesperson_id is None else Target.salesperson_id == salesperson_id,
        Target.team_id.is_(None) if team_id is None else Target.team_id == team_id,
    ))
    if t is None:
        t = Target(month=month, salesperson_id=salesperson_id, team_id=team_id, amount=amount)
        db.add(t)
    else:
        t.amount = amount
    return t


def upload_insights(db: Session, upload_id: int) -> dict:
    """Automatic analysis of a freshly imported batch (shown after upload)."""
    stats = db.execute(
        select(func.min(Sale.sale_date), func.max(Sale.sale_date), func.coalesce(func.sum(Sale.amount), 0),
               func.count(func.distinct(Sale.order_id)), func.count(Sale.id))
        .where(Sale.upload_id == upload_id)
    ).one()
    if not stats[4]:
        return {"message": "No new sales rows were added by this upload."}
    top_sp = db.execute(
        select(Salesperson.name, func.sum(Sale.amount)).join(Salesperson, Sale.salesperson_id == Salesperson.id)
        .where(Sale.upload_id == upload_id).group_by(Salesperson.name).order_by(func.sum(Sale.amount).desc()).limit(3)
    ).all()
    top_prod = db.execute(
        select(Product.name, func.sum(Sale.amount)).join(Product, Sale.product_id == Product.id)
        .where(Sale.upload_id == upload_id).group_by(Product.name).order_by(func.sum(Sale.amount).desc()).limit(3)
    ).all()
    amounts = [float(a) for a in db.scalars(select(Sale.amount).where(Sale.upload_id == upload_id))]
    s = pd.Series(amounts)
    q1, q3 = s.quantile(0.25), s.quantile(0.75)
    outliers = int((s > q3 + 3 * (q3 - q1)).sum()) if len(s) >= 20 else 0
    zero = int((s == 0).sum())
    return {
        "date_range": {"from": stats[0].isoformat(), "to": stats[1].isoformat()},
        "revenue": round(float(stats[2]), 2),
        "orders": int(stats[3]),
        "order_lines": int(stats[4]),
        "top_salespeople": [{"name": n, "revenue": round(float(v), 2)} for n, v in top_sp],
        "top_products": [{"name": n, "revenue": round(float(v), 2)} for n, v in top_prod],
        "data_quality": {
            "zero_amount_lines": zero,
            "unusually_large_lines": outliers,
        },
    }
