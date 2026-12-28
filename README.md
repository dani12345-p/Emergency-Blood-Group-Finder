# LifeLink — Blood Donor Management System (Phase 1)

Multi-user web app matching the Figma design (https://www.figma.com/design/daMn3AYBMTvxaAKpPvrRfV)
and SRS v1.2. Python standard library only + SQLite — no installs needed.

**Sample fictional data only. Not for clinical use.**

## Run
- Windows: double-click `RUN-LifeLink.bat`, open http://127.0.0.1:8000
- Any OS: `python app.py` (set `PORT` to change port)

## Demo accounts (sample data — change/remove before any real use)
| Role | Email | Password |
|---|---|---|
| Admin (one) | admin@lifelink.demo | Admin@123 |
| Hospital | hospital@lifelink.demo | Hospital@123 |
| Blood Bank | bank@lifelink.demo | Bank@123 |
| Donation Camp | camp@lifelink.demo | Camp@123 |
| Donor | donor@lifelink.demo | Donor@123 |

## Implemented (Phase 1 scope)
Registration with Admin approval for organisations; donor self-registration;
consent-limited donor directory (no phone/CNIC shown); blood requests with
ABO/Rh compatibility matching ranked exact-group/city first; atomic
first-committed-claim-wins donor claims with auto-expiry (collision avoidance,
partial unique index + BEGIN IMMEDIATE); blood-bag inventory
Quarantine→Available→Reserved→Crossmatched→Issued with server hard stops
(untested/reactive/expired/incompatible can never be issued); camps with
capacity-safe registration; reports by group; full audit log; PBKDF2 passwords,
sessions, CSRF, login lockout counter, role checks on server.

## Not in Phase 1 (SRS Phase 2/3)
OTP/SMS/WhatsApp gateways, QR donor card/check-in, offline camp sync,
transfers between organisations, recurring thalassaemia schedules, forecasting,
hospital-system integration, MFA. Clinical defaults must be verified with the
provincial authority before any live use.

## Tests
`python run_tests.py` (no pytest needed) or `python -m pytest -q` — 12 tests
including 6-thread concurrent double-claim (exactly one winner), hard stops,
compatibility, eligibility/cooldown, consent directory, injection-as-data.
