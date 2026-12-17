# PharmAgent advanced V5 operations

## 1. Initial audit

The existing local branch was `v5-system-enhancements` at `67ebf37`. V4 remains in Git history. The Phase 0 SQLite backup passed integrity verification and is stored at `data/backups/before_advanced_v5_20261211_140127_668140.db`. The application reads its production data from `data/pharmagent.db`. All database work for this delivery used temporary databases or a read-only source snapshot.

| Area | Initial status | Finding |
| --- | --- | --- |
| Staff roles and approvals | WORKING | Existing invitation redemption, pharmacist approvals and staff sessions had regression coverage. |
| Manual and conversational carts | WORKING | Both shared deterministic catalogue and inventory checks. Chat and voice had working selection buttons. |
| General recovery supervision | NOT_IMPLEMENTED | No agent, worker, shared recovery queue or admin recovery endpoints existed. |
| Native payment, fulfillment, invoice and notification recovery | PARTIALLY_WORKING | Domain-specific retry or reconciliation logic existed. There was no consolidated review queue. |
| Demo restocking | WORKING | The existing isolated demo replenished 76 units. The current catalogue had no verified demand eligible to forecast. |
| Agent activity and worker visibility | REQUIRES_IMPROVEMENT | Activity data existed, but correlated traces and per-worker heartbeats were missing. |
| Conversation reset | REQUIRES_IMPROVEMENT | The prior button cleared the screen and could reload old pending state. |
| Batch expiry and alerts | NOT_IMPLEMENTED | Inventory used aggregate quantities without batch data. |
| Prescription OCR | NOT_IMPLEMENTED | Pharmacists already reviewed original uploads. |
| Legacy order smoke | BROKEN | It omits the required checkout snapshot argument. |
| Regulatory research smoke | REQUIRES_IMPROVEMENT | It depends on models and datasets unavailable in the disconnected runner. |
| Applying production changes that destroy or rewrite data | REQUIRES_USER_APPROVAL | No such migration or restore was performed. |

## 2. Recovery root cause

The repository had a customer-initiated payment recovery service and task-specific recovery inside several workers. The FastAPI startup registered seven workers, with no autonomous recovery agent or shared recovery job table. A lookup of the original SQLite schema and startup wiring reproduced the absence of dispatch. The supervisor caught Ollama failures and returned a useful message, but it did not record an outage or trigger an independent bounded probe.

The new worker starts and stops with FastAPI. The queue uses a SQLite write transaction to claim a dated job, a lease token to reject late results, and a unique active-operation key to coalesce outages. A successful probe verifies the configured model appears in the local Ollama model list. Transient errors schedule jittered exponential backoff, with three attempts by default. Leases expire after interruption. Missing models and authorization errors enter manual review. After correcting an exhausted outage, an administrator can close the alert and a new request can test the service. Manual shopping and deterministic catalogue requests remain available during an Ollama outage.

## 3. Restocking root cause

The current startup settings are `INVENTORY_MODE=DEMO`, `INVENTORY_WORKER_ENABLED=false` and `AUTO_RESTOCK_ENABLED=false`. In a separate copy of the Phase 0 database, an inventory intelligence cycle found 101 products with insufficient verified completed-order demand and produced zero proposals. This identifies two independent reasons for inactivity. The unchanged high-confidence demo on a disposable database verified 60 days of synthetic demand and stock movement from 5 to 81.

The admin diagnostics distinguish missing demand, stale forecasts, batch-managed stock, changed stock, low confidence, source restrictions, approval requirements, high stock, cooldown and daily limits. The runtime pause is checked inside the stock write transaction. Enabling it requires the demo environment flags. Batch-managed products use batch receipts instead of automatic aggregate replenishment.

## 4. Reused features

