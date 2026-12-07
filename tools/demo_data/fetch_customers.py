"""Lấy khách mẫu từ bộ Nemotron-Personas-Vietnam, ghi ra customers.csv.

Chạy: python -I -X utf8 tools/demo_data/fetch_customers.py
"""
import csv
import json
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROWS_URL = (
    "https://datasets-server.huggingface.co/rows"
    "?dataset=nvidia/Nemotron-Personas-Vietnam&config=default&split=train"
    "&offset={offset}&length=100"
)
UNITS_URL = (
    "https://raw.githubusercontent.com/ThangLeQuoc/vietnamese-provinces-database/"
    "62b1abdfe39625289c37a58ef6678e9db3d37f84/json/full_json_generated_data_vn_units.json"
)
UNITS_FILE = Path(tempfile.gettempdir()) / "print3d-demo-data" / "vn_units.json"
OUTPUT = Path(__file__).with_name("customers.csv")

# Chỉ tiêu theo tỉnh: tên dùng để tìm trong persona, tên trong bộ ThangLeQuoc,
# xmlid trong base của Odoo 19, số khách cần lấy.
PROVINCES = {
    "thành phố hồ chí minh": ("Thành phố Hồ Chí Minh", "base.state_vn_VN-SG", 20),
    "thành phố đồng nai": ("Thành phố Đồng Nai", "base.state_vn_VN-39", 5),
    "tỉnh tây ninh": ("Tỉnh Tây Ninh", "base.state_vn_VN-37", 5),
}

CAP = "A-ZĐ"
# dấu tách rời (U+0300 đến U+036F): vài persona viết tiếng Việt dạng tổ hợp
MARKS = r"\u0300-\u036f"
WORD = rf"[{CAP}][a-zà-ỹđ{MARKS}]+"
NAME = re.compile(
    rf"\b(?i:anh|chị|ông|bà|cô|chú|bác|em)\s+((?:{WORD}\s+){{1,3}}{WORD})(?![\w{MARKS}]|\s+[{CAP}])"
)

MASKED = {"phone": "09•• ••• •••", "email": "•••@•••", "street": "•••"}
FIELDS = ["ref", "name", "sex", "age", "occupation", "street", "ward", "province",
          "state_xmlid", "phone", "email", "source_uuid", "source_offset"]


def read_json(url):
    # API xem trước của Hugging Face trả 429 khi gọi dồn, chờ rồi gọi lại
    for wait in (5, 15, 45, 0):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 429 or not wait:
                raise
            time.sleep(wait)


def nfc(text):
    return unicodedata.normalize("NFC", text)


def find_name(persona):
    for match in NAME.finditer(persona):
        words = match.group(1).split()
        # "Bà Rịa" là địa danh, không phải danh xưng đi trước tên người
        if words[0] != "Rịa":
            return nfc(" ".join(words))
    return None


def find_province(persona):
    text = persona.lower()
    found = [key for key in PROVINCES if key in text]
    return found[0] if len(found) == 1 else None


def load_wards():
    if not UNITS_FILE.exists():
        UNITS_FILE.parent.mkdir(exist_ok=True)
        with urllib.request.urlopen(UNITS_URL, timeout=60) as response:
            data = response.read()
        partial = UNITS_FILE.with_suffix(".part")
        partial.write_bytes(data)
        partial.replace(UNITS_FILE)
    units = json.loads(UNITS_FILE.read_text(encoding="utf-8"))
    return {p["FullName"]: [w["FullName"] for w in p["Wards"]] for p in units}


def pick_ward(wards, zone, uuid):
    # người ở đô thị thì lấy phường, ở nông thôn thì lấy xã
    prefix = "Phường " if zone == "Đô Thị" else "Xã "
    matching = [ward for ward in wards if ward.startswith(prefix)]
    return matching[int(uuid.replace("-", ""), 16) % len(matching)]


def pick_customers():
    wards = load_wards()
    missing = {key: quota for key, (_, _, quota) in PROVINCES.items()}
    customers = []
    seen_names = set()
    offset = 0
    while any(missing.values()):
        for item in read_json(ROWS_URL.format(offset=offset))["rows"]:
            row = item["row"]
            province_key = find_province(row["persona"])
            if (row["region"] != "Đông Nam Bộ" or not 18 <= int(row["age"]) <= 65
                    or province_key is None or not missing[province_key]):
                continue
            name = find_name(row["persona"])
            if name is None or name in seen_names:
                continue
            seen_names.add(name)
            missing[province_key] -= 1
            province, state_xmlid, _ = PROVINCES[province_key]
            ward = pick_ward(wards[province], nfc(row["zone"]), row["uuid"])
            customers.append({
                "ref": f"KH{len(customers) + 1:03d}",
                "name": name,
                "sex": row["sex"],
                "age": row["age"],
                "occupation": row["occupation"],
                "street": MASKED["street"],
                "ward": ward,
                "province": province,
                "state_xmlid": state_xmlid,
                "phone": MASKED["phone"],
                "email": MASKED["email"],
                "source_uuid": row["uuid"],
                "source_offset": offset,
            })
            if not any(missing.values()):
                break
        offset += 100
    return customers, offset


def main():
    customers, next_offset = pick_customers()
    with OUTPUT.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(customers)
    print(f"Đã ghi {len(customers)} khách, quét offset 0 đến {next_offset - 100}")


if __name__ == "__main__":
    main()
