# PharmAgent V5 development report

## 1. Existing functionality discovered

The FastAPI application already has 18 agent modules and seven worker modules. SQLite stores customer and staff roles, the catalogue and aliases, inventory provenance, prescription policies, review submissions, carts, orders, payments, delivery addresses, audit events and invoices. The Jinja2 templates support customer, admin and pharmacist dashboards. LangGraph checkpoints are keyed by customer and conversation, with distinct chat and voice channels. Existing services already implement atomic cart writes, approved prescription quantity and expiry, Razorpay Test Mode verification, reconciliation, fulfillment, invoice jobs, notification queues and tracking.

V4 is recorded at commit `c052299`. Development started from `c38b922` on the local `v5-system-enhancements` branch. The original `main` branch and remote refs were left in place. The inspected repository had no local tags.

## 2. New functionality

V5 adds staff-specific sign-in and registration, administrator invitations and pharmacist approval, revocable staff sessions, an audited demo policy maintenance command, catalogue matching with spelling tolerance, and clickable product choices shared by chat and voice. It also preserves quantities across multi-product selection, allows relative cart edits, and shows the remaining available products before explicitly confirming a batch that contains an unavailable product.

## 3. Files created

- Runtime and frontend – `app/staff.py`, `app/templates/staff-auth.html`, `app/static/js/staff-auth.js`, `app/static/js/staff-review.js`.
- Maintenance and validation – `scripts/assign_demo_prescriptions.py`, `scripts/run_isolated_tests.py`, `app/tests/test_v5_staff.py`, `app/tests/test_v5_demo_prescriptions.py`, `app/tests/test_v5_shopping.py`.
- Delivery – `docs/v5-development-report.md`.

## 4. Files modified

- Configuration and routing – `.env.example`, `README.md`, `app/main.py`, `app/database/db.py`.
- Agents and schemas – `app/agents/cart_agent.py`, `app/agents/chat_agent.py`, `app/agents/supervisor_agent.py`, `app/schemas/chat.py`, `app/schemas/inventory.py`.
- Services – `app/services/auth_service.py`, `app/services/inventory_service.py`, `app/services/medicine_clarification_service.py`, `app/services/order_extraction_service.py`, `app/services/prescription_service.py`.
- Web – `app/templates/index.html`, `app/templates/admin/login.html`, `app/templates/admin/dashboard.html`, `app/static/js/chat.js`, `app/static/js/admin-dashboard.js`, `app/static/js/pharmacist.js`.
- Legacy operator entry point – `scripts/promote_to_pharmacist.py`.

## 5. Database changes

Startup adds `staff_registrations`, `admin_invitations` and `staff_sessions`. Fresh databases also receive the nullable `medicines.price_inr` column already present in the development catalogue. The separately invoked demo maintenance command creates `demo_prescription_assignment_audit` only when applying a nonempty assignment. It uses SQLite transactions and verifies the pre-write SQLite backup with `PRAGMA integrity_check`.

| Primary catalogue dry run | Records |
| --- | ---: |
| Total | 101 |
| Existing prescription-required | 0 |
| Existing non-prescription | 1 |
| Explicit `UNKNOWN` before migration | 100 |
| Null or missing policy | 0 |
| Eligible simulated | 100 |
| Planned `TRUE` / `FALSE` at 50% | 50 / 50 |
| Updated `TRUE` / `FALSE` | 0 / 0 |
| Remaining unknown | 100 |

The verified Phase 0 snapshot is at `data/backups/before_v5_20261211_132908_259548.db`. The dry run generated no second backup. The tests verified apply, audit, backup comparison, repeat-run behavior and rollback on disposable databases.

## 6. API changes

Dedicated staff pages and JSON registration/login routes live under `/admin` and `/pharmacist`. `POST /admin/api/invitations` issues an invitation, `GET /admin/api/pharmacist-registrations` lists applications, and `PATCH /admin/api/pharmacist-registrations/{customer_id}` applies a review decision. `POST /auth/logout` revokes a staff session, and authenticated staff lookups revalidate it. The legacy inventory-write and customer-list/history endpoints enforce administrator access. `POST /api/chat` includes structured candidate data and commands scoped to the current conversation selection.

## 7. Frontend changes

The home page links to both staff portals. The admin dashboard has a staff registration section for invitations and pharmacist review. Both staff roles share the branded sign-in and registration template. Text and voice use the same card renderer, showing known stock, strength, form, price, package information and prescription status. Stock and cart updates continue through the existing assistant UI and cart APIs.

## 8. Agent improvements

The chat agent preserves product ID, quantity, candidate list and stage across clarification. In a multi-item request it queues unresolved items and uses the existing atomic batch confirmation. The supervisor enforces expiry, suppresses obsolete card selections, and retains contextual cart edits. The existing inventory agent delegates product resolution to the enhanced catalogue service. The checkout, prescription approval and payment authorization paths retain their existing revalidation, review and confirmation gates.

