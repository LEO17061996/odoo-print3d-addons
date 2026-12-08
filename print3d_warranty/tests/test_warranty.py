from datetime import date, timedelta

from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

NOW = '2026-03-10 05:00:00'
DELIVERY_DAY = date(2026, 3, 10)


@tagged('post_install', '-at_install')
class TestWarranty(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company.id)], limit=1,
        )
        cls.stock_location = warehouse.lot_stock_id
        cls.supplier_location = cls.env.ref('stock.stock_location_suppliers')
        cls.shelf = cls.env['stock.location'].create({
            'name': 'Shelf A',
            'location_id': cls.stock_location.id,
            'usage': 'internal',
        })
        product_values = {
            'type': 'consu',
            'is_storable': True,
            'tracking': 'serial',
        }
        cls.printer = cls.env['product.product'].create({
            **product_values,
            'name': 'Printer 12M',
            'warranty_months': 12,
            'exchange_days': 1,
        })
        cls.printer_no_warranty = cls.env['product.product'].create({
            **product_values,
            'name': 'Printer 0M',
            'warranty_months': 0,
        })
        cls.filament = cls.env['product.product'].create({
            'name': 'Filament',
            'type': 'consu',
            'is_storable': True,
        })
        cls.lots = cls._create_lots(cls.printer, 5)
        cls.lots_no_warranty = cls._create_lots(cls.printer_no_warranty, 1)
        cls.env['stock.quant']._update_available_quantity(cls.filament, cls.stock_location, 10.0)
        cls.customer = cls.env['res.partner'].create({
            'name': 'Customer Co',
            'is_company': True,
            'child_ids': [Command.create({'name': 'Customer Co Warehouse', 'type': 'delivery'})],
        })
        cls.other_customer = cls.env['res.partner'].create({
            'name': 'Other Customer Co',
            'is_company': True,
        })
        tz = 'Asia/Ho_Chi_Minh'
        cls.staff = new_test_user(cls.env, 'warranty_staff', 'print3d_warranty.group_warranty_user', tz=tz)
        cls.manager = new_test_user(cls.env, 'warranty_manager', 'print3d_warranty.group_warranty_manager', tz=tz)

    @classmethod
    def _create_lots(cls, product, count):
        lots = cls.env['stock.lot'].create([{
            'name': f'{product.default_code or product.name}-{index:04d}',
            'product_id': product.id,
            'company_id': cls.company.id,
        } for index in range(1, count + 1)])
        for lot in lots:
            cls.env['stock.quant']._update_available_quantity(product, cls.stock_location, 1.0, lot_id=lot)
        return lots

    def _deliver(self, product, lots=(), partner=None, user=None):
        """Giao máy bằng luồng thật: đơn bán, phiếu giao gán serial, validate bằng user có tz."""
        user = user or self.staff
        order = self.env['sale.order'].create({
            'partner_id': (partner or self.customer).id,
            'order_line': [Command.create({
                'product_id': product.id,
                'product_uom_qty': len(lots) or 1,
            })],
        })
        order.action_confirm()
        picking = order.picking_ids
        if lots:
            picking.do_unreserve()
            picking.move_ids.write({'move_line_ids': [Command.create({
                'product_id': product.id,
                'product_uom_id': product.uom_id.id,
                'quantity': 1,
                'lot_id': lot.id,
                'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id,
                'picking_id': picking.id,
            }) for lot in lots]})
        self._validate(picking, user)
        return order

    def _validate(self, picking, user=None):
        user = user or self.staff
        picking.move_ids.picked = True
        picking.with_user(user).with_context(tz=user.tz).button_validate()
        self.assertEqual(picking.state, 'done')

    def _return_all(self, order):
        picking = order.picking_ids
        wizard = Form(self.env['stock.return.picking'].with_context(
            active_ids=picking.ids, active_id=picking.id, active_model='stock.picking',
        )).save()
        wizard.product_return_moves.quantity = len(picking.move_line_ids)
        return_picking = self.env['stock.picking'].browse(wizard.action_create_returns()['res_id'])
        return_picking.button_validate()
        self.assertEqual(return_picking.state, 'done')

    def _move_serial(self, lot, source, destination):
        product = lot.product_id
        move = self.env['stock.move'].create({
            'product_id': product.id,
            'product_uom_qty': 1,
            'location_id': source.id,
            'location_dest_id': destination.id,
            'move_line_ids': [Command.create({
                'product_id': product.id,
                'quantity': 1,
                'lot_id': lot.id,
                'location_id': source.id,
                'location_dest_id': destination.id,
            })],
        })
        move._action_confirm()
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')

    def _on(self, lot, moment, user=None):
        """Trạng thái bảo hành của serial tại một thời điểm UTC, xem bằng user có múi giờ (mặc định giờ VN)."""
        with freeze_time(moment):
            lot = lot.with_user(user or self.staff)
            lot.invalidate_recordset(['warranty_state', 'warranty_days_left', 'can_exchange'])
            return lot.warranty_state, lot.warranty_days_left, lot.can_exchange

    def _assert_not_written(self, lot):
        self.assertFalse(lot.warranty_start_date)
        self.assertFalse(lot.warranty_partner_id)
        self.assertEqual(lot.warranty_state, 'not_sold')

    @freeze_time(NOW)
    def test_delivery_through_sale_order_sets_warranty(self):
        lot = self.lots[0]
        order = self._deliver(self.printer, lot)
        self.assertEqual(order.picking_ids.partner_id, self.customer.child_ids)
        self.assertEqual(lot.warranty_partner_id, self.customer)
        self.assertEqual(lot.warranty_sale_order_id, order)
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
        self.assertEqual(lot.warranty_months, 12)
        self.assertEqual(lot.exchange_days, 1)
        self.assertEqual(lot.warranty_end_date, date(2027, 3, 10))
        self.assertEqual(lot.exchange_end_date, date(2026, 3, 11))
        self.assertEqual(lot.warranty_state, 'active')

    @freeze_time(NOW)
    def test_product_policy_change_after_delivery_keeps_serial_terms(self):
        lot = self.lots[0]
        self._deliver(self.printer, lot)
        self.printer.product_tmpl_id.write({'warranty_months': 24, 'exchange_days': 7})
        self.assertEqual(lot.warranty_months, 12)
        self.assertEqual(lot.exchange_days, 1)
        self.assertEqual(lot.warranty_end_date, date(2027, 3, 10))
        self.assertEqual(lot.exchange_end_date, date(2026, 3, 11))

    @freeze_time(NOW)
    def test_product_policy_change_before_delivery_is_copied_at_delivery(self):
        lot = self.lots[0]
        self.printer.product_tmpl_id.write({'warranty_months': 24, 'exchange_days': 7})
        self._deliver(self.printer, lot)
        self.assertEqual(lot.warranty_months, 24)
        self.assertEqual(lot.exchange_days, 7)
        self.assertEqual(lot.warranty_end_date, date(2028, 3, 10))
        self.assertEqual(lot.exchange_end_date, date(2026, 3, 17))

    @freeze_time(NOW)
    def test_zero_month_printer_has_no_warranty_after_delivery(self):
        lot = self.lots_no_warranty
        self._deliver(self.printer_no_warranty, lot)
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
        self.assertEqual(lot.warranty_state, 'none')
        self.assertFalse(lot.warranty_end_date)
        self.assertEqual(lot.warranty_days_left, 0)
        self.assertFalse(lot.exchange_end_date)
        self.assertFalse(lot.can_exchange)

    def test_undelivered_serial_is_not_sold(self):
        lot = self.lots[0]
        self._assert_not_written(lot)
        self.assertFalse(lot.warranty_end_date)
        self.assertEqual(lot.warranty_days_left, 0)
        self.assertFalse(lot.can_exchange)

    def test_warranty_and_exchange_boundaries(self):
        lot = self.lots[0]
        with freeze_time(NOW):
            self._deliver(self.printer, lot)
        boundaries = [
            ('2026-03-10 05:00:00', ('active', 366, True)),
            ('2026-03-11 05:00:00', ('active', 365, True)),
            ('2026-03-12 05:00:00', ('active', 364, False)),
            ('2027-03-09 05:00:00', ('active', 2, False)),
            ('2027-03-10 05:00:00', ('active', 1, False)),
            ('2027-03-11 05:00:00', ('expired', 0, False)),
            ('2028-01-01 05:00:00', ('expired', 0, False)),
            # 17:30 UTC ngày 9/3 đã là ngày 10/3 ở VN, nên tính theo múi giờ người xem thì còn 366 ngày
            ('2026-03-09 17:30:00', ('active', 366, True)),
            ('2027-03-10 16:30:00', ('active', 1, False)),
            ('2027-03-10 17:30:00', ('expired', 0, False)),
        ]
        for moment, expected in boundaries:
            with self.subTest(moment=moment):
                self.assertEqual(self._on(lot, moment), expected)

    def test_second_delivery_of_same_serial_keeps_first_terms(self):
        lot = self.lots[0]
        with freeze_time(NOW):
            first_order = self._deliver(self.printer, lot)
            self._return_all(first_order)
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
        with freeze_time('2026-06-01 05:00:00'):
            self._deliver(self.printer, lot, partner=self.other_customer)
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
        self.assertEqual(lot.warranty_partner_id, self.customer)
        self.assertEqual(lot.warranty_sale_order_id, first_order)
        self.assertEqual(lot.warranty_end_date, date(2027, 3, 10))

    @freeze_time(NOW)
    def test_manually_set_delivery_date_survives_delivery(self):
        lot = self.lots[0]
        lot.with_user(self.manager).write({'warranty_start_date': date(2025, 1, 5), 'warranty_months': 12})
        self._deliver(self.printer, lot)
        self.assertEqual(lot.warranty_start_date, date(2025, 1, 5))
        self.assertEqual(lot.warranty_end_date, date(2026, 1, 5))

    def test_receipt_and_internal_transfer_do_not_set_delivery_date(self):
        received = self.env['stock.lot'].create({
            'name': 'RECEIVED-0001',
            'product_id': self.printer.id,
            'company_id': self.company.id,
        })
        self._move_serial(received, self.supplier_location, self.stock_location)
        self._move_serial(self.lots[0], self.stock_location, self.shelf)
        self._assert_not_written(received)
        self._assert_not_written(self.lots[0])

    def test_serial_moved_to_supplier_or_inventory_location_is_not_sold(self):
        returned, written_off = self.lots[:2]
        inventory_location = self.env['stock.location'].search([
            ('usage', '=', 'inventory'), ('company_id', 'in', [self.company.id, False]),
        ], limit=1)
        self._move_serial(returned, self.stock_location, self.supplier_location)
        self._move_serial(written_off, self.stock_location, inventory_location)
        self._assert_not_written(returned)
        self._assert_not_written(written_off)

    @freeze_time(NOW)
    def test_delivery_without_sale_order_still_sets_warranty(self):
        lot = self.lots[0]
        customers = self.env.ref('stock.stock_location_customers')
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.stock_location.warehouse_id.out_type_id.id,
            'partner_id': self.customer.child_ids.id,
            'location_id': self.stock_location.id,
            'location_dest_id': customers.id,
            'move_ids': [Command.create({
                'product_id': self.printer.id,
                'product_uom_qty': 1,
                'location_id': self.stock_location.id,
                'location_dest_id': customers.id,
                'move_line_ids': [Command.create({
                    'product_id': self.printer.id,
                    'quantity': 1,
                    'lot_id': lot.id,
                    'location_id': self.stock_location.id,
                    'location_dest_id': customers.id,
                })],
            })],
        })
        picking.action_confirm()
        self._validate(picking)
        self.assertEqual(lot.warranty_partner_id, self.customer)
        self.assertFalse(lot.warranty_sale_order_id)
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)

    @freeze_time(NOW)
    def test_delivery_with_two_serials_sets_both(self):
        lots = self.lots[:2]
        order = self._deliver(self.printer, lots)
        for lot in lots:
            with self.subTest(lot=lot.name):
                self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
                self.assertEqual(lot.warranty_partner_id, self.customer)
                self.assertEqual(lot.warranty_sale_order_id, order)

    def test_delivery_of_product_without_serial_tracking(self):
        order = self._deliver(self.filament)
        self.assertEqual(order.order_line.qty_delivered, 1)

    def test_delivery_date_follows_validating_user_timezone(self):
        auckland = new_test_user(
            self.env, 'warranty_auckland', 'print3d_warranty.group_warranty_user', tz='Pacific/Auckland',
        )
        with freeze_time('2026-03-10 12:00:00'):
            self._deliver(self.printer, self.lots[0], user=auckland)
            self._deliver(self.printer, self.lots[1], user=self.staff)
        with freeze_time('2026-03-09 17:30:00'):
            self._deliver(self.printer, self.lots[2], user=self.staff)
        self.assertEqual(self.lots[0].warranty_start_date, date(2026, 3, 11))
        self.assertEqual(self.lots[1].warranty_start_date, date(2026, 3, 10))
        self.assertEqual(self.lots[2].warranty_start_date, date(2026, 3, 10))

    @freeze_time(NOW)
    def test_search_by_warranty_state(self):
        active, expired, none, not_sold = self.lots[:4]
        for lot, days_ago, months in [(active, 30, 12), (expired, 400, 12), (none, 0, 0)]:
            lot.with_user(self.manager).write({
                'warranty_start_date': DELIVERY_DAY - timedelta(days=days_ago),
                'warranty_months': months,
            })
        Lot = self.env['stock.lot']
        searched = [('id', 'in', self.lots[:4].ids)]
        for state, expected in [
            ('active', active), ('expired', expired), ('none', none), ('not_sold', not_sold),
        ]:
            with self.subTest(state=state):
                self.assertEqual(Lot.search(searched + [('warranty_state', '=', state)]), expected)
        found = Lot.search(searched + [('warranty_state', 'in', ['active', 'not_sold'])])
        self.assertEqual(found, active | not_sold)

    @freeze_time(NOW)
    def test_staff_can_read_but_not_write_warranty_fields(self):
        lot = self.lots[0]
        order = self._deliver(self.printer, lot)
        as_staff = lot.with_user(self.staff)
        self.assertEqual(as_staff.warranty_end_date, date(2027, 3, 10))
        self.assertEqual(as_staff.warranty_state, 'active')
        blocked = {
            'warranty_start_date': date(2026, 1, 1),
            'warranty_months': 3,
            'exchange_days': 5,
            'warranty_partner_id': self.other_customer.id,
            'warranty_sale_order_id': False,
        }
        for field, value in blocked.items():
            with self.subTest(field=field), self.assertRaises(UserError):
                as_staff.write({field: value})
        self.assertEqual(lot.warranty_start_date, DELIVERY_DAY)
        self.assertEqual(lot.warranty_months, 12)
        self.assertEqual(lot.warranty_sale_order_id, order)

    def test_staff_cannot_create_serial_with_warranty_fields(self):
        values = {'name': 'STAFF-0001', 'product_id': self.printer.id, 'company_id': self.company.id}
        with self.assertRaises(UserError):
            self.env['stock.lot'].with_user(self.staff).create({**values, 'warranty_start_date': DELIVERY_DAY})
        lot = self.env['stock.lot'].with_user(self.staff).create(values)
        self.assertFalse(lot.warranty_start_date)

    def test_groups_imply_each_other(self):
        self.assertTrue(self.staff.has_group('stock.group_stock_user'))
        self.assertTrue(self.manager.has_group('print3d_warranty.group_warranty_user'))
        self.assertFalse(self.staff.has_group('print3d_warranty.group_warranty_manager'))
        self.assertTrue(self.env.ref('base.user_admin').has_group('print3d_warranty.group_warranty_manager'))

    @freeze_time(NOW)
    def test_manager_edit_recomputes_end_dates(self):
        lot = self.lots[0]
        self._deliver(self.printer, lot)
        as_manager = lot.with_user(self.manager)
        as_manager.write({
            'warranty_start_date': date(2026, 1, 15),
            'warranty_months': 6,
            'exchange_days': 10,
            'warranty_partner_id': self.other_customer.id,
        })
        self.assertEqual(lot.warranty_partner_id, self.other_customer)
        self.assertEqual(lot.warranty_end_date, date(2026, 7, 15))
        self.assertEqual(lot.exchange_end_date, date(2026, 1, 25))
        as_manager.warranty_months = 24
        self.assertEqual(lot.warranty_end_date, date(2028, 1, 15))
        as_manager.write({'warranty_start_date': date(2026, 8, 31), 'warranty_months': 6})
        self.assertEqual(lot.warranty_end_date, date(2027, 2, 28))
        as_manager.exchange_days = 3
        self.assertEqual(lot.exchange_end_date, date(2026, 9, 3))

    def test_policy_defaults_to_zero(self):
        self.assertEqual(self.filament.warranty_months, 0)
        self.assertEqual(self.filament.exchange_days, 0)

    def test_negative_policy_values_are_rejected(self):
        template = self.printer.product_tmpl_id
        for field in ('warranty_months', 'exchange_days'):
            with self.subTest(field=field):
                with mute_logger('odoo.sql_db'), self.assertRaises(Exception) as caught:
                    template.write({field: -1})
                    template.flush_recordset()
                self.assertIsInstance(caught.exception, (ValidationError, IntegrityError))
