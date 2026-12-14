from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
from pathlib import Path

PAGE = '''<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Giám sát động cơ và MPU6050</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; background: #edf3f8; color: #173044; font: 16px system-ui, sans-serif; }
    main { max-width: 1000px; margin: 40px auto; padding: 0 20px; }
    h1 { margin: 0 0 6px; font-size: clamp(26px, 4vw, 36px); }
    .subtitle, .hint { color: #617688; }
    .layout { display: grid; grid-template-columns: minmax(220px, 0.8fr) minmax(0, 1.6fr); gap: 18px; margin-top: 24px; }
    .card { background: #fff; border-radius: 16px; padding: 24px; box-shadow: 0 8px 28px #17304410; }
    h2 { margin: 0 0 20px; font-size: 19px; }
    h3 { margin: 22px 0 10px; font-size: 14px; color: #617688; }
    .motor-state { font-size: 24px; font-weight: 700; }
    .buttons { display: flex; gap: 10px; margin-top: 20px; }
    button { border: 0; border-radius: 9px; padding: 12px 22px; color: #fff; font: inherit; font-weight: 700; cursor: pointer; }
    button:disabled { opacity: .5; cursor: wait; }
    .run { background: #087d67; } .stop { background: #bd3f45; }
    .hint { font-size: 13px; line-height: 1.5; }
    .sensor-header { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; align-items: center; }
    .sensor-header h2 { margin: 0; }
    .sensor-status { font-size: 13px; color: #617688; }
    .ai { margin: 22px 0 0; padding: 15px 18px; border-radius: 10px; background: #f0f4f7; color: #526778; font-weight: 700; }
    .ai.normal { background: #e6f7ef; color: #087a45; font-weight: 800; text-transform: uppercase; }
    .ai.abnormal { background: #fff0f0; color: #c32632; font-weight: 800; text-transform: uppercase; }
    .metrics { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; }
    .metric { padding: 14px; background: #f5f8fb; border-radius: 10px; min-width: 0; }
    .metric span { display: block; color: #718697; font-size: 12px; margin-bottom: 6px; }
    .metric strong { font-size: 20px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
    .temperature { margin-top: 18px; font-weight: 700; }
    .events { margin-top: 18px; } .events table { width: 100%; border-collapse: collapse; } .events th, .events td { padding: 10px; border-bottom: 1px solid #e6edf2; text-align: left; } .events .abnormal { color: #c32632; font-weight: 800; } .events .normal { color: #087a45; font-weight: 800; }
    @media(max-width: 650px) { .layout { grid-template-columns: 1fr; } main { margin-top: 24px; } .metric { padding: 10px; } .metric strong { font-size: 17px; } }
  </style>
</head>
<body>
<main>
  <h1>Giám sát động cơ</h1>
  <p class="subtitle">Điều khiển và theo dõi cảm biến MPU6050</p>
  <div class="layout">
    <section class="card">
      <h2>Động cơ</h2>
      <p>Lệnh hiện tại</p>
      <div id="motor" class="motor-state">Đang kết nối...</div>
      <div class="buttons"><button id="run" class="run" type="button">Chạy</button><button id="stop" class="stop" type="button">Dừng</button></div>
      <p id="command-result" role="status"></p>
      <p class="hint">Trạng thái là lệnh đã gửi tới YoloUNO.</p>
    </section>
    <section class="card">
      <div class="sensor-header"><h2>MPU6050</h2><span id="sensor-status" class="sensor-status">Đang kết nối...</span></div>
      <div id="detection" class="ai" role="status">AI đang chờ dữ liệu</div>
      <div class="temperature">Nhiệt độ <span id="Temperature">--</span> °C</div>
      <h3>GIA TỐC · GIÁ TRỊ THÔ</h3>
      <div class="metrics"><div class="metric"><span>TRỤC X</span><strong id="AccelXAxis">--</strong></div><div class="metric"><span>TRỤC Y</span><strong id="AccelYAxis">--</strong></div><div class="metric"><span>TRỤC Z</span><strong id="AccelZAxis">--</strong></div></div>
      <h3>CON QUAY · GIÁ TRỊ THÔ</h3>
      <div class="metrics"><div class="metric"><span>TRỤC X</span><strong id="GyroXAxis">--</strong></div><div class="metric"><span>TRỤC Y</span><strong id="GyroYAxis">--</strong></div><div class="metric"><span>TRỤC Z</span><strong id="GyroZAxis">--</strong></div></div>
    </section>
  </div>
  <section class="card events"><h2>Lịch sử sự kiện AI</h2><p class="hint">Ghi lại khi trạng thái AI thay đổi. Dữ liệu lưu trên máy này.</p><table><thead><tr><th>Thời gian</th><th>Trạng thái</th><th>Nhiệt độ</th></tr></thead><tbody id="events"><tr><td colspan="3">Chưa có sự kiện</td></tr></tbody></table></section>
</main>
<script>
const keys = ['Temperature','AccelXAxis','AccelYAxis','AccelZAxis','GyroXAxis','GyroYAxis','GyroZAxis'];
async function refreshEvents() {
  try {
    const response = await fetch('/api/events', {cache: 'no-store'});
    if (!response.ok) return;
    const events = await response.json();
    const body = document.getElementById('events');
    body.replaceChildren();
    for (const event of events) {
      const row = body.insertRow();
      row.insertCell().textContent = new Date(event.time).toLocaleString('vi-VN');
      const state = row.insertCell();
      state.textContent = event.state === 'abnormal' ? 'BẤT THƯỜNG' : 'BÌNH THƯỜNG';
      state.className = event.state;
      row.insertCell().textContent = event.temperature ? event.temperature + ' \u00b0C' : '--';
    }
    if (!events.length) { const cell = body.insertRow().insertCell(); cell.colSpan = 3; cell.textContent = 'Chưa có sự kiện'; }
  } catch (error) { /* Keep last known history visible. */ }
}
async function refresh() {
  const ai = document.getElementById('detection');
  try {
    const response = await fetch('/api/status', {cache: 'no-store'});
    if (!response.ok) throw new Error('Gateway unavailable');
    const status = await response.json();
    document.getElementById('motor').textContent = status.motorAvailable ? (status.motorState ? 'CHẠY' : 'DỪNG') : 'YoloUNO mất kết nối';
    document.getElementById('sensor-status').textContent = status.sensorFresh ? 'Đang nhận dữ liệu' : 'Chưa có dữ liệu mới';
    for (const key of keys) {
      const value = status.sensor && status.sensor[key];
      document.getElementById(key).textContent = status.sensorFresh && value != null ? Number(value).toLocaleString('vi-VN', {maximumFractionDigits: 1}) : '--';
    }
    ai.className = 'ai';
    if (!status.motorAvailable) ai.textContent = 'AI chờ kết nối YoloUNO';
    else if (!status.motorState) ai.textContent = 'AI tạm dừng khi motor dừng';
    else if (!status.sensorFresh) ai.textContent = 'AI chờ dữ liệu cảm biến mới';
    else if (!status.detection) ai.textContent = 'AI đang chờ dữ liệu hoặc mô hình';
    else {
      ai.classList.add(status.detection.anomaly ? 'abnormal' : 'normal');
      ai.textContent = status.detection.anomaly ? 'BẤT THƯỜNG' : 'BÌNH THƯỜNG';
    }
  } catch (error) {
    document.getElementById('motor').textContent = 'Gateway chưa hoạt động';
    document.getElementById('sensor-status').textContent = 'Mất kết nối';
    for (const key of keys) document.getElementById(key).textContent = '--';
    ai.className = 'ai';
    ai.textContent = 'AI chưa kết nối';
  }
}
async function sendMotorCommand(on) {
  const result = document.getElementById('command-result');
  const buttons = [document.getElementById('run'), document.getElementById('stop')];
  buttons.forEach(button => { button.disabled = true; });
  result.textContent = on ? 'Đang gửi lệnh Chạy...' : 'Đang gửi lệnh Dừng...';
  try {
    const response = await fetch('/api/motor', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({on})});
    if (!response.ok) throw new Error('Command failed');
    result.textContent = on ? 'YoloUNO đã xác nhận lệnh Chạy' : 'YoloUNO đã xác nhận lệnh Dừng';
    await refresh();
  } catch (error) {
    result.textContent = 'Chưa có phản hồi từ YoloUNO. Kiểm tra USB rồi thử lại.';
  } finally {
    buttons.forEach(button => { button.disabled = false; });
  }
}
document.getElementById('run').addEventListener('click', () => sendMotorCommand(true));
document.getElementById('stop').addEventListener('click', () => sendMotorCommand(false));
refresh();
refreshEvents();
setInterval(refresh, 2000);
setInterval(refreshEvents, 5000);
</script>
</body></html>
'''

