{
    'name': 'Bảo hành máy in 3D',
    'version': '19.0.1.0.0',
    'category': 'Supply Chain/Inventory',
    'summary': 'Bảo hành và sửa máy in 3D theo số serial',
    'author': 'Leo',
    'license': 'LGPL-3',
    'depends': ['repair'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/warranty_data.xml',
        'report/repair_intake_report.xml',
        'views/stock_lot_views.xml',
        'views/product_template_views.xml',
        'views/menus.xml',
    ],
    'demo': [
        'demo/res_partner_demo.xml',
        'demo/product_demo.xml',
        'demo/warranty_demo.xml',
    ],
    'application': True,
}
