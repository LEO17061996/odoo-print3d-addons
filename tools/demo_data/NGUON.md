# Nguồn dữ liệu khách mẫu

Tệp `customers.csv` có 30 khách cá nhân ở TP.HCM, Đồng Nai và Tây Ninh. Đây là người tổng hợp, không ứng với người thật nào.

## Họ tên, giới, tuổi, nghề, tỉnh

Lấy từ bộ NVIDIA Nemotron-Personas-Vietnam, giấy phép CC BY 4.0.

- Tên bộ dữ liệu: Nemotron-Personas-Vietnam
- Tác giả: NVIDIA
- Địa chỉ: https://huggingface.co/datasets/nvidia/Nemotron-Personas-Vietnam
- Phiên bản đã dùng: commit `950724d49b7b41eee7925ae035a2059286c890ff` (cập nhật 16/10/2026), tập `train`
- Giấy phép: https://creativecommons.org/licenses/by/4.0/

Đã thay đổi: chỉ trích họ tên, giới, tuổi, nghề và tỉnh. Họ tên được tách từ đoạn mô tả (cột `persona`), tỉnh lấy từ tên tỉnh nhắc trong đoạn đó. Không chép đoạn mô tả nào vào repo. Mỗi dòng có `source_uuid` và `source_offset` để tra lại đúng người trong bộ gốc.

## Phường, xã

Lấy từ vietnamese-provinces-database của ThangLeQuoc, bản v5.2.0 (commit `62b1abdfe39625289c37a58ef6678e9db3d37f84`), tệp `json/full_json_generated_data_vn_units.json`. Bộ Nemotron chỉ ghi tỉnh và khu vực (đô thị hay nông thôn), không ghi phường. Vì vậy mỗi khách được gán một đơn vị của đúng tỉnh: người ở đô thị lấy một phường, người ở nông thôn lấy một xã, chọn cố định theo `source_uuid`. Đơn vị này không phải nơi ở trong đoạn mô tả.

Giấy phép của bộ này:

```
MIT License

Copyright (c) 2021 Thang Le Quoc

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Tỉnh trong Odoo

Cột `state_xmlid` trỏ tới tỉnh có sẵn trong module `base` của Odoo 19 (`TP Hồ Chí Minh`, `Đồng Nai`, `Tây Ninh`), ghép theo tên và đối chiếu với tệp `res.country.state.csv` trong image `odoo:19.0`.

## Số điện thoại, email, số nhà

Ba cột `phone`, `email`, `street` là chuỗi đã che (`09•• ••• •••`, `•••@•••`, `•••`). Đây không phải dữ liệu thật và cũng không phải số hay email có thể dùng được.

## Chạy lại

```
python -I -X utf8 tools/demo_data/fetch_customers.py
```

Cần Python 3.11 và kết nối mạng, không cần cài thêm gói. Script đọc từng trang 100 dòng của bộ Nemotron qua API xem trước của Hugging Face, bắt đầu từ offset 0, và dừng khi đủ 30 người: 20 ở TP.HCM, 5 ở Đồng Nai, 5 ở Tây Ninh, vùng Đông Nam Bộ, tuổi 18 đến 65. Lần chạy đã ghi tệp này quét offset 0 đến 1600 (17 trang). Chạy lại ra đúng tệp `customers.csv` đang có. File phường tải về được lưu ở thư mục tạm của máy.
