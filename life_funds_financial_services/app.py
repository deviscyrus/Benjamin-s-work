"""Streamlit web application for Life Funds Financial Services."""

import os
import time
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import streamlit as st

import auth
import database as db
import services

_MAX_ID_IMAGE_BYTES = 5 * 1024 * 1024
_ID_IMAGE_TYPES = {"image/jpeg", "image/png", "image/bmp"}


def _client_label(client):
    return (
        f"{client['first_name']} {client['last_name']} "
        f"({client['national_id']})"
    )


def _loan_label(loan):
    return f"{loan['loan_code']} — {_client_label(loan)}"


def _money(amount):
    return f"UGX {amount:,.2f}"


def _show_login():
    st.title("Life Funds Financial Services")
    st.caption("Sign in with your staff account.")

    locked_until = st.session_state.get("login_locked_until", 0)
    if time.time() < locked_until:
        st.error("Too many failed sign-in attempts. Wait one minute and try again.")
        return

    with st.form("staff_login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")

    if submitted:
        user = auth.authenticate(username, password)
        if user:
            st.session_state["staff_user"] = user
            st.session_state["login_failures"] = 0
            st.rerun()
        failures = st.session_state.get("login_failures", 0) + 1
        st.session_state["login_failures"] = failures
        if failures >= 5:
            st.session_state["login_locked_until"] = time.time() + 60
        st.error("Invalid username or password.")


def _dashboard():
    st.header("Dashboard")
    db.mark_late_installments()
    clients = db.get_all_clients()
    loans = db.get_all_loans()
    active_loans = [loan for loan in loans if loan["status"] == "Active"]
    today = datetime.now().strftime("%Y-%m-%d")
    payments_today = db.get_payments_by_date_range(today, today)
    outstanding = sum(loan["balance"] for loan in active_loans)
    collected_today = sum(payment["amount"] for payment in payments_today)

    columns = st.columns(4)
    columns[0].metric("Clients", len(clients))
    columns[1].metric("Active loans", len(active_loans))
    columns[2].metric("Outstanding", _money(outstanding))
    columns[3].metric("Collected today", _money(collected_today))

    late_installment_count = sum(
        1
        for loan in active_loans
        for installment in db.get_installments(loan["id"])
        if installment["status"] == "Late"
    )
    st.metric("Late installments", late_installment_count)

    st.subheader("Recent payments")
    st.dataframe(
        [
            {
                "Date": payment["payment_date"][:19],
                "Client": f"{payment['first_name']} {payment['last_name']}",
                "Loan": payment["loan_code"],
                "Amount": _money(payment["amount"]),
                "Method": payment["payment_method"],
            }
            for payment in db.get_all_payments()[:10]
        ],
        hide_index=True,
        use_container_width=True,
    )


