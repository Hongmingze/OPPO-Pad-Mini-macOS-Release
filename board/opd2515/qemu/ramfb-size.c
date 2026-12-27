// SPDX-License-Identifier: BSD-2-Clause-Patent
//
// UEFI driver for QEMU: a ramfb frame buffer of the size in the fw_cfg item opt/opd2515/size ("1680x2520"). The firmware's own driver ends at
// 1024x768. Every GOP describes the new buffer from then on, so UniXNU, DarwinBoot and the kernel use it. Without the item it does nothing.
// Method from xVanTuring/UniXNU-qemu, package/QemuRamfbPkg. Built without EDK2 by scripts/ipados_qemu.py.
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32; typedef unsigned long long u64;
typedef struct { u32 a; u16 b, c; u8 d[8]; } Guid;
typedef struct { u32 version, width, height, format, mask[4], stride; } Info;
typedef struct { u32 maxMode, mode; Info *info; u64 infoSize, base, size; } Mode;
typedef struct Gop { u64 (*query)(struct Gop *, u32, u64 *, Info **); u64 (*set)(struct Gop *, u32); void *blt; Mode *mode; } Gop;
typedef struct { u8 header[24]; void *call[38]; } Services;      // EFI_BOOT_SERVICES: 2 AllocatePages, 5 AllocatePool, 16 HandleProtocol, 36 LocateHandleBuffer
typedef struct { u8 upToServices[96]; Services *boot; } System;

#define CFG 0x09020000ull       /* data +0, selector +8, DMA address +16; selector, sizes and DMA records are big-endian */
#define ERROR(n) (0x8000000000000000ull | (n))
static Services *gBoot;
static Info gInfo;
static u32 *gFrame;

static u8 in8(void) { return *(volatile u8 *)CFG; }
static u32 in32(void) { u32 v = 0; for (int i = 0; i < 4; ++i) v = v << 8 | in8(); return v; }
static void select(u16 key) { *(volatile u16 *)(CFG + 8) = __builtin_bswap16(key); }

static u16 find(const char *name, u32 *size) {
    select(0x19);
    for (u32 n = in32(); n != 0 && n < 1024; --n) {
        char text[56];
        *size = in32();
        u16 key = (u16)(in8() << 8); key |= in8(); in8(); in8();
        for (int i = 0; i < 56; ++i) text[i] = (char)in8();
        int i = 0;
        while (name[i] && text[i] == name[i]) ++i;
        if (!name[i] && !text[i]) return key;
    }
    return 0;
}

static u64 query(Gop *g, u32 mode, u64 *size, Info **out) {
    (void)g;
    if (mode || !size || !out) return ERROR(2);
    u64 rc = ((u64 (*)(u32, u64, void **))gBoot->call[5])(4, sizeof(Info), (void **)out);
    if (rc) return rc;
    for (u32 i = 0; i < sizeof(Info) / 4; ++i) ((volatile u32 *)*out)[i] = ((u32 *)&gInfo)[i];
    *size = sizeof(Info);
    return 0;
}
static u64 set(Gop *g, u32 mode) { (void)g; return mode ? ERROR(3) : 0; }

static u64 blt(Gop *g, u32 *buf, u32 op, u64 sx, u64 sy, u64 dx, u64 dy, u64 w, u64 h, u64 delta) {
    (void)g;
    const u64 stride = gInfo.stride, across = delta ? delta / 4 : w;
    if (!w || !h || op > 3 || (op != 3 && !buf)) return ERROR(2);
    if (op != 0 && op != 2 && (sx + w > gInfo.width || sy + h > gInfo.height)) return ERROR(2);
    if (op != 1 && (dx + w > gInfo.width || dy + h > gInfo.height)) return ERROR(2);
    for (u64 n = 0; n < h; ++n) {
        const u64 y = op == 3 && dy > sy ? h - 1 - n : n;
        volatile u32 *to = op == 1 ? buf + (dy + y) * across + dx : gFrame + (dy + y) * stride + dx;
        const volatile u32 *from = op == 0 ? buf : op == 2 ? buf + (sy + y) * across + sx : gFrame + (sy + y) * stride + sx;
        for (u64 n2 = 0; n2 < w; ++n2) { const u64 x = op == 3 && dx > sx ? w - 1 - n2 : n2; to[x] = from[op == 0 ? 0 : x]; }
    }
    return 0;
}

u64 DriverEntry(void *image, System *system) {
    static struct { u32 control, length; u64 address; } dma __attribute__((aligned(16)));
    static struct __attribute__((packed)) { u64 address; u32 format, flags, width, height, stride; } config;
    static Guid gop = { 0x9042a9de, 0x23dc, 0x4a38, { 0x96, 0xfb, 0x7a, 0xde, 0xd0, 0x80, 0x51, 0x6a } };
    u32 size, value[2] = { 0, 0 };
    (void)image;
    gBoot = system->boot;
    u16 key = find("opt/opd2515/size", &size);
    if (!key || size > 15) return 0;
    select(key);
    for (u32 i = 0, at = 0; i < size; ++i) { const u8 c = in8(); if (c == 'x') at = 1; else if (c >= '0' && c <= '9') value[at] = value[at] * 10 + c - '0'; }
    if (value[0] < 320 || value[1] < 240 || value[0] > 4096 || value[1] > 4096) return 0;
    key = find("etc/ramfb", &size);
    u64 count = 0, base = 0;
    void **handles = 0;
    if (!key || ((u64 (*)(u32, Guid *, void *, u64 *, void ***))gBoot->call[36])(2, &gop, 0, &count, &handles) || !count) return 0;
    const u64 bytes = (u64)value[0] * value[1] * 4;
    u64 rc = ((u64 (*)(u32, u32, u64, u64 *))gBoot->call[2])(0, 0, (bytes + 4095) / 4096, &base);     // reserved memory: the kernel leaves it alone
    if (rc) return rc;
    gFrame = (u32 *)base;
    for (u64 i = 0; i < bytes / 4; ++i) ((volatile u32 *)gFrame)[i] = 0;
    config.address = __builtin_bswap64(base); config.format = __builtin_bswap32(0x34325258); config.flags = 0;       // XR24
    config.width = __builtin_bswap32(value[0]); config.height = __builtin_bswap32(value[1]); config.stride = __builtin_bswap32(value[0] * 4);
    dma.length = __builtin_bswap32(sizeof(config)); dma.address = __builtin_bswap64((u64)&config);
    dma.control = __builtin_bswap32((u32)key << 16 | 0x18);     // select, write
    __asm__ volatile("dsb sy" ::: "memory");
    *(volatile u64 *)(CFG + 16) = __builtin_bswap64((u64)&dma);
    for (u32 i = 0; i < 10000000 && (__builtin_bswap32(*(volatile u32 *)&dma.control) & ~1u); ++i) {}
    if (*(volatile u32 *)&dma.control) return ERROR(7);
    gInfo.version = 0; gInfo.width = value[0]; gInfo.height = value[1]; gInfo.format = 1; gInfo.stride = value[0];
    for (u64 i = 0; i < count; ++i) {
        Gop *g = 0;
        if (((u64 (*)(void *, Guid *, void **))gBoot->call[16])(handles[i], &gop, (void **)&g) || !g || !g->mode) continue;
        g->query = query; g->set = set; g->blt = (void *)blt;
        g->mode->maxMode = 1; g->mode->mode = 0; g->mode->info = &gInfo; g->mode->infoSize = sizeof(gInfo); g->mode->base = base; g->mode->size = bytes;
    }
    return 0;
}
