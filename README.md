<p align="center">
  <img src="docs/banner.png" alt="PharmAgent Banner" width="100%">
</p>


<div align="center">

# PharmAgent
### Agentic AI Pharma System

**Shop manually. Order conversationally. Automate responsibly.**

![Release](https://img.shields.io/badge/release-v4.0.0--demo-0891b2)
![Python](https://img.shields.io/badge/Python-3.14.7-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-orchestration-176B87)
![Ollama](https://img.shields.io/badge/Ollama-Llama%203.2-222222)
![SQLite](https://img.shields.io/badge/SQLite-database-003B57?logo=sqlite)
![Regression](https://img.shields.io/badge/regression%20modules-54%2F54%20reported-15803d)
![Scope](https://img.shields.io/badge/scope-academic%20demo-orange)

[Features](#key-features) · [Architecture](#system-architecture) · [Installation](#installation) · [Demo](#demonstration-workflow) · [Testing](#regression-testing) · [Limitations](#known-limitations)

</div>

> **Academic demonstration only.** Simulated inventory and fulfillment; Razorpay test mode. Not a licensed pharmacy or clinical decision system.

## Project at a glance

| 18 agent modules | 7 background workers | 54/54 regression modules | 3 shopping modes |
| :---: | :---: | :---: | :---: |
| Specialized responsibilities | Controlled automation | Reported V4 run | Manual, chat, voice |

## Design principle

The language model interprets customer intent; deterministic services enforce ownership, inventory, prescription and payment rules. Explicit customer confirmation gates payment. Agents are specialized software modules, not 18 independent LLMs.

```mermaid
flowchart LR
    A[Manual shopping] --> D[Shared cart]
    B[Chat] --> C[Supervisor and LangGraph]
    V[Voice] --> C
    C --> D
    D --> E[Validation and confirmation]
    E --> F[Test payment]
    F --> G[Verified fulfillment]
    G --> H[Tracking and invoices]
```

An academic final-year B.Tech Artificial Intelligence and Data Science project demonstrating an agent-powered pharmacy management and ordering system.

**Release:** V4.0.0 demo | Source commit: `c052299b571d265181b4ea176c29b281635c59d2`

## Overview

PharmAgent combines a conventional full-stack pharmacy application with an agentic AI assistant.

Customers can browse medicines and place orders manually or interact with an AI assistant using natural language.

The system integrates medicine identification, inventory verification, conversational cart management, prescription validation, secure payment confirmation, simulated order fulfillment, tracking and invoice generation.

## Key Features

### Customer Application

- Customer registration and authentication
- Medicine catalogue and search
- Shopping cart management
- Manual checkout
- Prescription submission
- Razorpay test-mode payments
- Order history and tracking
- Invoice generation
- Customer profile management and saved delivery addresses (add, edit, delete, default)
- One-time delivery addresses and order-specific address snapshots
- Light/dark interface

### Agentic AI Assistant

- Natural language medicine ordering
- Intent classification
- Medicine and quantity extraction
- Medicine strength and dosage-form clarification
- Inventory availability verification
- Conversational cart management
- Session-scoped conversation state with separate chat and voice channels sharing the customer cart
- Checkout validation
- Delivery selection and explicit address/total confirmation before secure payment
- Post-payment conversation resumption
- Order tracking
- Voice assistant integration

### Administration

- Administrative dashboard
- Inventory management
- Order management
- Financial reporting
- Prescription review workflow
- Pharmacist dashboard
- Automated order status progression
- Invoice and notification processing
- Inventory forecasting, restocking proposals and optional autonomous demo replenishment
- Personalized refill predictions, reorder assistance and opt-in reminders

## Agent Architecture

| Agent | Responsibility |
|---|---|
| Supervisor Agent | Coordinates conversational workflows |
| Chat Agent | Processes customer requests and conversation state |
| Inventory Agent | Checks medicine availability |
| Cart Agent | Manages conversational cart operations |
| Prescription Agent | Supports prescription verification workflows |
| Safety Agent | Supports safety checks |
| Order Tracking Agent | Retrieves customer order information |
| Order Management Agent | Coordinates simulated order progression |
| Invoice Agent | Supports invoice generation |
| Notification Agent | Handles notification workflows |
| Intelligence Agent | Routes customer intelligence requests |
| Refill / Reorder / Reminder Agents | Predict refill needs and support customer-authorized reorders and reminders |
| Inventory Forecasting / Intelligence Agents | Analyze demand and stock |
| Restocking / Autonomous Restocking Agents | Propose and optionally apply guarded simulated replenishment |

## System Architecture

```mermaid
flowchart TD
    A[Customer] --> B[Web Application]
    B --> C[Manual Shopping]
    B --> D[Chat or Voice Assistant]

    D --> E[Supervisor Agent]
    E --> F[Chat Agent]
    F --> G[Medicine Identification]
    G --> H[Inventory Verification]
    H --> I[Cart Agent]

    C --> I

    I --> J[Checkout Validation]
    J --> K[Prescription Verification]
    K --> U[Delivery Address Selection]
    U --> L[Customer Address and Total Confirmation]
    L --> M[Razorpay Test Payment]

    M --> N[Order Fulfillment]
    N --> O[Order Management Agent]
    O --> P[Order Tracking]
    O --> Q[Invoice Generation]
    O --> R[Notification Processing]

    S[(SQLite Database)]
    I --> S
    J --> S
    N --> S
```

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript, Jinja2 |
| Database | SQLite |
| AI Orchestration | LangGraph, LangChain |
| Local Language Model | Ollama, Llama 3.2 |
| Embeddings | Sentence Transformers |
| Vector Database | ChromaDB |
| Speech Recognition | Faster Whisper, PyAV |
| Payment Gateway | Razorpay Test Mode |
| Authentication | Session-based authentication, Argon2 |
| PDF Invoices | ReportLab |
| Notifications | SMTP and background workers |

## Project Structure

```text
PharmAgent/
├── app/
│   ├── agents/
│   ├── database/
│   ├── migrations/
│   ├── schemas/
│   ├── services/
│   ├── static/
│   ├── templates/
│   ├── tests/
│   ├── workers/
│   ├── config.py
│   └── main.py
├── data/
│   └── demo/
│       └── medicines.csv
├── scripts/
│   └── setup_demo.py
├── .env.example
├── .gitignore
├── requirements.txt
├── requirements-lock.txt
└── README.md
```

## Installation

### 1. Prerequisites

- Python
- Git
- Ollama
- Internet access for initial dependency and model downloads
- Razorpay test-mode account credentials

The development environment used Python 3.14.7 on Windows.

### 2. Create a virtual environment

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

The lock file records the development environment. Compatibility with other operating systems and Python versions has not been established.

### 4. Prepare Ollama

```powershell
ollama pull llama3.2
```

Ensure Ollama is running before using the AI assistant.

### 5. Configure environment variables

```powershell
Copy-Item .env.example .env
```

Configure the following values in `.env`:

```dotenv
SESSION_SECRET=
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=

INVENTORY_MODE=DEMO
ORDER_MANAGEMENT_MODE=AUTOMATIC_DEMO
ORDER_STAGE_INTERVAL=30

NOTIFICATION_ENABLED=false
NOTIFICATION_MODE=TEST
```

Generate a unique session secret of at least 32 characters.

Use only valid Razorpay test-mode credentials.

Never commit or share the populated `.env` file.

### 6. Initialize the demonstration database

```powershell
python -m scripts.setup_demo
```

The setup script:

- Initializes the base database.
- Executes the configured database migrations.
- Creates and verifies the required application tables.
- Imports 100 synthetic catalogue products.
- Creates one fictional checkout-enabled test product.
- Checks database integrity and foreign-key consistency.
- Prevents accidental overwriting of existing databases.

The setup script is intended for fresh installations only.

### 7. Create an administrator

```powershell
python -m app.create_admin
```

Follow the interactive instructions.

### 8. Start the application

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the application at:

```text
http://127.0.0.1:8000
```

FastAPI documentation:

```text
http://127.0.0.1:8000/docs
```

## Demonstration Workflow

Register a customer account and open the AI assistant.

Example request:

```text
Add 2 DEMO Testamine 100 mg Tablet
```

Follow the assistant's clarification and confirmation prompts.

The assistant can identify the fictional product, check inventory, add it to the cart, validate checkout and request payment confirmation.

For conversational checkout, reply to the prompts to finish shopping, confirm checkout, select a saved or new address, and confirm the displayed address and total. Complete payment using the secure Razorpay test checkout interface.

Manual alternative: browse the catalogue, choose quantities, review the cart, select delivery details and proceed to test payment. Prescription requirements apply to both paths.

Voice alternative: open the voice assistant, grant microphone permission and speak the same requests. Review the recognized text and confirmation prompts before authorizing changes. Chat and voice share the cart but maintain separate pending confirmations.

Saved addresses are managed in Profile; conversational new addresses are one-time choices. Existing orders retain their recorded delivery address.

After successful payment, the demonstration system supports simulated order progression, order tracking and invoice generation.

Testamine is a fictional product created exclusively for software testing. It is not a real medicine.

## Automated Order Workflow

```text
Payment Verification
        |
        v
Fulfillment Validation
        |
        v
Processing
        |
        v
Packed
        |
        v
Dispatched
        |
        v
Delivered
        |
        v
Completed
```

Automatic progression is restricted to the demonstration environment and simulated inventory.

## Background Workers

- Fulfillment worker
- Order management worker
- Invoice worker
- Notification worker
- Refund worker
- Reminder worker (optional)
- Inventory worker (optional)

To enable simulated autonomous restocking, set `INVENTORY_WORKER_ENABLED=true` and `AUTO_RESTOCK_ENABLED=true` with `INVENTORY_MODE=DEMO`. The inventory worker interval must be at least 60 seconds. Keep these flags disabled for ordinary testing unless demonstrating replenishment.

## Safety and Security

The application includes safeguards for:

- Unknown and ambiguous medicine identification
- Incorrect medicine strength and dosage form
- Unverified prescription policies
- Customer ownership of carts and orders
- Explicit payment authorization
- Confirmation expiration
- Changed-cart detection
- Customer-owned delivery choices and saved-address revalidation
- Separate chat and voice confirmation state
- Duplicate cart operations
- Duplicate captured payments
- Payment reconciliation
- Prescription quantity usage
- Database overwrite prevention

These safeguards are demonstration implementations and do not constitute clinical, regulatory or production security certification.

## Regression Testing

The final V4 regression run executed 54 standalone test modules, each in a separate temporary project workspace with a SQLite backup. Do not execute database-mutating tests against the original customer database. Stop application workers, use test credentials and disable outgoing notifications before running tests. Database isolation alone does not isolate external APIs or absolute paths in configuration.

| Verification | Reported result |
|---|---|
| Regression modules completed successfully | 54/54 |
| Failed modules / runner errors | 0 / 0 |
| Original database file fingerprint unchanged | Yes |
| Execution time | 156.1 seconds |
| Python syntax compilation | Passed |
| Git whitespace check | Passed |
| Manual, chat and voice browser workflows | User-confirmed |
| Order-address persistence browser check | User-confirmed |

These are results reported by the developer during V4 validation, not a new test run performed while preparing this document. Some modules are smoke checks rather than assertion-based tests; module success does not establish exhaustive coverage. Some require existing fixtures. Fresh-install compatibility must be checked separately.

## Privacy and Repository Safety

The repository excludes private runtime data, including:

- Environment credentials
- Customer databases
- Conversation databases
- Uploaded prescriptions
- Generated invoices
- Database backups
- Local model files
- Regulatory vector databases
- Virtual environments

Only synthetic demonstration catalogue data is included.

## Known Limitations

- The catalogue contains synthetic demonstration data.
- Inventory quantities and delivery progression are simulated.
- Real payment processing is not supported.
- Payment requires explicit customer authorization.
- Voice workflows were user-confirmed in the development environment; comprehensive multilingual and fresh-install voice testing remains outstanding.
- Speech recognition requires locally provisioned model files.
- Regulatory evidence must be provisioned separately.
- Clean dependency installation in a new virtual environment remains unverified.
- Browser checkout in the final fresh installation remains unverified.
- The regression modules do not cover every application feature.
- Address entry checks do not establish postal deliverability.
- Local HTTP session settings and legacy endpoints require a production security review.
- The application is not intended for production pharmacy operations.

## Future Scope

- Comprehensive multilingual voice testing
- Improved regulatory evidence retrieval
- Integration with verified pharmacy inventory systems
- Expanded automated test coverage
- Production-grade deployment and security hardening
- Clinically and legally validated prescription workflows

## Disclaimer

PharmAgent is an academic software engineering and agentic AI demonstration.

It is not a licensed pharmacy, medical diagnostic system or substitute for a qualified healthcare professional.

All demonstration inventory, prices, payments and fulfillment operations must be treated as simulated.

## V5 staff and catalogue workflows

### Staff access

- Customer sign-in and registration remain available at `/user/login` and `/register`.
- The initial administrator uses the existing local bootstrap, `python -m app.create_admin`, after database initialization. An administrator can then create email-bound invitations from **Staff registration** on the admin dashboard. Invitations expire in 24 hours and can be redeemed once at `/admin/register`. Administrators sign in at `/admin/login` with their email or registered username.
- Pharmacists apply at `/pharmacist/register` with contact information, licence number and qualification. An administrator reviews those details in the dashboard. Approved applicants can sign in at `/pharmacist/login`. Rejecting an application blocks staff access. Deactivating an approved account also revokes its staff sessions.
- Staff sessions expire after eight hours and can be revoked at any time by signing out. Set `SESSION_HTTPS_ONLY=true` for HTTPS deployments. Existing staff accounts retain their authorized roles. The former direct pharmacist promotion script points operators to the registration queue.

| Method and path | Use |
| --- | --- |
| `GET /{admin,pharmacist}/login`, `GET /{admin,pharmacist}/register` | Staff portal pages |
| `POST /{admin,pharmacist}/auth/login` | Staff sign-in with `identifier` and `password` |
| `POST /{admin,pharmacist}/auth/register` | Submit the role-specific registration form |
| `POST /admin/api/invitations?email=...` | Issue an administrator invitation |
| `GET /admin/api/pharmacist-registrations` | List applications and current registration states |
| `PATCH /admin/api/pharmacist-registrations/{customer_id}` | Approve, reject, or deactivate using a JSON `status` |
| `POST /auth/logout` | End the current session |
| `POST /api/chat` | Returns catalogue candidates and bounded selection commands when clarification is required |

`PUT /inventory/{product_id}`, `GET /customers` and `GET /customers/{patient_id}/history` require administrator access. Database startup creates `staff_registrations`, `admin_invitations` and `staff_sessions`. The registration rows reference existing customer identities. Invitation and staff session tokens are stored as hashes.

### Catalogue selection

Text and voice use the same inventory matcher. It tries exact product names, normalized names, catalogue aliases, generic and brand names, and partial names before testing spelling similarity with Python's `difflib.SequenceMatcher`. `MEDICINE_FUZZY_MIN_SCORE` defaults to 75 and `MEDICINE_FUZZY_HIGH_SCORE` defaults to 90. Both thresholds are integers from 75 to 100, with the high threshold at least as high as the minimum. Fuzzy candidates require a customer selection even at high scores.

In a request such as “I need some paracetamol,” the assistant presents available catalogue descriptions when there is a choice and asks for quantity after selection. A request such as “I need 2 paracetamol and 1 cetirizine” holds quantities while the customer resolves ambiguous products, then asks them to confirm the batch. The assistant can resolve numbered options, exact product names, strengths, and unique price or form choices. Selection cards use the same pending conversation state and expire after five minutes. Product identity and stock are checked again before cart mutation. Text can add an unambiguous product directly if the request specifies its quantity, strength, and form. Voice retains a confirmation prompt before a direct cart mutation.

### Academic prescription-status exercise

Use a disposable copy of the database. The assignment script defaults to a dry run and selects only unknown policies on products with the combination of a demo catalogue marker, simulated inventory, and an explicit demo-policy source. It preserves existing `TRUE` and `FALSE` values. Unclassified products without confirmed demo provenance remain subject to policy review. A simulation stays labelled as academic-only in demo mode and evaluates as unknown in production checkout.

```powershell
Copy-Item -LiteralPath .\data\backups\before_v5_20261211_132908_259548.db -Destination .\data\pharmagent-v5-demo.db
.\venv\Scripts\python.exe -m scripts.assign_demo_prescriptions .\data\pharmagent-v5-demo.db --ratio 0.50 --seed 5 --dry-run
.\venv\Scripts\python.exe -m scripts.assign_demo_prescriptions .\data\pharmagent-v5-demo.db --ratio 0.50 --seed 5 --apply
```

Use any separately prepared SQLite snapshot in place of the example backup filename. The apply command produces a verified backup under the database directory's `backups` folder. It sets the synthetic source, clears the verification timestamp and records the previous status, source, seed, ratio, and new status in `demo_prescription_assignment_audit` in the same transaction. Use the backup output path to open a pre-migration copy for rollback verification. To restore a database in place, stop every application and worker using it, preserve a backup of its current state, and use SQLite's backup API to restore the verified snapshot to the stopped database. A whole-database restore also restores the other tables to the snapshot time.

### Start and test with PowerShell

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
.\venv\Scripts\python.exe -m scripts.run_isolated_tests --v5
.\venv\Scripts\python.exe -m scripts.run_isolated_tests --snapshot .\data\backups\before_v5_20261211_132908_259548.db --legacy-fixtures
```

The test runner uses disposable application and database copies, blocks outbound socket connections, and supplies dummy payment credentials. The `--legacy-fixtures` option adds synthetic rows required by older scripts. `--smokes` includes standalone legacy scripts and prints the reasons for skipping interactive or externally connected examples. See the [V5 development report](docs/v5-development-report.md) for test results and the manual verification checklist.

## Advanced V5 operations

The **Recovery and restocking** section of the administrator dashboard shows recovery jobs, restocking diagnostics, worker health, execution traces, database backup history, batch inventory, and filtered operational metrics. The customer dashboard has an in-app notification inbox and stock alerts. Chat and voice can reset their own saved conversation without changing the customer's cart or orders.

Real inventory stays subject to normal purchase and prescription controls. For batch-managed inventory, enter a complete, verified opening manifest for stock already on hand. Future receipts record their actual batch and expiry, with early-expiry batches allocated first. An expired or quarantined batch is excluded from saleable availability. Existing unbatched inventory remains compatible. Use the batch register for receiving or quarantining batch-managed stock.

The recovery worker uses bounded, audited retries for Ollama connectivity. Native invoice, notification, refund, fulfillment and payment workflows retain their domain-specific integrity checks. Review-only incidents appear in the recovery dashboard. The worker never creates a replacement charge or approves a prescription.

Optional local OCR supports PNG and JPEG images for approved pharmacists. Install Tesseract and its English language data, then set `PRESCRIPTION_OCR_BINARY` to the absolute executable path and restart the server. OCR output is an editable, temporary draft and remains unverified. [Tesseract installation guidance](https://tesseract-ocr.github.io/tessdoc/Installation)

```powershell
.\venv\Scripts\python.exe -m scripts.demo_autonomous_restocking
.\venv\Scripts\python.exe -m scripts.demo_offline_checkout
.\venv\Scripts\python.exe -m scripts.demo_offline_checkout --confirm-simulated-payment
```

The offline checkout is a standalone simulation in a temporary database. It does not use the normal Razorpay payment tables. The [advanced V5 development report](docs/v5-advanced-operations.md) documents architecture, APIs, migrations, results, and the remaining verification work.

## Recognition upgrades

Typed and spoken orders share the inventory catalogue resolver. The resolver keeps Unicode letters and marks, checks known aliases and active ingredients, and constrains candidates by the strength and form supplied. Fuzzy results still require product confirmation. Voice and pharmacist OCR provide separate read-only suggestions alongside the original text.

Install optional accelerators with `python -m pip install -r scripts/requirements-recognition.txt`. RapidFuzz supplies the similarity scorer when installed. The built-in string comparison remains available without it. OpenCV supports selective upscaling and local contrast correction. OCR also applies embedded camera orientation when available. Clear images can go straight to Tesseract. Tesseract continues to require a locally installed executable and English language data. Word bounding boxes refer to the image sent to Tesseract, which may differ in scale or orientation from the upload. [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) · [OpenCV image processing](https://docs.opencv.org/4.4.0/d7/d4d/tutorial_py_thresholding.html)

For a 4 GB CPU-only machine, start with the default multilingual Whisper `base` model. It loads locally using CPU INT8 with two compute threads and keeps a single model in memory. The `small` option also requires locally cached weights and should be evaluated separately. Set `WHISPER_PROMPT_EN`, `WHISPER_PROMPT_HI`, or `WHISPER_PROMPT_MR` to supply short vocabulary for that language. Voice retains the original transcript and returns segment times and model scores. Those scores are diagnostics, not calibrated probabilities of correct medicine identity.

```bash
python -m scripts.run_isolated_tests --match recognition_upgrade
python -m scripts.benchmark_recognition /private/path/manifest.jsonl
WHISPER_MODEL=small python -m scripts.benchmark_recognition /private/path/manifest.jsonl
PRESCRIPTION_OCR_PREPROCESS=false python -m scripts.benchmark_recognition /private/path/manifest.jsonl
```

Use the same private JSONL manifest across runs. Each row supplies `mode` (`voice` or `ocr`), `file` relative to the manifest, reference `text`, `language` for voice, `media_type` for OCR, and optional expected catalogue `product_id`. The benchmark reports aggregate WER, CER, top-1 and top-3 catalogue accuracy for labelled samples, wrong-first-suggestion and clarification rates, and wall and CPU times. Use `/usr/bin/time -v` on Arch Linux for peak process RSS. Use synthetic or consented fixtures outside Git.

Representative recordings and labelled prescription images are needed to measure real accuracy. Handwriting, general transliteration, document deskew and shadow removal, and separate strength and form benchmark metrics remain pending.