The delivery retains V5 staff authentication, the original customer profile and cookie architecture, the LangGraph checkpointer, the product matcher, existing checkout snapshots, payment verification and customer payment resume, pharmacist authorization, transaction-protected fulfillment, restock proposals, native worker queues, audit records and the ReportLab invoice dependency.

## 5. Implemented features

- Persistent Ollama recovery, manual-review entries for native failures, administrative recovery history and actions, and outage handling before LLM calls.
- Restocking diagnostics and administrative pause/resume within the configured simulation boundary.
- Per-channel conversation reset, configurable confirmation and cookie lifetimes, additional conversational filters, and representative mixed Hindi and Marathi command normalization.
- Agent execution correlation and process-local worker heartbeats with the last completed cycle and sanitized error type.
- Verified manual and scheduled backups, retention only for managed snapshots, and backup history.
- Batch receipt, migration of known existing stock by complete manifest, stock isolation, movement history, and transactional FEFO. The product-level quantity represents physical on-hand stock. Checkout uses saleable stock.
- Customer inbox with read state, and deduplicated, owned in-app stock alerts.
- Optional pharmacist-only image OCR, a weighted forecast option and holdout utility, filtered admin analytics, and a standalone offline checkout demonstration.

## 6. Repaired behavior

Medicine clarification and selection are still tied to the current pending product slate. Requests can filter that slate to available products, sort priced matches, show a specified strength and form, or choose a numbered product and quantity. Recovery no longer relies solely on another customer initiating a model call. Restocking inactivity now produces reasons, and stale forecasts cannot drive an automatic stock write. Clearing chat or voice history now also removes its pending workflow state.

## 7. Deferred or partial work

- The generic recovery scheduler retries Ollama availability. Invoice, reminder, notification, fulfillment and refund workers still own their existing retry behavior. This delivery collects eligible failures for review. It does not run a generic automatic invoice, SMTP, or fulfillment replay engine. Uncertain payment states continue through the authorized customer resume and reconciliation paths and require review where appropriate.
- There is no general multistep LLM planner, unrestricted agent tool access, semantic therapeutic substitutions, or transliteration model. The deterministic multilingual grammar covers tested phrases. Live speech recognition accuracy remains unmeasured.
- Pending confirmations expire and channel history can be reset. Long-term checkpoint retention and customer-configurable language preference remain pending.
- The inbox and product availability alerts are in-app. A complete category preference matrix, arbitrary customer-selected refill dates, and combined email alert preferences remain pending.
- Batch expiration is assessed on use, with date-granularity alerts in the batch register. There is no supplier management or inventory-wide expiry alert subscription. Older unbatched stock retains its existing behavior until a verified manifest exists.
- OCR handles PNG and JPEG. PDF OCR, a persisted corrected field record, and accuracy evaluation on representative documents remain pending. The configured OCR executable was unavailable on the test host.
- The offline demo uses a separate temporary ledger and simulated identifiers. A full offline web checkout provider, offline copies of CDN assets, and a complete browser-based demonstration remain pending.
- The weighted forecast can be evaluated against a holdout of observed daily values. No eligible real-store demand was available for a prediction-accuracy comparison. Demand completeness, stockout-adjusted demand, and additional inventory velocity and surplus indicators remain pending.
- Hardened authorization and cross-origin checks are in place. General rate limiting, a full production deployment security review, and a multi-process worker health store remain pending.

## 8. Files created

- Recovery, monitoring and maintenance – `app/agents/autonomous_recovery_agent.py`, `app/services/recovery_service.py`, `app/workers/recovery_worker.py`, `app/services/agent_trace_service.py`, `app/services/worker_health_service.py`, `app/services/managed_backup_service.py`.
- Inventory and interaction – `app/services/inventory_batch_service.py`, `app/services/stock_alert_service.py`, `app/services/prescription_ocr_service.py`.
- Frontend – `app/static/js/admin-recovery.js`, `app/static/js/admin-batches.js`, `app/static/js/notification-inbox.js`.
- Verification – `app/tests/test_advanced_recovery.py`, `app/tests/test_restocking_diagnostics.py`, `app/tests/test_managed_operations.py`, `app/tests/test_advanced_interaction.py`, `scripts/demo_offline_checkout.py`, this report.

