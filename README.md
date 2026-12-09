# odoo-print3d-addons

Module Odoo 19 Community cho cửa hàng bán và sửa máy in 3D. Mỗi module nằm trong một thư mục ở gốc repo, như cách các repo của OCA bố trí. Hiện có một module: `print3d_warranty`.

## Bài toán

Cửa hàng bán máy in 3D (FDM và resin) và nhận bảo hành tại quầy. Khách mang máy đến, nhân viên phải biết ngay máy còn bảo hành không, linh kiện nào còn được miễn phí, máy có đổi mới được không, và cuối tháng chủ cửa hàng cần biết máy nào hỏng nhiều, hỏng kiểu gì, sửa mất mấy ngày. Odoo có sẵn phần sửa chữa nhưng không có bảo hành theo số sê-ri. Module này thêm phần đó và bám sát luồng của `repair`, `stock` và `sale` thay vì làm riêng.

## Tính năng của `print3d_warranty`

Tra cứu và tiếp nhận
- Hạn bảo hành theo số sê-ri, tính từ ngày giao máy cho khách. Mỗi sản phẩm đặt số tháng bảo hành và số ngày được đổi máy mới; linh kiện có thời hạn riêng.
- Màn hình "Tra số sê-ri": khách, đơn bán, ngày giao, ngày hết bảo hành, số ngày còn lại, hạn đổi máy.
- Lệnh sửa chữa có phần tiếp nhận (ngày nhận, nơi nhận, hẹn trả, tem bảo hành, mã lỗi, phụ kiện kèm theo, tình trạng bên ngoài) và in phiếu tiếp nhận ra PDF. Danh sách lệnh sửa chữa tìm được theo số sê-ri và xếp theo ngày nhận mới nhất trước; lệnh thiếu máy hoặc khách thì chưa xác nhận được.

Kết luận bảo hành và tiền
- Hệ thống gợi ý "Bảo hành", "Ngoài bảo hành" hoặc "Từ chối bảo hành" theo hạn của số sê-ri và tem bảo hành. Nhân viên chốt kết luận trùng gợi ý; quản lý được chốt khác gợi ý, kèm lý do từ chối.
- Báo giá sửa chữa tự đặt giá từng dòng linh kiện: dòng còn bảo hành giá 0, dòng còn lại lấy giá bán. Đổi kết luận, tem hay số sê-ri thì giá đặt lại.

Gửi hãng và đổi máy mới
- Ghi ngày gửi, mã hồ sơ và ngày hãng trả. Quá 30 ngày chưa trả thì form hiện cảnh báo; có bộ lọc "Đang ở hãng", "Hãng trả trễ". Máy còn ở hãng thì chưa kết thúc sửa chữa được.
- Máy còn trong hạn đổi và có kết luận "Bảo hành": quản lý bấm "Đổi máy mới", chọn số sê-ri còn trống cùng model. Module tạo một phiếu nhập máy lỗi và một lệnh giao máy mới; lệnh giao chỉ xác nhận được với đúng số sê-ri đã chọn. Máy mới giữ hạn bảo hành của máy cũ.

Nhóm lỗi và báo cáo
- Mỗi lệnh sửa chữa có "Nhóm lỗi" (tắc đầu in, bàn nhiệt, bo mạch, màn hình, cơ khí, cảm biến, phần mềm, khác). Quản lý thêm, sửa, lưu trữ nhóm lỗi trong Cấu hình. Phải chọn nhóm lỗi trước khi kết thúc sửa chữa: form hiện dải nhắc khi lệnh đang sửa, còn việc chặn nằm ở bước Kết thúc, trên server, nên áp cả khi kết thúc bằng API hay nhập tệp. Lưu lệnh đang sửa thì chưa cần nhóm lỗi, để thợ ghi linh kiện ngay khi mở máy.
- Lệnh sửa chữa lưu ngày trả máy và số ngày xử lý (ngày trả trừ ngày nhận), đánh dấu "Trễ hẹn" khi quá hẹn mà chưa xong và "Trả trễ" khi trả sau hẹn.
- Menu Báo cáo, dành cho quản lý, dùng pivot và biểu đồ có sẵn của Odoo:
  - "Lệnh sửa chữa": số lệnh và số ngày xử lý trung bình theo model máy và kết luận; nhóm thêm theo nhóm lỗi, tháng nhận. Mở sẵn với bộ lọc đã sửa xong, vì lệnh chưa xong chưa có số ngày xử lý.
  - "Linh kiện đã thay": số lượng và tiền theo linh kiện, model máy, bảo hành hay khách trả, tháng trả máy. Tiền lấy theo dòng báo giá, sau chiết khấu, nên chưa phải tiền đã thu.
