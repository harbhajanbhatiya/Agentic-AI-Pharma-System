from contextlib import closing
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, EmailStr, Field
from typing import Literal

from app.database.db import get_connection
from app.services.auth_service import authenticate_customer, hash_password, get_customer_role


router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
StaffRole = Literal["admin", "pharmacist"]


def require_staff(request: Request, role: str) -> str:
    customer_id = request.session.get("customer_id")
    if not customer_id:
        raise HTTPException(401, "Authentication required.")
    token = request.session.get("staff_token")
    if not token:
        raise HTTPException(403, f"{role.title()} authorization required.")
    with closing(get_connection()) as conn:
        active = conn.execute("""
            SELECT 1 FROM staff_sessions
            WHERE token_hash = ? AND customer_id = ? AND expires_at > CURRENT_TIMESTAMP
        """, (invitation_hash(token), customer_id)).fetchone()
    if not active or get_customer_role(customer_id) != role:
        raise HTTPException(403, f"{role.title()} authorization required.")
    return customer_id


def admin_id(request: Request) -> str:
    return require_staff(request, "ADMIN")


class StaffLogin(BaseModel):
    identifier: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class StaffRegistration(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    confirm_password: str = Field(max_length=128)
    username: str | None = Field(default=None, pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{2,31}$")
    invitation: str | None = Field(default=None, max_length=128)
    phone: str = Field(default="", max_length=24)
    licence_number: str = Field(default="", max_length=80)
    qualification: str = Field(default="", max_length=200)


class StaffDecision(BaseModel):
    status: Literal["APPROVED", "REJECTED", "DEACTIVATED"]


def invitation_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


@router.get("/{role}/login")
@router.get("/{role}/register")
def staff_page(role: StaffRole, request: Request):
    register = request.url.path.endswith("/register")
    template = "admin/login.html" if role == "admin" and not register else "staff-auth.html"
    return templates.TemplateResponse(
        request=request, name=template,
        context={"role": role, "register": register},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/{role}/auth/login")
def staff_login(role: StaffRole, data: StaffLogin, request: Request):
    identifier = data.identifier.strip().lower()
    if role == "admin" and "@" not in identifier:
        with closing(get_connection()) as conn:
            account = conn.execute("""
                SELECT c.email FROM staff_registrations s JOIN customers c USING(customer_id)
                WHERE s.username = ? COLLATE NOCASE AND c.role = 'ADMIN'
            """, (identifier,)).fetchone()
        identifier = account["email"] if account else ""
    account = authenticate_customer(identifier, data.password)
    if not account or account["role"] != role.upper():
        raise HTTPException(401, "Invalid login or password.")
    if get_customer_role(account["customer_id"]) != role.upper():
        raise HTTPException(403, "This registration is awaiting approval or has been disabled.")
    start_staff_session(request, account)
    return {"message": "Login successful.", "redirect": f"/{role}/dashboard"}


def revoke_staff_session(request: Request) -> None:
    token = request.session.get("staff_token")
    if token:
        with closing(get_connection()) as conn, conn:
            conn.execute("DELETE FROM staff_sessions WHERE token_hash = ?", (invitation_hash(token),))


def start_staff_session(request: Request, account: dict) -> None:
    revoke_staff_session(request)
    token = token_urlsafe(32)
    with closing(get_connection()) as conn, conn:
        conn.execute("DELETE FROM staff_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
        conn.execute("""
            INSERT INTO staff_sessions (token_hash, customer_id, expires_at)
            VALUES (?, ?, datetime('now', '+8 hours'))
        """, (invitation_hash(token), account["customer_id"]))
    request.session.clear()
    request.session.update(customer_id=account["customer_id"], role=account["role"], staff_token=token)


@router.post("/admin/api/invitations", status_code=201)
def create_invitation(email: EmailStr, administrator: str = Depends(admin_id)):
    token = token_urlsafe(32)
    with closing(get_connection()) as conn, conn:
        conn.execute("""
            INSERT INTO admin_invitations (token_hash, email, created_by, expires_at)
            VALUES (?, ?, ?, datetime('now', '+24 hours'))
        """, (invitation_hash(token), email.lower(), administrator))
    return {"invitation": token, "expires_in_hours": 24}


@router.post("/{role}/auth/register", status_code=201)
def staff_register(role: StaffRole, data: StaffRegistration):
    if data.password != data.confirm_password:
        raise HTTPException(422, "Passwords do not match.")
    name = data.full_name.strip()
    if len(name) < 2:
        raise HTTPException(422, "Enter your full name.")
    phone, licence, qualification = (
        data.phone.strip(), data.licence_number.strip(), data.qualification.strip()
    )
    if role == "pharmacist" and (
        not phone.removeprefix("+").isdigit()
        or not 7 <= len(phone.removeprefix("+")) <= 15
        or not licence or not qualification
    ):
        raise HTTPException(422, "Enter a valid phone number, licence number and qualification.")
    if role == "admin" and (not data.username or not data.invitation):
        raise HTTPException(403, "An administrator invitation and username are required.")
    email = data.email.lower()
    customer_id = uuid4().hex
    password_hash = hash_password(data.password)
    status = "APPROVED" if role == "admin" else "PENDING"
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if role == "admin":
            redeemed = conn.execute("""
                UPDATE admin_invitations SET used_at = CURRENT_TIMESTAMP
                WHERE token_hash = ? AND email = ? AND used_at IS NULL
                  AND expires_at > CURRENT_TIMESTAMP
            """, (invitation_hash(data.invitation), email))
            if redeemed.rowcount != 1:
                raise HTTPException(403, "The invitation is invalid, expired or already used.")
        if conn.execute("SELECT 1 FROM customers WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
            raise HTTPException(409, "That email is already registered.")
        if conn.execute("""
            SELECT 1 FROM staff_registrations
            WHERE username = ? COLLATE NOCASE OR licence_number = ? COLLATE NOCASE
        """, (data.username if role == "admin" else None, licence if role == "pharmacist" else None)).fetchone():
            raise HTTPException(409, "The username or licence number is already registered.")
        conn.execute("""
            INSERT INTO customers (customer_id, full_name, email, phone, password_hash, role)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (customer_id, name, email, phone, password_hash, role.upper()))
        conn.execute("""
            INSERT INTO staff_registrations (customer_id, username, licence_number, qualification, status)
            VALUES (?, ?, ?, ?, ?)
        """, (customer_id, data.username if role == "admin" else None,
              licence if role == "pharmacist" else None,
              qualification if role == "pharmacist" else None, status))
    message = "Registration complete. You can now sign in." if role == "admin" else "Registration submitted for administrator review."
    return {"message": message, "status": status}


@router.get("/admin/api/pharmacist-registrations")
def pharmacist_registrations(_: str = Depends(admin_id)):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT c.customer_id, c.full_name, c.email, c.phone, c.created_at,
                   s.licence_number, s.qualification, COALESCE(s.status, 'APPROVED') AS status, s.reviewed_at
            FROM customers c LEFT JOIN staff_registrations s USING(customer_id)
            WHERE c.role = 'PHARMACIST' ORDER BY c.created_at DESC
        """)]


@router.patch("/admin/api/pharmacist-registrations/{customer_id}")
def review_registration(customer_id: str, data: StaffDecision, administrator: str = Depends(admin_id)):
    previous = {"APPROVED": "PENDING", "REJECTED": "PENDING", "DEACTIVATED": "APPROVED"}
    with closing(get_connection()) as conn, conn:
        if data.status == "DEACTIVATED":
            conn.execute("""
                INSERT INTO staff_registrations (customer_id, status)
                SELECT customer_id, 'APPROVED' FROM customers
                WHERE role = 'PHARMACIST' AND customer_id = ?
                ON CONFLICT (customer_id) DO NOTHING
            """, (customer_id,))
        result = conn.execute("""
            UPDATE staff_registrations SET status = ?, reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP
            WHERE customer_id = ? AND status = ?
              AND customer_id IN (SELECT customer_id FROM customers WHERE role = 'PHARMACIST')
        """, (data.status, administrator, customer_id, previous[data.status]))
        if result.rowcount != 1:
            raise HTTPException(409, "The registration is unavailable or its status has changed.")
        if data.status == "DEACTIVATED":
            conn.execute("DELETE FROM staff_sessions WHERE customer_id = ?", (customer_id,))
    return {"message": "Registration updated.", "status": data.status}
