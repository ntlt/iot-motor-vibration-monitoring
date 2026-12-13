#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include "wifi_secrets.h"

constexpr int MOTOR_IN3 = 17;  // YoloUNO D8 -> L298N IN3
constexpr int MOTOR_IN4 = 10;  // YoloUNO D7 -> L298N IN4
WebServer server(80);
bool motorRunning = false;
unsigned long lastReconnect = 0;
bool wifiReported = false;

const char PAGE[] PROGMEM = R"HTML(<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>YoloUNO - Motor</title>
<style>body{font:16px system-ui;background:#eef4f7;color:#142a35;margin:0}.card{max-width:440px;margin:10vh auto;padding:28px;background:white;border-radius:16px;box-shadow:0 8px 30px #1b39441a}h1{font-size:24px}.state{font-weight:700;font-size:22px}button{border:0;border-radius:8px;color:white;padding:14px 25px;font-size:16px;cursor:pointer}.start{background:#087b64}.stop{background:#b63535;margin-left:8px}small{display:block;color:#52636d;margin-top:20px}</style></head><body><main class="card"><h1>Điều khiển động cơ</h1><p>Lệnh hiện tại: <span class="state" id="state">Đang kết nối...</span></p><button class="start" id="start">Chạy</button><button class="stop" id="stop">Dừng</button><p id="message" role="status"></p><small>Trạng thái hiển thị lệnh đã gửi tới driver.</small></main><script>
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error();const s=await r.json();document.getElementById('state').textContent=s.motorRunning?'CHẠY':'DỪNG'}catch(e){document.getElementById('state').textContent='Mất kết nối'}}
async function control(run){const m=document.getElementById('message');try{const r=await fetch('/api/motor',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'run='+(run?'1':'0')});if(!r.ok)throw Error();m.textContent=run?'Đã gửi lệnh chạy':'Đã gửi lệnh dừng';await refresh()}catch(e){m.textContent='Không gửi được lệnh'}}
document.getElementById('start').onclick=()=>control(true);document.getElementById('stop').onclick=()=>control(false);refresh();setInterval(refresh,2000);
</script></body></html>)HTML";

void setMotor(bool run) {
  digitalWrite(MOTOR_IN4, LOW);
  digitalWrite(MOTOR_IN3, run ? HIGH : LOW);
  motorRunning = run;
  // The laptop gateway uses these messages for acknowledgement and synchronization.
  Serial.println(run ? "Motor run" : "Motor stopped");
}

void setup() {
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
  pinMode(MOTOR_IN3, OUTPUT);
  pinMode(MOTOR_IN4, OUTPUT);
  Serial.begin(115200);
  setMotor(false);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  server.on("/", HTTP_GET, []() { server.send_P(200, "text/html; charset=utf-8", PAGE); });
  server.on("/api/status", HTTP_GET, []() {
    server.sendHeader("Cache-Control", "no-store");
    server.send(200, "application/json", motorRunning ? "{\"motorRunning\":true}" : "{\"motorRunning\":false}");
  });
  server.on("/api/motor", HTTP_POST, []() {
    if (!server.hasArg("run") || (server.arg("run") != "0" && server.arg("run") != "1")) {
      server.send(400, "text/plain", "Invalid command");
      return;
    }
    setMotor(server.arg("run") == "1");
    server.send(200, "application/json", motorRunning ? "{\"motorRunning\":true}" : "{\"motorRunning\":false}");
  });
  server.begin();
}

void loop() {
  server.handleClient();
  while (Serial.available()) {
    const char command = Serial.read();
    if (command == '1') setMotor(true);
    else if (command == '0') setMotor(false);
    else if (command == '?') {
      Serial.print("WEB http://");
      Serial.println(WiFi.localIP());
    }
  }
  if (WiFi.status() == WL_CONNECTED && !wifiReported) {
    Serial.print("WEB http://");
    Serial.println(WiFi.localIP());
    wifiReported = true;
  } else if (WiFi.status() != WL_CONNECTED) {
    wifiReported = false;
  }
  if (WiFi.status() != WL_CONNECTED && millis() - lastReconnect >= 15000) {
    lastReconnect = millis();
    WiFi.reconnect();
  }
}
