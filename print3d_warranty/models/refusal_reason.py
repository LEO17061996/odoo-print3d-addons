from odoo import fields, models


class WarrantyRefusalReason(models.Model):
    _name = 'print3d.warranty.refusal.reason'
    _description = 'Warranty Refusal Reason'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
