from odoo import fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves._set_warranty_on_delivery()
        return moves

    def _set_warranty_on_delivery(self):
        # ngày tính theo múi giờ người đang validate, trước khi chuyển sang sudo
        today = fields.Date.context_today(self)
        for move in self.filtered(lambda m: m.location_dest_id.usage == 'customer'):
            lots = move.move_line_ids.lot_id.filtered(lambda lot: not lot.warranty_start_date)
            # người validate phiếu giao là nhân viên kho, không có quyền sửa field bảo hành
            lots.sudo().write({
                'warranty_partner_id': move.picking_id.partner_id.commercial_partner_id.id,
                'warranty_sale_order_id': move.sale_line_id.order_id.id,
                'warranty_start_date': today,
                'warranty_months': move.product_id.warranty_months,
                'exchange_days': move.product_id.exchange_days,
            })
