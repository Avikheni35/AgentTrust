"""
Mock ERP — simulates a typical enterprise ERP REST API.
Endpoints: Invoices, Employees, Customers, Purchase Orders, Inventory, Payroll.
Used to demo the AgentTrust Bridge tool discovery.
"""
from datetime import date, datetime
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

app = FastAPI(
    title="Acme ERP",
    description="Enterprise Resource Planning API for Acme Corp",
    version="1.0.0",
)

# ── Seed data ─────────────────────────────────────────────────────────────────

INVOICES = [
    {"id": "INV-001", "customer": "TechCorp Ltd",    "amount": 15200.00, "status": "open",   "due_date": "2026-12-15", "currency": "USD"},
    {"id": "INV-002", "customer": "Global Industries","amount": 4800.50,  "status": "paid",   "due_date": "2026-11-30", "currency": "USD"},
    {"id": "INV-003", "customer": "StartupXYZ",       "amount": 32000.00, "status": "overdue","due_date": "2026-10-01", "currency": "USD"},
    {"id": "INV-004", "customer": "MedGroup Inc",     "amount": 9100.00,  "status": "open",   "due_date": "2026-12-20", "currency": "USD"},
    {"id": "INV-005", "customer": "RetailChain Co",   "amount": 55400.00, "status": "open",   "due_date": "2026-12-01", "currency": "USD"},
]

EMPLOYEES = [
    {"id": "EMP-001", "name": "Alice Johnson",  "email": "alice@acme.com",         "department": "Engineering",  "role": "Senior Engineer",    "salary": 125000, "hire_date": "2020-03-15", "status": "active"},
    {"id": "EMP-002", "name": "Bob Smith",       "email": "bob@acme.com",           "department": "Finance",      "role": "Finance Controller",  "salary": 115000, "hire_date": "2019-07-01", "status": "active"},
    {"id": "EMP-003", "name": "Carol Williams",  "email": "carol@acme.com",         "department": "HR",           "role": "HR Manager",          "salary": 105000, "hire_date": "2021-01-10", "status": "active"},
    {"id": "EMP-004", "name": "David Brown",     "email": "david@acme.com",         "department": "Sales",        "role": "Sales Director",      "salary": 135000, "hire_date": "2018-05-20", "status": "active"},
    {"id": "EMP-005", "name": "Eve Davis",       "email": "eve@acme.com",           "department": "Engineering",  "role": "Junior Engineer",     "salary": 85000,  "hire_date": "2023-09-01", "status": "active"},
    {"id": "EMP-006", "name": "Admin User",      "email": "admin@agenttrust.io",    "department": "IT",           "role": "System Administrator","salary": 120000, "hire_date": "2018-01-01", "status": "active"},
    {"id": "EMP-007", "name": "Support Agent",   "email": "support@agenttrust.io",  "department": "Support",      "role": "Support Agent",       "salary": 75000,  "hire_date": "2022-06-01", "status": "active"},
    {"id": "EMP-008", "name": "Finance Controller","email": "finance@agenttrust.io","department": "Finance",      "role": "Finance Controller",  "salary": 115000, "hire_date": "2021-03-15", "status": "active"},
]

CUSTOMERS = [
    {"id": "CUS-001", "name": "TechCorp Ltd",     "email": "ap@techcorp.com",    "country": "US", "credit_limit": 50000, "outstanding": 15200},
    {"id": "CUS-002", "name": "Global Industries","email": "pay@globalind.com",  "country": "UK", "credit_limit": 30000, "outstanding": 0},
    {"id": "CUS-003", "name": "StartupXYZ",       "email": "admin@startupxyz.io","country": "US", "credit_limit": 40000, "outstanding": 32000},
    {"id": "CUS-004", "name": "MedGroup Inc",     "email": "billing@medgrp.com", "country": "CA", "credit_limit": 25000, "outstanding": 9100},
    {"id": "CUS-005", "name": "RetailChain Co",   "email": "ap@retailchain.com", "country": "AU", "credit_limit": 100000,"outstanding": 55400},
]

PURCHASE_ORDERS = [
    {"id": "PO-001", "vendor": "SupplyCo",     "items": "Office Supplies",   "amount": 3200,  "status": "approved",  "created": "2026-11-01"},
    {"id": "PO-002", "vendor": "TechParts Inc","items": "Server Components", "amount": 48000, "status": "pending",   "created": "2026-11-15"},
    {"id": "PO-003", "vendor": "CloudVendor",  "items": "Cloud Credits",     "amount": 12000, "status": "approved",  "created": "2026-11-20"},
    {"id": "PO-004", "vendor": "FurnitureCo",  "items": "Office Furniture",  "amount": 8500,  "status": "draft",     "created": "2026-11-22"},
]

