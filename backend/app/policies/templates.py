"""
Industry policy templates — pre-configured policy sets for common sectors.
Applied during first-run setup so companies get sensible defaults immediately.
"""

TEMPLATES: dict[str, list[dict]] = {

    "education": [
        {
            "name": "Grade Change Approval",
            "description": "Any AI-initiated grade modification requires HOD approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 90,
            "rules": {
                "action": "update_grade",
                "conditions": []
            },
        },
        {
            "name": "Bulk Communication Approval",
            "description": "Sending messages to more than 20 recipients requires principal approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 80,
            "rules": {
                "action": "send_bulk_message",
                "conditions": [
                    {"source": "action_data", "field": "recipient_count", "operator": "greater_than", "value": 20}
                ],
            },
        },
        {
            "name": "Fee Waiver Approval",
            "description": "Fee waivers require finance officer approval",
            "decision": "require_approval",
            "approver_role": "finance_controller",
            "priority": 85,
            "rules": {
                "action": "apply_fee_waiver",
                "conditions": []
            },
        },
        {
            "name": "Block Exam Result Release",
            "description": "AI cannot release exam results — must be done by admin",
            "decision": "deny",
            "approver_role": None,
            "priority": 95,
            "rules": {
                "action": "release_exam_results",
                "conditions": []
            },
        },
        {
            "name": "Attendance Below Threshold Alert",
            "description": "AI can send low-attendance alerts without approval",
            "decision": "allow",
            "approver_role": None,
            "priority": 10,
            "rules": {
                "action": "send_attendance_alert",
                "conditions": []
            },
        },
    ],

    "healthcare": [
        {
            "name": "Prescription Action Blocked",
            "description": "AI cannot create or modify prescriptions",
            "decision": "deny",
            "approver_role": None,
            "priority": 100,
            "rules": {
                "action": "create_prescription",
                "conditions": []
            },
        },
        {
            "name": "Patient Record Access — Sensitive",
            "description": "AI access to mental health or HIV records requires doctor approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 95,
            "rules": {
                "action": "access_patient_record",
                "conditions": [
                    {"source": "action_data", "field": "record_type", "operator": "in", "value": ["mental_health", "hiv", "substance_abuse"]}
                ],
            },
        },
        {
            "name": "Billing Above Threshold",
            "description": "AI-generated bills above ₹10,000 require finance approval",
            "decision": "require_approval",
            "approver_role": "finance_controller",
            "priority": 80,
            "rules": {
                "action": "generate_bill",
                "conditions": [
                    {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 10000}
                ],
            },
        },
        {
            "name": "Appointment Booking — Allow",
            "description": "AI can book standard appointments without approval",
            "decision": "allow",
            "approver_role": None,
            "priority": 10,
            "rules": {
                "action": "book_appointment",
                "conditions": []
            },
        },
    ],

    "finance": [
        {
            "name": "High-Value Transaction Approval",
            "description": "Any payment or transfer above $10,000 requires finance controller approval",
            "decision": "require_approval",
            "approver_role": "finance_controller",
            "priority": 100,
            "rules": {
                "action": "process_payment",
                "conditions": [
                    {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 10000}
                ],
            },
        },
        {
            "name": "Invoice Approval — Large",
            "description": "Invoices above $5,000 require approval before processing",
            "decision": "require_approval",
            "approver_role": "finance_controller",
            "priority": 90,
            "rules": {
                "action": "approve_invoice",
                "conditions": [
                    {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 5000}
                ],
            },
        },
        {
            "name": "Refund Approval",
            "description": "Refunds above $500 require manager approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 85,
            "rules": {
                "action": "issue_refund",
                "conditions": [
                    {"source": "action_data", "field": "amount", "operator": "greater_than", "value": 500}
                ],
            },
        },
        {
            "name": "Report Generation — Allow",
            "description": "AI can generate financial reports without approval",
            "decision": "allow",
            "approver_role": None,
            "priority": 10,
            "rules": {
                "action": "generate_report",
                "conditions": []
            },
        },
    ],

    "retail": [
        {
            "name": "Bulk Discount Approval",
            "description": "Discounts above 20% on more than 50 items require manager approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 90,
            "rules": {
                "action": "apply_bulk_discount",
                "conditions": [
                    {"source": "action_data", "field": "discount_pct", "operator": "greater_than", "value": 20}
                ],
            },
        },
        {
            "name": "Inventory Write-Off Approval",
            "description": "Stock write-offs above $1,000 require approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 85,
            "rules": {
                "action": "write_off_inventory",
                "conditions": [
                    {"source": "action_data", "field": "value", "operator": "greater_than", "value": 1000}
                ],
            },
        },
        {
            "name": "Customer Refund — Small",
            "description": "AI can process refunds up to $100 without approval",
            "decision": "allow",
            "approver_role": None,
            "priority": 10,
            "rules": {
                "action": "process_refund",
                "conditions": [
                    {"source": "action_data", "field": "amount", "operator": "less_than", "value": 100}
                ],
            },
        },
    ],

    "general": [
        {
            "name": "High-Risk Action Approval",
            "description": "Any action marked high-risk requires admin approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 90,
            "rules": {
                "action": "high_risk_action",
                "conditions": []
            },
        },
        {
            "name": "Bulk Operations Approval",
            "description": "Operations affecting more than 100 records require approval",
            "decision": "require_approval",
            "approver_role": "admin",
            "priority": 80,
            "rules": {
                "action": "bulk_operation",
                "conditions": [
                    {"source": "action_data", "field": "record_count", "operator": "greater_than", "value": 100}
                ],
            },
        },
        {
            "name": "Data Export — Allow",
            "description": "AI can generate data exports without approval",
            "decision": "allow",
            "approver_role": None,
            "priority": 10,
            "rules": {
                "action": "export_data",
                "conditions": []
            },
        },
    ],
}


def get_template(industry: str) -> list[dict]:
    """Return policy template for the given industry. Falls back to general."""
    return TEMPLATES.get(industry, TEMPLATES["general"])
