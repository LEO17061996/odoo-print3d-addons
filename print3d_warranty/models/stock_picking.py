from odoo import fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    repair_exchange_id = fields.Many2one(
        'repair.order', string='Exchange of Repair', index='btree_not_null', copy=False,
    )

    def action_cancel(self):
        res = super().action_cancel()
        # người huỷ phiếu kho có thể không có quyền sửa phiếu sửa chữa và số sê-ri
        self.repair_exchange_id.sudo()._undo_exchange_if_cancelled()
        return res
