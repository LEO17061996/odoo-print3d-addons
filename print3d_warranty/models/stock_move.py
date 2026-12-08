from contextlib import contextmanager

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    warranty_covered = fields.Boolean(string='Warranty', compute='_compute_warranty_covered', store=True)

    @api.depends(
        'repair_line_type', 'product_id.warranty_months', 'repair_id.state',
        'repair_id.warranty_decision', 'repair_id.warranty_suggestion',
        'repair_id.received_date', 'repair_id.lot_id.warranty_start_date',
    )
    def _compute_warranty_covered(self):
        for move in self:
            repair = move.repair_id
            if repair.state in ('done', 'cancel'):
                continue
            months = move.product_id.warranty_months
            if (
                move.repair_line_type != 'add' or not months or not repair.lot_id
                or repair.warranty_decision != 'in_warranty'
            ):
                move.warranty_covered = False
            elif repair.warranty_suggestion != 'in_warranty':
                # quản lý chốt bảo hành ưu đãi: bỏ qua hạn từng bộ phận
                move.warranty_covered = True
            else:
                part_end = repair.lot_id.warranty_start_date + relativedelta(months=months)
                move.warranty_covered = repair.received_date <= part_end

    @contextmanager
    def _reprice_on_change(self):
        covered = {move.id: move.warranty_covered for move in self}
        yield
        moves = self.exists()
        moves.filtered(lambda move: move.warranty_covered != covered[move.id])._update_warranty_price()

    def _create_repair_sale_order_line(self):
        super()._create_repair_sale_order_line()
        self.filtered('warranty_covered')._update_warranty_price()

    def _update_warranty_price(self):
        for move in self:
            line = move.sale_line_id.sudo()
            if move.repair_line_type != 'add' or line.order_id.state not in ('draft', 'sent'):
                continue
            line.with_context(force_price_recomputation=True)._compute_price_unit()
            if move.warranty_covered:
                # giữ nguyên technical_price_unit để đổi số lượng không tính lại giá
                line.price_unit = 0.0

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves._set_warranty_on_delivery()
        return moves

    def _set_warranty_on_delivery(self):
        today = fields.Date.context_today(self)
        for move in self.filtered(lambda m: m.location_dest_id.usage == 'customer'):
            lots = move.move_line_ids.lot_id.filtered(lambda lot: not lot.warranty_start_date)
            old_lot = move.picking_id.sudo().repair_exchange_id.lot_id
            if old_lot:
                # máy đổi mới giữ nguyên hạn của máy cũ
                terms = {
                    'warranty_partner_id': old_lot.warranty_partner_id.id,
                    'warranty_sale_order_id': old_lot.warranty_sale_order_id.id,
                    'warranty_start_date': old_lot.warranty_start_date,
                    'warranty_months': old_lot.warranty_months,
                    'exchange_days': old_lot.exchange_days,
                }
            else:
                terms = {
                    'warranty_partner_id': move.picking_id.partner_id.commercial_partner_id.id,
                    'warranty_sale_order_id': move.sale_line_id.order_id.id,
                    'warranty_start_date': today,
                    'warranty_months': move.product_id.warranty_months,
                    'exchange_days': move.product_id.exchange_days,
                }
            # người validate phiếu giao là nhân viên kho, không có quyền sửa field bảo hành
            lots.sudo().write(terms)
