"""
Lift Funds Financial Services — Database Management System
Single-file application (merged source code).

Usage:
  py lift_funds_financial_services.py          # Launch GUI
  py lift_funds_financial_services.py --test   # Run unit tests

Dependencies: matplotlib, Pillow, pygrabber (Windows camera scan)
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox, scrolledtext, ttk

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

try:
    from pygrabber.dshow_graph import FilterGraph
    HAS_PYGRABBER = True
except ImportError:
    HAS_PYGRABBER = False

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

HAS_CAMERA = HAS_PIL and (HAS_CV2 or HAS_PYGRABBER)


# ==============================================================================
# DATABASE LAYER (SQLite)
# ==============================================================================

DB_FILE = "lift_funds.db"


def get_db_path():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(script_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, DB_FILE)


@contextmanager
def get_connection():
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_database():
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                national_id TEXT NOT NULL UNIQUE,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                guarantor TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                occupation TEXT NOT NULL,
                id_scan_path TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER NOT NULL,
                loan_code TEXT NOT NULL UNIQUE,
                principal REAL NOT NULL,
                interest_rate REAL NOT NULL,
                late_penalty_rate REAL NOT NULL,
                term_months INTEGER NOT NULL,
                installment_amount REAL NOT NULL,
                total_repayable REAL NOT NULL,
                balance REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'Active',
                loan_date TEXT NOT NULL,
                granter_name TEXT NOT NULL,
                FOREIGN KEY (client_id) REFERENCES clients(id)
            );

            CREATE TABLE IF NOT EXISTS installments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_id INTEGER NOT NULL,
                installment_number INTEGER NOT NULL,
                due_date TEXT NOT NULL,
                amount_due REAL NOT NULL,
                amount_paid REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Pending',
                paid_date TEXT,
                FOREIGN KEY (loan_id) REFERENCES loans(id)
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_id INTEGER NOT NULL,
                client_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                payment_method TEXT NOT NULL,
                applied_to_principal REAL NOT NULL DEFAULT 0,
                applied_to_interest REAL NOT NULL DEFAULT 0,
                applied_to_penalty REAL NOT NULL DEFAULT 0,
                balance_after REAL NOT NULL,
                receipt_number TEXT NOT NULL UNIQUE,
                payment_date TEXT NOT NULL,
                notes TEXT,
                FOREIGN KEY (loan_id) REFERENCES loans(id),
                FOREIGN KEY (client_id) REFERENCES clients(id)
            );

            CREATE TABLE IF NOT EXISTS sms_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                status TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS daily_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_date TEXT NOT NULL,
                report_type TEXT NOT NULL,
                scope TEXT NOT NULL,
                client_id INTEGER,
                content TEXT NOT NULL,
                generated_at TEXT NOT NULL,
                FOREIGN KEY (client_id) REFERENCES clients(id)
            );
            """
        )


def row_to_dict(row):
    return dict(row) if row else None


def add_client(national_id, first_name, last_name, guarantor, phone, address, occupation, id_scan_path=None):
    national_id = national_id.strip()
    if not national_id:
        raise ValueError("National ID cannot be empty.")
    for field_name, value in [
        ("First name", first_name), ("Last name", last_name), ("Guarantor", guarantor),
        ("Phone", phone), ("Address", address), ("Occupation", occupation),
    ]:
        if not str(value).strip():
            raise ValueError(f"{field_name} cannot be empty.")

    with get_connection() as conn:
        if conn.execute("SELECT id FROM clients WHERE LOWER(national_id) = LOWER(?)", (national_id,)).fetchone():
            raise ValueError(f"Client with National ID '{national_id}' already exists.")
        cursor = conn.execute(
            """INSERT INTO clients (national_id, first_name, last_name, guarantor, phone, address, occupation, id_scan_path, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (national_id, first_name.strip(), last_name.strip(), guarantor.strip(), phone.strip(),
             address.strip(), occupation.strip(), id_scan_path, datetime.now().isoformat(timespec="seconds")),
        )
        return cursor.lastrowid


def get_all_clients():
    with get_connection() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY last_name, first_name").fetchall()]


def search_clients(field, query):
    allowed = {"national_id": "national_id", "name": "first_name || ' ' || last_name",
               "phone": "phone", "guarantor": "guarantor", "occupation": "occupation"}
    if field not in allowed:
        raise ValueError(f"Invalid search field: {field}")
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM clients WHERE LOWER({allowed[field]}) LIKE ? ORDER BY last_name, first_name",
            (f"%{query.strip().lower()}%",),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_client_by_id(client_id):
    with get_connection() as conn:
        return row_to_dict(conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone())


def get_client_by_national_id(national_id):
    with get_connection() as conn:
        return row_to_dict(conn.execute(
            "SELECT * FROM clients WHERE LOWER(national_id) = LOWER(?)", (national_id.strip(),)
        ).fetchone())


def delete_client(client_id):
    client = get_client_by_id(client_id)
    if not client:
        raise ValueError("Client not found.")

    with get_connection() as conn:
        loan_ids = [row[0] for row in conn.execute(
            "SELECT id FROM loans WHERE client_id = ?", (client_id,)
        ).fetchall()]

        for loan_id in loan_ids:
            conn.execute("DELETE FROM payments WHERE loan_id = ?", (loan_id,))
            conn.execute("DELETE FROM installments WHERE loan_id = ?", (loan_id,))

        conn.execute("DELETE FROM payments WHERE client_id = ?", (client_id,))
        conn.execute("DELETE FROM loans WHERE client_id = ?", (client_id,))
        conn.execute("DELETE FROM daily_reports WHERE client_id = ?", (client_id,))
        conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))

    if client.get("id_scan_path") and os.path.exists(client["id_scan_path"]):
        try:
            os.remove(client["id_scan_path"])
        except OSError:
            pass


def create_loan(client_fullname, loan_code, principal, interest_rate, late_penalty_rate,amount, term_months, granter_name, loan_date=None):
    if principal <= 0:
        raise ValueError("Loan amount must be greater than zero.")
    if term_months <= 0:
        raise ValueError("Loan term must be at least 1 month.")
    if interest_rate < 0 or late_penalty_rate < 0:
        raise ValueError("Rates cannot be negative.")

    total_repayable = round(principal + principal * (interest_rate / 100))
    installment_amount = round(total_repayable / term_months,)
    loan_date = loan_date or datetime.now().strftime("%Y-%m-%d")

    with get_connection() as conn:
        if conn.execute("SELECT id FROM loans WHERE loan_code = ?", (loan_code.strip(),)).fetchone():
            raise ValueError(f"Loan code '{loan_code}' already exists.")
        cursor = conn.execute(
            """INSERT INTO loans (client_id, loan_code, principal, interest_rate, late_penalty_rate,
               term_months, installment_amount, total_repayable, balance, status, loan_date, granter_name)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', ?, ?)""",
            (client_fullname, loan_code.strip(), principal, interest_rate, late_penalty_rate, term_months,
             installment_amount, total_repayable, total_repayable, loan_date, granter_name.strip()),
        )
        loan_id = cursor.lastrowid
        start = datetime.strptime(loan_date, "%Y-%m-%d").date()
        for i in range(1, term_months + 1):
            conn.execute(
                "INSERT INTO installments (loan_id, installment_number, due_date, amount_due, amount_paid, status) VALUES (?, ?, ?, ?, 0, 'Pending')",
                (loan_id, i, (start + timedelta(days=30 * i)).isoformat(), installment_amount),
            )
        return loan_id


