from odoo import api, fields, models
from odoo.tools import float_utils

# Odoo 19 cho mọi đơn vị dùng chung độ chính xác "Product Unit" (2 chữ số) nên số nguyên in "1,00".
# min_display_digits=0 chỉ đổi cách in: số nguyên in "1", số lẻ vẫn in đủ ("2,5").
# Phải truyền lại digits, nếu không Odoo đặt digits=False và đổi kiểu cột, mất làm tròn.
# Odoo coi min_display_digits=0 là không đặt (điều kiện `if min_precision`), nên bản in và màn hình
# cần thêm một đoạn nhỏ hiểu số 0: bản in ở IrQwebFieldFloat dưới đây, màn hình ở static/src/quantity_display.js.


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    product_uom_qty = fields.Float(digits='Product Unit', min_display_digits=0)
    qty_delivered = fields.Float(digits='Product Unit', min_display_digits=0)
    qty_invoiced = fields.Float(digits='Product Unit', min_display_digits=0)


class StockMove(models.Model):
    _inherit = 'stock.move'

    product_uom_qty = fields.Float(digits='Product Unit', min_display_digits=0)
    quantity = fields.Float(digits='Product Unit', min_display_digits=0)


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    quantity = fields.Float(digits='Product Unit', min_display_digits=0)


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    quantity = fields.Float(digits='Product Unit', min_display_digits=0)


class IrQwebFieldFloat(models.AbstractModel):
    _inherit = 'ir.qweb.field.float'

    @api.model
    def value_to_html(self, value, options):
        if options.get('min_precision') == 0 and options.get('precision') is not None:
            # bỏ số 0 thừa bên phải: 1,00 thành 1; 2,50 thành 2,5
            _, decimals = float_utils.float_split_str(value, options['precision'])
            options = dict(options, precision=len(decimals.rstrip('0')))
        return super().value_to_html(value, options)
