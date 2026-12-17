from app.config import SESSION_MAX_AGE_SECONDS
from datetime import date
from app.services.inventory_batch_service import available_stock_expression, is_batch_managed
from app.workers.recovery_worker import recovery_worker_health, start_recovery_worker, stop_recovery_worker
from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Form
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pathlib import Path
import uuid
from app.database.db import get_connection
from app.services.database_service import initialize_database
from contextlib import closing
from fastapi import HTTPException
from app.schemas.cart import CartCreate, CartItemAdd, CartItemUpdate

from app.services.cart_service import (
    create_cart,
    get_customer_carts,
    get_cart,
    add_to_cart,
    update_cart_quantity,
    remove_from_cart
)

from fastapi import Request
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse, HTMLResponse

from app.services.cart_service import (
    get_cart,
    get_customer_carts
)

import sqlite3
from app.services.payment_service import verify_payment_signature
from app.services.payment_service import create_razorpay_order
from app.services.order_service import create_order_from_cart
from app.schemas.customer import CustomerCreate
from app.services.customer_service import (
    create_customer,
    get_customer
)
from app.services.invoice_service import generate_invoice
from fastapi import HTTPException
from app.services.email_service import send_invoice_email
from app.services.email_service import send_registration_email
from dotenv import load_dotenv
import os
from starlette.middleware.sessions import SessionMiddleware
from app.schemas.customer import CustomerLogin
from app.services.auth_service import authenticate_customer, get_customer_role
from app.staff import require_staff, revoke_staff_session, router as staff_router, start_staff_session
from fastapi.responses import RedirectResponse
from app.database.db import get_connection
from app.services.checkout_validation_service import validate_checkout
from app.schemas.customer import CustomerAddressUpdate
from app.services.customer_service import update_customer_address
from app.services.prescription_submission_service import review_prescription, submit_prescription, get_customer_prescriptions
from app.schemas.chat import ChatRequest, ChatResponse
from app.agents.chat_agent import run_chat_agent
from app.services.payment_recovery_service import inspect_payment_recovery, resume_existing_payment
from app.services.payment_init_audit_service import (
    start_payment_audit,
    update_payment_audit
)
from app.services.refund_service import queue_refund
from app.services.checkout_validation_service import validate_payment_eligibility
import traceback
from app.workers.refund_worker import (
    start_refund_worker,
    stop_refund_worker
)

from app.workers.fulfillment_worker import (
    start_fulfillment_worker,
    stop_fulfillment_worker
)
from fastapi.responses import FileResponse

from app.services.pharmacist_service import (
    get_pharmacist_statistics,
    get_pharmacist_prescriptions,
    get_prescription_document
)

from fastapi import Response
from app.services.admin_service import get_admin_dashboard
from typing import Literal

from app.services.admin_inventory_service import (
    get_admin_inventory,
    adjust_inventory,
    get_inventory_adjustments,
    update_purchase_cost
)

from app.services.admin_order_service import (
    get_admin_orders,
    get_admin_order_details,
    update_admin_order_status
)

from app.workers.order_management_worker import (
    start_order_management_worker,
    stop_order_management_worker
)

from app.services.financial_service import (
    get_financial_summary,
    get_expenses,
    add_expense,
    void_expense
)

from app.services.order_tracking_service import (
    get_customer_order_tracking,
    get_customer_tracking_orders
)

from app.workers.invoice_worker import (
    start_invoice_worker,
    stop_invoice_worker
)


from pathlib import Path
from fastapi.responses import FileResponse

from app.services.invoice_service import (
    INVOICE_DIR,
    INVOICE_ELIGIBLE_STATUSES
)

from app.workers.notification_worker import (
    start_notification_worker,
    stop_notification_worker
)

from app.services.notification_service import queue_notification
from app.agents.supervisor_agent import supervisor_agent

from app.schemas.customer import CustomerProfileUpdate

from fastapi import UploadFile, File, Form
from starlette.concurrency import run_in_threadpool

from app.services.speech_service import (
    transcribe_audio,
    MAX_AUDIO_SIZE
)

from app.services.cart_service import clear_cart

from app.services.cart_service import get_checkout_snapshot


from app.agents.refill_agent import refill_agent
from app.agents.reorder_agent import reorder_agent

from app.services.refill_persistence_service import (
    refresh_customer_predictions,
    get_saved_predictions
)

from app.services.refill_reminder_service import (
    get_reminder_preferences,
    update_reminder_preferences,
    get_customer_reminders,
    dismiss_reminder
)

from app.workers.reminder_worker import (
    start_reminder_worker,
    stop_reminder_worker
)

from app.workers.inventory_worker import (
    start_inventory_worker,
    stop_inventory_worker
)


from app.agents.inventory_intelligence_agent import (
    inventory_intelligence_agent
)

from app.services.inventory_intelligence_service import (
    get_inventory_intelligence
)

from app.services.restocking_service import (
    apply_restock_proposal,
    reject_restock_proposal
)

from app.services.agent_activity_service import (
    get_agent_activity,
    get_agent_statistics
)

from fastapi import Response

from app.services.conversation_service import (
    ConversationChannel,
    create_conversation_session,
    get_conversation_id
)


load_dotenv()



app = FastAPI(
    title="PharmAgent API",
    description="Agentic AI Pharmacy Backend",
    version="1.0.0"
)

@app.exception_handler(RequestValidationError)
async def protect_staff_validation_input(request: Request, error: RequestValidationError):
    if request.url.path.startswith(("/admin/", "/pharmacist/")) or request.url.path == "/auth/login":
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
            for item in error.errors()
        ]})
    return await request_validation_exception_handler(request, error)


@app.middleware("http")
async def reject_cross_origin_writes(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        if request.headers.get("sec-fetch-site") == "cross-site" or (
            origin is not None and origin != expected_origin
        ):
            return JSONResponse({"detail": "Cross-origin request denied."}, status_code=403)
    return await call_next(request)


app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ["SESSION_SECRET"],
    same_site="lax",
    max_age=SESSION_MAX_AGE_SECONDS,
    https_only=os.getenv("SESSION_HTTPS_ONLY", "false").lower() == "true"
)



from app.services.delivery_service import addresses, selected_address, select_address

class DeliveryChoice(BaseModel):
    address_id: int | None = None
    address: str | None = Field(default=None, max_length=500)
    label: str = Field(default="Home", pattern="^(Home|Work|Other)$")
    save: bool = False

@app.post("/checkout/{cart_id}/delivery")
def choose_delivery(cart_id: int, data: DeliveryChoice, request: Request):
    customer_id = request.session.get("customer_id")
    if not customer_id:
        raise HTTPException(401, "Authentication required.")
    try:
        return {"address": select_address(cart_id, customer_id, data.address_id, data.address, data.label, data.save)}
    except ValueError as error:
        raise HTTPException(400, str(error))

class PaymentRequest(BaseModel):

    cart_id: int = Field(gt=0)

    customer_id: str | None = None

    checkout_snapshot: dict
    delivery_address: str | None = Field(default=None, max_length=500)

class PrescriptionReviewRequest(BaseModel):

    decision: str = Field(
        pattern="^(APPROVED|REJECTED)$"
    )

    review_notes: str = Field(
        min_length=5,
        max_length=1000
    )

    valid_until: str | None = None

    authorized_quantity: int | None = Field(
        default=None,
        gt=0
    )

class PaymentVerificationRequest(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

templates = Jinja2Templates(directory="app/templates")
PRESCRIPTION_STORAGE = Path("data/prescriptions")
PRESCRIPTION_STORAGE.mkdir(parents=True, exist_ok=True)

MAX_PRESCRIPTION_SIZE = 5 * 1024 * 1024

def require_pharmacist(request: Request):
    return require_staff(request, "PHARMACIST")


app.mount(
    "/static",
    StaticFiles(directory="app/static"),
    name="static"
)

# ==========================================
# STARTUP
# ==========================================

@app.on_event("startup")
def startup():

    initialize_database()
    start_refund_worker()
    start_fulfillment_worker()
    start_order_management_worker()
    start_invoice_worker()
    start_notification_worker()
    start_reminder_worker()
    start_inventory_worker()
    start_recovery_worker()

@app.on_event("shutdown")
def shutdown_refund_worker():
    stop_recovery_worker()
    stop_fulfillment_worker()
    stop_refund_worker()
    stop_order_management_worker()
    stop_invoice_worker()
    stop_notification_worker()
    stop_reminder_worker()
    stop_inventory_worker()

# ==========================================
# ROOT
# ==========================================

@app.get("/")
def root(request: Request):

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={}
    )

@app.get("/medicines-page", response_class=HTMLResponse)
def medicines_page(request: Request):

    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="user/medicines.html",
        context={}
    )

# ==========================================
# GET ALL MEDICINES
# ==========================================

@app.get("/medicines")
def get_medicines():

    conn = get_connection()

    medicines = conn.execute("""
        SELECT * FROM medicines
    """).fetchall()

    conn.close()

    return [dict(row) for row in medicines]


# ==========================================
# GET MEDICINE BY ID
# ==========================================

@app.get("/medicines/{product_id}")
def get_medicine(product_id: int):

    conn = get_connection()

    medicine = conn.execute("""
        SELECT * FROM medicines
        WHERE product_id = ?
    """, (product_id,)).fetchone()

    conn.close()

    if medicine is None:

        raise HTTPException(
            status_code=404,
            detail="Medicine not found"
        )

    return dict(medicine)


# ==========================================
# GET INVENTORY
# ==========================================

