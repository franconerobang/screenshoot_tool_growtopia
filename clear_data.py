"""Clear-data orchestrator.

ClearDataRunner = state untuk satu device + strategy.
Pakai callback log/progress dari GUI supaya bisa di-thread tanpa coupling.
"""
import time

from adb_core import run_cmd, run_cmd_raw, get_current_user, find_package
from ui_automation import (
    ui_tap, ui_dump, find_text_smart, find_text_smart_with_scroll,
    is_manage_space_target, get_screen_size,
)
from clear_strategies import get_strategy, ClearStrategy


# Konstanta package default
GROWTOPIA_PACKAGE = "com.rtsoft.growtopia"
GMS_PACKAGE       = "com.google.android.gms"


def find_growtopia_package(adb_path, serial):
    """Cari package growtopia yang terinstall (variasi nama mungkin beda)."""
    pkg = find_package(adb_path, serial, "growtopia")
    return pkg or GROWTOPIA_PACKAGE


class ClearDataRunner:
    """Stateful runner untuk satu device.

    Pemakaian:
        runner = ClearDataRunner(adb, serial, brand, model, log=print, progress=lambda v: None)
        runner.clear_via_ui("com.rtsoft.growtopia", "Growtopia")
        runner.clear_via_pm("com.google.android.gms", "Google Play")
        runner.clear_both_via_ui([(pkg1, "label1"), (pkg2, "label2")])
    """

    def __init__(self, adb_path, serial, brand, model,
                 log=None, progress=None):
        self.adb     = adb_path
        self.serial  = serial
        self.brand   = brand
        self.model   = model
        self.strategy: ClearStrategy = get_strategy(brand)
        self._log    = log      or (lambda m: None)
        self._prog   = progress or (lambda v: None)

    # ──────────────── helpers ─────────────────────────────

    # Settings package names per brand (untuk force-stop)
    SETTINGS_PACKAGES = [
        "com.android.settings",   # AOSP / Pixel / kebanyakan device
        "com.coloros.settings",   # ColorOS (OPPO/Realme lama)
        "com.oplus.settings",     # ColorOS (OPPO/Realme baru)
        "com.vivo.settings",      # Funtouch (Vivo/iQOO)
        "com.miui.settings",      # MIUI
    ]

    def open_app_info(self, pkg, label):
        """Buka halaman App info untuk pkg di device.

        Fix bug stubborn (ColorOS): kalau Settings udah terbuka di App info GMS,
        cuma HOME saja gak cukup — Settings task tetap cached. am start lalu
        cuma refresh halaman lama tanpa ganti package.

        Solusi 3-step:
        1. HOME — keluar ke launcher
        2. force-stop semua varian Settings package (Android, ColorOS, MIUI, dll)
           supaya Settings task lama benar-benar di-kill
        3. am start fresh — TANPA intent flags (ColorOS reject flags → exit 255)
        """
        try:
            # 1. HOME
            run_cmd_raw([self.adb, "-s", self.serial,
                         "shell", "input", "keyevent", "KEYCODE_HOME"],
                        timeout=5)
            time.sleep(0.5)

            # 2. Force-stop semua varian Settings (no-op kalau package gak ada)
            for spkg in self.SETTINGS_PACKAGES:
                run_cmd_raw([self.adb, "-s", self.serial,
                             "shell", "am", "force-stop", spkg], timeout=5)
            time.sleep(0.5)

            # 3. am start fresh — TANPA intent flags
            run_cmd([self.adb, "-s", self.serial,
                     "shell", "am", "start",
                     "-a", "android.settings.APPLICATION_DETAILS_SETTINGS",
                     "-d", f"package:{pkg}"], timeout=8)
            time.sleep(0.5)  # Tunggu Settings activity render
            self._log(f"App info {label} terbuka di HP ✅")
            return True
        except Exception as e:
            self._log(f"Gagal buka App info {label}: {e} ❌")
            return False

    # ──────────────── pm clear (fast path) ────────────────

    def clear_via_pm(self, pkg, label):
        """Force-stop + pm clear dengan multi-strategy fallback.
        Return (success: bool, last_output: str)."""
        self._log(f"━━━ pm clear {label} ({pkg}) ━━━")
        if self.strategy.PM_CLEAR_BLOCKED:
            self._log(f"⚠ {self.brand} biasanya blok pm clear — coba tetap…")

        self._prog(0.2)
        user = get_current_user(self.adb, self.serial)
        try:
            run_cmd_raw([self.adb, "-s", self.serial,
                         "shell", "am", "force-stop", pkg], timeout=8)
        except Exception:
            pass

        attempts = [
            ["shell", "pm",  "clear", "--user", user, pkg],
            ["shell", "cmd", "package", "clear", "--user", user, pkg],
            ["shell", "pm",  "clear", "--user", "0",  pkg],
            ["shell", "pm",  "clear", pkg],
        ]
        last_out = ""
        for args in attempts:
            rc, out = run_cmd_raw([self.adb, "-s", self.serial] + args,
                                   timeout=15)
            last_out = (out or "").strip()
            preview  = last_out.splitlines()[0][:80] if last_out else ""
            self._log(f"$ {' '.join(args[1:4])} -> rc={rc}  {preview}")
            if rc == 0 and "Success" in last_out:
                self._log(f"✅ {label}: pm clear sukses")
                self._prog(1.0)
                return True, last_out

        self._log(f"❌ {label}: semua percobaan pm clear gagal")
        self._prog(1.0)
        return False, last_out

    # ──────────────── UI auto-tap (robust path) ───────────

    def clear_via_ui(self, pkg, label):
        """Full UI auto-tap flow:
            App info → Penyimpanan → Hapus data / Kelola ruang →
            (optional Hapus semua data untuk GMS) → Konfirmasi.
        Return True kalau selesai."""
        s = self.strategy
        self._log(f"━━━ {label} ({pkg}) — strategy: {s.name} ━━━")
        if s.notes:
            self._log(f"  Note: {s.notes}")
        self._prog(0.05)

        # 1. Wake & open App info
        run_cmd_raw([self.adb, "-s", self.serial,
                     "shell", "input", "keyevent", "KEYCODE_WAKEUP"], timeout=5)
        if not self.open_app_info(pkg, label):
            return False
        self._prog(0.15)

        # 2. Penyimpanan
        self._log("Cari menu Penyimpanan…")
        target = find_text_smart(self.adb, self.serial, s.STORAGE_MENU,
                                  ui_timeout=s.UI_PENYIMPANAN_TIMEOUT,
                                  ocr_timeout=s.OCR_TIMEOUT,
                                  label="Penyimpanan", logger=self._log)
        if not target:
            self._log("❌ menu Penyimpanan tidak ketemu")
            return False
        self._log(f"Tap Penyimpanan @ {target}")
        ui_tap(self.adb, self.serial, *target)
        self._prog(0.30)

        # 3. Hapus data / Kelola ruang
        self._log("Cari tombol Hapus data / Kelola ruang…")
        target = find_text_smart(self.adb, self.serial, s.CLEAR_BUTTON,
                                  ui_timeout=s.UI_CLEAR_TIMEOUT,
                                  ocr_timeout=s.OCR_TIMEOUT,
                                  label="Hapus/Kelola", logger=self._log)
        if not target:
            self._log("❌ tombol Hapus/Kelola tidak ketemu")
            return False

        # Re-dump untuk cek apakah ini "Kelola ruang"
        root = ui_dump(self.adb, self.serial, self._log)
        is_manage = is_manage_space_target(root, target)
        self._log(f"Tap {'Kelola ruang' if is_manage else 'Hapus data'} @ {target}")
        ui_tap(self.adb, self.serial, *target)
        already_tapped = {f"{target[0]}_{target[1]}"}
        self._prog(0.50)

        # 4. Jika Kelola ruang → 2-step:
        #    4a. Tunggu loading indicator ("Ini adalah total") supaya page siap
        #    4b. Scroll + cari "Hapus semua data" (di Realme/OPPO ada di bawah)
        if is_manage:
            screen_size = get_screen_size(self.adb, self.serial)

            # 4a. Tunggu loading indicator
            self._log("⏳ Menunggu loading screen Penyimpanan total…")
            loaded = find_text_smart(
                self.adb, self.serial, s.KELOLA_LOADED_INDICATOR,
                ui_timeout=s.UI_KELOLA_WAIT,
                ocr_timeout=s.OCR_TIMEOUT * 1.5,
                label="Loading done",
                logger=self._log,
            )
            if loaded:
                self._log("✓ Loading screen selesai")
            else:
                self._log("⚠ Indicator loading tidak ketemu, lanjut saja…")

            # 4b. Cari "Hapus semua data" dengan auto-scroll fallback
            self._log("Cari tombol Hapus semua data (auto-scroll)…")
            target = find_text_smart_with_scroll(
                self.adb, self.serial, s.POST_KELOLA_CLEAR,
                ui_timeout=5.0,
                ocr_timeout=s.OCR_TIMEOUT,
                max_scrolls=4,
                skip=already_tapped,
                label="Hapus semua data",
                logger=self._log,
                screen_size=screen_size,
            )
            if not target:
                self._log("❌ 'Hapus semua data' tidak muncul (timeout + scroll)")
                return False
            self._log(f"Tap Hapus semua data @ {target}")
            ui_tap(self.adb, self.serial, *target)
            already_tapped.add(f"{target[0]}_{target[1]}")
            self._prog(0.75)

        # 5. Konfirmasi
        time.sleep(0.8)
        self._log("Cari tombol konfirmasi…")
        target = find_text_smart(self.adb, self.serial, s.CONFIRM_PRIMARY,
                                  ui_timeout=s.UI_CONFIRM_TIMEOUT,
                                  ocr_timeout=s.OCR_TIMEOUT,
                                  label="Konfirmasi", logger=self._log)
        if not target:
            target = find_text_smart(self.adb, self.serial,
                                      s.CONFIRM_FALLBACK,
                                      ui_timeout=4.0, ocr_timeout=5.0,
                                      label="OK/Hapus", logger=self._log)
        if target:
            self._log(f"Tap konfirmasi @ {target}")
            ui_tap(self.adb, self.serial, *target)
            time.sleep(1.0)
        else:
            self._log("(Tidak ada dialog konfirmasi — mungkin langsung hapus)")

        self._prog(1.0)
        self._log(f"✅ {label} selesai")
        return True

    # ──────────────── Bersihkan cache (step setelah hapus data) ─

    def clear_cache_step(self, label):
        """Setelah konfirmasi tertutup, tap 'Bersihkan cache' / 'Clear cache'.
        Strategi:
        - Realme/OPPO: auto-balik ke storage page → langsung cari cache
        - iQOO/Vivo: kadang masih di subscreen → BACK dulu kalau gak ketemu
        Return True kalau berhasil tap, False kalau button gak ada."""
        s = self.strategy
        self._log(f"Cari tombol Hapus cache untuk {label}…")
        time.sleep(1.2)  # Tunggu transisi setelah konfirmasi

        # Try 1: tanpa BACK (Realme auto-balik ke storage page)
        target = find_text_smart(self.adb, self.serial, s.CACHE_CLEAR_BUTTON,
                                  ui_timeout=3.5,
                                  ocr_timeout=s.OCR_TIMEOUT / 2,
                                  label="Hapus cache (no back)",
                                  logger=self._log)

        # Try 2: kalau gak ketemu, BACK lalu cari ulang
        if not target:
            self._log("  Hapus cache tidak terlihat — coba BACK lalu cari ulang…")
            run_cmd_raw([self.adb, "-s", self.serial,
                         "shell", "input", "keyevent", "KEYCODE_BACK"],
                        timeout=5)
            time.sleep(1.2)
            target = find_text_smart(self.adb, self.serial, s.CACHE_CLEAR_BUTTON,
                                      ui_timeout=s.UI_CACHE_TIMEOUT,
                                      ocr_timeout=s.OCR_TIMEOUT,
                                      label="Hapus cache (after back)",
                                      logger=self._log)

        if not target:
            self._log("(Tombol Hapus cache tidak ketemu — skip)")
            return False
        self._log(f"Tap Hapus cache @ {target}")
        ui_tap(self.adb, self.serial, *target)
        time.sleep(1.0)
        return True

    # ──────────────── Airplane mode toggle ────────────────

    def toggle_airplane_mode(self, on_duration=3.0):
        """Toggle airplane mode ON, tunggu, lalu OFF.
        Berguna untuk reset koneksi setelah hapus data GMS.

        Strategi:
        1. Coba `cmd connectivity airplane-mode` (Android 11+, kadang gagal di iQOO)
        2. Fallback: UI automation via quick settings
        Return True kalau berhasil toggle."""
        self._log("━━━ ✈ Toggle Airplane Mode ━━━")

        # Strategi 1: command langsung
        rc1, out1 = run_cmd_raw([self.adb, "-s", self.serial,
                                  "shell", "cmd", "connectivity",
                                  "airplane-mode", "enable"], timeout=5)
        if rc1 == 0 and "SecurityException" not in out1:
            self._log("  ✈ ON via cmd connectivity")
            time.sleep(on_duration)
            run_cmd_raw([self.adb, "-s", self.serial,
                         "shell", "cmd", "connectivity",
                         "airplane-mode", "disable"], timeout=5)
            self._log("✅ Airplane mode toggled (cmd)")
            time.sleep(2.0)
            return True

        # Strategi 2: UI automation via quick settings
        self._log("  cmd diblok, fallback ke UI quick settings…")

        # Buka quick settings (expand 2x: notifications + quick toggles)
        run_cmd_raw([self.adb, "-s", self.serial,
                     "shell", "cmd", "statusbar", "expand-settings"],
                    timeout=5)
        time.sleep(1.0)

        s = self.strategy
        target = find_text_smart(self.adb, self.serial, s.AIRPLANE_TOGGLE,
                                  ui_timeout=s.UI_AIRPLANE_TIMEOUT,
                                  ocr_timeout=s.OCR_TIMEOUT,
                                  label="Airplane mode ON",
                                  logger=self._log)
        if not target:
            self._log("❌ Toggle Airplane Mode tidak ketemu di quick settings")
            run_cmd_raw([self.adb, "-s", self.serial,
                         "shell", "cmd", "statusbar", "collapse"], timeout=5)
            return False

        # Tap ON
        self._log(f"  Tap airplane mode ON @ {target}")
        ui_tap(self.adb, self.serial, *target)
        time.sleep(on_duration)

        # Buka quick settings lagi (mungkin collapse otomatis)
        run_cmd_raw([self.adb, "-s", self.serial,
                     "shell", "cmd", "statusbar", "expand-settings"],
                    timeout=5)
        time.sleep(1.0)

        # Tap OFF (cari lagi, posisi mungkin sama)
        target = find_text_smart(self.adb, self.serial, s.AIRPLANE_TOGGLE,
                                  ui_timeout=s.UI_AIRPLANE_TIMEOUT,
                                  ocr_timeout=s.OCR_TIMEOUT,
                                  label="Airplane mode OFF",
                                  logger=self._log)
        if target:
            self._log(f"  Tap airplane mode OFF @ {target}")
            ui_tap(self.adb, self.serial, *target)
            time.sleep(2.0)

        run_cmd_raw([self.adb, "-s", self.serial,
                     "shell", "cmd", "statusbar", "collapse"], timeout=5)
        self._log("✅ Airplane mode toggled (UI)")
        return True

    # ──────────────── Full flow + Combined ────────────────

    def clear_via_ui_full(self, pkg, label, with_cache=True):
        """Clear data + (opsional) clear cache untuk satu app.
        Return True kalau data berhasil di-clear."""
        ok = self.clear_via_ui(pkg, label)
        if ok and with_cache and self.strategy.INCLUDE_CACHE_CLEAR:
            time.sleep(0.8)
            self.clear_cache_step(label)
        return ok

    def clear_multiple_via_ui(self, packages, with_cache_for=None,
                               with_airplane=True):
        """Clear beberapa app berurutan via UI lengkap.

        Args:
            packages: list of (pkg, label)
            with_cache_for: set of pkg yang juga butuh clear cache
                            (mis. {GMS_PACKAGE} — cache cuma untuk GMS)
                            default: None = tidak ada
            with_airplane: True = toggle airplane mode setelah semua selesai

        Return list of bool per package."""
        s = self.strategy
        with_cache_for = with_cache_for or set()
        results = []
        for i, (pkg, label) in enumerate(packages):
            self._log(f"\n=== [{i+1}/{len(packages)}] {label} ===")
            need_cache = pkg in with_cache_for
            ok = self.clear_via_ui_full(pkg, label, with_cache=need_cache)
            results.append(ok)
            time.sleep(1.2)

        if with_airplane and s.INCLUDE_AIRPLANE_RESET:
            time.sleep(1.0)
            self.toggle_airplane_mode()

        return results
