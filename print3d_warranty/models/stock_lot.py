from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain

WARRANTY_FIELDS = {
    'warranty_partner_id', 'warranty_sale_order_id', 'warranty_start_date',
    'warranty_months', 'exchange_days',
}
EXCHANGE_LINK_FIELDS = {'exchanged_to_lot_id', 'exchanged_from_lot_id'}
WARRANTY_STATES = [
    ('not_sold', 'Not Sold'),
    ('none', 'No Warranty'),
    ('active', 'In Warranty'),
    ('expired', 'Expired'),
]


class StockLot(models.Model):
    _inherit = 'stock.lot'

    _warranty_months_not_negative = models.Constraint(
        'CHECK(warranty_months >= 0)',
        'Warranty months cannot be negative.',
    )
    _exchange_days_not_negative = models.Constraint(
        'CHECK(exchange_days >= 0)',
        'Exchange days cannot be negative.',
    )

    warranty_partner_id = fields.Many2one('res.partner', string='Buyer', index='btree_not_null')
    warranty_sale_order_id = fields.Many2one('sale.order', string='Sale Order', index='btree_not_null')
    warranty_start_date = fields.Date(string='Delivered On')
    warranty_months = fields.Integer(string='Warranty (months)', default=0)
    exchange_days = fields.Integer(string='Exchange for New Within (days)', default=0)
    warranty_end_date = fields.Date(
        string='Warranty Ends', compute='_compute_warranty_end_date', store=True,
    )
    exchange_end_date = fields.Date(
        string='Exchange Ends', compute='_compute_exchange_end_date', store=True,
    )
    warranty_state = fields.Selection(
        WARRANTY_STATES, string='Warranty', compute='_compute_warranty_status',
        search='_search_warranty_state',
    )
    warranty_days_left = fields.Integer(string='Days Left', compute='_compute_warranty_status')
    can_exchange = fields.Boolean(compute='_compute_warranty_status')
    warranty_can_edit = fields.Boolean(compute='_compute_warranty_can_edit')
    exchanged_to_lot_id = fields.Many2one('stock.lot', string='Exchanged To', readonly=True, copy=False)
    exchanged_from_lot_id = fields.Many2one('stock.lot', string='Exchanged From', readonly=True, copy=False)

    @api.depends('warranty_start_date', 'warranty_months')
    def _compute_warranty_end_date(self):
        for lot in self:
            if lot.warranty_start_date and lot.warranty_months:
                lot.warranty_end_date = lot.warranty_start_date + relativedelta(months=lot.warranty_months)
            else:
                lot.warranty_end_date = False

    @api.depends('warranty_start_date', 'exchange_days')
    def _compute_exchange_end_date(self):
        for lot in self:
            if lot.warranty_start_date and lot.exchange_days:
                lot.exchange_end_date = lot.warranty_start_date + relativedelta(days=lot.exchange_days)
            else:
                lot.exchange_end_date = False

    @api.depends('warranty_start_date', 'warranty_end_date', 'exchange_end_date')
    @api.depends_context('tz', 'uid')
    def _compute_warranty_status(self):
        today = fields.Date.context_today(self)
        for lot in self:
            end_date = lot.warranty_end_date
            if not lot.warranty_start_date:
                lot.warranty_state = 'not_sold'
            elif not end_date:
                lot.warranty_state = 'none'
            elif today <= end_date:
                lot.warranty_state = 'active'
            else:
                lot.warranty_state = 'expired'
            # ngày hết hạn vẫn còn bảo hành nên tính cả hôm nay
            lot.warranty_days_left = (end_date - today).days + 1 if lot.warranty_state == 'active' else 0
            lot.can_exchange = bool(lot.exchange_end_date) and today <= lot.exchange_end_date

    def _search_warranty_state(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            return NotImplemented
        today = fields.Date.context_today(self)
        domains = {
            'not_sold': Domain('warranty_start_date', '=', False),
            'none': Domain('warranty_start_date', '!=', False) & Domain('warranty_end_date', '=', False),
            'active': Domain('warranty_end_date', '>=', today),
            'expired': Domain('warranty_end_date', '<', today),
        }
        states = {value} if operator in ('=', '!=') else set(value)
        if operator in ('!=', 'not in'):
            states = domains.keys() - states
        return Domain.OR(domains[state] for state in states if state in domains)

    @api.depends_context('uid')
    def _compute_warranty_can_edit(self):
        can_edit = self._can_edit_warranty()
        for lot in self:
            lot.warranty_can_edit = can_edit

    def _can_edit_warranty(self):
        return self.env.su or self.env.user.has_group('print3d_warranty.group_warranty_manager')

    def _check_warranty_edit(self, vals_list):
        if not self._can_edit_warranty() and any(WARRANTY_FIELDS & vals.keys() for vals in vals_list):
            raise AccessError(self.env._('Only warranty managers can change the warranty details of a serial number.'))

    def _check_sold_serial_rename(self, vals):
        if 'name' in vals and not self._can_edit_warranty() and any(lot.warranty_start_date for lot in self):
            raise AccessError(self.env._('Only warranty managers can rename the serial number of a machine already delivered.'))

    def _check_exchange_links(self, vals_list):
        if not self.env.su and any(EXCHANGE_LINK_FIELDS & vals.keys() for vals in vals_list):
            raise AccessError(self.env._('The exchange links are set only by the "Exchange for New Unit" button.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_warranty_edit(vals_list)
        self._check_exchange_links(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._check_warranty_edit([vals])
        self._check_sold_serial_rename(vals)
        self._check_exchange_links([vals])
        if not {'warranty_start_date', 'warranty_months'} & vals.keys():
            return super().write(vals)
        # phiếu sửa của máy này tính lại kết luận và giá linh kiện theo hạn mới
        repairs = self.env['repair.order'].sudo().search([
            ('lot_id', 'in', self.ids), ('state', 'not in', ('done', 'cancel')),
        ])
        with repairs.move_ids._reprice_on_change(), repairs._follow_suggestion():
            return super().write(vals)
