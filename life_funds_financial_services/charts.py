"""Report generation and chart plotting for Life Funds Financial Services."""

from datetime import datetime

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import database as db
import services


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

    labels = list(by_method.keys())
    values = list(by_method.values())
    colors = ["#4e89ae", "#438a5e", "#b83b5e", "#e8a838"]

    fig, ax = plt.subplots(figsize=(6, 4), facecolor="#2a2a35")
    ax.set_facecolor("#2a2a35")
    wedges, texts, autotexts = ax.pie(
        values, labels=labels, autopct="%1.1f%%",
        colors=colors[:len(labels)], textprops={"color": "#ffffff"},
    )
    for t in autotexts:
        t.set_color("#ffffff")
    ax.set_title(title, color="#ffffff", fontsize=12, fontweight="bold")
    plt.tight_layout()
    return fig


def plot_loan_balance_progress(loan_id):
    loan = db.get_loan_by_id(loan_id)
    if not loan:
        raise ValueError("Loan not found.")

    payments = db.get_payments_for_loan(loan_id)
    if not payments:
        balances = [loan["total_repayable"]]
        labels = ["Start"]
    else:
        balances = [loan["total_repayable"]]
        labels = ["Start"]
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
    loans = db.get_all_loans()
    active = sum(1 for l in loans if l["status"] == "Active")
    completed = sum(1 for l in loans if l["status"] == "Completed")
    total_outstanding = sum(l["balance"] for l in loans if l["status"] == "Active")

    fig, axes = plt.subplots(1, 2, figsize=(10, 4), facecolor="#2a2a35")

    ax1 = axes[0]
    ax1.set_facecolor("#2a2a35")
    ax1.bar(["Active", "Completed"], [active, completed], color=["#4e89ae", "#438a5e"])
    ax1.set_title("Loan Status Overview", color="#ffffff", fontweight="bold")
    ax1.tick_params(colors="#ffffff")

    ax2 = axes[1]
    ax2.set_facecolor("#2a2a35")
    ax2.bar(["Outstanding Balance"], [total_outstanding], color="#b83b5e")
    ax2.set_title("Total Outstanding (UGX)", color="#ffffff", fontweight="bold")
    ax2.tick_params(colors="#ffffff")

    plt.tight_layout()
    return fig


def embed_chart(parent, fig):
    for widget in parent.winfo_children():
        widget.destroy()
    canvas = FigureCanvasTkAgg(fig, master=parent)
    canvas.draw()
    canvas.get_tk_widget().pack(fill="both", expand=True)
    return canvas


def get_daily_evaluation_report():
    today = datetime.now().strftime("%Y-%m-%d")
    db.mark_late_installments(today)
    content, payments = services.generate_report("daily", "system", reference_date=datetime.now().date())

    loans = db.get_all_loans()
    late_count = 0
    for loan in loans:
        if loan["status"] == "Active":
            late = services.get_late_installments(loan["id"], today)
            late_count += len(late)

    summary = [
        content,
        "",
        "DAILY EVALUATION SUMMARY",
        "-" * 60,
        f"Active Loans:           {sum(1 for l in loans if l['status'] == 'Active')}",
        f"Completed Loans:        {sum(1 for l in loans if l['status'] == 'Completed')}",
        f"Late Installments Today:{late_count}",
        f"Payments Today:         {len(payments)}",
        f"Total Collected Today:  UGX {sum(p['amount'] for p in payments):,.2f}",
        "-" * 60,
    ]
    return "\n".join(summary), payments
