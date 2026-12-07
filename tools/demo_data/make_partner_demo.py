"""Sinh print3d_warranty/demo/res_partner_demo.xml từ customers.csv.

Chạy: python -I -X utf8 tools/demo_data/make_partner_demo.py
"""
import csv
from pathlib import Path
from xml.sax.saxutils import escape

SOURCE = Path(__file__).with_name("customers.csv")
OUTPUT = Path(__file__).parents[2] / "print3d_warranty" / "demo" / "res_partner_demo.xml"

RECORD = """    <record id="{ref}" model="res.partner">
        <field name="name">{name}</field>
        <field name="function">{occupation}</field>
        <field name="street">{street}</field>
        <field name="street2">{ward}</field>
        <field name="state_id" ref="{state_xmlid}"/>
        <field name="country_id" ref="base.vn"/>
        <field name="phone">{phone}</field>
        <field name="email">{email}</field>
    </record>
"""


def main():
    with SOURCE.open(encoding="utf-8", newline="") as file:
        customers = list(csv.DictReader(file))
    records = "\n".join(
        RECORD.format(**{key: escape(value) for key, value in customer.items()})
        for customer in customers
    )
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n<odoo>\n{records}</odoo>\n',
        encoding="utf-8", newline="\n",
    )
    print(f"Đã ghi {len(customers)} khách vào {OUTPUT}")


if __name__ == "__main__":
    main()
