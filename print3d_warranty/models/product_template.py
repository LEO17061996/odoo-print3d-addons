from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    _warranty_months_not_negative = models.Constraint(
        'CHECK(warranty_months >= 0)',
        'Warranty months cannot be negative.',
    )
    _exchange_days_not_negative = models.Constraint(
        'CHECK(exchange_days >= 0)',
        'Exchange days cannot be negative.',
    )

    warranty_months = fields.Integer(string='Warranty (months)', default=0)
    exchange_days = fields.Integer(string='Exchange for New Within (days)', default=0)