- Bảng "Bảo hành" trong Báo cáo tổng quan (module `spreadsheet_dashboard` của Odoo), nhân viên bảo hành cũng xem được nên không có tiền. Bốn ô số: lệnh đang mở, lệnh trễ hẹn, lệnh đang ở hãng và số ngày xử lý trung bình; biểu đồ số lệnh theo tháng nhận máy; nhóm lỗi gặp nhiều nhất; linh kiện thay nhiều nhất theo số lượng; danh sách lệnh trễ hẹn. Bộ lọc thời gian mở sẵn "năm nay", gồm tháng đang chạy (mốc "12 tháng qua" của Odoo bỏ tháng hiện tại); bấm mũi tên lùi để xem năm trước. Bộ lọc áp cho biểu đồ, nhóm lỗi, linh kiện và số ngày xử lý, biểu đồ và nhóm lỗi không tính lệnh đã hủy; bốn ô số lệnh và danh sách trễ hẹn là số tại thời điểm xem. Khi chưa có lệnh sửa chữa nào, bảng hiện số liệu mẫu.

## Ảnh màn hình

Chụp từ dữ liệu mẫu, giao diện tiếng Việt.

Tra số sê-ri:

![Tra số sê-ri](docs/images/01-tra-so-seri.png)

Lệnh sửa chữa đã xong, có kết luận bảo hành, nhóm lỗi, ngày trả máy và số ngày xử lý:

![Lệnh sửa chữa](docs/images/02-lenh-sua-chua.png)

Báo giá sửa chữa, linh kiện còn bảo hành giá 0 đồng:

![Báo giá](docs/images/03-bao-gia.png)

Phiếu tiếp nhận in cho khách:

![Phiếu tiếp nhận](docs/images/04-phieu-tiep-nhan.png)

Lệnh sửa chữa đã đổi máy mới, có số sê-ri máy đổi:

![Đổi máy mới](docs/images/05-doi-may.png)

Báo cáo lệnh sửa chữa:

![Báo cáo lệnh sửa chữa](docs/images/06-bao-cao-lenh-sua-chua.png)

Báo cáo linh kiện đã thay:

![Báo cáo linh kiện](docs/images/07-bao-cao-linh-kien.png)

Bảng Bảo hành trong Báo cáo tổng quan:

![Bảng Bảo hành](docs/images/08-bang-bao-hanh.png)

## Chạy bằng Docker

```
docker compose up -d
```

Odoo chạy ở http://localhost:8070. Tạo cơ sở dữ liệu rồi cài module trong Ứng dụng (bật chế độ nhà phát triển nếu chưa thấy module).

Để có sẵn dữ liệu mẫu và giao diện tiếng Việt, cài bằng dòng lệnh rồi mở http://localhost:8070/web/login?db=demo:

```
docker compose run --rm odoo odoo -d demo -i print3d_warranty --with-demo --load-language vi_VN --stop-after-init
docker compose up -d
```

Tài khoản `admin`, mật khẩu `admin`, chỉ dùng ở máy này. Dữ liệu mẫu còn tạo hai tài khoản dùng thử trong công ty mẫu, đã đặt tiếng Việt: `nhanvien` (nhóm nhân viên bảo hành) và `quanly` (nhóm quản lý bảo hành), mật khẩu trùng tên đăng nhập. Hai tài khoản này cũng chỉ dùng ở máy này, không đưa lên máy chủ thật. Với dòng lệnh trên, `admin` vào thẳng công ty "Cửa hàng máy in 3D Thủ Đức" và đã ở tiếng Việt, không cần đổi gì. Muốn xem công ty khác thì chọn ở góc phải trên.

Chạy test (175 test, chạy được cả có và không dữ liệu mẫu):

```
docker compose run --rm odoo odoo -d test -i print3d_warranty --test-enable --test-tags /print3d_warranty --stop-after-init
docker compose run --rm odoo odoo -d test_demo -i print3d_warranty --with-demo --test-enable --test-tags /print3d_warranty --stop-after-init
```

Khi chạy bằng Docker, in phiếu ra PDF cần đặt địa chỉ mà trình in trong container vào được. Cổng 8070 chỉ có ở máy chủ, trong container Odoo nghe ở 8069, nên đặt tham số hệ thống `report.url` (Cài đặt > Kỹ thuật > Tham số hệ thống) thành `http://localhost:8069`. Không đặt thì PDF mất bảng và định dạng. Dữ liệu mẫu đã đặt sẵn tham số này.

## Phân quyền

Module ẩn ứng dụng "Sửa chữa" gốc của Odoo khỏi menu, vì "Bảo hành" đã có màn hình lệnh sửa chữa, báo cáo và sản phẩm cho việc này. Ứng dụng gốc chỉ hiện khi bật chế độ nhà phát triển. Menu Ứng dụng chỉ hiện với quản trị: Odoo Community liệt kê ở đó cả các app Enterprise, là bản trả phí và chỉ có nút "Nâng cấp".

Có hai nhóm trong mục "Bảo hành" của người dùng.

