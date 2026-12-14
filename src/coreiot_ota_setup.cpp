#include "coreiot_ota_setup.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Update.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_ota_ops.h>
#include <mbedtls/sha256.h>

#include <cstring>

namespace coreiot_ota {
namespace {

String errorMessage;
constexpr uint32_t READ_TIMEOUT_MS = 30000;
constexpr char OTA_PREFERENCES_NAMESPACE[] = "coreiot-ota";

String encodeUrlComponent(const char *value) {
  const char hex[] = "0123456789ABCDEF";
  String encoded;
  for (size_t i = 0; value[i] != '\0'; ++i) {
    const uint8_t c = static_cast<uint8_t>(value[i]);
    if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
        (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~') {
      encoded += static_cast<char>(c);
    } else {
      encoded += '%';
      encoded += hex[c >> 4];
      encoded += hex[c & 0x0F];
    }
  }
  return encoded;
}

bool validPackage(const char *host, const char *token, const char *rootCaPem,
                  const PackageMetadata &package) {
  return host != nullptr && host[0] != '\0' &&
         token != nullptr && token[0] != '\0' &&
         rootCaPem != nullptr && rootCaPem[0] != '\0' &&
         package.title != nullptr && strcmp(package.title, "yolouno-motor") == 0 &&
         package.version != nullptr && package.version[0] != '\0' &&
         package.checksum != nullptr && package.checksum[0] != '\0' &&
         package.checksumAlgorithm != nullptr &&
         strcasecmp(package.checksumAlgorithm, "SHA256") == 0 &&
         package.size > 0;
}

String digestToHex(const uint8_t digest[32]) {
  const char hex[] = "0123456789abcdef";
  String value;
  value.reserve(64);
  for (size_t i = 0; i < 32; ++i) {
    value += hex[digest[i] >> 4];
    value += hex[digest[i] & 0x0F];
  }
  return value;
}

bool failUpdate(HTTPClient &http, WiFiClientSecure &client, bool updateStarted,
                SafetyCallback setOtaSafety, StateCallback reportState,
                const String &message) {
  if (updateStarted) Update.abort();
  http.end();
  client.stop();
  if (setOtaSafety != nullptr) setOtaSafety(false);
  errorMessage = message;
  Serial.printf("CoreIOT OTA failed: %s\n", errorMessage.c_str());
  if (reportState != nullptr) reportState("FAILED", errorMessage.c_str());
  return false;
}

void clearPendingFirmwareResult() {
  Preferences preferences;
  if (!preferences.begin(OTA_PREFERENCES_NAMESPACE, false)) return;
  preferences.remove("pending");
  preferences.remove("title");
  preferences.remove("version");
  preferences.end();
}

}

const char *lastError() {
  return errorMessage.c_str();
}

bool applyFirmwarePackage(const char *host, const char *accessToken,
                          const char *rootCaPem, const PackageMetadata &package,
                          SafetyCallback setOtaSafety, StateCallback reportState) {
  errorMessage = "";
  if (!validPackage(host, accessToken, rootCaPem, package)) {
    errorMessage = "Invalid OTA host, credentials, metadata, or checksum algorithm";
    Serial.printf("CoreIOT OTA failed: %s\n", errorMessage.c_str());
    if (reportState != nullptr) reportState("FAILED", errorMessage.c_str());
    return false;
  }
  if (WiFi.status() != WL_CONNECTED) {
    errorMessage = "Wi-Fi is not connected";
    if (reportState != nullptr) reportState("FAILED", errorMessage.c_str());
    return false;
  }

  const esp_partition_t *nextPartition = esp_ota_get_next_update_partition(nullptr);
  if (nextPartition == nullptr || package.size > nextPartition->size) {
    errorMessage = "No OTA partition can hold this firmware image";
    if (reportState != nullptr) reportState("FAILED", errorMessage.c_str());
    return false;
  }
  if (setOtaSafety == nullptr || !setOtaSafety(true)) {
    errorMessage = "Could not place motor controls in OTA-safe state";
    if (reportState != nullptr) reportState("FAILED", errorMessage.c_str());
    return false;
  }
  if (reportState != nullptr) reportState("DOWNLOADING", "");

  WiFiClientSecure client;
  client.setCACert(rootCaPem);
  HTTPClient http;
  http.setTimeout(15000);
  http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);

