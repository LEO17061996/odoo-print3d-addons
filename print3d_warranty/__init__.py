from odoo import Command

from . import models


def _post_init(env):
    env['print3d.warranty.demo']._retranslate_quotes()
    # bản dịch gốc của Odoo ghi sai chính tả "sữa chữa"; lịch sử lệnh ("... được tạo") lấy tên này
    if env['res.lang'].search([('code', '=', 'vi_VN')]):
        env.ref('repair.model_repair_order')._update_field_translations('name', {'vi_VN': 'Lệnh sửa chữa'})


def _uninstall(env):
    # module ẩn ứng dụng Sửa chữa gốc; gỡ module thì trả menu về nhóm cũ
    env.ref('repair.menu_repair_order').group_ids = [Command.set([env.ref('stock.group_stock_user').id])]
    env.ref('base.menu_management').group_ids = [Command.clear()]
