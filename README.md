# Giám sát rung động và điều khiển động cơ IoT

Hệ thống dùng MPU6050 và ESP32 chạy Tasmota để đo chuyển động; laptop làm gateway kết nối CoreIOT và YoloUNO điều khiển động cơ DC qua L298N.

## Cấu trúc

- `gateway/tasmota_coreiot.py`: đọc cảm biến qua USB, gửi telemetry MQTT và chuyển lệnh RPC tới YoloUNO.
- `gateway/local_dashboard.py`: giao diện giám sát và điều khiển tại `http://127.0.0.1:8765`.
- `src/main.cpp`: firmware YoloUNO; trạng thái khởi động là dừng, lệnh serial `1` chạy và `0` dừng.
- `ai/collect.py`, `ai/train.py`: thu thập số liệu và huấn luyện mô hình phát hiện tác động.
- `coreiot_mpu6050_dashboard.json`: dashboard ban đầu để import vào CoreIOT.

## Phần cứng

MPU6050 nối với ESP32: SDA GPIO21, SCL GPIO22, 3V3 và GND; Tasmota phải được biên dịch với `USE_MPU6050`, cấu hình hai chân I2C tương ứng. YoloUNO điều khiển L298N kênh B: D8/GPIO17 tới IN3, D7/GPIO10 tới IN4, GND chung. Động cơ M1/M2 nối MOTOR B; motor dùng nguồn DC 12 V qua L298N. ENB dùng mức 3,3 V từ YoloUNO khi chạy thử.

Kết nối USB của dự án hiện tại: YoloUNO COM5, ESP32 cảm biến COM6. Các cổng này có thể thay đổi trên máy khác; cập nhật `MOTOR_PORT` và `SENSOR_PORT` trong gateway nếu cần. Không cấp 12 V vào GPIO hoặc nguồn 3,3 V.

## Chuẩn bị môi trường

Cần Python 3 và các thư viện trong `requirements.txt`:

```powershell
python -m pip install -r requirements.txt
```

Nạp chương trình YoloUNO với PlatformIO từ thư mục gốc: `pio run -e yolo_uno -t upload`. ESP32 cảm biến cần firmware Tasmota đã bật MPU6050 và thiết lập GPIO21/GPIO22. Nếu dùng bản Tasmota tự build, lưu lại phiên bản và cấu hình build trong báo cáo; bản dựng sẵn có thể không bật MPU6050.

## Chạy gateway

Cần thông tin đăng nhập MQTT của thiết bị CoreIOT. Với cấu hình MQTT Basic, đặt biến môi trường **trên máy cá nhân**, không commit giá trị thật:

```powershell
$env:COREIOT_USERNAME = Read-Host 'MQTT username'
$env:COREIOT_PASSWORD = Read-Host 'MQTT password'
$env:COREIOT_CLIENT_ID = Read-Host 'MQTT client ID'
python -u gateway/tasmota_coreiot.py
```

Không gửi mật khẩu qua chat hoặc đưa vào mã nguồn. Gateway mặc định kết nối `app.coreiot.io:1883`, sử dụng chủ đề telemetry và RPC của thiết bị. Mở `http://127.0.0.1:8765` trên laptop để xem số liệu và điều khiển local. CoreIOT cũng có thể gửi RPC `getValue` và `setValue` với tham số boolean. Trạng thái motor trong giao diện là **lệnh được gửi**, không phải phản hồi tốc độ thực tế.

## Xem trên điện thoại

Kết nối điện thoại và máy gateway vào cùng mạng Wi-Fi. Trước khi chạy gateway, bật giao diện di động trong PowerShell:

```powershell
$env:MOBILE_DASHBOARD = '1'
python -u gateway/tasmota_coreiot.py
```

Trên máy gateway chạy `ipconfig` để tìm địa chỉ IPv4 của Wi-Fi, sau đó mở `http://<IPv4-cua-may>:8766` trên điện thoại. Ví dụ, nếu IPv4 là `192.168.1.15`, mở `http://192.168.1.15:8766`. Nếu không mở được, kiểm tra hai thiết bị cùng mạng và cho phép Python qua tường lửa Windows trên mạng riêng. Trang di động chỉ xem dữ liệu, điều khiển động cơ dùng dashboard cục bộ. Giao diện hoạt động khi gateway đang chạy và hiển thị dữ liệu thật từ hệ thống.

