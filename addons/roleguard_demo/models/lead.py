from odoo import fields, models

# Roles allowed to see the sensitive customer fields.
SENSITIVE_GROUPS = (
    "roleguard_demo.group_branch_manager,"
    "roleguard_demo.group_compliance,"
    "roleguard_demo.group_head_of_sales"
)


class Branch(models.Model):
    _name = "rg.branch"
    _description = "Bank Branch"

    name = fields.Char(required=True)
    city = fields.Char()


class Users(models.Model):
    _inherit = "res.users"

    rg_branch_id = fields.Many2one("rg.branch", string="Branch")


class Lead(models.Model):
    _name = "rg.lead"
    _description = "Bank Lead"
    _order = "id"

    name = fields.Char(string="Lead", required=True)
    customer_name = fields.Char(required=True)
    product = fields.Selection(
        [
            ("savings", "Savings Account"),
            ("loan", "Personal Loan"),
            ("mortgage", "Mortgage"),
            ("card", "Credit Card"),
        ],
        default="savings",
        required=True,
    )
    stage = fields.Selection(
        [("new", "New"), ("qualified", "Qualified"), ("won", "Won"), ("lost", "Lost")],
        default="new",
        required=True,
    )
    branch_id = fields.Many2one("rg.branch", required=True)
    officer_id = fields.Many2one(
        "res.users", string="Sales Officer", default=lambda self: self.env.user
    )
    expected_amount = fields.Float()
    campaign = fields.Char()
    # Sensitive: only some roles may see these two.
    account_balance = fields.Float(groups=SENSITIVE_GROUPS)
    national_id = fields.Char(string="National ID", groups=SENSITIVE_GROUPS)
    notes = fields.Text()
