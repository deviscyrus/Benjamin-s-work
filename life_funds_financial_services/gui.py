"""Tkinter GUI for Life Funds Financial Services — matches Library System UI style."""

import os
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from datetime import datetime
from tkinter import filedialog, messagebox, scrolledtext, ttk

import database as db
import services
from charts import (
    embed_chart,
    get_daily_evaluation_report,
    plot_loan_balance_progress,
    plot_payment_methods,
    plot_payment_trends,
    plot_system_overview,
)

# Optional camera support
try:
    import cv2
    HAS_CAMERA = True
except ImportError:
    HAS_CAMERA = False


class LifeFundsApp:
    COLORS = {
        "bg": "#1e1e24",
        "panel": "#2a2a35",
        "accent": "#4e89ae",
        "accent_dark": "#3b698a",
        "muted": "#3d3d4f",
        "text": "#ffffff",
        "subtext": "#5d5d6d",
        "danger": "#b83b5e",
        "success": "#438a5e",
        "warning": "#e8a838",
    }

    def __init__(self, root):
        self.root = root
        self.root.title("Life Funds Financial Services — DBMS")
        self.root.geometry("1200x720")
        self.root.configure(bg=self.COLORS["bg"])
        self.root.minsize(1000, 650)

        self.camera_running = False
        self.camera_cap = None
        self.scanned_id_path = None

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

        self.style.configure("Header.TLabel", background=c["panel"], foreground=c["accent"],
                             font=("Segoe UI", 14, "bold"))
        self.style.configure("Form.TLabel", background=c["panel"], foreground=c["text"],
                             font=("Segoe UI", 10))
        self.style.configure("RightHeader.TLabel", background=c["bg"], foreground=c["text"],
                             font=("Segoe UI", 16, "bold"))

        self.style.configure("TEntry", fieldbackground=c["muted"], foreground=c["text"])
        self.style.configure("TCombobox", fieldbackground=c["muted"], background=c["muted"], foreground=c["text"])

        self.style.configure("Treeview", background=c["panel"], foreground=c["text"],
                             fieldbackground=c["panel"], rowheight=26, gridcolor=c["muted"],
                             font=("Segoe UI", 10))
        self.style.map("Treeview", background=[("selected", c["accent"])])
        self.style.configure("Treeview.Heading", background=c["muted"], foreground=c["text"],
                             font=("Segoe UI", 10, "bold"))
        self.style.map("Treeview.Heading", background=[("active", c["accent"])])

        self.style.configure("TNotebook", background=c["bg"], borderwidth=0)
        self.style.configure("TNotebook.Tab", background=c["muted"], foreground=c["text"],
                             padding=[12, 6], font=("Segoe UI", 10))
        self.style.map("TNotebook.Tab", background=[("selected", c["accent"])])

    def btn(self, parent, text, command, color=None, **kwargs):
        color = color or self.COLORS["accent"]
        return tk.Button(
            parent, text=text, command=command,
            font=kwargs.pop("font", ("Segoe UI", 10, "bold")),
            bg=color, fg=self.COLORS["text"],
            activebackground=self.COLORS["accent_dark"], activeforeground=self.COLORS["text"],
            relief="flat", bd=0, cursor="hand2", **kwargs,
        )

    def create_widgets(self):
        header = tk.Frame(self.root, bg=self.COLORS["bg"])
        header.pack(fill="x", padx=10, pady=(10, 0))
        tk.Label(header, text="Life Funds Financial Services", bg=self.COLORS["bg"],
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

        self.notebook.add(self.tab_clients, text="  Clients  ")
        self.notebook.add(self.tab_loans, text="  Loans  ")
        self.notebook.add(self.tab_payments, text="  Payments  ")
        self.notebook.add(self.tab_reports, text="  Reports  ")
        self.notebook.add(self.tab_charts, text="  Charts  ")

        self.build_clients_tab()
        self.build_loans_tab()
        self.build_payments_tab()
        self.build_reports_tab()
        self.build_charts_tab()

        footer = tk.Frame(self.root, bg=self.COLORS["bg"])
        footer.pack(fill="x", padx=10, pady=(0, 10))
        self.btn(footer, "Daily Evaluation", self.run_daily_evaluation, self.COLORS["success"],
                 padx=15, pady=8).pack(side="left", padx=5)
        self.btn(footer, "Run Diagnostics", self.run_diagnostics, self.COLORS["success"],
                 padx=15, pady=8).pack(side="left", padx=5)
        self.btn(footer, "Exit", self.root.quit, self.COLORS["muted"],
                 padx=20, pady=8).pack(side="right")

    def build_clients_tab(self):
        left = ttk.Frame(self.tab_clients, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="both", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_clients, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)

        ttk.Label(left, text="Register Client", style="Header.TLabel").pack(anchor="w", pady=(0, 15))

        form = tk.Frame(left, bg=self.COLORS["panel"])
        form.pack(fill="x")
        self.client_fields = {}
        fields = [
            ("national_id", "National ID:"),
            ("first_name", "First Name:"),
            ("last_name", "Last Name:"),
            ("guarantor", "Guarantor:"),
            ("phone", "Telephone:"),
            ("address", "Address:"),
            ("occupation", "Occupation:"),
        ]
        for i, (key, label) in enumerate(fields):
            ttk.Label(form, text=label, style="Form.TLabel").grid(row=i, column=0, sticky="w", pady=6, padx=(0, 10))
            ent = ttk.Entry(form, font=("Segoe UI", 10), width=28)
            ent.grid(row=i, column=1, sticky="ew", pady=6)
            self.client_fields[key] = ent
        form.columnconfigure(1, weight=1)

        cam_frame = tk.Frame(left, bg=self.COLORS["panel"])
        cam_frame.pack(fill="x", pady=10)
        self.btn(cam_frame, "Scan ID (Camera)", self.scan_id_camera, padx=10, pady=6).pack(side="left", padx=(0, 5))
        self.btn(cam_frame, "Upload ID Image", self.upload_id_image, self.COLORS["muted"],
                 padx=10, pady=6).pack(side="left")
        self.lbl_scan_status = tk.Label(left, text="No ID scan captured", bg=self.COLORS["panel"],
                                        fg=self.COLORS["subtext"], font=("Segoe UI", 9))
        self.lbl_scan_status.pack(anchor="w")

        self.btn(left, "Register Client", self.register_client, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Clear Fields", self.clear_client_form, self.COLORS["muted"],
                 padx=10, pady=6).pack(fill="x")

        ttk.Label(right, text="Client Registry", style="RightHeader.TLabel").pack(anchor="w")

        search_frame = tk.Frame(right, bg=self.COLORS["bg"])
        search_frame.pack(fill="x", pady=10)
        tk.Label(search_frame, text="Search:", bg=self.COLORS["bg"], fg=self.COLORS["text"]).pack(side="left")
        self.cmb_client_search = ttk.Combobox(search_frame, values=["name", "national_id", "phone", "guarantor"],
                                              state="readonly", width=12)
        self.cmb_client_search.set("name")
        self.cmb_client_search.pack(side="left", padx=5)
        self.ent_client_search = ttk.Entry(search_frame, width=25)
        self.ent_client_search.pack(side="left", padx=5)
        self.ent_client_search.bind("<Return>", lambda e: self.search_clients())
        self.btn(search_frame, "Search", self.search_clients, padx=12).pack(side="left", padx=3)
        self.btn(search_frame, "Reset", self.refresh_clients, self.COLORS["muted"], padx=12).pack(side="left")

        self.tree_clients = self._make_tree(right, ("id", "national_id", "name", "phone", "guarantor", "occupation"),
                                            ["ID", "National ID", "Name", "Phone", "Guarantor", "Occupation"])
        self.btn(right, "Delete Selected Client", self.delete_client, self.COLORS["danger"],
                 padx=12, pady=8).pack(anchor="w", pady=(10, 0))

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
        loan_inputs = [
            ("principal", "Loan Amount (UGX):"),
            ("interest_rate", "Interest Rate (%/month):"),
            ("late_penalty_rate", "Late Penalty (%):"),
            ("term_months", "Term (months):"),
            ("granter_name", "Loan Granter:"),
        ]
        for i, (key, label) in enumerate(loan_inputs, start=1):
            ttk.Label(form, text=label, style="Form.TLabel").grid(row=i, column=0, sticky="w", pady=6)
            ent = ttk.Entry(form, width=28)
            ent.grid(row=i, column=1, pady=6)
            self.loan_fields[key] = ent

        self.btn(left, "Create Loan", self.create_loan, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Clear", self.clear_loan_form, self.COLORS["muted"], padx=10, pady=6).pack(fill="x")

        ttk.Label(right, text="Loan Portfolio", style="RightHeader.TLabel").pack(anchor="w")
        self.tree_loans = self._make_tree(
            right,
            ("code", "client", "principal", "rate", "balance", "status", "term"),
            ["Loan Code", "Client", "Principal", "Rate%", "Balance", "Status", "Term"],
        )
        self.tree_loans.bind("<<TreeviewSelect>>", self.show_loan_installments)

        inst_label = tk.Label(right, text="Installment Schedule", bg=self.COLORS["bg"],
                              fg=self.COLORS["text"], font=("Segoe UI", 12, "bold"))
        inst_label.pack(anchor="w", pady=(10, 5))
        self.tree_installments = self._make_tree(
            right,
            ("num", "due", "due_amt", "paid", "status"),
            ["#", "Due Date", "Amount Due", "Paid", "Status"],
            height=6,
        )

    def build_payments_tab(self):
        left = ttk.Frame(self.tab_payments, style="Left.TFrame", padding=15)
        left.pack(side="left", fill="both", padx=(0, 5), pady=5)
        right = ttk.Frame(self.tab_payments, style="Right.TFrame", padding=15)
        right.pack(side="right", fill="both", expand=True, padx=(5, 0), pady=5)

        ttk.Label(left, text="Record Payment", style="Header.TLabel").pack(anchor="w", pady=(0, 15))

        form = tk.Frame(left, bg=self.COLORS["panel"])
        form.pack(fill="x")
        ttk.Label(form, text="Loan Code:", style="Form.TLabel").grid(row=0, column=0, sticky="w", pady=6)
        self.ent_pay_loan_code = ttk.Entry(form, width=28)
        self.ent_pay_loan_code.grid(row=0, column=1, pady=6)

        ttk.Label(form, text="Amount (UGX):", style="Form.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        self.ent_pay_amount = ttk.Entry(form, width=28)
        self.ent_pay_amount.grid(row=1, column=1, pady=6)

        ttk.Label(form, text="Payment Method:", style="Form.TLabel").grid(row=2, column=0, sticky="w", pady=6)
        self.cmb_pay_method = ttk.Combobox(form, values=services.PAYMENT_METHODS, state="readonly", width=26)
        self.cmb_pay_method.set(services.PAYMENT_METHODS[0])
        self.cmb_pay_method.grid(row=2, column=1, pady=6)

        ttk.Label(form, text="Notes:", style="Form.TLabel").grid(row=3, column=0, sticky="w", pady=6)
        self.ent_pay_notes = ttk.Entry(form, width=28)
        self.ent_pay_notes.grid(row=3, column=1, pady=6)

        self.btn(left, "Process Payment", self.process_payment, self.COLORS["success"],
                 padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Print Last Receipt", self.print_last_receipt, padx=10, pady=6).pack(fill="x")

        self.last_receipt_path = None

        ttk.Label(right, text="Payment History", style="RightHeader.TLabel").pack(anchor="w")
        self.tree_payments = self._make_tree(
            right,
            ("date", "client", "loan", "amount", "method", "balance", "receipt"),
            ["Date", "Client", "Loan", "Amount", "Method", "Balance After", "Receipt"],
        )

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

        self.btn(left, "Generate Report", self.generate_report, padx=10, pady=8).pack(fill="x", pady=(15, 5))
        self.btn(left, "Daily Evaluation", self.run_daily_evaluation, self.COLORS["success"],
                 padx=10, pady=6).pack(fill="x")

        ttk.Label(right, text="Report Output", style="RightHeader.TLabel").pack(anchor="w")
        self.txt_report = scrolledtext.ScrolledText(
            right, bg=self.COLORS["panel"], fg=self.COLORS["text"],
            font=("Consolas", 10), insertbackground=self.COLORS["text"],
        )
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

    # ---- Client actions ----

    def scan_id_camera(self):
        if not HAS_CAMERA:
            messagebox.showwarning("Camera Unavailable",
                                   "OpenCV (opencv-python) is not installed.\nUse 'Upload ID Image' instead.")
            return

        win = tk.Toplevel(self.root)
        win.title("Scan National ID")
        win.configure(bg=self.COLORS["bg"])
        win.geometry("640x520")

        lbl = tk.Label(win, text="Position ID in frame and click Capture", bg=self.COLORS["bg"],
                       fg=self.COLORS["text"])
        lbl.pack(pady=5)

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
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                from PIL import Image, ImageTk
                img = Image.fromarray(rgb).resize((600, 400))
                imgtk = ImageTk.PhotoImage(image=img)
                video_label.imgtk = imgtk
                video_label.configure(image=imgtk)
            win.after(30, update_frame)

        def capture():
            ret, frame = self.camera_cap.read()
            if ret:
                scans_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "id_scans")
                os.makedirs(scans_dir, exist_ok=True)
                nid = self.client_fields["national_id"].get().strip() or "unknown"
                path = os.path.join(scans_dir, f"{nid}_{datetime.now().strftime('%Y%m%d%H%M%S')}.jpg")
                cv2.imwrite(path, frame)
                self.scanned_id_path = path
                self.lbl_scan_status.config(text=f"ID captured: {os.path.basename(path)}", fg=self.COLORS["success"])
                stop_camera()
                win.destroy()
                messagebox.showinfo("Captured", "National ID image saved successfully.")

        def stop_camera():
            self.camera_running = False
            if self.camera_cap:
                self.camera_cap.release()
                self.camera_cap = None

        btn_frame = tk.Frame(win, bg=self.COLORS["bg"])
        btn_frame.pack(pady=10)
        self.btn(btn_frame, "Capture", capture, self.COLORS["success"], padx=15, pady=6).pack(side="left", padx=5)
        self.btn(btn_frame, "Cancel", lambda: (stop_camera(), win.destroy()), self.COLORS["muted"],
                 padx=15, pady=6).pack(side="left")

        win.protocol("WM_DELETE_WINDOW", lambda: (stop_camera(), win.destroy()))
        update_frame()

    def upload_id_image(self):
        path = filedialog.askopenfilename(
            title="Select National ID Image",
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.bmp"), ("All files", "*.*")],
        )
        if path:
            scans_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "id_scans")
            os.makedirs(scans_dir, exist_ok=True)
            nid = self.client_fields["national_id"].get().strip() or "unknown"
            dest = os.path.join(scans_dir, f"{nid}_{datetime.now().strftime('%Y%m%d%H%M%S')}{os.path.splitext(path)[1]}")
            import shutil
            shutil.copy2(path, dest)
            self.scanned_id_path = dest
            self.lbl_scan_status.config(text=f"ID uploaded: {os.path.basename(dest)}", fg=self.COLORS["success"])

    def register_client(self):
        try:
            db.add_client(
                national_id=self.client_fields["national_id"].get(),
                first_name=self.client_fields["first_name"].get(),
                last_name=self.client_fields["last_name"].get(),
                guarantor=self.client_fields["guarantor"].get(),
                phone=self.client_fields["phone"].get(),
                address=self.client_fields["address"].get(),
                occupation=self.client_fields["occupation"].get(),
                id_scan_path=self.scanned_id_path,
            )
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
        clients = db.get_all_clients()
        self._populate_clients(clients)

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
        if not query:
            self.refresh_clients()
            return
        results = db.search_clients(self.cmb_client_search.get(), query)
        self._populate_clients(results)

    def delete_client(self):
        sel = self.tree_clients.selection()
        if not sel:
            messagebox.showwarning("Selection", "Select a client to delete.")
            return
        client_id = int(sel[0])
        if messagebox.askyesno("Confirm", "Delete selected client?"):
            try:
                db.delete_client(client_id)
                self.refresh_clients()
                messagebox.showinfo("Deleted", "Client removed.")
            except ValueError as e:
                messagebox.showerror("Error", str(e))

    # ---- Loan actions ----

    def create_loan(self):
        try:
            client = db.get_client_by_national_id(self.ent_loan_client_nid.get())
            if not client:
                raise ValueError("Client not found. Register client first.")

            loan_code = services.generate_loan_code()
            loan_id = db.create_loan(
                client_id=client["id"],
                loan_code=loan_code,
                principal=float(self.loan_fields["principal"].get()),
                interest_rate=float(self.loan_fields["interest_rate"].get()),
                late_penalty_rate=float(self.loan_fields["late_penalty_rate"].get()),
                term_months=int(self.loan_fields["term_months"].get()),
                granter_name=self.loan_fields["granter_name"].get(),
            )
            loan = db.get_loan_by_id(loan_id)
            messagebox.showinfo(
                "Loan Created",
                f"Loan {loan_code} created.\nTotal repayable: UGX {loan['total_repayable']:,.2f}\n"
                f"Monthly installment: UGX {loan['installment_amount']:,.2f}",
            )
            self.clear_loan_form()
            self.refresh_loans()
        except ValueError as e:
            messagebox.showerror("Validation Error", str(e))
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def clear_loan_form(self):
        self.ent_loan_client_nid.delete(0, tk.END)
        for ent in self.loan_fields.values():
            ent.delete(0, tk.END)

    def refresh_loans(self):
        db.mark_late_installments()
        loans = db.get_all_loans()
        for item in self.tree_loans.get_children():
            self.tree_loans.delete(item)
        for l in loans:
            self.tree_loans.insert("", "end", iid=str(l["id"]), values=(
                l["loan_code"], f"{l['first_name']} {l['last_name']}",
                f"{l['principal']:,.2f}", l["interest_rate"],
                f"{l['balance']:,.2f}", l["status"], l["term_months"],
            ))

    def show_loan_installments(self, event=None):
        sel = self.tree_loans.selection()
        if not sel:
            return
        loan_id = int(sel[0])
        installments = db.get_installments(loan_id)
        for item in self.tree_installments.get_children():
            self.tree_installments.delete(item)
        for inst in installments:
            self.tree_installments.insert("", "end", values=(
                inst["installment_number"], inst["due_date"],
                f"{inst['amount_due']:,.2f}", f"{inst['amount_paid']:,.2f}", inst["status"],
            ))

    # ---- Payment actions ----

    def process_payment(self):
        try:
            loan_code = self.ent_pay_loan_code.get().strip()
            loans = db.get_all_loans()
            loan = next((l for l in loans if l["loan_code"] == loan_code), None)
            if not loan:
                raise ValueError("Loan not found.")

            result = services.process_payment(
                loan_id=loan["id"],
                amount=float(self.ent_pay_amount.get()),
                payment_method=self.cmb_pay_method.get(),
                notes=self.ent_pay_notes.get().strip() or None,
            )
            self.last_receipt_path = result["receipt_path"]
            messagebox.showinfo(
                "Payment Recorded",
                f"Receipt: {result['receipt_number']}\n"
                f"Balance after: UGX {result['balance_after']:,.2f}\n"
                f"SMS sent to client.\n\nDeductions:\n"
                f"  Penalty: UGX {result['applied_penalty']:,.2f}\n"
                f"  Installments: UGX {result['applied_interest']:,.2f}\n"
                f"  Principal: UGX {result['applied_principal']:,.2f}",
            )
            self.ent_pay_amount.delete(0, tk.END)
            self.ent_pay_notes.delete(0, tk.END)
            self.refresh_payments()
            self.refresh_loans()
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
        loans = db.get_all_loans()
        all_payments = []
        for loan in loans:
            for p in db.get_payments_for_loan(loan["id"]):
                p["client_name"] = f"{loan['first_name']} {loan['last_name']}"
                p["loan_code"] = loan["loan_code"]
                all_payments.append(p)
        all_payments.sort(key=lambda x: x["payment_date"], reverse=True)

        for item in self.tree_payments.get_children():
            self.tree_payments.delete(item)
        for p in all_payments:
            self.tree_payments.insert("", "end", values=(
                p["payment_date"][:19], p["client_name"], p["loan_code"],
                f"{p['amount']:,.2f}", p["payment_method"],
                f"{p['balance_after']:,.2f}", p["receipt_number"],
            ))

    # ---- Reports ----

    def generate_report(self):
        try:
            scope = self.cmb_report_scope.get()
            client_id = None
            if scope == "individual":
                client = db.get_client_by_national_id(self.ent_report_client_nid.get())
                if not client:
                    raise ValueError("Client not found for individual report.")
                client_id = client["id"]

            content, _ = services.generate_report(
                self.cmb_report_period.get(), scope, client_id, datetime.now().date(),
            )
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

    # ---- Charts ----

    def show_chart(self, chart_type):
        try:
            if chart_type == "overview":
                fig = plot_system_overview()
            elif chart_type == "balance":
                code = self.ent_chart_loan.get().strip()
                loans = db.get_all_loans()
                loan = next((l for l in loans if l["loan_code"] == code), None)
                if not loan:
                    raise ValueError("Loan not found.")
                fig = plot_loan_balance_progress(loan["id"])
            else:
                start, end = services.get_date_range_for_period("monthly")
                payments = db.get_payments_by_date_range(start, end)
                if chart_type == "trends":
                    fig = plot_payment_trends(payments)
                else:
                    fig = plot_payment_methods(payments)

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

    def run_diagnostics(self):
        import io
        stream = io.StringIO()
        suite = unittest.TestLoader().loadTestsFromTestCase(TestLifeFunds)
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        output = stream.getvalue()
        if result.wasSuccessful():
            messagebox.showinfo("Diagnostics", f"All tests passed!\n\n{output}")
        else:
            messagebox.showerror("Diagnostics", f"Failures detected!\n\n{output}")


class TestLifeFunds(unittest.TestCase):
    def setUp(self):
        self.tmp_fd, self.tmp_path = tempfile.mkstemp(suffix=".db")
        os.close(self.tmp_fd)
        self._orig = db.DB_FILE
        db.DB_FILE = os.path.basename(self.tmp_path)
        self._orig_get = db.get_db_path
        db.get_db_path = lambda: self.tmp_path
        db.init_database()

    def tearDown(self):
        db.DB_FILE = self._orig
        db.get_db_path = self._orig_get
        if os.path.exists(self.tmp_path):
            os.remove(self.tmp_path)

    def test_client_and_loan_flow(self):
        cid = db.add_client("CM12345678", "John", "Doe", "Jane Doe", "+256700000001",
                            "Kampala", "Teacher")
        loan_id = db.create_loan(cid, "LF-TEST-001", 1000000, 5, 2, 6, "Admin")
        loan = db.get_loan_by_id(loan_id)
        self.assertEqual(loan["status"], "Active")
        self.assertGreater(loan["total_repayable"], loan["principal"])

    def test_payment_reduces_balance(self):
        cid = db.add_client("CM87654321", "Mary", "Smith", "Bob Smith", "+256700000002",
                            "Entebbe", "Trader")
        loan_id = db.create_loan(cid, "LF-TEST-002", 500000, 5, 2, 4, "Admin")
        loan = db.get_loan_by_id(loan_id)
        result = services.process_payment(loan_id, loan["installment_amount"], "MTN Mobile Money")
        self.assertLess(result["balance_after"], loan["total_repayable"])

    def test_duplicate_national_id(self):
        db.add_client("CM11111111", "A", "B", "G", "+256700000003", "Addr", "Occ")
        with self.assertRaises(ValueError):
            db.add_client("CM11111111", "C", "D", "G", "+256700000004", "Addr", "Occ")


def launch_gui():
    db.init_database()
    root = tk.Tk()
    LifeFundsApp(root)
    root.mainloop()
