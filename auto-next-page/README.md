# Auto Next Page

Ứng dụng Windows cho 1–4 học viên EcoTek. App dùng Playwright để mở từng phiên Chromium riêng, quét khóa học, theo dõi bộ đếm và bấm nút `Trang sau` trên trang.

## Cài đặt

Mở `AutoNextPageSetup-<version>.exe` để cài trên Windows 64-bit. Bản cài đã kèm Chromium và mở thẳng giao diện học viên.

Nếu chạy giao diện học viên từ mã nguồn, dùng Python có Tkinter và chạy:

```powershell
cd D:\work\Git\Tool_autoclick_GPLX\auto-next-page
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install --no-shell chromium
```

### Cập nhật qua OTA

Từ bản 2.2.0, app kiểm tra OTA khi mở. Nếu máy chưa có khóa, dùng **Nhập khóa OTA** ở thanh dưới. App lưu khóa bằng Windows DPAPI tại `%LOCALAPPDATA%\AutoNextPage\ota-key.dpapi` theo tài khoản Windows. Tiến trình có thể nhận khóa qua biến môi trường `AUTONEXTPAGE_OTA_API_KEY`. App gửi khóa qua header `X-API-Key` tới máy chủ cập nhật.

App kiểm tra kênh `stable` cho `AutoNextPage` trên Windows. Chọn **Không** để tiếp tục dùng bản hiện tại. Chọn **Có** để tải với thanh tiến độ và nút **Xem chi tiết phiên bản**, lấy nội dung từ trường `body`. Sau khi xác minh kích thước và SHA-256, app chạy bộ cài và tự đóng. Windows có thể hỏi quyền quản trị. Bộ cài mở phiên bản mới khi hoàn tất, rồi app mới xóa bộ cài đã tải. Dữ liệu học viên vẫn nằm tại `%LOCALAPPDATA%\AutoNextPage\students.dpapi`.

Khi phát hành, tăng `APP_VERSION` trong `src/app_version.py`, chạy `tools/build_installer.ps1` và đăng file `AutoNextPageSetup-<version>.exe` lên website với app `AutoNextPage`, platform `windows`, channel `stable` và version khớp bộ cài. Định dạng phiên bản OTA là các phần số như `2.1.1`. Website phải cung cấp trường `digest` có dạng `sha256:...` trong metadata. API hiện dùng khóa xác thực cho cả các thao tác phát hành. Khi triển khai cho người dùng khác, cấp quyền tải riêng trên máy chủ trước khi phân phối khóa.

## Chạy app

```powershell
python src\main.py
```

App mở ở chế độ cửa sổ phóng to, vẫn hiển thị thanh tiêu đề và thanh tác vụ Windows. App xếp hai khung học viên mỗi hàng. Bấm `Toàn màn hình` để chuyển chế độ hoặc nhấn `Esc` để rời chế độ toàn màn hình. Chọn từ 1 đến 4 học viên, nhập thông tin rồi bấm `Chạy` để đăng nhập EcoTek trong một phiên Chromium riêng cho từng người.

Khi chạy từ hai học viên trở lên, app thu nhỏ và xếp các cửa sổ Chromium theo lưới 2×2 trong vùng làm việc của màn hình. Thứ tự là trên trái, trên phải, dưới trái, dưới phải.

Ba nút `Chạy`, `Tạm dừng` và `Thoát` nằm giữa thanh trên. Khi mở bài, app chờ EcoTek trả dữ liệu thời gian rồi xác nhận bộ đếm về 0 hai lần liên tiếp mới bấm `Trang sau`. `Tạm dừng` ngừng kiểm tra bộ đếm và bấm chuyển trang cho tất cả học viên. Bấm `Tiếp tục` trên cùng nút để theo dõi lại.

Windows giữ máy và màn hình thức trong khi các phiên Chromium của app còn chạy. App trả lại chế độ ngủ theo cài đặt Windows khi các phiên kết thúc hoặc bạn thoát app.

Sau khi quét, app mở bài đầu tiên chưa hoàn thành theo thứ tự khóa và bài trên EcoTek. Với mỗi bài đang mở, app giữ nguyên trang nếu bộ đếm hiện `NaN` hoặc số 0 trong lúc tải. Bài đã xác nhận 100% có thể chuyển tiếp khi EcoTek trả thời gian hợp lệ bằng 0. Với bài chưa hoàn thành, app chờ bộ đếm chạy rồi giảm về 0. Nếu đã hết thời gian và trang thiếu nút `Trang sau`, app tìm bài chưa hoàn thành tiếp theo trong danh sách, kể cả ở khóa khác.

