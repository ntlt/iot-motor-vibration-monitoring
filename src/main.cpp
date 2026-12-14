#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WebServer.h>
#include <cJSON.h>
#include <esp_event.h>
#include <mqtt_client.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <cstdlib>
#include <cstring>
#include "coreiot_ota_setup.h"
#include "coreiot_tls_ca.h"
#if __has_include("coreiot_secrets.h")
#include "coreiot_secrets.h"
#else
constexpr char COREIOT_HOST[] = "app.coreiot.io";
constexpr uint16_t COREIOT_MQTT_PORT = 8883;
constexpr char COREIOT_MQTT_CLIENT_ID[] = "YOUR_YOLOUNO_CLIENT_ID";
constexpr char COREIOT_MQTT_USERNAME[] = "YOUR_DEVICE_MQTT_USERNAME";
constexpr char COREIOT_MQTT_PASSWORD[] = "";
constexpr char COREIOT_HTTP_ACCESS_TOKEN[] = "YOUR_DEVICE_ACCESS_TOKEN";
#endif
#include "wifi_secrets.h"

constexpr int MOTOR_IN3 = 17;  // YoloUNO D8 -> L298N IN3
constexpr int MOTOR_IN4 = 10;  // YoloUNO D7 -> L298N IN4
constexpr char FIRMWARE_TITLE[] = "yolouno-motor";
constexpr char FIRMWARE_VERSION[] = "0.1.4";
constexpr char OTA_ATTRIBUTES_TOPIC[] = "v1/devices/me/attributes";
constexpr char OTA_ATTRIBUTES_RESPONSE_TOPIC[] = "v1/devices/me/attributes/response/1";
constexpr char OTA_ATTRIBUTES_REQUEST_TOPIC[] = "v1/devices/me/attributes/request/1";
constexpr char OTA_TELEMETRY_TOPIC[] = "v1/devices/me/telemetry";
constexpr size_t MAX_OTA_MESSAGE_SIZE = 4096;

struct OtaAssignment {
  char title[64];
  char version[32];
  char checksum[65];
  char checksumAlgorithm[16];
  uint32_t size;
};

WebServer server(80);
esp_mqtt_client_handle_t mqttClient = nullptr;
QueueHandle_t otaAssignmentQueue = nullptr;
Preferences otaPreferences;
bool motorRunning = false;
bool otaInProgress = false;
bool otaFailureLock = false;
volatile bool coreIotConnected = false;
bool pendingBootReport = false;
bool pendingBootSerialReported = false;
volatile bool pendingBootStatusAcknowledged = false;
bool otaPreferencesReady = false;
bool coreIotMqttStartAttempted = false;
unsigned long lastReconnect = 0;
bool wifiReported = false;
String mqttMessageTopic;
String mqttMessagePayload;
String otaTargetVersion;
String pendingBootVersion;
volatile int pendingBootStatusMessageId = 0;
bool discardMqttMessage = false;

bool setMotor(bool run);

const char PAGE[] PROGMEM = R"HTML(<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>YoloUNO - Motor</title>
<style>body{font:16px system-ui;background:#eef4f7;color:#142a35;margin:0}.card{max-width:440px;margin:10vh auto;padding:28px;background:white;border-radius:16px;box-shadow:0 8px 30px #1b39441a}h1{font-size:24px}.state{font-weight:700;font-size:22px}button{border:0;border-radius:8px;color:white;padding:14px 25px;font-size:16px;cursor:pointer}.start{background:#087b64}.stop{background:#b63535;margin-left:8px}small{display:block;color:#52636d;margin-top:20px}</style></head><body><main class="card"><h1>Điều khiển động cơ</h1><p>Lệnh hiện tại: <span class="state" id="state">Đang kết nối...</span></p><button class="start" id="start">Chạy</button><button class="stop" id="stop">Dừng</button><p id="message" role="status"></p><small>Firmware: {{FIRMWARE_TITLE}} v{{FIRMWARE_VERSION}}</small><small>Trạng thái hiển thị lệnh đã gửi tới driver.</small></main><script>
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error();const s=await r.json();document.getElementById('state').textContent=s.motorRunning?'CHẠY':'DỪNG'}catch(e){document.getElementById('state').textContent='Mất kết nối'}}
async function control(run){const m=document.getElementById('message');try{const r=await fetch('/api/motor',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'run='+(run?'1':'0')});if(!r.ok)throw Error();m.textContent=run?'Đã gửi lệnh chạy':'Đã gửi lệnh dừng';await refresh()}catch(e){m.textContent='Không gửi được lệnh'}}
document.getElementById('start').onclick=()=>control(true);document.getElementById('stop').onclick=()=>control(false);refresh();setInterval(refresh,2000);
</script></body></html>)HTML";

