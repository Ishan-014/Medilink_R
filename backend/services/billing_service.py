"""Invoices and payments. Payments use Razorpay in TEST MODE only: no real money moves.

Rules that keep payments correct:
* the amount always comes from the invoice in the database, never from the browser;
* a payment counts only if Razorpay's signature is right and Razorpay itself confirms it;
* an invoice can become paid once. A second payment is marked "extra" for a person to refund.
"""

import hashlib
import hmac
import json
import os
import uuid
from typing import Any

import httpx

from backend.db import audit, connect, execute, fetch_all, fetch_one

RAZORPAY = "https://api.razorpay.com/v1"
MAX_PAISE = 10_000_000          # 1 lakh rupees


class PaymentError(Exception):
    pass


# ------------------------------------------------------------ settings

def keys() -> tuple[str, str] | None:
    key, secret = os.getenv("RAZORPAY_KEY_ID", "").strip(), os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    return (key, secret) if key and secret else None


def mode() -> str:
    """razorpay-test, simulator, refused (a live key) or off."""
    pair = keys()
    if pair:
        return "razorpay-test" if pair[0].startswith("rzp_test_") else "refused"
    return "simulator" if os.getenv("MEDILINK_DEMO_PAYMENTS") == "1" else "off"


def _api(method: str, path: str, body: dict | None = None) -> dict:
    try:
        r = httpx.request(method, RAZORPAY + path, auth=keys(), json=body, timeout=15)
    except httpx.HTTPError:
        raise PaymentError("Razorpay could not be reached.")
    if r.status_code == 401:
        raise PaymentError("Razorpay refused the test keys. Check them in .env.")
    if r.status_code >= 400:
        raise PaymentError("Razorpay refused the request.")
    return r.json()


# ------------------------------------------------------------ invoices

INVOICE = ("SELECT i.id AS invoice_id, i.patient_id, p.name AS patient_name, i.description, i.amount_paise, "
           "round(i.amount_paise / 100.0, 2)::float AS amount_inr, i.status, i.created_by, i.created_at::text, "
           "i.paid_at::text, (SELECT count(*) FROM payments x WHERE x.invoice_id = i.id AND x.status = 'extra') AS extra_payments "
           "FROM invoices i LEFT JOIN patients p ON p.id = i.patient_id ")


def list_invoices(patient_id: str | None = None) -> list[dict[str, Any]]:
    return fetch_all(INVOICE + "WHERE (%(p)s::text IS NULL OR i.patient_id = %(p)s::text) ORDER BY i.id DESC LIMIT 100",
                     {"p": patient_id})


def get_invoice(invoice_id: int) -> dict[str, Any] | None:
    return fetch_one(INVOICE + "WHERE i.id = %s", (invoice_id,))


def balance(patient_id: str) -> dict[str, Any]:
    row = fetch_one("SELECT count(*) AS unpaid, COALESCE(sum(amount_paise), 0)::bigint AS paise FROM invoices "
                    "WHERE patient_id = %s AND status = 'unpaid'", (patient_id,))
    return {"patient_id": patient_id, "unpaid_invoices": row["unpaid"], "owed_inr": row["paise"] / 100}


def to_paise(amount_inr: Any) -> int:
    paise = round(float(amount_inr) * 100)
    if not 100 <= paise <= MAX_PAISE:
        raise ValueError("The amount must be between 1 and 100,000 rupees.")
    return paise


def create_invoice(patient_id: str, description: str, amount_inr: float, created_by: str) -> dict[str, Any]:
    paise = to_paise(amount_inr)
    if not (description or "").strip():
        raise ValueError("A description is needed.")
    if not fetch_one("SELECT 1 FROM patients WHERE id = %s", (patient_id,)):
        raise ValueError(f"Patient {patient_id} was not found.")
    row = fetch_one("INSERT INTO invoices (patient_id, description, amount_paise, created_by) VALUES (%s, %s, %s, %s) "
                    "RETURNING id", (patient_id, description.strip()[:200], paise, created_by))
    return get_invoice(row["id"])


def void_invoice(invoice_id: int) -> bool:
    return execute("UPDATE invoices SET status = 'void' WHERE id = %s AND status = 'unpaid'", (invoice_id,)) == 1


# ------------------------------------------------------------ paying

def start_payment(invoice_id: int) -> dict[str, Any]:
    """Make (or reuse) an order for this invoice."""
    how = mode()
    if how == "refused":
        raise PaymentError("Only Razorpay test keys (rzp_test_...) are allowed.")
    if how == "off":
        raise PaymentError("Payments are not set up. Add Razorpay test keys to .env.")
    provider = "razorpay" if how == "razorpay-test" else "simulator"
    invoice = get_invoice(invoice_id)
    if not invoice or invoice["status"] != "unpaid":
        raise PaymentError("This invoice cannot be paid." if not invoice else f"This invoice is {invoice['status']}.")
    row = fetch_one("SELECT order_id FROM payments WHERE invoice_id = %s AND provider = %s AND status = 'created' "
                    "AND amount_paise = %s ORDER BY id DESC LIMIT 1", (invoice_id, provider, invoice["amount_paise"]))
    if row:
        order_id = row["order_id"]
    else:
        if provider == "razorpay":
            order = _api("POST", "/orders", {"amount": invoice["amount_paise"], "currency": "INR",
                                             "receipt": f"medilink-invoice-{invoice_id}"})       # no patient data
            if order.get("amount") != invoice["amount_paise"] or not order.get("id"):
                raise PaymentError("Razorpay answered with a different amount.")
            order_id = order["id"]
        else:
            order_id = f"sim_order_{uuid.uuid4().hex[:14]}"
        execute("INSERT INTO payments (invoice_id, provider, order_id, amount_paise) VALUES (%s, %s, %s, %s)",
                (invoice_id, provider, order_id, invoice["amount_paise"]))
    return {"provider": provider, "order_id": order_id, "amount_paise": invoice["amount_paise"], "currency": "INR",
            "key_id": keys()[0] if provider == "razorpay" else None, "description": f"Invoice {invoice_id}"}


