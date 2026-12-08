from contextlib import contextmanager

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

    @contextmanager
    def _reprice_on_warranty_months(self, vals):
        # báo giá nháp của phiếu đang mở tính lại giá theo hạn mới của linh kiện
        moves = self.env['stock.move']
        if 'warranty_months' in vals:
            moves = moves.sudo().search([
                ('repair_id.state', 'not in', ('done', 'cancel')),
                ('product_id.product_tmpl_id', 'in', self.ids),
            ])
        with moves._reprice_on_change():
            yield

    def write(self, vals):
        with self._reprice_on_warranty_months(vals):
            return super().write(vals)