@app.get("/inventory")
def get_inventory():

    conn = get_connection()

    saleable_stock = available_stock_expression(conn)
    inventory = conn.execute(f"""
        SELECT m.product_id, m.product_name, {saleable_stock} AS stock_quantity, i.updated_at
        FROM medicines m LEFT JOIN inventory i USING (product_id)
    """).fetchall()

    conn.close()

    return [dict(row) for row in inventory]


# ==========================================
# UPDATE INVENTORY
# ==========================================

class InventoryUpdate(BaseModel):

    stock_quantity: int = Field(ge=0)


@app.put("/inventory/{product_id}")
def update_inventory(
    product_id: int,
    request: InventoryUpdate,
    http_request: Request
):
    require_admin(http_request)

    conn = get_connection()

    medicine = conn.execute("""
        SELECT product_id FROM medicines
        WHERE product_id = ?
    """, (product_id,)).fetchone()

    if medicine is None:

        conn.close()

        raise HTTPException(
            status_code=404,
            detail="Medicine not found"
        )

    if is_batch_managed(conn, product_id):
        conn.close()
        raise HTTPException(409, "Update inventory through the batch register for this product.")

    conn.execute("""
        UPDATE inventory

        SET stock_quantity = ?,
            updated_at = CURRENT_TIMESTAMP

        WHERE product_id = ?
    """, (
        request.stock_quantity,
        product_id
    ))

    conn.commit()
    conn.close()

    return {
        "message": "Inventory updated successfully",
        "product_id": product_id,
        "stock_quantity": request.stock_quantity
    }


# ==========================================
# CUSTOMER HISTORY
# ==========================================

@app.get("/customers/{patient_id}/history")
def customer_history(patient_id: str, request: Request):
    require_admin(request)

    conn = get_connection()

    history = conn.execute("""
        SELECT * FROM purchase_history
        WHERE patient_id = ?
        ORDER BY purchase_date DESC
    """, (patient_id,)).fetchall()

    conn.close()

    if not history:

        raise HTTPException(
            status_code=404,
            detail="Customer history not found"
        )

    return [dict(row) for row in history]


# ==========================================
# GET ALL CUSTOMERS
# ==========================================

@app.get("/customers")
def get_customers(request: Request):
    require_admin(request)

    conn = get_connection()

    customers = conn.execute("""
        SELECT DISTINCT patient_id
        FROM purchase_history
    """).fetchall()

    conn.close()

    return [dict(row) for row in customers]

# =====================================
# MULTI-CART APIs
# =====================================

def require_tracking_customer(request: Request):

    customer_id = request.session.get("customer_id")

    if not customer_id:

        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    conn = get_connection()

    try:

        customer = conn.execute("""
            SELECT customer_id
            FROM customers
            WHERE customer_id = ?
              AND role = 'CUSTOMER'
        """, (customer_id,)).fetchone()

        if not customer:

            raise HTTPException(
                status_code=403,
                detail="Customer access required."
            )

        return customer_id

    finally:

        conn.close()



# 1. Create cart
def require_owned_cart(
    cart_id: int,
    customer_id: str,
    active_only: bool = False
):

    carts = get_customer_carts(customer_id)

    for cart in carts:

        if cart["cart_id"] != cart_id:
            continue

        if active_only and cart["status"] != "ACTIVE":
            break

        return cart

    raise HTTPException(
        status_code=404,
        detail="Cart not found."
    )


@app.post(
    "/customers/{customer_id}/carts",
    status_code=201
)
def create_customer_cart(
    customer_id: str,
    data: CartCreate,
    authenticated_customer: str = Depends(
        require_tracking_customer
    )
):

    if customer_id != authenticated_customer:
        raise HTTPException(403, "Access denied.")

    cart_id = create_cart(
        customer_id,
        data.cart_name
    )

    return {
        "message": "Cart created successfully",
        "cart_id": cart_id,
        "customer_id": customer_id
    }


@app.get("/customers/{customer_id}/carts")
def list_customer_carts(
    customer_id: str,
    authenticated_customer: str = Depends(
        require_tracking_customer
    )
):

    if customer_id != authenticated_customer:
        raise HTTPException(403, "Access denied.")

    return get_customer_carts(customer_id)


