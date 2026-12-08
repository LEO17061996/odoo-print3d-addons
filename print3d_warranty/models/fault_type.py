from odoo import fields, models


class WarrantyFaultType(models.Model):
    _name = 'print3d.warranty.fault.type'
    _description = 'Warranty Fault Type'
    _order = 'sequence, name'

    sequence = fields.Integer(default=100)
    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
