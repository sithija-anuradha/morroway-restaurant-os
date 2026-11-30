from __future__ import annotations

import hashlib
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import (
    create_engine, String, Integer, Boolean, DateTime, ForeignKey,
    Numeric, Text, select, func
)
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session
)
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./morroway.db")
APP_SECRET = os.getenv("APP_SECRET", "development-only-change-this-secret")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@morroway.local").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "ChangeThisPassword123!")
DELIVERY_FEE = Decimal(os.getenv("DELIVERY_FEE", "4.99"))
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
SESSION_MAX_AGE = 60 * 60 * 12

try:
    APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Colombo"))
except ZoneInfoNotFoundError as exc:
    raise RuntimeError("Invalid APP_TIMEZONE. Use a valid IANA timezone.") from exc

if DELIVERY_FEE < 0:
    raise RuntimeError("DELIVERY_FEE cannot be negative.")

engine_kwargs = (
    {"connect_args": {"check_same_thread": False}}
    if DATABASE_URL.startswith("sqlite")
    else {}
)
engine = create_engine(DATABASE_URL, future=True, **engine_kwargs)
SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)
serializer = URLSafeTimedSerializer(APP_SECRET, salt="morroway-admin-session")


# ---------------------------------------------------------------------------
# Database models
# ---------------------------------------------------------------------------

class Base(DeclarativeBase):
    pass


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    image_url: Mapped[str] = mapped_column(Text, nullable=False)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    featured: Mapped[bool] = mapped_column(Boolean, default=False)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_number: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    phone: Mapped[str] = mapped_column(String(40), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), default="demo")
    payment_status: Mapped[str] = mapped_column(String(30), default="simulated_paid")
    status: Mapped[str] = mapped_column(String(30), default="new")
    # Stored as naive UTC for compatibility with the existing SQLite database.
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        index=True
    )
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), nullable=False)
    menu_item_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order: Mapped[Order] = relationship(back_populates="items")


class Admin(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------------------
# Database and security helpers
# --------------------------------------------------------------------------------------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 310_000
    )
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 310_000
        ).hex()
        return secrets.compare_digest(candidate, digest_hex)
    except (ValueError, TypeError, AttributeError):
        return False


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def require_same_origin(request: Request) -> None:
    """Reject cross-origin browser requests to cookie-authenticated mutations."""
    origin = request.headers.get("origin")
    if not origin:
        referer = request.headers.get("referer")
        if referer:
            origin = f"{urlsplit(referer).scheme}://{urlsplit(referer).netloc}"

    request_host = request.headers.get("host", "").lower()
    if not origin or not request_host:
        raise HTTPException(status_code=403, detail="Origin verification failed.")

    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != request_host:
        raise HTTPException(status_code=403, detail="Cross-origin request rejected.")


# Lightweight per-process login throttling. For multi-worker production
# deployments, replace this with a shared Redis/database rate limiter.
_login_lock = threading.Lock()
_login_attempts: dict[str, tuple[int, float, float]] = {}
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60


def check_login_throttle(ip: str) -> None:
    now = time.monotonic()
    with _login_lock:
        attempts, window_start, locked_until = _login_attempts.get(ip, (0, now, 0))
        if locked_until > now:
            raise HTTPException(
                status_code=429,
                detail="Too many sign-in attempts. Please wait before trying again."
            )
        if now - window_start >= LOGIN_WINDOW_SECONDS:
            _login_attempts[ip] = (0, now, 0)


def record_login_failure(ip: str) -> None:
    now = time.monotonic()
    with _login_lock:
        attempts, window_start, locked_until = _login_attempts.get(ip, (0, now, 0))
        if now - window_start >= LOGIN_WINDOW_SECONDS:
            attempts, window_start = 0, now
        attempts += 1
        if attempts >= LOGIN_MAX_FAILURES:
            locked_until = now + LOGIN_LOCK_SECONDS
        _login_attempts[ip] = (attempts, window_start, locked_until)


def clear_login_failures(ip: str) -> None:
    with _login_lock:
        _login_attempts.pop(ip, None)


def current_admin(request: Request, db: Session = Depends(get_db)) -> Admin:
    token = request.cookies.get("morroway_admin")
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in.")
    try:
        payload = serializer.loads(token, max_age=SESSION_MAX_AGE)
        admin_id = int(payload["admin_id"])
        admin = db.get(Admin, admin_id)
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(
            status_code=401,
            detail="Your session has expired. Please sign in again."
        )
    if not admin or not admin.active:
        raise HTTPException(status_code=401, detail="Admin account is unavailable.")
    return admin


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------

class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class OrderLineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menu_item_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=20)


class OrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    phone: str = Field(min_length=5, max_length=40)
    order_type: Literal["delivery", "pickup"]
    address: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = Field(default=None, max_length=1000)
    items: list[OrderLineInput] = Field(min_length=1, max_length=30)

    @field_validator("customer_name", "email", "phone")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("email")
    @classmethod
    def basic_email_check(cls, value: str) -> str:
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("Enter a valid email address.")
        return value.lower()


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal[
        "new", "accepted", "preparing", "ready_for_pickup",
        "ready_for_delivery", "out_for_delivery", "completed", "cancelled"
    ]


class MenuCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)
    category: str = Field(min_length=1, max_length=80)
    price: Decimal = Field(gt=0, le=10000, max_digits=10, decimal_places=2)
    image_url: str = Field(min_length=1, max_length=2000)
    available: bool = True
    featured: bool = False

    @field_validator("name", "category")
    @classmethod
    def strip_menu_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value

    @field_validator("image_url")
    @classmethod
    def safe_image_url(cls, value: str) -> str:
        value = value.strip()
        if not (
            value.startswith("https://")
            or value.startswith("http://")
            or value.startswith("/")
        ):
            raise ValueError("Image URL must be HTTP(S) or a site-relative path.")
        return value


# ---------------------------------------------------------------------------
# Application and startup
# ---------------------------------------------------------------------------

app = FastAPI(title="MORROWAY Restaurant OS API", version="2.1.0")
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


@app.on_event("startup")
def startup():
    if ENVIRONMENT == "production":
        if APP_SECRET == "development-only-change-this-secret" or len(APP_SECRET) < 32:
            raise RuntimeError("Set a strong APP_SECRET of at least 32 characters.")
        if ADMIN_PASSWORD == "ChangeThisPassword123!":
            raise RuntimeError("Set a unique ADMIN_PASSWORD before production.")
        if not COOKIE_SECURE:
            raise RuntimeError("Set COOKIE_SECURE=1 when running in production.")

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        admin = db.scalar(select(Admin).where(Admin.email == ADMIN_EMAIL))
        if not admin:
            db.add(Admin(
                email=ADMIN_EMAIL,
                password_hash=hash_password(ADMIN_PASSWORD),
                active=True
            ))

        if db.scalar(select(func.count(MenuItem.id))) == 0:
            seed = [
                ("Truffle Parmesan Fries", "Crisp golden fries, shaved parmesan, truffle aioli.", "Small Plates", "12.00", "https://images.unsplash.com/photo-1573080496219-bb080dd4f877?w=1000&q=85", True),
                ("Burrata Heirloom Tomato", "Creamy burrata, heirloom tomato, basil oil, sourdough.", "Small Plates", "16.00", "https://images.unsplash.com/photo-1608039829572-78524f79c4c7?w=1000&q=85", True),
                ("Signature Wagyu Burger", "Wagyu beef, aged cheddar, caramelised onion, brioche.", "Mains", "28.00", "https://images.unsplash.com/photo-1568901346375-23c9450c58cd?w=1000&q=85", True),
                ("Wild Mushroom Tagliatelle", "Hand-cut pasta, wild mushrooms, parmesan cream.", "Mains", "26.00", "https://images.unsplash.com/photo-1473093295043-cdd812d0e601?w=1000&q=85", True),
                ("Rosemary Roast Chicken", "Herb-brined chicken, silky mash, seasonal greens.", "Mains", "29.00", "https://images.unsplash.com/photo-1532550907401-a500c9a57435?w=1000&q=85", False),
                ("Dark Chocolate Fondant", "Warm chocolate centre, vanilla bean gelato.", "Desserts", "14.00", "https://images.unsplash.com/photo-1606313564200-e75d5e30476c?w=1000&q=85", True),
                ("Vanilla Panna Cotta", "Madagascar vanilla, seasonal berries, citrus.", "Desserts", "13.00", "https://images.unsplash.com/photo-1488477181946-6428a0291777?w=1000&q=85", False),
                ("Blood Orange Spritz", "Blood orange, sparkling citrus, fresh rosemary.", "Drinks", "11.00", "https://images.unsplash.com/photo-1513558161293-cdaf765edfd4?w=1000&q=85", False),
            ]
            for name, desc, cat, price, image, featured in seed:
                db.add(MenuItem(
                    name=name, description=desc, category=cat,
                    price=Decimal(price), image_url=image, featured=featured
                ))
        db.commit()


# ---------------------------------------------------------------------------
# Timezone helpers for dashboard reporting
# ---------------------------------------------------------------------------

def local_date_start_as_utc_naive(day: date) -> datetime:
    local_start = datetime.combine(day, datetime.min.time(), tzinfo=APP_TIMEZONE)
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Public pages and customer APIs
# ---------------------------------------------------------------------------

