# RCM Analytics API

![CI](https://github.com/luis8choa/RCM-Analytics-API/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11+-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

A REST API that turns healthcare **Revenue Cycle Management (RCM)** data into the KPIs billing teams actually watch: denial rate by payer, time to payment, aging of unpaid claims, staff productivity and error rate, plus webhook alerts when a KPI crosses a threshold.

It runs on **synthetic data** (fictional payers, generated patients). It contains no PHI and is a portfolio project, not a production billing system.

## Why this project

Every claim a provider sends to an insurer (payer) is paid, denied, appealed or still pending. Whether an organization gets paid on time depends on how well the team tracks that cycle. I built this while working in RCM operations, to practice turning that domain knowledge into a backend: clear metric definitions, a tested service layer and a deployable API.

## What it does

- **Denial rate** per payer, filterable by payer and date range, and as a weekly trend.
- **Days to payment** (average days from submission to payment), overall and by department, against a 40-day benchmark.
- **Aging buckets** for unpaid claims: 0-30, 31-60, 61-90, 90+ days.
- **Staff analytics:** claims processed vs the team average, error rate per person, open workload per person.
- **Alerts:** configure a threshold on `denial_rate` or `ar_days`; when you call `POST /alerts/evaluate`, matching alerts are sent to an HTTPS webhook.
- **Security basics:** JWT auth, bcrypt password hashes, admin-only user creation, rate limiting, SSRF protection on webhooks.

## Metric definitions

These are the exact formulas the code uses. Read them before comparing the numbers with another tool.

| Metric | Definition |
|--------|-----------|
| **Denial rate** | `(denied + appealed) / (paid + denied + appealed)`. Pending claims have no payer decision yet, so they are excluded. An appealed claim was denied first, so it counts as denied. |
| **Days to payment** (`average_ar_days`) | Mean of `paid_at - submitted_at` over paid claims. **Not** the accounting *Days in A/R* ratio (total A/R / average daily charges). |
| **Aging bucket** | Age since `submitted_at` of claims that are `pending` or `appealed` and have no `paid_at`. |
| **Claims processed** | Distinct claims a person has an activity on in the period. Several actions on the same claim count once. |
| **Daily average** | Claims processed / calendar days of the period (the requested dates, or first recorded activity to now). |
| **Error rate** | Activities flagged with an error / all activities, per person. |
| **Open workload** | Distinct `pending` or `appealed` claims a person has touched; `top_payer` is the payer with the most of them. |

## Architecture

```
Client (Swagger UI / curl / app)
        │ HTTPS
┌───────▼──────────────────────────────────────┐
│ FastAPI                                      │
│  middleware: CORS, rate limiting             │
│  routers ─► schemas (validation) ─► services │
│  auth: JWT + bcrypt        security: SSRF    │
└───────┬──────────────────────────────────────┘
        │ SQLAlchemy 2.0 (+ Alembic migrations)
┌───────▼──────────────┐
│ PostgreSQL 16        │
│ staff · claims ·     │
│ staff_activity ·     │
│ alert_configs        │
└──────────────────────┘
```

A request flows `router → schema → service → model`. Routers only handle HTTP and auth, schemas validate input and shape output, and services hold the queries and business rules.

## Tech stack

| Layer | Technology |
|-------|-----------|
| Framework | FastAPI, Uvicorn |
| Database | PostgreSQL 16 |
| ORM and migrations | SQLAlchemy 2.0, Alembic |
| Validation and settings | Pydantic v2, pydantic-settings |
| Auth | JWT (python-jose), bcrypt |
| Rate limiting | slowapi |
| Webhooks | httpx |
| Tests | pytest, pytest-cov, pytest-asyncio |
| Tooling | uv, ruff, mypy, Docker, GitHub Actions |

## API endpoints

All routes except `/`, `/health` and `/auth/token` require `Authorization: Bearer <token>`.

### Auth
| Method | Path | Description |
|--------|------|-------------|
| POST | `/auth/token` | Log in (form fields `username` = email, `password`), returns a JWT valid for 30 minutes |
| POST | `/auth/register` | Create a staff user. **Admin only** |

### Claims
| Method | Path | Description |
|--------|------|-------------|
| GET | `/claims` | List claims. Query: `payer`, `status`, `skip`, `limit` (max 500) |
| GET | `/claims/{id}` | One claim |
| POST | `/claims` | Create a claim. Validates CPT/HCPCS code and that payment fields match the status |
| GET | `/claims/denial-rate` | Denial rate per payer. Query: `payer`, `from_date`, `to_date` |
| GET | `/claims/trends` | Weekly volume and denial rate. Query: `weeks` (1-52). `denial_rate` is `null` for a week with no decided claims |

### AR
| Method | Path | Description |
|--------|------|-------------|
| GET | `/ar/days` | Days to payment vs benchmark. Query: `department` |
| GET | `/ar/by-department` | Days to payment per department |
| GET | `/ar/aging-buckets` | Unpaid claims per aging bucket |

### Staff
| Method | Path | Description |
|--------|------|-------------|
| GET | `/staff/productivity` | Claims processed vs team average. Query: `from_date`, `to_date` |
| GET | `/staff/error-rate` | Error rate per person. Query: `from_date`, `to_date` |
| GET | `/staff/workload` | Open claims per person and their top payer |

### Alerts
| Method | Path | Description |
|--------|------|-------------|
| GET | `/alerts` | Active alert configurations |
| POST | `/alerts/configure` | Create an alert (`denial_rate` or `ar_days`, operator `gt/lt/gte/lte`, threshold, HTTPS webhook) |
| DELETE | `/alerts/{id}` | Deactivate an alert (soft delete) |
| POST | `/alerts/evaluate` | Evaluate every active alert now and send webhooks for those that fire |

Interactive docs: `/docs` (Swagger UI) and `/redoc`.

## Running locally

**Prerequisites:** Python 3.11+, Docker, [uv](https://docs.astral.sh/uv/).

```bash
# 1. Clone and install
git clone https://github.com/luis8choa/RCM-Analytics-API.git
cd RCM-Analytics-API
uv sync --extra dev

# 2. Configure (docker-compose reads this file too)
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD, SECRET_KEY, and the first admin:
#   SEED_ADMIN_EMAIL=you@example.com
#   SEED_ADMIN_PASSWORD=at-least-8-chars
#   python -c "import secrets; print(secrets.token_urlsafe(48))"   # for SECRET_KEY

# 3. Start PostgreSQL, migrate, seed
docker compose up -d
uv run alembic upgrade head
uv run python seed.py          # run once: running it again adds more sample data

# 4. Start the API
uv run uvicorn app.main:app --reload
```

`/auth/register` needs an admin, so the seed script creates the first one from `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`. It also loads 15 staff members, 500 claims and two example alerts.

Try it:

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/token \
  -d "username=you@example.com&password=at-least-8-chars" | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

curl -s -H "Authorization: Bearer $TOKEN" localhost:8000/claims/denial-rate
curl -s -H "Authorization: Bearer $TOKEN" localhost:8000/ar/aging-buckets
```

In Swagger UI (`/docs`) use the **Authorize** button with the same email and password.

### Configuration

| Variable | Default | Purpose |
|----------|---------|---------|
| `POSTGRES_*` | none | Database connection |
| `SECRET_KEY` | none | JWT signing key |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | 30 | Token lifetime |
| `ALLOWED_ORIGINS` | localhost:3000, :8080 | CORS origins, comma separated |
| `RATE_LIMIT_DEFAULT` | `120/minute` | Per-IP limit for every route (`/health` is exempt) |
| `RATE_LIMIT_LOGIN` | `10/minute` | Per-IP limit for `/auth/token` |
| `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD` | empty | First admin, used only by `seed.py` |

## Tests

```bash
uv run pytest                  # SQLite, fast; fails below 80% coverage

# Against PostgreSQL, like CI does. Tables are dropped after every test,
# so use a throwaway database.
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/rcm_test uv run pytest
```

CI runs the suite against PostgreSQL 16. SQLite is the default locally because it needs no server, but some behavior differs between engines (a `Decimal` returned only by PostgreSQL once broke alerts without any local test noticing), so the Postgres run is the one that counts.

## Deployment

`render.yaml` is a Render blueprint: it provisions a PostgreSQL instance, runs `alembic upgrade head` and starts Uvicorn with `--proxy-headers` so rate limits use the real client IP. The `Dockerfile` builds the API image only; it does not run migrations.

## Project structure

```
app/
├── main.py          # app, middleware, error handlers, /health
├── config.py        # settings from environment (pydantic-settings)
├── database.py      # engine, session, get_db
├── models.py        # Staff, Claim, StaffActivity, AlertConfig
├── schemas.py       # request/response models and validation
├── auth.py          # password hashing, JWT, current-user and admin dependencies
├── security.py      # webhook URL checks (SSRF protection)
├── rate_limit.py    # shared slowapi limiter
├── routers/         # HTTP layer per domain
└── services/        # queries and business rules
alembic/             # migrations
tests/               # pytest suite
seed.py              # synthetic data generator
```

## Design decisions

- **Service layer.** Queries and rules live in `services/`, so they are testable without HTTP and reusable: the alert evaluator calls the same functions as the endpoints, with no internal HTTP calls.
- **Strict input, lenient output.** `ClaimCreate` validates CPT/HCPCS format, positive amounts and payment/status consistency, while response models still serialize whatever is already stored.
- **Two-step SSRF protection for webhooks.** The URL is validated when the alert is configured (HTTPS only, port 443, no credentials, no internal hostnames or private IPs) and the hostname is resolved again right before sending, with redirects disabled, because a hostname that was public at configuration time can later point to an internal address.
- **Soft delete for alerts.** Deactivating keeps the history of what was configured.
- **Dialect-aware SQL.** Date arithmetic and week bucketing differ between PostgreSQL and SQLite, so the services pick the expression by dialect and the suite covers both.

## Known limitations

Stated so nobody has to discover them:

- **Days to payment is not Days in A/R.** It only looks at paid claims, so it understates how slowly the unpaid backlog moves; `/ar/aging-buckets` shows that side.
- **Net denial rate.** A claim whose appeal succeeds is stored as `paid`, so the rate is net of successful appeals, not the initial denial rate.
- **Alerts run on demand.** `POST /alerts/evaluate` must be called by something (cron, a scheduler); nothing evaluates them in the background yet.
- **Coarse authorization.** Only `/auth/register` requires the admin role. Any authenticated user can create claims and configure alerts.
- **Rate limits are per process.** Counters live in memory, so with several workers the effective limit is multiplied.
- **DNS rebinding window.** The IP validated before sending a webhook and the IP the HTTP client connects to come from separate lookups. Closing it needs connection pinning or an egress proxy (noted in `app/security.py`).
- **Money is stored as `Float`.** Fine for analytics on synthetic data, wrong for real accounting; it would be `Numeric` in production.
- **`GET /claims` pages without a defined order.** Add an `ORDER BY` before relying on `skip`/`limit` for stable pagination.
- **No token revocation or refresh tokens.** A token is valid until it expires.
- **Synthetic data only.** No PHI handling, audit logging or HIPAA controls.

## Domain glossary

| Term | Meaning |
|------|---------|
| Claim | Invoice a provider submits to a payer for a service |
| Payer | Insurance company responsible for paying the claim |
| CPT / HCPCS | Codes identifying the procedure or service (e.g. 99213 = office visit) |
| Adjudicated | A claim the payer has decided: paid, denied or appealed |
| Denial | The payer refuses to pay, usually with a reason (missing prior authorization, duplicate claim, timely filing) |
| Appeal | The provider contests a denial |
| A/R (accounts receivable) | Money owed to the provider and not yet collected |

## License

[MIT](LICENSE)

## Author

**Luis Ochoa**, Biomedical Engineer · Data Analyst · Backend Developer

[LinkedIn](https://linkedin.com/in/luisochoad/) · [GitHub](https://github.com/luis8choa)
