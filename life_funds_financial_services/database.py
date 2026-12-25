"""SQLite database layer for Life Funds Financial Services."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DB_FILE = "life_funds.db"


def get_db_path():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(script_dir, "data", DB_FILE)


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
        ("First name", first_name),
        ("Last name", last_name),
        ("Guarantor", guarantor),
        ("Phone", phone),
        ("Address", address),
        ("Occupation", occupation),
    ]:
        if not str(value).strip():
            raise ValueError(f"{field_name} cannot be empty.")

    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM clients WHERE LOWER(national_id) = LOWER(?)",
            (national_id,),
        ).fetchone()
        if existing:
            raise ValueError(f"Client with National ID '{national_id}' already exists.")

        cursor = conn.execute(
            """
            INSERT INTO clients (national_id, first_name, last_name, guarantor, phone, address, occupation, id_scan_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                national_id,
                first_name.strip(),
                last_name.strip(),
                guarantor.strip(),
                phone.strip(),
                address.strip(),
                occupation.strip(),
                id_scan_path,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return cursor.lastrowid


def get_all_clients():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM clients ORDER BY last_name, first_name"
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def search_clients(field, query):
    allowed = {
        "national_id": "national_id",
        "name": "first_name || ' ' || last_name",
        "phone": "phone",
        "guarantor": "guarantor",
        "occupation": "occupation",
    }
    if field not in allowed:
        raise ValueError(f"Invalid search field: {field}")

    expr = allowed[field]
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM clients WHERE LOWER({expr}) LIKE ? ORDER BY last_name, first_name",
            (f"%{query.strip().lower()}%",),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_client_by_id(client_id):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
        return row_to_dict(row)


def get_client_by_national_id(national_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM clients WHERE LOWER(national_id) = LOWER(?)",
            (national_id.strip(),),
        ).fetchone()
        return row_to_dict(row)


def delete_client(client_id):
    with get_connection() as conn:
        active = conn.execute(
            "SELECT COUNT(*) FROM loans WHERE client_id = ? AND status = 'Active'",
            (client_id,),
        ).fetchone()[0]
        if active:
            raise ValueError("Cannot delete client with active loans.")
        conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))


def create_loan(client_id, loan_code, principal, interest_rate, late_penalty_rate, term_months, granter_name, loan_date=None):
    if principal <= 0:
        raise ValueError("Loan amount must be greater than zero.")
    if term_months <= 0:
        raise ValueError("Loan term must be at least 1 month.")
    if interest_rate < 0 or late_penalty_rate < 0:
        raise ValueError("Rates cannot be negative.")

    total_interest = principal * (interest_rate / 100) * term_months
    total_repayable = round(principal + total_interest, 2)
    installment_amount = round(total_repayable / term_months, 2)
    loan_date = loan_date or datetime.now().strftime("%Y-%m-%d")

    with get_connection() as conn:
        dup = conn.execute("SELECT id FROM loans WHERE loan_code = ?", (loan_code.strip(),)).fetchone()
        if dup:
            raise ValueError(f"Loan code '{loan_code}' already exists.")

        cursor = conn.execute(
            """
            INSERT INTO loans (
                client_id, loan_code, principal, interest_rate, late_penalty_rate,
                term_months, installment_amount, total_repayable, balance, status,
                loan_date, granter_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active', ?, ?)
            """,
            (
                client_id,
                loan_code.strip(),
                principal,
                interest_rate,
                late_penalty_rate,
                term_months,
                installment_amount,
                total_repayable,
                total_repayable,
                loan_date,
                granter_name.strip(),
            ),
        )
        loan_id = cursor.lastrowid

        from datetime import date, timedelta
        start = datetime.strptime(loan_date, "%Y-%m-%d").date()
        for i in range(1, term_months + 1):
            due = start + timedelta(days=30 * i)
            conn.execute(
                """
                INSERT INTO installments (loan_id, installment_number, due_date, amount_due, amount_paid, status)
                VALUES (?, ?, ?, ?, 0, 'Pending')
                """,
                (loan_id, i, due.isoformat(), installment_amount),
            )

        return loan_id


