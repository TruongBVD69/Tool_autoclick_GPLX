# Auto Next Page

Ứng dụng Windows cho 1–4 học viên EcoTek. App dùng Playwright để mở từng phiên Chromium riêng, quét khóa học, theo dõi bộ đếm và bấm nút `Trang sau` trên trang.

## Cài đặt

Mở `AutoNextPageSetup.exe` để cài trên Windows 64-bit. Bản cài đã kèm Chromium và mở thẳng giao diện học viên.

Nếu chạy giao diện học viên từ mã nguồn, dùng Python có Tkinter và chạy:

```powershell
cd D:\work\Git\Tool_autoclick_GPLX\auto-next-page
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-release.txt
python -m playwright install --no-shell chromium
```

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

Chế độ nhiều học viên dùng lại cách đọc phản hồi countdown và `data-end-time` của bản cũ. Mỗi phiên chỉ nhận dữ liệu của bài đang mở trong cửa sổ của học viên đó.

Khung học viên hiển thị tổng giờ theo dữ liệu khóa học, số bài hoàn thành trên tổng số bài và thời gian hôm nay trên giới hạn 10 giờ. Thời gian hôm nay được tính từ số giây bộ đếm đã giảm trong lúc app theo dõi, lưu theo tài khoản và tự về 0 khi sang ngày mới. Khi đủ 10 giờ theo số liệu này, app dừng tự chuyển bài cho học viên đó.

Khi học viên đang mở bài, khung của người đó hiển thị tên khóa, tên bài và thời gian còn lại theo bộ đếm của cửa sổ Chromium tương ứng.

Nút `Quét khóa học` trong từng khung dùng lại phiên EcoTek của học viên để làm mới danh sách. Sau khi quét thành công, app tiếp tục từ bài chưa hoàn thành đầu tiên theo danh sách mới. Nếu app đang tạm dừng, bài được mở khi bấm `Tiếp tục`.

Sau mỗi lần đăng nhập thành công, app quét danh sách khóa một lần và đọc tiến độ của từng khóa, từng bài. Mục `Thông tin khóa học` thu gọn bài học khi mở. Bấm dấu `+` cạnh khóa để xem các bài. App hiển thị `0%` khi EcoTek báo chưa bắt đầu hoặc trả về giá trị 0, và `—` khi không có dữ liệu. Kết quả đã lưu tự nạp lại khi mở app.

`Lưu thông tin` và `Chạy` lưu số học viên, tài khoản và mật khẩu để nạp lại lần sau. Windows DPAPI mã hóa dữ liệu trong `%LOCALAPPDATA%\AutoNextPage\students.dpapi` theo tài khoản Windows hiện tại. Nút `Xóa thông tin` trên đầu mỗi khung xóa cả tài khoản, mật khẩu, khóa học, bài học và tiến độ đã lưu của học viên đó.

## Chế độ cũ trong mã nguồn

Các mục dưới đây dùng cho chế độ cũ chạy từ mã nguồn. Cài `requirements.txt` để dùng các chế độ này.

Để mở giao diện theo dõi bài học cũ:

```powershell
python src\main.py --legacy-gui
```

Trong giao diện:

1. Chọn hoặc tạo `Profile`.
2. Nhập `Đường dẫn web`, thường là `https://daotaoltx.eco-tek.com.vn/`.
3. Giữ `Selector nút` là `#next-slide-button` nếu web chưa đổi.
4. Bấm `Bắt đầu / Tạm dừng`.
5. Đăng nhập hoặc mở bài học trong cửa sổ Chromium Playwright.
6. Bấm `Kiểm tra selector` để xác nhận app tìm được nút `Trang sau`.
7. Bấm `Quét khóa học` để app đọc danh sách khóa/bài từ web đang đăng nhập.
8. Bấm `Mở bài cần học` để tự mở bài đầu tiên chưa đạt 100%.

`Chạy thử không click` dùng để kiểm tra timer và selector mà tuyệt đối không bấm nút.

## Quét Khóa Và Bài Học

Khi bấm `Quét khóa học`, app sẽ dùng chính Chromium Playwright đang đăng nhập để mở:

