# PaySplit Backend

PaySplit is a backend API for a payment-splitting platform. It provides user authentication, wallet management, beneficiary management, payment split rules, funding records, payout transfers, transaction history, notifications, KYC verification, audit logging, and scheduled processing.

The backend is built with **FastAPI and PostgreSQL**, with integrations for Monnify, Dojah, and Brevo.

> **Important:** PaySplit is still subject to external provider approval and integration limitations. Monnify disbursement approval is pending, and Dojah Preview has outstanding callback-correlation and AML-status limitations. Do not treat live payouts or the full KYC workflow as production-ready until these issues are resolved and verified.

---

## 1. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming language |
| FastAPI | REST API framework |
| Pydantic | Request validation and response schemas |
| SQLAlchemy | ORM and database operations |
| PostgreSQL | Relational database |
| Alembic | Database migrations |
| Psycopg | PostgreSQL driver |
| JWT | Authentication and token management |
| Passlib / bcrypt | Password hashing |
| HTTPX | External API communication |
| Ruff | Linting and formatting |
| Pytest | Automated testing |
| GitHub Actions | CI and scheduled processing |

### External services

- **Monnify:** Payment and wallet-funding integration.
- **Dojah:** KYC verification integration.
- **Brevo:** Email and notification delivery.

---

## 2. Core Features

### Authentication and user management
- User registration and login.
- Password hashing.
- JWT-based authentication.
- Access and refresh token handling.
- Protected endpoints.
- Login notifications and security alerts.

### Wallet management
- Wallet records and balances.
- Wallet funding records.
- Funding status tracking.
- Transaction history.
- Ledger-based financial records.

### Beneficiaries
- Create and manage beneficiaries.
- Store beneficiary details.
- Associate beneficiaries with users.

### Split rules
- Create and manage payment-splitting rules.
- Configure how funds are allocated.
- Associate split rules with beneficiaries.

### Payouts
- Payout transfer records.
- Payout status tracking.
- Transfer-related transaction history.
- Financial record consistency.

**Note:** Actual disbursement must remain disabled until the required Monnify approval and live-provider verification are complete.

### KYC verification
- KYC session management.
- Dojah integration.
- Verification status tracking.
- Webhook-based verification updates.

### Dashboard and transaction history
- Dashboard summaries.
- Transaction history.
- Wallet and funding information.
- Payout information.

### Receipts and statements
- Receipt data.
- Printable transaction receipts.
- PDF statements.
- CSV transaction exports.

### Notifications
- Email notifications.
- Login alerts.
- Notification records and delivery handling.

### Audit logging
- Audit records for important system activities.
- Traceability of sensitive operations.

### Scheduled processing
- Protected internal scheduler endpoint.
- Scheduled processing of eligible paid-funding records.
- GitHub Actions workflow for periodic scheduler execution.

### Ledger reconciliation
- Checks journal entries for balanced debit and credit postings.
- Detects entries with fewer than two postings.
- Reports discrepancies without automatically modifying financial records.

---

## 3. Project Architecture

The project follows a layered architecture that separates HTTP handling, business logic, and database access.

```text
Client / Frontend
       |
       v
FastAPI Routes
       |
       v
Services
       |
       v
Repositories / Database Operations
       |
       v
PostgreSQL
```

External services are accessed through dedicated provider modules.

### Architectural responsibilities

- **Routes:** Define API endpoints, receive requests, validate inputs, and return responses.
- **Schemas:** Define request and response structures using Pydantic.
- **Services:** Contain business logic and coordinate application operations.
- **Models:** Define database entities using SQLAlchemy.
- **Repositories:** Handle database access where repository abstractions are used.
- **Providers:** Encapsulate external integrations such as Monnify, Dojah, and Brevo.
- **Core:** Contains configuration, authentication, security, and shared application functionality.
- **DB:** Contains database connection and session management.

### Project structure