def _clients_page():
    st.header("Clients")
    with st.expander("Register a client", expanded=not db.get_all_clients()):
        with st.form("register_client", clear_on_submit=True):
            first, last = st.columns(2)
            national_id = first.text_input("National ID")
            first_name = last.text_input("First name")
            last_name = first.text_input("Last name")
            guarantor = last.text_input("Guarantor")
            phone = first.text_input("Telephone")
            occupation = last.text_input("Occupation")
            address = st.text_area("Address")
            uploaded_image = st.file_uploader(
                "Optional ID image (JPEG, PNG or BMP; max 5 MB)",
                type=["jpg", "jpeg", "png", "bmp"],
            )
            submitted = st.form_submit_button("Register client", type="primary")

        if submitted:
            try:
                image_data = uploaded_image.getvalue() if uploaded_image else None
                if image_data and len(image_data) > _MAX_ID_IMAGE_BYTES:
                    raise ValueError("ID images must be no larger than 5 MB.")
                if uploaded_image and uploaded_image.type not in _ID_IMAGE_TYPES:
                    raise ValueError("Upload an ID image in JPEG, PNG, or BMP format.")
                db.add_client(
                    national_id=national_id,
                    first_name=first_name,
                    last_name=last_name,
                    guarantor=guarantor,
                    phone=phone,
                    address=address,
                    occupation=occupation,
                    id_scan_data=image_data,
                    id_scan_filename=Path(uploaded_image.name).name if uploaded_image else None,
                    id_scan_mime_type=uploaded_image.type if uploaded_image else None,
                )
                st.success("Client registered.")
            except ValueError as exc:
                st.error(str(exc))

    clients = db.get_all_clients()
    search_columns = st.columns([1, 2])
    search_field = search_columns[0].selectbox(
        "Search by", ["name", "national_id", "phone", "guarantor", "occupation"]
    )
    query = search_columns[1].text_input("Search clients")
    shown_clients = db.search_clients(search_field, query) if query.strip() else clients
    st.dataframe(
        [
            {
                "ID": client["id"],
                "National ID": client["national_id"],
                "Name": f"{client['first_name']} {client['last_name']}",
                "Phone": client["phone"],
                "Guarantor": client["guarantor"],
                "Occupation": client["occupation"],
            }
            for client in shown_clients
        ],
        hide_index=True,
        use_container_width=True,
    )

    if clients:
        st.subheader("Client records")
        selected = st.selectbox("View or delete client", clients, format_func=_client_label)
        image = db.get_client_id_image(selected["id"])
        if image:
            st.image(image["image_data"], caption=image["file_name"], width=360)
            st.download_button(
                "Download ID image",
                data=image["image_data"],
                file_name=image["file_name"],
                mime=image["mime_type"],
            )
        confirm_delete = st.checkbox("Confirm client deletion")
        if st.button("Delete selected client", disabled=not confirm_delete):
            try:
                db.delete_client(selected["id"])
                st.success("Client deleted.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))


def _loans_page():
    st.header("Loans")
    clients = db.get_all_clients()
    if not clients:
        st.info("Register a client before creating a loan.")
        return

    with st.expander("Create a loan", expanded=False):
        with st.form("create_loan", clear_on_submit=True):
            client = st.selectbox("Client", clients, format_func=_client_label)
            amount_col, term_col = st.columns(2)
            principal = amount_col.number_input(
                "Loan amount (UGX)", min_value=0.01, value=100000.0, step=10000.0
            )
            term_months = term_col.number_input(
                "Term (months)", min_value=1, value=6, step=1
            )
            rate_col, penalty_col = st.columns(2)
            interest_rate = rate_col.number_input(
                "Interest rate (% per month)", min_value=0.0, value=5.0, step=0.5
            )
            late_penalty_rate = penalty_col.number_input(
                "Late penalty rate (%)", min_value=0.0, value=2.0, step=0.5
            )
            granter_name = st.text_input("Loan granter")
            submitted = st.form_submit_button("Create loan", type="primary")

        if submitted:
            try:
                loan_code = services.generate_loan_code()
                loan_id = db.create_loan(
                    client_id=client["id"],
                    loan_code=loan_code,
                    principal=principal,
                    interest_rate=interest_rate,
                    late_penalty_rate=late_penalty_rate,
                    term_months=term_months,
                    granter_name=granter_name,
                )
                loan = db.get_loan_by_id(loan_id)
                st.success(
                    f"Created {loan_code}. Total repayable: "
                    f"{_money(loan['total_repayable'])}; monthly installment: "
                    f"{_money(loan['installment_amount'])}."
                )
            except ValueError as exc:
                st.error(str(exc))

    db.mark_late_installments()
    loans = db.get_all_loans()
    st.dataframe(
        [
            {
                "Loan code": loan["loan_code"],
                "Client": f"{loan['first_name']} {loan['last_name']}",
                "Principal": _money(loan["principal"]),
                "Rate (%/month)": loan["interest_rate"],
                "Balance": _money(loan["balance"]),
                "Status": loan["status"],
                "Term (months)": loan["term_months"],
            }
            for loan in loans
        ],
        hide_index=True,
        use_container_width=True,
    )
    if loans:
        selected_loan = st.selectbox("Installment schedule", loans, format_func=_loan_label)
        st.dataframe(
            [
                {
                    "No.": item["installment_number"],
                    "Due date": item["due_date"],
                    "Due": _money(item["amount_due"]),
                    "Paid": _money(item["amount_paid"]),
                    "Status": item["status"],
                }
                for item in db.get_installments(selected_loan["id"])
            ],
            hide_index=True,
            use_container_width=True,
        )


def _payments_page():
    st.header("Payments")
    active_loans = [loan for loan in db.get_all_loans() if loan["status"] == "Active"]
    if active_loans:
        with st.form("record_payment", clear_on_submit=True):
            loan = st.selectbox("Loan", active_loans, format_func=_loan_label)
            amount = st.number_input(
                "Amount (UGX)", min_value=0.01, value=1000.0, step=1000.0
            )
            payment_method = st.selectbox("Payment method", services.PAYMENT_METHODS)
            notes = st.text_input("Notes")
            submitted = st.form_submit_button("Process payment", type="primary")

        if submitted:
            try:
                result = services.process_payment(
                    loan_id=loan["id"],
                    amount=amount,
                    payment_method=payment_method,
                    notes=notes.strip() or None,
                )
                st.success(
                    f"Payment recorded. Receipt {result['receipt_number']}; "
                    f"remaining balance {_money(result['balance_after'])}."
                )
                st.caption(
                    "SMS delivery is simulated in this application; the message is logged, not sent."
                )
                receipt = Path(result["receipt_path"]).read_bytes()
                st.download_button(
                    "Download receipt",
                    data=receipt,
                    file_name=f"{result['receipt_number']}.txt",
                    mime="text/plain",
                )
                st.write(
                    {
                        "Penalty": _money(result["applied_penalty"]),
                        "Installments": _money(result["applied_interest"]),
                        "Principal": _money(result["applied_principal"]),
                    }
                )
            except ValueError as exc:
                st.error(str(exc))
    else:
        st.info("There are no active loans to accept payments for.")

    st.subheader("Payment history")
    st.dataframe(
        [
            {
                "Date": payment["payment_date"][:19],
                "Client": f"{payment['first_name']} {payment['last_name']}",
                "Loan": payment["loan_code"],
                "Amount": _money(payment["amount"]),
                "Method": payment["payment_method"],
                "Balance after": _money(payment["balance_after"]),
                "Receipt": payment["receipt_number"],
            }
            for payment in db.get_all_payments()
        ],
        hide_index=True,
        use_container_width=True,
    )


def _daily_evaluation():
    today = datetime.now().strftime("%Y-%m-%d")
    db.mark_late_installments(today)
    content, payments = services.generate_report(
        "daily", "system", reference_date=datetime.now().date()
    )
    loans = db.get_all_loans()
    active_loans = [loan for loan in loans if loan["status"] == "Active"]
    late_count = sum(
        1
        for loan in active_loans
        for installment in services.get_late_installments(loan["id"], today)
    )
    summary = [
        content,
        "",
        "DAILY EVALUATION SUMMARY",
        "-" * 60,
        f"Active Loans:           {len(active_loans)}",
        f"Completed Loans:        {sum(1 for loan in loans if loan['status'] == 'Completed')}",
        f"Late Installments Today:{late_count}",
        f"Payments Today:         {len(payments)}",
        f"Total Collected Today:  {_money(sum(payment['amount'] for payment in payments))}",
        "-" * 60,
    ]
    return "\n".join(summary)


def _reports_page():
    st.header("Reports")
    clients = db.get_all_clients()
    with st.form("generate_report"):
        period = st.selectbox("Period", ["daily", "weekly", "monthly"])
        scope = st.selectbox("Scope", ["system", "individual"])
        client = None
        if scope == "individual" and clients:
            client = st.selectbox("Client", clients, format_func=_client_label)
        submitted = st.form_submit_button("Generate report", type="primary")

    if submitted:
        if scope == "individual" and not client:
            st.error("Register a client before generating an individual report.")
        else:
            content, _ = services.generate_report(
                period,
                scope,
                client["id"] if scope == "individual" else None,
                datetime.now().date(),
            )
            st.text_area("Report output", content, height=360)
            st.download_button(
                "Download report",
                data=content,
                file_name=f"{scope}_{period}_report.txt",
                mime="text/plain",
            )

    if st.button("Run daily evaluation"):
        content = _daily_evaluation()
        st.text_area("Daily evaluation", content, height=360)
        st.download_button(
            "Download daily evaluation",
            data=content,
            file_name=f"daily_evaluation_{datetime.now():%Y%m%d}.txt",
            mime="text/plain",
        )


def _charts_page():
    st.header("Charts")
    loans = db.get_all_loans()
    chart_type = st.selectbox(
        "Chart",
        ["System overview", "Payment trends (this month)", "Payment methods (this month)", "Loan balance progress"],
    )
    fig, axis = plt.subplots(figsize=(9, 4))

    if chart_type == "System overview":
        plt.close(fig)
        fig, axes = plt.subplots(1, 2, figsize=(9, 4))
        active = sum(1 for loan in loans if loan["status"] == "Active")
        completed = sum(1 for loan in loans if loan["status"] == "Completed")
        outstanding = sum(loan["balance"] for loan in loans if loan["status"] == "Active")
        axes[0].bar(["Active", "Completed"], [active, completed], color=["#4e89ae", "#438a5e"])
        axes[0].set_title("Loan status")
        axes[1].bar(["Outstanding"], [outstanding], color="#b83b5e")
        axes[1].set_title("Outstanding balance (UGX)")
        axes[1].yaxis.set_major_formatter(lambda value, _: f"{value:,.0f}")
    elif chart_type in ("Payment trends (this month)", "Payment methods (this month)"):
        start, end = services.get_date_range_for_period("monthly")
        payments = db.get_payments_by_date_range(start, end)
        if not payments:
            plt.close(fig)
            st.info("No payments recorded this month.")
            return
        if chart_type == "Payment trends (this month)":
            daily_totals = {}
            for payment in payments:
                day = payment["payment_date"][:10]
                daily_totals[day] = daily_totals.get(day, 0) + payment["amount"]
            days = sorted(daily_totals)
            axis.plot(days, [daily_totals[day] for day in days], marker="o")
            axis.set_title("Daily payment totals")
            axis.set_ylabel("UGX")
            axis.tick_params(axis="x", rotation=45)
        else:
            method_totals = {}
            for payment in payments:
                method = payment["payment_method"]
                method_totals[method] = method_totals.get(method, 0) + payment["amount"]
            axis.pie(
                list(method_totals.values()),
                labels=list(method_totals),
                autopct="%1.1f%%",
            )
            axis.set_title("Payments by method")
    else:
        if not loans:
            plt.close(fig)
            st.info("Create a loan before viewing balance progress.")
            return
        loan = st.selectbox("Loan", loans, format_func=_loan_label)
        payments = list(reversed(db.get_payments_for_loan(loan["id"])))
        balances = [loan["total_repayable"]]
        labels = ["Start"]
        for payment in payments:
            balances.append(payment["balance_after"])
            labels.append(payment["payment_date"][:10])
        axis.plot(labels, balances, marker="s", color="#438a5e")
        axis.set_title(f"Balance progress — {loan['loan_code']}")
        axis.set_ylabel("UGX")
        axis.tick_params(axis="x", rotation=45)

    fig.tight_layout()
    st.pyplot(fig, clear_figure=True)
    plt.close(fig)


def _staff_page(current_user):
    st.header("Staff accounts")
    with st.expander("Create a staff account", expanded=False):
        with st.form("create_staff", clear_on_submit=True):
            username = st.text_input("Username")
            password = st.text_input("Temporary password (minimum 12 characters)", type="password")
            role = st.selectbox("Role", ["staff", "admin"])
            submitted = st.form_submit_button("Create account", type="primary")
        if submitted:
            try:
                auth.create_user(username, password, role)
                st.success(f"Account '{username.strip().lower()}' created.")
            except ValueError as exc:
                st.error(str(exc))

    users = db.get_staff_users()
    st.dataframe(
        [
            {
                "Username": user["username"],
                "Role": user["role"],
                "Active": bool(user["is_active"]),
                "Created": user["created_at"],
            }
            for user in users
        ],
        hide_index=True,
        use_container_width=True,
    )
    if users:
        selected_user = st.selectbox(
            "Manage account",
            users,
            format_func=lambda user: f"{user['username']} ({user['role']})",
        )
        if selected_user["id"] != current_user["id"]:
            activate = not bool(selected_user["is_active"])
            action = "Activate" if activate else "Deactivate"
            if st.button(f"{action} {selected_user['username']}"):
                try:
                    db.set_staff_user_active(selected_user["id"], activate)
                    st.success(f"Account {action.lower()}d.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        with st.form("reset_staff_password"):
            new_password = st.text_input("Set a new password", type="password")
            reset = st.form_submit_button("Reset selected account password")
        if reset:
            try:
                auth.update_user_password(selected_user["id"], new_password)
                st.success("Password reset.")
            except ValueError as exc:
                st.error(str(exc))


def main():
    st.set_page_config(page_title="Life Funds Financial Services", layout="wide")
    if (
        os.environ.get("REQUIRE_POSTGRES", "").lower() == "true"
        and not os.environ.get("DATABASE_URL")
    ):
        st.error("DATABASE_URL is required. Configure the Render PostgreSQL connection.")
        st.stop()

    db.init_database()
    try:
        auth.bootstrap_admin_from_env()
    except RuntimeError as exc:
        st.error(str(exc))
        st.stop()

    current_user = st.session_state.get("staff_user")
    if not current_user:
        _show_login()
        return

    stored_user = db.get_staff_user(current_user["username"])
    if not stored_user or not stored_user["is_active"]:
        st.session_state.pop("staff_user", None)
        st.error("This staff account is inactive. Sign in with an active account.")
        st.rerun()

    st.title("Life Funds Financial Services")
    st.sidebar.caption(f"Signed in as **{current_user['username']}** ({current_user['role']})")
    if st.sidebar.button("Sign out"):
        st.session_state.pop("staff_user", None)
        st.rerun()

    pages = ["Dashboard", "Clients", "Loans", "Payments", "Reports", "Charts"]
    if current_user["role"] == "admin":
        pages.append("Staff accounts")
    page = st.sidebar.radio("Navigation", pages)
    st.sidebar.caption("SMS messages are simulated and are not sent to clients.")

    if page == "Dashboard":
        _dashboard()
    elif page == "Clients":
        _clients_page()
    elif page == "Loans":
        _loans_page()
    elif page == "Payments":
        _payments_page()
    elif page == "Reports":
        _reports_page()
    elif page == "Charts":
        _charts_page()
    elif page == "Staff accounts":
        _staff_page(current_user)


if __name__ == "__main__":
    main()