def start(gateway):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return
        def respond(self, code, content, content_type='application/json; charset=utf-8'):
            content = content.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        def do_GET(self):
            if self.path == '/':
                self.respond(200, PAGE, 'text/html; charset=utf-8')
            elif self.path == '/api/status':
                self.respond(200, json.dumps(gateway.local_status()))
            elif self.path == '/api/events':
                self.respond(200, json.dumps(gateway.recent_events(), ensure_ascii=False))
            else:
                self.respond(404, '{}')
        def do_POST(self):
            if self.path != '/api/motor':
                return self.respond(404, '{}')
            # Require same-origin requests; browsers cannot submit cross-origin commands.
            origin = self.headers.get('Origin', '')
            if origin not in ('http://127.0.0.1:8765', 'http://localhost:8765'):
                return self.respond(403, '{"error":"invalid origin"}')
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > 128: raise ValueError()
                value = json.loads(self.rfile.read(length)).get('on')
                if not isinstance(value, bool): raise ValueError()
                gateway.local_motor_command(value)
                self.respond(200, '{"ok":true}')
            except Exception:
                self.respond(503, '{"error":"motor unavailable"}')
    server = ThreadingHTTPServer(('127.0.0.1', 8765), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if os.environ.get('MOBILE_DASHBOARD') == '1':
        class MobileHandler(Handler):
            def do_GET(self):
                if self.path == '/':
                    page = (Path(__file__).parent / 'mobile.html').read_text(encoding='utf-8')
                    return self.respond(200, page, 'text/html; charset=utf-8')
                if self.path in ('/api/status', '/api/events'):
                    return super().do_GET()
                return self.respond(404, '{}')

            def do_POST(self):
                return self.respond(403, '{"error":"read only"}')

        mobile_server = ThreadingHTTPServer(('0.0.0.0', 8766), MobileHandler)
        threading.Thread(target=mobile_server.serve_forever, daemon=True).start()
        print('Mobile dashboard enabled on port 8766', flush=True)
    return server
