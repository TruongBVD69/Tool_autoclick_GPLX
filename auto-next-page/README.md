# Auto Next Page

App Python cho Windows, quan sát bộ đếm 3 vòng tròn `Giờ / Phút / Giây` trên giao diện học trực tuyến và tự click các nút đã cấu hình khi OCR đọc được `0 giờ, 0 phút, 0 giây` ít nhất 2 lần liên tiếp.

Tool chỉ chụp màn hình và click bằng PyAutoGUI. Tool không tua video, không sửa JavaScript, không gửi request giả và không can thiệp tiến trình học.

## Tính năng

- Giao diện desktop bằng `tkinter`.
- Nút chọn vùng theo dõi thời gian.
- Nút chọn vùng xác nhận giao diện đã đổi trang.
- Tạo nhiều nút auto-click, mỗi nút có tên, tọa độ, thứ tự click và event trigger.
- Trigger hiện hỗ trợ: `timer_zero`.
- OCR từng phần ba của vùng bộ đếm bằng Tesseract qua `pytesseract`.
- Tránh nhầm với thanh âm thanh `00:00/00:00` bằng cách chỉ OCR vùng bộ đếm đã chọn.
- `F8`: bắt đầu hoặc tạm dừng.
- `Esc`: thoát an toàn.
- PyAutoGUI fail-safe: đưa chuột vào góc trên bên trái để dừng khẩn cấp.
- Kiểm tra mỗi giây.
- Chỉ click sau khi nhận dạng `0,0,0` thành công ít nhất 2 lần liên tiếp.
- Sau click, khóa click 5 giây và đợi vùng giao diện thay đổi.
- OCR lỗi hoặc giá trị không hợp lệ sẽ không click và lưu ảnh vào `logs/`.
- `--debug`: lưu ảnh tiền xử lý và từng vùng OCR.
- `--dry-run`: vẫn OCR và in trạng thái nhưng tuyệt đối không click.
- OCR backend `hybrid`: kết hợp OpenCV template matching và Tesseract.
- `Enable log`: bật/tắt log OCR/rejected trong app. Log lỗi, click và trạng thái vẫn hiện.

## Cài đặt

### 1. Cài Python 3

Tải Python 3 cho Windows từ:

https://www.python.org/downloads/windows/

Khi cài, chọn `Add python.exe to PATH`.

Kiểm tra:

```powershell
python --version
```

### 2. Cài Tesseract OCR

Tải bản Windows tại:

https://github.com/UB-Mannheim/tesseract/wiki

Đường dẫn thường gặp:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

Nếu chưa thêm Tesseract vào `PATH`, nhập đường dẫn này vào ô `Tesseract` trong app hoặc truyền bằng `--tesseract-cmd` khi chạy CLI.

### 3. Cài thư viện Python

```powershell
cd auto-next-page
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Chạy app GUI

```powershell
python src\main.py
```

Luồng cấu hình:

1. Bấm `Chọn vùng theo dõi thời gian`.
2. App sẽ mở overlay ảnh chụp màn hình.
3. Kéo chuột để vẽ hình chữ nhật bao quanh đúng 3 vòng tròn, nhả chuột trái để xác nhận hoặc `Esc` để hủy.
4. Bấm `Tạo nút auto-click`.
5. Nhập tên nút, ví dụ `Trang sau`.
6. Nhập thứ tự click, ví dụ `1`.
7. Nhập trigger `timer_zero`.
8. App sẽ ẩn đi, bạn có 3 giây để đưa chuột tới tâm nút cần click.
9. Bấm `Bắt đầu / Tạm dừng (F8)`.

Cấu hình được lưu vào `config.json`. Nếu trình duyệt đổi vị trí, đổi màn hình hoặc Windows display scaling thay đổi, hãy chọn lại vùng và nút. Nếu dùng nhiều màn hình, Windows có thể trả tọa độ âm cho màn hình nằm bên trái hoặc phía trên màn hình chính; app hỗ trợ trường hợp này.

## Tạo nhiều nút auto-click

Danh sách `Nút auto-click` cho phép tạo nhiều nút. Khi trigger `timer_zero` xảy ra, app click các nút đang bật theo cột `Thứ tự`.

Ví dụ:

- `1 - Đóng popup`, trigger `timer_zero`.
- `2 - Trang sau`, trigger `timer_zero`.

Dùng các nút `Lên` và `Xuống` để đổi thứ tự. Dùng `Sửa nút` để đổi tên, trigger, delay sau click hoặc chọn lại tọa độ.

Để kiểm tra tọa độ nút:

- Chọn một dòng và bấm `Test nút đã chọn`.
- Bấm `Test theo thứ tự` để click các nút đang bật theo cột `Thứ tự`.
- Nếu tick `Dry-run`, app chỉ log vị trí sẽ click và không click thật.

## Chạy thử không click

```powershell
python src\main.py --dry-run
```

Hoặc tick `Dry-run` trong app trước khi bấm bắt đầu. Chế độ này phù hợp để kiểm tra OCR và trigger; app sẽ không click.

## Debug OCR

```powershell
python src\main.py --debug --dry-run
```

Hoặc tick `Debug` trong app. Khi OCR lỗi, ảnh vùng nhận dạng gốc sẽ được lưu vào `logs/`. Khi bật debug, ảnh đã tiền xử lý và từng vùng OCR của 3 vòng tròn được lưu vào `logs/debug/`.

Nếu OCR thường xuyên sai:

- Thử backend `hybrid` hoặc `opencv` trong app. `hybrid` là mặc định.
- Chọn lại vùng bộ đếm, tránh lấy dính thanh âm thanh phía trên.
- Phóng to trình duyệt để số trong vòng tròn rõ hơn.
- Đảm bảo Tesseract OCR đã cài đúng đường dẫn.
- Kiểm tra ảnh trong `logs/` để xem vùng crop có đúng 3 vòng tròn không.

## Chạy CLI cũ

GUI là mặc định. Nếu muốn chạy kiểu terminal:

```powershell
python src\main.py --cli
```

Hiệu chỉnh qua terminal:

```powershell
python src\main.py --cli --calibrate --tesseract-cmd "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

## Chạy test

```powershell
cd auto-next-page
python -m pytest
```

Các test tập trung vào cấu hình, migration cấu hình cũ, tiền xử lý ảnh, tách 3 vùng OCR, parse số OCR và validate `giờ/phút/giây`.