INVENTORY = [
    {"sku": "PRD-001", "name": "Widget Pro",      "qty_on_hand": 450, "qty_reserved": 120, "reorder_point": 100, "unit_cost": 24.99,  "warehouse": "WH-NYC"},
    {"sku": "PRD-002", "name": "Gadget Standard", "qty_on_hand": 80,  "qty_reserved": 60,  "reorder_point": 150, "unit_cost": 149.99, "warehouse": "WH-NYC"},
    {"sku": "PRD-003", "name": "Component Alpha", "qty_on_hand": 1200,"qty_reserved": 200, "reorder_point": 300, "unit_cost": 4.50,   "warehouse": "WH-LAX"},
    {"sku": "PRD-004", "name": "Device Ultra",    "qty_on_hand": 15,  "qty_reserved": 10,  "reorder_point": 50,  "unit_cost": 899.00, "warehouse": "WH-NYC"},
]


# ── Invoices ──────────────────────────────────────────────────────────────────

@app.get("/invoices", summary="List invoices", tags=["Invoices"])
def list_invoices(status: str | None = Query(None, description="Filter by status: open, paid, overdue")):
    """List all invoices. Optionally filter by status."""
    result = INVOICES
    if status:
        result = [i for i in result if i["status"] == status]
    return {"invoices": result, "total": len(result)}


@app.get("/invoices/{invoice_id}", summary="Get invoice by ID", tags=["Invoices"])
def get_invoice(invoice_id: str):
    """Get a single invoice by its ID."""
    inv = next((i for i in INVOICES if i["id"] == invoice_id), None)
    if not inv:
        raise HTTPException(404, f"Invoice {invoice_id} not found")
    return inv


class CreateInvoiceRequest(BaseModel):
    customer_id: str
    amount: float
    due_date: str
    currency: str = "USD"


@app.post("/invoices", summary="Create invoice", tags=["Invoices"])
def create_invoice(body: CreateInvoiceRequest):
    """Create a new invoice for a customer."""
    new_id = f"INV-{len(INVOICES)+1:03d}"
    customer = next((c["name"] for c in CUSTOMERS if c["id"] == body.customer_id), body.customer_id)
    inv = {"id": new_id, "customer": customer, "amount": body.amount,
           "status": "open", "due_date": body.due_date, "currency": body.currency}
    INVOICES.append(inv)
    return inv


# ── Employees ─────────────────────────────────────────────────────────────────

@app.get("/employees/by-email/{email}", summary="Look up employee by email", tags=["Employees"])
def get_employee_by_email(email: str):
    """Check whether a user exists as an active employee by their email address."""
    emp = next((e for e in EMPLOYEES if e["email"].lower() == email.lower()), None)
    if not emp:
        raise HTTPException(404, f"No employee found with email {email}")
    return emp


@app.get("/employees", summary="List employees", tags=["Employees"])
def list_employees(department: str | None = Query(None, description="Filter by department")):
    """List all employees. Optionally filter by department."""
    result = EMPLOYEES
    if department:
        result = [e for e in result if e["department"].lower() == department.lower()]
    return {"employees": result, "total": len(result)}


@app.get("/employees/{employee_id}", summary="Get employee by ID", tags=["Employees"])
def get_employee(employee_id: str):
    """Get a single employee record by ID."""
    emp = next((e for e in EMPLOYEES if e["id"] == employee_id), None)
    if not emp:
        raise HTTPException(404, f"Employee {employee_id} not found")
    return emp


@app.get("/employees/department/{dept}/headcount", summary="Department headcount", tags=["Employees"])
def dept_headcount(dept: str):
    """Get headcount and total salary cost for a department."""
    emps = [e for e in EMPLOYEES if e["department"].lower() == dept.lower()]
    return {
        "department": dept,
        "headcount": len(emps),
        "total_salary": sum(e["salary"] for e in emps),
        "avg_salary": sum(e["salary"] for e in emps) // len(emps) if emps else 0,
    }


# ── Customers ─────────────────────────────────────────────────────────────────

@app.get("/customers", summary="List customers", tags=["Customers"])
def list_customers(country: str | None = Query(None, description="Filter by country code")):
    """List all customers. Optionally filter by country."""
    result = CUSTOMERS
    if country:
        result = [c for c in result if c["country"] == country.upper()]
    return {"customers": result, "total": len(result)}


@app.get("/customers/{customer_id}", summary="Get customer by ID", tags=["Customers"])
def get_customer(customer_id: str):
    """Get a single customer record."""
    cust = next((c for c in CUSTOMERS if c["id"] == customer_id), None)
    if not cust:
        raise HTTPException(404, f"Customer {customer_id} not found")
    return cust


@app.get("/customers/{customer_id}/invoices", summary="Get customer invoices", tags=["Customers"])
def customer_invoices(customer_id: str):
    """Get all invoices for a specific customer."""
    cust = next((c for c in CUSTOMERS if c["id"] == customer_id), None)
    if not cust:
        raise HTTPException(404, "Customer not found")
    invs = [i for i in INVOICES if i["customer"] == cust["name"]]
    return {"customer": cust["name"], "invoices": invs, "total_outstanding": sum(i["amount"] for i in invs if i["status"] != "paid")}


