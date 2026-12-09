from datetime import datetime, time, timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

# sản phẩm, mã trong số serial, các máy đã bán (khách, số ngày trước), số máy chưa bán
DEMO_PLAN = [
    ('product_bambu_lab_a1', 'A1', [
        ('KH001', 0), ('KH005', 355), ('KH009', 120), ('KH012', 5),
        ('KH013', 150), ('KH014', 240), ('KH015', 60), ('KH016', 400), ('KH017', 30),
    ], 2),
    ('product_anycubic_kobra_3', 'K3', [
        ('KH002', 1), ('KH006', 425), ('KH018', 200), ('KH019', 280), ('KH020', 500),
    ], 1),
    ('product_elegoo_saturn_4', 'S4', [
        ('KH003', 90), ('KH007', 600), ('KH021', 100), ('KH022', 180), ('KH023', 450), ('KH027', 120),
    ], 1),
    ('product_creality_k1c', 'K1C', [
        ('KH004', 200), ('KH008', 370), ('KH011', 100), ('KH024', 130), ('KH025', 330), ('KH026', 70), ('KH028', 45),
    ], 1),
]
# linh kiện và số lượng tồn
DEMO_PARTS = {
    'part_a1_hotend': 10, 'part_a1_nozzle': 30, 'part_a1_pei': 10, 'part_a1_mainboard': 5,
    'part_k3_hotend': 10, 'part_k3_heatbed': 5, 'part_k3_plate': 10,
    'part_s4_lcd': 5, 'part_s4_fep': 20, 'part_s4_board': 5,
    'part_k1c_hotend': 10, 'part_k1c_belt': 10, 'part_k1c_board': 5,
}


