from odoo import fields, models


class WarrantyFaultType(models.Model):
    _name = 'print3d.warranty.fault.type'
    _description = 'Warranty Fault Type'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
