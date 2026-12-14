# Cập nhật firmware OTA qua CoreIOT

Tài liệu này mô tả cách chuẩn bị OTA package trên CoreIOT và những thay đổi cần có ở firmware cho hai thiết bị trong dự án:

1. ESP32 cảm biến đang chạy Tasmota.
2. YoloUNO điều khiển motor, firmware được build bằng PlatformIO.

## Lưu ý về trạng thái hiện tại

CoreIOT không tự cài package lên mọi thiết bị chỉ bằng thao tác upload. Firmware trên thiết bị phải có OTA client tương thích với giao thức OTA của CoreIOT để nhận thông báo, tải package, kiểm tra và cài đặt.

Trong trạng thái hiện tại:

- Gateway Python mới gửi telemetry và chuyển lệnh motor; nó không cập nhật firmware.
- `src/main.cpp` của YoloUNO kết nối MQTT trực tiếp để nhận shared attributes, đưa assignment vào queue, rồi gọi module OTA từ vòng lặp chính.
- Module `include/coreiot_ota_setup.h` và `src/coreiot_ota_setup.cpp` tải package qua HTTPS, xác minh SHA-256, ghi OTA partition, khóa motor qua callback và lưu kết quả để báo `UPDATED` sau reboot.
- ESP32 cảm biến đang chạy Tasmota. Tasmota có luồng nâng cấp riêng trên web UI; không mặc định nhận CoreIOT OTA package.

Code đã build thành công. Chưa thử đăng nhập bằng credentials thật hoặc cập nhật trên YoloUNO vật lý; trước lần OTA đầu tiên cần nạp firmware OTA-capable qua USB.

## Quy trình chung trên CoreIOT

Giao diện có thể khác đôi chút theo phiên bản CoreIOT. Nếu nền tảng tương thích ThingsBoard, quy trình thường là:

1. Mở mục **OTA Updates** (thường nằm trong **Advanced features**) và tạo package mới.
2. Chọn loại **Firmware**, nhập **Title** và **Version** duy nhất, chọn đúng **Device Profile**, rồi tải lên file firmware dành riêng cho thiết bị đó.
3. Khai báo checksum nếu giao diện yêu cầu. Ưu tiên SHA-256.
4. Gán package cho đúng thiết bị hoặc device profile.
5. Theo dõi trạng thái OTA trên CoreIOT. Các trạng thái thường gồm `INITIATED`, `DOWNLOADING`, `DOWNLOADED`, `VERIFIED`, `UPDATING`, `UPDATED` và `FAILED`.

Gán package chỉ thông báo bản firmware mục tiêu. Thiết bị vẫn cần OTA client để tải và áp dụng nó. Không dùng chung package giữa Tasmota và YoloUNO: chúng có định dạng, board và cấu hình flash khác nhau.

## ESP32 cảm biến chạy Tasmota

### Với Tasmota đang dùng

Tasmota có trang **Firmware Upgrade** riêng. Có thể cập nhật từ giao diện web của thiết bị bằng:

1. Sao lưu cấu hình Tasmota trước khi cập nhật.
2. Mở giao diện web Tasmota → **Firmware Upgrade**.
3. Chọn **Upgrade by file upload** để tải firmware binary phù hợp lên, hoặc **Upgrade by webserver** nếu có OTA server tương thích.
4. Chờ thiết bị khởi động lại, sau đó xác nhận phiên bản và cấu hình cảm biến.

Đây là quy trình OTA của Tasmota, không phải CoreIOT OTA package. Nếu firmware Tasmota hiện tại không có CoreIOT OTA client thì package trên CoreIOT sẽ không tự cập nhật thiết bị.

### Muốn quản lý Tasmota bằng CoreIOT OTA

Cần một firmware/build có tích hợp OTA client tương thích CoreIOT. Trước khi làm, xác nhận CoreIOT cung cấp giao thức OTA cho firmware Tasmota tùy biến và cách tải package; Tasmota nguyên bản không thể được giả định là tương thích. Cần thực hiện và kiểm thử các phần sau:

- Nhận metadata firmware mục tiêu và thông báo cập nhật từ CoreIOT.
- Tải đúng package dành cho model ESP32 và build Tasmota tương ứng.
- Kiểm tra checksum trước khi ghi flash.
- Báo trạng thái cập nhật và lỗi về CoreIOT.
- Giữ lại cấu hình thiết bị và chuẩn bị phương án phục hồi qua serial/web UI.

Nếu không thể tích hợp OTA client vào build Tasmota, tiếp tục dùng Firmware Upgrade của Tasmota; không gán package CoreIOT với kỳ vọng thiết bị sẽ tự cài.

## YoloUNO

Phần này tập trung vào OTA cho YoloUNO. Cập nhật Tasmota trên ESP32 cảm biến là luồng riêng ở phần trước.

### Tạo package

Build firmware từ thư mục gốc:

```powershell
pio run -e yolo_uno
```

Binary thường nằm tại `.pio/build/yolo_uno/firmware.bin`. Kiểm tra đúng file được tạo bởi build mới nhất trước khi upload lên CoreIOT. Dùng một title riêng, ví dụ `yolouno-motor`, và tăng version cho mỗi lần phát hành.

### Baseline và artifact

Baseline firmware đã được build trước khi thêm module OTA và lưu cục bộ tại:

- Binary: `.artifacts/yolo_uno/baseline/firmware.bin` — 723,584 bytes.
- SHA-256: `F0A942761D4196A7CD727FD8880F76F5D631243EF19BC587A8503DE1D53AA391`.
- Manifest: `.artifacts/yolo_uno/baseline/manifest.json`.

Build kiểm tra module riêng trước khi có MQTT adapter cũng được lưu tại:

- Binary: `.artifacts/yolo_uno/ota-setup/firmware.bin` — 736,544 bytes.
- SHA-256: `C30B05AC5738B0FBE1CBB7EB494BD8728C4B8783B218C90456B6A8BCCFFA68A7`.
- Manifest: `.artifacts/yolo_uno/ota-setup/manifest.json`.

Firmware tích hợp đã build thành công và được lưu cục bộ tại:

- Binary: `.artifacts/yolo_uno/ota-integration/firmware.bin` — 964,864 bytes.
- SHA-256: `84E256A6B210EAABDADE45BA8B5F6C35B898B644D9680B9F11250D7428DA337D`.
- Manifest: `.artifacts/yolo_uno/ota-integration/manifest.json`.
- Build target: `yolo_uno`; firmware title/version: `yolouno-motor` / `0.1.0`.

Package OTA `0.1.1` đã được build từ source và lưu riêng:

- Binary: `.artifacts/yolo_uno/ota-0.1.1/firmware.bin` — 964,864 bytes.
- SHA-256: `E16B30136B96FD5946A120E4539ECD375ABAFEA3DF64A0B1709A158CA089AEB8`.
- Manifest: `.artifacts/yolo_uno/ota-0.1.1/manifest.json`.

Build hiện tại `0.1.2` bổ sung telemetry `current_fw_version`:

- Binary: `.artifacts/yolo_uno/ota-0.1.2/firmware.bin` — 964,896 bytes.
- SHA-256: `1D5B53DEBEB344F2EB70885169E968F0BD065E1542AFD2BB180554E97DF0D429`.
- Manifest: `.artifacts/yolo_uno/ota-0.1.2/manifest.json`.

Các binary này chỉ dùng tại máy cá nhân; không commit hoặc chia sẻ vì có thể chứa cấu hình Wi-Fi/MQTT.

Thư mục `.artifacts/` bị Git bỏ qua. Baseline chưa được thử nạp/phục hồi trên thiết bị thật.

### Adapter MQTT và cấu hình

Adapter trong `src/main.cpp` dùng MQTT của ESP-IDF, không thêm thư viện ngoài vào `platformio.ini`. Nó subscribe:

```text
v1/devices/me/attributes
v1/devices/me/attributes/response/1
```

Mỗi lần MQTT kết nối, firmware subscribe shared attributes và chủ động yêu cầu `fw_title`, `fw_version`, `fw_checksum`, `fw_checksum_algorithm` và `fw_size`. Firmware đồng thời publish `current_fw_version` để hiển thị version đang chạy. OTA metadata được xử lý trong MQTT callback nhưng việc tải/cài đặt chỉ chạy từ vòng lặp chính. Module gửi trạng thái và ghi kết quả chờ xác nhận vào NVS để báo `UPDATED` hoặc `FAILED` sau reboot.

Serial monitor chạy ở `115200` baud. Khi khởi động, firmware in title/version (bản build hiện tại: `Firmware: yolouno-motor v0.1.2`). Sau khi OTA reboot, nó in kết quả `OTA result: UPDATED` nếu version đang chạy khớp version đích, hoặc `FAILED` nếu không khớp. Trang web tại `http://<địa-chỉ-YoloUNO>/` cũng hiển thị title/version hiện được build vào firmware.

MQTT client chỉ được khởi động sau khi Wi-Fi kết nối; Serial in địa chỉ IP và DNS đang dùng. Nếu log báo lỗi resolve `app.coreiot.io`, kiểm tra thiết bị đã nhận IP/DNS từ router và router/hotspot có Internet/DNS hoạt động.

Tạo/cập nhật `include/coreiot_secrets.h` cục bộ (được Git bỏ qua) với các trường `COREIOT_HOST`, `COREIOT_MQTT_PORT`, `COREIOT_MQTT_CLIENT_ID`, `COREIOT_MQTT_USERNAME`, `COREIOT_MQTT_PASSWORD` và `COREIOT_HTTP_ACCESS_TOKEN`. Không dùng chung danh tính MQTT đang được gateway laptop kết nối; tạo thiết bị YoloUNO riêng để tránh broker đá kết nối gateway. MQTT Access Token: dùng token làm username và để password trống. Với MQTT Basic, HTTP download vẫn cần access token hợp lệ của chính thiết bị; nếu CoreIOT không cấp được, dùng Access Token credentials cho thiết bị YoloUNO.

`include/coreiot_tls_ca.h` chứa ISRG Root X1. TLS chain của `app.coreiot.io` được xác minh tới root này trên cổng HTTPS và MQTT TLS. Request OTA thử với token giả nhận HTTP `401` và TLS verify thành công; route và CA đã được kiểm tra, nhưng chưa xác thực bằng token thiết bị thật.

Firmware source hiện khai báo `FIRMWARE_TITLE = yolouno-motor` và `FIRMWARE_VERSION = 0.1.2`. Version trong package CoreIOT phải khớp version biên dịch trong firmware. Với mỗi bản phát hành tiếp theo, tăng `FIRMWARE_VERSION`, build lại, rồi tạo package có cùng version.

Firmware baseline không có adapter; trước khi OTA, thiết bị phải chạy firmware OTA-capable phiên bản thấp hơn package. Với package `0.1.2` hiện tại, thiết bị cần chạy bản OTA-capable thấp hơn như `0.1.0` hoặc `0.1.1`. Source hiện tại đã ở `0.1.2`, nên lệnh `pio run -e yolo_uno -t upload` sẽ nạp `0.1.2` qua USB; không dùng nó làm image khởi tạo nếu muốn kiểm thử OTA lên chính version `0.1.2`. Board build nhận diện là ESP32-S3, flash 8 MB; partition table build có `app0` và `app1` loại OTA, mỗi slot 3264 KB. Module cũng kiểm tra OTA partition và kích thước binary lúc chạy. Vẫn cần xác nhận nạp/khởi động trên thiết bị thật và giữ USB làm đường phục hồi.

### Các phase cần kiểm tra