## CoreIOT dashboard và RuleChain

Import `coreiot_mpu6050_dashboard.json` trong mục Dashboards, sau đó chỉnh entity alias trỏ tới thiết bị CoreIOT. Dashboard đọc các key `Temperature`, `AccelXAxis`, `AccelYAxis`, `AccelZAxis`, `GyroXAxis`, `GyroYAxis`, `GyroZAxis`. Số đo gia tốc và con quay hiện là giá trị thô.

Công tắc motor cấu hình RPC `getValue` / `setValue`. RuleChain đã cấu hình trên CoreIOT: từ Message Type Switch, nhánh Post telemetry chạy script kiểm tra `Temperature` rồi tạo alarm khi vượt ngưỡng thử nghiệm. Lưu riêng/export cấu hình RuleChain và dashboard sau khi chỉnh để tái lập trên tài khoản khác. Alarm đã tạo không tự clear khi hạ nhiệt độ hoặc thay ngưỡng nếu chưa cấu hình nhánh clear.

## Thu thập và đánh giá AI

Cố định MPU6050 rồi thu riêng hai đợt khi motor chạy bình thường và khi gõ nhẹ lên giá đỡ. Dừng gateway trước khi dùng collect.py vì cả hai dùng COM6.

```powershell
python ai/collect.py --port COM6 --output ai/data/normal.csv --count 150 --interval 1
python ai/collect.py --port COM6 --output ai/data/tap.csv --count 150 --interval 1
python -m ai.train --windowed --normal ai/data/normal.csv --abnormal ai/data/tap.csv
```

Mô hình logistic regression dùng độ lệch chuẩn của sáu trục trên mỗi nhóm 5 mẫu. Với hai đợt đo đã thu, 20 nhóm đầu mỗi đợt dùng để huấn luyện và 10 nhóm cuối dùng để kiểm tra. Mô hình đánh dấu 9/10 nhóm trong đợt gõ và báo nhầm 1/10 nhóm normal. Cần thêm các đợt đo độc lập để đánh giá độ ổn định.

Gateway chỉ suy luận khi có lệnh chạy motor, rồi gửi anomaly, anomalyScore và aiActive lên CoreIOT. Chỉ sử dụng tệp joblib do nhóm tạo và tin cậy.

## Demo và minh chứng

1. Cho thấy Tasmota nhận MPU6050 qua I2C, cùng số đo cảm biến.
2. Mở gateway và dashboard, kiểm tra số liệu thay đổi.
3. Thử Chạy/Dừng trên CoreIOT và giao diện local, ghi lại motor phản ứng thực tế.
4. Kiểm tra RuleChain và notification với ngưỡng thử nghiệm; sau đó phục hồi ngưỡng và clear alarm thử nghiệm.
5. Ghi lại cách thu dữ liệu, số lượng mẫu, phép chia train/test, giới hạn và kết quả AI; không khẳng định độ chính xác nếu chưa có thử nghiệm phù hợp.

Không đưa mật khẩu Wi-Fi, MQTT hay token vào Git. Các đặc tính T01–T15 cần được đối chiếu với đề và minh chứng thực tế; cách tính điểm do giảng viên quyết định.

## Webserver trên YoloUNO

Tạo file `include/wifi_secrets.h` bằng cách sao chép `include/wifi_secrets.example.h`, rồi điền Wi-Fi cá nhân. File cấu hình thật được Git bỏ qua. Build và nạp bằng PlatformIO. YoloUNO thông báo địa chỉ `WEB http://...` qua serial ở 115200 baud. Truy cập địa chỉ đó từ thiết bị cùng mạng để xem trạng thái lệnh và chạy/dừng motor. Lệnh serial `1` và `0` vẫn hoạt động với gateway. Địa chỉ IP có thể đổi khi router cấp lại địa chỉ.