## 9. Files modified

The updates touch configuration and dependency manifests, the FastAPI router and SQLite initializer, existing chat, supervisor, cart, inventory, restocking, safety and worker code, service-level stock and payment-adjacent fulfillment checks, existing user and staff templates, tests, and the README. Run `git diff --name-status 67ebf37..HEAD` on the delivered branch for the exact versioned manifest.

## 10. Database changes

Startup adds `recovery_jobs`, `recovery_events`, `restocking_control`, `agent_trace_spans`, `database_backup_history`, `database_backup_schedule`, `inventory_batches`, `inventory_batch_movements`, `notification_reads` and `customer_stock_alerts`. A trigger rejects direct aggregate quantity and source changes that disagree with a managed product’s batch rows. Existing products remain unbatched until an administrator enrolls them. The demo payment ledger exists only in the standalone script's disposable database. The snapshot was read-only and this delivery did not run the startup changes against the primary database.

## 11. API additions

| Method and path | Purpose |
| --- | --- |
| `GET /admin/api/recovery`, `GET /admin/api/recovery/{job_id}/history` | Review job state and events |
| `POST /admin/api/recovery/{job_id}/{action}` | Retry eligible attempts, cancel or acknowledge |
| `GET /admin/api/restocking-diagnostics`, `PUT /admin/api/restocking-control` | Explain eligibility and control demo automation |
| `GET /admin/api/worker-health`, `GET /admin/api/agent-traces` | Inspect current-process health and actual execution spans |
| `GET /admin/api/backups`, `POST /admin/api/backups` | Verify, create and list managed backup snapshots |
| `GET /admin/api/inventory/{product_id}/batches`, `POST /admin/api/inventory/{product_id}/batches` | Review batch stock and record a batch manifest |
| `GET /admin/api/batches/{batch_id}/movements`, `POST /admin/api/batches/{batch_id}/quarantine` | View movement history and isolate stock |
| `GET /admin/api/operations-analytics` | Actual filtered counts and separately labelled Razorpay Test Mode totals |
| `POST /api/chat/reset?channel=chat\|voice` | Reset one customer conversation thread |
| `GET /user/api/notifications`, `POST /user/api/notifications/read` | Own inbox and mark-read operations |
| `GET /user/api/stock-alerts`, `POST /user/api/stock-alerts/{product_id}`, `PATCH /user/api/stock-alerts/{alert_id}/{action}` | Subscribe, review, read or cancel stock alerts |
| `POST /pharmacist/prescriptions/{submission_id}/ocr` | Request a temporary local recognition draft |

## 12. Frontend changes

The admin dashboard has a **Recovery and restocking** section with recovery, analytics, inventory and backup tools. The customer dashboard shows notifications and stock alerts. Both shopping assistants support reset and share stock alert buttons. The pharmacist review dialog shows an editable OCR draft alongside the existing original document and review controls.

## 13. Number of agent modules

There are 19 Python agent modules excluding `__init__.py`. This is a source count, independent of whether an agent ran in a particular request.

## 14. Number of workers

There are eight worker modules. Startup still honors demo mode and existing enablement settings. The health API derives names from the actual worker modules and reports the current application process.

## 15. Security and data integrity

Administrative and pharmacist APIs use server-side role and staff approval enforcement. Unsafe browser requests with a different origin are rejected. Local OCR uses bounded image dimensions, one running extraction per application process, a fixed configured executable and a timeout. It writes no altered original document and makes no approval decision. Backups are never publicly served through static assets. Traces omit customer request content and LLM reasoning. The isolated checkout simulator cannot call Razorpay. The normal payment flow retains signature verification and explicit confirmation. Prescription requirements and the previously approved synthetic assignment stayed in place.