@app.get("/carts/{cart_id}")
def view_cart(
    cart_id: int,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    require_owned_cart(cart_id, customer_id)

    result = get_cart(cart_id)

    if result is None:
        raise HTTPException(404, "Cart not found.")

    return result


@app.post("/carts/{cart_id}/items")
def add_medicine_to_cart(
    cart_id: int,
    data: CartItemAdd,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    require_owned_cart(
        cart_id,
        customer_id,
        active_only=True
    )

    try:

        return add_to_cart(
            cart_id,
            data.product_id,
            data.quantity
        )

    except ValueError as error:

        raise HTTPException(400, str(error))


@app.put("/carts/{cart_id}/items/{product_id}")
def update_medicine_quantity(
    cart_id: int,
    product_id: int,
    data: CartItemUpdate,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    require_owned_cart(
        cart_id,
        customer_id,
        active_only=True
    )

    try:

        return update_cart_quantity(
            cart_id,
            product_id,
            data.quantity
        )

    except ValueError as error:

        raise HTTPException(400, str(error))


@app.delete("/carts/{cart_id}/items/{product_id}")
def delete_medicine_from_cart(
    cart_id: int,
    product_id: int,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    require_owned_cart(
        cart_id,
        customer_id,
        active_only=True
    )

    try:

        return remove_from_cart(
            cart_id,
            product_id
        )

    except ValueError as error:

        raise HTTPException(400, str(error))


@app.get("/checkout")
def checkout_page(
    request: Request,
    cart_id: int
):
    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    customer_carts = get_customer_carts(customer_id)

    valid_cart = any(
        cart["cart_id"] == cart_id
        and cart["status"] == "ACTIVE"
        for cart in customer_carts
    )

    if not valid_cart:
        raise HTTPException(
            status_code=404,
            detail="Active cart not found."
        )

    cart = get_cart(cart_id)
    validation = validate_checkout(cart_id, customer_id)

    if not cart or not cart["items"]:
        raise HTTPException(
            status_code=400,
            detail="Cart is empty."
        )

    return templates.TemplateResponse(
        request=request,
        name="checkout.html",
        context={
    "cart": cart,
    "validation": validation,
    "saved_addresses": addresses(customer_id)
}
    )

@app.get("/checkout/payment")
def checkout_payment_page(request: Request, cart_id: int):

    # 1. Authenticate customer
    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    # 2. Verify active cart ownership
    customer_carts = get_customer_carts(customer_id)

    valid_cart = any(
        cart["cart_id"] == cart_id
        and cart["status"] == "ACTIVE"
        for cart in customer_carts
    )

    if not valid_cart:
        raise HTTPException(
            status_code=404,
            detail="Active cart not found."
        )

    # 3. Retrieve cart
    cart = get_cart(cart_id)

    if not cart or not cart["items"]:
        raise HTTPException(
            status_code=400,
            detail="Cart is empty."
        )

    # 4. Retrieve saved customer address
    conn = get_connection()

    try:
        delivery_address = selected_address(conn, cart_id, customer_id)
        existing = conn.execute("SELECT delivery_address FROM orders WHERE cart_id=? AND customer_id=? AND order_status <> 'PAYMENT_INIT_FAILED'", (cart_id,customer_id)).fetchone()
        if existing and existing[0]:
            delivery_address = existing[0]

    finally:
        conn.close()

    # 5. Verify checkout eligibility
    validation = validate_payment_eligibility(
        cart_id,
        customer_id
    )

        # 6. Render payment page

    return templates.TemplateResponse(
        request=request,
        name="payment.html",
        context={
            "cart": cart,
            "validation": validation,
            "delivery_address": delivery_address,
            "checkout_snapshot": get_checkout_snapshot(cart)
        },
        headers={
            "Cache-Control": "no-store"
        }
    )



@app.post("/payments/create")
def create_payment(
    data: PaymentRequest,
    request: Request
):

    # Get authenticated customer
    customer_id = request.session.get("customer_id")

    if not customer_id:
        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    conn = get_connection()

    try:
        address = selected_address(conn, data.cart_id, customer_id)
        existing = conn.execute("SELECT delivery_address FROM orders WHERE cart_id=? AND customer_id=? AND order_status <> 'PAYMENT_INIT_FAILED'", (data.cart_id,customer_id)).fetchone() if "delivery_address" in {row[1] for row in conn.execute("PRAGMA table_info(orders)")} else None
        if existing and existing[0]:
            address = existing[0]
        if not address:
            raise HTTPException(400, "Please select a delivery address before payment.")
        if data.delivery_address is not None and data.delivery_address != address:
            raise HTTPException(409, "Delivery address changed. Review checkout again.")

    finally:
        conn.close()

    # Verify customer identity
    # Customer identity comes from the authenticated session.
    # An optional customer_id supplied by older clients must match it.

    if (
        data.customer_id is not None
        and data.customer_id != customer_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You cannot create payment for another customer."
        )

        # Inspect existing orders and payment records
    # before attempting to create another order.

        # Verify cart ownership and reconciliation status.

    conn = get_connection()

    try:

        owned_cart = conn.execute("""
            SELECT cart_id
            FROM carts
            WHERE cart_id = ?
              AND customer_id = ?
        """, (
            data.cart_id,
            customer_id
        )).fetchone()

        if not owned_cart:

            raise HTTPException(
                status_code=404,
                detail="Cart not found."
            )

        reconciliation_hold = conn.execute("""
            SELECT cart_id
            FROM payment_reconciliation_holds
            WHERE cart_id = ?
        """, (data.cart_id,)).fetchone()

        if reconciliation_hold:

            raise HTTPException(
                status_code=409,
                detail=(
                    "This cart requires payment reconciliation. "
                    "Please contact support."
                )
            )

    finally:

        conn.close()


    try:
        recovery = inspect_payment_recovery(
            cart_id=data.cart_id,
            customer_id=customer_id
        )

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        )

    decision = recovery["decision"]

    if decision == "ALREADY_PAID":
        raise HTTPException(
            status_code=409,
            detail="This order has already been paid."
        )

    if decision == "MANUAL_RECONCILIATION_REQUIRED":
        raise HTTPException(
            status_code=409,
            detail=(
                "Payment records require reconciliation. "
                "Please contact support."
            )
        )

    if decision == "PAYMENT_RECORD_MISSING":
        raise HTTPException(
            status_code=409,
            detail=(
                "An order already exists without a payment record. "
                "Payment recovery is required before retrying."
            )
        )

    if decision == "EXISTING_PAYMENT_FOUND":

                # Compare against the immutable existing order,
        # not current catalogue prices.

        conn = get_connection()

        try:

            existing_order = conn.execute("""
                SELECT order_id, total_amount
                FROM orders
                WHERE cart_id = ?
                  AND customer_id = ?
                  AND order_status <> 'PAYMENT_INIT_FAILED'
            """, (
                data.cart_id,
                customer_id
            )).fetchone()

            if not existing_order:

                raise HTTPException(
                    status_code=409,
                    detail="Existing order could not be verified."
                )

            existing_items = conn.execute("""
                SELECT
                    product_id,
                    quantity,
                    unit_price AS price
                FROM order_items
                WHERE order_id = ?
            """, (existing_order[0],)).fetchall()

            existing_snapshot = get_checkout_snapshot({
                "cart_id": data.cart_id,
                "items": [
                    {
                        "product_id": item[0],
                        "quantity": item[1],
                        "price": item[2]
                    }
                    for item in existing_items
                ],
                "total_amount": existing_order[1]
            })

            if existing_snapshot != data.checkout_snapshot:

                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Checkout information does not match "
                        "the existing order. Please review "
                        "your order before continuing."
                    )
                )

        finally:

            conn.close()

        try:
            resumed_payment = resume_existing_payment(
                cart_id=data.cart_id,
                customer_id=customer_id
            )

        except ValueError as error:
            raise HTTPException(
                status_code=409,
                detail=str(error)
            )

        except Exception:
            # Razorpay API failures or unexpected errors
            # must never trigger creation of a new order.
            raise HTTPException(
                status_code=503,
                detail=(
                    "Unable to verify the existing payment session. "
                    "Please try again later."
                )
            )

        return resumed_payment

    if decision != "NO_ORDER":
        raise HTTPException(
            status_code=409,
            detail="Checkout cannot proceed in the current state."
        )

    # Create internal order after checkout validation
    try:
        order = create_order_from_cart(
            cart_id=data.cart_id,
            customer_id=customer_id,
            expected_snapshot=data.checkout_snapshot,
            **({"expected_delivery_address": data.delivery_address} if data.delivery_address is not None else {})
        )

    except sqlite3.IntegrityError:
        # Another request may have created an order
        # after our initial recovery inspection.
        #
        # Do not create another order or Razorpay payment.
        raise HTTPException(
            status_code=409,
            detail=(
                "Checkout is already being processed. "
                "Please retry shortly to resume "
                "the existing payment."
            )
        )

    except sqlite3.OperationalError:
        # Includes SQLite database lock errors.
        raise HTTPException(
            status_code=503,
            detail=(
                "Checkout is temporarily busy. "
                "Please try again shortly."
            )
        )

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    # Keep your existing Razorpay initialization code below.

    razorpay_order_created = False
    external_razorpay_order_id = None
    local_payment_saved = False

    # Create audit record before contacting Razorpay.
    try:
        audit_id = start_payment_audit(
            order_id=order["order_id"],
            customer_id=customer_id
        )

    except Exception:
        # Internal order exists, but payment initialization
        # must not proceed without an audit record.
        raise HTTPException(
            status_code=503,
            detail=(
                "Payment initialization is temporarily unavailable. "
                "Your order has been preserved. "
                "Please contact support for recovery."
            )
        )

    try:
        # Amount is already in INR
        payment = create_razorpay_order(
            amount_inr=order["total_amount"],
            receipt=f"PA-ORDER-{order['order_id']}"
        )


        razorpay_order_created = True
        external_razorpay_order_id = payment["razorpay_order_id"]

        update_payment_audit(
            audit_id=audit_id,
            customer_id=customer_id,
            status="EXTERNAL_CREATED",
            razorpay_order_id=external_razorpay_order_id
        )

       # Save payment transaction atomically.
        # The connection closes even if INSERT or COMMIT fails.

        with closing(
            sqlite3.connect("data/pharmagent.db", timeout=15)
        ) as conn:

            with conn:
                conn.execute("""
                    INSERT INTO payment_transactions (
                        order_id,
                        razorpay_order_id,
                        amount,
                        currency,
                        payment_status
                    )
                    VALUES (?, ?, ?, 'INR', 'PENDING')
                """, (
                    order["order_id"],
                    payment["razorpay_order_id"],
                    payment["amount"]
                ))

        local_payment_saved = True

        update_payment_audit(
            audit_id=audit_id,
            customer_id=customer_id,
            status="LOCAL_SAVED",
            razorpay_order_id=external_razorpay_order_id
        )

        return {
            "order_id": order["order_id"],
            "razorpay_order_id": payment["razorpay_order_id"],
            "amount": payment["amount"],
            "currency": payment["currency"],
            "key_id": payment["key_id"]
        }

    except Exception as error:

          # Do not reopen the cart.
          # A Razorpay order may already exist.

          traceback.print_exc()
          conn = sqlite3.connect(
              "data/pharmagent.db",
              timeout=15
          )

          try:
              cursor = conn.cursor()

              cursor.execute("BEGIN IMMEDIATE")

              if not local_payment_saved:

                    cursor.execute("""
                        UPDATE orders
                        SET order_status = 'PAYMENT_INIT_FAILED'
                        WHERE order_id = ?
                        AND customer_id = ?
                        AND order_status = 'PENDING'
                        AND NOT EXISTS (
                            SELECT 1
                            FROM payment_transactions
                            WHERE payment_transactions.order_id = orders.order_id
                        )
                    """, (
                        order["order_id"],
                        customer_id
                    ))


                            # Preserve uncertain payment initialization outcomes.
              cursor.execute("""
                  UPDATE payment_init_audit
                  SET
                      status = 'RECONCILIATION_REQUIRED',
                      razorpay_order_id = COALESCE(
                          razorpay_order_id,
                          ?
                      ),
                      error_message = ?,
                      updated_at = CURRENT_TIMESTAMP
                  WHERE audit_id = ?
                    AND customer_id = ?
              """, (
                  external_razorpay_order_id,
                  "Payment initialization outcome requires verification.",
                  audit_id,
                  customer_id
              ))

              if not local_payment_saved:

                  cursor.execute("""
                      INSERT INTO payment_reconciliation_holds (
                          cart_id,
                          order_id,
                          reason
                      )
                      VALUES (?, ?, ?)
                      ON CONFLICT(cart_id) DO NOTHING
                  """, (
                      data.cart_id,
                      order["order_id"],
                      "Payment initialization requires reconciliation."
                  ))

              conn.commit()

          except Exception:
              conn.rollback()
              raise

          finally:
              conn.close()

          raise HTTPException(
              status_code=503,
              detail={
                  "code": "PAYMENT_RECONCILIATION_REQUIRED",
                  "message": (
                      "Payment initialization could not be completed. "
                      "Your order has been preserved. "
                      "Please contact support before retrying."
                  ),
                  "order_id": order["order_id"],
                  "external_order_creation_confirmed": (
                      razorpay_order_created
                  )
              }
          )

@app.post("/payments/verify")
def verify_payment(
    data: PaymentVerificationRequest,
    request: Request
):
    customer_id = request.session.get("customer_id")

    if not customer_id:
        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    conn = sqlite3.connect("data/pharmagent.db",timeout=15)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        # Find payment transaction
        cursor.execute("""
            SELECT *
            FROM payment_transactions
            WHERE razorpay_order_id = ?
        """, (data.razorpay_order_id,))

        transaction = cursor.fetchone()

        if not transaction:
            raise HTTPException(
                status_code=404,
                detail="Payment transaction not found."
            )

        cursor.execute("""
            SELECT customer_id
            FROM orders
            WHERE order_id = ?
        """, (transaction["order_id"],))

        order = cursor.fetchone()

        if not order:
            raise HTTPException(
                status_code=404,
                detail="Associated order not found."
            )

        if order["customer_id"] != customer_id:
            raise HTTPException(
                status_code=403,
                detail="You cannot verify another customer's payment."
            )

        # Prevent a successful payment from being overwritten.
        if transaction["payment_status"] == "SUCCESS":

            if (
                transaction["razorpay_payment_id"]
                != data.razorpay_payment_id
            ):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This Razorpay order has already been "
                        "verified with a different payment."
                    )
                )

        # Verify Razorpay signature
        valid = verify_payment_signature(
            data.razorpay_order_id,
            data.razorpay_payment_id,
            data.razorpay_signature
        )

        if not valid:
            raise HTTPException(
                status_code=400,
                detail="Invalid payment signature."
            )

        # Fetch payment directly from Razorpay
        import razorpay
        from app.services.payment_service import client

        if transaction["payment_status"] in {
            "SUCCESS",
            "REFUNDED"
        }:

            if (
                transaction["razorpay_payment_id"]
                != data.razorpay_payment_id
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Payment ID mismatch."
                )

            existing_order = conn.execute("""
                SELECT order_status
                FROM orders
                WHERE order_id = ?
                  AND customer_id = ?
            """, (
                transaction["order_id"],
                customer_id
            )).fetchone()

            if existing_order is None:
                raise HTTPException(
                    status_code=404,
                    detail="Order not found."
                )

            return {
                "decision": "ALREADY_VERIFIED",
                "message": "Payment has already been verified.",
                "order_id": transaction["order_id"],
                "razorpay_payment_id": data.razorpay_payment_id,
                "payment_status": transaction["payment_status"],
                "order_status": existing_order["order_status"]
            }

        payment = client.payment.fetch(
            data.razorpay_payment_id
        )

        # Verify payment belongs to expected Razorpay order
        if payment["order_id"] != data.razorpay_order_id:
            raise HTTPException(
                status_code=400,
                detail="Payment order mismatch."
            )

        if payment["status"] != "captured":
            return {
                "decision": "PENDING",
                "message": "Payment has not been captured yet.",
                "payment_status": payment["status"]
            }

        # Verify currency
        if payment.get("currency") != transaction["currency"]:
            raise HTTPException(
                status_code=400,
                detail="Payment currency mismatch."
            )

        # Verify amount
        if payment["amount"] != transaction["amount"]:
            raise HTTPException(
                status_code=400,
                detail="Payment amount mismatch."
            )

        # Begin an atomic payment-state transition.
        # Razorpay verification has already completed above.
        conn.execute("BEGIN IMMEDIATE")

        try:
            # Re-read the payment record while holding
            # SQLite's write transaction lock.
            current = conn.execute("""
                SELECT
                    payment_record_id,
                    order_id,
                    razorpay_payment_id,
                    payment_status
                FROM payment_transactions
                WHERE razorpay_order_id = ?
            """, (data.razorpay_order_id,)).fetchone()

            if current is None:
                raise HTTPException(
                    status_code=404,
                    detail="Payment transaction no longer exists."
                )

            if current["order_id"] != transaction["order_id"]:
                raise HTTPException(
                    status_code=409,
                    detail="Payment order association changed."
                )

            if current["payment_status"] in {"SUCCESS", "REFUNDED"}:
                if current["razorpay_payment_id"] != data.razorpay_payment_id:
                    raise HTTPException(
                        status_code=409,
                        detail="Payment already verified with another payment ID."
                    )

                # Same payment: safe retry.
                # Do not overwrite existing payment details.

            elif current["payment_status"] == "PENDING":

                cursor = conn.execute("""
                    UPDATE payment_transactions
                    SET razorpay_payment_id = ?,
                        payment_status = 'SUCCESS'
                    WHERE payment_record_id = ?
                    AND payment_status = 'PENDING'
                    AND razorpay_payment_id IS NULL
                """, (
                    data.razorpay_payment_id,
                    current["payment_record_id"]
                ))

                if cursor.rowcount != 1:
                    raise HTTPException(
                        status_code=409,
                        detail="Payment transaction was modified."
                    )

                queue_notification(
                    conn=conn,
                    event_key=(
                        f"payment:{current['payment_record_id']}:success"
                    ),
                    customer_id=customer_id,
                    event_type="PAYMENT_SUCCESS",
                    order_id=current["order_id"]
                )

            else:
                raise HTTPException(
                    status_code=409,
                    detail="Payment is not in a verifiable state."
                )

            # Update the associated order within the same transaction.
            order_id = current["order_id"]

            items = conn.execute("""
                SELECT
                    oi.product_id,
                    pp.prescription_required,
                    op.submission_id,
                    ps.submission_id AS valid_submission_id,
                    ps.verification_status
                FROM order_items oi
                JOIN orders o
                    ON o.order_id = oi.order_id
                LEFT JOIN prescription_policies pp
                    ON pp.product_id = oi.product_id
                LEFT JOIN order_prescriptions op
                    ON op.order_id = oi.order_id
                   AND op.product_id = oi.product_id
                LEFT JOIN prescription_submissions ps
                    ON ps.submission_id = op.submission_id
                   AND ps.customer_id = o.customer_id
                   AND ps.product_id = oi.product_id
                   AND (
                       ps.cart_id = o.cart_id
                       OR ps.cart_id IS NULL
                   )
                WHERE oi.order_id = ?
            """, (order_id,)).fetchall()

            review_required = not bool(items)
            refund_required = False
            pending_review = False
            has_prescription = False

            for item in items:

                policy = item["prescription_required"]
                status = item["verification_status"]

                if policy not in ("TRUE", "FALSE"):
                    review_required = True
                    continue

                if policy == "FALSE" and item["submission_id"] is None:
                    continue

                has_prescription = True

                if item["valid_submission_id"] is None:
                    review_required = True
                    continue

                if status in {
                    "REJECTED",
                    "EXPIRED",
                    "INSUFFICIENT_QUANTITY"
                }:
                    refund_required = True

                elif status in {
                    "SUBMITTED",
                    "PENDING",
                    "UNDER_REVIEW",
                    "PENDING_REVIEW"
                }:
                    pending_review = True

                elif status != "APPROVED":
                    review_required = True

            if refund_required:
                new_order_status = "REFUND_PENDING"

            elif review_required:
                new_order_status = "PAYMENT_REVIEW_REQUIRED"

            elif pending_review:
                new_order_status = "PENDING_PRESCRIPTION_REVIEW"
            else:
                new_order_status = "READY_FOR_FULFILLMENT"

            existing_order = conn.execute("""
                SELECT order_status
                FROM orders
                WHERE order_id = ?
                  AND customer_id = ?
            """, (order_id, customer_id)).fetchone()

            if existing_order is None:
                raise HTTPException(
                    status_code=409,
                    detail="Associated order not found."
                )

            if current["payment_status"] == "PENDING":

                if (
                    existing_order["order_status"] != "PENDING"
                    and new_order_status != "REFUND_PENDING"
                ):
                    new_order_status = "PAYMENT_REVIEW_REQUIRED"

                conn.execute("""
                    UPDATE orders
                    SET order_status = ?
                    WHERE order_id = ?
                      AND customer_id = ?
                """, (
                    new_order_status,
                    order_id,
                    customer_id
                ))

                if new_order_status == "REFUND_PENDING":

                    conn.execute("SAVEPOINT refund_queue")

                    try:
                        queue_refund(
                            conn=conn,
                            order_id=order_id,
                            reason="Prescription verification failed."
                        )

                    except Exception:

                        conn.execute(
                            "ROLLBACK TO SAVEPOINT refund_queue"
                        )

                        conn.execute("""
                            UPDATE orders
                            SET order_status = 'PAYMENT_REVIEW_REQUIRED'
                            WHERE order_id = ?
                        """, (order_id,))

                    finally:
                        conn.execute(
                            "RELEASE SAVEPOINT refund_queue"
                        )
            conn.commit()

            final_state = conn.execute("""
                SELECT
                    o.order_status,
                    pt.payment_status
                FROM orders o
                JOIN payment_transactions pt
                    ON pt.order_id = o.order_id
                WHERE o.order_id = ?
                  AND o.customer_id = ?
                  AND pt.payment_record_id = ?
            """, (
                order_id,
                customer_id,
                current["payment_record_id"]
            )).fetchone()

        except Exception:
            conn.rollback()
            raise

        return {
            "decision": (
                "ALREADY_VERIFIED"
                if current["payment_status"] in {"SUCCESS", "REFUNDED"}
                else "SUCCESS"
            ),
            "message": "Payment verified and captured successfully.",
            "order_id": transaction["order_id"],
            "razorpay_payment_id": data.razorpay_payment_id,
            "order_status": final_state["order_status"],
            "payment_status": final_state["payment_status"]
        }

    finally:
        conn.close()