Thực hiện lần lượt và chỉ chuyển phase khi đạt điều kiện pass. MQTT adapter, tải/cài package, kiểm tra checksum và báo trạng thái đã có trong code; các phase còn lại cần credentials và kiểm thử phần cứng/CoreIOT thật.

#### Phase 0 — Xác nhận điều kiện nền tảng

- [x] Kiểm tra shared attributes MQTT và endpoint download kiểu ThingsBoard.
- [x] Kiểm tra TLS `app.coreiot.io` qua HTTPS/MQTTS với ISRG Root X1; route download trả `401` với token giả.
- [ ] Kiểm tra credentials thật và device profile YoloUNO trên CoreIOT; không dùng chung MQTT identity với gateway.
- [x] Xác nhận build target ESP32-S3 8 MB và partition table có hai OTA app slot.

**Pass:** Credentials thật/profile được thử thành công và firmware boot trên thiết bị thật.

#### Phase 1 — Tạo baseline và artifact

- [x] Build firmware hiện tại trước khi thêm module OTA.
- [x] Lưu binary baseline và SHA-256 trong `.artifacts/yolo_uno/baseline/`.
- [ ] Ghi lại phiên bản đang chạy trên board và thử nạp/phục hồi binary baseline qua USB.
- [ ] Trước khi phát hành OTA, build đúng môi trường `yolo_uno`, xác nhận package mới và tính checksum của package đó.
- [ ] Xác nhận firmware baseline vẫn khởi động và motor ở trạng thái dừng sau khi khởi động.

**Pass:** Có artifact baseline và checksum; chỉ đánh dấu hoàn tất phase sau khi đã thử phục hồi trên thiết bị thật.

#### Phase 2 — Tích hợp OTA client vào firmware

- [x] Thêm adapter MQTT bằng ESP-IDF và nhận shared attributes OTA.
- [x] Thêm module riêng để tải package qua HTTPS, kiểm tra SHA-256 và ghi OTA partition.
- [x] Gọi module từ vòng lặp chính; MQTT callback chỉ parse và queue assignment.
- [x] Khóa motor trong khi OTA; khi cập nhật lỗi, giữ khóa tới lần restart kế tiếp.
- [x] Gửi các trạng thái OTA và lưu kết quả để báo sau reboot.
- [x] Xác minh TLS CA và đường dẫn endpoint với token giả; hỗ trợ HTTP Access Token cho download.
- [x] Build firmware tích hợp; lưu binary và manifest trong `.artifacts/yolo_uno/ota-integration/`.
- [ ] Cấu hình credentials thật, nạp firmware qua USB và hoàn tất cập nhật thử trên board.

**Pass:** YoloUNO nhận package thực tế, tải/xác minh/cài đặt an toàn và báo kết quả sau reboot.

#### Phase 3 — Tạo và gán package trên CoreIOT

- [ ] Tạo package loại **Firmware** với title dành riêng cho YoloUNO, ví dụ `yolouno-motor`.
- [ ] Tăng version; không tái sử dụng cùng title/version cho binary khác.
- [ ] Upload đúng `.pio/build/yolo_uno/firmware.bin` và nhập checksum SHA-256 nếu CoreIOT yêu cầu.
- [ ] Gán package chỉ cho đúng YoloUNO/device profile.

**Pass:** Thiết bị nhận đúng title/version mục tiêu; không ảnh hưởng thiết bị Tasmota hoặc thiết bị khác.

#### Phase 4 — Tải và xác minh package

- [ ] Xác nhận trạng thái `DOWNLOADING` rồi `DOWNLOADED`.
- [ ] Thử checksum sai hoặc binary bị hỏng; thiết bị phải từ chối cài đặt và báo `FAILED`.
- [ ] Thử mất Wi-Fi/MQTT khi tải; thiết bị không được ghi một image chưa hoàn chỉnh.
- [ ] Kiểm tra module `coreiot_ota::applyFirmwarePackage(...)` với endpoint và package OTA thật của CoreIOT.