## 16. New automated tests

Nineteen new unittest methods cover bounded recovery, restart and lease handling, admin access, restocking diagnostics and control, batch FEFO and quarantine, conversation reset, backup schedule and retention, trace correlation, inbox ownership and stock alerts, multilingual commands, forecast holdout behavior, analytics filters, OCR uncertainty, and the separate offline ledger. The catalogue test additionally covers availability filtering and an ordinal quantity request.

## 17. Regression results

The application runner uses fresh temporary copies, dummy credentials and blocked external connections. The final application suite passed 61 modules with zero failures in 39.09 seconds. The focused V5 and confirmation-expiry runs also passed. The standalone smoke run took 53.17 seconds and recorded 65 passes (61 application modules and four smoke scripts), two failures, and eight skips. Root `test_order.py` calls an older signature, and `scripts/test_prescription_agent.py` requires an embedding model unavailable in the offline cache. The runner listed the interactive, workbook-dependent and externally connected skips. The JavaScript catalogue regression passed. Counts refer to modules except where individual methods are explicitly counted.

## 18. Performance observations

A local serial benchmark ran 200 catalogue requests against copies of the same 101-product database. Baseline median and p95 were 16.78 ms and 20.42 ms. The current implementation measured 15.96 ms and 20.83 ms. This single run establishes approximate latency on the test machine. It does not establish a speedup or concurrent throughput.

## 19. Known operational limits

The app still uses SQLite, the existing shared LangGraph execution lock, and process-local worker metrics. The live model, real microphone, actual SMTP delivery, and live Razorpay Test Mode were excluded from the isolated run. The workbook-dependent and interactive legacy scripts remain outside the unattended suite. Tesseract local execution needs the installed binary and language data. The OCR integration follows the local CLI TSV format. [Tesseract command-line reference](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html)

## 20. Manual verification

Use a disposable instance with local models and test configuration. Walk through customer signup, staff onboarding and approval, catalogue and typo search, card and voice selection, purchase quantity, prescription upload and authorized review, delivery choice, explicit payment confirmation, Test Mode payment, fulfillment, invoice, tracking and refill reminders. Then repeat with two recorded batches, one expired, and verify only saleable stock is available. In a separate run stop the disposable instance’s Ollama endpoint, exercise a request that needs the model, inspect the recovery alert, restart the dependency manually, and verify the next scheduled probe. Check worker heartbeats, trace links, analytics and stock alert ownership with two accounts. Use an SMTP test sink if validating email.

## 21. PowerShell commands

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
.\venv\Scripts\python.exe -m scripts.run_isolated_tests --snapshot .\data\backups\before_advanced_v5_20261211_140127_668140.db --legacy-fixtures
node --test app/tests/test_catalogue_replies.cjs
.\venv\Scripts\python.exe -m scripts.demo_autonomous_restocking
.\venv\Scripts\python.exe -m scripts.demo_offline_checkout --confirm-simulated-payment
```

Run against a disposable checkout and a verified copy of the database for integration exercises. Existing V4 schema setup is described in the README. Configure both inventory automation switches explicitly to exercise the autonomous inventory worker. Managed backup scheduling is disabled when `BACKUP_INTERVAL_HOURS=0`.

## 22. Backup and rollback

The verified Phase 0 backup is `data/backups/before_advanced_v5_20261211_140127_668140.db`. Managed snapshots are written through SQLite's backup API, integrity checked, and listed in the admin panel. Retention prunes only managed register entries under the configured directory. Protect that directory with operating-system permissions and keep it outside public assets. Rollback should begin by verifying a copy of the intended snapshot. Restoring over the active database requires administrator approval, a stopped application and its workers, a current protection snapshot, and a SQLite backup-API restore during maintenance. A whole-database restore also rewinds unrelated changes since the snapshot. There is no restore API.
