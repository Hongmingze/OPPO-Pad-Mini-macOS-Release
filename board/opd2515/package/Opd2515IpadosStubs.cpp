// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <mach/vm_types.h>
#include <sys/errno.h>
#include <string.h>
#include "Opd2515Camera.h"
#include "Opd2515Dp.h"
#include "Opd2515FastChg.h"
#include "Opd2515Flash.h"
#include "Opd2515PenChg.h"
#include "Opd2515PowerProto.h"
#include "Opd2515Rproc.h"
#include "Opd2515Sensors.h"
#include "Opd2515Sleep.h"
#include "Opd2515Usb.h"
#include "Opd2515Wifi.h"
#include "Opd2515WifiAwdlBridge.h"
#include "Opd2515WifiDiagProto.h"

namespace {
template <typename T> void clear(T *out) {
    if (out) *out = {};
}

void unavailable(char *buf, size_t cap) {
    if (buf && cap) strlcpy(buf, "unavailable", cap);
}
}

extern "C" {
// RamBlock retains the seed when XNU cannot prepare the pages for release.
bool ml_static_mfree_prepare(vm_offset_t, vm_size_t) { return false; }

// No host controller or PMIC message channel. USB rolls back failed host entry.
int opd2515_xhci_enter() { return -ENODEV; }
void opd2515_xhci_leave() {}
void opd2515_xhci_devon() {}
void opd2515_xhci_dump_status() {}
uint32_t opd2515_xhci_get_dev_count() { return 0; }
int opd2515_pmic_glink_register_owner(uint32_t, OpdPmicGlinkStateCb, OpdPmicGlinkRxCb, void *) {
    return -ENODEV;
}
int opd2515_pmic_glink_send(const void *, uint32_t) { return -ENODEV; }
int opd2515_pmic_glink_is_up() { return 0; }

// An absent external display is already idle.
int opd2515_dp_has_active_display() { return 0; }
int opd2515_dp_is_active() { return 0; }
int opd2515_dp_wants_4lane() { return 0; }
int opd2515_dp_get_enable_mode() { return 0; }
int opd2515_dp_set_enable_mode(int) { return -1; }
int opd2515_dp_set_mode(uint32_t) { return -1; }
bool opd2515_dp_get_link(Opd2515DpLink *) { return false; }
bool opd2515_dp_is_idle() { return true; }
bool opd2515_dp_rest() { return true; }
void opd2515_dp_on_altmode(uint8_t, uint8_t, uint8_t, uint8_t, uint8_t, int, int) {}
void opd2515_dp_stream(bool) {}
void opd2515_dp_set_screen_off(int) {}
void opd2515_dp_format_status(char *buf, uint32_t cap) { unavailable(buf, cap); }

void opd2515_gpu_probe() {}
bool opd2515_gpu_agx_up() { return false; }
void opd2515_gpu_agx_status(uint32_t *lost, uint32_t *back, uint32_t *issued, uint32_t *retired) {
    clear(lost);
    clear(back);
    clear(issued);
    clear(retired);
}
void opd2515_gpu_get_telemetry(Opd2515GpuTelemetry *out) { clear(out); }
void opd2515_gpu_quiet_over() {}
void opd2515_gpu_register_display_wake(void (*)(void *), void *) {}
void opd2515_gpu_arm_display_watch(uint32_t, uint32_t, uint32_t, bool) {}
void opd2515_gpu_disarm_display_watch() {}

int opd2515_buttons_is_screen_off();
int opd2515_sleep_on_its_way() { return 0; }
int opd2515_sleep_has_watchdog() { return 0; }
int opd2515_sleep_screen_later() { return 0; }
int opd2515_sleep_wakes_blank_screen(int wanted) {
    return wanted && !opd2515_buttons_is_screen_off();
}
int opd2515_sleep_wake_after(int, uint32_t) { return -1; }
int opd2515_sleep_depth(int, uint32_t) { return -1; }
int opd2515_sleep_guard(int, uint32_t) { return -1; }
void opd2515_sleep_format_status(char *buf, size_t cap) { unavailable(buf, cap); }

void opd2515_gov_wake_on_input(uint64_t) {}
uint32_t opd2515_thermal_get_tsens_flat(int16_t out[49], uint32_t) {
    if (out) memset(out, 0, 49 * sizeof(*out));
    return 0;
}
void opd2515_thermal_get_cpu_state(uint32_t *perf, uint32_t *prime, uint8_t *gov,
                                   uint8_t *pressure, uint32_t *ddr) {
    clear(perf);
    clear(prime);
    clear(gov);
    clear(pressure);
    clear(ddr);
}
uint32_t opd2515_thermal_get_profile() { return 0; }
int opd2515_thermal_set_profile(uint32_t) { return -1; }
uint32_t opd2515_power_mode_get() { return 0; }
int opd2515_power_mode_set(uint32_t) { return -1; }
uint32_t opd2515_ddr_get_auto() { return 0; }
int opd2515_ddr_set_auto(uint32_t) { return -1; }
int opd2515_stage7_handle_s6_cmd(const char *) { return 0; }

void opd2515_battery_get_telemetry(Opd2515BatteryTelemetry *out) { clear(out); }
void opd2515_battery_get_charge_limit(uint8_t *on, uint8_t *pct, uint8_t *paused) {
    clear(on);
    clear(pct);
    clear(paused);
}
void opd2515_battery_set_charge_limit(int, uint32_t) {}
uint32_t opd2515_battery_get_charge_gap() { return 0; }
void opd2515_battery_set_charge_gap(uint32_t) {}
uint32_t opd2515_battery_get_bypass() { return 0; }
void opd2515_battery_set_bypass(uint32_t) {}
uint32_t opd2515_battery_get_sleep_poll_ms() { return 0; }
int opd2515_battery_set_sleep_poll_ms(uint32_t) { return ENODEV; }
int opd2515_battery_get_soccp_temp(int32_t *) { return -1; }
void opd2515_battery_refresh_now() {}
void opd2515_battery_wake_if_slow() {}
void opd2515_battery_format_diag(char *buf, uint32_t cap) { unavailable(buf, cap); }
void opd2515_penchg_set_screen_on(int) {}
int opd2515_fastchg_plug_watch(int) { return 0; }
uint32_t opd2515_fastchg_get_mode() { return 0; }
int opd2515_fastchg_set_mode(uint32_t) { return -1; }
void opd2515_fastchg_get_hwmon(uint32_t *armed, uint8_t *active, uint8_t *master,
                               uint8_t *slave, int32_t *vbus, int32_t *ibus) {
    clear(armed);
    clear(active);
    clear(master);
    clear(slave);
    clear(vbus);
    clear(ibus);
}

void opd2515_camera_set_screen_off(int) {}
// IdleDisplay treats only -2 (inactive camera) as safe to blank the panel.
int opd2515_camera_uc_wait_frame(uint64_t, uint32_t, uint64_t[4]) { return -2; }
void opd2515_flash_set_screen_off(int) {}
uint32_t opd2515_flash_get_torch_level() { return 0; }
uint32_t opd2515_flash_get_torch_ma() { return 0; }
int opd2515_flash_set_torch_level(uint32_t) { return -1; }
int opd2515_flash_set_torch_ma(uint32_t, uint32_t) { return -1; }
void opd2515_flash_format_status(char *buf, uint32_t cap) { unavailable(buf, cap); }

void opd2515_sensors_set_sleep(int) {}
void opd2515_sensors_set_orient_cb(void (*)(int32_t, uint32_t)) {}
int32_t opd2515_sensors_get_orient(uint32_t *seq) {
    clear(seq);
    return -1;
}
int opd2515_sensors_get_telemetry(int32_t[3], int8_t *, uint8_t *, int32_t *, uint8_t *, uint8_t *) {
    return 0;
}
int opd2515_sensors_set_hall_enable(int) { return 0; }
int opd2515_sensors_set_als_enable(int) { return 0; }
uint32_t opd2515_sensors_get_cb_fsr() { return 0; }
void opd2515_sensors_get_health(uint8_t *up, uint8_t *active, uint8_t *sleeping,
                                uint32_t *samples, uint64_t *last, uint32_t *drops) {
    clear(up);
    clear(active);
    clear(sleeping);
    clear(samples);
    clear(last);
    clear(drops);
}

volatile int opd2515_ethernet_state = 0;
void opd2515_ethernet_probe() {}
void opd2515_wifi_get_status(Opd2515WifiStatus *out) { clear(out); }
void opd2515_wifi_awdl_status_get(opd_awdl_status *out) { clear(out); }
int opd2515_wifi_bss_count() { return 0; }
uint32_t opd2515_wifi_get_cb_fsr() { return 0; }
void opd2515_wifi_get_err_stats(uint64_t *tx, uint64_t *rx) {
    clear(tx);
    clear(rx);
}
void opd2515_wifi_format_diag(char *buf, uint32_t cap) { unavailable(buf, cap); }
int opd_wifi_format_fault(char *, uint32_t) { return ENODEV; }
void opd2515_bt_get_hwmon(uint8_t *up, uint8_t *open, uint8_t *failed, uint8_t *ibs,
                          uint32_t *sleep, uint32_t *cmds, uint32_t *events, uint32_t *drops,
                          uint32_t *tx, uint32_t *rx) {
    clear(up);
    clear(open);
    clear(failed);
    clear(ibs);
    clear(sleep);
    clear(cmds);
    clear(events);
    clear(drops);
    clear(tx);
    clear(rx);
}

const char *opd2515_fw_active_slot_name() { return "none"; }
void opd2515_rproc_init() {}
uint32_t opd2515_apps_smmu_read_cb_fsr(uint32_t) { return 0; }
uint32_t opd2515_adsp_get_cb7_fsr() { return 0; }
void opd2515_adsp_get_health(uint8_t *up, uint8_t *broken, uint8_t *running, uint32_t *inflight,
                             uint64_t *done, uint64_t *last, uint64_t *overruns, uint32_t *drops) {
    clear(up);
    clear(broken);
    clear(running);
    clear(inflight);
    clear(done);
    clear(last);
    clear(overruns);
    clear(drops);
}
void opd2515_audio_init() {}
void opd2515_audio_get_hwmon(uint32_t *clients, uint32_t *running, uint8_t *spk,
                             uint8_t *mic, uint32_t *rate, uint64_t *bad) {
    clear(clients);
    clear(running);
    clear(spk);
    clear(mic);
    clear(rate);
    clear(bad);
}
void opd2515_video_get_hwmon(uint8_t *ready, uint8_t *powered, uint8_t *suspended,
                             uint32_t *dec, uint32_t *enc, uint64_t *frames,
                             uint64_t *errors, uint32_t *fsr) {
    clear(ready);
    clear(powered);
    clear(suspended);
    clear(dec);
    clear(enc);
    clear(frames);
    clear(errors);
    clear(fsr);
}
}