class WarrantyDemo(models.AbstractModel):
    _name = 'print3d.warranty.demo'
    _description = 'Warranty demo data'

    @api.model
    def _retranslate_quotes(self):
        # bản dịch nạp sau dữ liệu mẫu nên dòng báo giá mẫu mang tên linh kiện tiếng Anh: tính lại tên
        company = self.env.ref('print3d_warranty.company_thu_duc', raise_if_not_found=False)
        if not company:
            return
        for line in self.env['sale.order.line'].search([
            ('company_id', '=', company.id), ('move_ids.repair_id', '!=', False),
        ]):
            line.name = line.with_context(lang=line.order_id._get_lang())._get_sale_order_line_multiline_description_sale()

    @api.model
    def _load(self):
        company = self.env.ref('print3d_warranty.company_thu_duc')
        self = self.with_company(company)
        warehouse = self.env.ref('print3d_warranty.warehouse_thu_duc')
        today = fields.Date.context_today(self.with_context(tz='Asia/Ho_Chi_Minh'))
        self._stock_parts(warehouse)
        vietnamese = bool(self.env['res.lang'].search([('code', '=', 'vi_VN')]))
        staff = self.env.ref('print3d_warranty.user_staff')
        manager = self.env.ref('print3d_warranty.user_manager')
        if vietnamese:
            (staff | manager).lang = 'vi_VN'
        admin = self.env.ref('base.user_admin')
        if 'odoobot_state' in self.env['res.users']._fields:
            # không mở khung chat OdooBot khi ba người dùng mẫu vào lần đầu
            (staff | manager | admin).sudo().odoobot_state = 'disabled'
        admin.name = 'Quản trị viên'
        warehouse.repair_type_id.with_context(lang='en_US').name = 'Repair Orders'
        if vietnamese:
            warehouse.repair_type_id.with_context(lang='vi_VN').name = 'Lệnh sửa chữa'
        # máy, đơn bán và lệnh sửa chữa mẫu đứng tên hai người dùng mẫu, không phải OdooBot
        as_staff = self.with_user(staff).sudo()
        lots = {}
        for xmlid, code, sales, unsold_count in DEMO_PLAN:
            product = self.env.ref(f'print3d_warranty.{xmlid}').product_variant_id
            product_lots = as_staff.env['stock.lot'].create([{
                'name': f'DEMO-{code}-{number:04d}',
                'product_id': product.id,
                'company_id': company.id,
            } for number in range(1, len(sales) + unsold_count + 1)])
            self._stock(warehouse, product, product_lots)
            for lot, (partner_xmlid, days_ago) in zip(product_lots, sales):
                partner = self.env.ref(f'print3d_warranty.{partner_xmlid}')
                if vietnamese:
                    partner.lang = 'vi_VN'
                self._deliver(lot, partner, warehouse, staff, today - timedelta(days=days_ago))
                # máy bán trước khi dùng Odoo: lùi ngày giao về quá khứ
                lot.warranty_start_date = today - timedelta(days=days_ago)
            lots.update({lot.name: lot for lot in product_lots})
        self._create_repairs(lots, warehouse, today, staff, manager)
        if vietnamese:
            self._retitle_creation_logs(company)
        self._tidy_discuss()

    def _stock(self, warehouse, product, lots=None, quantity=1):
        values = [{'lot_id': lot.id, 'inventory_quantity': 1} for lot in lots] if lots else [
            {'inventory_quantity': quantity},
        ]
        self.env['stock.quant'].with_context(inventory_mode=True).create([{
            'product_id': product.id,
            'location_id': warehouse.lot_stock_id.id,
            **vals,
        } for vals in values]).action_apply_inventory()

    def _stock_parts(self, warehouse):
        for xmlid, quantity in DEMO_PARTS.items():
            product = self.env.ref(f'print3d_warranty.{xmlid}').product_variant_id
            self._stock(warehouse, product, quantity=quantity)

    def _deliver(self, lot, partner, warehouse, user, day):
        order = self.env['sale.order'].with_user(user).sudo().create({
            'partner_id': partner.id,
            'warehouse_id': warehouse.id,
            'order_line': [Command.create({'product_id': lot.product_id.id})],
        })
        order.action_confirm()
        # máy bán trước khi dùng Odoo: đơn bán mang ngày giao máy, không phải ngày cài
        order.date_order = datetime.combine(day, time(3, 0))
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
        self._validate(picking)

    def _validate(self, picking):
        picking.move_ids.picked = True
        # khách mẫu có số điện thoại nên stock_sms mở hộp hỏi gửi SMS thay vì validate luôn
        picking.with_context(skip_sms=True).button_validate()
        if picking.state != 'done':
            raise UserError(f'Demo transfer {picking.name} was not validated.')

    def _retitle_creation_logs(self, company):
        # tin "được tạo" do Odoo ghi khi bản dịch chưa nạp, nên còn lẫn tên tiếng Anh: viết lại cho bản ghi mẫu
        # bằng đúng tên Odoo dịch cho model. Riêng số sê-ri giữ cách gọi của module, và lệnh sửa chữa ghi thẳng
        # vì hook sau cài mới sửa lỗi chính tả "sữa" của bản dịch gốc, sau bước nạp dữ liệu mẫu này
        names = {'stock.lot': 'Số sê-ri', 'repair.order': 'Lệnh sửa chữa'}
        partners = self.env['ir.model.data'].search([
            ('module', '=', 'print3d_warranty'), ('model', '=', 'res.partner'),
        ])
        scopes = [(model, self.env[model].with_context(active_test=False).search([('company_id', '=', company.id)]))
                  for model in ('repair.order', 'stock.lot', 'sale.order', 'stock.picking', 'product.template', 'product.product')]
        scopes.append(('res.partner', self.env['res.partner'].browse(partners.mapped('res_id'))))
        for model, records in scopes:
            ir_model = self.env['ir.model']._get(model)
            old = ir_model.with_context(lang='en_US').name
            new = names.get(model) or ir_model.with_context(lang='vi_VN').name
            messages = self.env['mail.message'].sudo().search([('model', '=', model), ('res_id', 'in', records.ids)])
            messages.filtered(lambda message: message.body == f'<p>{old} được tạo</p>').write({'body': f'<p>{new} được tạo</p>'})
            if model == 'stock.picking':
                # tin "tạo từ đơn bán": Odoo ghép chữ "This" + tên model + câu cố định, bản dịch ghép lại như sau
                for message in messages.filtered(lambda message: f'This {old.lower()} has been created from:' in message.body):
                    message.body = message.body.replace(
                        f'This {old.lower()} has been created from:', f'Đây {new.lower()} đã được tạo ra từ:',
                    )

    def _tidy_discuss(self):
        # Odoo mẫu kèm các kênh Thảo luận tiếng Anh: giữ một kênh chung, lưu trữ phần còn lại
        general = self.env.ref('mail.channel_all_employees', raise_if_not_found=False)
        if not general:
            return
        # bỏ tin mẫu tiếng Anh và người mẫu của Odoo, đăng một tin chào bằng tiếng Việt
        general.message_ids.sudo().unlink()
        general.channel_member_ids.filtered(
            lambda member: member.partner_id == self.env.ref('base.partner_demo')
        ).sudo().unlink()
        self.env['discuss.channel'].search([
            ('channel_type', '=', 'channel'), ('id', '!=', general.id),
        ]).write({'active': False})
        general.write({'name': 'chung', 'description': 'Thông báo chung cho cả cửa hàng.'})
        manager = self.env.ref('print3d_warranty.user_manager')
        general.with_user(manager).sudo().message_post(
            body='Kênh chung của cửa hàng. Lịch trực, máy cần sửa gấp và hàng mới về đăng ở đây.',
            author_id=manager.partner_id.id, message_type='comment', subtype_xmlid='mail.mt_comment',
        )

    def _create_repairs(self, lots, warehouse, today, staff, manager):
        def ref(xmlid):
            return self.env.ref(f'print3d_warranty.{xmlid}')

        def repair(serial, days_ago, issue, parts, fault, promised_in=None, by=staff, **values):
            lot = lots[serial]
            return self.env['repair.order'].with_user(by).sudo().create({
                'product_id': lot.product_id.id,
                'lot_id': lot.id,
                'picking_type_id': warehouse.repair_type_id.id,
                'user_id': by.id,
                'received_date': today - timedelta(days=days_ago),
                'schedule_date': datetime.combine(today - timedelta(days=days_ago), time(2, 0)),
                'promised_date': promised_in is not None and today + timedelta(days=promised_in),
                'reported_issue': issue,
                'fault_type_id': ref(fault).id,
                'move_ids': [Command.create({
                    'product_id': ref(part).product_variant_id.id,
                    'product_uom_qty': 1,
                    'repair_line_type': 'add',
                    'company_id': warehouse.company_id.id,
                }) for part in parts],
                **values,
            })

        # 1. còn bảo hành, linh kiện chính miễn phí
        order = repair(
            'DEMO-K1C-0001', 2, 'Máy không lên nguồn, màn hình không sáng.', ['part_k1c_board'], 'fault_board',
            promised_in=5,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
            condition_note='Vỏ máy còn mới, không trầy.',
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 2. còn bảo hành nhưng đầu phun và hotend đã quá hạn bộ phận nên tính tiền
        order = repair(
            'DEMO-A1-0002', 3,
            'Bàn nóng không lên nhiệt, màn hình báo lỗi nhiệt độ bàn nóng. Đầu phun hay bị nghẹt.',
            ['part_a1_mainboard', 'part_a1_hotend', 'part_a1_nozzle'], 'fault_bed', promised_in=4,
            error_code='0300-0100-0001-0008', intake_channel='courier',
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 3. hết hạn, ngoài bảo hành có báo giá
        order = repair(
            'DEMO-S4-0002', 1, 'Màn LCD bị sọc, in ra có vùng bị mất chi tiết. Film FEP đã đục.',
            ['part_s4_lcd', 'part_s4_fep'], 'fault_screen', promised_in=7,
            accessory_ids=[Command.set([ref('accessory_power_cord').id])],
            condition_note='Nắp che có vết nứt nhỏ.',
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 4. tem rách nên gợi ý từ chối
        order = repair(
            'DEMO-S4-0001', 1, 'Máy không hiển thị gì khi bật, khách đã tháo máy ra kiểm tra.',
            ['part_s4_lcd'], 'fault_screen', promised_in=6, seal_broken=True,
            refusal_reason_id=ref('reason_seal_broken').id,
            intake_channel='onsite',
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 5. máy hết hạn vài ngày, quản lý chốt bảo hành ưu đãi
        order = repair(
            'DEMO-K1C-0002', 4, 'Báo lỗi nhiệt độ đầu in, hotend không nóng.',
            ['part_k1c_hotend', 'part_k1c_belt', 'part_k1c_board'], 'fault_board', promised_in=3, by=manager,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_memory_card').id])],
        )
        days_over = (order.received_date - order.lot_id.warranty_end_date).days
        order.write({'warranty_decision': 'in_warranty'})
        order.message_post(
            body=f'Máy hết bảo hành {days_over} ngày. Quản lý đồng ý bảo hành ưu đãi một lần.',
            author_id=manager.partner_id.id,
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 6. quá hẹn trả mà chưa xong
        order = repair(
            'DEMO-K3-0002', 12, 'Bàn nhiệt không lên nhiệt, máy báo lỗi nhiệt độ bàn.',
            ['part_k3_heatbed'], 'fault_bed', promised_in=-4,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 7. gửi hãng sửa, hãng đã trả sau hai tuần
        order = repair(
            'DEMO-A1-0003', 30,
            'Máy báo tắc đầu phun liên tục dù đã thay đầu phun mới, hotend nóng không đều.',
            [], 'fault_nozzle', promised_in=3, intake_channel='courier',
            vendor_sent_date=today - timedelta(days=28), vendor_case_ref='BL-RMA-20417',
            vendor_returned_date=today - timedelta(days=14),
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_repair_start()

        # 8. gửi hãng quá 30 ngày mà hãng chưa trả
        order = repair(
            'DEMO-K1C-0003', 45, 'Máy không khởi động được sau khi cập nhật firmware, quạt quay rồi tắt.',
            [], 'fault_software', promised_in=-5,
            vendor_sent_date=today - timedelta(days=40), vendor_case_ref='CR-RMA-88213',
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
        )
        order.action_repair_start()

        # 9. máy mới mua lỗi phần cứng, đổi máy mới ngay trong hạn đổi
        order = repair(
            'DEMO-A1-0004', 3, 'Màn hình cảm ứng không nhận chạm, bàn in lệch ngay từ lần in đầu tiên.',
            [], 'fault_sensor', promised_in=1, by=manager,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
            condition_note='Máy còn nguyên hộp, vỏ không trầy.',
        )
        order._exchange_for(lots['DEMO-A1-0010'])
        for picking in order.exchange_picking_ids:
            self._validate(picking)
        order.action_repair_start()
        order.action_repair_end()
        order.done_date = today

        def finished(serial, days_ago, took, promised, issue, parts, fault, **values):
            # đã xong sau `took` ngày kể từ ngày nhận, hẹn trả sau `promised` ngày
            order = repair(serial, days_ago, issue, parts, fault, promised_in=promised - days_ago, **values)
            if parts:
                order.action_create_sale_order()
            order.action_repair_start()
            order.action_repair_end()
            order.done_date = order.received_date + timedelta(days=took)
            return order

        finished(
            'DEMO-A1-0006', 172, 3, 4, 'Đầu in tắc liên tục, đùn nhựa không đều.',
            ['part_a1_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-S4-0005', 165, 5, 4, 'Film FEP bị đục, mặt in dính không đều.',
            ['part_s4_fep'], 'fault_screen',
        )
        finished(
            'DEMO-K1C-0005', 160, 2, 3, 'Đầu in tắc, máy báo lỗi nhiệt độ hotend.',
            ['part_k1c_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-K3-0005', 158, 4, 5, 'Bàn nhiệt không nóng, máy báo lỗi nhiệt độ bàn.',
            ['part_k3_heatbed'], 'fault_bed', intake_channel='courier',
        )
        finished(
            'DEMO-A1-0008', 148, 3, 3, 'Đầu phun nghẹt, hotend nóng không đều.',
            ['part_a1_hotend', 'part_a1_nozzle'], 'fault_nozzle',
        )
        # máy hết bảo hành: khách trả tiền cả linh kiện
        finished(
            'DEMO-S4-0002', 130, 3, 3, 'Màn LCD bị sọc, mất chi tiết ở góc bàn in.',
            ['part_s4_lcd'], 'fault_screen',
        )
        finished(
            'DEMO-K3-0005', 90, 4, 3, 'Tấm in từ tính cong, lớp đầu không dính.',
            ['part_k3_plate'], 'fault_mechanical',
        )
        finished(
            'DEMO-S4-0005', 40, 3, 4, 'Film FEP rách sau nhiều lần bóc bản in.',
            ['part_s4_fep'], 'fault_screen',
        )
        finished(
            'DEMO-K3-0002', 30, 2, 3, 'Đầu phun bị nghẹt, nhựa ra không đều.',
            ['part_k3_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-A1-0008', 15, 1, 2, 'Đầu phun mòn, bản in bị rỗ mặt.',
            ['part_a1_nozzle'], 'fault_nozzle',
        )
        finished(
            'DEMO-K1C-0004', 125, 6, 4, 'Dây đai trục X bị chùng, bản in bị lệch lớp.',
            ['part_k1c_belt'], 'fault_mechanical',
        )
        finished(
            'DEMO-S4-0004', 140, 2, 3, 'Màn LCD bị sọc dọc, mất chi tiết khi in.',
            ['part_s4_lcd'], 'fault_screen',
        )
        finished(
            'DEMO-K3-0003', 133, 3, 3, 'Đầu in tắc, nhựa không ra.',
            ['part_k3_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-A1-0005', 115, 4, 3, 'Máy tự khởi động lại giữa lúc in, nghi lỗi bo mạch.',
            ['part_a1_mainboard'], 'fault_board',
        )
        finished(
            'DEMO-K3-0004', 110, 2, 3, 'Tấm in từ tính bong, bản in không dính.',
            ['part_k3_plate'], 'fault_mechanical', intake_channel='onsite',
        )
        finished(
            'DEMO-S4-0006', 100, 3, 5, 'Màn LCD không sáng một nửa, film FEP rách.',
            ['part_s4_lcd', 'part_s4_fep'], 'fault_screen',
        )
        finished(
            'DEMO-K1C-0004', 75, 3, 3, 'Máy không lên nguồn sau khi mất điện.',
            ['part_k1c_board'], 'fault_board',
        )
        finished(
            'DEMO-K3-0002', 70, 5, 4, 'Đầu in tắc, máy dừng giữa chừng.',
            ['part_k3_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-K1C-0001', 55, 2, 3, 'Máy treo ở logo sau khi cập nhật firmware.',
            [], 'fault_software',
        )
        finished(
            'DEMO-K1C-0007', 40, 3, 3, 'Đầu in không lên nhiệt, quạt hotend kêu to.',
            ['part_k1c_hotend'], 'fault_nozzle',
        )
        finished(
            'DEMO-A1-0005', 35, 2, 3, 'Máy báo lỗi cảm biến, tem bảo hành đã bị bóc.',
            [], 'fault_sensor', seal_broken=True, refusal_reason_id=ref('reason_opened').id,
        )
        finished(
            'DEMO-A1-0009', 20, 1, 2, 'Bàn in lệch, cần cân bàn lại.',
            [], 'fault_sensor', intake_channel='onsite',
        )
        finished(
            'DEMO-S4-0003', 18, 4, 3, 'Máy không nhận lệnh in, màn hình đứng hình.',
            ['part_s4_board'], 'fault_board',
        )

        order = repair(
            'DEMO-K3-0003', 6, 'Đầu in lại tắc sau lần sửa trước.', ['part_k3_hotend'], 'fault_nozzle',
            promised_in=2,
        )
        order.action_create_sale_order()
        order.action_repair_start()

        order = repair(
            'DEMO-K1C-0005', 5, 'Dây đai trục Y kêu và trượt khi in nhanh.', ['part_k1c_belt'], 'fault_mechanical',
            promised_in=-2,
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        repair(
            'DEMO-S4-0004', 28, 'Khách hỏi giá thay màn LCD rồi không sửa nữa.', [], 'fault_screen',
        ).action_repair_cancel()

        # báo giá mang ngày nhận máy; lệnh đã xong thì báo giá đã được khách đồng ý thành đơn bán
        for order in self.env['repair.order'].sudo().search([
            ('company_id', '=', warehouse.company_id.id), ('sale_order_id', '!=', False),
        ]):
            quote = order.sale_order_id
            if order.state == 'done':
                quote.action_confirm()
            quote.date_order = datetime.combine(order.received_date, time(3, 0))