bool setMotor(bool run) {
  if ((otaInProgress || otaFailureLock) && run) {
    Serial.println("Motor command rejected: OTA safety lock is active");
    return false;
  }
  digitalWrite(MOTOR_IN4, LOW);
  digitalWrite(MOTOR_IN3, run ? HIGH : LOW);
  motorRunning = run;
  // The laptop gateway uses these messages for acknowledgement and synchronization.
  Serial.println(run ? "Motor run" : "Motor stopped");
  return true;
}

bool copyJsonString(const cJSON *object, const char *key, char *destination, size_t capacity) {
  const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, key);
  if (!cJSON_IsString(value) || value->valuestring == nullptr) return false;
  const size_t length = strlen(value->valuestring);
  if (length == 0 || length >= capacity) return false;
  memcpy(destination, value->valuestring, length + 1);
  return true;
}

bool copyJsonSize(const cJSON *object, uint32_t *destination) {
  const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, "fw_size");
  if (cJSON_IsNumber(value) && value->valuedouble > 0 &&
      value->valuedouble <= UINT32_MAX && value->valuedouble == (uint32_t)value->valuedouble) {
    *destination = static_cast<uint32_t>(value->valuedouble);
    return true;
  }
  if (cJSON_IsString(value) && value->valuestring != nullptr) {
    char *end = nullptr;
    const unsigned long size = strtoul(value->valuestring, &end, 10);
    if (end != value->valuestring && *end == '\0' && size > 0 && size <= UINT32_MAX) {
      *destination = static_cast<uint32_t>(size);
      return true;
    }
  }
  return false;
}

void queueOtaAssignment(const char *payload, size_t length) {
  cJSON *root = cJSON_ParseWithLength(payload, length);
  if (root == nullptr) {
    Serial.println("CoreIOT OTA metadata is not valid JSON.");
    return;
  }

  const cJSON *shared = cJSON_GetObjectItemCaseSensitive(root, "shared");
  const cJSON *attributes = cJSON_IsObject(shared) ? shared : root;
  OtaAssignment assignment = {};
  const cJSON *algorithm = cJSON_GetObjectItemCaseSensitive(attributes, "fw_checksum_algorithm");
  const char *algorithmValue = cJSON_IsString(algorithm) ? algorithm->valuestring : nullptr;
  const bool valid = copyJsonString(attributes, "fw_title", assignment.title, sizeof(assignment.title)) &&
                     copyJsonString(attributes, "fw_version", assignment.version, sizeof(assignment.version)) &&
                     copyJsonString(attributes, "fw_checksum", assignment.checksum, sizeof(assignment.checksum)) &&
                     algorithmValue != nullptr &&
                     (strcasecmp(algorithmValue, "SHA256") == 0 ||
                      strcasecmp(algorithmValue, "SHA-256") == 0) &&
                     copyJsonSize(attributes, &assignment.size);
  if (valid) {
    memcpy(assignment.checksumAlgorithm, "SHA256", sizeof("SHA256"));
    if (strcmp(assignment.title, FIRMWARE_TITLE) == 0 &&
        strcmp(assignment.version, FIRMWARE_VERSION) != 0) {
      if (otaAssignmentQueue == nullptr ||
          xQueueOverwrite(otaAssignmentQueue, &assignment) != pdTRUE) {
        Serial.println("Could not queue CoreIOT OTA assignment.");
      }
    } else if (strcmp(assignment.title, FIRMWARE_TITLE) != 0) {
      Serial.println("Ignoring OTA package for a different firmware title.");
    }
  } else {
    Serial.println("CoreIOT OTA metadata is incomplete or unsupported.");
  }
  cJSON_Delete(root);
}

