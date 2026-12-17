import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.database import db
from app.main import app
from app.services.auth_service import hash_password


class StaffTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = patch.object(db, "DB_PATH", Path(self.directory.name) / "staff.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        self.password = "Test-fixture!1234"
        with closing(db.get_connection()) as conn, conn:
            conn.executemany("""
                INSERT INTO customers (customer_id, full_name, email, phone, password_hash, role)
                VALUES (?, ?, ?, '', ?, ?)
            """, [
                ("ADMIN-1", "Existing Administrator", "admin@example.org", hash_password(self.password), "ADMIN"),
                ("CUSTOMER-1", "Existing Customer", "customer@example.org", hash_password(self.password), "CUSTOMER"),
            ])
        self.admin = TestClient(app)
        self.staff = TestClient(app)
        self.customer = TestClient(app)
        for client in (self.admin, self.staff, self.customer):
            self.addCleanup(client.close)
        self.assertEqual(self.login(self.admin, "admin", "admin@example.org").status_code, 200)

    def login(self, client, role, identifier, password=None):
        return client.post(f"/{role}/auth/login", json={
            "identifier": identifier, "password": password or self.password,
        })

    def pharmacist(self, email="pharmacist@example.org", licence="REG-123"):
        return {
            "full_name": "Test Pharmacist", "email": email, "phone": "+919111222333",
            "password": self.password, "confirm_password": self.password,
            "licence_number": licence, "qualification": "Test pharmacy degree",
        }

    def test_invitation_is_required_email_bound_single_use_and_case_insensitive(self):
        details = {**self.pharmacist("new-admin@example.org"), "username": "New.Admin"}
        route = "/admin/auth/register"
        self.assertEqual(self.staff.post(route, json=details).status_code, 403)
        self.assertEqual(self.staff.post("/admin/api/invitations", params={"email": details["email"]}).status_code, 401)
        invitation = self.admin.post("/admin/api/invitations", params={"email": details["email"]}).json()["invitation"]
        details["invitation"] = invitation
        self.assertEqual(self.staff.post(route, json={**details, "email": "other@example.org"}).status_code, 403)
        self.assertEqual(self.staff.post(route, json=details).status_code, 201)
        self.assertEqual(self.staff.post(route, json=details).status_code, 403)
        self.assertEqual(self.login(self.staff, "admin", "NEW.ADMIN", "wrong password").status_code, 401)
        self.assertEqual(self.login(self.staff, "admin", "NEW.ADMIN").json()["redirect"], "/admin/dashboard")
        self.assertEqual(self.staff.get("/admin/dashboard").status_code, 200)

    def test_pharmacist_approval_and_deactivation_revoke_access(self):
        route = "/pharmacist/auth/register"
        details = self.pharmacist()
        self.assertEqual(self.staff.post(route, json=details).json()["status"], "PENDING")
        self.assertEqual(self.staff.post(route, json=details).status_code, 409)
        self.assertEqual(self.staff.post(route, json={**details, "email": "other@example.org"}).status_code, 409)
        self.assertEqual(self.login(self.staff, "pharmacist", details["email"]).status_code, 403)
        self.assertEqual(self.staff.post("/auth/login", json={"email": details["email"], "password": self.password}).status_code, 403)
        self.assertEqual(self.staff.get("/pharmacist/api/statistics").status_code, 401)
        queue = self.admin.get("/admin/api/pharmacist-registrations").json()
        review = "/admin/api/pharmacist-registrations/" + queue[0]["customer_id"]
        self.assertEqual(self.admin.patch(review, json={"status": "APPROVED"}).status_code, 200)
        self.assertEqual(self.login(self.staff, "pharmacist", details["email"]).status_code, 200)
        self.assertEqual(self.staff.get("/pharmacist/dashboard").status_code, 200)
        self.assertEqual(self.staff.get("/admin/api/pharmacist-registrations").status_code, 403)
        self.assertEqual(self.staff.get("/user/api/cart/summary").status_code, 403)
        self.assertEqual(self.admin.patch(review, json={"status": "DEACTIVATED"}).status_code, 200)
        self.assertEqual(self.staff.get("/pharmacist/api/statistics").status_code, 403)

    def test_rejection_password_validation_and_customer_isolation(self):
        route = "/pharmacist/auth/register"
        details = self.pharmacist()
        self.assertEqual(self.staff.post(route, json={**details, "password": "short"}).status_code, 422)
        self.assertEqual(self.staff.post(route, json={**details, "confirm_password": "different!"}).status_code, 422)
        self.assertEqual(self.staff.post(route, json=details).status_code, 201)
        row = self.admin.get("/admin/api/pharmacist-registrations").json()[0]
        self.assertEqual(self.admin.patch(
            "/admin/api/pharmacist-registrations/" + row["customer_id"],
            json={"status": "REJECTED"},
        ).status_code, 200)
        self.assertEqual(self.login(self.staff, "pharmacist", details["email"]).status_code, 403)
        self.assertEqual(self.customer.post("/auth/login", json={
            "email": "customer@example.org", "password": self.password,
        }).status_code, 200)
        self.assertEqual(self.customer.get("/admin/api/pharmacist-registrations").status_code, 403)
        self.assertEqual(self.customer.get("/pharmacist/api/statistics").status_code, 403)
        self.assertEqual(self.customer.get("/user/api/cart/summary").status_code, 200)

    def test_staff_logout_revokes_copied_cookie(self):
        cookie = self.admin.cookies.get("session")
        self.assertEqual(self.admin.post("/auth/logout").status_code, 200)
        self.staff.cookies.set("session", cookie)
        self.assertEqual(self.staff.get("/admin/api/pharmacist-registrations").status_code, 403)


if __name__ == "__main__":
    unittest.main()