```text
paysplit/
├── app/
│   ├── api/
│   │   ├── routes/
│   │   │   ├── auth.py
│   │   │   ├── beneficiaries.py
│   │   │   ├── kyc.py
│   │   │   ├── payouts.py
│   │   │   ├── reserved_accounts.py
│   │   │   ├── scheduler.py
│   │   │   ├── split_rules.py
│   │   │   ├── wallet.py
│   │   │   └── webhooks.py
│   │   └── deps.py
│   ├── core/
│   │   ├── config.py
│   │   └── ...
│   ├── db/
│   │   ├── base.py
│   │   └── session.py
│   ├── models/
│   ├── providers/
│   │   ├── monnify.py
│   │   ├── dojah.py
│   │   └── ...
│   ├── schemas/
│   ├── services/
│   └── main.py
├── migrations/
│   ├── versions/
│   └── env.py
├── tests/
│   ├── integration/
│   └── ...
├── .github/
│   └── workflows/
│       ├── ci.yml
│       └── scheduler.yml
├── .env.example
├── alembic.ini
├── openapi.json
├── PaySplit.postman_collection.json
├── pyproject.toml
└── README.md
```

---

## 4. Getting Started

### Prerequisites

Install the following:

- Python 3.13 or a compatible supported Python version.
- PostgreSQL.
- Git.
- uv package manager.

### Clone the repository

```bash
git clone https://github.com/MellaTunez10/paysplit.git
cd paysplit
```

### Install dependencies

```bash
uv sync
```

### Configure environment variables

Create your local environment file:

```bash
cp .env.example .env
```

Update `.env` with your local PostgreSQL connection details, application secrets, and external provider credentials.

**Never commit `.env` or expose production credentials.**

Use `.env.example` as the reference for the required configuration variables.

### Run database migrations

```bash
uv run alembic upgrade head
```

### Start the development server

```bash
uv run uvicorn app.main:app --reload
```

The API will be available at:

```text
http://127.0.0.1:8000
```

---

## 5. API Documentation

FastAPI automatically generates interactive API documentation.

| Resource | URL |
|---|---|
| Swagger UI | http://127.0.0.1:8000/docs |
| ReDoc | http://127.0.0.1:8000/redoc |
| OpenAPI JSON | http://127.0.0.1:8000/openapi.json |
| Health check | http://127.0.0.1:8000/health |

The exported `openapi.json` file contains the API schema.

The `PaySplit.postman_collection.json` file provides a Postman collection for exploring the API.

The Postman collection uses configurable variables:

- `baseUrl`
- `accessToken`

Review and configure request bodies and authentication variables before using the collection.

---

## 6. Database Management

PaySplit uses PostgreSQL as its primary relational database.

Alembic manages database schema changes.

### Apply migrations

```bash
uv run alembic upgrade head
```

### Check the current migration

```bash
uv run alembic current
```

### View migration history

```bash
uv run alembic history
```

### View migration heads

```bash
uv run alembic heads
```

### Generate a migration

After making changes to SQLAlchemy models:

```bash
uv run alembic revision --autogenerate -m "describe your changes"
```

Review generated migration files before applying them.

### Roll back one migration

```bash
uv run alembic downgrade -1
```

Do not run destructive migrations against production without a verified backup and an appropriate deployment plan.

---

## 7. Testing

PaySplit uses Pytest for automated testing.

### Run the complete test suite

```bash
uv run pytest -q
```

### Run tests with verbose output

```bash
uv run pytest -v
```

### Run a specific test file

```bash
uv run pytest -q tests/test_auth.py
```

### Run PostgreSQL integration tests

The integration tests use an isolated local PostgreSQL test database.

Example:

```bash
TEST_DATABASE_URL='postgresql+psycopg://paysplit_test:paysplit_test_local_only@127.0.0.1:5433/paysplit_test' \
uv run pytest -q tests/integration/test_postgres_persistence.py
```

Configure the test database independently of production. Never point integration tests at a production database.

### Latest verification results

