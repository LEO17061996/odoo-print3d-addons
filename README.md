# odoo-print3d-addons

Các module Odoo 19 Community cho cửa hàng bán và bảo hành máy in 3D. Mỗi module nằm trong một thư mục ở gốc repo, như cách các repo của OCA bố trí.

## Module

| Thư mục | Việc làm |
| --- | --- |
| `print3d_warranty` | Hạn bảo hành theo số sê-ri, tra số sê-ri. Phiếu tiếp nhận và sửa máy đang làm. |

## Chạy bằng Docker

```
docker compose up -d
```

Odoo chạy ở http://localhost:8070. Lần đầu vào, tạo cơ sở dữ liệu rồi cài module trong Ứng dụng (bật chế độ nhà phát triển nếu chưa thấy module).

Chạy test của một module:

```
docker compose run --rm odoo odoo -d test -i print3d_warranty --test-enable --test-tags /print3d_warranty --stop-after-init
```

Giấy phép LGPL-3, xem tệp `LICENSE`.

## Dữ liệu mẫu

Khách mẫu nằm ở `tools/demo_data/customers.csv`. Họ tên, giới, tuổi, nghề và tỉnh lấy từ bộ Nemotron-Personas-Vietnam của NVIDIA (CC BY 4.0, https://huggingface.co/datasets/nvidia/Nemotron-Personas-Vietnam). Phường, xã lấy từ bộ vietnamese-provinces-database của ThangLeQuoc (MIT). Số điện thoại, email và số nhà đã được che. Nguồn đầy đủ, giấy phép và cách chạy lại script ở `tools/demo_data/NGUON.md`.
