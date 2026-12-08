from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

# sản phẩm, mã trong số serial, các máy đã bán (khách, số ngày trước), số máy chưa bán
DEMO_PLAN = [
    ('product_bambu_lab_a1', 'A1', [('KH001', 0), ('KH005', 355), ('KH009', 120), ('KH012', 5)], 2),
    ('product_anycubic_kobra_3', 'K3', [('KH002', 1), ('KH006', 425)], 1),
    ('product_elegoo_saturn_4', 'S4', [('KH003', 90), ('KH007', 600)], 1),
    ('product_creality_k1c', 'K1C', [('KH004', 200), ('KH008', 370), ('KH011', 100)], 1),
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
    def _load(self):
        company = self.env.ref('print3d_warranty.company_thu_duc')
        self = self.with_company(company)
        warehouse = self.env.ref('print3d_warranty.warehouse_thu_duc')
        today = fields.Date.context_today(self.with_context(tz='Asia/Ho_Chi_Minh'))
        self._stock_parts(warehouse)
        vietnamese = bool(self.env['res.lang'].search([('code', '=', 'vi_VN')]))
        lots = {}
        for xmlid, code, sales, unsold_count in DEMO_PLAN:
            product = self.env.ref(f'print3d_warranty.{xmlid}').product_variant_id
            product_lots = self.env['stock.lot'].create([{
                'name': f'DEMO-{code}-{number:04d}',
                'product_id': product.id,
                'company_id': company.id,
            } for number in range(1, len(sales) + unsold_count + 1)])
            self._stock(warehouse, product, product_lots)
            for lot, (partner_xmlid, days_ago) in zip(product_lots, sales):
                partner = self.env.ref(f'print3d_warranty.{partner_xmlid}')
                if vietnamese:
                    partner.lang = 'vi_VN'
                self._deliver(lot, partner, warehouse)
                # máy bán trước khi dùng Odoo: lùi ngày giao về quá khứ
                lot.warranty_start_date = today - timedelta(days=days_ago)
            lots.update({lot.name: lot for lot in product_lots})
        self._create_repairs(lots, warehouse, today)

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

    def _deliver(self, lot, partner, warehouse):
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'warehouse_id': warehouse.id,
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
        self._validate(picking)

    def _validate(self, picking):
        picking.move_ids.picked = True
        # khách mẫu có số điện thoại nên stock_sms mở hộp hỏi gửi SMS thay vì validate luôn
        picking.with_context(skip_sms=True).button_validate()
        if picking.state != 'done':
            raise UserError(f'Demo transfer {picking.name} was not validated.')

    def _create_repairs(self, lots, warehouse, today):
        def ref(xmlid):
            return self.env.ref(f'print3d_warranty.{xmlid}')

        admin = self.env.ref('base.user_admin')

        def repair(serial, days_ago, issue, parts, promised_in=None, **values):
            lot = lots[serial]
            return self.env['repair.order'].create({
                'product_id': lot.product_id.id,
                'lot_id': lot.id,
                'picking_type_id': warehouse.repair_type_id.id,
                'user_id': admin.id,
                'received_date': today - timedelta(days=days_ago),
                'promised_date': promised_in and today + timedelta(days=promised_in),
                'reported_issue': issue,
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
            'DEMO-K1C-0001', 2, 'Máy không lên nguồn, màn hình không sáng.', ['part_k1c_board'], promised_in=5,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
            condition_note='Vỏ máy còn mới, không trầy.',
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 2. còn bảo hành nhưng đầu phun và hotend đã quá hạn bộ phận nên tính tiền
        order = repair(
            'DEMO-A1-0002', 3,
            'Bàn nóng không lên nhiệt, màn hình báo lỗi nhiệt độ bàn nóng. Đầu phun hay bị nghẹt.',
            ['part_a1_mainboard', 'part_a1_hotend', 'part_a1_nozzle'], promised_in=4,
            error_code='0300-0100-0001-0008', intake_channel='courier',
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 3. hết hạn, ngoài bảo hành có báo giá
        order = repair(
            'DEMO-S4-0002', 1, 'Màn LCD bị sọc, in ra có vùng bị mất chi tiết. Film FEP đã đục.',
            ['part_s4_lcd', 'part_s4_fep'], promised_in=7,
            accessory_ids=[Command.set([ref('accessory_power_cord').id])],
            condition_note='Nắp che có vết nứt nhỏ.',
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 4. tem rách nên gợi ý từ chối
        order = repair(
            'DEMO-S4-0001', 1, 'Máy không hiển thị gì khi bật, khách đã tháo máy ra kiểm tra.',
            ['part_s4_lcd'], promised_in=6, seal_broken=True,
            refusal_reason_id=ref('reason_seal_broken').id,
            intake_channel='onsite',
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 5. máy hết hạn vài ngày, quản lý chốt bảo hành ưu đãi
        order = repair(
            'DEMO-K1C-0002', 4, 'Báo lỗi nhiệt độ đầu in, hotend không nóng.',
            ['part_k1c_hotend', 'part_k1c_belt', 'part_k1c_board'], promised_in=3,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_memory_card').id])],
        )
        days_over = (order.received_date - order.lot_id.warranty_end_date).days
        order.write({'warranty_decision': 'in_warranty'})
        order.message_post(
            body=f'Máy hết bảo hành {days_over} ngày. Quản lý đồng ý bảo hành ưu đãi một lần.',
            author_id=admin.partner_id.id,
        )
        order.action_create_sale_order()
        order.action_repair_start()

        # 6. quá hẹn trả mà chưa xong
        order = repair(
            'DEMO-K3-0002', 12, 'Bàn nhiệt không lên nhiệt, máy báo lỗi nhiệt độ bàn.',
            ['part_k3_heatbed'], promised_in=-4,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_create_sale_order()
        order._action_repair_confirm()

        # 7. gửi hãng sửa, hãng đã trả sau hai tuần
        order = repair(
            'DEMO-A1-0003', 30,
            'Máy báo tắc đầu phun liên tục dù đã thay đầu phun mới, hotend nóng không đều.',
            [], promised_in=3, intake_channel='courier',
            vendor_sent_date=today - timedelta(days=28), vendor_case_ref='BL-RMA-20417',
            vendor_returned_date=today - timedelta(days=14),
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_build_plate').id])],
        )
        order.action_repair_start()

        # 8. gửi hãng quá 30 ngày mà hãng chưa trả
        order = repair(
            'DEMO-K1C-0003', 45, 'Máy không khởi động được sau khi cập nhật firmware, quạt quay rồi tắt.',
            [], promised_in=-5, error_code='0500-0300-0001-0002',
            vendor_sent_date=today - timedelta(days=40), vendor_case_ref='CR-RMA-88213',
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
        )
        order.action_repair_start()

        # 9. máy mới mua lỗi phần cứng, đổi máy mới ngay trong hạn đổi
        order = repair(
            'DEMO-A1-0004', 3, 'Màn hình cảm ứng không nhận chạm, bàn in lệch ngay từ lần in đầu tiên.',
            [], promised_in=1,
            accessory_ids=[Command.set([ref('accessory_power_cord').id, ref('accessory_original_box').id])],
            condition_note='Máy còn nguyên hộp, vỏ không trầy.',
        )
        order._exchange_for(lots['DEMO-A1-0005'])
        for picking in order.exchange_picking_ids:
            self._validate(picking)
        order.action_repair_start()
        order.action_repair_end()