The latest completed verification produced:

| Check | Result |
|---|---|
| Complete automated test suite | 478 passed |
| Skipped tests | 2 |
| PostgreSQL integration tests | 2 passed |
| Ruff linting | Passed |
| Ruff formatting check | Passed |
| OpenAPI JSON validation | Passed |
| Postman collection JSON validation | Passed |
| Git diff whitespace check | Passed |

Run the checks again after making changes to confirm the current state.

---

## 8. Code Quality

### Ruff linting

```bash
uv run ruff check .
```

### Format Python files

```bash
uv run ruff format .
```

### Verify formatting

```bash
uv run ruff format --check .
```

### Check Git whitespace errors

```bash
git diff --check
```

Run linting, formatting, and tests before submitting changes.

---

## 9. Security and Financial Safeguards

Security and financial consistency are important because PaySplit handles wallet and payout-related records.

### Authentication
- Passwords are hashed rather than stored as plaintext.
- Protected endpoints require authentication.
- JWT access and refresh tokens are used.
- Refresh tokens are stored in hashed form.

### Rate limiting
Rate limits are applied to sensitive endpoints to reduce abuse and automated request attacks.

### Webhook verification
- Monnify webhook signatures are validated.
- Production configuration rejects missing Monnify signatures.
- Dojah webhook signatures are validated.
- Invalid webhook signatures are rejected.

### Scheduler protection
The internal scheduler endpoint requires a configured secret and uses constant-time comparison for secret validation.

### CORS
CORS is configured using the frontend origin specified in `FRONTEND_URL`.

For production:
- Set `FRONTEND_URL` to the exact frontend origin, including the scheme.
- Avoid wildcard origins when credentials are enabled.

### Production configuration
Production settings reject:
- Debug mode being enabled.
- A missing scheduler secret.

Ensure `APP_ENV` is set correctly for production so production-specific security checks are applied.

### Financial integrity
- Financial amounts should use integer kobo or appropriate decimal database types.
- Avoid floating-point arithmetic for money.
- Financial database operations should use transactions.
- Ledger postings should remain consistent with their associated financial operations.
- Reconciliation reports discrepancies but does not automatically repair them.

### Important operational rule

Do not execute live payouts or real-money transactions until provider approvals, webhook behavior, reconciliation, and the complete transaction lifecycle have been verified in the appropriate environment.

---

## 10. External Integrations

### Monnify

Monnify provides payment-related functionality, including reserved accounts, wallet funding, and payout-related integration.

Integration responsibilities include:
- Provider API communication.
- Funding status handling.
- Webhook processing.
- Transaction reference handling.
- Payout transfer records.

**Current limitation:** Monnify disbursement approval is pending. Live payout functionality must not be represented as fully operational until approval and end-to-end verification are complete.

### Dojah

Dojah provides identity verification and KYC-related functionality.

Integration responsibilities include:
- KYC session creation.
- Verification requests.
- Callback processing.
- Verification status updates.

**Current limitation:** Dojah Preview has outstanding callback-correlation and AML-status limitations. These must be resolved and tested before claiming complete production KYC functionality.

### Brevo

Brevo is used for email-related notification delivery.

Integration responsibilities include:
- Email notifications.
- Login alerts.
- Application notification messages.

Provider credentials must be configured through environment variables.

---

## 11. Scheduled Processing

PaySplit includes a protected scheduler endpoint for processing eligible paid-funding records.

A GitHub Actions workflow is configured to call the scheduler periodically.

The workflow uses the following GitHub repository secrets:

| Secret | Purpose |
|---|---|
| `PAYSPLIT_API_BASE_URL` | Base URL of the deployed PaySplit API |
| `SCHEDULER_SECRET` | Secret used to authorize scheduler requests |

Configure these under:

**GitHub Repository → Settings → Secrets and variables → Actions**

The API base URL should not include a trailing slash.

The scheduled workflow runs periodically, using the protected internal scheduler endpoint.

