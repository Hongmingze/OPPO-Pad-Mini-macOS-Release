// SPDX-License-Identifier: BSD-2-Clause-Patent
// iPadOS 27 (24A446) only: marks bezel contacts with kIOHIDDigitizerEventFromEdgeTip by wrapping
// IOHIDEventDriver::dispatchEvent on the one instance that serves our touch screen. See
// Opd2515EdgeTip.h for why. Method from K1ym/UniXNU-wuji, scripts/wuji_hid_input.cpp.
//
// The instance's vtable is copied only after all 220 signed entries match the table below; on any
// difference nothing is touched and plain touch keeps working without edge gestures.
#pragma once

#include <libkern/c++/OSArray.h>
#include <ptrauth.h>

#include "Opd2515EdgeTip.h"

namespace opd2515_edge {

enum : unsigned { kSlotGetType = 18, kSlotGetInteger = 23, kSlotSetInteger = 24, kSlotGetFixed = 25, kSlotDispatch = 198 };
enum : uint16_t { kDivGetType = 0x8758, kDivGetInteger = 0x02c5, kDivSetInteger = 0x130e, kDivGetFixed = 0xf637 };
constexpr uint16_t kVptrDiscriminator = 0xcda1;
// IOHIDEventTypes.h: digitizer event type and its fields.
enum : uint32_t {
    kTypeDigitizer = 11, kFieldX = 0x000b0000u, kFieldY = 0x000b0001u, kFieldIndex = 0x000b0005u,
    kFieldMask = 0x000b0007u, kFieldTouch = 0x000b0009u, kMaskFromEdgeTip = 0x800u,
};

static const uint16_t kSlotDiversity[] = {
    0x3771, 0x56b7, 0xbaa2, 0x3607, 0x2e4a, 0x3a87, 0x89a9, 0xfffc, 0xfc74, 0x5635,
    0xbe60, 0x32e5, 0x9209, 0x4a6a, 0xedc5, 0x5c68, 0x6a10, 0x7a2a, 0xaf75, 0x137e,
    0x0655, 0x43aa, 0x12e9, 0x4578, 0x4275, 0xff53, 0x1814, 0x122e, 0x13f6, 0x1d35,
    0xacb1, 0x7eb0, 0x1262, 0x82eb, 0x164e, 0x37a5, 0xb659, 0x6c51, 0xa20f, 0xb3b6,
    0x6bcb, 0x5a20, 0x5062, 0x00d7, 0x7c85, 0x8a26, 0x3539, 0x688b, 0x1e60, 0x1955,
    0x0689, 0xc256, 0xa383, 0xf021, 0x1f0a, 0xb4bb, 0x8ffc, 0xb5b9, 0x8764, 0x5d96,
    0x80d9, 0x0c9c, 0x5d0a, 0xcbcc, 0x617d, 0x848a, 0x2312, 0x3540, 0xc257, 0x3025,
    0x9fc2, 0x5038, 0xc666, 0x6cc3, 0x550c, 0xa19a, 0xa51b, 0x4577, 0x573c, 0x1a4e,
    0x6c3d, 0xb049, 0xc4b2, 0xc90d, 0x7d59, 0x4897, 0x3c68, 0xb085, 0x4529, 0x639f,
    0xccfb, 0x55eb, 0xe933, 0xaec3, 0x5ec5, 0x5219, 0xc6b2, 0x8a43, 0x4a20, 0xd9f2,
    0x981a, 0xa27f, 0xc4f9, 0x6b87, 0x60a1, 0x7e78, 0x36aa, 0x86ef, 0x9be9, 0x7318,
    0x93b7, 0x638e, 0x61a6, 0x9175, 0x136b, 0xdb58, 0x4a31, 0x0988, 0x5393, 0xabe0,
    0x0ad9, 0x6c99, 0xd52d, 0xe213, 0x308f, 0xd78d, 0x3a1d, 0xa390, 0x240b, 0x1b89,
    0x8d3c, 0x2652, 0x7f14, 0x0759, 0x63c4, 0x800f, 0x9cc2, 0x02ac, 0x785f, 0xcc6b,
    0x82cd, 0x808e, 0x37ce, 0xa4c7, 0xe8de, 0xa343, 0x4bc0, 0xf8a6, 0xac7f, 0x7974,
    0xea1b, 0x4b35, 0x9eb4, 0x595a, 0x5b2b, 0x699e, 0x2b52, 0xf40e, 0x0ddb, 0x0f88,
    0x8700, 0x36c3, 0x058e, 0xf16e, 0x3a71, 0xda1e, 0x10b6, 0x8654, 0x96c3, 0x4cb5,
    0x19b8, 0x6518, 0x5717, 0xd2bf, 0x09fa, 0xad91, 0xd335, 0x4902, 0xae57, 0xaad9,
    0x5299, 0xe604, 0x8660, 0x0189, 0xc3de, 0x41f6, 0x5c1e, 0xb54e, 0xef25, 0x4bdd,
    0xefa8, 0x9835, 0xae71, 0x67cf, 0xa85e, 0x7b4f, 0x4abb, 0xc0d0, 0x1134, 0x7eca,
    0xf128, 0xc748, 0xa49a, 0xde1d, 0x90ba, 0xea29, 0xce88, 0xc62d, 0x0078, 0x0dce,
    0x454b, 0xc58b, 0xe23b, 0x2684, 0xcca1, 0xfe11, 0x69fc, 0xaaca, 0x6518, 0x7547,
};
constexpr unsigned kDriverSlots = sizeof(kSlotDiversity) / sizeof(kSlotDiversity[0]);
static_assert(kDriverSlots == 220u && kSlotDispatch < kDriverSlots, "24A446 IOHIDEventDriver vtable");

alignas(16) static void *gWrapped[kDriverSlots];
static void (*gOrigDispatch)(IOService *, OSObject *, IOOptionBits) = nullptr;
static State gState = {};
static volatile uint32_t gInstall = 0u;    // 0 not tried, 1 other class, 2 vtable differs, 3 installed
static volatile uint32_t gBadSlot = 0u;
static volatile uint32_t gCalls = 0u, gMarked = 0u;

static void **vtableOf(void *object) {
    return reinterpret_cast<void **>(ptrauth_auth_data(
        *reinterpret_cast<void **>(object), ptrauth_key_process_independent_data,
        ptrauth_blend_discriminator(object, kVptrDiscriminator)));
}

template <typename R, typename... A>
static R callSlot(void *object, unsigned slot, uint16_t diversity, A... args) {
    void **entry = vtableOf(object) + slot;
    void *fn = ptrauth_auth_and_resign(*entry, ptrauth_key_function_pointer,
                                       ptrauth_blend_discriminator(entry, diversity),
                                       ptrauth_key_function_pointer, 0);
    return reinterpret_cast<R (*)(void *, A...)>(fn)(object, args...);
}

static int32_t getInteger(void *event, uint32_t field) {
    return callSlot<int32_t, uint32_t, IOOptionBits>(event, kSlotGetInteger, kDivGetInteger, field, 0);
}

static void addEdgeMask(void *event) {
    callSlot<void, uint32_t, int32_t, IOOptionBits>(event, kSlotSetInteger, kDivSetInteger, kFieldMask,
        static_cast<int32_t>(static_cast<uint32_t>(getInteger(event, kFieldMask)) | kMaskFromEdgeTip), 0);
}

static bool markContact(void *event) {
    if (callSlot<uint32_t, IOOptionBits>(event, kSlotGetType, kDivGetType, 0) != kTypeDigitizer) return false;
    const int32_t x = callSlot<int32_t, uint32_t, IOOptionBits>(event, kSlotGetFixed, kDivGetFixed, kFieldX, 0);
    const int32_t y = callSlot<int32_t, uint32_t, IOOptionBits>(event, kSlotGetFixed, kDivGetFixed, kFieldY, 0);
    if (!track(gState, static_cast<uint32_t>(getInteger(event, kFieldIndex)), getInteger(event, kFieldTouch) != 0, x, y)) {
        return false;
    }
    addEdgeMask(event);
    return true;
}

static void dispatchWrapped(IOService *self, OSObject *event, IOOptionBits options) {
    __atomic_fetch_add(&gCalls, 1u, __ATOMIC_RELAXED);
    if (event && callSlot<uint32_t, IOOptionBits>(event, kSlotGetType, kDivGetType, 0) == kTypeDigitizer) {
        // IOHIDEvent::_children, first member after OSObject's own fields and _data.
        OSArray *children = *reinterpret_cast<OSArray **>(reinterpret_cast<uint8_t *>(event) + 24);
        bool any = false;
        if (children && OSDynamicCast(OSArray, children)) {
            for (unsigned i = 0, n = children->getCount(); i < n; ++i) {
                OSObject *child = children->getObject(i);
                if (child && child->metaCast("IOHIDEvent")) any |= markContact(child);
            }
            if (any) addEdgeMask(event);
        } else if (!children) {
            any = markContact(event);
        }
        if (any) __atomic_fetch_add(&gMarked, 1u, __ATOMIC_RELAXED);
    }
    gOrigDispatch(self, event, options);
}

static void install(IORegistryEntry *driver) {
    if (!driver || gOrigDispatch || __atomic_load_n(&gInstall, __ATOMIC_ACQUIRE) != 0u) return;
    if (strcmp(driver->getMetaClass()->getClassName(), "IOHIDEventDriver") != 0) {
        __atomic_store_n(&gInstall, 1u, __ATOMIC_RELEASE);
        IOLog("OPD2515-HID(touch): edge gestures off: driver is %s\n", driver->getMetaClass()->getClassName());
        return;
    }
    void **table = vtableOf(driver);
    for (unsigned i = 0; i < kDriverSlots; ++i) {
        void *entry = table[i];
        void *fn = ptrauth_strip(entry, ptrauth_key_function_pointer);
        if (!entry || ptrauth_sign_unauthenticated(fn, ptrauth_key_function_pointer,
                          ptrauth_blend_discriminator(&table[i], kSlotDiversity[i])) != entry) {
            gBadSlot = i;
            __atomic_store_n(&gInstall, 2u, __ATOMIC_RELEASE);
            IOLog("OPD2515-HID(touch): edge gestures off: event driver vtable differs at slot %u\n", i);
            return;
        }
        void *use = (i == kSlotDispatch)
            ? ptrauth_strip(reinterpret_cast<void *>(&dispatchWrapped), ptrauth_key_function_pointer) : fn;
        gWrapped[i] = ptrauth_sign_unauthenticated(use, ptrauth_key_function_pointer,
                          ptrauth_blend_discriminator(&gWrapped[i], kSlotDiversity[i]));
    }
    gOrigDispatch = reinterpret_cast<void (*)(IOService *, OSObject *, IOOptionBits)>(ptrauth_sign_unauthenticated(
        ptrauth_strip(table[kSlotDispatch], ptrauth_key_function_pointer), ptrauth_key_function_pointer, 0));
    __asm__ volatile("dmb ish" ::: "memory");
    *reinterpret_cast<void **>(driver) = ptrauth_sign_unauthenticated(
        static_cast<void *>(gWrapped), ptrauth_key_process_independent_data,
        ptrauth_blend_discriminator(driver, kVptrDiscriminator));
    __atomic_store_n(&gInstall, 3u, __ATOMIC_RELEASE);
    IOLog("OPD2515-HID(touch): edge gestures on (%u slots checked)\n", kDriverSlots);
}

} // namespace opd2515_edge