# ── Purchase Orders ───────────────────────────────────────────────────────────

@app.get("/purchase-orders", summary="List purchase orders", tags=["Purchase Orders"])
def list_purchase_orders(status: str | None = Query(None)):
    """List all purchase orders."""
    result = PURCHASE_ORDERS
    if status:
        result = [p for p in result if p["status"] == status]
    return {"purchase_orders": result, "total": len(result)}


@app.get("/purchase-orders/{po_id}", summary="Get purchase order", tags=["Purchase Orders"])
def get_purchase_order(po_id: str):
    """Get a single purchase order by ID."""
    po = next((p for p in PURCHASE_ORDERS if p["id"] == po_id), None)
    if not po:
        raise HTTPException(404, f"PO {po_id} not found")
    return po


# ── Inventory ─────────────────────────────────────────────────────────────────

@app.get("/inventory", summary="List inventory", tags=["Inventory"])
def list_inventory(warehouse: str | None = Query(None)):
    """List all inventory items. Optionally filter by warehouse."""
    result = INVENTORY
    if warehouse:
        result = [i for i in result if i["warehouse"] == warehouse.upper()]
    low_stock = [i for i in result if i["qty_on_hand"] <= i["reorder_point"]]
    return {"items": result, "total_skus": len(result), "low_stock_alerts": len(low_stock)}


@app.get("/inventory/low-stock", summary="Low stock alerts", tags=["Inventory"])
def low_stock():
    """Get items below reorder point."""
    alerts = [i for i in INVENTORY if i["qty_on_hand"] <= i["reorder_point"]]
    return {"alerts": alerts, "count": len(alerts)}


# ── Payroll ───────────────────────────────────────────────────────────────────

@app.get("/payroll/summary", summary="Payroll summary", tags=["Payroll"])
def payroll_summary():
    """Get total payroll cost by department."""
    from collections import defaultdict
    by_dept: dict = defaultdict(lambda: {"headcount": 0, "total": 0})
    for e in EMPLOYEES:
        by_dept[e["department"]]["headcount"] += 1
        by_dept[e["department"]]["total"] += e["salary"]
    return {
        "departments": [{"department": k, **v} for k, v in by_dept.items()],
        "grand_total": sum(e["salary"] for e in EMPLOYEES),
        "headcount": len(EMPLOYEES),
    }


# ── Financials ────────────────────────────────────────────────────────────────

@app.get("/financials/ar-aging", summary="Accounts receivable aging", tags=["Financials"])
def ar_aging():
    """Accounts receivable aging report — groups overdue invoices."""
    return {
        "current":    {"count": 3, "amount": sum(i["amount"] for i in INVOICES if i["status"] == "open")},
        "overdue_30": {"count": 1, "amount": 32000.00},
        "overdue_60": {"count": 0, "amount": 0},
        "total_ar":   sum(i["amount"] for i in INVOICES if i["status"] != "paid"),
    }


class LoginRequest(BaseModel):
    email: str
    password: str


# Demo credentials — in a real ERP this would check the actual user store
_ERP_PASSWORDS: dict[str, str] = {
    "alice@acme.com":          "Alice1234!",
    "bob@acme.com":            "Bob1234!",
    "carol@acme.com":          "Carol1234!",
    "david@acme.com":          "David1234!",
    "eve@acme.com":            "Eve1234!",
    "admin@agenttrust.io":     "Admin1234!",
    "support@agenttrust.io":   "Support1234!",
    "finance@agenttrust.io":   "Finance1234!",
}

_ROLE_MAP: dict[str, list[str]] = {
    "Senior Engineer":    ["support_agent"],
    "Finance Controller": ["finance_controller"],
    "HR Manager":         ["support_agent"],
    "Sales Director":     ["support_agent"],
    "Junior Engineer":    ["support_agent"],
    "System Administrator": ["admin"],
    "Support Agent":      ["support_agent"],
    "Finance Controller": ["finance_controller"],
}


@app.post("/auth/login", summary="ERP login", tags=["Auth"])
def erp_login(body: LoginRequest):
    """
    Validate ERP credentials and return user claims.
    AgentTrust calls this via credential delegation when a user logs in
    with their ERP email+password.
    """
    emp = next((e for e in EMPLOYEES if e["email"].lower() == body.email.lower()), None)
    expected_pw = _ERP_PASSWORDS.get(body.email.lower())

    if not emp or not expected_pw or body.password != expected_pw:
        raise HTTPException(status_code=401, detail="Invalid ERP credentials")

    if emp["status"] != "active":
        raise HTTPException(status_code=403, detail="Employee account is not active")

    roles = _ROLE_MAP.get(emp["role"], ["support_agent"])
    return {
        "email": emp["email"],
        "name": emp["name"],
        "roles": roles,
        "department": emp["department"].lower(),
        "employee_id": emp["id"],
    }


@app.get("/health")
def health():
    return {"status": "ok", "service": "acme-erp"}