Before relying on scheduled processing in production:
- Confirm the API is deployed and reachable.
- Confirm both repository secrets are configured.
- Confirm the scheduler secret matches the API configuration.
- Confirm the workflow runs successfully.
- Verify processing behavior using safe test records.

Do not use real financial transactions merely to test the scheduler.

---

## 12. Deployment

The application can be deployed to a Python-compatible hosting platform with PostgreSQL support.

A production deployment should provide:

- A PostgreSQL database.
- All required environment variables.
- A configured frontend origin.
- Secure application secrets.
- A production database migration process.
- HTTPS.
- Correct webhook URLs.
- A reachable scheduler endpoint if scheduled processing is enabled.

### Example production start command

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

### Deployment checklist

- [ ] Configure production environment variables.
- [ ] Set `APP_ENV` to `production`.
- [ ] Set `DEBUG` to `false`.
- [ ] Configure `FRONTEND_URL`.
- [ ] Configure a strong `SCHEDULER_SECRET`.
- [ ] Configure the production database URL.
- [ ] Apply database migrations.
- [ ] Verify the health endpoint.
- [ ] Verify Swagger documentation.
- [ ] Configure provider webhook URLs.
- [ ] Verify webhook signatures.
- [ ] Configure GitHub Actions secrets if scheduled processing is enabled.
- [ ] Verify application logs and error handling.
- [ ] Test provider integrations in their appropriate sandbox environments.

Do not claim successful production deployment until the deployed service has been tested.

---

## 13. Health Check

The application exposes a health endpoint:

```http
GET /health
```

Example local verification:

```bash
curl -i http://127.0.0.1:8000/health
```

The endpoint should return a successful HTTP response when the application is running.

---

## 14. API Testing with Postman

Import:

```text
PaySplit.postman_collection.json
```

Set the collection variables:

```text
baseUrl = http://127.0.0.1:8000
accessToken = <your_access_token>
```

For protected endpoints, obtain a valid access token through the authentication flow and configure it in Postman.

Use sandbox credentials and test data when exploring external provider workflows.

---

## 15. Development Guidelines

When extending PaySplit:

1. Define or update the SQLAlchemy model.
2. Define the relevant Pydantic schemas.
3. Create or update the database migration.
4. Implement business logic in the service layer.
5. Add or update API routes.
6. Add tests for success and failure cases.
7. Update API documentation and examples where necessary.
8. Run Ruff and the complete test suite.

Keep business logic out of route handlers where practical.

Do not expose sensitive fields such as passwords, tokens, provider secrets, or internal security data in API responses.

Financial operations must be designed around transaction safety, idempotency, and consistent ledger records.

---

## 16. Project Status

The backend has implemented the major application modules and completed a substantial automated verification pass.

| Area | Status |
|---|---|
| Authentication | Implemented |
| Wallet management | Implemented |
| Beneficiary management | Implemented |
| Split rules | Implemented |
| Funding records | Implemented |
| Payout transfer records | Implemented |
| KYC integration | Implemented with outstanding provider limitations |
| Webhooks | Implemented with signature validation |
| Dashboard | Implemented |
| Transaction history | Implemented |
| Receipts and statements | Implemented |
| Notifications | Implemented |
| Audit logging | Implemented |
| Scheduled processing | Implemented; deployment configuration must be verified |
| Ledger reconciliation | Implemented |
| PostgreSQL integration tests | Implemented |
| OpenAPI export | Generated |
| Postman collection | Generated |
| Production provider approval | Outstanding |

### Outstanding production considerations

1. Obtain and verify Monnify disbursement approval.
2. Resolve Dojah Preview callback-correlation and AML-status limitations.
3. Complete end-to-end provider testing.
4. Verify the production deployment and environment configuration.
5. Verify the GitHub Actions scheduler against the deployed API.
6. Perform a production-readiness review before processing real financial transactions.

---

## 17. License

Add the appropriate license information before distributing the project publicly or commercially.