Nhân viên bảo hành tạo và sửa lệnh sửa chữa, ghi tiếp nhận, chọn nhóm lỗi, chốt kết luận trùng với gợi ý, ghi ngày gửi hãng và mã hồ sơ, xem phiếu kho đổi máy. Nhân viên xem và sửa được mọi báo giá sửa chữa vì người nhận máy và thợ làm chung một phiếu. Nhân viên không thấy menu Báo cáo và Cấu hình. Nhân viên chỉ xoá được lệnh sửa chữa còn ở trạng thái Mới; lệnh khác thì bấm "Hủy Sửa chữa". Nhân viên không đổi được số sê-ri của máy đã giao.

Quản lý bảo hành làm được mọi việc trên, và chốt kết luận khác gợi ý, thêm phụ kiện, lý do từ chối và nhóm lỗi, sửa thông tin bảo hành của số sê-ri, đổi máy mới, đặt thời hạn bảo hành trên sản phẩm, xem hai báo cáo. Báo cáo linh kiện theo công ty như lệnh sửa chữa.

Giá của dòng linh kiện trên báo giá nháp đi theo kết luận. Mỗi lần độ bảo hành của dòng đổi (đổi kết luận, tem, số sê-ri, ngày nhận, thời hạn bảo hành của sản phẩm, thêm dòng) giá được đặt lại, nên giá người bán đã sửa tay trên dòng đó sẽ mất. Ô "Đang được bảo hành" của Odoo không dùng và không tích được; kết luận bảo hành thay cho nó. Lệnh đã xong hoặc đã hủy không bị tính lại khi quản lý sửa số sê-ri hay sản phẩm.

## Giới hạn đã biết

- Khách trả lại máy mới sau khi đổi (phiếu trả hàng) chưa được xử lý. Phiếu trả không mang liên kết đổi máy, lệnh sửa chữa vẫn tính là đã đổi và hạn của máy cũ vẫn nằm trên máy mới.
- Ngày trả máy chỉ ghi khi lệnh chuyển sang xong, không sửa tay được. Lệnh đã xong không mở lại được trong `repair` của Odoo 19.
- Báo cáo linh kiện tính tiền theo dòng báo giá sau chiết khấu, một tiền tệ của công ty; không đối chiếu với hoá đơn hay thanh toán.
- Một số chữ do `repair` và `stock` của Odoo sinh ra vẫn là tiếng Anh hoặc viết hoa mỗi chữ, ví dụ "Missing required fields" và "Lỗi Truy Cập". Module chỉ dịch chữ của mình.
- Nút "Xác nhận sửa chữa" trên form chặn lệnh thiếu máy hoặc khách, nhưng gọi `action_validate` qua API thì không chặn, vì bộ test có ca tạo lệnh không khách rồi xác nhận.
- Chỉ thử trên Odoo 19 Community.

## Dữ liệu mẫu

Máy, đơn bán và lệnh sửa chữa mẫu đứng tên hai tài khoản `nhanvien` và `quanly`. Ba tài khoản `nhanvien`, `quanly` và `admin` (đổi tên thành "Quản trị viên") vào thẳng màn Lệnh sửa chữa. Đơn bán máy mang ngày giao máy, báo giá sửa chữa mang ngày nhận máy, báo giá của lệnh đã xong đã thành đơn bán. Odoo mẫu kèm nhiều kênh Thảo luận tiếng Anh; khi có dữ liệu mẫu, module giữ một kênh "chung" chỉ có một tin chào tiếng Việt và lưu trữ các kênh còn lại. Odoo tự thêm lại người dùng mẫu Marc Demo vào kênh mỗi khi nâng cấp module, nên cài mới là cách có kênh sạch.

Dữ liệu mẫu nằm trong công ty riêng "Cửa hàng máy in 3D Thủ Đức", tiền đồng, kho riêng, vì công ty mẫu của Odoo là công ty Mỹ dùng USD và đã có bút toán nên không đổi tiền được. Gồm 4 model máy, 13 linh kiện, 30 khách mẫu, khoảng 35 lệnh sửa chữa trải 6 tháng tính lùi từ ngày cài (phần lớn đã xong, vài lệnh đang làm, trễ hẹn, hủy, gửi hãng, đổi máy). Giá máy và linh kiện là giá minh hoạ, không phải giá bán thật. Tên linh kiện và thời hạn từng bộ phận theo chính sách công khai của hãng.

Khách mẫu nằm ở `tools/demo_data/customers.csv`. Họ tên, giới, tuổi, nghề và tỉnh lấy từ bộ Nemotron-Personas-Vietnam của NVIDIA (CC BY 4.0, https://huggingface.co/datasets/nvidia/Nemotron-Personas-Vietnam). Phường, xã lấy từ bộ vietnamese-provinces-database của ThangLeQuoc (MIT). Số điện thoại, email và số nhà đã được che. Nguồn đầy đủ, giấy phép và cách chạy lại script ở `tools/demo_data/NGUON.md`.

## Giấy phép

LGPL-3, xem tệp `LICENSE`.
