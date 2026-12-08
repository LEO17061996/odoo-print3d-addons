from contextlib import contextmanager, nullcontext
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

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
    is_overdue = fields.Boolean(compute='_compute_is_overdue')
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

    vendor_sent_date = fields.Date(string='Sent to Vendor On', tracking=True, copy=False)
    vendor_case_ref = fields.Char(string='Vendor Case Reference', tracking=True, copy=False)
    vendor_returned_date = fields.Date(string='Returned by Vendor On', tracking=True, copy=False)
    vendor_state = fields.Selection(
        VENDOR_STATES, string='Vendor', compute='_compute_vendor_state', store=True,
    )
    vendor_days = fields.Integer(string='Days at Vendor', compute='_compute_vendor_overdue')
    vendor_overdue = fields.Boolean(compute='_compute_vendor_overdue', search='_search_vendor_overdue')

    @api.depends('promised_date', 'state')
    @api.depends_context('tz', 'uid')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for repair in self:
            repair.is_overdue = bool(
                repair.promised_date and repair.promised_date < today
                and repair.state not in ('done', 'cancel')
            )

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
        repairs = super().create(vals_list)
        for repair, vals in zip(repairs, vals_list):
            if 'warranty_decision' in vals:
                repair._check_decision_rights()
        repairs._clear_unneeded_reason()
        repairs.filtered(lambda r: r.state not in ('draft', 'cancel'))._check_refusal_reason()
        return repairs

    def write(self, vals):
        if VENDOR_FIELDS & vals.keys() and any(repair.state in ('done', 'cancel') for repair in self):
            raise UserError(self.env._('The vendor details can no longer change on a finished or cancelled repair.'))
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

    def action_repair_end(self):
        if any(repair.vendor_state == 'at_vendor' for repair in self):
            raise UserError(self.env._(
                'The machine is still at the vendor. Enter the date the vendor returned it before ending the repair.'
            ))
        return super().action_repair_end()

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
