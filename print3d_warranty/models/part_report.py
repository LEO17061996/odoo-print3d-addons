from odoo import fields, models
from odoo.tools import SQL


class WarrantyPartReport(models.Model):
    _name = 'print3d.warranty.part.report'
    _description = 'Replaced Parts Report'
    _auto = False
    _order = 'date desc, id desc'

    repair_id = fields.Many2one('repair.order', string='Repair Order', readonly=True)
    product_id = fields.Many2one('product.product', string='Part', readonly=True)
    repair_product_id = fields.Many2one('product.product', string='Machine', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    warranty_covered = fields.Boolean(string='Covered by Warranty', readonly=True)
    date = fields.Date(string='Returned On', readonly=True)
    quantity = fields.Float(string='Quantity', readonly=True, min_display_digits=0)
    currency_id = fields.Many2one('res.currency', readonly=True)
    amount = fields.Monetary(string='Amount', readonly=True)

    _depends = {
        'repair.order': ['product_id', 'company_id', 'state', 'done_date'],
        'stock.move': [
            'repair_id', 'product_id', 'repair_line_type', 'state', 'quantity', 'warranty_covered', 'sale_line_id',
        ],
        'sale.order.line': ['order_id', 'price_unit', 'discount'],
        'sale.order': ['state'],
        'res.company': ['currency_id'],
    }

    @property
    def _table_query(self):
        # mỗi dòng là một move linh kiện thêm vào của phiếu đã xong; tiền lấy theo dòng báo giá, sau chiết khấu
        return SQL("""
            SELECT move.id AS id,
                   move.repair_id AS repair_id,
                   move.product_id AS product_id,
                   repair.product_id AS repair_product_id,
                   repair.company_id AS company_id,
                   company.currency_id AS currency_id,
                   move.warranty_covered AS warranty_covered,
                   repair.done_date AS date,
                   move.quantity AS quantity,
                   CASE WHEN move.warranty_covered OR quote.state = 'cancel' THEN 0
                        ELSE COALESCE(line.price_unit * (1 - line.discount / 100), 0) * move.quantity END AS amount
              FROM stock_move move
              JOIN repair_order repair ON repair.id = move.repair_id
              JOIN res_company company ON company.id = repair.company_id
              LEFT JOIN sale_order_line line ON line.id = move.sale_line_id
              LEFT JOIN sale_order quote ON quote.id = line.order_id
             WHERE repair.state = 'done' AND move.state = 'done' AND move.repair_line_type = 'add'
        """)