def get_all_loans():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT l.*, c.first_name, c.last_name, c.national_id, c.phone
            FROM loans l
            JOIN clients c ON c.id = l.client_id
            ORDER BY l.loan_date DESC
            """
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_loan_by_id(loan_id):
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT l.*, c.first_name, c.last_name, c.national_id, c.phone
            FROM loans l
            JOIN clients c ON c.id = l.client_id
            WHERE l.id = ?
            """,
            (loan_id,),
        ).fetchone()
        return row_to_dict(row)


def get_loans_by_client(client_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM loans WHERE client_id = ? ORDER BY loan_date DESC",
            (client_id,),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_installments(loan_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM installments WHERE loan_id = ? ORDER BY installment_number",
            (loan_id,),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def update_installment(installment_id, amount_paid, status, paid_date=None):
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE installments
            SET amount_paid = ?, status = ?, paid_date = ?
            WHERE id = ?
            """,
            (amount_paid, status, paid_date, installment_id),
        )


def update_loan_balance(loan_id, balance, status=None):
    with get_connection() as conn:
        if status:
            conn.execute(
                "UPDATE loans SET balance = ?, status = ? WHERE id = ?",
                (balance, status, loan_id),
            )
        else:
            conn.execute("UPDATE loans SET balance = ? WHERE id = ?", (balance, loan_id))


def add_payment(loan_id, client_id, amount, payment_method, applied_to_principal, applied_to_interest,
                applied_to_penalty, balance_after, receipt_number, notes=None):
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO payments (
                loan_id, client_id, amount, payment_method,
                applied_to_principal, applied_to_interest, applied_to_penalty,
                balance_after, receipt_number, payment_date, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                loan_id,
                client_id,
                amount,
                payment_method,
                applied_to_principal,
                applied_to_interest,
                applied_to_penalty,
                balance_after,
                receipt_number,
                datetime.now().isoformat(timespec="seconds"),
                notes,
            ),
        )
        return cursor.lastrowid


def get_payments_for_loan(loan_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM payments WHERE loan_id = ? ORDER BY payment_date DESC",
            (loan_id,),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_payments_by_date_range(start_date, end_date, client_id=None):
    with get_connection() as conn:
        if client_id:
            rows = conn.execute(
                """
                SELECT p.*, c.first_name, c.last_name, l.loan_code
                FROM payments p
                JOIN clients c ON c.id = p.client_id
                JOIN loans l ON l.id = p.loan_id
                WHERE date(p.payment_date) BETWEEN date(?) AND date(?)
                  AND p.client_id = ?
                ORDER BY p.payment_date DESC
                """,
                (start_date, end_date, client_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT p.*, c.first_name, c.last_name, l.loan_code
                FROM payments p
                JOIN clients c ON c.id = p.client_id
                JOIN loans l ON l.id = p.loan_id
                WHERE date(p.payment_date) BETWEEN date(?) AND date(?)
                ORDER BY p.payment_date DESC
                """,
                (start_date, end_date),
            ).fetchall()
        return [row_to_dict(r) for r in rows]


def log_sms(phone, message, status="Sent"):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO sms_logs (phone, message, sent_at, status) VALUES (?, ?, ?, ?)",
            (phone, message, datetime.now().isoformat(timespec="seconds"), status),
        )


def get_sms_logs(limit=100):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM sms_logs ORDER BY sent_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def save_report(report_date, report_type, scope, content, client_id=None):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO daily_reports (report_date, report_type, scope, client_id, content, generated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                report_date,
                report_type,
                scope,
                client_id,
                content,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def get_reports(report_type=None, scope=None, client_id=None):
    with get_connection() as conn:
        query = "SELECT * FROM daily_reports WHERE 1=1"
        params = []
        if report_type:
            query += " AND report_type = ?"
            params.append(report_type)
        if scope:
            query += " AND scope = ?"
            params.append(scope)
        if client_id:
            query += " AND client_id = ?"
            params.append(client_id)
        query += " ORDER BY generated_at DESC"
        rows = conn.execute(query, params).fetchall()
        return [row_to_dict(r) for r in rows]


def mark_late_installments(as_of_date=None):
    as_of_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE installments
            SET status = 'Late'
            WHERE status IN ('Pending', 'Partial')
              AND date(due_date) < date(?)
            """,
            (as_of_date,),
        )
