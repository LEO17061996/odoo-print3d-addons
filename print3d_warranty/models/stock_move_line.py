from odoo import models
from odoo.exceptions import UserError


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def write(self, vals):
        if {'picking_id', 'move_id'} & vals.keys() and not self.env.su and any(
            line.picking_id.sudo().repair_exchange_id
            and (vals.get('picking_id', line.picking_id.id) != line.picking_id.id
                 or vals.get('move_id', line.move_id.id) != line.move_id.id)
            for line in self
        ):
            raise UserError(self.env._(
                'The lines of an exchange transfer cannot move to another transfer. '
                'Cancel the exchange transfer if the machine will not be exchanged.'
            ))
        return super().write(vals)