def get_all_loans():
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT l.*, c.first_name, c.last_name, c.national_id, c.phone
               FROM loans l JOIN clients c ON c.id = l.client_id ORDER BY l.loan_date DESC"""
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_loan_by_id(loan_id):
    with get_connection() as conn:
        return row_to_dict(conn.execute(
            """SELECT l.*, c.first_name, c.last_name, c.national_id, c.phone
               FROM loans l JOIN clients c ON c.id = l.client_id WHERE l.id = ?""", (loan_id,)
        ).fetchone())


def get_installments(loan_id):
    with get_connection() as conn:
        return [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM installments WHERE loan_id = ? ORDER BY installment_number", (loan_id,)
        ).fetchall()]


def update_installment(installment_id, amount_paid, status, paid_date=None):
    with get_connection() as conn:
        conn.execute("UPDATE installments SET amount_paid=?, status=?, paid_date=? WHERE id=?",
                     (amount_paid, status, paid_date, installment_id))


def update_loan_balance(loan_id, balance, status=None):
    with get_connection() as conn:
        if status:
            conn.execute("UPDATE loans SET balance=?, status=? WHERE id=?", (balance, status, loan_id))
        else:
            conn.execute("UPDATE loans SET balance=? WHERE id=?", (balance, loan_id))


def add_payment(loan_id, client_id, amount, payment_method, applied_to_principal, applied_to_interest,
                applied_to_penalty, balance_after, receipt_number, notes=None):
    with get_connection() as conn:
        if amount<=bala
        cursor = conn.execute(
            """INSERT INTO payments (loan_id, client_id, amount, payment_method, applied_to_principal,
               applied_to_interest, applied_to_penalty, balance_after, receipt_number, payment_date, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (loan_id, client_id, amount, payment_method, applied_to_principal, applied_to_interest,
             applied_to_penalty, balance_after, receipt_number, datetime.now().isoformat(timespec="seconds"), notes),
        )
        return cursor.lastrowid


def get_payments_for_loan(loan_id):
    with get_connection() as conn:
        return [row_to_dict(r) for r in conn.execute(
            "SELECT * FROM payments WHERE loan_id = ? ORDER BY payment_date DESC", (loan_id,)
        ).fetchall()]