  const String url = String("https://") + host + "/api/v1/" +
                     encodeUrlComponent(accessToken) + "/firmware?title=" +
                     encodeUrlComponent(package.title) + "&version=" +
                     encodeUrlComponent(package.version);
  if (!http.begin(client, url)) {
    return failUpdate(http, client, false, setOtaSafety, reportState,
                      "Could not initialize HTTPS firmware download");
  }

  const int responseCode = http.GET();
  if (responseCode != HTTP_CODE_OK) {
    return failUpdate(http, client, false, setOtaSafety, reportState,
                      String("Firmware download returned HTTP ") + responseCode);
  }
  const int contentLength = http.getSize();
  if (contentLength >= 0 && static_cast<uint32_t>(contentLength) != package.size) {
    return failUpdate(http, client, false, setOtaSafety, reportState,
                      "Firmware size does not match CoreIOT metadata");
  }

  mbedtls_sha256_context sha;
  mbedtls_sha256_init(&sha);
  if (mbedtls_sha256_starts_ret(&sha, 0) != 0) {
    mbedtls_sha256_free(&sha);
    return failUpdate(http, client, false, setOtaSafety, reportState,
                      "Could not initialize SHA256");
  }
  if (!Update.begin(package.size, U_FLASH)) {
    const String message = String("Could not begin OTA write: ") + Update.errorString();
    mbedtls_sha256_free(&sha);
    return failUpdate(http, client, false, setOtaSafety, reportState, message);
  }

  auto *stream = http.getStreamPtr();
  uint8_t buffer[1024];
  uint32_t received = 0;
  unsigned long lastDataAt = millis();
  while (received < package.size) {
    const int available = stream->available();
    if (available <= 0) {
      if (!http.connected() || millis() - lastDataAt > READ_TIMEOUT_MS) break;
      delay(1);
      continue;
    }

    const size_t requested = min(static_cast<size_t>(available),
                                 min(sizeof(buffer),
                                     static_cast<size_t>(package.size - received)));
    const size_t count = stream->readBytes(buffer, requested);
    if (count == 0 || Update.write(buffer, count) != count ||
        mbedtls_sha256_update_ret(&sha, buffer, count) != 0) {
      mbedtls_sha256_free(&sha);
      return failUpdate(http, client, true, setOtaSafety, reportState,
                        "Firmware write or checksum calculation failed");
    }
    received += count;
    lastDataAt = millis();
    delay(1);
  }
  if (received != package.size) {
    mbedtls_sha256_free(&sha);
    return failUpdate(http, client, true, setOtaSafety, reportState,
                      "Firmware download was incomplete");
  }
  if (reportState != nullptr) reportState("DOWNLOADED", "");

  uint8_t digest[32];
  if (mbedtls_sha256_finish_ret(&sha, digest) != 0) {
    mbedtls_sha256_free(&sha);
    return failUpdate(http, client, true, setOtaSafety, reportState,
                      "Could not finish SHA256 calculation");
  }
  mbedtls_sha256_free(&sha);
  if (!digestToHex(digest).equalsIgnoreCase(package.checksum)) {
    return failUpdate(http, client, true, setOtaSafety, reportState,
                      "Firmware SHA256 checksum mismatch");
  }

  http.end();
  client.stop();
  if (reportState != nullptr) reportState("VERIFIED", "");
  if (reportState != nullptr) reportState("UPDATING", "");
  Preferences preferences;
  if (!preferences.begin(OTA_PREFERENCES_NAMESPACE, false)) {
    return failUpdate(http, client, true, setOtaSafety, reportState,
                      "Could not save post-reboot OTA status");
  }
  const bool pendingResultSaved =
      preferences.putString("title", package.title) > 0 &&
      preferences.putString("version", package.version) > 0 &&
      preferences.putBool("pending", true) > 0;
  preferences.end();
  if (!pendingResultSaved) {
    clearPendingFirmwareResult();
    return failUpdate(http, client, true, setOtaSafety, reportState,
                      "Could not save post-reboot OTA status");
  }
  if (!Update.end() || !Update.isFinished()) {
    clearPendingFirmwareResult();
    const String message = String("Could not finalize OTA image: ") + Update.errorString();
    return failUpdate(http, client, false, setOtaSafety, reportState, message);
  }

  Serial.println("CoreIOT OTA image verified and installed; restarting.");
  delay(500);
  ESP.restart();
  return true;
}

}