int publishOtaTelemetry(const char *state, const char *version, const char *detail) {
  if (mqttClient == nullptr || !coreIotConnected) return -1;
  cJSON *payload = cJSON_CreateObject();
  if (payload == nullptr) return -1;
  cJSON_AddStringToObject(payload, "fw_title", FIRMWARE_TITLE);
  cJSON_AddStringToObject(payload, "fw_version",
                          version != nullptr && version[0] != '\0' ? version : FIRMWARE_VERSION);
  cJSON_AddStringToObject(payload, "current_fw_version", FIRMWARE_VERSION);
  cJSON_AddStringToObject(payload, "fw_state", state);
  if (detail != nullptr && detail[0] != '\0') cJSON_AddStringToObject(payload, "fw_error", detail);
  char *json = cJSON_PrintUnformatted(payload);
  int messageId = -1;
  if (json != nullptr) {
    messageId = esp_mqtt_client_publish(mqttClient, OTA_TELEMETRY_TOPIC, json, 0, 1, 0);
    cJSON_free(json);
  }
  cJSON_Delete(payload);
  return messageId;
}

void publishFirmwareInfo() {
  if (mqttClient == nullptr || !coreIotConnected) return;
  cJSON *payload = cJSON_CreateObject();
  if (payload == nullptr) return;
  cJSON_AddStringToObject(payload, "fw_title", FIRMWARE_TITLE);
  cJSON_AddStringToObject(payload, "fw_version", FIRMWARE_VERSION);
  cJSON_AddStringToObject(payload, "current_fw_version", FIRMWARE_VERSION);
  char *json = cJSON_PrintUnformatted(payload);
  if (json != nullptr) {
    if (esp_mqtt_client_publish(mqttClient, OTA_TELEMETRY_TOPIC, json, 0, 1, 0) < 0) {
      Serial.println("Could not publish current firmware metadata.");
    }
    cJSON_free(json);
  }
  cJSON_Delete(payload);
}

void reportOtaState(const char *state, const char *detail) {
  const int messageId = publishOtaTelemetry(state, otaTargetVersion.c_str(), detail);
  if (messageId < 0) Serial.printf("Could not queue OTA status %s.\n", state);
}

bool setOtaSafety(bool active) {
  if (active) {
    otaInProgress = true;
    setMotor(false);
    return !motorRunning;
  }
  otaInProgress = false;
  otaFailureLock = true;
  Serial.println("OTA failed; motor control remains locked until restart.");
  return true;
}

