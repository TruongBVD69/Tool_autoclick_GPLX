# Auto Next Page

Ứng dụng Python cho Windows, dùng Playwright để theo dõi timer của trang học và tự bấm nút `Trang sau` khi timer thật sự về `0 giờ, 0 phút, 0 giây`.

Luồng chính hiện tại là **Trình duyệt mặc định**. Phần OCR/OpenCV/PyAutoGUI cũ vẫn còn cho chế độ CLI, nhưng giao diện chính không còn dùng xử lý ảnh.

## Tính năng chính

- GUI bằng `tkinter`, mặc định chạy browser mode.
- Đọc timer từ API countdown mà trang web tự gọi.
- Click nút `Trang sau` bằng selector Playwright, mặc định `#next-slide-button`.
- Tự nhận diện tab bài học khi mở nhiều tab theo domain/pattern đã cấu hình.
- Auto resume khi reload hoặc mất mạng: app tiếp tục nghe API countdown và bám lại tab phù hợp.
- Lưu profile riêng cho từng website/bộ học trong thư mục `profiles/`.
- Xuất/nhập profile JSON để chuyển sang máy khác.
- Lưu lịch sử phiên, timer và lần click vào `logs/session-history.jsonl`.
- Kiểm tra selector nút trước khi click; nếu không click được sẽ báo lỗi rõ trong log.
- Bộ lọc an toàn tùy chọn: chỉ click khi API và DOM cùng xác nhận timer.
- Nút autoclick tọa độ định kỳ để giữ phiên hoặc tránh sleep màn hình.
- Quét danh sách khóa học của tài khoản, từng bài trong khóa, tiến trình bài, khóa đã hoàn thành và thời gian hoàn thành hiển thị trên web.
- Mở bài/khóa chưa hoàn thành tiếp theo; khi hết nút `Trang sau`, app có thể tự chuyển sang khóa/bài chưa xong trong catalog đã quét.
- Hiển thị giới hạn 10 giờ/ngày theo thời lượng phiên app ghi nhận trong ngày.
- Chế độ chạy thử không click, chạy ẩn, ghi debug, hiện/ẩn log.
- PyAutoGUI fail-safe cho các nút tọa độ: đưa chuột vào góc trên bên trái để dừng khẩn cấp.

Tool không tua video, không sửa JavaScript trang, không gửi request giả và không can thiệp tiến trình học. Browser mode chỉ quan sát dữ liệu trang tự tải và click nút thật trên giao diện.

## Cài đặt

```powershell
cd D:\work\Git\Tool_autoclick_GPLX\auto-next-page
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
```

Nếu muốn dùng lại chế độ OCR cũ, cài thêm Tesseract OCR tại:

https://github.com/UB-Mannheim/tesseract/wiki

Đường dẫn thường gặp:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

## Chạy app

```powershell
python src\main.py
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

Môi trường Python dùng để build cần có `tkinter` và Tcl/Tk. Cài các thư viện trong `requirements.txt` trước khi chạy script.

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
