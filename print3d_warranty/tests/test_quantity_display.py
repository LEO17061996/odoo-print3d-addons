from lxml import html

from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

# Số lượng nguyên in "1", không in "1.00"; số lẻ vẫn in đủ phần lẻ.
QUANTITY_FIELDS = [
    ('sale.order.line', 'product_uom_qty'),
    ('sale.order.line', 'qty_delivered'),
    ('sale.order.line', 'qty_invoiced'),
    ('stock.move', 'product_uom_qty'),
    ('stock.move', 'quantity'),
    ('stock.move.line', 'quantity'),
    ('account.move.line', 'quantity'),
]
# Đơn giá cũng vậy: tiền đồng không có số lẻ, "0" chứ không "0.00".
PRICE_FIELDS = [
    ('sale.order.line', 'price_unit'),
    ('account.move.line', 'price_unit'),
]


@tagged('post_install', '-at_install')
class TestQuantityDisplay(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.part = cls.env['product.product'].create({'type': 'consu', 'name': 'Display Part', 'list_price': 0.0})
        cls.customer = cls.env['res.partner'].create({'name': 'Display Customer'})

    def _float_html(self, record, field_name):
        return self.env['ir.qweb.field.float'].record_to_html(record, field_name, {})

    def test_quantity_fields_keep_their_precision(self):
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        for model, field_name in QUANTITY_FIELDS:
            with self.subTest(field=f'{model}.{field_name}'):
                field = self.env[model]._fields[field_name]
                self.assertEqual(field.get_digits(self.env), (16, precision))

    def test_whole_quantities_print_without_decimals(self):
        for model, field_name in QUANTITY_FIELDS:
            with self.subTest(field=f'{model}.{field_name}'):
                record = self.env[model].new({field_name: 1.0})
                self.assertEqual(self._float_html(record, field_name), '1')
                record = self.env[model].new({field_name: 2.5})
                self.assertEqual(self._float_html(record, field_name), '2.5')

    def test_whole_unit_prices_print_without_decimals(self):
        for model, field_name in PRICE_FIELDS:
            with self.subTest(field=f'{model}.{field_name}'):
                for value, shown in ((0.0, '0'), (120000.0, '120,000'), (12.5, '12.5')):
                    record = self.env[model].new({field_name: value})
                    self.assertEqual(self._float_html(record, field_name), shown)

    def test_quotation_prints_whole_quantities(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [
                Command.create({'product_id': self.part.id, 'product_uom_qty': 1.0, 'price_unit': 0.0}),
                Command.create({'product_id': self.part.id, 'product_uom_qty': 2.5, 'price_unit': 120000.0}),
            ],
        })
        content, _ = self.env['ir.actions.report']._render_qweb_html('sale.action_report_saleorder', order.ids)
        cells = html.fromstring(content).xpath("//td[@name='td_product_quantity']")
        quantities = [cell.xpath('.//span')[0].text_content().strip() for cell in cells]
        self.assertEqual(quantities, ['1', '2.5'])
        prices = [cell.text_content().strip() for cell in html.fromstring(content).xpath("//td[@name='td_product_priceunit']")]
        self.assertEqual(prices, ['0', '120,000'])