void onCoreIotMqttEvent(void *, esp_event_base_t, int32_t eventId, void *eventData) {
  const auto *event = static_cast<esp_mqtt_event_handle_t>(eventData);
  if (event == nullptr) return;

  if (eventId == MQTT_EVENT_CONNECTED) {
    coreIotConnected = true;
    Serial.println("CoreIOT MQTT connected.");
    const int attributesSubscription = esp_mqtt_client_subscribe(mqttClient, OTA_ATTRIBUTES_TOPIC, 1);
    const int responseSubscription =
        esp_mqtt_client_subscribe(mqttClient, OTA_ATTRIBUTES_RESPONSE_TOPIC, 1);
    if (attributesSubscription < 0 || responseSubscription < 0) {
      Serial.println("Could not subscribe to CoreIOT OTA attributes.");
    }
    const char request[] =
        "{\"sharedKeys\":\"fw_title,fw_version,fw_checksum,fw_checksum_algorithm,fw_size\"}";
    if (esp_mqtt_client_publish(mqttClient, OTA_ATTRIBUTES_REQUEST_TOPIC, request, 0, 1, 0) < 0) {
      Serial.println("Could not request CoreIOT OTA shared attributes.");
    }
    publishFirmwareInfo();
    return;
  }
  if (eventId == MQTT_EVENT_DISCONNECTED) {
    coreIotConnected = false;
    pendingBootStatusMessageId = 0;
    pendingBootStatusAcknowledged = false;
    Serial.println("CoreIOT MQTT disconnected.");
    return;
  }
  if (eventId == MQTT_EVENT_PUBLISHED) {
    if (event->msg_id == pendingBootStatusMessageId && pendingBootStatusMessageId > 0) {
      pendingBootStatusAcknowledged = true;
    }
    return;
  }
  if (eventId == MQTT_EVENT_ERROR) {
    Serial.println("CoreIOT MQTT transport/authentication error.");
    return;
  }
  if (eventId != MQTT_EVENT_DATA) return;

  if (event->current_data_offset == 0) {
    mqttMessageTopic = event->topic != nullptr
                           ? String(event->topic, event->topic_len)
                           : String();
    mqttMessagePayload = "";
    discardMqttMessage = event->total_data_len <= 0 ||
                         static_cast<size_t>(event->total_data_len) > MAX_OTA_MESSAGE_SIZE;
  }
  if (discardMqttMessage) {
    if (event->current_data_offset + event->data_len >= event->total_data_len) {
      Serial.println("Discarded oversized CoreIOT attributes message.");
      discardMqttMessage = false;
    }
    return;
  }
  mqttMessagePayload.concat(event->data, event->data_len);
  if (event->current_data_offset + event->data_len != event->total_data_len) return;

  if (mqttMessageTopic == OTA_ATTRIBUTES_TOPIC ||
      mqttMessageTopic == OTA_ATTRIBUTES_RESPONSE_TOPIC) {
    queueOtaAssignment(mqttMessagePayload.c_str(), mqttMessagePayload.length());
  }
}

bool isUnconfigured(const char *value) {
  return value == nullptr || value[0] == '\0' || strstr(value, "YOUR_") != nullptr;
}

void startCoreIotMqtt() {
  if (isUnconfigured(COREIOT_HOST) || isUnconfigured(COREIOT_MQTT_CLIENT_ID) ||
      isUnconfigured(COREIOT_MQTT_USERNAME) || isUnconfigured(COREIOT_HTTP_ACCESS_TOKEN)) {
    Serial.println("CoreIOT OTA not started: configure the ignored coreiot_secrets.h.");
    return;
  }

  esp_mqtt_client_config_t config = {};
  config.host = COREIOT_HOST;
  config.port = COREIOT_MQTT_PORT;
  config.transport = MQTT_TRANSPORT_OVER_SSL;
  config.client_id = COREIOT_MQTT_CLIENT_ID;
  config.username = COREIOT_MQTT_USERNAME;
  config.password = COREIOT_MQTT_PASSWORD;
  config.cert_pem = COREIOT_TLS_ROOT_CA;
  config.keepalive = 60;
  config.network_timeout_ms = 10000;
  config.buffer_size = MAX_OTA_MESSAGE_SIZE;
  config.protocol_ver = MQTT_PROTOCOL_V_3_1_1;

  mqttClient = esp_mqtt_client_init(&config);
  if (mqttClient == nullptr) {
    Serial.println("Could not initialize CoreIOT MQTT client.");
    return;
  }
  if (esp_mqtt_client_register_event(mqttClient, MQTT_EVENT_ANY, onCoreIotMqttEvent, nullptr) != ESP_OK ||
      esp_mqtt_client_start(mqttClient) != ESP_OK) {
    Serial.println("Could not start CoreIOT MQTT client.");
    esp_mqtt_client_destroy(mqttClient);
    mqttClient = nullptr;
  }
}

void readPendingBootResult() {
  otaPreferencesReady = otaPreferences.begin("coreiot-ota", false);
  if (!otaPreferencesReady) {
    Serial.println("Could not read OTA boot status from NVS.");
    return;
  }
  pendingBootReport = otaPreferences.getBool("pending", false);
  if (pendingBootReport) pendingBootVersion = otaPreferences.getString("version", "");
}