## 9. Matching implementation

Product matching is deterministic. Exact name and normalized comparisons precede recognized aliases, generic and brand names, partial matches and spelling similarity. Case and separators are normalized while decimal strengths and recognized dosage forms remain constraints. Similarity uses Python's standard-library `SequenceMatcher`. The minimum defaults to 75 and the high-confidence marker defaults to 90. A high-confidence typo still requires selection. Optional semantic retrieval was omitted. No dependency was added.

## 10. New automated tests

Three new modules cover staff registration, invitation replay and email binding, password and role validation, approval, rejection, deactivation, session isolation and logout. The migration module checks the ratio, reproducibility, backup, audit, dry run, idempotency and transaction rollback. Shopping tests use database-backed candidates to check exact and alternative matching, strength and form constraints, fuzzy confirmation, stock details, ordinal and price selection, direct and multi-item cart operations, checkout staging, stale selection and voice-channel isolation.

## 11. Regression tests

The application suite has 54 V4 modules. On a copy of the unmodified snapshot, V4 had 40 passing modules and 14 failing modules. The V5 comparison produced the same 14 legacy failures and three passing V5 modules. The legacy failures depended on original development rows, including catalogue IDs, a pharmacist, a prescription submission, or a pending order. With the runner's synthetic legacy fixtures, the application suite passed all 57 modules.

The optional standalone smoke run recorded 61 passing modules, two failures and eight skips. The 61 include the 57 application modules and four offline smoke scripts. Root `test_order.py` still calls the order service without its required checkout snapshot. `scripts/test_prescription_agent.py` could not load the embedding model from the offline cache. The eight skips cover the legacy multiple-active-cart script, interactive chat and inventory scripts, workbook-dependent data loading, two live Razorpay scripts and two externally backed regulatory scripts. Automated payment coverage used local mocks and dummy credentials.

## 12. Security and safety

Role and approval checks run on backend entry points. Stored passwords use the existing Argon2 hasher. Invitation codes are hashed, email-bound and redeemed in the account creation transaction. Staff cookies reference revocable sessions. Catalogue cards use server-side pending candidates and selection versions. Random policy assignments are labelled academic-only. Production policy evaluation treats simulated classifications as unknown. Unknown policies continue to block checkout until reviewed. Payment confirmation, backend payment verification, and pharmacist authorization remain required where applicable.

## 13. Known limitations

The matcher works on active catalogue rows and ranked candidates. It ranks up to 20 candidates. Product choices appear in pages of five, and “show me other options” advances when further matches are available. It has no semantic retrieval. An unknown medicine policy holds checkout and still requires an operator to verify and update the underlying policy using trusted evidence. The new pharmacist review panel manages staff registrations and the existing prescription document queue handles prescription submissions. The UI and microphone were checked through request-level tests and JavaScript syntax checks. Live browser, Ollama, Whisper, Razorpay, and outbound notification delivery were outside the offline verification.

## 14. Remaining tasks

- Perform the live browser walkthrough with separately configured test services and a disposable database.
- Update the standalone order smoke for the current checkout snapshot contract. Repeat the prescription research smoke in an environment with the required model cached.
- Apply the academic prescription exercise to the primary database only if explicitly approved. The branch remains local.

## 15. Manual system verification

1. In a disposable checkout, initialize a copy of the database, configure the existing app with test credentials, set `INVENTORY_MODE=DEMO` and launch the PowerShell command in the README.
2. On the home page, open both staff portals. Sign in with an existing test administrator. Generate an invitation, try it with a different email, redeem it with the intended email, and try to redeem it again.
3. Register two pharmacist applicants. Verify the pending account cannot sign in or use the prescription API. Approve one and reject the other. Sign in as the approved pharmacist, then deactivate that account in the admin portal and verify its session loses access.
4. Run the prescription-status utility on a separate database copy, review the summary, apply it, and compare the audit rows with the backup. Re-run the command to verify that it proposes zero further changes. Check an unknown non-demo policy still holds checkout.
5. Register a customer in a separate browser session. Try a generic catalogue search, an explicit strength and form, a misspelling, and a multi-product request. Choose by number, by card and by price. Verify that stored quantities survive clarification. Repeat a stale card click and check the cart. Change or remove a selected product conversationally and verify the manual cart.
6. Repeat a typo and a selection using the voice interface. Check the transcript, the same catalogue identity, the cart preview and the confirmation prompt before mutation.
7. Use a disposable test order that requires a prescription. Upload a sample document, confirm checkout is held, and approve the document with a separate authorized pharmacist. Verify the authorized quantity and expiry are respected.
8. Confirm a delivery address, decline the final payment confirmation once, and verify no payment starts. Repeat, accept the explicit confirmation, complete the Razorpay Test Mode flow, and verify one payment and one order. Check tracking, fulfillment history, the invoice and the notification queue with a test delivery sink. Repeat a manual shopping checkout against the same controls.
