from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

PAGE = '''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Giám sát động cơ</title><style>body{font:16px system-ui;background:#eff4fa;color:#16243c;margin:0}.wrap{max-width:900px;margin:40px auto;padding:0 20px}h1{margin-bottom:6px}.sub{color:#526582}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;margin-top:24px}.card{background:white;border-radius:16px;padding:22px;box-shadow:0 5px 18px #17345c12}h2{font-size:17px;margin:0 0 15px}button{border:0;border-radius:8px;color:white;padding:12px 20px;font-weight:600;cursor:pointer}.on{background:#117c65}.off{background:#b93838;margin-left:8px}.state{font-weight:700}dl{display:grid;grid-template-columns:1fr 1fr;gap:9px}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}small{color:#526582}</style><main class="wrap"><h1>Giám sát động cơ</h1><p class="sub">Bảng điều khiển trên máy tính</p><div class="grid"><section class="card"><h2>Động cơ</h2><p>Lệnh gần nhất: <span id="motor" class="state">Đang kết nối...</span></p><button class="on" type="button" id="run">Chạy</button><button class="off" type="button" id="stop">Dừng</button><p id="command-result" role="status"></p><p><small>Trạng thái là lệnh đã gửi, không phải đo tốc độ motor.</small></p></section><section class="card"><h2>MPU6050</h2><p id="detection">AI: chưa có mô hình</p><p id="sensor">Đang chờ dữ liệu cảm biến...</p><dl id="values"></dl><small>Gia tốc và con quay là giá trị thô.</small></section></div></main><script>const labels={Temperature:'Nhiệt độ (°C)',AccelXAxis:'Gia tốc X',AccelYAxis:'Gia tốc Y',AccelZAxis:'Gia tốc Z',GyroXAxis:'Con quay X',GyroYAxis:'Con quay Y',GyroZAxis:'Con quay Z'};async function refresh(){try{const s=await(await fetch('/api/status')).json();document.getElementById('motor').textContent=s.motorAvailable?(s.motorState?'CHẠY':'DỪNG'):'YoloUNO mất kết nối';document.getElementById('detection').textContent=!s.motorState?'AI: tạm dừng (motor dừng)':(!s.detection?'AI: đang chờ dữ liệu hoặc mô hình':(!s.sensorFresh?'AI: dữ liệu cũ':(s.detection.anomaly?'AI: BẤT THƯỜNG':'AI: bình thường')));document.getElementById('sensor').textContent=s.sensorFresh?'Đang nhận dữ liệu':'Chưa có dữ liệu mới';document.getElementById('values').innerHTML=Object.entries(s.sensor||{}).map(([k,v])=>'<dt>'+labels[k]+'</dt><dd>'+v+'</dd>').join('')}catch(e){document.getElementById('motor').textContent='Gateway chưa hoạt động'}}async function sendMotorCommand(on) {
    const status = document.getElementById('command-result');
    const buttons = [document.getElementById('run'), document.getElementById('stop')];
    buttons.forEach(button => { button.disabled = true; });
    status.textContent = on ? 'Đang gửi lệnh Chạy...' : 'Đang gửi lệnh Dừng...';
    try {
        const response = await fetch('/api/motor', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({on})
        });
        if (!response.ok) throw new Error('Motor command failed');
        status.textContent = on ? 'YoloUNO đã xác nhận lệnh Chạy' : 'YoloUNO đã xác nhận lệnh Dừng';
        await refresh();
    } catch (error) {
        status.textContent = 'Chưa có phản hồi từ YoloUNO. Kiểm tra USB rồi thử lại.';
    } finally {
        buttons.forEach(button => { button.disabled = false; });
    }
}
document.getElementById('run').addEventListener('click', () => sendMotorCommand(true));
document.getElementById('stop').addEventListener('click', () => sendMotorCommand(false));
refresh();setInterval(refresh,2000)</script></html>'''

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
    return server
