# MORROWAY Restaurant OS â€” Luxury Edition (v2)

A local-first full-stack restaurant ordering demo with:
- Premium customer-facing menu and cart
- Food photography on menu cards
- Pickup and delivery checkout
- Simulated payment only (no card details collected)
- FastAPI REST API and SQLAlchemy database
- Private admin login at `/admin/login` (not linked in customer navigation)
- Admin dashboard metrics, order management and menu availability controls
- Dashboard refresh every 30 seconds

## 1. Requirements
- Python 3.10+
- Windows PowerShell, macOS Terminal or Linux shell

## 2. Install and run (Windows PowerShell)
Open PowerShell in the extracted `morroway-restaurant-os-v2` folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and change `APP_SECRET` and `ADMIN_PASSWORD` before using the app beyond local testing. Then run:

```powershell
uvicorn backend.main:app --reload
```

Open:
- Customer website: http://127.0.0.1:8000/
- Private admin login: http://127.0.0.1:8000/admin/login
- API documentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/api/health

The initial admin account is created using the ADMIN_EMAIL and ADMIN_PASSWORD environment variables.

For deployment, configure a unique admin email and strong password through the hosting provider's environment settings. Never publish admin credentials in this repository.

The app seeds the admin on first startup. If an admin already exists in the database, changing the environment password does not overwrite the existing password.

## 3. Database
By default the app uses SQLite in `morroway.db` for straightforward local development. Set `DATABASE_URL` in `.env` to a PostgreSQL SQLAlchemy URL when you are ready to configure PostgreSQL. A production PostgreSQL deployment also needs the PostgreSQL driver installed.

## 4. Important behaviour
- Menu prices and totals are calculated on the server; the browser cannot choose its own order total.
- The server checks item availability and stores name/price snapshots in each order.
- Delivery address is required only for delivery.
- Pickup has no delivery charge. Delivery uses the configured flat `DELIVERY_FEE`.
- Revenue excludes cancelled orders.
- "Last 28 days" includes today and the previous 27 calendar days.
- "Previous month" means the previous full calendar month.
- Order data and dashboard timestamps currently use the server's local clock. Configure the host timezone consistently before deployment.
- Menu photography uses remote Unsplash image URLs, so internet access is required to load those images.

## 5. Before public deployment
This is a development starter, not a production-ready payment or restaurant system. Before deployment:
- Use HTTPS and set `COOKIE_SECURE=1`.
- Set a long, random `APP_SECRET` and a strong unique admin password.
- Add CSRF protection, login rate limiting, audit logs and account recovery.
- Configure PostgreSQL, migrations/backups and a production process manager.
- Add a proper privacy notice, terms, food/allergen information and operational policies.
- Replace demo payment with a compliant payment provider only if required.
- Validate email/phone and add order notification delivery.
- Review data retention and access controls.
