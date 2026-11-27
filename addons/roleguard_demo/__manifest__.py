{
    "name": "RoleGuard Demo Bank",
    "summary": "Small made-up bank lead register used to demo the RoleGuard AI agent",
    "description": "Demo data only. A tiny lead register with five roles and "
                   "record rules, used as the system under test for RoleGuard AI.",
    "version": "19.0.1.0.0",
    "category": "Sales",
    "author": "RoleGuard AI hackathon team",
    "license": "LGPL-3",
    "depends": ["base", "web"],
    "data": [
        "security/roleguard_security.xml",
        "security/ir.model.access.csv",
        "data/demo_data.xml",
        "views/lead_views.xml",
    ],
    "application": True,
    "installable": True,
}