@app.post("/customers/register")
def register_customer(data: CustomerCreate):

    try:
        result = create_customer(data)

        try:
            send_registration_email(
                customer_email=str(data.email),
                customer_name=data.full_name,
                customer_id=data.customer_id
            )

            result["email_status"] = "SENT"

        except Exception as email_error:
            print(f"Registration email failed: {email_error}")
            result["email_status"] = "FAILED"

        return result

    except ValueError as error:
        raise HTTPException(
            status_code=409,
            detail=str(error)
        )


@app.get("/customers/profile/{customer_id}")
def customer_profile(
    customer_id: str,
    authenticated_customer: str = Depends(
        require_tracking_customer
    )
):

    if customer_id != authenticated_customer:
        raise HTTPException(
            status_code=403,
            detail="Access denied."
        )

    customer = get_customer(customer_id)

    if not customer:
        raise HTTPException(
            status_code=404,
            detail="Customer not found."
        )

    return customer

@app.get("/register")
def registration_page(request: Request):

    return templates.TemplateResponse(
        request=request,
        name="register.html",
        context={}
    )

@app.get("/user/login")
def user_login_page(request: Request):

    return templates.TemplateResponse(
        request=request,
        name="user/login.html",
        context={}
    )



def verify_invoice_ownership(order_id, customer_id):

    conn = get_connection()

    try:

        order = conn.execute("""
            SELECT order_id
            FROM orders
            WHERE order_id = ?
              AND customer_id = ?
        """, (
            order_id,
            customer_id
        )).fetchone()

        if not order:

            raise HTTPException(
                status_code=404,
                detail="Order not found."
            )

    finally:

        conn.close()

@app.post("/invoices/{order_id}/generate")
def create_invoice(
    order_id: int,
    customer_id: str = Depends(require_tracking_customer)
):

    verify_invoice_ownership(order_id, customer_id)

    try:
        result = generate_invoice(order_id)
        return {
            "message": "Invoice generated successfully",
            **result
        }

    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))


