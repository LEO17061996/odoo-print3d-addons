from odoo import models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def write(self, vals):
        # warranty_months của biến thể ghi xuống mẫu sản phẩm qua _inherits
        with self.product_tmpl_id._reprice_on_warranty_months(vals):
            return super().write(vals)
