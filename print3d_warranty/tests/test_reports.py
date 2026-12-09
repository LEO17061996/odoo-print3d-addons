from datetime import date, timedelta
from itertools import count

from freezegun import freeze_time
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tests.common import TransactionCase
from odoo.tools.safe_eval import safe_eval

RECEIVED = date(2026, 3, 5)
NOW = '2026-03-10 05:00:00'
TODAY = date(2026, 3, 10)
SOLD = date(2025, 11, 10)
FAULT_TYPE = 'print3d.warranty.fault.type'
PART_REPORT = 'print3d.warranty.part.report'
DEMO_COMPANY = 'print3d_warranty.company_thu_duc'


@tagged('post_install', '-at_install')
class TestReports(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company.id)], limit=1,
        )
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.repair_type = cls.warehouse.repair_type_id
        cls.serials = count(1)
        serial_values = {'type': 'consu', 'is_storable': True, 'tracking': 'serial'}
        cls.printer = cls.env['product.product'].create({
            **serial_values, 'name': 'Report Printer 12M', 'warranty_months': 12,
        })
        cls.other_printer = cls.env['product.product'].create({
            **serial_values, 'name': 'Report Other Printer', 'warranty_months': 12,
        })
        cls.part_12m = cls.env['product.product'].create({
            'type': 'consu', 'name': 'Report Part 12M', 'warranty_months': 12, 'list_price': 120.0,
        })
        cls.part_0m = cls.env['product.product'].create({
            'type': 'consu', 'name': 'Report Part 0M', 'warranty_months': 0, 'list_price': 10.0,
        })
        cls.part_3m = cls.env['product.product'].create({
            'type': 'consu', 'name': 'Report Part 3M', 'warranty_months': 3, 'list_price': 30.0,
        })
        cls.customer = cls.env['res.partner'].create({'name': 'Report Customer Co', 'is_company': True})
        tz = 'Asia/Ho_Chi_Minh'
        cls.staff = new_test_user(cls.env, 'report_staff', 'print3d_warranty.group_warranty_user', tz=tz)
        cls.manager = new_test_user(
            cls.env, 'report_manager',
            'print3d_warranty.group_warranty_manager,sales_team.group_sale_salesman', tz=tz,
        )
        cls.utc_staff = new_test_user(cls.env, 'report_utc_staff', 'print3d_warranty.group_warranty_user', tz='UTC')

    @property
    def fault(self):
        if not hasattr(self, '_fault'):
            self._fault = self.env[FAULT_TYPE].create({'name': 'Report test fault'})
        return self._fault

    def _lot(self, delivered=None, product=None):
        product = product or self.printer
        lot = self.env['stock.lot'].create({
            'name': f'REPORT-{next(self.serials):04d}',
            'product_id': product.id,
            'company_id': self.company.id,
        })
        self.env['stock.quant']._update_available_quantity(product, self.stock_location, 1.0, lot_id=lot)
        if delivered:
            lot.with_user(self.manager).write({
                'warranty_partner_id': self.customer.id,
                'warranty_start_date': delivered,
                'warranty_months': 12,
            })
        return lot

    def _repair(self, lot=None, user=None, parts=(), **values):
        lot = lot or self._lot()
        vals = {
            'product_id': lot.product_id.id,
            'lot_id': lot.id,
            'picking_type_id': self.repair_type.id,
            'received_date': RECEIVED,
            'move_ids': [Command.create({
                'product_id': product.id,
                'product_uom_qty': qty,
                'repair_line_type': line_type,
                'company_id': self.company.id,
            }) for product, qty, line_type in parts],
            **values,
        }
        return self.env['repair.order'].with_user(user or self.manager).create(vals)

    def _finish(self, repair, user=None):
        repair = repair.with_user(user or self.manager)
        if not repair.fault_type_id:
            repair.fault_type_id = self.fault
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def _under_repair(self, **values):
        repair = self._repair(**values)
        repair.action_validate()
        repair.action_repair_start()
        return repair

    def _today(self, user=None):
        return fields.Date.context_today(self.env['repair.order'].with_user(user or self.manager))

    # --- nhóm lỗi ---

    def test_default_fault_types_are_installed(self):
        data = self.env['ir.model.data'].search([
            ('module', '=', 'print3d_warranty'), ('model', '=', FAULT_TYPE),
        ])
        self.assertEqual(len(data), 8)
        self.assertTrue(all(data.mapped('noupdate')))
        faults = self.env[FAULT_TYPE].browse(data.mapped('res_id'))
        self.assertEqual(len(faults.filtered('active')), 8)
        self.assertEqual(len(set(faults.mapped('name'))), 8)

    def test_staff_can_read_but_not_change_fault_types(self):
        faults = self.env[FAULT_TYPE].with_user(self.staff)
        self.assertTrue(faults.search([]))
        with self.assertRaises(AccessError):
            faults.create({'name': 'Staff fault'})
        with self.assertRaises(AccessError):
            faults.browse(self.fault.id).write({'name': 'Renamed by staff'})
        with self.assertRaises(AccessError):
            faults.browse(self.fault.id).write({'active': False})

    def test_manager_can_add_rename_and_archive_fault_types(self):
        fault = self.env[FAULT_TYPE].with_user(self.manager).create({'name': 'Manager fault'})
        fault.write({'name': 'Manager fault renamed'})
        fault.active = False
        self.assertFalse(fault.active)

    def test_fault_type_is_optional_until_the_repair_is_done(self):
        repair = self._repair()
        self.assertFalse(repair.fault_type_id)
        repair.action_validate()
        repair.action_repair_start()
        self.assertEqual(repair.state, 'under_repair')

    def test_staff_chooses_the_fault_type_while_inspecting(self):
        repair = self._repair(user=self.staff)
        repair.with_user(self.staff).fault_type_id = self.fault
        self.assertEqual(repair.fault_type_id, self.fault)

    def test_form_does_not_require_fault_type_before_finishing(self):
        # thợ ghi linh kiện trước, chọn nhóm lỗi sau; máy chủ chặn ở bước kết thúc
        arch = self.env['repair.order'].with_user(self.manager).get_view(view_type='form')['arch']
        field = etree.fromstring(arch).xpath("//field[@name='fault_type_id']")
        self.assertEqual(len(field), 1)
        required = field[0].get('required') or 'False'
        for state in ('draft', 'confirmed', 'under_repair', 'done', 'cancel'):
            with self.subTest(state=state):
                self.assertFalse(safe_eval(required, {'state': state}))

    def test_staff_can_save_parts_before_choosing_the_fault_type(self):
        repair = self._under_repair(partner_id=self.customer.id)
        form = Form(repair.with_user(self.staff))
        with form.move_ids.new() as line:
            line.product_id = self.part_12m
        repair = form.save()
        self.assertEqual(repair.state, 'under_repair')
        self.assertFalse(repair.fault_type_id)
        self.assertIn(self.part_12m, repair.move_ids.product_id)

    def test_can_finish_with_fault_type_by_every_path(self):
        by_button = self._under_repair(fault_type_id=self.fault.id)
        by_button.action_repair_end()
        by_done = self._under_repair(fault_type_id=self.fault.id)
        by_done.action_repair_done()
        by_write = self._under_repair(fault_type_id=self.fault.id)
        by_write.write({'state': 'done'})
        for repair in (by_button, by_done, by_write):
            self.assertEqual(repair.state, 'done')

    def test_staff_can_save_a_new_repair_from_the_form(self):
        # form gửi cả `exchange_picking_ids` rỗng khi lưu lệnh mới
        lot = self._lot()
        form = Form(self.env['repair.order'].with_user(self.staff))
        form.product_id = self.printer
        form.lot_id = lot
        repair = form.save()
        self.assertTrue(repair.id)
        self.assertEqual(repair.lot_id, lot)
        self.assertEqual(repair.state, 'draft')
        self.assertFalse(repair.exchange_picking_ids)
        self.assertFalse(repair.exchange_lot_id)

    def test_staff_still_cannot_write_exchange_links(self):
        lot = self._lot()
        picking = self.env['stock.picking'].create({'picking_type_id': self.warehouse.int_type_id.id})
        repair = self._repair(lot)
        for values in ({'exchange_lot_id': lot.id}, {'exchange_picking_ids': [Command.set(picking.ids)]}):
            with self.subTest(values=list(values)):
                with self.assertRaises(AccessError):
                    repair.with_user(self.staff).write(values)
                with self.assertRaises(AccessError):
                    self.env['repair.order'].with_user(self.staff).create({
                        'product_id': self.printer.id, 'lot_id': lot.id, **values,
                    })
        self.assertFalse(repair.exchange_picking_ids)
        self.assertFalse(repair.exchange_lot_id)

    def test_server_blocks_finishing_without_fault_type(self):
        for user in (self.staff, self.manager):
            for how in ('button', 'write'):
                with self.subTest(user=user.login, how=how):
                    repair = self._under_repair().with_user(user)
                    with self.assertRaises(UserError) as caught:
                        if how == 'button':
                            repair.action_repair_end()
                        else:
                            repair.write({'state': 'done'})
                    self.assertNotIsInstance(caught.exception, AccessError)
                    self.assertEqual(repair.state, 'under_repair')
                    self.assertFalse(repair.done_date)

    def test_user_can_finish_once_the_fault_type_is_chosen(self):
        for user in (self.staff, self.manager):
            for how in ('button', 'write'):
                with self.subTest(user=user.login, how=how):
                    repair = self._under_repair().with_user(user)
                    repair.fault_type_id = self.fault
                    if how == 'button':
                        repair.action_repair_end()
                    else:
                        repair.write({'state': 'done'})
                    self.assertEqual(repair.state, 'done')

    def test_superuser_can_finish_without_fault_type(self):
        # dữ liệu mẫu chạy với quyền su
        by_button = self._under_repair().sudo()
        by_button.action_repair_end()
        by_write = self._under_repair().sudo()
        by_write.write({'state': 'done'})
        for repair in (by_button, by_write):
            self.assertEqual(repair.state, 'done')
            self.assertFalse(repair.fault_type_id)

    # --- xác nhận sửa chữa: máy của khách và hộp thiếu tồn kho ---

    def _customer_lot(self):
        lot = self._lot(SOLD)
        self.env['stock.quant']._update_available_quantity(self.printer, self.stock_location, -1.0, lot_id=lot)
        return lot

    def test_validate_customer_machine_confirms_without_dialog(self):
        for user in (self.staff, self.manager):
            with self.subTest(user=user.login):
                repair = self._repair(self._customer_lot()).with_user(user)
                result = repair.action_validate()
                self.assertNotIsInstance(result, dict)
                self.assertEqual(repair.state, 'confirmed')

    def test_validate_machine_in_own_stock_is_left_to_core(self):
        lot = self._lot(SOLD)
        repair = self._repair(lot)
        self.assertNotIsInstance(repair.action_validate(), dict)
        self.assertEqual(repair.state, 'confirmed')
        other_shelf = self.env['stock.location'].create({
            'name': 'Report other shelf', 'location_id': self.stock_location.id, 'usage': 'internal',
        })
        elsewhere = self._repair(self._lot(SOLD), product_location_src_id=other_shelf.id)
        result = elsewhere.action_validate()
        self.assertEqual(result['res_model'], 'stock.warn.insufficient.qty.repair')
        self.assertEqual(elsewhere.state, 'draft')

    def test_cancelling_does_not_need_a_fault_type(self):
        repair = self._repair()
        repair.action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')

    def test_fault_type_is_locked_on_done_or_cancelled_repair(self):
        other = self.env[FAULT_TYPE].create({'name': 'Other report fault'})
        done = self._repair(fault_type_id=self.fault.id)
        self._finish(done)
        cancelled = self._repair(fault_type_id=self.fault.id)
        cancelled.action_repair_cancel()
        for repair in (done, cancelled):
            for user in (self.staff, self.manager):
                with self.subTest(state=repair.state, user=user.login):
                    with self.assertRaises(UserError):
                        repair.with_user(user).write({'fault_type_id': other.id})
                    with self.assertRaises(UserError):
                        repair.with_user(user).write({'fault_type_id': False})
                    self.assertEqual(repair.fault_type_id, self.fault)

    def test_fault_type_is_tracked(self):
        self.assertTrue(self.env['repair.order']._fields['fault_type_id'].tracking)

    # --- ngày trả máy và số ngày xử lý ---

    @freeze_time(NOW)
    def test_done_date_is_the_day_the_repair_goes_done(self):
        repair = self._repair()
        self.assertFalse(repair.done_date)
        self._finish(repair)
        self.assertEqual(repair.done_date, TODAY)
        self.assertEqual(repair.processing_days, 5)

    @freeze_time(NOW)
    def test_done_date_is_set_whichever_way_the_repair_goes_done(self):
        by_done = self._under_repair(fault_type_id=self.fault.id)
        by_done.action_repair_done()
        by_write = self._under_repair(fault_type_id=self.fault.id)
        by_write.write({'state': 'done'})
        self.assertEqual(by_done.done_date, TODAY)
        self.assertEqual(by_write.done_date, TODAY)

    @freeze_time('2026-03-10 18:30:00')
    def test_done_date_follows_user_timezone(self):
        # 18:30 UTC ngày 10/3 đã là 11/3 ở VN
        vietnam = self._repair()
        self._finish(vietnam, self.manager)
        utc = self._repair(user=self.utc_staff)
        self._finish(utc, self.utc_staff)
        self.assertEqual(vietnam.done_date, date(2026, 3, 11))
        self.assertEqual(utc.done_date, date(2026, 3, 10))

    @freeze_time(NOW)
    def test_processing_days_is_zero_when_received_and_returned_on_the_same_day(self):
        repair = self._repair(received_date=TODAY)
        self._finish(repair)
        self.assertEqual(repair.done_date, TODAY)
        self.assertEqual(repair.processing_days, 0)

    def test_open_and_cancelled_repairs_have_no_done_date_or_processing_days(self):
        draft = self._repair()
        under_repair = self._under_repair()
        cancelled = self._repair()
        cancelled.action_repair_cancel()
        for repair in (draft, under_repair, cancelled):
            with self.subTest(state=repair.state):
                self.assertFalse(repair.done_date)
                self.assertFalse(repair.processing_days)

    @freeze_time(NOW)
    def test_done_date_cannot_be_written_by_hand(self):
        open_repair = self._repair()
        done = self._repair()
        self._finish(done)
        for repair in (open_repair, done):
            for user in (self.staff, self.manager):
                with self.subTest(state=repair.state, user=user.login):
                    with self.assertRaises(UserError):
                        repair.with_user(user).write({'done_date': date(2026, 1, 1)})
        self.assertFalse(open_repair.done_date)
        self.assertEqual(done.done_date, TODAY)

    def test_processing_days_is_stored_and_averaged_in_pivot(self):
        field = self.env['repair.order']._fields['processing_days']
        self.assertTrue(field.store)
        self.assertEqual(field.aggregator, 'avg')
        finished = {}
        for days in (0, 4, 8):
            with freeze_time(RECEIVED + timedelta(days=days)):
                repair = self._repair(lot=self._lot(product=self.printer))
                self._finish(repair)
                finished[days] = repair
        other = self._repair(lot=self._lot(product=self.other_printer))
        with freeze_time(RECEIVED + timedelta(days=10)):
            self._finish(other)
        still_open = self._repair()
        repairs = sum(finished.values(), other) | still_open
        groups = self.env['repair.order'].read_group(
            [('id', 'in', repairs.ids), ('state', '=', 'done')], ['processing_days'], ['product_id'],
        )
        averages = {group['product_id'][0]: group['processing_days'] for group in groups}
        self.assertEqual(averages, {self.printer.id: 4.0, self.other_printer.id: 10.0})

    # --- trễ hẹn ---

    @freeze_time(NOW)
    def test_is_late_only_for_open_repair_promised_before_today(self):
        yesterday = TODAY - timedelta(days=1)
        cases = {
            'promised yesterday': (self._repair(promised_date=yesterday), True),
            'promised today': (self._repair(promised_date=TODAY), False),
            'promised tomorrow': (self._repair(promised_date=TODAY + timedelta(days=1)), False),
            'no promise': (self._repair(), False),
            'under repair': (self._under_repair(promised_date=yesterday), True),
        }
        done = self._repair(promised_date=yesterday)
        self._finish(done)
        cancelled = self._repair(promised_date=yesterday)
        cancelled.action_repair_cancel()
        cases['done'] = (done, False)
        cases['cancelled'] = (cancelled, False)
        for name, (repair, expected) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(repair.is_late, expected)

    @freeze_time(NOW)
    def test_search_is_late(self):
        yesterday = TODAY - timedelta(days=1)
        late = self._repair(promised_date=yesterday) | self._under_repair(promised_date=TODAY - timedelta(days=9))
        on_time = self._repair(promised_date=TODAY) | self._repair(promised_date=TODAY + timedelta(days=3)) | self._repair()
        done = self._repair(promised_date=yesterday)
        self._finish(done)
        cancelled = self._repair(promised_date=yesterday)
        cancelled.action_repair_cancel()
        not_late = on_time | done | cancelled
        base = [('id', 'in', (late | not_late).ids)]
        repairs = self.env['repair.order'].with_user(self.manager)
        self.assertEqual(repairs.search(base + [('is_late', '=', True)]), late)
        self.assertEqual(repairs.search(base + [('is_late', '=', False)]), not_late)

    @freeze_time('2026-03-10 18:30:00')
    def test_is_late_follows_user_timezone(self):
        # 18:30 UTC ngày 10/3 đã là 11/3 ở VN: hẹn 10/3 là trễ với người dùng VN, chưa trễ với người dùng UTC
        repair = self._repair(promised_date=TODAY)
        base = [('id', '=', repair.id), ('is_late', '=', True)]
        self.assertTrue(repair.with_user(self.manager).is_late)
        self.assertEqual(self.env['repair.order'].with_user(self.manager).search(base), repair)
        self.assertFalse(repair.with_user(self.utc_staff).is_late)
        self.assertFalse(self.env['repair.order'].with_user(self.utc_staff).search(base))

    def test_was_late_when_done_after_the_promised_date(self):
        promised = RECEIVED + timedelta(days=2)
        cases = {'a day early': 1, 'on the day': 2, 'a day after': 3, 'a week after': 9}
        results = {}
        for name, days in cases.items():
            with freeze_time(RECEIVED + timedelta(days=days)):
                repair = self._repair(promised_date=promised)
                self._finish(repair)
                results[name] = repair.was_late
        self.assertEqual(results, {
            'a day early': False, 'on the day': False, 'a day after': True, 'a week after': True,
        })

    def test_was_late_is_judged_on_the_done_date_not_on_the_day_it_is_recomputed(self):
        with freeze_time(RECEIVED + timedelta(days=4)):
            late = self._repair(promised_date=RECEIVED + timedelta(days=2))
            early = self._repair(promised_date=RECEIVED + timedelta(days=6))
            self._finish(late)
            self._finish(early)
        self.assertEqual((late.was_late, early.was_late), (True, False))
        with freeze_time(RECEIVED + timedelta(days=40)):
            late.promised_date = RECEIVED + timedelta(days=4)
            early.promised_date = RECEIVED + timedelta(days=5)
        self.assertEqual((late.was_late, early.was_late), (False, False))
        with freeze_time(RECEIVED + timedelta(days=60)):
            late.promised_date = RECEIVED + timedelta(days=3)
        self.assertTrue(late.was_late)

    def test_was_late_is_false_without_promise_or_when_not_done(self):
        with freeze_time(RECEIVED + timedelta(days=30)):
            no_promise = self._repair()
            self._finish(no_promise)
        self.assertFalse(no_promise.was_late)
        self.assertTrue(self.env['repair.order']._fields['was_late'].store)
        late_open = self._repair(promised_date=RECEIVED)
        self.assertFalse(late_open.was_late)
        cancelled = self._repair(promised_date=RECEIVED)
        cancelled.action_repair_cancel()
        self.assertFalse(cancelled.was_late)

    # --- báo cáo linh kiện ---

    def _quote(self, repair, price=None):
        repair.with_user(self.manager).action_create_sale_order()
        if price is not None:
            # giá trên báo giá khác giá bán của sản phẩm
            repair.move_ids.filtered(
                lambda move: move.repair_line_type == 'add' and not move.warranty_covered
            ).sale_line_id.price_unit = price

    @freeze_time(NOW)
    def test_part_report_counts_only_added_parts_of_done_repairs(self):
        covered = self._repair(
            self._lot(SOLD), partner_id=self.customer.id,
            parts=[(self.part_12m, 1, 'add'), (self.part_0m, 2, 'add'),
                   (self.part_3m, 1, 'remove'), (self.part_3m, 1, 'recycle')],
        )
        self.assertEqual(covered.warranty_decision, 'in_warranty')
        paid = self._repair(partner_id=self.customer.id, parts=[(self.part_12m, 1, 'add')])
        self.assertEqual(paid.warranty_decision, 'out_of_warranty')
        cancelled = self._repair(partner_id=self.customer.id, parts=[(self.part_3m, 1, 'add')])
        under_repair = self._under_repair(partner_id=self.customer.id, parts=[(self.part_3m, 1, 'add')])
        draft = self._repair(partner_id=self.customer.id, parts=[(self.part_3m, 1, 'add')])
        repairs = covered | paid | cancelled | under_repair | draft
        self._quote(covered, 12.0)
        self._quote(paid, 100.0)
        self._quote(under_repair)
        self._finish(covered)
        self._finish(paid)
        cancelled.action_repair_cancel()

        report = self.env[PART_REPORT].search([('repair_id', 'in', repairs.ids)])
        rows = {
            (row.repair_id, row.product_id): (row.quantity, row.amount, row.warranty_covered)
            for row in report
        }
        self.assertEqual(rows, {
            (covered, self.part_12m): (1, 0.0, True),
            (covered, self.part_0m): (2, 24.0, False),
            (paid, self.part_12m): (1, 100.0, False),
        })
        self.assertEqual(set(report.mapped('repair_product_id')), {self.printer})

    @freeze_time(NOW)
    def test_part_report_groups_by_part_month_of_return_and_cover(self):
        covered = self._repair(
            self._lot(SOLD), partner_id=self.customer.id,
            parts=[(self.part_12m, 1, 'add'), (self.part_0m, 2, 'add')],
        )
        paid = self._repair(partner_id=self.customer.id, parts=[(self.part_12m, 1, 'add')])
        self._quote(covered, 12.0)
        self._quote(paid, 100.0)
        self._finish(covered)
        with freeze_time('2026-04-02 05:00:00'):
            self._finish(paid)
        domain = [('repair_id', 'in', (covered | paid).ids)]
        report = self.env[PART_REPORT]
        by_part = {
            product: (quantity, amount)
            for product, quantity, amount in report._read_group(
                domain, ['product_id'], ['quantity:sum', 'amount:sum'],
            )
        }
        self.assertEqual(by_part, {self.part_12m: (2, 100.0), self.part_0m: (2, 24.0)})
        by_month = {
            fields.Date.to_date(month): (quantity, amount)
            for month, quantity, amount in report._read_group(
                domain, ['date:month'], ['quantity:sum', 'amount:sum'],
            )
        }
        self.assertEqual(by_month, {date(2026, 3, 1): (3, 24.0), date(2026, 4, 1): (1, 100.0)})
        by_cover = dict(report._read_group(domain, ['warranty_covered'], ['amount:sum']))
        self.assertEqual(by_cover, {True: 0.0, False: 124.0})

    @freeze_time(NOW)
    def test_part_report_skips_cancelled_moves_of_a_done_repair(self):
        repair = self._repair(parts=[(self.part_12m, 1, 'add'), (self.part_0m, 1, 'add')])
        repair.action_validate()
        repair.move_ids.filtered(lambda move: move.product_id == self.part_12m)._action_cancel()
        repair.fault_type_id = self.fault
        repair.action_repair_start()
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')
        report = self.env[PART_REPORT].search([('repair_id', '=', repair.id)])
        self.assertEqual(report.product_id, self.part_0m)

    def test_part_report_follows_company_rules(self):
        other_company = self.env['res.company'].create({'name': 'Report Other Co'})
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', other_company.id)], limit=1)
        manager_b = new_test_user(
            self.env, 'report_manager_b', 'print3d_warranty.group_warranty_manager',
            company_id=other_company.id, company_ids=[Command.set([other_company.id])],
            tz='Asia/Ho_Chi_Minh',
        )
        lot = self.env['stock.lot'].create({
            'name': 'REPORT-B-0001', 'product_id': self.printer.id, 'company_id': other_company.id,
        })
        self.env['stock.quant']._update_available_quantity(self.printer, warehouse.lot_stock_id, 1.0, lot_id=lot)
        repair = self.env['repair.order'].with_user(manager_b).create({
            'product_id': self.printer.id,
            'lot_id': lot.id,
            'picking_type_id': warehouse.repair_type_id.id,
            'fault_type_id': self.fault.id,
            'move_ids': [Command.create({
                'product_id': self.part_0m.id,
                'product_uom_qty': 1,
                'repair_line_type': 'add',
                'company_id': other_company.id,
            })],
        })
        repair.action_validate()
        repair.action_repair_start()
        repair.action_repair_end()
        domain = [('repair_id', '=', repair.id)]
        report = self.env[PART_REPORT]
        self.assertEqual(len(report.with_user(manager_b).search(domain)), 1)
        self.assertFalse(report.with_user(self.manager).search(domain))

    @freeze_time(NOW)
    def test_part_without_quotation_has_zero_amount(self):
        repair = self._repair(parts=[(self.part_12m, 1, 'add')])
        self._finish(repair)
        report = self.env[PART_REPORT].search([('repair_id', '=', repair.id)])
        self.assertEqual(report.product_id, self.part_12m)
        self.assertEqual(report.quantity, 1)
        self.assertEqual(report.amount, 0.0)

    def test_only_managers_read_the_part_report(self):
        report = self.env[PART_REPORT]
        self.assertIsNotNone(report.with_user(self.manager).search([], limit=1))
        with self.assertRaises(AccessError):
            report.with_user(self.staff).search([], limit=1)

    # --- menu và giao diện ---

    def _visible_menus(self, user):
        return self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()

    def test_report_menus_are_visible_to_managers_only(self):
        xmlids = [
            'print3d_warranty.warranty_menu_reports',
            'print3d_warranty.warranty_menu_report_repairs',
            'print3d_warranty.warranty_menu_report_parts',
        ]
        manager_menus, staff_menus = self._visible_menus(self.manager), self._visible_menus(self.staff)
        for xmlid in xmlids:
            with self.subTest(menu=xmlid):
                menu = self.env.ref(xmlid)
                self.assertIn(menu.id, manager_menus)
                self.assertNotIn(menu.id, staff_menus)

    def test_fault_type_menu_is_in_configuration_for_managers_only(self):
        menu = self.env.ref('print3d_warranty.warranty_menu_fault_types')
        self.assertEqual(menu.parent_id, self.env.ref('print3d_warranty.warranty_menu_configuration'))
        self.assertIn(menu.id, self._visible_menus(self.manager))
        self.assertNotIn(menu.id, self._visible_menus(self.staff))

    def test_report_menus_open_pivot_and_graph(self):
        repairs = self.env.ref('print3d_warranty.warranty_menu_report_repairs').action
        parts = self.env.ref('print3d_warranty.warranty_menu_report_parts').action
        self.assertEqual(repairs.res_model, 'repair.order')
        self.assertEqual(parts.res_model, PART_REPORT)
        for action in (repairs, parts):
            with self.subTest(action=action.res_model):
                modes = action.view_mode.split(',')
                self.assertIn('pivot', modes)
                self.assertIn('graph', modes)

    def test_repair_form_shows_fault_type_and_done_figures(self):
        arch = self.env['repair.order'].with_user(self.manager).get_view(view_type='form')['arch']
        for name in ('fault_type_id', 'done_date', 'processing_days'):
            with self.subTest(field=name):
                self.assertIn(f'name="{name}"', arch)

    def test_repair_report_opens_with_the_done_filter(self):
        action = self.env.ref('print3d_warranty.warranty_menu_report_repairs').action
        context = safe_eval(action.context or '{}')
        defaults = [key for key, value in context.items() if key.startswith('search_default_') and value]
        self.assertTrue(defaults)
        search = etree.fromstring(
            self.env['repair.order'].get_view(action.search_view_id.id or None, 'search')['arch'],
        )
        done = self._finish_new_repair()
        open_repair = self._repair()
        for key in defaults:
            filters = search.xpath(f"//filter[@name='{key.removeprefix('search_default_')}']")
            self.assertEqual(len(filters), 1)
            domain = safe_eval(filters[0].get('domain') or '[]')
            found = self.env['repair.order'].search(domain + [('id', 'in', (done | open_repair).ids)])
            self.assertEqual(found, done)

    def _finish_new_repair(self):
        repair = self._repair()
        self._finish(repair)
        return repair

    # --- dữ liệu mẫu ---

    def _installed_with_demo(self):
        # cờ của print3d_warranty bị Odoo tắt khi dữ liệu mẫu lỗi, cờ của base thì không
        return self.env.ref('base.module_base').demo

    def test_demo_repairs_cover_six_months_with_fault_types(self):
        if not self._installed_with_demo():
            self.skipTest('Cài không có dữ liệu mẫu')
        company = self.env.ref(DEMO_COMPANY)
        repairs = self.env['repair.order'].search([('company_id', '=', company.id)])
        self.assertGreaterEqual(len(repairs), 25)
        received = repairs.mapped('received_date')
        self.assertTrue(120 <= (max(received) - min(received)).days <= 200)
        done = repairs.filtered(lambda repair: repair.state == 'done')
        self.assertGreater(len(done), len(repairs) / 2)
        for repair in done:
            with self.subTest(repair=repair.name):
                self.assertTrue(repair.done_date)
                self.assertGreaterEqual(repair.processing_days, 0)
                self.assertTrue(repair.fault_type_id)
        late = self.env['repair.order'].search([('company_id', '=', company.id), ('is_late', '=', True)])
        self.assertGreaterEqual(len(late), 2)

    def test_no_demo_install_has_no_repairs_of_the_demo_company(self):
        if self._installed_with_demo():
            self.skipTest('Cài có dữ liệu mẫu')
        self.assertFalse(self.env.ref(DEMO_COMPANY, raise_if_not_found=False))
        repairs = self.env['repair.order'].search([('company_id.name', '=', 'Cửa hàng máy in 3D Thủ Đức')])
        self.assertFalse(repairs)
        self.assertFalse(self.env['ir.model.data'].search([
            ('module', '=', 'print3d_warranty'), ('model', '=', 'repair.order'),
        ]))