void reportPendingBootResult() {
  if (pendingBootStatusAcknowledged) {
    otaPreferences.remove("pending");
    otaPreferences.remove("title");
    otaPreferences.remove("version");
    pendingBootReport = false;
    pendingBootStatusMessageId = 0;
    pendingBootStatusAcknowledged = false;
  }
  if (pendingBootReport && !pendingBootSerialReported) {
    const bool targetBooted = pendingBootVersion == FIRMWARE_VERSION;
    Serial.printf("OTA result: %s; running firmware %s v%s; target v%s.\n",
                  targetBooted ? "UPDATED" : "FAILED", FIRMWARE_TITLE,
                  FIRMWARE_VERSION, pendingBootVersion.c_str());
    pendingBootSerialReported = true;
  }
  if (!pendingBootReport || !coreIotConnected || pendingBootStatusMessageId != 0) return;

  const bool targetBooted = pendingBootVersion == FIRMWARE_VERSION;
  const int messageId = publishOtaTelemetry(
      targetBooted ? "UPDATED" : "FAILED", pendingBootVersion.c_str(),
      targetBooted ? "" : "Booted firmware version does not match OTA target");
  if (messageId >= 0) pendingBootStatusMessageId = messageId;
}

void applyQueuedOtaAssignment() {
  if (otaAssignmentQueue == nullptr || otaInProgress || otaFailureLock || !coreIotConnected) return;
  OtaAssignment assignment = {};
  if (xQueueReceive(otaAssignmentQueue, &assignment, 0) != pdTRUE) return;

  otaTargetVersion = assignment.version;
  const coreiot_ota::PackageMetadata package = {
      assignment.title,
      assignment.version,
      assignment.checksum,
      assignment.checksumAlgorithm,
      assignment.size};
  if (!coreiot_ota::applyFirmwarePackage(
          COREIOT_HOST, COREIOT_HTTP_ACCESS_TOKEN, COREIOT_TLS_ROOT_CA,
          package, setOtaSafety, reportOtaState)) {
    Serial.printf("CoreIOT OTA package was not applied: %s\n", coreiot_ota::lastError());
  }
}

void setup() {
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
  pinMode(MOTOR_IN3, OUTPUT);
  pinMode(MOTOR_IN4, OUTPUT);
  Serial.begin(115200);
  setMotor(false);
  Serial.printf("Firmware: %s v%s\n", FIRMWARE_TITLE, FIRMWARE_VERSION);

  otaAssignmentQueue = xQueueCreate(1, sizeof(OtaAssignment));
  if (otaAssignmentQueue == nullptr) {
    Serial.println("Could not create CoreIOT OTA assignment queue.");
  }
  readPendingBootResult();

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  server.on("/", HTTP_GET, []() {
    String page = FPSTR(PAGE);
    page.replace("{{FIRMWARE_TITLE}}", FIRMWARE_TITLE);
    page.replace("{{FIRMWARE_VERSION}}", FIRMWARE_VERSION);
    server.send(200, "text/html; charset=utf-8", page);
  });
  server.on("/api/status", HTTP_GET, []() {
    server.sendHeader("Cache-Control", "no-store");
    server.send(200, "application/json", motorRunning ? "{\"motorRunning\":true}" : "{\"motorRunning\":false}");
  });
  server.on("/api/motor", HTTP_POST, []() {
    if (!server.hasArg("run") || (server.arg("run") != "0" && server.arg("run") != "1")) {
      server.send(400, "text/plain", "Invalid command");
      return;
    }
    if (!setMotor(server.arg("run") == "1")) {
      server.send(409, "text/plain", "OTA update in progress");
      return;
    }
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
    Serial.printf("Wi-Fi DNS: %s\n", WiFi.dnsIP().toString().c_str());
    wifiReported = true;
  } else if (WiFi.status() != WL_CONNECTED) {
    wifiReported = false;
  }
  if (WiFi.status() == WL_CONNECTED && !coreIotMqttStartAttempted) {
    coreIotMqttStartAttempted = true;
    startCoreIotMqtt();
  }
  if (WiFi.status() != WL_CONNECTED && millis() - lastReconnect >= 15000) {
    lastReconnect = millis();
    WiFi.reconnect();
  }
  reportPendingBootResult();
  applyQueuedOtaAssignment();
}