@app.post("/invoices/{order_id}/email")
def email_customer_invoice(
    order_id: int,
    customer_id: str = Depends(require_tracking_customer)
):

    verify_invoice_ownership(order_id, customer_id)

    conn = get_connection()

    try:

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            invoice = conn.execute("""
                SELECT
                    i.invoice_number,
                    i.order_id

                FROM invoices i

                JOIN orders o
                    ON o.order_id = i.order_id

                WHERE i.order_id = ?

                  AND i.customer_id = ?

                  AND o.customer_id = i.customer_id

                  AND o.order_status IN (
                      'PROCESSING',
                      'PACKED',
                      'DISPATCHED',
                      'DELIVERED',
                      'COMPLETED'
                  )

                  AND EXISTS (
                      SELECT 1
                      FROM payment_transactions pt
                      WHERE pt.order_id = o.order_id
                        AND pt.payment_status = 'SUCCESS'
                  )

                  AND NOT EXISTS (
                      SELECT 1
                      FROM refunds r
                      WHERE r.order_id = o.order_id
                  )

            """, (order_id, customer_id)).fetchone()

            if invoice is None:

                raise HTTPException(
                    status_code=404,
                    detail="Eligible invoice not found."
                )

            queued = queue_notification(
                conn=conn,
                event_key=f"invoice:{order_id}:generated",
                customer_id=customer_id,
                event_type="INVOICE_GENERATED",
                order_id=order_id
            )

            notification = conn.execute("""
                SELECT notification_status
                FROM notifications
                WHERE event_key = ?
            """, (
                f"invoice:{order_id}:generated",
            )).fetchone()

            return {
                "message": (
                    "Invoice notification registered."
                ),
                "status": (
                    "QUEUED" if queued
                    else "ALREADY_REGISTERED"
                ),
                "notification_status": (
                    notification["notification_status"]
                ),
                "invoice_number": invoice["invoice_number"]
            }

    finally:

        conn.close()

@app.post("/auth/login")
def customer_login(data: CustomerLogin, request: Request):
    customer = authenticate_customer(
        str(data.email),
        data.password
    )

    if not customer:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password."
        )

    if get_customer_role(customer["customer_id"]) != customer["role"]:
        raise HTTPException(403, "This registration is awaiting approval or has been disabled.")

    if customer["role"] in {"ADMIN", "PHARMACIST"}:
        start_staff_session(request, customer)
    else:
        revoke_staff_session(request)
        request.session.clear()
        request.session["customer_id"] = customer["customer_id"]
        request.session["role"] = customer["role"]
        request.session["conversation_session_id"] = create_conversation_session()

    return {
        "message": "Login successful",
        "customer": customer
    }


@app.post("/auth/logout")
def customer_logout(request: Request):
    revoke_staff_session(request)
    request.session.clear()

    return {
        "message": "Logged out successfully"
    }

@app.get("/user/dashboard")
def user_dashboard(request: Request):
    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    conn = get_connection()

    role = get_customer_role(customer_id)

    if role == "PHARMACIST":
        return RedirectResponse(
            url="/pharmacist/dashboard",
            status_code=303
        )

    if role == "ADMIN":

        return RedirectResponse(
            url="/admin/dashboard",
            status_code=303
        )

    if role != "CUSTOMER":
        request.session.clear()

        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    conn = get_connection()
    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT customer_id, full_name, email, phone
            FROM customers
            WHERE customer_id = ?
        """, (customer_id,))

        customer = cursor.fetchone()

        if not customer:
            request.session.clear()
            return RedirectResponse(
                url="/user/login",
                status_code=303
            )

        return templates.TemplateResponse(
            request=request,
            name="user/dashboard.html",
            context={"customer": dict(customer)}
        )

    finally:
        conn.close()


@app.get("/auth/me")
def get_current_customer(request: Request):
    role = request.session.get("role")
    if role in {"ADMIN", "PHARMACIST"}:
        require_staff(request, role)
    customer_id = request.session.get("customer_id")

    if not customer_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT customer_id, full_name, email, phone
            FROM customers
            WHERE customer_id = ?
        """, (customer_id,))

        customer = cursor.fetchone()

        if not customer:
            request.session.clear()
            raise HTTPException(status_code=401, detail="Customer not found")

        return dict(customer)

    finally:
        conn.close()

