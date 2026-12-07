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

Lấy từ vietnamese-provinces-database của ThangLeQuoc, bản v5.2.0 (commit `62b1abdfe39625289c37a58ef6678e9db3d37f84`), tệp `json/full_json_generated_data_vn_units.json`. Mỗi khách được gán một phường hoặc xã của đúng tỉnh, chọn cố định theo `source_uuid`, nên không phải nơi ở trong đoạn mô tả. Tên đơn vị trong cột `ward` giữ như bộ này ghi, nên có cả xã.

```
MIT License

Copyright (c) 2021 Thang Le Quoc
```

Toàn văn giấy phép: https://github.com/ThangLeQuoc/vietnamese-provinces-database/blob/62b1abdfe39625289c37a58ef6678e9db3d37f84/LICENSE

## Tỉnh trong Odoo

Cột `state_xmlid` trỏ tới tỉnh có sẵn trong module `base` của Odoo 19 (`TP Hồ Chí Minh`, `Đồng Nai`, `Tây Ninh`), ghép theo tên và đối chiếu với tệp `res.country.state.csv` trong image `odoo:19.0`.

## Số điện thoại, email, số nhà

Ba cột `phone`, `email`, `street` là chuỗi đã che (`09•• ••• •••`, `•••@•••`, `•••`). Đây không phải dữ liệu thật và cũng không phải số hay email có thể dùng được.

## Chạy lại

```
python -I -X utf8 tools/demo_data/fetch_customers.py
```

Cần Python 3.11 và kết nối mạng, không cần cài thêm gói. Script đọc từng trang 100 dòng của bộ Nemotron qua API xem trước của Hugging Face, bắt đầu từ offset 0, và dừng khi đủ 30 người: 20 ở TP.HCM, 5 ở Đồng Nai, 5 ở Tây Ninh, vùng Đông Nam Bộ, tuổi 18 đến 65. Lần chạy đã ghi tệp này quét offset 0 đến 1600 (17 trang). Chạy lại ra đúng tệp `customers.csv` đang có. Script tự kiểm mỗi tên có nguyên văn trong đoạn mô tả của người đó, và danh sách có cả nam lẫn nữ. File phường tải về được lưu ở thư mục tạm của máy.
