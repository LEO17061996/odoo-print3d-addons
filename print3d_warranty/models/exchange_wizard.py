from odoo import api, fields, models
from odoo.exceptions import UserError


class ExchangeWizard(models.TransientModel):
    _name = 'print3d.warranty.exchange'
    _description = 'Exchange for New Unit'

    repair_id = fields.Many2one('repair.order', required=True, readonly=True)
    available_lot_ids = fields.Many2many('stock.lot', compute='_compute_available_lot_ids')
    lot_id = fields.Many2one(
        'stock.lot', string='New Serial Number', required=True,
        domain="[('id', 'in', available_lot_ids)]",
    )

    @api.depends('repair_id')
    def _compute_available_lot_ids(self):
        for wizard in self:
            wizard.available_lot_ids = wizard.repair_id._exchangeable_quants().lot_id

    def action_confirm(self):
        self.ensure_one()
        repair = self.repair_id
        repair._check_exchange_rights()
        repair._check_can_exchange()
        if self.lot_id not in repair._exchangeable_quants().lot_id:
            raise UserError(self.env._(
                'This machine is no longer free in stock: it is sold, reserved or already used for another exchange. '
                'Choose another one.'
            ))
        repair._exchange_for(self.lot_id)
        return {'type': 'ir.actions.act_window_close'}