```text
https://daotaoltx.eco-tek.com.vn/slides/all?my=1
```

Sau đó app vào từng khóa để đọc danh sách bài. Kết quả hiện trong bảng `Khóa học và bài học`, gồm:

- Tên khóa và tên bài.
- Tiến trình `%`.
- Bài đã xong/chưa xong.
- Thời gian hoàn thành khóa nếu web hiển thị.
- Tổng số bài đã xong.
- Thời lượng phiên app hôm nay so với giới hạn 10 giờ.

Kết quả quét được lưu tại:

```text
%LOCALAPPDATA%\AutoNextPage\logs\catalog\latest.json
```

Checkbox `Tự chuyển sang khóa/bài chưa xong` dùng catalog đã quét. Khi timer về 0 mà nút `Trang sau` không còn khả dụng, app sẽ mở bài/khóa chưa hoàn thành tiếp theo thay vì click tọa độ.

## Nút Autoclick Tọa Độ

Bấm `Thêm nút`, nhập:

- `periodic`: click định kỳ theo số giây đã nhập, dùng để giữ phiên/tránh sleep.
- `timer_zero`: click tọa độ khi timer về 0, chỉ dùng khi thật sự cần nút phụ theo tọa độ.

Sau đó app sẽ cho chọn tọa độ bằng một lần click chuột trái trên overlay chụp màn hình. Có thể dùng `Test nút` hoặc `Test tất cả` để kiểm tra.

## Profile Và Lịch Sử

- Khi chạy từ mã nguồn hoặc bản portable, `profiles/`, `config.json` và `.browser-profile/` nằm cạnh ứng dụng.
- Bản cài Windows lưu `profiles/`, `config.json` và `.browser-profile/` trong `%LOCALAPPDATA%\AutoNextPage`.
- Mọi bản chạy ghi lịch sử vào `%LOCALAPPDATA%\AutoNextPage\logs\session-history.jsonl` và dữ liệu gỡ lỗi countdown vào thư mục `browser-debug` bên trong `logs` khi bật `Ghi debug`.

Khi mở app GUI, app tự:

- Nạp lại `logs/catalog/latest.json` nếu có để hiện ngay danh sách khóa/bài cũ.
- Nạp lại `logs/browser-state.json` để lấy URL cuối cùng.
- Mở Chromium Playwright bằng `.browser-profile/` đã lưu đăng nhập.
- Vào lại URL cuối cùng nếu có, nếu không thì dùng URL trong profile.

Sau khi timer về 0 và app chuyển bài bằng `Trang sau`, app tự quét lại catalog bằng tab phụ để bảng tiến trình cập nhật. Tab học chính không bị dùng để quét danh sách khóa.

## CLI Browser

```powershell
python src\main.py --mode browser --url "https://daotaoltx.eco-tek.com.vn/" --debug
```

Chạy thử:

```powershell
python src\main.py --mode browser --url "https://daotaoltx.eco-tek.com.vn/" --dry-run --debug
```

Tự mở Chromium rồi bạn tự vào bài:

```powershell
python src\main.py --mode browser --manual
```

## Chế Độ OCR Cũ

Chỉ dùng khi cần quay lại phương án chụp màn hình:

```powershell
python src\main.py --cli --calibrate --tesseract-cmd "C:\Program Files\Tesseract-OCR\tesseract.exe"
python src\main.py --cli --debug --dry-run
```

## Chạy Test

```powershell
python -m pytest
```

## Build Portable

Môi trường Python dùng để build cần có Tkinter và Tcl/Tk. Cài `requirements-release.txt` trước khi chạy script.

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
release\installer\AutoNextPageSetup.exe
```

- Build mặc định tải Chromium vào `ms-playwright` cạnh file `.exe`. Giữ thư mục này cùng file `.exe` khi chép bản portable sang máy khác.
- Chạy `build_installer.ps1 -SkipPortableBuild` để đóng gói bản portable mới nhất đã build.
- Cả hai script nhận `-ReleaseRoot` để ghi sang thư mục khác. Dùng cùng một đường dẫn khi build installer với `-SkipPortableBuild`.
