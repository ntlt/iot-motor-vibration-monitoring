#pragma once

#include <stdint.h>

namespace coreiot_ota {

struct PackageMetadata {
  const char *title;
  const char *version;
  const char *checksum;
  const char *checksumAlgorithm;
  uint32_t size;
};

using SafetyCallback = bool (*)(bool otaActive);
using StateCallback = void (*)(const char *state, const char *detail);

bool applyFirmwarePackage(const char *host, const char *accessToken,
                          const char *rootCaPem, const PackageMetadata &package,
                          SafetyCallback setOtaSafety, StateCallback reportState);
const char *lastError();

}
