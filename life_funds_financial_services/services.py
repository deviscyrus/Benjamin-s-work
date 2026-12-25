"""Business logic: payments, penalties, SMS, and receipts."""

import os
import uuid
from datetime import datetime, timedelta

import database as db


PAYMENT_METHODS = ["MTN Mobile Money", "Airtel Money", "Visa Card", "Cash"]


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
    installments = db.get_installments(loan_id)
    return [
        inst for inst in installments
        if inst["status"] in ("Late", "Partial", "Pending") and inst["due_date"] < as_of_date
    ]


def get_next_due_installment(loan_id):
    installments = db.get_installments(loan_id)
    for inst in installments:
        if inst["status"] in ("Pending", "Partial", "Late"):
            return inst
    return None


def process_payment(loan_id, amount, payment_method, notes=None):
    with db.transaction():
        return _process_payment(loan_id, amount, payment_method, notes)


def _process_payment(loan_id, amount, payment_method, notes=None):
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    if payment_method not in PAYMENT_METHODS:
        raise ValueError(f"Invalid payment method. Choose from: {', '.join(PAYMENT_METHODS)}")

    db.mark_late_installments()
    loan = db.get_loan_by_id(loan_id, for_update=True)
    if not loan:
        raise ValueError("Loan not found.")
    if loan["status"] != "Active":
        raise ValueError("Cannot accept payment on a closed loan.")

    client = db.get_client_by_id(loan["client_id"])
    remaining = round(float(amount), 2)
    applied_penalty = 0.0
    applied_interest = 0.0
    applied_principal = 0.0

    late_installments = get_late_installments(loan_id)
    penalty_due = calculate_late_penalty(loan, late_installments)
    if penalty_due > 0 and remaining > 0:
        applied_penalty = round(min(remaining, penalty_due), 2)
        remaining = round(remaining - applied_penalty, 2)

    installments = db.get_installments(loan_id)
    for inst in installments:
        if remaining <= 0:
            break
        if inst["status"] == "Paid":
            continue

        owed = round(inst["amount_due"] - inst["amount_paid"], 2)
        if owed <= 0:
            continue

        pay = round(min(remaining, owed), 2)
        new_paid = round(inst["amount_paid"] + pay, 2)
        remaining = round(remaining - pay, 2)

        if new_paid >= inst["amount_due"]:
            status = "Paid"
            paid_date = datetime.now().strftime("%Y-%m-%d")
        else:
            status = "Partial"
            paid_date = inst.get("paid_date")

        db.update_installment(inst["id"], new_paid, status, paid_date)
        applied_interest += pay

    if remaining > 0:
        applied_principal = remaining
        remaining = 0.0

    total_applied = round(applied_penalty + applied_interest + applied_principal, 2)
    new_balance = round(max(loan["balance"] - total_applied, 0), 2)
    new_status = "Completed" if new_balance <= 0 else "Active"
    db.update_loan_balance(loan_id, new_balance, new_status)

    receipt_number = generate_receipt_number()
    payment_id = db.add_payment(
        loan_id=loan_id,
        client_id=loan["client_id"],
        amount=amount,
        payment_method=payment_method,
        applied_to_principal=applied_principal,
        applied_to_interest=applied_interest,
        applied_to_penalty=applied_penalty,
        balance_after=new_balance,
        receipt_number=receipt_number,
        notes=notes,
    )

    next_inst = get_next_due_installment(loan_id)
    next_due_text = next_inst["due_date"] if next_inst else "N/A (Loan completed)"
    sms_message = (
        f"Life Funds: Payment of UGX {amount:,.2f} received via {payment_method}. "
        f"Balance: UGX {new_balance:,.2f}. Next installment due: {next_due_text}."
    )
    send_sms(client["phone"], sms_message)

    receipt_path = save_receipt(
        receipt_number=receipt_number,
        client=client,
        loan=loan,
        amount=amount,
        payment_method=payment_method,
        applied_penalty=applied_penalty,
        applied_interest=applied_interest,
        applied_principal=applied_principal,
        balance_after=new_balance,
    )

    return {
        "payment_id": payment_id,
        "receipt_number": receipt_number,
        "receipt_path": receipt_path,
        "balance_after": new_balance,
        "applied_penalty": applied_penalty,
        "applied_interest": applied_interest,
        "applied_principal": applied_principal,
        "sms_message": sms_message,
        "loan_status": new_status,
    }


def send_sms(phone, message):
    """Simulated SMS gateway. Logs to database and console."""
    try:
        print(f"[SMS -> {phone}] {message}")
        db.log_sms(phone, message, "Sent")
        return True
    except Exception as exc:
        db.log_sms(phone, message, f"Failed: {exc}")
        return False


def save_receipt(receipt_number, client, loan, amount, payment_method,
                 applied_penalty, applied_interest, applied_principal, balance_after):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    receipts_dir = os.path.join(script_dir, "receipts")
    os.makedirs(receipts_dir, exist_ok=True)

    path = os.path.join(receipts_dir, f"{receipt_number}.txt")
    lines = [
        "=" * 50,
        "   LIFE FUNDS FINANCIAL SERVICES",
        "           PAYMENT RECEIPT",
        "=" * 50,
        f"Receipt No:     {receipt_number}",
        f"Date:           {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Client:         {client_full_name(client)}",
        f"National ID:    {client['national_id']}",
        f"Phone:          {client['phone']}",
        f"Loan Code:      {loan['loan_code']}",
        "-" * 50,
        f"Amount Paid:    UGX {amount:,.2f}",
        f"Payment Method: {payment_method}",
        "-" * 50,
        f"Applied Penalty:  UGX {applied_penalty:,.2f}",
        f"Applied Interest: UGX {applied_interest:,.2f}",
        f"Applied Principal:UGX {applied_principal:,.2f}",
        "-" * 50,
        f"Balance After:  UGX {balance_after:,.2f}",
        "=" * 50,
        "Thank you for your payment.",
        "=" * 50,
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def get_date_range_for_period(period, reference_date=None):
    reference_date = reference_date or datetime.now().date()
    if period == "daily":
        start = reference_date
        end = reference_date
    elif period == "weekly":
        start = reference_date - timedelta(days=reference_date.weekday())
        end = start + timedelta(days=6)
    elif period == "monthly":
        start = reference_date.replace(day=1)
        if reference_date.month == 12:
            end = reference_date.replace(year=reference_date.year + 1, month=1, day=1) - timedelta(days=1)
        else:
            end = reference_date.replace(month=reference_date.month + 1, day=1) - timedelta(days=1)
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

    lines = [
        title,
        "=" * 60,
        f"Total Transactions: {len(payments)}",
        f"Total Amount:       UGX {total:,.2f}",
        "-" * 60,
        "Breakdown by Payment Method:",
    ]
    for method, amt in sorted(by_method.items()):
        lines.append(f"  {method}: UGX {amt:,.2f}")
    lines.append("-" * 60)
    lines.append("Transaction Details:")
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
    payments = db.get_payments_by_date_range(start, end, client_id if scope == "individual" else None)

    if scope == "individual" and client_id:
        client = db.get_client_by_id(client_id)
        title = f"INDIVIDUAL {period.upper()} REPORT - {client_full_name(client)} ({start} to {end})"
    else:
        title = f"SYSTEM {period.upper()} REPORT ({start} to {end})"

    content = build_transaction_report(payments, title)
    db.save_report(start, period, scope, content, client_id)
    return content, payments
