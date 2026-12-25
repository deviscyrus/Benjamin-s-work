"""SQLite database layer for Life Funds Financial Services."""

import os
import sqlite3
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timedelta

DB_FILE = "life_funds.db"
_active_connection = ContextVar("active_database_connection", default=None)


class _Connection:
    def __init__(self, raw_connection, is_postgres):
        self.raw_connection = raw_connection
        self.is_postgres = is_postgres

    def execute(self, query, params=()):
        if self.is_postgres:
            query = query.replace("?", "%s")
        return self.raw_connection.execute(query, params)


def get_db_path():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(script_dir, "data", DB_FILE)


@contextmanager
def get_connection():
    connection = _active_connection.get()
    if connection is not None:
        yield connection
        return

    with transaction() as connection:
        yield connection


@contextmanager
def transaction():
    existing_connection = _active_connection.get()
    if existing_connection is not None:
        yield existing_connection
        return

    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError(
                "DATABASE_URL is set, but psycopg is not installed. "
                "Install the PostgreSQL dependencies from requirements.txt."
            ) from exc

        if database_url.startswith("postgres://"):
            database_url = "postgresql://" + database_url[len("postgres://"):]
        raw_connection = psycopg.connect(database_url, row_factory=dict_row)
        connection = _Connection(raw_connection, is_postgres=True)
    else:
        db_path = get_db_path()
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        raw_connection = sqlite3.connect(db_path)
        raw_connection.row_factory = sqlite3.Row
        raw_connection.execute("PRAGMA foreign_keys = ON")
        connection = _Connection(raw_connection, is_postgres=False)

    token = _active_connection.set(connection)
    try:
        yield connection
        raw_connection.commit()
    except Exception:
        raw_connection.rollback()
        raise
    finally:
        _active_connection.reset(token)
        raw_connection.close()


def init_database():
    is_postgres = bool(os.environ.get("DATABASE_URL"))
    id_column = "BIGSERIAL PRIMARY KEY" if is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    boolean_type = "BOOLEAN" if is_postgres else "INTEGER"
    image_type = "BYTEA" if is_postgres else "BLOB"
    real_type = "DOUBLE PRECISION" if is_postgres else "REAL"

    statements = [
        f"""
        CREATE TABLE IF NOT EXISTS clients (
            id {id_column},
            national_id TEXT NOT NULL UNIQUE,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            guarantor TEXT NOT NULL,
            phone TEXT NOT NULL,
            address TEXT NOT NULL,
            occupation TEXT NOT NULL,
            id_scan_path TEXT,
            created_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS loans (
            id {id_column},
            client_id BIGINT NOT NULL REFERENCES clients(id),
            loan_code TEXT NOT NULL UNIQUE,
            principal {real_type} NOT NULL,
            interest_rate {real_type} NOT NULL,
            late_penalty_rate {real_type} NOT NULL,
            term_months INTEGER NOT NULL,
            installment_amount {real_type} NOT NULL,
            total_repayable {real_type} NOT NULL,
            balance {real_type} NOT NULL,
            status TEXT NOT NULL DEFAULT 'Active',
            loan_date TEXT NOT NULL,
            granter_name TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS installments (
            id {id_column},
            loan_id BIGINT NOT NULL REFERENCES loans(id),
            installment_number INTEGER NOT NULL,
            due_date TEXT NOT NULL,
            amount_due {real_type} NOT NULL,
            amount_paid {real_type} NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Pending',
            paid_date TEXT
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS payments (
            id {id_column},
            loan_id BIGINT NOT NULL REFERENCES loans(id),
            client_id BIGINT NOT NULL REFERENCES clients(id),
            amount {real_type} NOT NULL,
            payment_method TEXT NOT NULL,
            applied_to_principal {real_type} NOT NULL DEFAULT 0,
            applied_to_interest {real_type} NOT NULL DEFAULT 0,
            applied_to_penalty {real_type} NOT NULL DEFAULT 0,
            balance_after {real_type} NOT NULL,
            receipt_number TEXT NOT NULL UNIQUE,
            payment_date TEXT NOT NULL,
            notes TEXT
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS sms_logs (
            id {id_column},
            phone TEXT NOT NULL,
            message TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            status TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS daily_reports (
            id {id_column},
            report_date TEXT NOT NULL,
            report_type TEXT NOT NULL,
            scope TEXT NOT NULL,
            client_id BIGINT REFERENCES clients(id),
            content TEXT NOT NULL,
            generated_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS client_id_images (
            id {id_column},
            client_id BIGINT NOT NULL UNIQUE REFERENCES clients(id) ON DELETE CASCADE,
            file_name TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            image_data {image_type} NOT NULL,
            uploaded_at TEXT NOT NULL
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS staff_users (
            id {id_column},
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'staff')),
            is_active {boolean_type} NOT NULL DEFAULT {'TRUE' if is_postgres else '1'},
            created_at TEXT NOT NULL
        )
        """,
    ]
    with get_connection() as conn:
        for statement in statements:
            conn.execute(statement)