Khi chuyển sang bài khác, app đọc lại riêng khóa vừa học và lưu tiến độ khóa và bài theo EcoTek. Việc bộ đếm về 0 hoặc chuyển trang không tự đổi tiến độ thành 100%.

Khi mở bài, app cuộn để đưa bộ đếm về giữa cửa sổ. Nếu nút `Trang sau` chưa bấm được hoặc EcoTek chưa chuyển trang sau khi bấm, trạng thái bên dưới tên học viên sẽ hiển thị bước đang chờ.

App đọc phản hồi countdown và dữ liệu thời gian trên trang học. Mỗi phiên chỉ nhận dữ liệu của bài đang mở trong cửa sổ của học viên đó.

Khung học viên hiển thị tổng giờ theo dữ liệu khóa học, số bài hoàn thành trên tổng số bài và thời gian hôm nay trên giới hạn 10 giờ. App tính thời gian hôm nay từ số giây bộ đếm đã giảm trong lúc theo dõi. Khi bấm **Thoát** hoặc đóng cửa sổ bằng **X**, app lưu thời gian theo từng tài khoản trước khi đóng. Mở lại trong cùng ngày sẽ tính tiếp từ số đã lưu. Sang ngày mới, bộ đếm thời gian học trong ngày bắt đầu từ 0. Khi đủ 10 giờ theo số liệu này, app dừng tự chuyển bài cho học viên đó.

Khi học viên đang mở bài, khung của người đó hiển thị tên khóa, tên bài và thời gian còn lại theo bộ đếm của cửa sổ Chromium tương ứng.

Nút `Quét khóa học` trong từng khung dùng lại phiên EcoTek của học viên để làm mới danh sách. Sau khi quét thành công, app tiếp tục từ bài chưa hoàn thành đầu tiên theo danh sách mới. Nếu app đang tạm dừng, bài được mở khi bấm `Tiếp tục`.

Sau mỗi lần đăng nhập thành công, app quét danh sách khóa một lần và đọc tiến độ của từng khóa, từng bài. Mục `Thông tin khóa học` thu gọn bài học khi mở. Bấm dấu `+` cạnh khóa để xem các bài. App hiển thị `0%` khi EcoTek báo chưa bắt đầu hoặc trả về giá trị 0, và `—` khi không có dữ liệu. Kết quả đã lưu tự nạp lại khi mở app.

`Lưu thông tin` và `Chạy` lưu số học viên, tài khoản và mật khẩu để nạp lại lần sau. Windows DPAPI mã hóa dữ liệu trong `%LOCALAPPDATA%\AutoNextPage\students.dpapi` theo tài khoản Windows hiện tại. Nút `Xóa thông tin` trên đầu mỗi khung xóa cả tài khoản, mật khẩu, khóa học, bài học và tiến độ đã lưu của học viên đó.

## Chạy Test

```powershell
python -m pip install pytest
python -m pytest
```

## Build Portable

Môi trường Python dùng để build cần có Tkinter và Tcl/Tk. Cài `requirements.txt` trước khi chạy script.

```powershell
cd D:\work\Git\Tool_autoclick_GPLX\auto-next-page
.\tools\build_portable.ps1
```

Kết quả:

```text
release\AutoNextPage-<thoi-diem-build>\AutoNextPage.exe
```

## Build Installer Inno Setup

Cài Inno Setup rồi chạy:

```powershell
.\tools\build_installer.ps1
```

Kết quả:

```text
release\installer\AutoNextPageSetup-<version>.exe
```

- Build mặc định tải Chromium vào `ms-playwright` cạnh file `.exe`. Giữ thư mục này cùng file `.exe` khi chép bản portable sang máy khác.
- Chạy `build_installer.ps1 -SkipPortableBuild` để đóng gói bản portable mới nhất đã build.
- Cả hai script nhận `-ReleaseRoot` để ghi sang thư mục khác. Dùng cùng một đường dẫn khi build installer với `-SkipPortableBuild`.
