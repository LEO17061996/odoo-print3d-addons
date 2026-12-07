from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

# sản phẩm, mã trong số serial, các máy đã bán (khách, số ngày trước), số máy chưa bán
DEMO_PLAN = [
    ('product_bambu_lab_a1', 'A1', [('KH001', 0), ('KH005', 355)], 1),
    ('product_anycubic_kobra_3', 'K3', [('KH002', 1), ('KH006', 425)], 1),
    ('product_elegoo_saturn_4', 'S4', [('KH003', 90), ('KH007', 600)], 1),
    ('product_creality_k1c', 'K1C', [('KH004', 200), ('KH008', 370)], 1),
]


class WarrantyDemo(models.AbstractModel):
    _name = 'print3d.warranty.demo'
    _description = 'Warranty demo data'

    @api.model
    def _load(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        today = fields.Date.context_today(self.with_context(tz='Asia/Ho_Chi_Minh'))
        for xmlid, code, sales, unsold_count in DEMO_PLAN:
            product = self.env.ref(f'print3d_warranty.{xmlid}').product_variant_id
            lots = self.env['stock.lot'].create([{
                'name': f'DEMO-{code}-{number:04d}',
                'product_id': product.id,
                'company_id': self.env.company.id,
            } for number in range(1, len(sales) + unsold_count + 1)])
            self.env['stock.quant'].with_context(inventory_mode=True).create([{
                'product_id': product.id,
                'location_id': warehouse.lot_stock_id.id,
                'lot_id': lot.id,
                'inventory_quantity': 1,
            } for lot in lots]).action_apply_inventory()
            for lot, (partner_xmlid, days_ago) in zip(lots, sales):
                self._deliver(lot, self.env.ref(f'print3d_warranty.{partner_xmlid}'))
                # máy bán trước khi dùng Odoo: lùi ngày giao về quá khứ
                lot.warranty_start_date = today - timedelta(days=days_ago)

    def _deliver(self, lot, partner):
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': lot.product_id.id})],
        })
        order.action_confirm()
        picking = order.picking_ids
        picking.do_unreserve()
        picking.move_ids.write({'move_line_ids': [Command.create({
            'product_id': lot.product_id.id,
            'quantity': 1,
            'lot_id': lot.id,
            'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id,
            'picking_id': picking.id,
        })]})
        picking.move_ids.picked = True
        # khách mẫu có số điện thoại nên stock_sms mở hộp hỏi gửi SMS thay vì validate luôn
        picking.with_context(skip_sms=True).button_validate()
        if picking.state != 'done':
            raise UserError(f'Demo delivery {picking.name} was not validated.')
