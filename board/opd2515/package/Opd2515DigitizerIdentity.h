// SPDX-License-Identifier: BSD-2-Clause-Patent
// Zero-kernel-dependency part of how the touch screen names its display, shared by Opd2515TouchHid.cpp,
// tests/touch_host_test.cpp and tests/ipados_touch_host_test.cpp.
//
// macOS finds the display of a digitizer by "displayUUID" (the framebuffer's IOMFBUUID) and ignores a digitizer
// without one. In iPadOS 27 the built-in display has no UUID: backboardd files a digitizer that names one under an
// external display, where SpringBoard has no windows, hit-test regions or system gestures, and every touch is lost.
#pragma once

#include <stdint.h>
#include <string.h>

#include "Opd2515TouchProto.h"

namespace opd2515_digitizer {

constexpr bool kNamesDisplay = !OPD2515_IPADOS;

// What an event driver has to show; uuid is null when it has no "displayUUID".
inline bool identityOk(uint32_t page, uint32_t usage, uint32_t wantedUsage, const char *uuid, const char *ownUuid) {
    if (page != 0x0du || usage != wantedUsage) return false;
    return kNamesDisplay ? uuid && strcmp(uuid, ownUuid) == 0 : !uuid;
}

} // namespace opd2515_digitizer
