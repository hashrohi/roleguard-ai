from odoo import fields, models

from .lead import SENSITIVE_GROUPS, rupee


class LoanApplication(models.Model):
    _name = "rg.loan"
    _description = "Loan Application"
    _order = "id"

    name = fields.Char(string="Application No.", required=True)
    customer_name = fields.Char(required=True)
    loan_type = fields.Selection(
        [
            ("home", "Home Loan"),
            ("personal", "Personal Loan"),
            ("vehicle", "Vehicle Loan"),
            ("business", "Business Loan"),
            ("education", "Education Loan"),
        ],
        default="personal",
        required=True,
    )
    status = fields.Selection(
        [
            ("draft", "Draft"),
            ("review", "Under Review"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("disbursed", "Disbursed"),
        ],
        default="draft",
        required=True,
    )
    branch_id = fields.Many2one("rg.branch", required=True)
    officer_id = fields.Many2one(
        "res.users", string="Sales Officer", default=lambda self: self.env.user
    )
    currency_id = fields.Many2one("res.currency", default=rupee, required=True)
    amount = fields.Monetary(string="Loan Amount", currency_field="currency_id")
    tenure_months = fields.Integer(string="Tenure (months)")
    # Sensitive: only some roles may see these two.
    monthly_income = fields.Monetary(currency_field="currency_id", groups=SENSITIVE_GROUPS)
    credit_score = fields.Integer(groups=SENSITIVE_GROUPS)
