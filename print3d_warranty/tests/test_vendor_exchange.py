from datetime import date, timedelta
from itertools import count

from freezegun import freeze_time
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

DELIVERED = date(2026, 3, 10)
RECEIVED = date(2026, 3, 12)
EXCHANGE_END = date(2026, 3, 17)
EARLY = date(2025, 1, 1)
NOW = '2026-03-10 05:00:00'
LATER = '2026-03-14 05:00:00'


@tagged('post_install', '-at_install')
class TestVendorExchange(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company.id)], limit=1,
        )
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.customers = cls.env.ref('stock.stock_location_customers')
        cls.shelf = cls.env['stock.location'].create({
            'name': 'Exchange shelf',
            'location_id': cls.stock_location.id,
            'usage': 'internal',
        })
        cls.repair_type = cls.warehouse.repair_type_id
        cls.not_internal = {
            usage: cls.env['stock.location'].create({
                'name': f'Exchange {usage}', 'usage': usage, 'company_id': cls.company.id,
            }) for usage in ('transit', 'inventory')
        }
        cls.serials = count(1)
        serial_values = {'type': 'consu', 'is_storable': True, 'tracking': 'serial'}
        cls.printer = cls.env['product.product'].create({
            **serial_values, 'name': 'Exchange Printer 12M', 'warranty_months': 12, 'exchange_days': 7,
        })
        cls.other_printer = cls.env['product.product'].create({
            **serial_values, 'name': 'Exchange Other Printer', 'warranty_months': 12, 'exchange_days': 7,
        })
        cls.customer = cls.env['res.partner'].create({'name': 'Exchange Customer Co', 'is_company': True})
        cls.other_customer = cls.env['res.partner'].create({'name': 'Exchange Other Customer Co', 'is_company': True})
        cls.other_company = cls.env['res.company'].create({'name': 'Exchange Other Co'})
        cls.other_warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.other_company.id)], limit=1,
        )
        tz = 'Asia/Ho_Chi_Minh'
        cls.staff = new_test_user(cls.env, 'exchange_staff', 'print3d_warranty.group_warranty_user', tz=tz)
        cls.manager = new_test_user(cls.env, 'exchange_manager', 'print3d_warranty.group_warranty_manager', tz=tz)
        cls.utc_staff = new_test_user(cls.env, 'exchange_utc_staff', 'print3d_warranty.group_warranty_user', tz='UTC')

    def _lot(self, product=None, location=None, company=None):
        product = product or self.printer
        lot = self.env['stock.lot'].create({
            'name': f'EXCH-{next(self.serials):04d}',
            'product_id': product.id,
            'company_id': (company or self.company).id,
        })
        self.env['stock.quant']._update_available_quantity(
            product, location or self.stock_location, 1.0, lot_id=lot,
        )
        return lot

    def _deliver(self, product, lot, user=None):
        user = user or self.staff
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 1})],
        })
        order.action_confirm()
        picking = order.picking_ids
        picking.do_unreserve()
        picking.move_ids.write({'move_line_ids': [Command.create({
            'product_id': product.id,
            'product_uom_id': product.uom_id.id,
            'quantity': 1,
            'lot_id': lot.id,
            'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id,
            'picking_id': picking.id,
        })]})
        self._validate(picking, user)
        return order

    def _validate(self, picking, user=None):
        user = user or self.staff
        picking.move_ids.picked = True
        picking.with_user(user).with_context(tz=user.tz).button_validate()
        self.assertEqual(picking.state, 'done')

    def _sold_lot(self, delivered=DELIVERED):
        with freeze_time(f'{delivered} 05:00:00'):
            lot = self._lot()
            self._deliver(self.printer, lot)
        return lot

    def _repair(self, lot=None, user=None, **values):
        vals = {
            'product_id': (lot.product_id if lot else self.printer).id,
            'picking_type_id': self.repair_type.id,
            'received_date': RECEIVED,
            **values,
        }
        if lot:
            vals['lot_id'] = lot.id
        return self.env['repair.order'].with_user(user or self.manager).create(vals)

    def _case(self):
        """Phiếu đủ điều kiện đổi máy: máy bán 10/3, hạn đổi hết 17/3, nhận 12/3; kèm một máy mới trong kho."""
        old = self._sold_lot()
        return self._repair(old), old, self._lot()

    def _wizard(self, repair, lot, user=None):
        user = user or self.manager
        action = repair.with_user(user).action_exchange()
        return self.env[action['res_model']].with_user(user).with_context(**action['context']).create({
            'lot_id': lot.id,
        })

    def _exchange(self, repair, lot, user=None):
        return self._wizard(repair, lot, user).action_confirm()

    def _pickings(self, repair):
        pickings = repair.exchange_picking_ids.filtered(lambda picking: picking.state != 'cancel')
        self.assertEqual(len(pickings), 2)
        receipt = pickings.filtered(lambda picking: picking.picking_type_code == 'incoming')
        delivery = pickings.filtered(lambda picking: picking.picking_type_code == 'outgoing')
        self.assertEqual((len(receipt), len(delivery)), (1, 1))
        return receipt, delivery

    def _finish(self, repair):
        repair.action_validate()
        repair.action_repair_start()
        repair.fault_type_id = self.env.ref('print3d_warranty.fault_other')
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def _assert_user_error(self, function, *args, **kwargs):
        with self.assertRaises(UserError) as caught:
            function(*args, **kwargs)
        self.assertNotIsInstance(caught.exception, AccessError)

    def _sent_days_ago(self, days, user=None, **values):
        today = fields.Date.context_today(self.env['repair.order'].with_user(user or self.staff))
        return self._repair(
            self._lot(), vendor_sent_date=today - timedelta(days=days), received_date=EARLY, **values,
        )

    # --- gửi hãng: ngày và trạng thái ---

    def test_vendor_state_follows_the_dates(self):
        repair = self._repair(self._lot())
        self.assertEqual(repair.vendor_state, 'none')
        repair.vendor_sent_date = RECEIVED
        self.assertEqual(repair.vendor_state, 'at_vendor')
        repair.vendor_returned_date = RECEIVED + timedelta(days=14)
        self.assertEqual(repair.vendor_state, 'returned')
        repair.vendor_returned_date = False
        self.assertEqual(repair.vendor_state, 'at_vendor')
        repair.vendor_sent_date = False
        self.assertEqual(repair.vendor_state, 'none')

    def test_vendor_state_is_stored_and_searchable(self):
        none = self._repair(self._lot())
        at_vendor = self._repair(self._lot(), vendor_sent_date=RECEIVED)
        returned = self._repair(
            self._lot(), vendor_sent_date=RECEIVED, vendor_returned_date=RECEIVED + timedelta(days=14),
        )
        base = [('id', 'in', (none | at_vendor | returned).ids)]
        for state, expected in [('none', none), ('at_vendor', at_vendor), ('returned', returned)]:
            with self.subTest(state=state):
                self.assertEqual(self.env['repair.order'].search(base + [('vendor_state', '=', state)]), expected)

    def test_vendor_dates_can_be_set_when_the_repair_is_created(self):
        repair = self._repair(
            self._lot(), vendor_sent_date=RECEIVED, vendor_case_ref='RMA-2026-0042',
            vendor_returned_date=RECEIVED + timedelta(days=15),
        )
        self.assertEqual(repair.vendor_case_ref, 'RMA-2026-0042')
        self.assertEqual(repair.vendor_state, 'returned')

    def test_returned_date_without_sent_date_is_rejected(self):
        self._assert_user_error(self._repair, self._lot(), vendor_returned_date=RECEIVED)
        repair = self._repair(self._lot())
        self._assert_user_error(repair.write, {'vendor_returned_date': RECEIVED})
        self.assertFalse(repair.vendor_returned_date)

    def test_returned_date_before_sent_date_is_rejected(self):
        repair = self._repair(self._lot(), vendor_sent_date=RECEIVED + timedelta(days=5))
        self._assert_user_error(repair.write, {'vendor_returned_date': RECEIVED + timedelta(days=4)})
        repair.vendor_returned_date = RECEIVED + timedelta(days=5)
        self.assertEqual(repair.vendor_state, 'returned')

    def test_sent_date_cannot_be_cleared_or_moved_after_the_returned_date(self):
        returned = RECEIVED + timedelta(days=14)
        repair = self._repair(self._lot(), vendor_sent_date=RECEIVED, vendor_returned_date=returned)
        self._assert_user_error(repair.write, {'vendor_sent_date': False})
        self._assert_user_error(repair.write, {'vendor_sent_date': returned + timedelta(days=1)})
        self.assertEqual(repair.vendor_sent_date, RECEIVED)
        self.assertEqual(repair.vendor_returned_date, returned)
        repair.write({'vendor_sent_date': False, 'vendor_returned_date': False})
        self.assertEqual(repair.vendor_state, 'none')

    def test_sent_date_before_received_date_is_rejected(self):
        self._assert_user_error(self._repair, self._lot(), vendor_sent_date=RECEIVED - timedelta(days=1))
        repair = self._repair(self._lot())
        self._assert_user_error(repair.write, {'vendor_sent_date': RECEIVED - timedelta(days=1)})
        repair.vendor_sent_date = RECEIVED
        self.assertEqual(repair.vendor_state, 'at_vendor')

    def test_received_date_cannot_move_past_the_sent_date(self):
        repair = self._repair(self._lot(), vendor_sent_date=RECEIVED)
        self._assert_user_error(repair.write, {'received_date': RECEIVED + timedelta(days=1)})
        repair.received_date = RECEIVED - timedelta(days=1)
        self.assertEqual(repair.received_date, RECEIVED - timedelta(days=1))

    # --- gửi hãng: trễ hạn ---

    @freeze_time(NOW)
    def test_vendor_overdue_starts_on_day_31(self):
        ages = {0: False, 29: False, 30: False, 31: True, 90: True}
        repairs = {days: self._sent_days_ago(days) for days in ages}
        for days, expected in ages.items():
            with self.subTest(days=days):
                self.assertEqual(repairs[days].with_user(self.staff).vendor_overdue, expected)

    @freeze_time(NOW)
    def test_returned_or_unsent_repair_is_never_overdue(self):
        today = fields.Date.context_today(self.env['repair.order'].with_user(self.staff))
        returned = self._sent_days_ago(60, vendor_returned_date=today - timedelta(days=5))
        unsent = self._repair(self._lot(), received_date=EARLY)
        self.assertFalse(returned.with_user(self.staff).vendor_overdue)
        self.assertFalse(unsent.with_user(self.staff).vendor_overdue)

    @freeze_time(NOW)
    def test_search_vendor_overdue(self):
        today = fields.Date.context_today(self.env['repair.order'].with_user(self.staff))
        overdue = self._sent_days_ago(31) | self._sent_days_ago(45)
        not_overdue = (
            self._sent_days_ago(30) | self._sent_days_ago(5)
            | self._sent_days_ago(60, vendor_returned_date=today)
            | self._repair(self._lot(), received_date=EARLY)
        )
        base = [('id', 'in', (overdue | not_overdue).ids)]
        repairs = self.env['repair.order'].with_user(self.staff)
        self.assertEqual(repairs.search(base + [('vendor_overdue', '=', True)]), overdue)
        self.assertEqual(repairs.search(base + [('vendor_overdue', '=', False)]), not_overdue)

    @freeze_time('2026-03-10 18:30:00')
    def test_vendor_overdue_follows_user_timezone(self):
        # 18:30 UTC ngày 10/3 đã là 11/3 ở VN: gửi 8/2 là 31 ngày với người dùng VN, 30 ngày với người dùng UTC
        repair = self._repair(self._lot(), vendor_sent_date=date(2026, 2, 8), received_date=EARLY)
        base = [('id', '=', repair.id), ('vendor_overdue', '=', True)]
        self.assertTrue(repair.with_user(self.staff).vendor_overdue)
        self.assertEqual(self.env['repair.order'].with_user(self.staff).search(base), repair)
        self.assertFalse(repair.with_user(self.utc_staff).vendor_overdue)
        self.assertFalse(self.env['repair.order'].with_user(self.utc_staff).search(base))

    # --- gửi hãng: kết thúc sửa và huỷ ---

    @freeze_time(LATER)
    def test_cannot_finish_repair_while_at_vendor(self):
        repair = self._repair(self._lot(), vendor_sent_date=RECEIVED)
        self.assertFalse(repair.vendor_overdue)
        repair.action_validate()
        repair.action_repair_start()
        repair.fault_type_id = self.env.ref('print3d_warranty.fault_other')
        with self.assertRaisesRegex(UserError, 'still at the vendor'):
            repair.action_repair_end()
        self.assertEqual(repair.state, 'under_repair')
        repair.vendor_returned_date = RECEIVED + timedelta(days=14)
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def test_repair_never_sent_or_already_returned_can_finish(self):
        self._finish(self._repair(self._lot()))
        self._finish(self._repair(
            self._lot(), vendor_sent_date=RECEIVED, vendor_returned_date=RECEIVED + timedelta(days=14),
        ))

    def test_repair_at_vendor_can_still_be_cancelled(self):
        repair = self._repair(self._lot(), vendor_sent_date=RECEIVED)
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')

    @freeze_time(NOW)
    def test_cancelled_repair_is_never_overdue(self):
        repair = self._sent_days_ago(45)
        self.assertTrue(repair.with_user(self.staff).vendor_overdue)
        repair.action_repair_cancel()
        self.assertFalse(repair.with_user(self.staff).vendor_overdue)
        found = self.env['repair.order'].with_user(self.staff).search([
            ('id', '=', repair.id), ('vendor_overdue', '=', True),
        ])
        self.assertFalse(found)

    # --- gửi hãng: quyền và khoá ---

    def test_staff_can_write_the_vendor_fields(self):
        repair = self._repair(self._lot(), user=self.staff)
        repair.with_user(self.staff).write({
            'vendor_sent_date': RECEIVED,
            'vendor_case_ref': 'RMA-77',
            'vendor_returned_date': RECEIVED + timedelta(days=20),
        })
        self.assertEqual(repair.vendor_case_ref, 'RMA-77')
        self.assertEqual(repair.vendor_state, 'returned')

    def test_vendor_fields_are_locked_on_done_or_cancelled_repair(self):
        changes = {
            'vendor_sent_date': RECEIVED + timedelta(days=1),
            'vendor_case_ref': 'CHANGED',
            'vendor_returned_date': RECEIVED + timedelta(days=30),
        }
        for ending in ('done', 'cancelled'):
            repair = self._repair(
                self._lot(), vendor_sent_date=RECEIVED, vendor_case_ref='RMA-1',
                vendor_returned_date=RECEIVED + timedelta(days=14),
            )
            if ending == 'done':
                self._finish(repair)
            else:
                repair.action_repair_cancel()
            for user in (self.staff, self.manager):
                for field, value in changes.items():
                    with self.subTest(ending=ending, user=user.login, field=field):
                        self._assert_user_error(repair.with_user(user).write, {field: value})
            self.assertEqual(repair.vendor_sent_date, RECEIVED)
            self.assertEqual(repair.vendor_case_ref, 'RMA-1')
            self.assertEqual(repair.vendor_returned_date, RECEIVED + timedelta(days=14))

    def test_vendor_works_whatever_the_warranty_decision(self):
        out_of_warranty = self._repair(self._lot())
        self.assertEqual(out_of_warranty.warranty_decision, 'out_of_warranty')
        out_of_warranty.vendor_sent_date = RECEIVED
        self.assertEqual(out_of_warranty.vendor_state, 'at_vendor')
        in_warranty = self._repair(self._sold_lot())
        self.assertEqual(in_warranty.warranty_decision, 'in_warranty')
        in_warranty.vendor_sent_date = RECEIVED
        self.assertEqual(in_warranty.vendor_state, 'at_vendor')

    def test_vendor_and_exchange_fields_are_tracked(self):
        fields_by_name = self.env['repair.order']._fields
        for name in ('vendor_sent_date', 'vendor_case_ref', 'vendor_returned_date', 'exchange_lot_id'):
            with self.subTest(field=name):
                self.assertTrue(fields_by_name[name].tracking)

    # --- đổi máy: điều kiện ---

    def test_can_exchange_when_sold_in_window_in_warranty_and_open(self):
        repair, _old, _new = self._case()
        self.assertTrue(repair.can_exchange)

    def test_cannot_exchange_without_serial_or_with_unsold_serial(self):
        self.assertFalse(self._repair().can_exchange)
        self.assertFalse(self._repair(self._lot()).can_exchange)

    def test_exchange_window_includes_its_last_day(self):
        repair, _old, _new = self._case()
        for received, expected in [
            (DELIVERED, True), (EXCHANGE_END - timedelta(days=1), True),
            (EXCHANGE_END, True), (EXCHANGE_END + timedelta(days=1), False),
        ]:
            with self.subTest(received=received):
                repair.received_date = received
                self.assertEqual(repair.can_exchange, expected)

    def test_exchange_window_uses_received_date_not_today(self):
        old = self._sold_lot()
        with freeze_time('2027-01-01 05:00:00'):
            received_in_window = self._repair(old, received_date=EXCHANGE_END)
            self.assertTrue(received_in_window.can_exchange)
        with freeze_time(NOW):
            received_late = self._repair(old, received_date=EXCHANGE_END + timedelta(days=1))
            self.assertFalse(received_late.can_exchange)

    def test_cannot_exchange_serial_without_exchange_days(self):
        old = self._sold_lot()
        old.with_user(self.manager).exchange_days = 0
        self.assertFalse(self._repair(old).can_exchange)

    def test_cannot_exchange_unless_conclusion_is_in_warranty(self):
        old = self._sold_lot()
        manager_override = self._repair(old)
        manager_override.warranty_decision = 'out_of_warranty'
        self.assertFalse(manager_override.can_exchange)
        manager_override.warranty_decision = 'in_warranty'
        self.assertTrue(manager_override.can_exchange)
        refused = self._repair(old, seal_broken=True)
        self.assertEqual(refused.warranty_decision, 'refused')
        self.assertFalse(refused.can_exchange)

    def test_cannot_exchange_on_done_or_cancelled_repair(self):
        repair, _old, _new = self._case()
        self._finish(repair)
        self.assertFalse(repair.can_exchange)
        cancelled = self._repair(self._sold_lot())
        cancelled.action_repair_cancel()
        self.assertFalse(cancelled.can_exchange)

    def test_cannot_exchange_twice(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        self.assertFalse(repair.can_exchange)
        self._assert_user_error(repair.with_user(self.manager).action_exchange)

    def test_exchange_is_started_only_from_an_eligible_repair(self):
        old = self._sold_lot()
        ineligible = {
            'no serial': self._repair(),
            'unsold serial': self._repair(self._lot()),
            'late': self._repair(old, received_date=EXCHANGE_END + timedelta(days=1)),
            'refused': self._repair(old, seal_broken=True),
            'done': self._repair(self._sold_lot()),
            'cancelled': self._repair(self._sold_lot()),
        }
        self._finish(ineligible['done'])
        ineligible['cancelled'].action_repair_cancel()
        for name, repair in ineligible.items():
            with self.subTest(case=name):
                self._assert_user_error(repair.with_user(self.manager).action_exchange)

    # --- đổi máy: quyền ---

    def test_staff_cannot_exchange(self):
        repair, _old, new = self._case()
        with self.assertRaises(AccessError):
            repair.with_user(self.staff).action_exchange()
        wizard = self._wizard(repair, new)
        with self.assertRaises(AccessError):
            wizard.with_user(self.staff).action_confirm()
        self.assertFalse(repair.exchange_picking_ids)
        self.assertFalse(repair.exchange_lot_id)

    def test_exchange_respects_record_rules_of_the_user(self):
        repair, _old, _new = self._case()
        outsider = new_test_user(
            self.env, 'exchange_outsider', 'print3d_warranty.group_warranty_manager',
            company_id=self.other_company.id, company_ids=[Command.set([self.other_company.id])],
        )
        with self.assertRaises(AccessError):
            repair.with_user(outsider).action_exchange()

    def test_manager_can_create_stock_pickings(self):
        picking = self.env['stock.picking'].with_user(self.manager).create({
            'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.customers.id,
            'location_dest_id': self.stock_location.id,
            'move_ids': [Command.create({
                'product_id': self.printer.id,
                'product_uom_qty': 1,
                'location_id': self.customers.id,
                'location_dest_id': self.stock_location.id,
            })],
        })
        picking.action_confirm()
        self.assertEqual(picking.state, 'assigned')

    def test_staff_can_read_exchange_data(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        as_staff = repair.with_user(self.staff)
        self.assertEqual(as_staff.exchange_lot_id, new)
        self.assertEqual(len(as_staff.exchange_picking_ids), 2)
        self.assertEqual(old.with_user(self.staff).exchanged_to_lot_id, new)
        self.assertEqual(new.with_user(self.staff).exchanged_from_lot_id, old)

    # --- đổi máy: chọn số sê-ri ---

    def test_selectable_serials(self):
        repair, old, new = self._case()
        on_shelf = self._lot(location=self.shelf)
        emptied = self._lot()
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, -1.0, lot_id=emptied)
        never_stocked = self.env['stock.lot'].create({
            'name': 'EXCH-NEVER', 'product_id': self.printer.id, 'company_id': self.company.id,
        })
        sold = self._lot()
        sold.with_user(self.manager).write({'warranty_start_date': DELIVERED, 'warranty_months': 12})
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, 1.0, lot_id=old)
        excluded = {
            'other product': self._lot(self.other_printer),
            'out of stock': emptied,
            'never stocked': never_stocked,
            'at customer': self._lot(location=self.customers),
            'transit of the company': self._lot(location=self.not_internal['transit']),
            'inventory loss of the company': self._lot(location=self.not_internal['inventory']),
            'other company': self._lot(location=self.other_warehouse.lot_stock_id, company=self.other_company),
            'sold': sold,
            'the repair serial': old,
        }
        available = self._wizard(repair, new).available_lot_ids
        self.assertLessEqual(new | on_shelf, available)
        self.assertFalse(available & self.env['stock.lot'].union(*excluded.values()))
        self.assertFalse(available.filtered(lambda lot: lot.product_id != self.printer or lot.warranty_start_date))

    def test_server_rechecks_the_serial_on_confirm(self):
        repair, old, _new = self._case()
        emptied = self._lot()
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, -1.0, lot_id=emptied)
        sold = self._lot()
        sold.with_user(self.manager).write({'warranty_start_date': DELIVERED, 'warranty_months': 12})
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, 1.0, lot_id=old)
        wrong = {
            'other product': self._lot(self.other_printer),
            'out of stock': emptied,
            'at customer': self._lot(location=self.customers),
            'transit of the company': self._lot(location=self.not_internal['transit']),
            'inventory loss of the company': self._lot(location=self.not_internal['inventory']),
            'other company': self._lot(location=self.other_warehouse.lot_stock_id, company=self.other_company),
            'sold': sold,
            'the repair serial': old,
        }
        for name, lot in wrong.items():
            with self.subTest(case=name):
                self._assert_user_error(self._exchange, repair, lot)
        self.assertFalse(repair.exchange_picking_ids)
        self.assertFalse(repair.exchange_lot_id)

    def test_confirm_rechecks_the_repair(self):
        repair, _old, new = self._case()
        first = self._wizard(repair, new)
        second = self._wizard(repair, new)
        first.action_confirm()
        self._assert_user_error(second.action_confirm)
        self.assertEqual(len(repair.exchange_picking_ids), 2)

        other, _other_old, other_new = self._case()
        wizard = self._wizard(other, other_new)
        self._finish(other)
        self._assert_user_error(wizard.action_confirm)
        self.assertFalse(other.exchange_picking_ids)

    # --- đổi máy: phiếu kho và liên kết ---

    def test_exchange_creates_receipt_of_old_serial_and_delivery_of_new_serial(self):
        repair, old, new = self._case()
        self.env['stock.quant']._update_available_quantity(self.printer, self.shelf, 1.0, lot_id=new)
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, -1.0, lot_id=new)
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        for picking, lot in [(receipt, old), (delivery, new)]:
            with self.subTest(picking=picking.picking_type_code):
                self.assertEqual(picking.origin, repair.name)
                self.assertEqual(picking.partner_id, self.customer)
                self.assertEqual(picking.state, 'assigned')
                self.assertEqual(picking.move_ids.product_id, self.printer)
                self.assertEqual(picking.move_ids.product_uom_qty, 1)
                self.assertEqual(picking.move_line_ids.lot_id, lot)
                self.assertEqual(picking.move_line_ids.quantity, 1)
        self.assertEqual(receipt.picking_type_id, self.warehouse.in_type_id)
        self.assertEqual(receipt.location_id, self.customers)
        self.assertEqual(receipt.location_dest_id, repair.location_id)
        self.assertEqual(receipt.move_line_ids.location_dest_id, repair.location_id)
        self.assertEqual(delivery.picking_type_id, self.warehouse.out_type_id)
        self.assertEqual(delivery.location_id, self.shelf)
        self.assertEqual(delivery.location_dest_id, self.customers)
        self.assertEqual(delivery.move_line_ids.location_id, self.shelf)

    def test_exchange_links_both_serials_and_the_repair(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        self.assertEqual(repair.exchange_lot_id, new)
        self.assertEqual(old.exchanged_to_lot_id, new)
        self.assertEqual(new.exchanged_from_lot_id, old)
        self.assertFalse(old.exchanged_from_lot_id)
        self.assertFalse(new.exchanged_to_lot_id)

    def test_exchange_does_not_close_or_move_the_repair(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        self.assertEqual(repair.state, 'draft')

    def test_new_serial_is_not_sold_until_its_delivery_is_done(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        self.assertEqual(new.warranty_state, 'not_sold')
        self._validate(receipt)
        self.assertEqual(new.warranty_state, 'not_sold')
        self.assertFalse(new.warranty_start_date)
        with freeze_time(LATER):
            self._validate(delivery)
            self.assertEqual(new.warranty_state, 'active')

    def test_new_serial_takes_the_terms_of_the_old_serial(self):
        repair, old, new = self._case()
        old.with_user(self.manager).write({'warranty_months': 6, 'exchange_days': 10})
        self.printer.product_tmpl_id.write({'warranty_months': 24, 'exchange_days': 30})
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        with freeze_time(LATER):
            self._validate(receipt)
        with freeze_time('2026-04-20 05:00:00'):
            self._validate(delivery)
        self.assertEqual(new.warranty_partner_id, self.customer)
        self.assertEqual(new.warranty_sale_order_id, old.warranty_sale_order_id)
        self.assertTrue(new.warranty_sale_order_id)
        self.assertEqual(new.warranty_start_date, DELIVERED)
        self.assertEqual(new.warranty_months, 6)
        self.assertEqual(new.exchange_days, 10)
        self.assertEqual(new.warranty_end_date, date(2026, 9, 10))
        self.assertEqual(new.exchange_end_date, date(2026, 3, 20))
        self.assertEqual(new.warranty_end_date, old.warranty_end_date)
        self.assertEqual(new.exchange_end_date, old.exchange_end_date)

    def test_new_serial_takes_old_terms_when_delivery_is_done_before_receipt(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        _receipt, delivery = self._pickings(repair)
        with freeze_time(LATER):
            self._validate(delivery)
        self.assertEqual(new.warranty_start_date, old.warranty_start_date)
        self.assertEqual(new.warranty_end_date, old.warranty_end_date)
        self.assertEqual(new.warranty_partner_id, self.customer)

    def test_receiving_the_defective_machine_keeps_its_warranty_fields(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        receipt, _delivery = self._pickings(repair)
        names = ('warranty_partner_id', 'warranty_sale_order_id', 'warranty_start_date',
                 'warranty_months', 'exchange_days', 'warranty_end_date', 'exchange_end_date')
        before = {name: old[name] for name in names}
        with freeze_time(LATER):
            self._validate(receipt)
        self.assertEqual({name: old[name] for name in names}, before)
        self.assertEqual(old.warranty_start_date, DELIVERED)

    def test_ordinary_delivery_still_stamps_today(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        other = self._lot()
        with freeze_time('2026-04-20 05:00:00'):
            self._deliver(self.printer, other)
        self.assertEqual(other.warranty_start_date, date(2026, 4, 20))
        self.assertEqual(other.warranty_months, 12)
        self.assertEqual(new.warranty_state, 'not_sold')

    # --- đổi máy: phiếu sửa đã đổi ---

    def test_exchanged_repair_goes_on_and_finishes(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        self._finish(repair)
        self.assertEqual(repair.exchange_lot_id, new)

    def test_exchange_in_the_middle_of_the_repair(self):
        repair, _old, new = self._case()
        repair.action_validate()
        repair.action_repair_start()
        self._exchange(repair, new)
        self.assertEqual(repair.state, 'under_repair')
        repair.fault_type_id = self.env.ref('print3d_warranty.fault_other')
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def test_exchanged_repair_cannot_be_cancelled_while_a_picking_is_alive(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        self._assert_user_error(repair.with_user(self.manager).action_repair_cancel)
        receipt.action_cancel()
        self._assert_user_error(repair.with_user(self.manager).action_repair_cancel)
        self.assertNotEqual(repair.state, 'cancel')
        delivery.action_cancel()
        repair.with_user(self.manager).action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')

    def test_exchange_stays_when_one_picking_is_done_and_the_other_cancelled(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        self._validate(receipt)
        delivery.action_cancel()
        self.assertEqual(repair.exchange_lot_id, new)
        self.assertEqual(old.exchanged_to_lot_id, new)
        self.assertFalse(repair.can_exchange)
        self._assert_user_error(repair.with_user(self.manager).action_repair_cancel)
        self._assert_user_error(repair.with_user(self.manager).action_exchange)
        other = self._sold_lot()
        for user in (self.staff, self.manager):
            with self.subTest(user=user.login):
                self._assert_user_error(repair.with_user(user).write, {'lot_id': other.id})
        self.assertEqual(repair.lot_id, old)

    def test_serial_of_exchanged_repair_cannot_change(self):
        repair, _old, new = self._case()
        self._exchange(repair, new)
        other = self._sold_lot()
        for user in (self.staff, self.manager):
            with self.subTest(user=user.login):
                self._assert_user_error(repair.with_user(user).write, {'lot_id': other.id})

    def test_cancelling_both_pickings_undoes_the_exchange(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        receipt.action_cancel()
        self.assertEqual(repair.exchange_lot_id, new)
        self.assertEqual(old.exchanged_to_lot_id, new)
        self.assertFalse(repair.can_exchange)
        delivery.action_cancel()
        self.assertFalse(repair.exchange_lot_id)
        self.assertFalse(old.exchanged_to_lot_id)
        self.assertFalse(new.exchanged_from_lot_id)
        self.assertTrue(repair.can_exchange)
        repair.write({'lot_id': self._sold_lot().id})

    def test_manager_can_exchange_again_after_both_pickings_are_cancelled(self):
        repair, old, new = self._case()
        self._exchange(repair, new)
        for picking in repair.exchange_picking_ids:
            picking.action_cancel()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        self.assertEqual(receipt.move_line_ids.lot_id, old)
        self.assertEqual(delivery.move_line_ids.lot_id, new)
        self.assertEqual(repair.exchange_lot_id, new)
        self.assertEqual(old.exchanged_to_lot_id, new)
        self.assertEqual(new.exchanged_from_lot_id, old)
        self.assertFalse(repair.can_exchange)

    def test_receipt_comes_back_to_the_location_of_the_repair(self):
        old = self._sold_lot()
        repair = self._repair(old, location_id=self.shelf.id)
        self.assertEqual(repair.location_id, self.shelf)
        self._exchange(repair, self._lot())
        receipt, _delivery = self._pickings(repair)
        self.assertEqual(receipt.location_dest_id, self.shelf)
        self.assertEqual(receipt.move_line_ids.location_dest_id, self.shelf)

    def test_pickings_use_the_customer_of_the_repair(self):
        old = self._sold_lot()
        repair = self._repair(old, partner_id=self.other_customer.id)
        new = self._lot()
        self._exchange(repair, new)
        receipt, delivery = self._pickings(repair)
        self.assertEqual(receipt.partner_id, self.other_customer)
        self.assertEqual(delivery.partner_id, self.other_customer)
        with freeze_time(LATER):
            self._validate(receipt)
            self._validate(delivery)
        self.assertEqual(new.warranty_partner_id, old.warranty_partner_id)
        self.assertEqual(new.warranty_partner_id, self.customer)

    def _company_user(self, login, companies):
        return new_test_user(
            self.env, login, 'print3d_warranty.group_warranty_manager',
            company_id=companies[0].id, company_ids=[Command.set(companies.ids)],
        )

    def test_confirm_respects_record_rules_of_the_user(self):
        repair, _old, new = self._case()
        action = repair.with_user(self.manager).action_exchange()
        outsider = self._company_user('exchange_outsider_direct', self.other_company)
        with self.assertRaises(AccessError):
            self.env[action['res_model']].with_user(outsider).with_context(**action['context']).create({
                'lot_id': new.id,
            }).action_confirm()
        self.assertFalse(repair.exchange_picking_ids)
        self.assertFalse(repair.exchange_lot_id)

    def test_exchange_uses_the_company_of_the_repair_not_the_selected_one(self):
        repair, _old, new = self._case()
        elsewhere = self._lot(location=self.other_warehouse.lot_stock_id, company=self.other_company)
        both = self.company | self.other_company
        user = self._company_user('exchange_both_companies', both)
        selected_other = {'allowed_company_ids': [self.other_company.id, self.company.id]}
        action = repair.with_user(user).with_context(**selected_other).action_exchange()
        wizard = self.env[action['res_model']].with_user(user).with_context(
            **{**action['context'], **selected_other},
        ).create({'lot_id': new.id})
        self.assertEqual(wizard.env.company, self.other_company)
        self.assertIn(new, wizard.available_lot_ids)
        self.assertNotIn(elsewhere, wizard.available_lot_ids)
        wizard.lot_id = elsewhere
        self._assert_user_error(wizard.action_confirm)
        self.assertFalse(repair.exchange_picking_ids)
        wizard.lot_id = new
        wizard.action_confirm()
        receipt, delivery = self._pickings(repair)
        self.assertEqual(receipt.picking_type_id, self.warehouse.in_type_id)
        self.assertEqual(delivery.picking_type_id, self.warehouse.out_type_id)
        self.assertEqual(receipt.company_id, self.company)
        self.assertEqual(delivery.company_id, self.company)

    # --- giao diện ---

    def _form_arch(self, user):
        arch = self.env['repair.order'].with_user(user).get_view(view_type='form')['arch']
        return etree.fromstring(arch)

    def test_exchange_button_is_shown_only_when_eligible_and_only_to_managers(self):
        button = self._form_arch(self.manager).xpath("//button[@name='action_exchange']")
        self.assertEqual(len(button), 1)
        self.assertIn('can_exchange', button[0].get('invisible'))
        self.assertTrue(self._form_arch(self.manager).xpath("//field[@name='can_exchange']"))
        self.assertFalse(self._form_arch(self.staff).xpath("//button[@name='action_exchange']"))
