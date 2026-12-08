from datetime import date
from itertools import count

from freezegun import freeze_time

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tests.common import TransactionCase
from odoo.tools.misc import format_date

RECEIVED = date(2026, 3, 10)
SOLD_4_MONTHS_BEFORE = date(2025, 11, 10)
REPORT = 'print3d_warranty.action_report_repair_intake'


@tagged('post_install', '-at_install')
class TestRepairIntake(TransactionCase):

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
            **serial_values, 'name': 'Intake Printer 12M', 'warranty_months': 12,
        })
        cls.printer_no_warranty = cls.env['product.product'].create({
            **serial_values, 'name': 'Intake Printer 0M', 'warranty_months': 0,
        })
        part_values = {'type': 'consu'}
        cls.part_24m = cls.env['product.product'].create({
            **part_values, 'name': 'Intake Part 24M', 'warranty_months': 24, 'list_price': 240.0,
        })
        cls.part_12m = cls.env['product.product'].create({
            **part_values, 'name': 'Intake Part 12M', 'warranty_months': 12, 'list_price': 120.0,
        })
        cls.part_3m = cls.env['product.product'].create({
            **part_values, 'name': 'Intake Part 3M', 'warranty_months': 3, 'list_price': 30.0,
        })
        cls.part_0m = cls.env['product.product'].create({
            **part_values, 'name': 'Intake Part 0M', 'warranty_months': 0, 'list_price': 10.0,
        })
        cls.customer = cls.env['res.partner'].create({
            'name': 'Intake Customer Co', 'is_company': True, 'phone': '0901 234 567', 'lang': 'en_US',
        })
        cls.other_customer = cls.env['res.partner'].create({'name': 'Intake Other Customer Co', 'is_company': True})
        cls.accessory = cls.env['print3d.warranty.accessory'].create({'name': 'Intake test power cord'})
        cls.accessory_2 = cls.env['print3d.warranty.accessory'].create({'name': 'Intake test spool'})
        cls.reason = cls.env['print3d.warranty.refusal.reason'].create({'name': 'Intake test seal broken'})
        cls.reason_2 = cls.env['print3d.warranty.refusal.reason'].create({'name': 'Intake test water damage'})
        tz = 'Asia/Ho_Chi_Minh'
        cls.staff = new_test_user(cls.env, 'intake_staff', 'print3d_warranty.group_warranty_user', tz=tz)
        cls.manager = new_test_user(cls.env, 'intake_manager', 'print3d_warranty.group_warranty_manager', tz=tz)
        # người lập báo giá phải có quyền bán hàng, nhân viên kho không sửa được dòng báo giá
        cls.sales_manager = new_test_user(
            cls.env, 'intake_sales_manager',
            'print3d_warranty.group_warranty_manager,sales_team.group_sale_salesman', tz=tz,
        )

    def _lot(self, delivered=None, months=12, product=None, partner=None):
        product = product or self.printer
        lot = self.env['stock.lot'].create({
            'name': f'INTAKE-{next(self.serials):04d}',
            'product_id': product.id,
            'company_id': self.company.id,
        })
        self.env['stock.quant']._update_available_quantity(product, self.stock_location, 1.0, lot_id=lot)
        if delivered:
            lot.with_user(self.manager).write({
                'warranty_partner_id': (partner or self.customer).id,
                'warranty_start_date': delivered,
                'warranty_months': months,
            })
        return lot

    def _part_line(self, product, line_type='add'):
        return Command.create({
            'product_id': product.id,
            'product_uom_qty': 1.0,
            'repair_line_type': line_type,
            'company_id': self.company.id,
        })

    def _repair(self, lot=None, user=None, parts=(), **values):
        vals = {
            'product_id': (lot.product_id if lot else self.printer).id,
            'picking_type_id': self.repair_type.id,
            'received_date': RECEIVED,
            'move_ids': [self._part_line(part) for part in parts],
            **values,
        }
        if lot:
            vals['lot_id'] = lot.id
        return self.env['repair.order'].with_user(user or self.staff).create(vals)

    def _covered(self, repair):
        return {move.product_id: move.warranty_covered for move in repair.move_ids}

    def _prices(self, repair):
        return {
            move.product_id: move.sale_line_id.price_unit
            for move in repair.move_ids if move.repair_line_type == 'add'
        }

    def _full_prices(self, *products):
        """Giá đủ của từng linh kiện: báo giá của phiếu không có số sê-ri phải ra đúng giá bán."""
        control = self._repair(user=self.sales_manager, parts=products, partner_id=self.customer.id)
        control.action_create_sale_order()
        prices = self._prices(control)
        self.assertEqual(prices, {product: product.list_price for product in prices})
        return prices

    def _tracked_fields(self, repair):
        self.env.cr.precommit.run()
        return repair.sudo().message_ids.tracking_value_ids.field_id.mapped('name')

    # --- khách và số sê-ri ---

    def test_choosing_sold_serial_fills_empty_customer(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot)
        self.assertEqual(repair.partner_id, self.customer)

        unassigned = self._repair()
        self.assertFalse(unassigned.partner_id)
        unassigned.write({'lot_id': lot.id})
        self.assertEqual(unassigned.partner_id, self.customer)

        form = Form(self.env['repair.order'].with_user(self.staff))
        form.product_id = self.printer
        form.lot_id = lot
        self.assertEqual(form.partner_id, self.customer)

    def test_choosing_sold_serial_keeps_existing_customer(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot, partner_id=self.other_customer.id)
        self.assertEqual(repair.partner_id, self.other_customer)

        later = self._repair(partner_id=self.other_customer.id)
        later.write({'lot_id': lot.id})
        self.assertEqual(later.partner_id, self.other_customer)

    def test_choosing_unsold_serial_leaves_customer_empty(self):
        repair = self._repair(self._lot())
        self.assertFalse(repair.partner_id)

    # --- ngày nhận ---

    def test_received_date_defaults_to_today_in_user_timezone(self):
        auckland = new_test_user(
            self.env, 'intake_auckland', 'print3d_warranty.group_warranty_user', tz='Pacific/Auckland',
        )
        cases = [
            ('2026-03-10 18:30:00', self.staff, date(2026, 3, 11)),
            ('2026-03-10 16:30:00', self.staff, date(2026, 3, 10)),
            ('2026-03-10 12:00:00', self.staff, date(2026, 3, 10)),
            ('2026-03-10 12:00:00', auckland, date(2026, 3, 11)),
        ]
        for moment, user, expected in cases:
            with self.subTest(moment=moment, tz=user.tz), freeze_time(moment):
                repair = self.env['repair.order'].with_user(user).create({
                    'product_id': self.printer.id,
                    'picking_type_id': self.repair_type.id,
                })
                self.assertEqual(repair.received_date, expected)
                defaults = self.env['repair.order'].with_user(user).default_get(['received_date'])
                self.assertEqual(fields.Date.to_date(defaults['received_date']), expected)

    # --- gợi ý và kết luận ---

    def test_intake_channel_defaults_to_store_and_received_date_is_required(self):
        repair = self._repair()
        self.assertEqual(repair.intake_channel, 'store')
        channels = self.env['repair.order']._fields['intake_channel']
        self.assertEqual({key for key, _label in channels.selection}, {'store', 'onsite', 'courier'})
        self.assertTrue(self.env['repair.order']._fields['received_date'].required)

    def test_suggestion_from_warranty_at_received_date_and_seal(self):
        cases = [
            # (tên ca, ngày giao, số tháng, ngày nhận, tem rách, gợi ý, trạng thái tại ngày nhận)
            ('in warranty', date(2026, 1, 10), 12, RECEIVED, False, 'in_warranty', 'active'),
            ('in warranty, seal broken', date(2026, 1, 10), 12, RECEIVED, True, 'refused', 'active'),
            ('last day of warranty', date(2026, 1, 10), 12, date(2027, 1, 10), False, 'in_warranty', 'active'),
            ('last day, seal broken', date(2026, 1, 10), 12, date(2027, 1, 10), True, 'refused', 'active'),
            ('day after warranty', date(2026, 1, 10), 12, date(2027, 1, 11), False, 'out_of_warranty', 'expired'),
            ('expired, seal broken', date(2026, 1, 10), 12, date(2027, 1, 11), True, 'out_of_warranty', 'expired'),
            ('6 month machine, last day', date(2026, 1, 10), 6, date(2026, 7, 10), False, 'in_warranty', 'active'),
            ('6 month machine, day after', date(2026, 1, 10), 6, date(2026, 7, 11), False, 'out_of_warranty', 'expired'),
            ('24 month machine, last day', date(2026, 1, 10), 24, date(2028, 1, 10), False, 'in_warranty', 'active'),
            ('24 month machine, day after', date(2026, 1, 10), 24, date(2028, 1, 11), False, 'out_of_warranty', 'expired'),
            ('zero month machine', date(2026, 1, 10), 0, RECEIVED, False, 'out_of_warranty', 'none'),
            ('zero month, seal broken', date(2026, 1, 10), 0, RECEIVED, True, 'out_of_warranty', 'none'),
            ('not sold', None, 12, RECEIVED, False, 'out_of_warranty', 'not_sold'),
            ('not sold, seal broken', None, 12, RECEIVED, True, 'out_of_warranty', 'not_sold'),
        ]
        for name, delivered, months, received, seal_broken, suggestion, state in cases:
            with self.subTest(name):
                lot = self._lot(delivered, months)
                repair = self._repair(lot, received_date=received, seal_broken=seal_broken)
                self.assertEqual(repair.warranty_suggestion, suggestion)
                self.assertEqual(repair.warranty_decision, suggestion)
                self.assertEqual(repair.received_warranty_state, state)

    def test_repair_without_serial_is_out_of_warranty(self):
        for seal_broken in (False, True):
            with self.subTest(seal_broken=seal_broken):
                repair = self._repair(seal_broken=seal_broken)
                self.assertEqual(repair.warranty_suggestion, 'out_of_warranty')
                self.assertEqual(repair.warranty_decision, 'out_of_warranty')
                self.assertFalse(repair.received_warranty_state)

    def test_warranty_is_judged_at_received_date_not_today(self):
        lot = self._lot(date(2025, 3, 20))
        with freeze_time('2026-03-10 05:00:00'):
            repair = self._repair(lot, parts=[self.part_12m])
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        with freeze_time('2026-04-15 05:00:00'):
            repair.invalidate_recordset()
            lot.invalidate_recordset()
            self.assertEqual(lot.warranty_state, 'expired')
            self.assertEqual(repair.received_date, RECEIVED)
            self.assertEqual(repair.warranty_suggestion, 'in_warranty')
            self.assertEqual(repair.received_warranty_state, 'active')
            self.assertEqual(repair.warranty_decision, 'in_warranty')
            self.assertEqual(self._covered(repair), {self.part_12m: True})
            repair.write({'move_ids': [self._part_line(self.part_24m)]})
            self.assertEqual(self._covered(repair), {self.part_12m: True, self.part_24m: True})
            late_entry = self._repair(lot, parts=[self.part_12m])
            self.assertEqual(late_entry.warranty_decision, 'in_warranty')
            self.assertEqual(self._covered(late_entry), {self.part_12m: True})

    def test_decision_follows_suggestion_when_received_date_or_serial_terms_change(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot, parts=[self.part_12m])
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        repair.write({'received_date': date(2026, 11, 11)})
        self.assertEqual(repair.warranty_suggestion, 'out_of_warranty')
        self.assertEqual(repair.warranty_decision, 'out_of_warranty')
        self.assertEqual(self._covered(repair), {self.part_12m: False})
        repair.write({'received_date': RECEIVED})
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        self.assertEqual(self._covered(repair), {self.part_12m: True})
        lot.with_user(self.manager).write({'warranty_months': 1})
        self.assertEqual(repair.warranty_decision, 'out_of_warranty')
        lot.with_user(self.manager).write({'warranty_months': 12})
        self.assertEqual(repair.warranty_decision, 'in_warranty')

    def test_decision_follows_suggestion_when_seal_gets_ticked(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE))
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        repair.with_user(self.staff).write({'seal_broken': True})
        self.assertEqual(repair.warranty_suggestion, 'refused')
        self.assertEqual(repair.warranty_decision, 'refused')
        self.assertFalse(repair.refusal_reason_id)
        repair.with_user(self.staff).write({'refusal_reason_id': self.reason.id})
        self.assertEqual(repair.refusal_reason_id, self.reason)
        repair.with_user(self.staff).write({'seal_broken': False})
        self.assertEqual(repair.warranty_suggestion, 'in_warranty')
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        self.assertFalse(repair.refusal_reason_id)

    def test_staff_saves_ticked_seal_together_with_the_decision_it_causes(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        form = Form(self._repair(lot).with_user(self.staff))
        form.seal_broken = True
        repair = form.save()
        self.assertEqual(repair.warranty_decision, 'refused')
        written = self._repair(lot)
        written.with_user(self.staff).write({'seal_broken': True, 'warranty_decision': 'refused'})
        self.assertEqual(written.warranty_decision, 'refused')
        created = self._repair(lot, seal_broken=True, warranty_decision='refused')
        self.assertEqual(created.warranty_decision, 'refused')

    def test_decision_stays_when_manager_overrode_it(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        repair.write({'warranty_decision': 'out_of_warranty'})
        repair.with_user(self.staff).write({'condition_note': 'Scratched lid', 'error_code': 'E-01'})
        self.assertEqual(repair.warranty_decision, 'out_of_warranty')
        repair.with_user(self.staff).write({'seal_broken': True})
        self.assertEqual(repair.warranty_suggestion, 'refused')
        self.assertEqual(repair.warranty_decision, 'out_of_warranty')

    def test_staff_cannot_set_decision_different_from_suggestion(self):
        in_warranty = self._lot(SOLD_4_MONTHS_BEFORE)
        for decision in ('out_of_warranty', 'refused'):
            with self.subTest(create=decision), self.assertRaises(UserError):
                self._repair(
                    in_warranty, warranty_decision=decision,
                    refusal_reason_id=self.reason.id if decision == 'refused' else False,
                )
        repair = self._repair(in_warranty)
        for decision in ('out_of_warranty', 'refused'):
            with self.subTest(write=decision), self.assertRaises(UserError):
                repair.with_user(self.staff).write({
                    'warranty_decision': decision,
                    'refusal_reason_id': self.reason.id if decision == 'refused' else False,
                })
        self.assertEqual(repair.warranty_decision, 'in_warranty')

        # đổi cùng lúc thứ làm gợi ý đổi và kết luận: vẫn phải so kết luận cuối với gợi ý cuối
        expired = self._lot(date(2025, 1, 10))
        with self.subTest(write='seal ticked and decision kept'), self.assertRaises(UserError):
            repair.with_user(self.staff).write({'seal_broken': True, 'warranty_decision': 'in_warranty'})
        with self.subTest(write='expired serial and decision kept'), self.assertRaises(UserError):
            repair.with_user(self.staff).write({'lot_id': expired.id, 'warranty_decision': 'in_warranty'})
        with self.subTest(create='seal ticked and decision kept'), self.assertRaises(UserError):
            self._repair(in_warranty, seal_broken=True, warranty_decision='in_warranty')
        self.assertFalse(repair.seal_broken)
        self.assertEqual(repair.warranty_decision, 'in_warranty')

        with self.subTest(create='in_warranty on repair without serial'), self.assertRaises(UserError):
            self._repair(warranty_decision='in_warranty')
        no_serial = self._repair()
        with self.subTest(write='in_warranty on repair without serial'), self.assertRaises(UserError):
            no_serial.with_user(self.staff).write({'warranty_decision': 'in_warranty'})
        self.assertEqual(no_serial.warranty_decision, 'out_of_warranty')

    def test_staff_can_set_decision_equal_to_suggestion(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), warranty_decision='in_warranty')
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        repair.with_user(self.staff).write({'warranty_decision': 'in_warranty'})
        self.assertEqual(repair.warranty_decision, 'in_warranty')

    def test_manager_can_set_decision_different_from_suggestion(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        created = self._repair(lot, user=self.manager, warranty_decision='out_of_warranty')
        self.assertEqual(created.warranty_suggestion, 'in_warranty')
        self.assertEqual(created.warranty_decision, 'out_of_warranty')

        written = self._repair(lot, user=self.manager)
        written.write({'warranty_decision': 'refused', 'refusal_reason_id': self.reason.id})
        self.assertEqual(written.warranty_decision, 'refused')
        written.write({'warranty_decision': 'out_of_warranty'})
        self.assertEqual(written.warranty_decision, 'out_of_warranty')

        no_serial = self._repair(user=self.manager)
        no_serial.write({'warranty_decision': 'in_warranty'})
        self.assertEqual(no_serial.warranty_decision, 'in_warranty')

    def test_decision_change_is_tracked_in_chatter(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        # tạo xong là đóng đợt theo dõi đầu tiên, nên chạy precommit trước khi sửa
        self.env.cr.precommit.run()
        repair.write({'warranty_decision': 'out_of_warranty'})
        self.assertIn('warranty_decision', self._tracked_fields(repair))

        by_seal = self._repair(self._lot(SOLD_4_MONTHS_BEFORE))
        self.env.cr.precommit.run()
        by_seal.write({'seal_broken': True, 'refusal_reason_id': self.reason.id})
        self.assertIn('warranty_decision', self._tracked_fields(by_seal))

    # --- lý do từ chối ---

    def test_refusal_reason_is_optional_on_draft_repair(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        ticked = self._repair(lot, seal_broken=True)
        self.assertEqual(ticked.warranty_decision, 'refused')
        self.assertFalse(ticked.refusal_reason_id)
        forced = self._repair(lot, user=self.manager)
        forced.write({'warranty_decision': 'refused'})
        self.assertEqual(forced.warranty_decision, 'refused')
        forced.write({'refusal_reason_id': self.reason.id})
        forced.write({'refusal_reason_id': False})
        self.assertFalse(forced.refusal_reason_id)

    def test_refusal_needs_a_reason_to_leave_draft(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        for step in ('action_validate', 'action_repair_start'):
            with self.subTest(step=step):
                repair = self._repair(lot, user=self.manager, seal_broken=True)
                with self.assertRaises(UserError):
                    getattr(repair, step)()
                self.assertEqual(repair.state, 'draft')
                repair.write({'refusal_reason_id': self.reason.id})
                getattr(repair, step)()
                self.assertNotEqual(repair.state, 'draft')

    def test_refusal_needs_a_reason_once_repair_is_not_draft(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        repair.action_validate()
        self.assertEqual(repair.state, 'confirmed')
        with self.assertRaises(UserError):
            repair.write({'warranty_decision': 'refused'})
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        repair.action_repair_start()
        with self.assertRaises(UserError):
            repair.write({'seal_broken': True})
        repair.write({'warranty_decision': 'refused', 'refusal_reason_id': self.reason.id})
        self.assertEqual(repair.refusal_reason_id, self.reason)
        with self.assertRaises(UserError):
            repair.write({'refusal_reason_id': False})
        self.assertEqual(repair.refusal_reason_id, self.reason)
        repair.write({'refusal_reason_id': self.reason_2.id})
        self.assertEqual(repair.refusal_reason_id, self.reason_2)
        repair.fault_type_id = self.env.ref('print3d_warranty.fault_other')
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def test_refused_draft_repair_can_be_cancelled_without_reason(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), seal_broken=True)
        self.assertEqual(repair.warranty_decision, 'refused')
        repair.with_user(self.manager).action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')

    def test_reason_is_emptied_when_decision_is_not_refusal(self):
        created = self._repair(refusal_reason_id=self.reason.id)
        self.assertEqual(created.warranty_decision, 'out_of_warranty')
        self.assertFalse(created.refusal_reason_id)

        written = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        written.write({'refusal_reason_id': self.reason.id})
        self.assertEqual(written.warranty_decision, 'in_warranty')
        self.assertFalse(written.refusal_reason_id)

        written.write({'warranty_decision': 'refused', 'refusal_reason_id': self.reason.id})
        written.write({'warranty_decision': 'out_of_warranty'})
        self.assertFalse(written.refusal_reason_id)

    # --- phiếu đã xong hoặc huỷ ---

    def _finish(self, repair):
        repair.action_validate()
        repair.action_repair_start()
        repair.fault_type_id = self.env.ref('print3d_warranty.fault_other')
        repair.action_repair_end()
        self.assertEqual(repair.state, 'done')

    def test_decision_and_reason_are_locked_on_done_repair(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        in_warranty = self._repair(lot, user=self.manager)
        self._finish(in_warranty)
        for decision, reason in [('out_of_warranty', False), ('refused', self.reason.id)]:
            with self.subTest(decision=decision), self.assertRaises(UserError):
                in_warranty.write({'warranty_decision': decision, 'refusal_reason_id': reason})
        with self.assertRaises(UserError):
            in_warranty.write({'refusal_reason_id': self.reason.id})
        self.assertEqual(in_warranty.warranty_decision, 'in_warranty')
        self.assertFalse(in_warranty.refusal_reason_id)

        refused = self._repair(
            self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager,
            seal_broken=True, refusal_reason_id=self.reason.id,
        )
        self._finish(refused)
        with self.assertRaises(UserError):
            refused.write({'refusal_reason_id': self.reason_2.id})
        with self.assertRaises(UserError):
            refused.write({'warranty_decision': 'out_of_warranty'})
        self.assertEqual(refused.warranty_decision, 'refused')
        self.assertEqual(refused.refusal_reason_id, self.reason)

    def test_decision_does_not_move_on_finished_or_cancelled_repair(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        expired = self._lot(date(2025, 1, 10))
        changes = [{'seal_broken': True}, {'lot_id': expired.id}, {'received_date': date(2030, 1, 1)}]
        fields_to_keep = ('lot_id', 'received_date', 'seal_broken')
        for change in changes:
            for ending in ('done', 'cancelled'):
                with self.subTest(change=change, ending=ending):
                    repair = self._repair(lot, user=self.manager, parts=[self.part_12m])
                    if ending == 'done':
                        self._finish(repair)
                    else:
                        repair.action_repair_cancel()
                    kept = {name: repair[name] for name in fields_to_keep}
                    try:
                        with self.env.cr.savepoint():
                            repair.write(change)
                    except UserError:
                        pass
                    repair.invalidate_recordset()
                    self.assertEqual(repair.warranty_decision, 'in_warranty')
                    for name, value in kept.items():
                        self.assertEqual(repair[name], value, name)
                    self.assertEqual(self._covered(repair), {self.part_12m: True})

    def test_decision_and_reason_are_locked_on_cancelled_repair(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        repair.action_repair_cancel()
        self.assertEqual(repair.state, 'cancel')
        with self.assertRaises(UserError):
            repair.write({'warranty_decision': 'out_of_warranty'})
        with self.assertRaises(UserError):
            repair.write({'warranty_decision': 'refused', 'refusal_reason_id': self.reason.id})
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        self.assertFalse(repair.refusal_reason_id)

    # --- tính tiền từng linh kiện ---

    def test_each_part_is_covered_by_its_own_warranty_months(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot, parts=[self.part_24m, self.part_12m, self.part_3m, self.part_0m])
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        self.assertEqual(self._covered(repair), {
            self.part_24m: True,
            self.part_12m: True,
            self.part_3m: False,
            self.part_0m: False,
        })

    def test_part_warranty_ends_on_last_day_inclusive(self):
        # máy giao 10/11/2025, linh kiện 3 tháng hết hạn ngày 10/2/2026
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        for received, expected in [
            (date(2026, 2, 9), True),
            (date(2026, 2, 10), True),
            (date(2026, 2, 11), False),
        ]:
            with self.subTest(received=received):
                repair = self._repair(lot, received_date=received, parts=[self.part_3m])
                self.assertEqual(repair.warranty_decision, 'in_warranty')
                self.assertEqual(self._covered(repair), {self.part_3m: expected})

    def test_part_warranty_end_at_end_of_month(self):
        # giao 30/11/2025 cộng 3 tháng ra 28/2/2026
        lot = self._lot(date(2025, 11, 30))
        for received, expected in [(date(2026, 2, 28), True), (date(2026, 3, 1), False)]:
            with self.subTest(received=received):
                repair = self._repair(lot, received_date=received, parts=[self.part_3m])
                self.assertEqual(self._covered(repair), {self.part_3m: expected})

    def test_part_coverage_follows_changes_on_the_repair(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot, received_date=date(2026, 2, 10), parts=[self.part_3m])
        self.assertEqual(self._covered(repair), {self.part_3m: True})
        repair.write({'received_date': date(2026, 2, 11)})
        self.assertEqual(self._covered(repair), {self.part_3m: False})
        repair.write({'received_date': date(2026, 2, 10)})
        self.assertEqual(self._covered(repair), {self.part_3m: True})

        move = repair.move_ids
        move.repair_line_type = 'remove'
        self.assertFalse(move.warranty_covered)
        move.repair_line_type = 'add'
        self.assertTrue(move.warranty_covered)

        no_serial = self._repair(received_date=date(2026, 2, 10), parts=[self.part_3m])
        self.assertEqual(self._covered(no_serial), {self.part_3m: False})
        no_serial.write({'lot_id': lot.id})
        self.assertEqual(no_serial.warranty_decision, 'in_warranty')
        self.assertEqual(self._covered(no_serial), {self.part_3m: True})

        # quản lý sửa ngày giao của máy sau khi phiếu đã có thì linh kiện tính lại
        lot.with_user(self.manager).write({'warranty_start_date': date(2025, 10, 1)})
        self.assertEqual(self._covered(repair), {self.part_3m: False})
        self.assertEqual(self._covered(no_serial), {self.part_3m: False})

    def test_removed_and_recycled_lines_are_never_covered(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), parts=[self.part_12m])
        repair.write({'move_ids': [
            self._part_line(self.part_24m, 'remove'),
            self._part_line(self.part_12m, 'recycle'),
        ]})
        covered = {move.repair_line_type: move.warranty_covered for move in repair.move_ids}
        self.assertEqual(covered, {'add': True, 'remove': False, 'recycle': False})

    def test_removed_and_recycled_lines_are_not_covered_under_goodwill_either(self):
        repair = self._repair(self._lot(date(2025, 3, 1)), user=self.manager, warranty_decision='in_warranty')
        repair.write({'move_ids': [
            self._part_line(self.part_12m),
            self._part_line(self.part_24m, 'remove'),
            self._part_line(self.part_12m, 'recycle'),
        ]})
        covered = {move.repair_line_type: move.warranty_covered for move in repair.move_ids}
        self.assertEqual(covered, {'add': True, 'remove': False, 'recycle': False})

    def test_unsold_serial_with_parts_covers_nothing_unless_manager_says_so(self):
        parts = [self.part_12m, self.part_0m]
        repair = self._repair(self._lot(), parts=parts)
        self.assertEqual(repair.warranty_decision, 'out_of_warranty')
        self.assertEqual(self._covered(repair), {self.part_12m: False, self.part_0m: False})
        goodwill = self._repair(self._lot(), user=self.manager, parts=parts, warranty_decision='in_warranty')
        self.assertEqual(self._covered(goodwill), {self.part_12m: True, self.part_0m: False})

    def test_nothing_is_covered_when_decision_is_not_warranty(self):
        parts = [self.part_24m, self.part_12m]
        expired = self._lot(date(2025, 1, 10))
        in_warranty = self._lot(SOLD_4_MONTHS_BEFORE)
        cases = {
            'out of warranty by suggestion': self._repair(expired, parts=parts),
            'refused by suggestion': self._repair(
                in_warranty, parts=parts, seal_broken=True, refusal_reason_id=self.reason.id,
            ),
            'out of warranty by manager': self._repair(
                in_warranty, user=self.manager, parts=parts, warranty_decision='out_of_warranty',
            ),
            'refused by manager': self._repair(
                in_warranty, user=self.manager, parts=parts,
                warranty_decision='refused', refusal_reason_id=self.reason.id,
            ),
        }
        for name, repair in cases.items():
            with self.subTest(name):
                self.assertNotEqual(repair.warranty_decision, 'in_warranty')
                self.assertEqual(self._covered(repair), {self.part_24m: False, self.part_12m: False})

    def test_nothing_is_covered_without_serial_even_if_manager_says_warranty(self):
        repair = self._repair(user=self.manager, parts=[self.part_24m], warranty_decision='in_warranty')
        self.assertEqual(repair.warranty_decision, 'in_warranty')
        self.assertEqual(self._covered(repair), {self.part_24m: False})

    def test_goodwill_warranty_covers_every_part_with_warranty_months(self):
        # quản lý chốt bảo hành dù gợi ý không phải bảo hành: bỏ qua hạn từng bộ phận
        parts = [self.part_24m, self.part_12m, self.part_3m, self.part_0m]
        everything_but_zero_month = {
            self.part_24m: True, self.part_12m: True, self.part_3m: True, self.part_0m: False,
        }
        expired = self._repair(
            self._lot(date(2025, 3, 1)), user=self.manager, parts=parts, warranty_decision='in_warranty',
        )
        self.assertEqual(expired.warranty_suggestion, 'out_of_warranty')
        self.assertEqual(self._covered(expired), everything_but_zero_month)

        seal_broken = self._repair(
            self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager, parts=parts,
            seal_broken=True, warranty_decision='in_warranty',
        )
        self.assertEqual(seal_broken.warranty_suggestion, 'refused')
        self.assertEqual(self._covered(seal_broken), everything_but_zero_month)

        written = self._repair(self._lot(date(2025, 3, 1)), user=self.manager, parts=parts)
        self.assertEqual(self._covered(written), dict.fromkeys(parts, False))
        written.write({'warranty_decision': 'in_warranty'})
        self.assertEqual(self._covered(written), everything_but_zero_month)
        written.write({'warranty_decision': 'out_of_warranty'})
        self.assertEqual(self._covered(written), dict.fromkeys(parts, False))

    # --- báo giá ---

    def test_quotation_prices_covered_parts_at_zero(self):
        full = self._full_prices(self.part_12m, self.part_3m, self.part_0m)
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(
            lot, user=self.sales_manager, parts=[self.part_12m, self.part_3m, self.part_0m],
        )
        repair.action_create_sale_order()
        self.assertEqual(self._prices(repair), {
            self.part_12m: 0.0,
            self.part_3m: full[self.part_3m],
            self.part_0m: full[self.part_0m],
        })
        self.assertFalse(repair.under_warranty)

    def test_quotation_charges_everything_when_not_in_warranty(self):
        full = self._full_prices(self.part_24m, self.part_12m)
        repair = self._repair(
            self._lot(date(2025, 1, 10)), user=self.sales_manager, parts=[self.part_24m, self.part_12m],
        )
        repair.action_create_sale_order()
        self.assertEqual(self._prices(repair), full)
        self.assertFalse(repair.under_warranty)

    def test_quotation_follows_decision_and_new_parts(self):
        full = self._full_prices(self.part_24m, self.part_12m, self.part_3m, self.part_0m)
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        repair = self._repair(lot, user=self.sales_manager, parts=[self.part_12m, self.part_3m])
        repair.action_create_sale_order()
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0, self.part_3m: full[self.part_3m]})

        repair.write({'warranty_decision': 'out_of_warranty'})
        self.assertEqual(self._prices(repair), {
            self.part_12m: full[self.part_12m], self.part_3m: full[self.part_3m],
        })

        repair.write({'warranty_decision': 'in_warranty'})
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0, self.part_3m: full[self.part_3m]})

        repair.write({'move_ids': [self._part_line(self.part_24m), self._part_line(self.part_0m)]})
        self.assertEqual(self._prices(repair), {
            self.part_12m: 0.0,
            self.part_3m: full[self.part_3m],
            self.part_24m: 0.0,
            self.part_0m: full[self.part_0m],
        })

        repair.write({'warranty_decision': 'refused', 'refusal_reason_id': self.reason.id})
        self.assertEqual(self._prices(repair), {
            self.part_12m: full[self.part_12m],
            self.part_3m: full[self.part_3m],
            self.part_24m: full[self.part_24m],
            self.part_0m: full[self.part_0m],
        })
        self.assertFalse(repair.under_warranty)

    def test_quotation_follows_seal_and_serial_changes(self):
        full = self._full_prices(self.part_12m)
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        expired = self._lot(date(2025, 1, 10))
        repair = self._repair(lot, user=self.sales_manager, parts=[self.part_12m])
        repair.action_create_sale_order()
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0})
        for change, expected in [
            ({'seal_broken': True, 'refusal_reason_id': self.reason.id}, full[self.part_12m]),
            ({'seal_broken': False}, 0.0),
            ({'lot_id': expired.id}, full[self.part_12m]),
            ({'lot_id': lot.id}, 0.0),
            ({'received_date': date(2026, 11, 11)}, full[self.part_12m]),
            ({'received_date': RECEIVED}, 0.0),
        ]:
            with self.subTest(change=change):
                repair.write(change)
                self.assertEqual(self._prices(repair), {self.part_12m: expected})

    def test_staff_ticking_seal_after_quotation_reprices_it(self):
        full = self._full_prices(self.part_12m)
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.sales_manager, parts=[self.part_12m])
        repair.action_create_sale_order()
        repair.with_user(self.staff).write({'seal_broken': True})
        self.assertEqual(self._prices(repair), {self.part_12m: full[self.part_12m]})

    def test_quotation_price_is_kept_when_quantity_changes(self):
        full = self._full_prices(self.part_12m, self.part_3m)
        repair = self._repair(
            self._lot(SOLD_4_MONTHS_BEFORE), user=self.sales_manager, parts=[self.part_12m, self.part_3m],
        )
        repair.action_create_sale_order()
        repair.move_ids.product_uom_qty = 3
        self.assertEqual(repair.sale_order_id.order_line.mapped('product_uom_qty'), [3.0, 3.0])
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0, self.part_3m: full[self.part_3m]})
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0, self.part_3m: full[self.part_3m]})
        # giá 0 do đổi kết luận đặt lại cũng phải giữ khi sửa số lượng
        repair.write({'warranty_decision': 'out_of_warranty'})
        repair.write({'warranty_decision': 'in_warranty'})
        repair.move_ids.product_uom_qty = 5
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(self._prices(repair), {self.part_12m: 0.0, self.part_3m: full[self.part_3m]})

    def test_goodwill_quotation_prices_parts_with_warranty_months_at_zero(self):
        full = self._full_prices(self.part_3m, self.part_0m)
        repair = self._repair(
            self._lot(date(2025, 3, 1)), user=self.sales_manager, parts=[self.part_3m, self.part_0m],
            warranty_decision='in_warranty',
        )
        repair.action_create_sale_order()
        self.assertEqual(self._prices(repair), {self.part_3m: 0.0, self.part_0m: full[self.part_0m]})
        self.assertFalse(repair.under_warranty)

    def test_part_added_after_quotation_is_priced_by_decision(self):
        full = self._full_prices(self.part_12m)
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        in_warranty = self._repair(lot, user=self.sales_manager)
        in_warranty.action_create_sale_order()
        in_warranty.write({'move_ids': [self._part_line(self.part_12m)]})
        self.assertEqual(self._prices(in_warranty), {self.part_12m: 0.0})

        charged = self._repair(self._lot(date(2025, 1, 10)), user=self.sales_manager)
        charged.action_create_sale_order()
        charged.write({'move_ids': [self._part_line(self.part_12m)]})
        self.assertEqual(self._prices(charged), {self.part_12m: full[self.part_12m]})

    # --- phiếu tiếp nhận in ra ---

    def _render_intake(self, repair):
        html, report_type = self.env['ir.actions.report']._render_qweb_html(REPORT, repair.ids)
        self.assertEqual(report_type, 'html')
        return html.decode()

    def _date_texts(self, day):
        # theo ngôn ngữ của khách (en_US), dạng ngắn hoặc dạng vừa đều hợp lệ
        return [
            format_date(self.env, day, lang_code='en_US'),
            format_date(self.env, day, lang_code='en_US', date_format='medium'),
        ]

    def _selection_label(self, repair, field, value):
        return dict(repair._fields[field]._description_selection(self.env))[value]

    def test_intake_report_shows_intake_data(self):
        lot = self._lot(SOLD_4_MONTHS_BEFORE)
        promised = date(2026, 3, 27)
        repair = self._repair(
            lot, error_code='E-4471', promised_date=promised, intake_channel='onsite',
            condition_note='Cracked left side panel',
            accessory_ids=[Command.set([self.accessory.id, self.accessory_2.id])],
        )
        html = self._render_intake(repair)
        for text in (
            repair.name, lot.name, self.accessory.name, self.accessory_2.name, 'E-4471',
            'Cracked left side panel', self.customer.name, self.customer.phone,
            self.company.name,
            self._selection_label(repair, 'intake_channel', 'onsite'),
            self._selection_label(repair, 'received_warranty_state', 'active'),
        ):
            with self.subTest(text=text):
                self.assertIn(text, html)
        for day in (RECEIVED, promised, lot.warranty_end_date):
            with self.subTest(day=day):
                self.assertTrue(any(text in html for text in self._date_texts(day)))

    def test_intake_report_shows_seal_state(self):
        repair = self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager)
        intact = self._render_intake(repair)
        repair.write({'seal_broken': True})
        self.assertNotEqual(self._render_intake(repair), intact)

    def test_intake_report_does_not_show_suggestion_or_decision(self):
        cases = {
            'in warranty': self._repair(self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager),
            'seal broken': self._repair(
                self._lot(SOLD_4_MONTHS_BEFORE), user=self.manager,
                seal_broken=True, refusal_reason_id=self.reason.id,
            ),
            'expired': self._repair(self._lot(date(2025, 1, 10)), user=self.manager),
            'goodwill': self._repair(
                self._lot(date(2025, 1, 10)), user=self.manager, warranty_decision='in_warranty',
            ),
        }
        for name, repair in cases.items():
            with self.subTest(name):
                html = self._render_intake(repair)
                # nhãn trùng với nhãn tình trạng bảo hành tại ngày nhận thì được in
                shown = {
                    self._selection_label(repair, 'received_warranty_state', repair.received_warranty_state),
                }
                hidden = {
                    label
                    for field in ('warranty_decision', 'warranty_suggestion')
                    for _value, label in repair._fields[field]._description_selection(self.env)
                } - shown
                hidden |= {'in_warranty', 'out_of_warranty', 'refused', self.reason.name}
                for text in hidden:
                    self.assertNotIn(text, html)

    def test_customer_reported_problem_is_kept_and_printed(self):
        repair = self._repair(reported_issue='Nozzle clogs after ten minutes')
        self.assertEqual(repair.reported_issue, 'Nozzle clogs after ten minutes')
        self.assertIn('Nozzle clogs after ten minutes', self._render_intake(repair))

    # --- quyền ---

    def test_staff_can_create_repair_and_use_accessories(self):
        repair = self._repair(
            self._lot(SOLD_4_MONTHS_BEFORE), user=self.staff,
            accessory_ids=[Command.set([self.accessory.id])],
        )
        self.assertEqual(repair.accessory_ids, self.accessory)
        repair.write({'accessory_ids': [Command.link(self.accessory_2.id)]})
        self.assertEqual(repair.accessory_ids, self.accessory | self.accessory_2)

    def test_staff_can_read_accessories_and_reasons(self):
        accessories = self.env['print3d.warranty.accessory'].with_user(self.staff)
        reasons = self.env['print3d.warranty.refusal.reason'].with_user(self.staff)
        self.assertIn(self.accessory, accessories.search([('id', '=', self.accessory.id)]))
        self.assertEqual(accessories.browse(self.accessory.id).name, self.accessory.name)
        self.assertIn(self.reason, reasons.search([('id', '=', self.reason.id)]))
        self.assertEqual(reasons.browse(self.reason.id).name, self.reason.name)

    def test_staff_cannot_change_accessories_or_reasons(self):
        for model, record in [
            ('print3d.warranty.accessory', self.accessory),
            ('print3d.warranty.refusal.reason', self.reason),
        ]:
            with self.subTest(model=model):
                as_staff = self.env[model].with_user(self.staff)
                with self.assertRaises(AccessError):
                    as_staff.create({'name': 'Intake staff made'})
                with self.assertRaises(AccessError):
                    as_staff.browse(record.id).write({'name': 'Intake renamed'})
                with self.assertRaises(AccessError):
                    as_staff.browse(record.id).unlink()

    def test_manager_can_create_accessories_and_reasons(self):
        accessory = self.env['print3d.warranty.accessory'].with_user(self.manager).create({
            'name': 'Intake manager accessory',
        })
        reason = self.env['print3d.warranty.refusal.reason'].with_user(self.manager).create({
            'name': 'Intake manager reason',
        })
        self.assertTrue(accessory.active)
        self.assertTrue(reason.active)
