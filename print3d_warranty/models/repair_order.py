from contextlib import contextmanager, nullcontext
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import SQL, format_date

from .stock_lot import WARRANTY_STATES

DECISIONS = [
    ('in_warranty', 'Covered by Warranty'),
    ('out_of_warranty', 'Out of Warranty'),
    ('refused', 'Warranty Refused'),
]
# những field làm đổi kết luận hoặc là chính kết luận, khoá khi phiếu đã xong hoặc huỷ
CONCLUSION_FIELDS = {'warranty_decision', 'refusal_reason_id', 'lot_id', 'received_date', 'seal_broken'}
MANAGER_GROUP = 'print3d_warranty.group_warranty_manager'
VENDOR_FIELDS = {'vendor_sent_date', 'vendor_case_ref', 'vendor_returned_date'}
VENDOR_STATES = [
    ('none', 'Not Sent'),
    ('at_vendor', 'At Vendor'),
    ('returned', 'Returned by Vendor'),
]
VENDOR_OVERDUE_DAYS = 30
# chỉ luồng đổi máy (sudo hẹp) được nối hay gỡ các liên kết này
EXCHANGE_LINK_FIELDS = {'exchange_lot_id', 'exchange_picking_ids'}


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    received_date = fields.Date(
        string='Received On', required=True, copy=False,
        default=lambda self: fields.Date.context_today(self),
    )
    intake_channel = fields.Selection(
        [('store', 'In Store'), ('onsite', 'At Customer Site'), ('courier', 'By Courier')],
        string='Received At', required=True, default='store',
    )
    reported_issue = fields.Text(string='Reported Issue')
    error_code = fields.Char(string='Error Code on Machine')
    accessory_ids = fields.Many2many(
        'print3d.warranty.accessory', 'repair_order_warranty_accessory_rel',
        'repair_id', 'accessory_id', string='Accessories Included',
    )
    condition_note = fields.Text(string='Outside Condition')
    seal_broken = fields.Boolean(string='Warranty Seal Broken or Missing')
    promised_date = fields.Date(string='Promised Return')
    is_late = fields.Boolean(string='Late Return', compute='_compute_is_late', search='_search_is_late')
    done_date = fields.Date(string='Returned On', readonly=True, copy=False)
    processing_days = fields.Integer(
        string='Processing Days', compute='_compute_processing_days', store=True, aggregator='avg',
    )
    was_late = fields.Boolean(string='Returned Late', compute='_compute_was_late', store=True)
    warranty_can_decide = fields.Boolean(compute='_compute_warranty_can_decide')

    received_warranty_state = fields.Selection(
        WARRANTY_STATES, string='Warranty on Received Date', compute='_compute_received_warranty_state',
    )
    warranty_suggestion = fields.Selection(
        DECISIONS, string='System Suggestion', compute='_compute_warranty_suggestion',
    )
    warranty_decision = fields.Selection(
        DECISIONS, string='Decision', compute='_compute_warranty_decision',
        store=True, readonly=False, tracking=True, copy=False,
    )
    refusal_reason_id = fields.Many2one(
        'print3d.warranty.refusal.reason', string='Refusal Reason', tracking=True, copy=False,
    )
    fault_type_id = fields.Many2one(
        'print3d.warranty.fault.type', string='Fault Type', tracking=True, copy=False,
    )

    vendor_sent_date = fields.Date(string='Sent to Vendor On', tracking=True, copy=False)
    vendor_case_ref = fields.Char(string='Vendor Case Reference', tracking=True, copy=False)
    vendor_returned_date = fields.Date(string='Returned by Vendor On', tracking=True, copy=False)
    vendor_state = fields.Selection(
        VENDOR_STATES, string='Vendor', compute='_compute_vendor_state', store=True,
    )
    vendor_days = fields.Integer(string='Days at Vendor', compute='_compute_vendor_overdue')
    vendor_overdue = fields.Boolean(compute='_compute_vendor_overdue', search='_search_vendor_overdue')

    exchange_lot_id = fields.Many2one('stock.lot', string='Exchanged Unit', readonly=True, copy=False, tracking=True)
    exchange_picking_ids = fields.One2many(
        'stock.picking', 'repair_exchange_id', string='Exchange Transfers', copy=False,
    )
    can_exchange = fields.Boolean(compute='_compute_can_exchange')

    @api.depends('promised_date', 'state')
    @api.depends_context('tz', 'uid')
    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for repair in self:
            repair.is_late = bool(
                repair.promised_date and repair.promised_date < today
                and repair.state not in ('done', 'cancel')
            )

    def _search_is_late(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            return NotImplemented
        today = fields.Date.context_today(self)
        if (operator == '=') == value:
            return Domain([('promised_date', '<', today), ('state', 'not in', ('done', 'cancel'))])
        return (
            Domain('promised_date', '=', False) | Domain('promised_date', '>=', today)
            | Domain('state', 'in', ('done', 'cancel'))
        )

    @api.depends('done_date', 'received_date')
    def _compute_processing_days(self):
        for repair in self:
            repair.processing_days = (repair.done_date - repair.received_date).days if repair.done_date else 0

    @api.depends('done_date', 'promised_date')
    def _compute_was_late(self):
        for repair in self:
            repair.was_late = bool(repair.done_date and repair.promised_date and repair.done_date > repair.promised_date)

    @api.depends('vendor_sent_date', 'vendor_returned_date')
    def _compute_vendor_state(self):
        for repair in self:
            if not repair.vendor_sent_date:
                repair.vendor_state = 'none'
            elif repair.vendor_returned_date:
                repair.vendor_state = 'returned'
            else:
                repair.vendor_state = 'at_vendor'

    @api.depends('vendor_state', 'vendor_sent_date', 'state')
    @api.depends_context('tz', 'uid')
    def _compute_vendor_overdue(self):
        today = fields.Date.context_today(self)
        for repair in self:
            at_vendor = repair.vendor_state == 'at_vendor' and repair.state not in ('done', 'cancel')
            repair.vendor_days = (today - repair.vendor_sent_date).days if at_vendor else 0
            repair.vendor_overdue = repair.vendor_days > VENDOR_OVERDUE_DAYS

    def _search_vendor_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            return NotImplemented
        cutoff = fields.Date.context_today(self) - timedelta(days=VENDOR_OVERDUE_DAYS)
        overdue = Domain([
            ('vendor_state', '=', 'at_vendor'), ('state', 'not in', ('done', 'cancel')),
            ('vendor_sent_date', '<', cutoff),
        ])
        if (operator == '=') == value:
            return overdue
        return (
            Domain('vendor_state', '!=', 'at_vendor') | Domain('state', 'in', ('done', 'cancel'))
            | Domain('vendor_sent_date', '>=', cutoff)
        )

    @api.constrains('vendor_sent_date', 'vendor_returned_date', 'received_date')
    def _check_vendor_dates(self):
        for repair in self:
            sent, returned = repair.vendor_sent_date, repair.vendor_returned_date
            if returned and not sent:
                raise ValidationError(self.env._('Enter the date the machine was sent to the vendor first.'))
            if returned and returned < sent:
                raise ValidationError(self.env._('The vendor cannot return the machine before it was sent.'))
            if sent and repair.received_date and sent < repair.received_date:
                raise ValidationError(self.env._('The machine cannot be sent to the vendor before it was received.'))

    @api.depends(
        'lot_id.warranty_start_date', 'lot_id.exchange_end_date', 'received_date',
        'warranty_decision', 'state', 'exchange_picking_ids.state',
    )
    def _compute_can_exchange(self):
        for repair in self:
            repair.can_exchange = not repair._exchange_blocker()

    @api.depends('lot_id.warranty_start_date', 'lot_id.warranty_end_date', 'received_date')
    def _compute_received_warranty_state(self):
        for repair in self:
            lot = repair.lot_id
            if not lot:
                repair.received_warranty_state = False
            elif not lot.warranty_start_date:
                repair.received_warranty_state = 'not_sold'
            elif not lot.warranty_end_date:
                repair.received_warranty_state = 'none'
            elif repair.received_date and repair.received_date <= lot.warranty_end_date:
                repair.received_warranty_state = 'active'
            else:
                repair.received_warranty_state = 'expired'

    @api.depends('received_warranty_state', 'seal_broken')
    def _compute_warranty_suggestion(self):
        for repair in self:
            if repair.received_warranty_state != 'active':
                repair.warranty_suggestion = 'out_of_warranty'
            elif repair.seal_broken:
                repair.warranty_suggestion = 'refused'
            else:
                repair.warranty_suggestion = 'in_warranty'

    @api.depends('warranty_suggestion')
    def _compute_warranty_decision(self):
        for repair in self:
            # chỉ điền khi chưa có kết luận, đổi theo gợi ý là việc của _follow_suggestion
            repair.warranty_decision = repair.warranty_decision or repair.warranty_suggestion

    @api.depends_context('uid')
    def _compute_warranty_can_decide(self):
        can_decide = self._can_decide()
        for repair in self:
            repair.warranty_can_decide = can_decide

    @api.constrains('under_warranty')
    def _check_under_warranty_unused(self):
        if any(repair.under_warranty for repair in self):
            raise ValidationError(self.env._(
                'The warranty decision covers the parts. Do not tick "Under Warranty".'
            ))

    @api.onchange('seal_broken', 'lot_id', 'received_date')
    def _onchange_warranty_inputs(self):
        for repair in self:
            origin = repair._origin
            if not origin or origin.warranty_decision == origin.warranty_suggestion:
                repair.warranty_decision = repair.warranty_suggestion

    @api.depends('lot_id.warranty_partner_id')
    def _compute_partner_id(self):
        kept = {repair: repair.partner_id for repair in self}
        super()._compute_partner_id()
        for repair in self:
            # core đặt khách theo phiếu trả hàng và xoá khách đã chọn tay khi không có phiếu
            repair.partner_id = repair.partner_id or kept[repair] or repair.lot_id.warranty_partner_id

    @api.model_create_multi
    def create(self, vals_list):
        self._check_exchange_links(vals_list)
        self._check_done_date_by_hand(vals_list)
        self._check_not_created_done(vals_list)
        repairs = super().create(vals_list)
        for repair, vals in zip(repairs, vals_list):
            if 'warranty_decision' in vals:
                repair._check_decision_rights()
        repairs._clear_unneeded_reason()
        repairs.filtered(lambda r: r.state not in ('draft', 'cancel'))._check_refusal_reason()
        return repairs

    def write(self, vals):
        self._check_exchange_links([vals])
        self._check_done_date_by_hand([vals])
        finishing = self.filtered(lambda r: r.state != 'done') if vals.get('state') == 'done' else self.browse()
        leaving = self.filtered(lambda r: r.state == 'done') if vals.get('state', 'done') != 'done' else self.browse()
        if vals.get('state') == 'done':
            self._check_not_at_vendor()
            self._check_fault_type_chosen(vals)
        if VENDOR_FIELDS & vals.keys() and any(repair.state in ('done', 'cancel') for repair in self):
            raise UserError(self.env._('The vendor details can no longer change on a finished or cancelled repair.'))
        if 'lot_id' in vals and any(
            repair._has_live_exchange() and repair.lot_id.id != vals['lot_id'] for repair in self
        ):
            raise UserError(self.env._('The serial number cannot change after the machine was exchanged.'))
        if 'fault_type_id' in vals and any(
            repair.state in ('done', 'cancel') and repair.fault_type_id.id != vals['fault_type_id'] for repair in self
        ):
            raise UserError(self.env._('The fault type can no longer change on a finished or cancelled repair.'))
        changes_conclusion = CONCLUSION_FIELDS & vals.keys()
        if not changes_conclusion and 'state' not in vals:
            return super().write(vals)
        if changes_conclusion:
            if any(repair.state in ('done', 'cancel') for repair in self):
                raise UserError(self.env._(
                    'The warranty decision, its reason, the serial number, the received date and the seal '
                    'can no longer change on a finished or cancelled repair.'
                ))
            follow = nullcontext() if 'warranty_decision' in vals else self._follow_suggestion()
            with self.move_ids._reprice_on_change(), follow:
                res = super().write(vals)
            if 'warranty_decision' in vals:
                self._check_decision_rights()
        else:
            res = super().write(vals)
        if finishing:
            super(RepairOrder, finishing).write({'done_date': fields.Date.context_today(self)})
        if leaving:
            super(RepairOrder, leaving).write({'done_date': False})
        self._clear_unneeded_reason()
        self.filtered(lambda r: r.state not in ('draft', 'cancel'))._check_refusal_reason()
        return res

    @contextmanager
    def _follow_suggestion(self):
        # kết luận đang bằng gợi ý nghĩa là chưa ai chốt tay, nên đi theo gợi ý mới sau khi ghi
        followers = self.filtered(
            lambda r: r.state not in ('done', 'cancel') and r.warranty_decision == r.warranty_suggestion
        )
        yield
        for repair in followers.exists():
            if repair.warranty_decision != repair.warranty_suggestion:
                super(RepairOrder, repair).write({'warranty_decision': repair.warranty_suggestion})

    def action_repair_done(self):
        self._check_not_at_vendor()
        return super().action_repair_done()

    def _check_not_at_vendor(self):
        if any(repair.vendor_state == 'at_vendor' for repair in self):
            raise UserError(self.env._(
                'The machine is still at the vendor. Enter the date the vendor returned it before ending the repair.'
            ))

    def _check_fault_type_chosen(self, vals):
        if self.env.su:
            return
        if 'fault_type_id' in vals:
            chosen = bool(vals['fault_type_id'])
        else:
            chosen = all(repair.fault_type_id for repair in self)
        if not chosen:
            raise UserError(self.env._('Choose a fault type before finishing the repair.'))

    def _check_not_created_done(self, vals_list):
        if not self.env.su and any(vals.get('state') == 'done' for vals in vals_list):
            raise UserError(self.env._(
                'A repair cannot be created as finished. Create it as a draft, then go through the steps.'
            ))

    def _check_done_date_by_hand(self, vals_list):
        if not self.env.su and any('done_date' in vals for vals in vals_list):
            raise UserError(self.env._('The return date is set when the repair is done and cannot be changed by hand.'))

    def _check_exchange_links(self, vals_list):
        # form mới gửi khoá rỗng (`[]`, `False`): không chặn khi không đổi liên kết đang lưu
        def changes_link(name, value):
            is_empty = not value or (isinstance(value, list) and all(cmd[0] == 6 and not cmd[2] for cmd in value))
            return not is_empty or bool(self.mapped(name))

        if not self.env.su and any(
            changes_link(name, vals[name]) for vals in vals_list for name in EXCHANGE_LINK_FIELDS & vals.keys()
        ):
            raise AccessError(self.env._('The exchange links are set only by the "Exchange for New Unit" button.'))

    def action_validate(self):
        # chỉ nút "Xác nhận sửa chữa" trên form gửi khoá này; gọi `action_validate` trực tiếp thì không kiểm
        if self.env.context.get('check_machine_and_customer') and any(
            not repair.product_id or not repair.partner_id for repair in self
        ):
            raise UserError(self.env._('Choose the machine and the customer before confirming the repair.'))
        res = super().action_validate()
        # máy của khách không nằm trong kho cửa hàng nên không có tồn để cảnh báo
        if res is not True and self.lot_id and not self._lot_in_own_stock():
            return self._action_repair_confirm()
        return res

    def _lot_in_own_stock(self):
        return bool(self.env['stock.quant'].sudo().search_count([
            ('lot_id', '=', self.lot_id.id),
            ('company_id', '=', self.company_id.id),
            ('location_id.usage', '=', 'internal'),
            ('quantity', '>', 0),
        ], limit=1))

    def _read_group_select(self, aggregate_spec, query):
        # lệnh chưa xong không có số ngày xử lý, không tính vào trung bình
        if aggregate_spec == 'processing_days:avg':
            return SQL(
                'AVG(%s) FILTER (WHERE %s IS NOT NULL)',
                self._field_to_sql(self._table, 'processing_days', query),
                self._field_to_sql(self._table, 'done_date', query),
            )
        return super()._read_group_select(aggregate_spec, query)

    def unlink(self):
        # nhân viên bảo hành chỉ xoá được lệnh nháp; quản lý và người ngoài nhóm bảo hành theo Odoo gốc
        if (
            not self.env.su and not self._can_decide() and self.env.user.has_group('print3d_warranty.group_warranty_user')
            and any(repair.state != 'draft' for repair in self)
        ):
            raise UserError(self.env._(
                'Only repairs in the New state can be deleted. Press "Cancel Repair" to cancel this one.'
            ))
        return super().unlink()

    def action_repair_cancel(self):
        if any(picking.state == 'done' for picking in self.exchange_picking_ids):
            raise UserError(self.env._(
                'The machine was already exchanged and an exchange transfer is done, '
                'so this repair cannot be deleted or cancelled.'
            ))
        if any(repair._has_live_exchange() for repair in self):
            raise UserError(self.env._('Cancel the exchange transfers before cancelling this repair.'))
        return super().action_repair_cancel()

    def action_repair_cancel_draft(self):
        # trong lúc huỷ, số sê-ri có thể đã đổi: mở lại thì kết luận và giá theo gợi ý hiện tại
        with self.move_ids._reprice_on_change():
            res = super().action_repair_cancel_draft()
            for repair in self.filtered(lambda r: r.warranty_decision != r.warranty_suggestion):
                super(RepairOrder, repair).write({'warranty_decision': repair.warranty_suggestion})
        self._clear_unneeded_reason()
        return res

    def _can_decide(self):
        return self.env.su or self.env.user.has_group(MANAGER_GROUP)

    def _check_decision_rights(self):
        if self._can_decide():
            return
        if any(repair.warranty_decision != repair.warranty_suggestion for repair in self):
            raise UserError(self.env._('Only warranty managers can set a decision different from the suggestion.'))

    def _check_refusal_reason(self):
        if any(r.warranty_decision == 'refused' and not r.refusal_reason_id for r in self):
            raise UserError(self.env._('Choose a refusal reason before going on with a refused repair.'))

    def _clear_unneeded_reason(self):
        to_clear = self.filtered(lambda r: r.refusal_reason_id and r.warranty_decision != 'refused')
        if to_clear:
            super(RepairOrder, to_clear).write({'refusal_reason_id': False})

    def _has_live_exchange(self):
        return any(picking.state != 'cancel' for picking in self.exchange_picking_ids)

    def _check_exchange_rights(self):
        if not self._can_decide():
            raise AccessError(self.env._('Only warranty managers can exchange a machine for a new one.'))

    def _exchange_blocker(self):
        # lý do đầu tiên không đổi máy được, rỗng khi đổi được
        lot = self.lot_id
        if self.state in ('done', 'cancel'):
            return self.env._('The repair is finished or cancelled, so the machine cannot be exchanged.')
        if any(picking.state == 'done' for picking in self.exchange_picking_ids):
            return self.env._(
                'The machine was already exchanged and an exchange transfer is done, so it cannot be exchanged again.'
            )
        if self._has_live_exchange():
            return self.env._('This machine was already exchanged. Cancel both exchange transfers to exchange again.')
        if not lot:
            return self.env._('Choose the serial number of the machine before exchanging it.')
        if not lot.warranty_start_date:
            return self.env._('The machine was not sold, so there is no exchange period.')
        if not lot.exchange_end_date:
            return self.env._(
                'This product has no exchange period. A manager can set the exchange days on the product.'
            )
        if self.received_date > lot.exchange_end_date:
            return self.env._(
                'The machine was received on %(received)s, after the exchange period ended on %(end)s.',
                received=format_date(self.env, self.received_date), end=format_date(self.env, lot.exchange_end_date),
            )
        if self.warranty_decision != 'in_warranty':
            return self.env._('The decision is not "Covered by Warranty". Only covered machines can be exchanged.')
        return False

    def _check_can_exchange(self):
        reason = self._exchange_blocker()
        if reason:
            raise UserError(reason)

    def _exchangeable_quants(self):
        # chỉ máy còn trống thật: chưa bán, chưa giữ chỗ, không đang dành cho một lần đổi khác
        self.ensure_one()
        held = self.env['stock.picking']._live_exchange_deliveries().filtered(
            lambda picking: picking.repair_exchange_id.product_id == self.product_id
        ).repair_exchange_id.exchange_lot_id
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_id.id),
            ('lot_id', '!=', False),
            ('lot_id', '!=', self.lot_id.id),
            ('lot_id', 'not in', held.ids),
            ('lot_id.warranty_start_date', '=', False),
            ('quantity', '>', 0),
            ('location_id.usage', '=', 'internal'),
            ('company_id', '=', self.company_id.id),
        ], order='quantity desc, id')
        return quants.filtered(lambda quant: quant.available_quantity > 0)

    def action_exchange(self):
        self.ensure_one()
        self._check_exchange_rights()
        self._check_can_exchange()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Exchange for New Unit'),
            'res_model': 'print3d.warranty.exchange',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_repair_id': self.id},
        }

    def _exchange_for(self, new_lot):
        self.ensure_one()
        old_lot = self.lot_id
        warehouse = self.picking_type_id.warehouse_id
        customers = self.env.ref('stock.stock_location_customers')
        source = self._exchangeable_quants().filtered(lambda quant: quant.lot_id == new_lot)[:1].location_id
        receipt, delivery = self.env['stock.picking'].with_company(self.company_id).create([
            self._exchange_picking_vals(warehouse.in_type_id, customers, self.location_id),
            self._exchange_picking_vals(warehouse.out_type_id, source, customers),
        ])
        # nối liên kết đổi máy bằng sudo hẹp, người gọi không có quyền ghi trực tiếp
        (receipt + delivery).sudo().repair_exchange_id = self
        for picking, lot in ((receipt, old_lot), (delivery, new_lot)):
            picking.action_confirm()
            # core chọn số sê-ri theo thứ tự tồn kho, ở đây phải đúng máy đã chọn
            picking.do_unreserve()
            picking.move_ids.write({'move_line_ids': [Command.create({
                'product_id': self.product_id.id,
                'product_uom_id': self.product_id.uom_id.id,
                'quantity': 1,
                'lot_id': lot.id,
                'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id,
                'picking_id': picking.id,
            })]})
        self.sudo().exchange_lot_id = new_lot
        old_lot.sudo().exchanged_to_lot_id = new_lot
        new_lot.sudo().exchanged_from_lot_id = old_lot

    def _exchange_picking_vals(self, picking_type, source, destination):
        return {
            'picking_type_id': picking_type.id,
            'partner_id': self.partner_id.id,
            'origin': self.name,
            'location_id': source.id,
            'location_dest_id': destination.id,
            'move_ids': [Command.create({
                'product_id': self.product_id.id,
                'product_uom_qty': 1,
                'product_uom': self.product_id.uom_id.id,
                'location_id': source.id,
                'location_dest_id': destination.id,
            })],
        }

    def _undo_exchange_if_cancelled(self):
        # mọi phiếu kho đổi máy đã huỷ thì coi như chưa đổi; chỉ gỡ liên kết còn trỏ đúng lần này
        for repair in self.filtered(lambda r: r.exchange_lot_id and not r._has_live_exchange()):
            old_lot, new_lot = repair.lot_id, repair.exchange_lot_id
            if new_lot.exchanged_from_lot_id == old_lot:
                new_lot.exchanged_from_lot_id = False
            if old_lot.exchanged_to_lot_id == new_lot:
                old_lot.exchanged_to_lot_id = False
            repair.exchange_lot_id = False

    def action_view_exchange_pickings(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('stock.action_picking_tree_all')
        action['name'] = action['display_name'] = self.env._('Exchange Transfers')
        action['domain'] = [('id', 'in', self.exchange_picking_ids.ids)]
        return action
