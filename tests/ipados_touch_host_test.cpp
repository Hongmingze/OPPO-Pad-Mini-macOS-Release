// SPDX-License-Identifier: BSD-2-Clause-Patent
// Touch path of the iPadOS build, compiled from the same headers as the kernel driver: ten contacts per
// report, no left/right guard band by default, which contacts count as coming from the bezel, and that the
// touch screen does not name a display.
#define OPD2515_IPADOS 1

#include "Opd2515DigitizerIdentity.h"
#include "Opd2515EdgeTip.h"
#include "Opd2515TouchHbp.h"
#include "Opd2515TouchProto.h"

#include <assert.h>
#include <stdio.h>

using namespace opd2515_touch;

static uint16_t rdLe16(const uint8_t *p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }

static void testTenContactsKeepTheirSlots() {
    static_assert(kMaxContacts == 10u && kTouchReportLen == 1u + 10u * 8u + 3u, "ten contacts of eight bytes");
    TouchSlotState st;
    initTouchSlotState(st);
    uint8_t rep[kTouchReportLen] = {};
    int32_t xs[10], ys[10], ids[10];
    for (int32_t i = 0; i < 10; ++i) { ids[i] = 9 - i; xs[i] = 100 + ids[i] * 150; ys[i] = 200 + ids[i] * 200; }
    assert(encodeTouchReport(st, 10, xs, ys, ids, nullptr, 7, rep));
    for (uint32_t s = 0; s < 10; ++s) {
        const uint8_t *c = rep + 1 + s * 8;
        assert(c[0] == 0x07 && c[1] == s && rdLe16(c + 2) == 100 + s * 150 && rdLe16(c + 4) == 200 + s * 200);
    }
    assert(rdLe16(rep + 81) == 7 && rep[83] == 10);

    // The sixth to tenth finger lift, the first five stay.
    int32_t left[5] = {0, 1, 2, 3, 4};
    assert(encodeTouchReport(st, 5, xs, ys, left, nullptr, 8, rep));
    for (uint32_t s = 0; s < 10; ++s) assert((rep[1 + s * 8] & kFlagTip) == (s < 5 ? 1 : 0));
    assert(rep[83] == 5);
    printf("  [PASS] ten contacts keep their slots\n");
}

// Fractions as IOHIDEventDriver computes them from a pixel.
static int32_t fx(int32_t px, int32_t size) { return static_cast<int32_t>((static_cast<int64_t>(px) << 16) / (size - 1)); }

static bool land(int32_t px, int32_t py) {
    opd2515_edge::State st = {};
    return opd2515_edge::track(st, 0, true, fx(px, 1680), fx(py, 2520));
}

static void testEdgeBands() {
    assert(land(0, 1260) && land(20, 1260) && !land(40, 1260));               // left
    assert(land(1679, 1260) && land(1659, 1260) && !land(1639, 1260));        // right
    assert(land(840, 0) && land(840, 10) && !land(840, 24));                  // top
    assert(land(840, 2519) && land(840, 2512) && !land(840, 2500));           // bottom: the Dock is above it
    assert(!land(840, 1260));
    printf("  [PASS] edge bands\n");
}

static void testEdgeIsDecidedOnLanding() {
    opd2515_edge::State st = {};
    const int32_t midY = fx(1260, 2520), mid = fx(840, 1680), edge = fx(3, 1680);
    // From the bezel inwards: marked to the end, the lifting report included.
    assert(opd2515_edge::track(st, 9, true, edge, midY));
    assert(opd2515_edge::track(st, 9, true, mid, midY));
    assert(opd2515_edge::track(st, 9, false, mid, midY));
    assert(!opd2515_edge::track(st, 9, false, mid, midY));                    // idle slot in the next report
    // The same slot again, now from the middle out to the bezel: never marked.
    assert(!opd2515_edge::track(st, 9, true, mid, midY));
    assert(!opd2515_edge::track(st, 9, true, edge, midY));
    assert(!opd2515_edge::track(st, 9, false, edge, midY));
    // An idle slot that reports its old bezel position does not count, neighbours are independent.
    assert(!opd2515_edge::track(st, 3, false, edge, midY));
    assert(opd2515_edge::track(st, 2, true, edge, midY) && !opd2515_edge::track(st, 3, true, mid, midY));
    assert(!opd2515_edge::track(st, 64, true, edge, midY));                   // out of range
    printf("  [PASS] edge is decided on landing\n");
}

// backboardd (24A446) files a digitizer with a "displayUUID" under an external display, and no touch arrives.
static void testTouchScreenNamesNoDisplay() {
    using opd2515_digitizer::identityOk;
    const char *own = "88084CF6-9DE0-5A93-8D3E-2D5CEB658E6A";
    static_assert(!opd2515_digitizer::kNamesDisplay, "the built-in display of iPadOS has no UUID");
    assert(identityOk(0x0d, 0x04, 0x04, nullptr, own));
    assert(!identityOk(0x0d, 0x04, 0x04, own, own));
    assert(!identityOk(0x01, 0x04, 0x04, nullptr, own) && !identityOk(0x0d, 0x02, 0x04, nullptr, own));
    printf("  [PASS] the touch screen names no display\n");
}

int main() {
    printf("ipados_touch_host_test\n");
    testTenContactsKeepTheirSlots();
    testEdgeBands();
    testEdgeIsDecidedOnLanding();
    testTouchScreenNamesNoDisplay();
    printf("ipados_touch_host_test: 4 suites PASS\n");
    return 0;
}