def signature_ok(secret: str, message: bytes, signature: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), str(signature).encode())


def _confirmed(order_id: str, payment_id: str, amount: int) -> str:
    """What Razorpay itself says about this payment: paid, pending or wrong."""
    p = _api("GET", f"/payments/{payment_id}")
    if p.get("order_id") != order_id or p.get("amount") != amount or p.get("currency") != "INR":
        return "wrong"
    if p.get("status") == "authorized":       # accounts without automatic capture
        p = _api("POST", f"/payments/{payment_id}/capture", {"amount": amount, "currency": "INR"})
    return "paid" if p.get("status") == "captured" else "pending"


def finish_payment(order_id: str, payment_id: str, signature: str, actor: str) -> dict[str, Any]:
    """The browser says a Razorpay payment is done. Check, then mark the invoice paid."""
    if mode() != "razorpay-test":
        raise PaymentError("Razorpay is not set up.")
    if not payment_id.replace("_", "").isalnum():
        raise PaymentError("The payment could not be verified.")
    row = fetch_one("SELECT * FROM payments WHERE order_id = %s AND provider = 'razorpay'", (order_id,))
    if not row or not signature_ok(keys()[1], f"{order_id}|{payment_id}".encode(), signature):
        audit(actor, "receptionist", "payment.bad_signature", None, order=order_id)
        raise PaymentError("The payment could not be verified.")
    state = _confirmed(order_id, payment_id, row["amount_paise"])
    if state == "wrong":
        audit(actor, "receptionist", "payment.mismatch", None, order=order_id, payment=payment_id)
        raise PaymentError("Razorpay's record does not match this invoice.")
    if state == "pending":
        raise PaymentError("Razorpay has not captured this payment yet. Check again in a moment.")
    return _mark_paid(order_id, payment_id, actor)


def simulate_payment(order_id: str, succeed: bool, actor: str) -> dict[str, Any]:
    if mode() != "simulator":
        raise PaymentError("The simulator is off.")
    row = fetch_one("SELECT * FROM payments WHERE order_id = %s AND provider = 'simulator'", (order_id,))
    if not row:
        raise PaymentError("There is no such order.")
    if not succeed:
        execute("UPDATE payments SET status = 'failed', updated_at = now() WHERE order_id = %s AND status = 'created'", (order_id,))
        audit(actor, "receptionist", "payment.failed", None, order=order_id, provider="simulator")
        return get_invoice(row["invoice_id"])
    return _mark_paid(order_id, f"sim_pay_{order_id[-14:]}", actor)


def webhook(body: bytes, signature: str) -> str:
    """Razorpay calls this too, so a payment is not lost if the browser closes."""
    secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
    if mode() != "razorpay-test" or not secret or not signature_ok(secret, body, signature):
        raise PaymentError("Bad webhook signature.")
    event = json.loads(body)
    if event.get("event") != "payment.captured":
        return "ignored"
    payment = event["payload"]["payment"]["entity"]
    row = fetch_one("SELECT * FROM payments WHERE order_id = %s AND provider = 'razorpay'", (payment.get("order_id"),))
    if not row or payment.get("amount") != row["amount_paise"] or payment.get("currency") != "INR":
        return "ignored"
    _mark_paid(row["order_id"], payment["id"], "razorpay webhook")
    return "ok"


def _mark_paid(order_id: str, payment_id: str, actor: str) -> dict[str, Any]:
    """Safe to call twice for the same payment."""
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT invoice_id, status FROM payments WHERE order_id = %s FOR UPDATE", (order_id,))
        invoice_id, status = cursor.fetchone()
        outcome = None
        if status not in ("paid", "extra"):
            cursor.execute("UPDATE invoices SET status = 'paid', paid_at = now() WHERE id = %s AND status = 'unpaid'", (invoice_id,))
            outcome = "paid" if cursor.rowcount else "extra"
            cursor.execute("UPDATE payments SET status = %s, payment_id = %s, updated_at = now() WHERE order_id = %s",
                           (outcome, payment_id, order_id))
    invoice = get_invoice(invoice_id)
    if outcome:
        audit(actor, "receptionist", f"payment.{outcome}", invoice["patient_id"], invoice=invoice_id, order=order_id,
              amount_inr=invoice["amount_inr"], mode=mode())
    return invoice