**Pass:** Chỉ package tải đủ và qua xác minh mới được phép chuyển sang bước cài đặt.

#### Phase 5 — Cài đặt an toàn

- [ ] Xác nhận motor đã dừng và không nhận lệnh chạy trong khi OTA.
- [ ] Xác nhận trạng thái `UPDATING` được gửi trước khi restart.
- [ ] Không ngắt nguồn trong bài thử bình thường; thực hiện riêng bài thử lỗi có phương án phục hồi.

**Pass:** Image mới được ghi vào OTA slot khác; lỗi ghi không làm mất firmware đang chạy.

#### Phase 6 — Khởi động lại và nghiệm thu

- [ ] Xác nhận YoloUNO khởi động bằng version mới và gửi trạng thái `UPDATED`.
- [ ] Kiểm tra lại Wi-Fi, webserver local, lệnh serial `1`/`0`, lệnh web Chạy/Dừng và xác nhận motor khởi động ở trạng thái dừng.
- [ ] Xác nhận CoreIOT hiển thị đúng version/trạng thái của chính thiết bị YoloUNO.

**Pass:** Firmware mới chạy ổn định sau restart và các chức năng hiện có vẫn hoạt động.

#### Phase 7 — Thử lỗi và phục hồi

- [ ] Kiểm tra mất mạng, checksum không khớp, package sai board/version và OTA slot không đủ dung lượng.
- [ ] Xác nhận thiết bị giữ motor ở trạng thái dừng khi có lỗi OTA.
- [ ] Xác nhận khóa motor sau lỗi được gỡ chỉ sau khi restart thiết bị.
- [ ] Xác nhận rollback tự động nếu đã cấu hình; nếu không, phục hồi bằng USB/serial từ binary baseline.
- [ ] Ghi lại lỗi, trạng thái CoreIOT và kết quả phục hồi.

**Pass:** Các lỗi thử nghiệm không làm thiết bị mất khả năng phục hồi; có quy trình nạp lại firmware hoạt động tốt.

### Nạp thử và phục hồi

- Giữ khả năng nạp firmware qua USB/serial để cứu thiết bị nếu OTA không khởi động được.
- Thử trước với một bản build có thay đổi nhỏ và thiết bị motor không nối tải nguy hiểm.
- Không ngắt nguồn trong lúc ghi flash.
- Sau cập nhật, kiểm tra phiên bản firmware, trang web local, lệnh chạy/dừng và trạng thái CoreIOT.
- Lưu binary đang hoạt động tốt để có thể nạp lại bằng USB nếu rollback OTA không được cấu hình.

## Bảo mật và kiểm thử

- Dùng MQTT/TLS và HTTPS nếu CoreIOT hỗ trợ; không truyền token trong chat, mã nguồn hoặc log.
- Hạn chế package vào đúng device profile/thiết bị tương thích.
- Checksum giúp phát hiện file hỏng nhưng không tự chứng minh nguồn phát hành. Chỉ cài package do nhóm tin cậy tạo và cân nhắc xác minh chữ ký nếu nền tảng/firmware hỗ trợ.
- Thử cập nhật, lỗi checksum, mất mạng khi tải và khởi động lại sau cập nhật trước khi dùng cho demo.
- Không xem trạng thái `UPDATED` trên CoreIOT là bằng chứng duy nhất; xác nhận thiết bị đã khởi động và chạy đúng phiên bản.

## Tài liệu tham khảo

- [ThingsBoard OTA Updates](https://thingsboard.io/docs/user-guide/ota-updates/) — quy trình package và trạng thái OTA; xác nhận giao diện/tính năng tương ứng trên phiên bản CoreIOT đang dùng.
- [ThingsBoard MQTT Attributes API](https://thingsboard.io/docs/reference/mqtt-api/attributes/) — shared attributes và thông báo cập nhật qua MQTT.
- [Tasmota Upgrading](https://tasmota.github.io/docs/Upgrading/) — nâng cấp qua web UI và OTA server của Tasmota.