def get_payments_by_date_range(start_date, end_date, client_id=None):
    with get_connection() as conn:
        if client_id:
            rows = conn.execute(
                """SELECT p.*, c.first_name, c.last_name, l.loan_code FROM payments p
                   JOIN clients c ON c.id = p.client_id JOIN loans l ON l.id = p.loan_id
                   WHERE date(p.payment_date) BETWEEN date(?) AND date(?) AND p.client_id = ?
                   ORDER BY p.payment_date DESC""", (start_date, end_date, client_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT p.*, c.first_name, c.last_name, l.loan_code FROM payments p
                   JOIN clients c ON c.id = p.client_id JOIN loans l ON l.id = p.loan_id
                   WHERE date(p.payment_date) BETWEEN date(?) AND date(?)
                   ORDER BY p.payment_date DESC""", (start_date, end_date),
            ).fetchall()
        return [row_to_dict(r) for r in rows]


def log_sms(phone, message, status="Sent"):
    with get_connection() as conn:
        conn.execute("INSERT INTO sms_logs (phone, message, sent_at, status) VALUES (?, ?, ?, ?)",
                     (phone, message, datetime.now().isoformat(timespec="seconds"), status))


def save_report(report_date, report_type, scope, content, client_id=None):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO daily_reports (report_date, report_type, scope, client_id, content, generated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (report_date, report_type, scope, client_id, content, datetime.now().isoformat(timespec="seconds")),
        )


def mark_late_installments(as_of_date=None):
    as_of_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
    with get_connection() as conn:
        conn.execute(
            "UPDATE installments SET status='Late' WHERE status IN ('Pending','Partial') AND date(due_date) < date(?)",
            (as_of_date,),
        )


# ==============================================================================
# BUSINESS LOGIC (Payments, Penalties, SMS, Receipts, Reports)
# ==============================================================================

PAYMENT_METHODS = ["MTN Mobile Money", "Airtel Money", "Visa Card", "Cash"]


def parse_amount(text):
    """Parse UGX amount; accepts plain numbers and comma-separated values like 18,000."""
    cleaned = str(text).strip().replace(",", "").replace(" ", "")
    if not cleaned:
        raise ValueError("Payment amount is required.")
    try:
        amount = float(cleaned)
    except ValueError:
        raise ValueError("Payment amount must be a valid number (e.g. 4500 or 18,000).")
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    return round(amount, 2)


def find_loan_by_code(loan_code):
    loan_code = loan_code.strip()
    if not loan_code:
        raise ValueError("Loan code is required. Select or enter a loan code from the Loans tab.")
    for loan in get_all_loans():
        if loan["loan_code"].lower() == loan_code.lower():
            return loan
    raise ValueError(
        f"Loan '{loan_code}' not found. Copy the exact Loan Code from the Loans tab "
        f"(e.g. LF-20260629-2A8D35)."
    )


def generate_loan_code():
    return f"LF-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def generate_receipt_number():
    return f"RCP-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"


def client_full_name(client):
    return f"{client['first_name']} {client['last_name']}"


def calculate_late_penalty(loan, late_installments):
    if not late_installments:
        return 0.0
    penalty_base = sum(inst["amount_due"] - inst["amount_paid"] for inst in late_installments)
    return round(penalty_base * (loan["late_penalty_rate"] / 100), 2)


def get_late_installments(loan_id, as_of_date=None):
    as_of_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
    return [inst for inst in get_installments(loan_id)
            if inst["status"] in ("Late", "Partial", "Pending") and inst["due_date"] < as_of_date]


def get_next_due_installment(loan_id):
    for inst in get_installments(loan_id):
        if inst["status"] in ("Pending", "Partial", "Late"):
            return inst
    return None


def send_sms(phone, message):
    try:
        print(f"[SMS -> {phone}] {message}")
        log_sms(phone, message, "Sent")
        return True
    except Exception as exc:
        log_sms(phone, message, f"Failed: {exc}")
        return False


def save_receipt(receipt_number, client, loan, amount, payment_method,
                 applied_penalty, applied_interest, applied_principal, balance_after):
    receipts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "receipts")
    os.makedirs(receipts_dir, exist_ok=True)
    path = os.path.join(receipts_dir, f"{receipt_number}.txt")
    lines = [
        "=" * 50, "   LIFT FUNDS FINANCIAL SERVICES", "           PAYMENT RECEIPT", "=" * 50,
        f"Receipt No:     {receipt_number}",
        f"Date:           {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Client:         {client_full_name(client)}",
        f"National ID:    {client['national_id']}", f"Phone:          {client['phone']}",
        f"Loan Code:      {loan['loan_code']}", "-" * 50,
        f"Amount Paid:    UGX {amount:,.2f}", f"Payment Method: {payment_method}", "-" * 50,
        f"Applied Penalty:  UGX {applied_penalty:,.2f}",
        f"Applied Interest: UGX {applied_interest:,.2f}",
        f"Applied Principal:UGX {applied_principal:,.2f}", "-" * 50,
        f"Balance After:  UGX {balance_after:,.2f}", "=" * 50,
        "Thank you for your payment.", "=" * 50,
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def process_payment(loan_id, amount, payment_method, notes=None):
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    if payment_method not in PAYMENT_METHODS:
        raise ValueError(f"Invalid payment method. Choose from: {', '.join(PAYMENT_METHODS)}")

    mark_late_installments()
    loan = get_loan_by_id(loan_id)
    if not loan:
        raise ValueError("Loan not found.")
    if loan["status"] != "Active":
        raise ValueError("Cannot accept payment on a closed loan.")

    client = get_client_by_id(loan["client_id"])
    remaining = round(float(amount), 2)
    applied_penalty = applied_interest = applied_principal = 0.0

    penalty_due = calculate_late_penalty(loan, get_late_installments(loan_id))
    if penalty_due > 0 and remaining > 0:
        applied_penalty = round(min(remaining, penalty_due), 2)
        remaining = round(remaining - applied_penalty, 2)

    for inst in get_installments(loan_id):
        if remaining <= 0 or inst["status"] == "Paid":
            continue
        owed = round(inst["amount_due"] - inst["amount_paid"], 2)
        if owed <= 0:
            continue
        pay = round(min(remaining, owed), 2)
        new_paid = round(inst["amount_paid"] + pay, 2)
        remaining = round(remaining - pay, 2)
        status = "Paid" if new_paid >= inst["amount_due"] else "Partial"
        paid_date = datetime.now().strftime("%Y-%m-%d") if status == "Paid" else inst.get("paid_date")
        update_installment(inst["id"], new_paid, status, paid_date)
        applied_interest += pay

    if remaining > 0:
        applied_principal = remaining

    total_applied = round(applied_penalty + applied_interest + applied_principal, 2)
    new_balance = round(max(loan["balance"] - total_applied, 0), 2)
    new_status = "Completed" if new_balance <= 0 else "Active"
    update_loan_balance(loan_id, new_balance, new_status)

    receipt_number = generate_receipt_number()
    payment_id = add_payment(loan_id, loan["client_id"], amount, payment_method,
                             applied_principal, applied_interest, applied_penalty,
                             new_balance, receipt_number, notes)

    next_inst = get_next_due_installment(loan_id)
    next_due_text = next_inst["due_date"] if next_inst else "N/A (Loan completed)"
    sms_message = (
        f"Lift Funds: Payment of UGX {amount:,.2f} received via {payment_method}. "
        f"Balance: UGX {new_balance:,.2f}. Next installment due: {next_due_text}."
    )
    send_sms(client["phone"], sms_message)

    receipt_path = save_receipt(receipt_number, client, loan, amount, payment_method,
                                applied_penalty, applied_interest, applied_principal, new_balance)

    return {
        "payment_id": payment_id, "receipt_number": receipt_number, "receipt_path": receipt_path,
        "balance_after": new_balance, "applied_penalty": applied_penalty,
        "applied_interest": applied_interest, "applied_principal": applied_principal,
        "sms_message": sms_message, "loan_status": new_status,
    }


def get_date_range_for_period(period, reference_date=None):
    reference_date = reference_date or datetime.now().date()
    if period == "daily":
        start = end = reference_date
    elif period == "weekly":
        start = reference_date - timedelta(days=reference_date.weekday())
        end = start + timedelta(days=6)
    elif period == "monthly":
        start = reference_date.replace(day=1)
        end = (reference_date.replace(month=reference_date.month % 12 + 1, day=1) - timedelta(days=1)
               if reference_date.month < 12
               else reference_date.replace(year=reference_date.year + 1, month=1, day=1) - timedelta(days=1))
    else:
        raise ValueError("Period must be daily, weekly, or monthly.")
    return start.isoformat(), end.isoformat()


def build_transaction_report(payments, title):
    if not payments:
        return f"{title}\nNo transactions recorded for this period.\n"
    total = sum(p["amount"] for p in payments)
    by_method = {}
    for p in payments:
        by_method[p["payment_method"]] = by_method.get(p["payment_method"], 0) + p["amount"]
    lines = [title, "=" * 60, f"Total Transactions: {len(payments)}",
             f"Total Amount:       UGX {total:,.2f}", "-" * 60, "Breakdown by Payment Method:"]
    for method, amt in sorted(by_method.items()):
        lines.append(f"  {method}: UGX {amt:,.2f}")
    lines.extend(["-" * 60, "Transaction Details:"])
    for p in payments:
        name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        lines.append(
            f"  {p['payment_date'][:19]} | {name} | {p['loan_code']} | "
            f"{p['payment_method']} | UGX {p['amount']:,.2f} | Bal: UGX {p['balance_after']:,.2f}"
        )
    lines.append("=" * 60)
    return "\n".join(lines)


def generate_report(period, scope="system", client_id=None, reference_date=None):
    start, end = get_date_range_for_period(period, reference_date)
    payments = get_payments_by_date_range(start, end, client_id if scope == "individual" else None)
    if scope == "individual" and client_id:
        client = get_client_by_id(client_id)
        title = f"INDIVIDUAL {period.upper()} REPORT - {client_full_name(client)} ({start} to {end})"
    else:
        title = f"SYSTEM {period.upper()} REPORT ({start} to {end})"
    content = build_transaction_report(payments, title)
    save_report(start, period, scope, content, client_id)
    return content, payments


def get_daily_evaluation_report():
    today = datetime.now().strftime("%Y-%m-%d")
    mark_late_installments(today)
    content, payments = generate_report("daily", "system", reference_date=datetime.now().date())
    loans = get_all_loans()
    late_count = sum(len(get_late_installments(l["id"], today)) for l in loans if l["status"] == "Active")
    summary = [
        content, "", "DAILY EVALUATION SUMMARY", "-" * 60,
        f"Active Loans:           {sum(1 for l in loans if l['status'] == 'Active')}",
        f"Completed Loans:        {sum(1 for l in loans if l['status'] == 'Completed')}",
        f"Late Installments Today:{late_count}",
        f"Payments Today:         {len(payments)}",
        f"Total Collected Today:  UGX {sum(p['amount'] for p in payments):,.2f}", "-" * 60,
    ]
    return "\n".join(summary), payments


# ==============================================================================
# CHARTS
# ==============================================================================

def plot_payment_trends(payments, title="Payment Trends"):
    if not payments:
        raise ValueError("No payment data available to plot.")
    dates = [p["payment_date"][:10] for p in reversed(payments)]
    amounts = [p["amount"] for p in reversed(payments)]
    fig, ax = plt.subplots(figsize=(8, 4), facecolor="#2a2a35")
    ax.set_facecolor("#2a2a35")
    ax.plot(dates, amounts, marker="o", color="#4e89ae", linewidth=2, markersize=6)
    ax.set_title(title, color="#ffffff", fontsize=12, fontweight="bold")
    ax.set_xlabel("Date", color="#ffffff")
    ax.set_ylabel("Amount (UGX)", color="#ffffff")
    ax.tick_params(colors="#ffffff")
    ax.grid(True, alpha=0.3, color="#5d5d6d")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    return fig


def plot_payment_methods(payments, title="Payments by Method"):
    if not payments:
        raise ValueError("No payment data available to plot.")
    by_method = {}
    for p in payments:
        by_method[p["payment_method"]] = by_method.get(p["payment_method"], 0) + p["amount"]
    fig, ax = plt.subplots(figsize=(6, 4), facecolor="#2a2a35")
    ax.set_facecolor("#2a2a35")
    _, _, autotexts = ax.pie(list(by_method.values()), labels=list(by_method.keys()), autopct="%1.1f%%",
                             colors=["#4e89ae", "#438a5e", "#b83b5e", "#e8a838"][:len(by_method)],
                             textprops={"color": "#ffffff"})
    for t in autotexts:
        t.set_color("#ffffff")
    ax.set_title(title, color="#ffffff", fontsize=12, fontweight="bold")
    plt.tight_layout()
    return fig


def plot_loan_balance_progress(loan_id):
    loan = get_loan_by_id(loan_id)
    if not loan:
        raise ValueError("Loan not found.")
    payments = get_payments_for_loan(loan_id)
    balances, labels = [loan["total_repayable"]], ["Start"]
    for p in reversed(payments):
        balances.append(p["balance_after"])
        labels.append(p["payment_date"][:10])
    fig, ax = plt.subplots(figsize=(8, 4), facecolor="#2a2a35")
    ax.set_facecolor("#2a2a35")
    ax.plot(labels, balances, marker="s", color="#438a5e", linewidth=2)
    ax.set_title(f"Balance Progress - {loan['loan_code']}", color="#ffffff", fontsize=12, fontweight="bold")
    ax.set_xlabel("Payment Date", color="#ffffff")
    ax.set_ylabel("Balance (UGX)", color="#ffffff")
    ax.tick_params(colors="#ffffff")
    ax.grid(True, alpha=0.3, color="#5d5d6d")
    plt.xticks(rotation=45, ha="right")
    plt.tight_layout()
    return fig


def plot_system_overview():
    loans = get_all_loans()
    active = sum(1 for l in loans if l["status"] == "Active")
    completed = sum(1 for l in loans if l["status"] == "Completed")
    total_outstanding = sum(l["balance"] for l in loans if l["status"] == "Active")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), facecolor="#2a2a35")
    axes[0].set_facecolor("#2a2a35")
    axes[0].bar(["Active", "Completed"], [active, completed], color=["#4e89ae", "#438a5e"])
    axes[0].set_title("Loan Status Overview", color="#ffffff", fontweight="bold")
    axes[0].tick_params(colors="#ffffff")
    axes[1].set_facecolor("#2a2a35")
    axes[1].bar(["Outstanding Balance"], [total_outstanding], color="#b83b5e")
    axes[1].set_title("Total Outstanding (UGX)", color="#ffffff", fontweight="bold")
    axes[1].tick_params(colors="#ffffff")
    plt.tight_layout()
    return fig


def embed_chart(parent, fig):
    for widget in parent.winfo_children():
        widget.destroy()
    canvas = FigureCanvasTkAgg(fig, master=parent)
    canvas.draw()
    canvas.get_tk_widget().pack(fill="both", expand=True)
    return canvas


# ==============================================================================
# GUI (matches Library Management System dark theme)
# ==============================================================================

class LiftFundsApp:
    COLORS = {
        "bg": "#1e1e24", "panel": "#2a2a35", "accent": "#4e89ae", "accent_dark": "#3b698a",
        "muted": "#3d3d4f", "text": "#ffffff", "subtext": "#5d5d6d",
        "danger": "#b83b5e", "success": "#438a5e", "warning": "#e8a838",
    }

    def __init__(self, root):
        self.root = root
        self.root.title("Lift Funds Financial Services — DBMS")
        self.root.geometry("1200x720")
        self.root.configure(bg=self.COLORS["bg"])
        self.root.minsize(1000, 650)
        self.camera_running = False
        self.camera_cap = None
        self.scanned_id_path = None
        self.last_receipt_path = None
        self.setup_styles()
        self.create_widgets()
        self.refresh_all()

    def setup_styles(self):
        self.style = ttk.Style()
        self.style.theme_use("clam")
        c = self.COLORS
        self.style.configure("Left.TFrame", background=c["panel"])
        self.style.configure("Right.TFrame", background=c["bg"])
        self.style.configure("Tab.TFrame", background=c["bg"])
        self.style.configure("Header.TLabel", background=c["panel"], foreground=c["accent"], font=("Segoe UI", 14, "bold"))
        self.style.configure("Form.TLabel", background=c["panel"], foreground=c["text"], font=("Segoe UI", 10))
        self.style.configure("RightHeader.TLabel", background=c["bg"], foreground=c["text"], font=("Segoe UI", 16, "bold"))
        self.style.configure("TEntry", fieldbackground=c["muted"], foreground=c["text"])
        self.style.configure("TCombobox", fieldbackground=c["muted"], background=c["muted"], foreground=c["text"])
        self.style.configure("Treeview", background=c["panel"], foreground=c["text"], fieldbackground=c["panel"],
                             rowheight=26, gridcolor=c["muted"], font=("Segoe UI", 10))
        self.style.map("Treeview", background=[("selected", c["accent"])])
        self.style.configure("Treeview.Heading", background=c["muted"], foreground=c["text"], font=("Segoe UI", 10, "bold"))
        self.style.map("Treeview.Heading", background=[("active", c["accent"])])
        self.style.configure("TNotebook", background=c["bg"], borderwidth=0)
        self.style.configure("TNotebook.Tab", background=c["muted"], foreground=c["text"], padding=[12, 6], font=("Segoe UI", 10))
        self.style.map("TNotebook.Tab", background=[("selected", c["accent"])])

    def btn(self, parent, text, command, color=None, **kwargs):
        return tk.Button(parent, text=text, command=command,
                         font=kwargs.pop("font", ("Segoe UI", 10, "bold")),
                         bg=color or self.COLORS["accent"], fg=self.COLORS["text"],
                         activebackground=self.COLORS["accent_dark"], activeforeground=self.COLORS["text"],
                         relief="flat", bd=0, cursor="hand2", **kwargs)

    def create_widgets(self):
        header = tk.Frame(self.root, bg=self.COLORS["bg"])
        header.pack(fill="x", padx=10, pady=(10, 0))
        tk.Label(header, text="Lift Funds Financial Services", bg=self.COLORS["bg"],
                 fg=self.COLORS["text"], font=("Segoe UI", 18, "bold")).pack(side="left")
        tk.Label(header, text="Database Management System v1.0", bg=self.COLORS["bg"],
                 fg=self.COLORS["subtext"], font=("Segoe UI", 9, "italic")).pack(side="left", padx=15)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)
        self.tab_clients = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.tab_loans = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.tab_payments = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.tab_reports = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.tab_charts = ttk.Frame(self.notebook, style="Tab.TFrame")
        for tab, label in [(self.tab_clients, "  Clients  "), (self.tab_loans, "  Loans  "),
                           (self.tab_payments, "  Payments  "), (self.tab_reports, "  Reports  "),
                           (self.tab_charts, "  Charts  ")]:
            self.notebook.add(tab, text=label)

        self.build_clients_tab()
        self.build_loans_tab()
        self.build_payments_tab()
        self.build_reports_tab()
        self.build_charts_tab()
        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)

        footer = tk.Frame(self.root, bg=self.COLORS["bg"])
        footer.pack(fill="x", padx=10, pady=(0, 10))
        self.btn(footer, "Daily Evaluation", self.run_daily_evaluation, self.COLORS["success"], padx=15, pady=8).pack(side="left", padx=5)
        self.btn(footer, "Run Diagnostics", self.run_diagnostics, self.COLORS["success"], padx=15, pady=8).pack(side="left", padx=5)
        self.btn(footer, "Exit", self.root.quit, self.COLORS["muted"], padx=20, pady=8).pack(side="right")

    def build_clients_tab(self):
        left = ttk.Frame(self.tab_clients, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="both", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_clients, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)

        ttk.Label(left, text="Register Client", style="Header.TLabel").pack(anchor="w", pady=(0, 15))
        form = tk.Frame(left, bg=self.COLORS["panel"])
        form.pack(fill="x")
        self.client_fields = {}
        for i, (key, label) in enumerate([
            ("national_id", "National ID:"), ("first_name", "First Name:"), ("last_name", "Last Name:"),
            ("guarantor", "Guarantor:"), ("phone", "Telephone:"), ("address", "Address:"), ("occupation", "Occupation:"),
        ]):
            ttk.Label(form, text=label, style="Form.TLabel").grid(row=i, column=0, sticky="w", pady=6, padx=(0, 10))
            ent = ttk.Entry(form, font=("Segoe UI", 10), width=28)
            ent.grid(row=i, column=1, sticky="ew", pady=6)
            self.client_fields[key] = ent
        form.columnconfigure(1, weight=1)

        cam_frame = tk.Frame(left, bg=self.COLORS["panel"])
        cam_frame.pack(fill="x", pady=10)
        self.btn(cam_frame, "Scan ID (Camera)", self.scan_id_camera, padx=10, pady=6).pack(side="left", padx=(0, 5))
        self.btn(cam_frame, "Upload ID Image", self.upload_id_image, self.COLORS["muted"], padx=10, pady=6).pack(side="left")
        self.lbl_scan_status = tk.Label(left, text="No ID scan captured", bg=self.COLORS["panel"],
                                        fg=self.COLORS["subtext"], font=("Segoe UI", 9))
        self.lbl_scan_status.pack(anchor="w")
        self.btn(left, "Register Client", self.register_client, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Clear Fields", self.clear_client_form, self.COLORS["muted"], padx=10, pady=6).pack(fill="x")

        ttk.Label(right, text="Client Registry", style="RightHeader.TLabel").pack(anchor="w")
        search_frame = tk.Frame(right, bg=self.COLORS["bg"])
        search_frame.pack(fill="x", pady=10)
        tk.Label(search_frame, text="Search:", bg=self.COLORS["bg"], fg=self.COLORS["text"]).pack(side="left")
        self.cmb_client_search = ttk.Combobox(search_frame, values=["name", "national_id", "phone", "guarantor"], state="readonly", width=12)
        self.cmb_client_search.set("name")
        self.cmb_client_search.pack(side="left", padx=5)
        self.ent_client_search = ttk.Entry(search_frame, width=25)
        self.ent_client_search.pack(side="left", padx=5)
        self.ent_client_search.bind("<Return>", lambda e: self.search_clients())
        self.btn(search_frame, "Search", self.search_clients, padx=12).pack(side="left", padx=3)
        self.btn(search_frame, "Reset", self.refresh_clients, self.COLORS["muted"], padx=12).pack(side="left")
        self.tree_clients = self._make_tree(right, ("id", "national_id", "name", "phone", "guarantor", "occupation"),
                                            ["ID", "National ID", "Name", "Phone", "Guarantor", "Occupation"])
        self.btn(right, "Delete Selected Client", self.delete_client, self.COLORS["danger"], padx=12, pady=8).pack(anchor="w", pady=(10, 0))

    def build_loans_tab(self):
        left = ttk.Frame(self.tab_loans, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="both", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_loans, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)

        ttk.Label(left, text="Create Loan", style="Header.TLabel").pack(anchor="w", pady=(0, 15))
        form = tk.Frame(left, bg=self.COLORS["panel"])
        form.pack(fill="x")
        ttk.Label(form, text="Client (National ID):", style="Form.TLabel").grid(row=0, column=0, sticky="w", pady=6)
        self.ent_loan_client_nid = ttk.Entry(form, width=28)
        self.ent_loan_client_nid.grid(row=0, column=1, pady=6)
        self.loan_fields = {}
        for i, (key, label) in enumerate([
            ("principal", "Loan Amount (UGX):"), ("interest_rate", "Interest Rate (%/month):"),
            ("late_penalty_rate", "Late Penalty (%):"), ("term_months", "Term (months):"), ("granter_name", "Loan Granter:"),
        ], start=1):
            ttk.Label(form, text=label, style="Form.TLabel").grid(row=i, column=0, sticky="w", pady=6)
            ent = ttk.Entry(form, width=28)
            ent.grid(row=i, column=1, pady=6)
            self.loan_fields[key] = ent
        self.btn(left, "Create Loan", self.create_loan, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Clear", self.clear_loan_form, self.COLORS["muted"], padx=10, pady=6).pack(fill="x")

        ttk.Label(right, text="Loan Portfolio", style="RightHeader.TLabel").pack(anchor="w")
        self.tree_loans = self._make_tree(right, ("code", "client", "principal", "rate", "balance", "status", "term"),
                                          ["Loan Code", "Client", "Principal", "Rate%", "Balance", "Status", "Term"])
        self.tree_loans.bind("<<TreeviewSelect>>", self.show_loan_installments)
        tk.Label(right, text="Installment Schedule", bg=self.COLORS["bg"], fg=self.COLORS["text"],
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(10, 5))
        self.tree_installments = self._make_tree(right, ("num", "due", "due_amt", "paid", "status"),
                                                 ["#", "Due Date", "Amount Due", "Paid", "Status"], height=6)

    def build_payments_tab(self):
        left = ttk.Frame(self.tab_payments, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="both", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_payments, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)

        ttk.Label(left, text="Record Payment", style="Header.TLabel").pack(anchor="w", pady=(0, 15))
        form = tk.Frame(left, bg=self.COLORS["panel"])
        form.pack(fill="x")
        ttk.Label(form, text="Select Loan:", style="Form.TLabel").grid(row=0, column=0, sticky="w", pady=6)
        loan_select_frame = tk.Frame(form, bg=self.COLORS["panel"])
        loan_select_frame.grid(row=0, column=1, pady=6, sticky="ew")
        self.cmb_pay_loan_code = ttk.Combobox(loan_select_frame, width=22, font=("Segoe UI", 10), state="readonly")
        self.cmb_pay_loan_code.pack(side="left", fill="x", expand=True)
        self.cmb_pay_loan_code.bind("<<ComboboxSelected>>", self.on_payment_loan_selected)
        self.btn(loan_select_frame, "Refresh", self.refresh_payments_tab, self.COLORS["muted"],
                 padx=10, pady=4, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(6, 0))
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="Amount (UGX):", style="Form.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        self.ent_pay_amount = ttk.Entry(form, width=28)
        self.ent_pay_amount.grid(row=1, column=1, pady=6)
        ttk.Label(form, text="Payment Method:", style="Form.TLabel").grid(row=2, column=0, sticky="w", pady=6)
        self.cmb_pay_method = ttk.Combobox(form, values=PAYMENT_METHODS, state="readonly", width=26)
        self.cmb_pay_method.set(PAYMENT_METHODS[0])
        self.cmb_pay_method.grid(row=2, column=1, pady=6)
        ttk.Label(form, text="Notes:", style="Form.TLabel").grid(row=3, column=0, sticky="w", pady=6)
        self.ent_pay_notes = ttk.Entry(form, width=28)
        self.ent_pay_notes.grid(row=3, column=1, pady=6)
        self.lbl_pay_hint = tk.Label(left, text="", bg=self.COLORS["panel"], fg=self.COLORS["subtext"],
                                     font=("Segoe UI", 9), wraplength=280, justify="left")
        self.lbl_pay_hint.pack(anchor="w", pady=(10, 5))
        self.btn(left, "Process Payment", self.process_payment_action, self.COLORS["success"], padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Print Last Receipt", self.print_last_receipt, padx=10, pady=6).pack(fill="x")
        ttk.Label(right, text="Payment History", style="RightHeader.TLabel").pack(anchor="w")
        self.tree_payments = self._make_tree(right, ("date", "client", "loan", "amount", "method", "balance", "receipt"),
                                             ["Date", "Client", "Loan", "Amount", "Method", "Balance After", "Receipt"])

    def build_reports_tab(self):
        left = ttk.Frame(self.tab_reports, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="y", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_reports, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)
        ttk.Label(left, text="Generate Report", style="Header.TLabel").pack(anchor="w", pady=(0, 15))
        ttk.Label(left, text="Period:", style="Form.TLabel").pack(anchor="w")
        self.cmb_report_period = ttk.Combobox(left, values=["daily", "weekly", "monthly"], state="readonly")
        self.cmb_report_period.set("daily")
        self.cmb_report_period.pack(fill="x", pady=5)
        ttk.Label(left, text="Scope:", style="Form.TLabel").pack(anchor="w", pady=(10, 0))
        self.cmb_report_scope = ttk.Combobox(left, values=["system", "individual"], state="readonly")
        self.cmb_report_scope.set("system")
        self.cmb_report_scope.pack(fill="x", pady=5)
        ttk.Label(left, text="Client National ID (if individual):", style="Form.TLabel").pack(anchor="w", pady=(10, 0))
        self.ent_report_client_nid = ttk.Entry(left)
        self.ent_report_client_nid.pack(fill="x", pady=5)
        self.btn(left, "Generate Report", self.generate_report_action, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Daily Evaluation", self.run_daily_evaluation, self.COLORS["success"], padx=10, pady=6).pack(fill="x")
        ttk.Label(right, text="Report Output", style="RightHeader.TLabel").pack(anchor="w")
        self.txt_report = scrolledtext.ScrolledText(right, bg=self.COLORS["panel"], fg=self.COLORS["text"],
                                                    font=("Consolas", 10), insertbackground=self.COLORS["text"])
        self.txt_report.pack(fill="both", expand=True, pady=10)

    def build_charts_tab(self):
        left = ttk.Frame(self.tab_charts, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="y", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_charts, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)
        ttk.Label(left, text="Chart Options", style="Header.TLabel").pack(anchor="w", pady=(0, 15))
        self.btn(left, "Payment Trends", lambda: self.show_chart("trends"), padx=10, pady=6).pack(fill="x", pady=3)
        self.btn(left, "Payment Methods", lambda: self.show_chart("methods"), padx=10, pady=6).pack(fill="x", pady=3)
        self.btn(left, "System Overview", lambda: self.show_chart("overview"), padx=10, pady=6).pack(fill="x", pady=3)
        ttk.Label(left, text="Loan Code (balance chart):", style="Form.TLabel").pack(anchor="w", pady=(15, 5))
        self.ent_chart_loan = ttk.Entry(left)
        self.ent_chart_loan.pack(fill="x")
        self.btn(left, "Loan Balance Progress", lambda: self.show_chart("balance"), padx=10, pady=6).pack(fill="x", pady=5)
        self.chart_frame = tk.Frame(right, bg=self.COLORS["panel"])
        self.chart_frame.pack(fill="both", expand=True)

    def _make_tree(self, parent, columns, headings, height=12):
        frame = tk.Frame(parent, bg=self.COLORS["panel"])
        frame.pack(fill="both", expand=True, pady=5)
        scroll_y = ttk.Scrollbar(frame, orient="vertical")
        scroll_x = ttk.Scrollbar(frame, orient="horizontal")
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height,
                            yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        scroll_y.config(command=tree.yview)
        scroll_x.config(command=tree.xview)
        for col, heading in zip(columns, headings):
            tree.heading(col, text=heading, anchor="w")
            tree.column(col, width=120, stretch=True)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    def _scans_dir(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "id_scans")
        os.makedirs(path, exist_ok=True)
        return path

    def scan_id_camera(self):
        if not HAS_PIL:
            messagebox.showwarning("Camera Unavailable", "Install Pillow for camera scan.\nUse 'Upload ID Image' instead.")
            return
        if HAS_PYGRABBER:
            self._scan_id_camera_pygrabber()
        elif HAS_CV2:
            self._scan_id_camera_opencv()
        else:
            messagebox.showwarning(
                "Camera Unavailable",
                "Camera scan requires pygrabber on Windows.\n\n"
                "Install it with:\n  py -3 -m pip install pygrabber Pillow\n\n"
                "Or use 'Upload ID Image' instead.",
            )

    def _scan_id_camera_pygrabber(self):
        latest = {"img": None}
        graph = FilterGraph()

        def on_frame(image):
            latest["img"] = Image.fromarray(image).resize((600, 400))

        try:
            devices = graph.get_input_devices()
            if not devices:
                messagebox.showerror("Camera Error", "No camera detected on this computer.")
                return
            graph.add_video_input_device(0)
            graph.add_sample_grabber(on_frame)
            graph.add_null_render()
            graph.prepare_preview_graph()
            graph.run()
            for _ in range(10):
                graph.grab_frame()
                time.sleep(0.05)
        except Exception as exc:
            messagebox.showerror("Camera Error", f"Could not start camera:\n{exc}")
            try:
                graph.stop()
            except Exception:
                pass
            return

        win = tk.Toplevel(self.root)
        win.title("Scan National ID")
        win.configure(bg=self.COLORS["bg"])
        win.geometry("640x560")
        camera_name = graph.get_input_devices()[0] if graph.get_input_devices() else "Camera"
        tk.Label(win, text=f"Position National ID in frame ({camera_name})", bg=self.COLORS["bg"],
                 fg=self.COLORS["text"], font=("Segoe UI", 10)).pack(pady=5)
        video_label = tk.Label(win, bg=self.COLORS["panel"])
        video_label.pack(padx=10, pady=5)
        self.camera_running = True
        self.camera_graph = graph

        def update_frame():
            if not self.camera_running:
                return
            try:
                graph.grab_frame()
            except Exception:
                pass
            if latest["img"]:
                imgtk = ImageTk.PhotoImage(latest["img"])
                video_label.imgtk = imgtk
                video_label.configure(image=imgtk)
            win.after(80, update_frame)

        def stop_camera():
            self.camera_running = False
            if self.camera_graph:
                try:
                    self.camera_graph.stop()
                except Exception:
                    pass
                self.camera_graph = None

        def capture():
            if not latest["img"]:
                messagebox.showwarning("Capture Failed", "No camera frame available yet. Wait a moment and try again.")
                return
            nid = self.client_fields["national_id"].get().strip() or "unknown"
            path = os.path.join(self._scans_dir(), f"{nid}_{datetime.now().strftime('%Y%m%d%H%M%S')}.jpg")
            latest["img"].save(path, "JPEG", quality=92)
            self.scanned_id_path = path
            self.lbl_scan_status.config(text=f"ID captured: {os.path.basename(path)}", fg=self.COLORS["success"])
            stop_camera()
            win.destroy()
            messagebox.showinfo("Captured", "National ID image saved and will be stored with the client record.")

        btn_frame = tk.Frame(win, bg=self.COLORS["bg"])
        btn_frame.pack(pady=10)
        self.btn(btn_frame, "Capture", capture, self.COLORS["success"], padx=15, pady=6).pack(side="left", padx=5)
        self.btn(btn_frame, "Cancel", lambda: (stop_camera(), win.destroy()), self.COLORS["muted"],
                 padx=15, pady=6).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", lambda: (stop_camera(), win.destroy()))
        update_frame()

    def _scan_id_camera_opencv(self):
        win = tk.Toplevel(self.root)
        win.title("Scan National ID")
        win.configure(bg=self.COLORS["bg"])
        win.geometry("640x520")
        tk.Label(win, text="Position ID in frame and click Capture", bg=self.COLORS["bg"], fg=self.COLORS["text"]).pack(pady=5)
        video_label = tk.Label(win, bg=self.COLORS["panel"])
        video_label.pack(padx=10, pady=5)
        self.camera_cap = cv2.VideoCapture(0)
        if not self.camera_cap.isOpened():
            messagebox.showerror("Camera Error", "Could not open camera.")
            win.destroy()
            return
        self.camera_running = True

        def update_frame():
            if not self.camera_running:
                return
            ret, frame = self.camera_cap.read()
            if ret:
                img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).resize((600, 400))
                imgtk = ImageTk.PhotoImage(image=img)
                video_label.imgtk = imgtk
                video_label.configure(image=imgtk)
            win.after(30, update_frame)

        def stop_camera():
            self.camera_running = False
            if self.camera_cap:
                self.camera_cap.release()
                self.camera_cap = None

        def capture():
            ret, frame = self.camera_cap.read()
            if ret:
                nid = self.client_fields["national_id"].get().strip() or "unknown"
                path = os.path.join(self._scans_dir(), f"{nid}_{datetime.now().strftime('%Y%m%d%H%M%S')}.jpg")
                cv2.imwrite(path, frame)
                self.scanned_id_path = path
                self.lbl_scan_status.config(text=f"ID captured: {os.path.basename(path)}", fg=self.COLORS["success"])
                stop_camera()
                win.destroy()
                messagebox.showinfo("Captured", "National ID image saved and will be stored with the client record.")

        btn_frame = tk.Frame(win, bg=self.COLORS["bg"])
        btn_frame.pack(pady=10)
        self.btn(btn_frame, "Capture", capture, self.COLORS["success"], padx=15, pady=6).pack(side="left", padx=5)
        self.btn(btn_frame, "Cancel", lambda: (stop_camera(), win.destroy()), self.COLORS["muted"], padx=15, pady=6).pack(side="left")
        win.protocol("WM_DELETE_WINDOW", lambda: (stop_camera(), win.destroy()))
        update_frame()

    def upload_id_image(self):
        path = filedialog.askopenfilename(title="Select National ID Image",
                                          filetypes=[("Image files", "*.jpg *.jpeg *.png *.bmp"), ("All files", "*.*")])
        if path:
            nid = self.client_fields["national_id"].get().strip() or "unknown"
            dest = os.path.join(self._scans_dir(), f"{nid}_{datetime.now().strftime('%Y%m%d%H%M%S')}{os.path.splitext(path)[1]}")
            shutil.copy2(path, dest)
            self.scanned_id_path = dest
            self.lbl_scan_status.config(text=f"ID uploaded: {os.path.basename(dest)}", fg=self.COLORS["success"])

    def register_client(self):
        try:
            add_client(**{k: self.client_fields[k].get() for k in self.client_fields},
                       id_scan_path=self.scanned_id_path)
            messagebox.showinfo("Success", "Client registered successfully!")
            self.clear_client_form()
            self.refresh_clients()
        except ValueError as e:
            messagebox.showerror("Validation Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def clear_client_form(self):
        for ent in self.client_fields.values():
            ent.delete(0, tk.END)
        self.scanned_id_path = None
        self.lbl_scan_status.config(text="No ID scan captured", fg=self.COLORS["subtext"])

    def refresh_clients(self):
        self.ent_client_search.delete(0, tk.END)
        self._populate_clients(get_all_clients())

    def _populate_clients(self, clients):
        for item in self.tree_clients.get_children():
            self.tree_clients.delete(item)
        for c in clients:
            self.tree_clients.insert("", "end", iid=str(c["id"]), values=(
                c["id"], c["national_id"], f"{c['first_name']} {c['last_name']}",
                c["phone"], c["guarantor"], c["occupation"],
            ))

    def search_clients(self):
        query = self.ent_client_search.get().strip()
        self._populate_clients(get_all_clients() if not query else search_clients(self.cmb_client_search.get(), query))

    def delete_client(self):
        sel = self.tree_clients.selection()
        if not sel:
            messagebox.showwarning("Selection", "Select a client to delete.")
            return
        client_id = int(sel[0])
        client = get_client_by_id(client_id)
        if not client:
            messagebox.showerror("Error", "Client not found.")
            return
        name = client_full_name(client)
        if messagebox.askyesno(
            "Confirm Permanent Delete",
            f"Permanently delete {name} and ALL related records?\n\n"
            "This removes their loans, payments, installments, and reports.\n"
            "This action cannot be undone.",
        ):
            try:
                delete_client(client_id)
                self.refresh_clients()
                self.refresh_loans()
                self.refresh_payments()
                self.refresh_payment_loans()
                messagebox.showinfo("Deleted", f"{name} and all related records were removed.")
            except ValueError as e:
                messagebox.showerror("Error", str(e))
            except Exception as e:
                messagebox.showerror("Error", f"Could not delete client: {e}")

    def create_loan(self):
        try:
            client = get_client_by_national_id(self.ent_loan_client_nid.get())
            if not client:
                raise ValueError("Client not found. Register client first.")
            loan_code = generate_loan_code()
            loan_id = create_loan(client["id"], loan_code,
                                  float(self.loan_fields["principal"].get()),
                                  float(self.loan_fields["interest_rate"].get()),
                                  float(self.loan_fields["late_penalty_rate"].get()),
                                  int(self.loan_fields["term_months"].get()),
                                  self.loan_fields["granter_name"].get())
            loan = get_loan_by_id(loan_id)
            messagebox.showinfo("Loan Created",
                                f"Loan {loan_code} created.\nTotal repayable: UGX {loan['total_repayable']:,.2f}\n"
                                f"Monthly installment: UGX {loan['installment_amount']:,.2f}")
            self.clear_loan_form()
            self.refresh_loans()
            self.refresh_payment_loans()
        except ValueError as e:
            messagebox.showerror("Validation Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def clear_loan_form(self):
        self.ent_loan_client_nid.delete(0, tk.END)
        for ent in self.loan_fields.values():
            ent.delete(0, tk.END)

    def refresh_loans(self):
        mark_late_installments()
        for item in self.tree_loans.get_children():
            self.tree_loans.delete(item)
        for l in get_all_loans():
            self.tree_loans.insert("", "end", iid=str(l["id"]), values=(
                l["loan_code"], f"{l['first_name']} {l['last_name']}", f"{l['principal']:,.2f}",
                l["interest_rate"], f"{l['balance']:,.2f}", l["status"], l["term_months"],
            ))

    def show_loan_installments(self, event=None):
        sel = self.tree_loans.selection()
        if not sel:
            return
        for item in self.tree_installments.get_children():
            self.tree_installments.delete(item)
        for inst in get_installments(int(sel[0])):
            self.tree_installments.insert("", "end", values=(
                inst["installment_number"], inst["due_date"],
                f"{inst['amount_due']:,.2f}", f"{inst['amount_paid']:,.2f}", inst["status"],
            ))

    def on_tab_changed(self, event=None):
        if self.notebook.select() == str(self.tab_payments):
            self.refresh_payments_tab(silent=True)

    def refresh_payments_tab(self, silent=False):
        """Reload active loans dropdown and payment history table."""
        self.refresh_payment_loans()
        self.refresh_payments()
        if not silent:
            if self.cmb_pay_loan_code["values"]:
                messagebox.showinfo("Refreshed", "Loan list and payment history have been updated.")
            else:
                messagebox.showinfo(
                    "Refreshed",
                    "Payment data refreshed.\n\nNo active loans found. Create a loan in the Loans tab first.",
                )

    def refresh_payment_loans(self):
        active_loans = [l for l in get_all_loans() if l["status"] == "Active"]
        options = [
            f"{l['loan_code']} | {l['first_name']} {l['last_name']} | Bal: UGX {l['balance']:,.0f}"
            for l in active_loans
        ]
        self.cmb_pay_loan_code["values"] = options
        if not options:
            self.cmb_pay_loan_code.set("")
            self.lbl_pay_hint.config(
                text="No active loans available. Go to the Loans tab and create a loan first.",
                fg=self.COLORS["warning"],
            )
            return

        current_code = self._loan_code_from_payment_selection()
        match = next((o for o in options if o.startswith(current_code)), None) if current_code else None
        self.cmb_pay_loan_code.set(match or options[0])
        self.lbl_pay_hint.config(fg=self.COLORS["subtext"])
        self.on_payment_loan_selected()

    def _loan_code_from_payment_selection(self):
        selected = self.cmb_pay_loan_code.get().strip()
        if not selected:
            return ""
        return selected.split("|")[0].strip()

    def on_payment_loan_selected(self, event=None):
        try:
            loan = find_loan_by_code(self._loan_code_from_payment_selection())
        except ValueError:
            self.lbl_pay_hint.config(text="")
            return
        next_inst = get_next_due_installment(loan["id"])
        due_text = f"UGX {next_inst['amount_due']:,.0f} due {next_inst['due_date']}" if next_inst else "No installment due"
        self.lbl_pay_hint.config(
            text=f"Balance: UGX {loan['balance']:,.0f} | Installment: UGX {loan['installment_amount']:,.0f} | Next: {due_text}"
        )
        if not self.ent_pay_amount.get().strip() and next_inst:
            self.ent_pay_amount.delete(0, tk.END)
            self.ent_pay_amount.insert(0, f"{next_inst['amount_due']:.0f}")

    def process_payment_action(self):
        try:
            loan = find_loan_by_code(self._loan_code_from_payment_selection())
            amount = parse_amount(self.ent_pay_amount.get())
            payment_method = self.cmb_pay_method.get().strip()
            if not payment_method:
                raise ValueError("Please select a payment method.")
            result = process_payment(loan["id"], amount, payment_method,
                                     self.ent_pay_notes.get().strip() or None)
            self.last_receipt_path = result["receipt_path"]
            messagebox.showinfo("Payment Recorded",
                                f"Receipt: {result['receipt_number']}\nBalance after: UGX {result['balance_after']:,.2f}\n"
                                f"SMS sent to client.\n\nDeductions:\n  Penalty: UGX {result['applied_penalty']:,.2f}\n"
                                f"  Installments: UGX {result['applied_interest']:,.2f}\n  Principal: UGX {result['applied_principal']:,.2f}")
            self.ent_pay_amount.delete(0, tk.END)
            self.ent_pay_notes.delete(0, tk.END)
            self.refresh_payments()
            self.refresh_loans()
            self.refresh_payment_loans()
        except ValueError as e:
            messagebox.showerror("Validation Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def print_last_receipt(self):
        if not self.last_receipt_path or not os.path.exists(self.last_receipt_path):
            messagebox.showwarning("No Receipt", "Process a payment first to generate a receipt.")
            return
        try:
            os.startfile(self.last_receipt_path, "print")
        except Exception:
            with open(self.last_receipt_path, "r", encoding="utf-8") as f:
                messagebox.showinfo("Receipt", f.read())

    def refresh_payments(self):
        all_payments = []
        for loan in get_all_loans():
            for p in get_payments_for_loan(loan["id"]):
                p["client_name"] = f"{loan['first_name']} {loan['last_name']}"
                p["loan_code"] = loan["loan_code"]
                all_payments.append(p)
        all_payments.sort(key=lambda x: x["payment_date"], reverse=True)
        for item in self.tree_payments.get_children():
            self.tree_payments.delete(item)
        for p in all_payments:
            self.tree_payments.insert("", "end", values=(
                p["payment_date"][:19], p["client_name"], p["loan_code"],
                f"{p['amount']:,.2f}", p["payment_method"], f"{p['balance_after']:,.2f}", p["receipt_number"],
            ))

    def generate_report_action(self):
        try:
            scope = self.cmb_report_scope.get()
            client_id = None
            if scope == "individual":
                client = get_client_by_national_id(self.ent_report_client_nid.get())
                if not client:
                    raise ValueError("Client not found for individual report.")
                client_id = client["id"]
            content, _ = generate_report(self.cmb_report_period.get(), scope, client_id, datetime.now().date())
            self.txt_report.delete("1.0", tk.END)
            self.txt_report.insert(tk.END, content)
        except ValueError as e:
            messagebox.showerror("Error", str(e))

    def run_daily_evaluation(self):
        try:
            content, _ = get_daily_evaluation_report()
            self.txt_report.delete("1.0", tk.END)
            self.txt_report.insert(tk.END, content)
            self.notebook.select(self.tab_reports)
            messagebox.showinfo("Daily Evaluation", "Daily evaluation report generated.")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def show_chart(self, chart_type):
        try:
            if chart_type == "overview":
                fig = plot_system_overview()
            elif chart_type == "balance":
                loan = next((l for l in get_all_loans() if l["loan_code"] == self.ent_chart_loan.get().strip()), None)
                if not loan:
                    raise ValueError("Loan not found.")
                fig = plot_loan_balance_progress(loan["id"])
            else:
                start, end = get_date_range_for_period("monthly")
                payments = get_payments_by_date_range(start, end)
                fig = plot_payment_trends(payments) if chart_type == "trends" else plot_payment_methods(payments)
            embed_chart(self.chart_frame, fig)
            self.notebook.select(self.tab_charts)
        except ValueError as e:
            messagebox.showerror("Chart Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def refresh_all(self):
        self.refresh_clients()
        self.refresh_loans()
        self.refresh_payments()
        self.refresh_payment_loans()

    def run_diagnostics(self):
        import io
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(
            unittest.TestLoader().loadTestsFromTestCase(TestLiftFunds))
        output = stream.getvalue()
        (messagebox.showinfo if result.wasSuccessful() else messagebox.showerror)(
            "Diagnostics", f"{'All tests passed!' if result.wasSuccessful() else 'Failures detected!'}\n\n{output}")


# ==============================================================================
# UNIT TESTS
# ==============================================================================

class TestLiftFunds(unittest.TestCase):
    def setUp(self):
        self.tmp_fd, self.tmp_path = tempfile.mkstemp(suffix=".db")
        os.close(self.tmp_fd)
        self._orig_file = DB_FILE
        self._orig_get = get_db_path
        globals()["DB_FILE"] = os.path.basename(self.tmp_path)
        globals()["get_db_path"] = lambda: self.tmp_path
        init_database()

    def tearDown(self):
        globals()["DB_FILE"] = self._orig_file
        globals()["get_db_path"] = self._orig_get
        if os.path.exists(self.tmp_path):
            os.remove(self.tmp_path)

    def test_client_and_loan_flow(self):
        cid = add_client("CM12345678", "John", "Doe", "Jane Doe", "+256700000001", "Kampala", "Teacher")
        loan_id = create_loan(cid, "LF-TEST-001", 1000000, 5, 2, 6, "Admin")
        loan = get_loan_by_id(loan_id)
        self.assertEqual(loan["status"], "Active")
        self.assertGreater(loan["total_repayable"], loan["principal"])

    def test_payment_reduces_balance(self):
        cid = add_client("CM87654321", "Mary", "Smith", "Bob Smith", "+256700000002", "Entebbe", "Trader")
        loan_id = create_loan(cid, "LF-TEST-002", 500000, 5, 2, 4, "Admin")
        loan = get_loan_by_id(loan_id)
        result = process_payment(loan_id, loan["installment_amount"], "MTN Mobile Money")
        self.assertLess(result["balance_after"], loan["total_repayable"])

    def test_duplicate_national_id(self):
        add_client("CM11111111", "A", "B", "G", "+256700000003", "Addr", "Occ")
        with self.assertRaises(ValueError):
            add_client("CM11111111", "C", "D", "G", "+256700000004", "Addr", "Occ")


# ==============================================================================
# MAIN ENTRY POINT
# ==============================================================================

def main():
    init_database()
    if len(sys.argv) > 1:
        arg = sys.argv[1].lower()
        if arg in ("--test", "-t"):
            suite = unittest.TestLoader().loadTestsFromTestCase(TestLiftFunds)
            sys.exit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
        if arg in ("--help", "-h"):
            print(__doc__)
            sys.exit(0)
        print(f"Unknown argument: {sys.argv[1]}")
        sys.exit(1)
    root = tk.Tk()
    LiftFundsApp(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nProgram interrupted. Goodbye!")
        sys.exit(0)
