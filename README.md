# odoo-print3d-addons

Các module Odoo 19 Community cho cửa hàng bán và bảo hành máy in 3D. Mỗi module nằm trong một thư mục ở gốc repo, như cách các repo của OCA bố trí.

## Module

| Thư mục | Việc làm |
| --- | --- |
| `print3d_warranty` | Xong: hạn bảo hành theo số sê-ri, tra số sê-ri, phiếu tiếp nhận máy, kết luận bảo hành, tính tiền từng linh kiện, in phiếu tiếp nhận, theo dõi gửi hãng, đổi máy mới. |

## Chạy bằng Docker

```
docker compose up -d
```

Odoo chạy ở http://localhost:8070. Lần đầu vào, tạo cơ sở dữ liệu rồi cài module trong Ứng dụng (bật chế độ nhà phát triển nếu chưa thấy module).

Chạy test của một module:

```
docker compose run --rm odoo odoo -d test -i print3d_warranty --test-enable --test-tags /print3d_warranty --stop-after-init
```

Khi chạy bằng Docker, in phiếu ra PDF cần đặt địa chỉ mà trình in trong container vào được. Cổng 8070 chỉ có ở máy chủ, trong container Odoo nghe ở 8069, nên đặt tham số hệ thống `report.url` (Cài đặt > Kỹ thuật > Tham số hệ thống) thành `http://localhost:8069`. Không đặt thì PDF mất bảng và định dạng. Dữ liệu mẫu đã đặt sẵn tham số này.

Giấy phép LGPL-3, xem tệp `LICENSE`.

## Dữ liệu mẫu

Khách mẫu nằm ở `tools/demo_data/customers.csv`. Họ tên, giới, tuổi, nghề và tỉnh lấy từ bộ Nemotron-Personas-Vietnam của NVIDIA (CC BY 4.0, https://huggingface.co/datasets/nvidia/Nemotron-Personas-Vietnam). Phường, xã lấy từ bộ vietnamese-provinces-database của ThangLeQuoc (MIT). Số điện thoại, email và số nhà đã được che. Nguồn đầy đủ, giấy phép và cách chạy lại script ở `tools/demo_data/NGUON.md`.

Dữ liệu mẫu của `print3d_warranty` nằm trong công ty riêng "Cửa hàng máy in 3D Thủ Đức", tiền đồng, kho riêng. Công ty mẫu của Odoo là công ty Mỹ dùng USD và đã có bút toán nên không đổi tiền được. Giá máy và linh kiện trong dữ liệu mẫu là giá minh hoạ, không phải giá bán thật. Tên linh kiện và thời hạn từng bộ phận theo chính sách công khai của hãng.

## Gửi hãng và đổi máy mới

Lỗi cửa hàng không tự sửa được thì gửi máy về hãng. Trên lệnh sửa chữa, nhóm "Gửi hãng" ghi ngày gửi, mã hồ sơ của hãng và ngày hãng trả. Máy đã gửi quá 30 ngày mà hãng chưa trả thì đầu form hiện dải cảnh báo, và danh sách có bộ lọc "Đang ở hãng", "Hãng trả trễ". Máy còn ở hãng thì chưa kết thúc sửa chữa được. Gửi hãng không phụ thuộc kết luận bảo hành, máy ngoài bảo hành vẫn gửi được.

Máy bán chưa quá số ngày được đổi và có kết luận "Bảo hành" thì quản lý bấm "Đổi máy mới" trên lệnh sửa chữa, chọn một số sê-ri cùng model đang còn trống trong kho của công ty (chưa bán, chưa giữ chỗ cho đơn khác, chưa là máy đổi của lệnh khác). Module tạo hai phiếu kho ở trạng thái sẵn sàng, một phiếu nhập kho máy lỗi về địa điểm của lệnh sửa chữa và một lệnh giao hàng máy mới cho khách. Nhân viên kho xác nhận khi máy thật đi hoặc về; lệnh giao hàng chỉ xác nhận được với đúng số sê-ri đã chọn. Máy mới không được bảo hành lại từ đầu: khi phiếu giao xong, nó nhận khách, đơn bán, ngày bắt đầu bảo hành, số tháng và số ngày đổi của máy cũ. Huỷ cả hai phiếu kho thì lệnh sửa chữa coi như chưa đổi, quản lý đổi lại được. Một phiếu kho đã xong mà phiếu kia huỷ thì vẫn tính là đã đổi.

Giới hạn: khách trả lại máy mới sau khi đổi (phiếu trả hàng) chưa được xử lý. Phiếu trả không mang liên kết đổi máy, lệnh sửa chữa vẫn tính là đã đổi và hạn của máy cũ vẫn nằm trên máy mới.

Dữ liệu mẫu có một lệnh gửi hãng đã trả, một lệnh gửi hãng quá 30 ngày chưa trả và một lệnh đổi máy đã xong. Máy Bambu Lab A1 trong dữ liệu mẫu cho đổi trong 7 ngày để có ca đổi máy.

## Phân quyền của `print3d_warranty`

Nhân viên bảo hành xem và sửa được mọi báo giá sửa chữa (nhóm Bán hàng, tất cả tài liệu), vì người nhận máy và thợ làm chung một phiếu. Nhân viên tạo và sửa lệnh sửa chữa, ghi tiếp nhận, chốt kết luận trùng với gợi ý của hệ thống. Quản lý bảo hành chốt kết luận khác gợi ý, thêm phụ kiện và lý do từ chối, sửa thông tin bảo hành của số sê-ri, đổi máy mới. Nhân viên ghi được ngày gửi hãng và mã hồ sơ, xem được phiếu kho đổi máy. Quản lý cũng sửa được thời hạn bảo hành trên sản phẩm (Bảo hành > Cấu hình > Sản phẩm bảo hành) để đặt chính sách cho từng máy và linh kiện.

Giá của dòng linh kiện trên báo giá nháp đi theo kết luận: dòng được bảo hành giá 0, dòng không được bảo hành lấy giá bán. Mỗi lần độ bảo hành của dòng đổi (đổi kết luận, tem, số sê-ri, ngày nhận, thời hạn bảo hành của sản phẩm, thêm dòng) giá được đặt lại, nên giá người bán đã sửa tay trên dòng đó sẽ mất. Ô "Đang được bảo hành" của Odoo không dùng và không tích được; kết luận bảo hành thay cho nó. Lệnh sửa chữa đã xong hoặc đã huỷ không bị tính lại khi quản lý sửa số sê-ri hay sản phẩm. Mở lại lệnh đã huỷ về nháp thì kết luận đặt lại theo gợi ý hiện tại; ai đã chốt tay thì chốt lại.
