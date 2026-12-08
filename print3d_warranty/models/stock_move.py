from contextlib import contextmanager

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError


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

    def write(self, vals):
        if 'picking_id' in vals and not self.env.su and any(
            move.picking_id.sudo().repair_exchange_id and move.picking_id.id != vals['picking_id'] for move in self
        ):
            raise UserError(self.env._(
                'The lines of an exchange transfer cannot move to another transfer. '
                'Cancel the exchange transfer if the machine will not be exchanged.'
            ))
        return super().write(vals)

    def _check_exchange_delivery(self):
        # lệnh giao đổi máy phải còn dòng máy, đi tới khách và chỉ giao đúng số sê-ri đã chọn
        exchange_deliveries = self.picking_id.sudo().filtered(
            lambda picking: picking.repair_exchange_id and picking.picking_type_code == 'outgoing'
        )
        for picking in exchange_deliveries:
            repair = picking.repair_exchange_id
            machine_moves = picking.move_ids.filtered(
                lambda move: move.product_id == repair.product_id and move.state != 'cancel'
            )
            if not machine_moves:
                raise UserError(self.env._(
                    'The exchange transfer for repair %(repair)s has no line for the new machine. '
                    'Cancel this transfer and exchange again.', repair=repair.name,
                ))
            for move in machine_moves.filtered(lambda move: move.id in self.ids):
                if move.location_dest_id.usage != 'customer':
                    raise UserError(self.env._(
                        'The exchange transfer for repair %(repair)s must deliver the machine to the customer. '
                        'Cancel this transfer and exchange again.', repair=repair.name,
                    ))
                lots = move.move_line_ids.filtered(lambda line: line.quantity).lot_id
                if lots != repair.exchange_lot_id:
                    raise UserError(self.env._(
                        'Repair %(repair)s exchanges the machine for serial number %(expected)s, but this transfer '
                        'delivers %(delivered)s. Change the serial number on the transfer lines to %(expected)s.',
                        repair=repair.name, expected=repair.exchange_lot_id.name,
                        delivered=', '.join(lots.mapped('name')) or '-',
                    ))
        # máy đang dành cho một lần đổi chỉ giao bằng lệnh giao đổi máy đó
        deliveries = self.filtered(lambda move: move.location_dest_id.usage == 'customer')
        lots = deliveries.move_line_ids.filtered(lambda line: line.quantity).lot_id
        held_by = self.env['stock.picking']._live_exchange_deliveries(lots) if lots else self.env['stock.picking']
        for picking in held_by:
            repair = picking.repair_exchange_id
            if any(
                move.picking_id != picking and repair.exchange_lot_id in move.move_line_ids.filtered('quantity').lot_id
                for move in deliveries
            ):
                raise UserError(self.env._(
                    'Serial number %(lot)s is held for repair %(repair)s, which waits for an exchange delivery. '
                    'Deliver it with that transfer, or cancel that transfer first.',
                    lot=repair.exchange_lot_id.name, repair=repair.name,
                ))

    def _action_done(self, cancel_backorder=False):
        self._check_exchange_delivery()
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves._set_warranty_on_delivery()
        return moves

    def _set_warranty_on_delivery(self):
        today = fields.Date.context_today(self)
        for move in self.filtered(lambda m: m.location_dest_id.usage == 'customer'):
            lots = move.move_line_ids.lot_id.filtered(lambda lot: not lot.warranty_start_date)
            repair = move.picking_id.sudo().repair_exchange_id
            if repair and move.product_id == repair.product_id:
                # máy đổi mới giữ nguyên hạn của máy cũ
                old_lot = repair.lot_id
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