@app.get("/customers/{customer_id}/orders")
def get_customer_orders(customer_id: str, request: Request):

    authenticated_id = request.session.get("customer_id")

    if not authenticated_id:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated"
        )

    if authenticated_id != customer_id:
        raise HTTPException(
            status_code=403,
            detail="You cannot access another customer's orders."
        )

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                order_id,
                cart_id,
                customer_id,
                order_status,
                total_amount,
                created_at
            FROM orders
            WHERE customer_id = ?
            ORDER BY created_at DESC
        """, (customer_id,))

        orders = cursor.fetchall()

        result = []

        for order in orders:

            order_data = dict(order)

            cursor.execute("""
                SELECT
                    order_item_id,
                    product_id,
                    product_name,
                    quantity,
                    unit_price
                FROM order_items
                WHERE order_id = ?
            """, (order["order_id"],))

            order_data["items"] = [
                dict(item) for item in cursor.fetchall()
            ]

            cursor.execute("""
                SELECT
                    payment_status,
                    razorpay_payment_id,
                    currency
                FROM payment_transactions
                WHERE order_id = ?
                ORDER BY created_at DESC
                LIMIT 1
            """, (order["order_id"],))

            payment = cursor.fetchone()

            order_data["payment"] = (
                dict(payment) if payment else None
            )

            result.append(order_data)

        return result

    finally:
        conn.close()


@app.get("/user/orders")
def user_orders_page(request: Request):

    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="user/order-history.html",
        context={}
    )





@app.delete("/carts/{cart_id}/items")
def clear_customer_cart(
    cart_id: int,
    customer_id: str = Depends(require_tracking_customer)
):

    try:

        return clear_cart(
            cart_id=cart_id,
            customer_id=customer_id
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )




@app.get("/user/api/cart/summary")
def customer_cart_summary(
    customer_id: str = Depends(require_tracking_customer)
):

    conn = get_connection()

    try:

        cart = conn.execute("""
            SELECT cart_id
            FROM carts
            WHERE customer_id = ?
              AND status = 'ACTIVE'
            ORDER BY created_at DESC, cart_id DESC
            LIMIT 1
        """, (customer_id,)).fetchone()

        if cart is None:

            return {
                "cart_id": None,
                "item_count": 0,
                "total_quantity": 0
            }

        summary = conn.execute("""
            SELECT
                COUNT(*) AS item_count,
                COALESCE(SUM(quantity), 0) AS total_quantity
            FROM cart_items
            WHERE cart_id = ?
        """, (cart["cart_id"],)).fetchone()

        return {
            "cart_id": cart["cart_id"],
            "item_count": summary["item_count"],
            "total_quantity": summary["total_quantity"]
        }

    finally:

        conn.close()

@app.get("/user/cart")
def user_cart_page(request: Request):

    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/user/login",
            status_code=303
        )

    return templates.TemplateResponse(
        request=request,
        name="user/cart.html",
        context={}
    )

@app.put("/customers/me/address")
def update_my_address(
    data: CustomerAddressUpdate,
    request: Request
):

    customer_id = request.session.get("customer_id")

    if not customer_id:
        raise HTTPException(
            status_code=401,
            detail="Authentication required."
        )

    try:
        return update_customer_address(
            customer_id,
            data.address
        )

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        )

@app.post("/pharmacist/prescriptions/{submission_id}/review")
def pharmacist_review_prescription(
    submission_id: int,
    data: PrescriptionReviewRequest,
    reviewer_id: str = Depends(require_pharmacist)
):
    try:
        result = review_prescription(
            submission_id=submission_id,
            reviewer_id=reviewer_id,
            decision=data.decision,
            review_notes=data.review_notes,
            valid_until=data.valid_until,
            authorized_quantity=data.authorized_quantity
        )

        return result

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )



@app.get("/user/api/prescription-requirements")
def customer_prescription_requirements(
    cart_id: int | None = None,
    customer_id: str = Depends(require_tracking_customer)
):

    from app.services.checkout_validation_service import (
        validate_payment_eligibility
    )

    conn = get_connection()

    try:

        if cart_id is None:

            cart = conn.execute("""
                SELECT cart_id
                FROM carts
                WHERE customer_id = ?
                  AND status = 'ACTIVE'
                ORDER BY cart_id DESC
                LIMIT 1
            """, (customer_id,)).fetchone()

        else:

            cart = conn.execute("""
                SELECT cart_id
                FROM carts
                WHERE cart_id = ?
                  AND customer_id = ?
                  AND status = 'ACTIVE'
            """, (
                cart_id,
                customer_id
            )).fetchone()

        if cart is None:

            return {
                "cart_id": None,
                "items": [],
                "payment_decision": "BLOCKED"
            }

        active_cart_id = cart["cart_id"]

    finally:

        conn.close()

    validation = validate_payment_eligibility(
        cart_id=active_cart_id,
        customer_id=customer_id
    )

    items = [
        item
        for item in validation.get("items", [])
        if item["prescription_status"] == "TRUE"
    ]

    return {
        "cart_id": active_cart_id,
        "items": items,
        "payment_decision": validation["payment_decision"]
    }


@app.post("/prescriptions/upload")
async def upload_prescription(
    request: Request,
    product_id: int = Form(...),
    file: UploadFile = File(...),
    cart_id: int | None = Form(None),
    customer_id: str = Depends(require_tracking_customer)
):
    if cart_id == 0:
        cart_id = None

    allowed_types = {
        "application/pdf": (b"%PDF-", ".pdf"),
        "image/jpeg": (b"\xff\xd8\xff", ".jpg"),
        "image/png": (b"\x89PNG\r\n\x1a\n", ".png")
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail="Only PDF, JPEG and PNG files are allowed."
        )

    content = await file.read(MAX_PRESCRIPTION_SIZE + 1)

    if not content or len(content) > MAX_PRESCRIPTION_SIZE:
        raise HTTPException(
            status_code=400,
            detail="File is empty or exceeds the 5 MB limit."
        )

    signature, extension = allowed_types[file.content_type]

    if not content.startswith(signature):
        raise HTTPException(
            status_code=400,
            detail="File content does not match its declared type."
        )

    filename = f"{uuid.uuid4().hex}{extension}"
    file_path = PRESCRIPTION_STORAGE / filename

    try:
        file_path.write_bytes(content)

        result = submit_prescription(
            customer_id=customer_id,
            product_id=product_id,
            file_path=str(file_path),
            cart_id=cart_id
        )

        return result

    except ValueError as e:
        file_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(e))

    except Exception:
        file_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500,
            detail="Prescription upload failed."
        )

    finally:
        await file.close()


@app.get("/prescriptions/my-submissions")
def customer_prescription_history(
    customer_id: str = Depends(require_tracking_customer)
):

    result = get_customer_prescriptions(customer_id)

    submissions = result.get("submissions", [])

    allowed_fields = (
        "submission_id",
        "product_id",
        "cart_id",
        "verification_status",
        "submitted_at",
        "reviewed_at",
        "review_notes",
        "valid_until",
        "authorized_quantity",
        "used_quantity"
    )

    safe_submissions = [

        {
            field: submission.get(field)
            for field in allowed_fields
        }

        for submission in submissions

    ]

    return {
        "customer_id": customer_id,
        "total_submissions": len(safe_submissions),
        "submissions": safe_submissions
    }


from typing import Literal

class SavedAddressChange(BaseModel):
    action: Literal["add", "edit", "delete", "default"]
    address_id: int | None = None
    address: str | None = Field(default=None, max_length=500)
    label: str = Field(default="Home", pattern="^(Home|Work|Other)$")

@app.get("/user/api/addresses")
def my_addresses(customer_id: str = Depends(require_tracking_customer)):
    return addresses(customer_id)

@app.post("/user/api/addresses")
def change_my_addresses(data: SavedAddressChange, customer_id: str = Depends(require_tracking_customer)):
    from app.services.delivery_service import manage_address
    try:
        manage_address(customer_id, data.action, data.address_id, data.address, data.label)
    except ValueError as error:
        raise HTTPException(400, str(error))
    return addresses(customer_id)

@app.get("/user/api/profile")
def get_my_profile(
    customer_id: str = Depends(require_tracking_customer)
):

    conn = get_connection()

    try:

        customer = conn.execute("""
            SELECT customer_id,
                   full_name,
                   email,
                   phone,
                   address,
                   created_at
            FROM customers
            WHERE customer_id = ?
              AND role = 'CUSTOMER'
        """, (customer_id,)).fetchone()

        if customer is None:
            raise HTTPException(
                status_code=404,
                detail="Customer not found."
            )

        orders = conn.execute("""
            SELECT COUNT(*) AS total
            FROM orders
            WHERE customer_id = ?
        """, (customer_id,)).fetchone()

        prescriptions = conn.execute("""
            SELECT COUNT(*) AS total
            FROM prescription_submissions
            WHERE customer_id = ?
        """, (customer_id,)).fetchone()

        return {
            **dict(customer),
            "total_orders": orders["total"],
            "total_prescriptions": prescriptions["total"]
        }

    finally:
        conn.close()


@app.put("/user/api/profile")
def update_my_profile(
    data: CustomerProfileUpdate,
    customer_id: str = Depends(require_tracking_customer)
):

    full_name = data.full_name.strip()
    address = data.address.strip()
    phone = data.phone.strip()

    if len(full_name) < 2 or len(address) < 10:
        raise HTTPException(
            status_code=400,
            detail="Please provide valid profile details."
        )

    conn = get_connection()

    try:

        cursor = conn.execute("""
            UPDATE customers
            SET full_name = ?,
                phone = ?,
                address = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE customer_id = ?
              AND role = 'CUSTOMER'
        """, (
            full_name,
            phone,
            address,
            customer_id
        ))

        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=404,
                detail="Customer not found."
            )

        conn.commit()

        return {
            "message": "Profile updated successfully."
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()



@app.get("/user/profile", response_class=HTMLResponse)
def customer_profile_page(
    request: Request,
    customer_id: str = Depends(require_tracking_customer)
):

    return templates.TemplateResponse(
        request=request,
        name="user/profile.html",
        context={"customer_id": customer_id}
    )


@app.get("/user/upload-prescription", response_class=HTMLResponse)
def customer_prescription_page(
    request: Request,
    customer_id: str = Depends(require_tracking_customer)
):

    return templates.TemplateResponse(
        request=request,
        name="user/upload-prescription.html",
        context={"customer_id": customer_id}
    )



@app.get("/user/chat", response_class=HTMLResponse)
def customer_chat_page(
    request: Request,
    customer_id: str = Depends(require_tracking_customer)
):

    return templates.TemplateResponse(
        request=request,
        name="user/chat.html",
        context={
            "customer_id": customer_id
        }
    )


@app.get("/user/voice", response_class=HTMLResponse)
def customer_voice_page(
    request: Request,
    customer_id: str = Depends(require_tracking_customer)
):

    return templates.TemplateResponse(
        request=request,
        name="user/voice-assistant.html",
        context={
            "customer_id": customer_id
        }
    )




def require_conversation_session(request: Request) -> str:

    session_id = request.session.get("conversation_session_id")

    if not isinstance(session_id, str) or not session_id.strip():

        raise HTTPException(
            status_code=401,
            detail="Please log in again to start a new conversation."
        )

    return session_id


class PaymentResumeRequest(BaseModel):

    order_id: int = Field(gt=0)

    channel: ConversationChannel = "chat"


@app.post("/api/chat/payment/resume")
def resume_chat_payment(
    data: PaymentResumeRequest,
    response: Response,
    session_id: str = Depends(require_conversation_session),
    customer_id: str = Depends(require_tracking_customer)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return supervisor_agent.resume_payment(
            customer_id=customer_id,
            conversation_id=get_conversation_id(
                customer_id,
                session_id,
                data.channel
            ),
            order_id=data.order_id
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )





@app.get("/api/chat/history")
def get_customer_chat_history(
    channel: ConversationChannel = "chat",
    session_id: str = Depends(require_conversation_session),
    customer_id: str = Depends(require_tracking_customer)
):

    from fastapi.responses import JSONResponse

    result = supervisor_agent.get_chat_history(
        customer_id=customer_id,
        conversation_id=get_conversation_id(
            customer_id,
            session_id,
            channel
        )
    )

    return JSONResponse(
        content=result,
        headers={
            "Cache-Control": "no-store"
        }
    )



@app.post("/api/chat/reset", status_code=204)
def reset_customer_chat(
    channel: ConversationChannel = "chat",
    session_id: str = Depends(require_conversation_session),
    customer_id: str = Depends(require_tracking_customer),
):
    from app.agents.chat_agent import reset_chat_thread

    reset_chat_thread(customer_id, get_conversation_id(customer_id, session_id, channel))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@app.post("/api/chat", response_model=ChatResponse)
def chat_with_agent(
    data: ChatRequest,
    channel: ConversationChannel = "chat",
    session_id: str = Depends(require_conversation_session),
    customer_id: str = Depends(require_tracking_customer)
):

    try:

        result = supervisor_agent.process_message(
            message=data.message,
            source=data.source,
            customer_id=customer_id,
            conversation_id=get_conversation_id(
                customer_id,
                session_id,
                channel
            )
        )

        return ChatResponse(**result)

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )



@app.post("/api/voice/transcribe")
async def transcribe_voice(
    audio: UploadFile = File(...),
    language: str = Form("en"),
    customer_id: str = Depends(require_tracking_customer)
):

    allowed_types = {
        "audio/webm",
        "audio/ogg",
        "audio/wav",
        "audio/x-wav",
        "audio/mp4",
        "audio/mpeg"
    }

    try:

        content_type = (
            audio.content_type or ""
        ).split(";")[0].strip().lower()

        if content_type not in allowed_types:

            raise HTTPException(
                status_code=415,
                detail="Unsupported audio format."
            )

        audio_bytes = await audio.read(
            MAX_AUDIO_SIZE + 1
        )

        if len(audio_bytes) > MAX_AUDIO_SIZE:

            raise HTTPException(
                status_code=413,
                detail="Audio exceeds the 5 MB limit."
            )

        result = await run_in_threadpool(
            transcribe_audio,
            audio_bytes,
            language
        )

        return {
            "status": (
                "SUCCESS"
                if result["text"]
                else "NO_SPEECH"
            ),
            **result
        }

    except HTTPException:
        raise

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    except Exception:

        import logging

        logging.getLogger(__name__).warning("Voice transcription failed")

        raise HTTPException(
            status_code=422,
            detail="Unable to process the audio recording."
        )

    finally:

        await audio.close()


# ==========================================
# PHARMACIST DASHBOARD
# ==========================================

@app.get("/pharmacist/dashboard", response_class=HTMLResponse)
def pharmacist_dashboard(request: Request):

    customer_id = request.session.get("customer_id")

    if not customer_id:
        return RedirectResponse(
            url="/pharmacist/login",
            status_code=303
        )

    require_pharmacist(request)

    return templates.TemplateResponse(
        request=request,
        name="pharmacist/dashboard.html",
        context={},
        headers={"Cache-Control": "no-store"}
    )


@app.get("/pharmacist/api/statistics")
def pharmacist_statistics(
    response: Response,
    pharmacist_id: str = Depends(require_pharmacist)
):

    response.headers["Cache-Control"] = "no-store"

    return get_pharmacist_statistics()


@app.get("/pharmacist/api/prescriptions")
def pharmacist_prescriptions(
    response: Response,
    status: str = "PENDING",
    pharmacist_id: str = Depends(require_pharmacist)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        prescriptions = get_pharmacist_prescriptions(status)

        return {
            "total": len(prescriptions),
            "prescriptions": prescriptions
        }

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@app.post("/pharmacist/prescriptions/{submission_id}/ocr")
def pharmacist_prescription_ocr(submission_id: int, _: str = Depends(require_pharmacist)):
    from app.services.prescription_ocr_service import extract_prescription_text

    try:
        path, media_type = get_prescription_document(submission_id)
        result = extract_prescription_text(path, media_type)
    except FileNotFoundError as error:
        raise HTTPException(404, "Prescription document not found.") from error
    except PermissionError as error:
        raise HTTPException(403, "Document access denied.") from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    return JSONResponse(result, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@app.get("/pharmacist/prescriptions/{submission_id}/document")
def pharmacist_prescription_document(
    submission_id: int,
    pharmacist_id: str = Depends(require_pharmacist)
):

    try:

        file_path, media_type = get_prescription_document(
            submission_id
        )

        return FileResponse(
            path=file_path,
            media_type=media_type,
            filename=file_path.name,
            content_disposition_type="inline",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
                "Referrer-Policy": "no-referrer"
            }
        )

    except FileNotFoundError:

        raise HTTPException(
            status_code=404,
            detail="Prescription document not found."
        )

    except PermissionError:

        raise HTTPException(
            status_code=403,
            detail="Document access denied."
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


# ==========================================
# ADMIN PORTAL
# ==========================================

def require_admin(request: Request):
    return require_staff(request, "ADMIN")


@app.get("/admin/dashboard", response_class=HTMLResponse)
def admin_dashboard(request: Request):

    if not request.session.get("customer_id"):

        return RedirectResponse(
            url="/admin/login",
            status_code=303
        )

    require_admin(request)

    return templates.TemplateResponse(
        request=request,
        name="admin/dashboard.html",
        context={},
        headers={"Cache-Control": "no-store"}
    )



@app.get("/admin/api/agent-activity")
def admin_agent_activity(
    response: Response,
    agent_name: str = "ALL",
    status: str = "ALL",
    limit: int = 50,
    offset: int = 0,
    admin_id=Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return get_agent_activity(
            agent_name=agent_name,
            status=status,
            limit=limit,
            offset=offset
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@app.get("/admin/api/agent-activity/statistics")
def admin_agent_statistics(
    response: Response,
    admin_id=Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_agent_statistics()


@app.get("/admin/api/dashboard")
def admin_dashboard_api(
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_admin_dashboard()


# ==========================================
# ADMIN INVENTORY MANAGEMENT
# ==========================================

class InventoryAdjustmentRequest(BaseModel):

    adjustment_type: Literal["RESTOCK", "CORRECTION"]

    quantity: int = Field(
        ge=0,
        le=2147483647,
        strict=True
    )

    reason: str = Field(
        min_length=5,
        max_length=500
    )


class PurchaseCostRequest(BaseModel):

    unit_cost_paise: int = Field(
        ge=0,
        le=100000000,
        strict=True
    )


@app.get("/admin/api/inventory")
def admin_inventory(
    response: Response,
    search: str = "",
    stock_filter: str = "ALL",
    limit: int = 50,
    offset: int = 0,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return get_admin_inventory(
            search=search,
            stock_filter=stock_filter,
            limit=limit,
            offset=offset
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@app.post("/admin/api/inventory/{product_id}/adjust")
def admin_adjust_inventory(
    product_id: int,
    data: InventoryAdjustmentRequest,
    admin_id: str = Depends(require_admin)
):

    try:

        return adjust_inventory(
            product_id=product_id,
            admin_id=admin_id,
            adjustment_type=data.adjustment_type,
            quantity=data.quantity,
            reason=data.reason
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@app.get("/admin/api/inventory/{product_id}/history")
def admin_inventory_history(
    product_id: int,
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return {
        "product_id": product_id,
        "adjustments": get_inventory_adjustments(product_id)
    }


@app.put("/admin/api/inventory/{product_id}/purchase-cost")
def admin_purchase_cost(
    product_id: int,
    data: PurchaseCostRequest,
    admin_id: str = Depends(require_admin)
):

    try:

        return update_purchase_cost(
            product_id=product_id,
            admin_id=admin_id,
            unit_cost_paise=data.unit_cost_paise
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )



# ==========================================
# INVENTORY INTELLIGENCE
# ==========================================

@app.get("/admin/api/inventory-intelligence")
def admin_inventory_intelligence(
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_inventory_intelligence()


@app.post("/admin/api/inventory-intelligence/run")
def admin_run_inventory_intelligence(
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return inventory_intelligence_agent.run_cycle()


@app.post(
    "/admin/api/restocking/{proposal_id}/approve"
)
def admin_approve_restock(
    proposal_id: int,
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return apply_restock_proposal(
            proposal_id,
            admin_id
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=409,
            detail=str(error)
        )


@app.post(
    "/admin/api/restocking/{proposal_id}/reject"
)
def admin_reject_restock(
    proposal_id: int,
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return reject_restock_proposal(
            proposal_id,
            admin_id
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=409,
            detail=str(error)
        )

# ==========================================
# ADMIN ORDER MANAGEMENT
# ==========================================

class AdminOrderStatusRequest(BaseModel):

    new_status: Literal[
        "PACKED",
        "DISPATCHED",
        "DELIVERED",
        "COMPLETED"
    ]

    notes: str = Field(
        min_length=5,
        max_length=500
    )


@app.get("/admin/api/orders")
def admin_orders(
    response: Response,
    search: str = "",
    status: str = "ALL",
    limit: int = 20,
    offset: int = 0,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_admin_orders(
        search=search,
        status=status,
        limit=limit,
        offset=offset
    )


@app.get("/admin/api/orders/{order_id}")
def admin_order_details(
    order_id: int,
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return get_admin_order_details(order_id)

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@app.patch("/admin/api/orders/{order_id}/status")
def admin_order_status(
    order_id: int,
    data: AdminOrderStatusRequest,
    admin_id: str = Depends(require_admin)
):

    try:

        return update_admin_order_status(
            order_id=order_id,
            admin_id=admin_id,
            new_status=data.new_status,
            notes=data.notes
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=409,
            detail=str(error)
        )


# ==========================================
# FINANCIAL MANAGEMENT
# ==========================================

class ExpenseCreateRequest(BaseModel):

    category: str

    description: str = Field(
        min_length=5,
        max_length=500
    )

    amount_paise: int = Field(
        gt=0,
        strict=True,
        le=100000000000
    )

    expense_date: str


class ExpenseVoidRequest(BaseModel):

    reason: str = Field(
        min_length=5,
        max_length=500
    )


@app.get("/admin/api/financials")
def admin_financial_summary(
    response: Response,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_financial_summary()


@app.get("/admin/api/expenses")
def admin_expenses(
    response: Response,
    limit: int = 50,
    offset: int = 0,
    admin_id: str = Depends(require_admin)
):

    response.headers["Cache-Control"] = "no-store"

    return get_expenses(limit, offset)


@app.post("/admin/api/expenses")
def admin_create_expense(
    data: ExpenseCreateRequest,
    admin_id: str = Depends(require_admin)
):

    try:

        return add_expense(
            admin_id=admin_id,
            category=data.category,
            description=data.description,
            amount_paise=data.amount_paise,
            expense_date=data.expense_date
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


@app.patch("/admin/api/expenses/{expense_id}/void")
def admin_void_expense(
    expense_id: int,
    data: ExpenseVoidRequest,
    admin_id: str = Depends(require_admin)
):

    try:

        return void_expense(
            expense_id=expense_id,
            admin_id=admin_id,
            reason=data.reason
        )

    except PermissionError as error:

        raise HTTPException(
            status_code=403,
            detail=str(error)
        )

    except ValueError as error:

        raise HTTPException(
            status_code=409,
            detail=str(error)
        )

# ==========================================
# CUSTOMER ORDER TRACKING
# ==========================================


@app.get("/user/api/orders")
def customer_tracking_orders(
    response: Response,
    limit: int = 20,
    offset: int = 0,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    return get_customer_tracking_orders(
        customer_id=customer_id,
        limit=limit,
        offset=offset
    )


@app.get("/user/api/orders/{order_id}")
def customer_tracking_details(
    order_id: int,
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    try:

        return get_customer_order_tracking(
            customer_id=customer_id,
            order_id=order_id
        )

    except ValueError as error:

        raise HTTPException(
            status_code=404,
            detail=str(error)
        )


@app.get("/user/api/orders/{order_id}/invoice")
def download_customer_invoice(
    order_id: int,
    customer_id: str = Depends(require_tracking_customer)
):

    conn = get_connection()

    try:

        invoice = conn.execute("""
            SELECT
                i.invoice_number,
                i.pdf_path,
                o.order_status

            FROM invoices i

            JOIN orders o
                ON o.order_id = i.order_id

            WHERE i.order_id = ?
              AND o.customer_id = ?
              AND i.customer_id = o.customer_id

              AND EXISTS (
                  SELECT 1
                  FROM payment_transactions pt
                  WHERE pt.order_id = o.order_id
                    AND pt.payment_status = 'SUCCESS'
              )

              AND NOT EXISTS (
                  SELECT 1
                  FROM refunds r
                  WHERE r.order_id = o.order_id
              )

        """, (
            order_id,
            customer_id
        )).fetchone()

    finally:

        conn.close()

    if (
        not invoice
        or invoice["order_status"] not in INVOICE_ELIGIBLE_STATUSES
        or not invoice["pdf_path"]
    ):

        raise HTTPException(
            status_code=404,
            detail="Invoice not available."
        )

    pdf_path = Path(invoice["pdf_path"]).resolve()

    expected_path = (
        INVOICE_DIR / f"PA-{order_id:06d}.pdf"
    ).resolve()

    if (
        pdf_path != expected_path
        or not pdf_path.is_relative_to(INVOICE_DIR.resolve())
        or not pdf_path.is_file()
    ):

        raise HTTPException(
            status_code=404,
            detail="Invoice file unavailable."
        )

    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=f"PA-{order_id:06d}.pdf",
        headers={
            "Cache-Control": "private, no-store"
        }
    )



# ==========================================
# CUSTOMER INTELLIGENCE APIs
# ==========================================


class RefillPreferenceRequest(BaseModel):

    reminders_enabled: bool = Field(strict=True)

    reminder_days_before: int = Field(
        default=3,
        strict=True,
        ge=0,
        le=30
    )


@app.get("/user/api/refill/predictions")
def customer_refill_predictions(
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    return refill_agent.analyze_customer(
        customer_id
    )


@app.get("/user/api/refill/recommendations")
def customer_reorder_recommendations(
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    return reorder_agent.analyze_customer(
        customer_id
    )


@app.get("/user/api/refill/preferences")
def customer_refill_preferences(
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    return get_reminder_preferences(
        customer_id
    )


@app.put("/user/api/refill/preferences")
def save_customer_refill_preferences(
    data: RefillPreferenceRequest,
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    return update_reminder_preferences(
        customer_id=customer_id,
        enabled=data.reminders_enabled,
        days_before=data.reminder_days_before
    )


@app.get("/user/api/refill/reminders")
def customer_refill_reminders(
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    reminders = get_customer_reminders(
        customer_id
    )

    return {
        "total": len(reminders),
        "reminders": reminders
    }


@app.post("/user/api/refill/reminders/{reminder_id}/dismiss")
def dismiss_customer_refill_reminder(
    reminder_id: int,
    response: Response,
    customer_id: str = Depends(
        require_tracking_customer
    )
):

    response.headers["Cache-Control"] = "no-store"

    if not 0 < reminder_id <= 9223372036854775807:

        raise HTTPException(
            status_code=400,
            detail="Invalid reminder ID."
        )

    dismissed = dismiss_reminder(
        customer_id,
        reminder_id
    )

    if not dismissed:

        raise HTTPException(
            status_code=404,
            detail="Reminder not found."
        )

    return {
        "message": "Reminder dismissed successfully."
    }

app.router.routes.extend(staff_router.routes)


@app.get("/admin/api/recovery")
def admin_recovery_overview(_: str = Depends(require_admin)):
    from app.services.recovery_service import recovery_overview

    return {**recovery_overview(), "worker": recovery_worker_health()}


@app.get("/admin/api/recovery/{job_id}/history")
def admin_recovery_history(job_id: int, _: str = Depends(require_admin)):
    from app.services.recovery_service import job_history

    return {"events": job_history(job_id)}


@app.post("/admin/api/recovery/{job_id}/{action}")
def admin_recovery_action(
    job_id: int,
    action: Literal["retry", "cancel", "acknowledge"],
    _: str = Depends(require_admin),
):
    from app.services.recovery_service import update_job

    if not update_job(job_id, action):
        raise HTTPException(409, "This recovery action is unavailable in the current state.")
    return {"message": "Recovery job updated."}


class RestockControl(BaseModel):
    enabled: bool


@app.get("/admin/api/restocking-diagnostics")
def admin_restocking_diagnostics(after: int = 0, _: str = Depends(require_admin)):
    from app.services.restocking_service import restocking_diagnostics

    return restocking_diagnostics(after=after)


@app.put("/admin/api/restocking-control")
def admin_restocking_control(data: RestockControl, admin_id: str = Depends(require_admin)):
    from app.services.restocking_service import set_automatic_restocking

    try:
        return set_automatic_restocking(admin_id, data.enabled)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@app.get("/admin/api/backups")
def admin_backup_history(_: str = Depends(require_admin)):
    from app.services.managed_backup_service import list_backups

    return {"backups": list_backups()}


@app.post("/admin/api/backups", status_code=201)
def admin_create_backup(admin_id: str = Depends(require_admin)):
    from app.services.managed_backup_service import create_backup

    try:
        return create_backup(admin_id)
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as error:
        raise HTTPException(503, "Could not create a verified database backup.") from error

@app.get("/admin/api/worker-health")
def admin_worker_health(_: str = Depends(require_admin)):
    from app.services.worker_health_service import worker_health

    return {"workers": worker_health()}

@app.get("/admin/api/agent-traces")
def admin_agent_traces(correlation_id: uuid.UUID | None = None, _: str = Depends(require_admin)):
    from app.services.agent_trace_service import agent_traces

    return {"spans": agent_traces(str(correlation_id) if correlation_id else None)}

class InventoryBatchInput(BaseModel):
    batch_number: str = Field(min_length=1, max_length=80)
    expiry_date: date
    manufactured_on: date | None = None
    received_on: date
    supplier_reference: str | None = Field(default=None, max_length=120)
    quantity: int = Field(gt=0, le=1_000_000)


class InventoryBatchReceipt(BaseModel):
    batches: list[InventoryBatchInput] = Field(min_length=1, max_length=100)


@app.get("/admin/api/inventory/{product_id}/batches")
def admin_inventory_batches(
    product_id: int, alert_days: int = 30, _: str = Depends(require_admin),
):
    from app.services.inventory_batch_service import list_batches

    if alert_days not in {30, 60, 90}:
        raise HTTPException(422, "Choose 30, 60, or 90 days.")
    return {"batches": list_batches(product_id, alert_days)}


@app.post("/admin/api/inventory/{product_id}/batches", status_code=201)
def admin_receive_batches(product_id: int, data: InventoryBatchReceipt, admin: str = Depends(require_admin)):
    from app.services.inventory_batch_service import receive_batches

    try:
        receive_batches(product_id, data.batches, admin)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except sqlite3.IntegrityError as error:
        raise HTTPException(409, "Batch number is already registered or the batch is invalid.") from error
    return {"message": "Batch inventory recorded."}


@app.post("/admin/api/batches/{batch_id}/quarantine")
def admin_quarantine_batch(batch_id: int, admin: str = Depends(require_admin)):
    from app.services.inventory_batch_service import quarantine_batch

    if not quarantine_batch(batch_id, admin):
        raise HTTPException(409, "This batch is unavailable or already quarantined.")
    return {"message": "Batch quarantined."}


@app.get("/admin/api/batches/{batch_id}/movements")
def admin_batch_movements(batch_id: int, _: str = Depends(require_admin)):
    from app.services.inventory_batch_service import batch_movements

    return {"movements": batch_movements(batch_id)}

@app.get("/user/api/notifications")
def user_notifications(before: int | None = None, customer_id: str = Depends(require_tracking_customer)):
    from app.services.notification_service import notification_inbox

    return JSONResponse(notification_inbox(customer_id, before), headers={"Cache-Control": "no-store"})


@app.post("/user/api/notifications/read")
def user_mark_notifications_read(
    notification_id: int | None = None, customer_id: str = Depends(require_tracking_customer),
):
    from app.services.notification_service import mark_inbox_read

    if not mark_inbox_read(customer_id, notification_id):
        raise HTTPException(404, "Notification not found.")
    return {"message": "Notifications marked read."}

@app.get("/user/api/stock-alerts")
def user_stock_alerts(customer_id: str = Depends(require_tracking_customer)):
    from app.services.stock_alert_service import list_alerts

    return JSONResponse({"alerts": list_alerts(customer_id)}, headers={"Cache-Control": "no-store"})


@app.post("/user/api/stock-alerts/{product_id}", status_code=201)
def user_subscribe_to_stock(product_id: int, customer_id: str = Depends(require_tracking_customer)):
    from app.services.stock_alert_service import subscribe

    try:
        subscribe(customer_id, product_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"message": "Stock alert saved. Check your dashboard for updates."}


@app.patch("/user/api/stock-alerts/{alert_id}/{action}")
def user_update_stock_alert(
    alert_id: int, action: Literal["read", "cancel"], customer_id: str = Depends(require_tracking_customer),
):
    from app.services.stock_alert_service import update_alert

    if not update_alert(customer_id, alert_id, action):
        raise HTTPException(404, "Stock alert not found.")
    return {"message": "Stock alert updated."}

@app.get("/admin/api/operations-analytics")
def admin_operations_analytics(
    start: date | None = None,
    end: date | None = None,
    order_status: str | None = None,
    category: str | None = None,
    inventory_state: Literal["AVAILABLE", "LOW_STOCK", "OUT_OF_STOCK", "UNKNOWN"] | None = None,
    agent_status: Literal["SUCCESS", "FAILED", "SKIPPED", "REVIEW_REQUIRED"] | None = None,
    worker_status: Literal["running", "stopped"] | None = None,
    _: str = Depends(require_admin),
):
    from app.services.admin_service import operational_analytics

    if start and end and start > end:
        raise HTTPException(422, "Start date must be on or before the end date.")
    return operational_analytics(
        start.isoformat() if start else None, end.isoformat() if end else None,
        order_status, category, inventory_state, agent_status, worker_status,
    )