@app.get("/")
def customer_home():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/admin/login")
def admin_login_page():
    return FileResponse(FRONTEND_DIR / "admin-login.html")


@app.get("/admin")
def admin_page(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("morroway_admin")
    if not token:
        return RedirectResponse("/admin/login", status_code=303)
    try:
        payload = serializer.loads(token, max_age=SESSION_MAX_AGE)
        admin = db.get(Admin, int(payload["admin_id"]))
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        return RedirectResponse("/admin/login", status_code=303)
    if not admin or not admin.active:
        return RedirectResponse("/admin/login", status_code=303)
    return FileResponse(FRONTEND_DIR / "admin.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "MORROWAY Restaurant OS"}


@app.get("/api/menu")
def get_menu(db: Session = Depends(get_db)):
    items = db.scalars(
        select(MenuItem)
        .where(MenuItem.available.is_(True))
        .order_by(MenuItem.category, MenuItem.id)
    ).all()
    return [
        {
            "id": x.id, "name": x.name, "description": x.description,
            "category": x.category, "price": float(x.price),
            "image_url": x.image_url, "featured": x.featured
        }
        for x in items
    ]


@app.post("/api/orders", status_code=201)
def create_order(data: OrderInput, db: Session = Depends(get_db)):
    if data.order_type == "delivery" and not (data.address and data.address.strip()):
        raise HTTPException(422, "A delivery address is required.")

    # Combine repeated item IDs and enforce a maximum of 20 per menu item.
    quantities: dict[int, int] = {}
    for line in data.items:
        quantities[line.menu_item_id] = quantities.get(line.menu_item_id, 0) + line.quantity
        if quantities[line.menu_item_id] > 20:
            raise HTTPException(422, "Maximum quantity per menu item is 20.")

    ids = list(quantities)
    menu_items = {
        item.id: item
        for item in db.scalars(
            select(MenuItem).where(
                MenuItem.id.in_(ids), MenuItem.available.is_(True)
            )
        ).all()
    }
    if len(menu_items) != len(ids):
        raise HTTPException(
            400, "One or more menu items are unavailable. Refresh the menu."
        )

    subtotal = Decimal("0.00")
    order_lines = []
    for item_id, quantity in quantities.items():
        item = menu_items[item_id]
        subtotal += item.price * quantity
        order_lines.append((item, quantity))

    fee = money(DELIVERY_FEE) if data.order_type == "delivery" else Decimal("0.00")
    order = Order(
        order_number="MW-" + secrets.token_hex(4).upper(),
        customer_name=data.customer_name.strip(),
        email=data.email.strip().lower(),
        phone=data.phone.strip(),
        order_type=data.order_type,
        address=data.address.strip() if data.order_type == "delivery" and data.address else None,
        notes=data.notes.strip() if data.notes and data.notes.strip() else None,
        subtotal=money(subtotal),
        delivery_fee=fee,
        total=money(subtotal + fee),
        payment_method="demo",
        payment_status="simulated_paid",
        status="new"
    )
    for item, quantity in order_lines:
        order.items.append(OrderItem(
            menu_item_id=item.id,
            name_snapshot=item.name,
            unit_price=item.price,
            quantity=quantity
        ))

    try:
        db.add(order)
        db.commit()
        db.refresh(order)
    except Exception:
        db.rollback()
        raise

    return {
        "order_number": order.order_number,
        "status": order.status,
        "total": float(order.total),
        "message": "Your demo order has been received."
    }


# ---------------------------------------------------------------------------
# Admin authentication
# ---------------------------------------------------------------------------

@app.post("/api/admin/login")
def admin_login(
    data: LoginInput, request: Request, response: Response,
    db: Session = Depends(get_db)
):
    require_same_origin(request)
    ip = request.client.host if request.client else "unknown"
    check_login_throttle(ip)

    admin = db.scalar(select(Admin).where(Admin.email == data.email.strip().lower()))
    if not admin or not admin.active or not verify_password(data.password, admin.password_hash):
        record_login_failure(ip)
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    clear_login_failures(ip)
    token = serializer.dumps({"admin_id": admin.id})
    response.set_cookie(
        "morroway_admin", token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=SESSION_MAX_AGE,
        path="/"
    )
    return {"ok": True, "email": admin.email}


@app.post("/api/admin/logout")
def admin_logout(
    request: Request, response: Response,
    admin: Admin = Depends(current_admin)
):
    require_same_origin(request)
    response.delete_cookie(
        "morroway_admin", path="/", httponly=True,
        secure=COOKIE_SECURE, samesite="lax"
    )
    return {"ok": True}


@app.get("/api/admin/me")
def admin_me(admin: Admin = Depends(current_admin)):
    return {"email": admin.email}


# ---------------------------------------------------------------------------
# Admin dashboard and order management
# ---------------------------------------------------------------------------

@app.get("/api/admin/dashboard")
def dashboard(
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    today = datetime.now(APP_TIMEZONE).date()
    start_today = local_date_start_as_utc_naive(today)
    tomorrow = local_date_start_as_utc_naive(today + timedelta(days=1))
    start_28 = local_date_start_as_utc_naive(today - timedelta(days=27))

    first_this_month = today.replace(day=1)
    first_previous_month = (first_this_month - timedelta(days=1)).replace(day=1)
    first_previous_month_dt = local_date_start_as_utc_naive(first_previous_month)
    first_this_month_dt = local_date_start_as_utc_naive(first_this_month)

    def order_count(start: datetime, end: datetime) -> int:
        return db.scalar(
            select(func.count(Order.id)).where(
                Order.created_at >= start, Order.created_at < end
            )
        ) or 0

    def revenue(start: datetime, end: datetime) -> float:
        value = db.scalar(
            select(func.coalesce(func.sum(Order.total), 0)).where(
                Order.created_at >= start,
                Order.created_at < end,
                Order.status != "cancelled"
            )
        )
        return float(value or 0)

    recent = db.scalars(
        select(Order).order_by(Order.created_at.desc()).limit(12)
    ).all()

    return {
        "today_orders": order_count(start_today, tomorrow),
        "last_28_days_orders": order_count(start_28, tomorrow),
        "today_revenue": revenue(start_today, tomorrow),
        "previous_month_revenue": revenue(first_previous_month_dt, first_this_month_dt),
        "recent_orders": [
            {
                "id": order.id,
                "order_number": order.order_number,
                "customer_name": order.customer_name,
                "order_type": order.order_type,
                "total": float(order.total),
                "status": order.status,
                "created_at": order.created_at.isoformat(timespec="minutes"),
                "items": [
                    {"name": item.name_snapshot, "quantity": item.quantity}
                    for item in order.items
                ]
            }
            for order in recent
        ]
    }


@app.get("/api/admin/orders")
def admin_orders(
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    orders = db.scalars(
        select(Order).order_by(Order.created_at.desc()).limit(100)
    ).all()
    return [
        {
            "id": order.id,
            "order_number": order.order_number,
            "customer_name": order.customer_name,
            "email": order.email,
            "phone": order.phone,
            "order_type": order.order_type,
            "address": order.address,
            "notes": order.notes,
            "subtotal": float(order.subtotal),
            "delivery_fee": float(order.delivery_fee),
            "total": float(order.total),
            "status": order.status,
            "created_at": order.created_at.isoformat(timespec="minutes"),
            "items": [
                {
                    "name": item.name_snapshot,
                    "quantity": item.quantity,
                    "unit_price": float(item.unit_price)
                }
                for item in order.items
            ]
        }
        for order in orders
    ]


@app.patch("/api/admin/orders/{order_id}/status")
def update_order_status(
    order_id: int, data: StatusInput, request: Request,
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    require_same_origin(request)
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    order.status = data.status
    db.commit()
    return {"ok": True, "status": order.status}


# ---------------------------------------------------------------------------
# Admin menu management
# ---------------------------------------------------------------------------

@app.get("/api/admin/menu")
def admin_menu(
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    items = db.scalars(
        select(MenuItem).order_by(MenuItem.category, MenuItem.name)
    ).all()
    return [
        {
            "id": item.id,
            "name": item.name,
            "description": item.description,
            "category": item.category,
            "price": float(item.price),
            "image_url": item.image_url,
            "available": item.available,
            "featured": item.featured
        }
        for item in items
    ]


@app.post("/api/admin/menu", status_code=201)
def add_menu_item(
    data: MenuCreate, request: Request,
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    require_same_origin(request)
    item = MenuItem(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "name": item.name}


@app.patch("/api/admin/menu/{item_id}/availability")
def toggle_menu_item(
    item_id: int, request: Request,
    db: Session = Depends(get_db),
    admin: Admin = Depends(current_admin)
):
    require_same_origin(request)
    item = db.get(MenuItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")
    item.available = not item.available
    db.commit()
    return {"id": item.id, "available": item.available}


@app.get("/api/admin/settings")
def get_settings(admin: Admin = Depends(current_admin)):
    return {
        "currency": "USD",
        "language": "en",
        "delivery_fee": float(DELIVERY_FEE),
        "restaurant_scope": "single"
    }


@app.get("/docs", include_in_schema=False)
def swagger_docs():
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(openapi_url="/openapi.json", title="MORROWAY API")
