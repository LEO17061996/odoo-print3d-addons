from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

EXCHANGE_LOCKED_FIELDS = {'picking_type_id', 'location_id', 'location_dest_id'}


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    repair_exchange_id = fields.Many2one(
        'repair.order', string='Exchange of Repair', index='btree_not_null', copy=False,
    )

    def _check_exchange_link(self, vals_list):
        if not self.env.su and any('repair_exchange_id' in vals for vals in vals_list):
            raise AccessError(self.env._('The exchange links are set only by the "Exchange for New Unit" button.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_exchange_link(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._check_exchange_link([vals])
        if EXCHANGE_LOCKED_FIELDS & vals.keys() and not self.env.su and self.filtered('repair_exchange_id'):
            raise UserError(self.env._(
                'The operation type and the locations of an exchange transfer cannot change. '
                'Cancel the exchange transfer if the machine will not be exchanged.'
            ))
        return super().write(vals)

    @api.model
    def _live_exchange_deliveries(self, lots=None):
        # lệnh giao đổi máy chưa huỷ, chưa xong; nếu có lots thì chỉ những lệnh chọn các máy đó
        domain = [
            ('repair_exchange_id', '!=', False), ('picking_type_code', '=', 'outgoing'),
            ('state', 'not in', ('cancel', 'done')),
        ]
        if lots is not None:
            domain.append(('repair_exchange_id.exchange_lot_id', 'in', lots.ids))
        return self.sudo().search(domain)

    def action_cancel(self):
        res = super().action_cancel()
        # người huỷ phiếu kho có thể không có quyền sửa phiếu sửa chữa và số sê-ri
        self.sudo().repair_exchange_id._undo_exchange_if_cancelled()
        return res