def _inserted_id(cursor):
    row = cursor.fetchone()
    return row["id"]


def row_to_dict(row):
    return dict(row) if row else None


def add_client(
    national_id,
    first_name,
    last_name,
    guarantor,
    phone,
    address,
    occupation,
    id_scan_path=None,
    id_scan_data=None,
    id_scan_filename=None,
    id_scan_mime_type=None,
):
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
            RETURNING id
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
        client_id = _inserted_id(cursor)
        if id_scan_data is not None:
            conn.execute(
                """
                INSERT INTO client_id_images (client_id, file_name, mime_type, image_data, uploaded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    client_id,
                    id_scan_filename or "client-id",
                    id_scan_mime_type or "application/octet-stream",
                    id_scan_data,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
        return client_id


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
        row = conn.execute(
            "SELECT COUNT(*) AS loan_count FROM loans WHERE client_id = ?",
            (client_id,),
        ).fetchone()
        if row["loan_count"]:
            raise ValueError("Cannot delete a client with loan history.")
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
            RETURNING id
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
        loan_id = _inserted_id(cursor)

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


def get_loan_by_id(loan_id, for_update=False):
    with get_connection() as conn:
        query = """
            SELECT l.*, c.first_name, c.last_name, c.national_id, c.phone
            FROM loans l
            JOIN clients c ON c.id = l.client_id
            WHERE l.id = ?
        """
        if for_update and conn.is_postgres:
            query += " FOR UPDATE"
        row = conn.execute(query, (loan_id,)).fetchone()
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
            RETURNING id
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
        return _inserted_id(cursor)


def get_payments_for_loan(loan_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM payments WHERE loan_id = ? ORDER BY payment_date DESC",
            (loan_id,),
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_all_payments():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT p.*, c.first_name, c.last_name, l.loan_code
            FROM payments p
            JOIN clients c ON c.id = p.client_id
            JOIN loans l ON l.id = p.loan_id
            ORDER BY p.payment_date DESC
            """
        ).fetchall()
        return [row_to_dict(r) for r in rows]


def get_payments_by_date_range(start_date, end_date, client_id=None):
    end_exclusive = (
        datetime.strptime(end_date, "%Y-%m-%d").date() + timedelta(days=1)
    ).isoformat()
    with get_connection() as conn:
        if client_id:
            rows = conn.execute(
                """
                SELECT p.*, c.first_name, c.last_name, l.loan_code
                FROM payments p
                JOIN clients c ON c.id = p.client_id
                JOIN loans l ON l.id = p.loan_id
                WHERE p.payment_date >= ? AND p.payment_date < ?
                  AND p.client_id = ?
                ORDER BY p.payment_date DESC
                """,
                (start_date, end_exclusive, client_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT p.*, c.first_name, c.last_name, l.loan_code
                FROM payments p
                JOIN clients c ON c.id = p.client_id
                JOIN loans l ON l.id = p.loan_id
                WHERE p.payment_date >= ? AND p.payment_date < ?
                ORDER BY p.payment_date DESC
                """,
                (start_date, end_exclusive),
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


def get_client_id_image(client_id):
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT file_name, mime_type, image_data
            FROM client_id_images
            WHERE client_id = ?
            """,
            (client_id,),
        ).fetchone()
        return row_to_dict(row)


def create_staff_user(username, password_hash, role="staff"):
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO staff_users (username, password_hash, role, created_at)
            VALUES (?, ?, ?, ?)
            RETURNING id
            """,
            (
                username.strip().lower(),
                password_hash,
                role,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return _inserted_id(cursor)


def get_staff_user(username):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM staff_users WHERE username = ?",
            (username.strip().lower(),),
        ).fetchone()
        return row_to_dict(row)


def get_staff_users():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, username, role, is_active, created_at FROM staff_users ORDER BY username"
        ).fetchall()
        return [row_to_dict(row) for row in rows]


def count_staff_users():
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS user_count FROM staff_users").fetchone()
        return row["user_count"]


def set_staff_user_active(user_id, is_active):
    with get_connection() as conn:
        user = conn.execute(
            "SELECT role, is_active FROM staff_users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not user:
            raise ValueError("Staff account not found.")
        if not is_active and user["role"] == "admin" and user["is_active"]:
            row = conn.execute(
                "SELECT COUNT(*) AS admin_count FROM staff_users "
                "WHERE role = 'admin' AND is_active = TRUE"
            ).fetchone()
            if row["admin_count"] <= 1:
                raise ValueError("Cannot deactivate the last active administrator.")
        conn.execute(
            "UPDATE staff_users SET is_active = ? WHERE id = ?",
            (is_active, user_id),
        )


def mark_late_installments(as_of_date=None):
    as_of_date = as_of_date or datetime.now().strftime("%Y-%m-%d")
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE installments
            SET status = 'Late'
            WHERE status IN ('Pending', 'Partial')
              AND due_date < ?
            """,
            (as_of_date,),
        )
