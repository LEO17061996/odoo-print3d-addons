from odoo import fields, models


class WarrantyAccessory(models.Model):
    _name = 'print3d.warranty.accessory'
    _description = 'Accessory Received With the Machine'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
