// SPDX-License-Identifier: BSD-2-Clause-Patent
// Zero-kernel-dependency part of the iPadOS touch path, shared by Opd2515TouchHid.cpp and
// tests/ipados_touch_host_test.cpp.
//
// iPadOS starts its system gestures (home, app switcher, Control Centre) only from contacts whose
// digitizer event carries kIOHIDDigitizerEventFromEdgeTip. Apple's own touch driver sets it; a plain
// HID touch screen has no usage for it, so the driver marks contacts that land on the bezel.
#pragma once

#include <stdint.h>

#include "Opd2515TouchProto.h"

namespace opd2515_edge {

constexpr uint32_t kContacts = 64u;
// Panel is 1680x2520 at scale 2, ~343 PPI. The bottom band stays below the Dock icons, or a tap on the
// Dock would be taken for the start of a home gesture.
constexpr int32_t kSidePx   = 24;
constexpr int32_t kTopPx    = 14;
constexpr int32_t kBottomPx = 10;

// x, y are the event's 16.16 fixed-point fractions of the panel (0..65536), portrait.
inline bool onEdge(int32_t x, int32_t y) {
    constexpr int32_t kOne  = 65536;
    constexpr int32_t kW    = opd2515_touch::kPanelMaxX + 1;
    constexpr int32_t kH    = opd2515_touch::kPanelMaxY + 1;
    constexpr int32_t side  = (kSidePx * kOne) / kW;
    constexpr int32_t top   = (kTopPx * kOne) / kH;
    constexpr int32_t bottom = (kBottomPx * kOne) / kH;
    return x <= side || x >= kOne - side || y <= top || y >= kOne - bottom;
}

struct State {
    bool down[kContacts];
    bool edged[kContacts];
};

// One contact of one report. The answer is fixed where the finger lands and holds until it lifts, the
// lifting report included; a finger that slides onto the bezel later does not become an edge touch.
inline bool track(State &st, uint32_t index, bool touching, int32_t x, int32_t y) {
    if (index >= kContacts) return false;
    if (touching && !st.down[index]) st.edged[index] = onEdge(x, y);
    const bool edged = st.edged[index] && (touching || st.down[index]);
    st.down[index] = touching;
    if (!touching) st.edged[index] = false;
    return edged;
}

} // namespace opd2515_edge
