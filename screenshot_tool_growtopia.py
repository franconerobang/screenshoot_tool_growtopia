"""ADB Screenshot Tool — v5.0 (modular).

Aplikasi GUI untuk:
- Screenshot Android via ADB
- Hapus data Growtopia & Layanan Google Play (per-brand strategy)
- Riwayat & pengaturan

Modul terpisah:
- adb_core.py         : Low-level ADB helpers
- ui_automation.py    : uiautomator dump + OCR fallback
- clear_strategies.py : Per-brand text candidates & timeouts
- clear_data.py       : Clear-data orchestrator

Install:
    pip install customtkinter pillow
    pip install pytesseract           # optional, untuk OCR fallback
    # + Tesseract OCR binary (https://github.com/UB-Mannheim/tesseract/wiki)
"""

import subprocess
import threading
import os
import shlex
import json
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

# Modul internal
from adb_core import (
    run_cmd, run_cmd_raw, sanitize, get_device_identity,
    list_devices, NO_WINDOW,
)
from clear_data import (
    ClearDataRunner, find_growtopia_package,
    GROWTOPIA_PACKAGE, GMS_PACKAGE,
)

# ═══════════════════════════════ CONFIG ════════════════════════════════
ADB_CMD               = r"D:\01_Work\Ncostoreidakun\Code\scrcpy-win64-v3.3.4\scrcpy-win64-v3.3.4\adb.exe"
SCRCPY_EXE            = r"D:\01_Work\Ncostoreidakun\Code\scrcpy-win64-v3.3.4\scrcpy-win64-v3.3.4\scrcpy.exe"
SAVE_FOLDER           = r"G:\My Drive\Growtopia\stock_account\screenshoot_acc"
DEVICE_SCREENSHOT_DIR = "/sdcard/Pictures/Screenshots"
POLL_INTERVAL_MS      = 2000
HISTORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshot_history.json")
CONFIG_FILE  = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_config.json")


# ══════════════════════════ WARNA TEMA (Claude style) ══════════════════
THEME = {
    "dark": {
        "bg":           "#1C1C1E",
        "sidebar":      "#161618",
        "card":         "#2C2C2E",
        "border":       "#3A3A3C",
        "text":         "#F5F5F5",
        "text_muted":   "#8E8E93",
        "accent":       "#D97757",
        "accent_hover": "#C4673F",
        "success":      "#30D158",
        "danger":       "#FF453A",
        "nav_active":   "#2C2C2E",
        "nav_hover":    "#242426",
        "input_bg":     "#2C2C2E",
        "log_bg":       "#161618",
    },
    "light": {
        "bg":           "#FAFAFA",
        "sidebar":      "#F2F2F7",
        "card":         "#FFFFFF",
        "border":       "#E5E5EA",
        "text":         "#1C1C1E",
        "text_muted":   "#8E8E93",
        "accent":       "#D97757",
        "accent_hover": "#C4673F",
        "success":      "#34C759",
        "danger":       "#FF3B30",
        "nav_active":   "#FFFFFF",
        "nav_hover":    "#E5E5EA",
        "input_bg":     "#FFFFFF",
        "log_bg":       "#F2F2F7",
    },
}

_mode = "dark"
def T(key): return THEME[_mode][key]


# ═════════════════════════════ MAIN APP ════════════════════════════════

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        global _mode

        self._cfg = self._load_config()
        _mode = self._cfg.get("theme", "dark")
        ctk.set_appearance_mode(_mode)
        ctk.set_default_color_theme("blue")

        self.title("ADB Screenshot Tool v5.0")
        self.geometry("1200x740")
        self.minsize(960, 620)

        # State
        self.devices        = []
        self.identity_map   = {}
        self.current_serial = None
        self.current_brand  = None
        self.current_model  = None
        self.last_dev_count = 0
        self.history        = []
        self._themed        = []

        self._load_history()
        self._build_layout()
        self._apply_theme()

        self.save_on_device.set(self._cfg.get("save_on_device", False))
        self.remove_on_device.set(self._cfg.get("remove_on_device", False))
        self.theme_btn.configure(text="☀  Light" if _mode == "dark" else "☾  Dark")

        self._show_page("dashboard")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(600, self._poll_start)

    # ══════════════════════ CONFIG ════════════════════════════════

    def _load_config(self) -> dict:
        try:
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_config(self):
        cfg = {
            "theme":            _mode,
            "save_on_device":   self.save_on_device.get(),
            "remove_on_device": self.remove_on_device.get(),
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ══════════════════════ THEME ══════════════════════════════════

    def _reg(self, widget, cfg: dict):
        self._themed.append((widget, cfg))

    def _apply_theme(self):
        self.configure(fg_color=T("bg"))
        for widget, cfg in self._themed:
            try:
                widget.configure(**{attr: T(key) for attr, key in cfg.items()})
            except Exception:
                pass

    def _toggle_theme(self):
        global _mode
        _mode = "light" if _mode == "dark" else "dark"
        ctk.set_appearance_mode(_mode)
        self._apply_theme()
        self.theme_btn.configure(text="☀  Light" if _mode == "dark" else "☾  Dark")
        self._refresh_nav()
        self._save_config()

    # ══════════════════════ LAYOUT ═════════════════════════════════

    def _build_layout(self):
        # Sidebar
        self.sidebar = ctk.CTkFrame(self, width=240, corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._reg(self.sidebar, {"fg_color": "sidebar"})

        logo = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        logo.pack(fill="x", padx=18, pady=(28, 16))
        icon_lbl = ctk.CTkLabel(logo, text="A", width=40, height=40,
                                 font=ctk.CTkFont("Segoe UI", 20, "bold"),
                                 text_color="#FFFFFF", fg_color=T("accent"),
                                 corner_radius=12)
        icon_lbl.pack(side="left")

        nc = ctk.CTkFrame(logo, fg_color="transparent")
        nc.pack(side="left", padx=(10, 0))
        t1 = ctk.CTkLabel(nc, text="ADB Screenshot",
                           font=ctk.CTkFont("Segoe UI", 13, "bold"), anchor="w")
        t1.pack(anchor="w")
        self._reg(t1, {"text_color": "text"})
        t2 = ctk.CTkLabel(nc, text="Tool  v5.0",
                           font=ctk.CTkFont("Segoe UI", 10), anchor="w")
        t2.pack(anchor="w")
        self._reg(t2, {"text_color": "text_muted"})

        self._sdiv()

        self._nav_btns = {}
        self._active_pg = None
        nav_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        nav_frame.pack(fill="x", padx=10, pady=4)
        for pid, label in [("dashboard", "  Dashboard"),
                           ("history",   "  Riwayat"),
                           ("settings",  "  Pengaturan")]:
            btn = ctk.CTkButton(
                nav_frame, text=label, anchor="w", height=38,
                font=ctk.CTkFont("Segoe UI", 13), corner_radius=8,
                fg_color="transparent", border_width=0,
                command=lambda p=pid: self._show_page(p),
            )
            btn.pack(fill="x", pady=2)
            self._nav_btns[pid] = btn

        # Device pill bawah
        self._sdiv()
        self.dev_pill = ctk.CTkFrame(self.sidebar, corner_radius=8, height=52)
        self.dev_pill.pack(fill="x", padx=10, side="bottom", pady=(0, 16))
        self.dev_pill.pack_propagate(False)
        self._reg(self.dev_pill, {"fg_color": "card"})
        self.dev_dot = ctk.CTkLabel(self.dev_pill, text="●", width=16,
                                     font=ctk.CTkFont("Segoe UI", 11))
        self.dev_dot.pack(side="left", padx=(12, 4), pady=14)
        self.dev_lbl = ctk.CTkLabel(self.dev_pill, text="Tidak ada device",
                                     font=ctk.CTkFont("Segoe UI", 11), anchor="w")
        self.dev_lbl.pack(side="left", fill="x", expand=True)
        self._reg(self.dev_lbl, {"text_color": "text_muted"})

        # Content
        self.content = ctk.CTkFrame(self, corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)
        self._reg(self.content, {"fg_color": "bg"})

        self._pages = {
            "dashboard": self._build_dashboard(),
            "history":   self._build_history(),
            "settings":  self._build_settings(),
        }

    def _sdiv(self):
        d = ctk.CTkFrame(self.sidebar, height=1, corner_radius=0)
        d.pack(fill="x", padx=16, pady=8)
        self._reg(d, {"fg_color": "border"})

    # ══════════════════════ DASHBOARD PAGE ═════════════════════════

    def _build_dashboard(self):
        frame = ctk.CTkFrame(self.content, fg_color="transparent")

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", padx=28, pady=(24, 0))
        pg_title = ctk.CTkLabel(top, text="Dashboard",
                                 font=ctk.CTkFont("Segoe UI", 20, "bold"))
        pg_title.pack(side="left")
        self._reg(pg_title, {"text_color": "text"})
        self.theme_btn = ctk.CTkButton(
            top, text="☀  Light", width=95, height=30,
            font=ctk.CTkFont("Segoe UI", 11), corner_radius=20,
            fg_color=T("accent"), hover_color=T("accent_hover"),
            command=self._toggle_theme,
        )
        self.theme_btn.pack(side="right")

        # Device card
        dc = self._card(frame, pady_top=16)
        self._sec(dc, "Device")
        r1 = ctk.CTkFrame(dc, fg_color="transparent")
        r1.pack(fill="x", pady=(8, 4))
        self._mlbl(r1, "Pilih Device", 110).pack(side="left")
        self.device_var = ctk.StringVar(value="Mencari device…")
        self.device_combo = ctk.CTkComboBox(
            r1, variable=self.device_var, values=["Mencari device…"],
            state="readonly", width=360, height=34,
            font=ctk.CTkFont("Segoe UI", 12),
            command=self._on_device_select,
        )
        self.device_combo.pack(side="left", padx=(0, 8))
        self._reg(self.device_combo, {"fg_color": "input_bg",
                                       "border_color": "border",
                                       "text_color": "text"})
        ref = ctk.CTkButton(
            r1, text="↻", width=34, height=34, corner_radius=8,
            font=ctk.CTkFont("Segoe UI", 16),
            fg_color="transparent", border_width=1,
            command=lambda: threading.Thread(target=self._do_poll,
                                             daemon=True).start(),
        )
        ref.pack(side="left")
        self._reg(ref, {"border_color": "border", "text_color": "text",
                        "hover_color": "nav_hover"})

        r2 = ctk.CTkFrame(dc, fg_color="transparent")
        r2.pack(fill="x", pady=(4, 0))
        self._mlbl(r2, "Status", 110).pack(side="left")
        self.status_lbl = ctk.CTkLabel(r2, text="—",
                                        font=ctk.CTkFont("Segoe UI", 12), anchor="w")
        self.status_lbl.pack(side="left")
        self._reg(self.status_lbl, {"text_color": "text_muted"})

        # Options card
        oc = self._card(frame, pady_top=10)
        self._sec(oc, "Opsi Penyimpanan")
        opt = ctk.CTkFrame(oc, fg_color="transparent")
        opt.pack(fill="x", pady=(8, 0))
        self.save_on_device   = ctk.BooleanVar(value=False)
        self.remove_on_device = ctk.BooleanVar(value=False)
        for var, txt in [(self.save_on_device,   "Simpan juga di HP"),
                         (self.remove_on_device, "Hapus di HP setelah pull")]:
            cb = ctk.CTkCheckBox(opt, text=txt, variable=var,
                                  font=ctk.CTkFont("Segoe UI", 12),
                                  checkbox_width=18, checkbox_height=18,
                                  fg_color=T("accent"),
                                  hover_color=T("accent_hover"))
            cb.pack(side="left", padx=(0, 24))
            self._reg(cb, {"text_color": "text"})

        # Action card
        ac = self._card(frame, pady_top=10)
        self._sec(ac, "Aksi")
        br = ctk.CTkFrame(ac, fg_color="transparent")
        br.pack(fill="x", pady=(10, 2))

        self.screenshot_btn = ctk.CTkButton(
            br, text="📸  Ambil Screenshot", height=44, width=210,
            font=ctk.CTkFont("Segoe UI", 13, "bold"), corner_radius=10,
            fg_color=T("accent"), hover_color=T("accent_hover"),
            text_color="#FFFFFF",
            state="disabled", command=self._on_screenshot,
        )
        self.screenshot_btn.pack(side="left", padx=(0, 10))
        self.screenshot_btn.configure(state="disabled",
                                       fg_color="#A0502E", text_color="#D4A898")

        self.scrcpy_btn = ctk.CTkButton(
            br, text="Buka scrcpy", height=40, width=148,
            font=ctk.CTkFont("Segoe UI", 13), corner_radius=10,
            fg_color="transparent", border_width=1,
            state="disabled", command=self._on_scrcpy,
        )
        self.scrcpy_btn.pack(side="left", padx=(0, 10))
        self._reg(self.scrcpy_btn, {"border_color": "border",
                                     "text_color": "text",
                                     "hover_color": "nav_hover"})

        self.clear_gt_btn = ctk.CTkButton(
            br, text="🗑  Hapus Data App", height=40, width=180,
            font=ctk.CTkFont("Segoe UI", 12), corner_radius=10,
            fg_color="transparent", border_width=1,
            state="disabled", command=self._on_clear_data,
        )
        self.clear_gt_btn.pack(side="left")
        self._reg(self.clear_gt_btn, {"border_color": "border",
                                       "text_color": "text",
                                       "hover_color": "nav_hover"})

        # Progress + log + preview
        self.progress = ctk.CTkProgressBar(frame, height=4, corner_radius=4,
                                            progress_color=T("accent"))
        self.progress.pack(fill="x", padx=28, pady=(12, 6))
        self.progress.set(0)

        bot = ctk.CTkFrame(frame, fg_color="transparent")
        bot.pack(fill="both", expand=True, padx=28, pady=(4, 20))
        bot.columnconfigure(0, weight=3)
        bot.columnconfigure(1, weight=2)
        bot.rowconfigure(0, weight=1)

        lc = ctk.CTkFrame(bot, corner_radius=12)
        lc.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._reg(lc, {"fg_color": "card"})
        self._sec(lc, "Log Aktivitas", padx=14, pady_top=12)
        self.log_box = ctk.CTkTextbox(lc, font=ctk.CTkFont("Consolas", 11),
                                       corner_radius=8, state="disabled",
                                       wrap="word")
        self.log_box.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self._reg(self.log_box, {"fg_color": "log_bg", "text_color": "text"})
        self._log("Aplikasi siap. Menunggu device…")

        pc = ctk.CTkFrame(bot, corner_radius=12)
        pc.grid(row=0, column=1, sticky="nsew")
        self._reg(pc, {"fg_color": "card"})
        self._sec(pc, "Preview", padx=14, pady_top=12)
        self.preview_lbl = ctk.CTkLabel(pc, text="Belum ada screenshot",
                                         font=ctk.CTkFont("Segoe UI", 11))
        self.preview_lbl.pack(fill="both", expand=True, padx=10)
        self._reg(self.preview_lbl, {"text_color": "text_muted"})

        self.file_info_var = ctk.StringVar(value="")
        fi = ctk.CTkLabel(pc, textvariable=self.file_info_var,
                           font=ctk.CTkFont("Segoe UI", 9), wraplength=220)
        fi.pack(padx=10, pady=(0, 10))
        self._reg(fi, {"text_color": "text_muted"})

        return frame

    # ══════════════════════ HISTORY PAGE ═══════════════════════════

    def _build_history(self):
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", padx=28, pady=(24, 16))
        lbl = ctk.CTkLabel(top, text="Riwayat Screenshot",
                            font=ctk.CTkFont("Segoe UI", 20, "bold"))
        lbl.pack(side="left")
        self._reg(lbl, {"text_color": "text"})
        cb = ctk.CTkButton(top, text="Hapus Semua", width=110, height=30,
                            font=ctk.CTkFont("Segoe UI", 11), corner_radius=8,
                            fg_color=T("danger"), hover_color="#CC2020",
                            command=self._clear_history)
        cb.pack(side="right")
        self.hist_scroll = ctk.CTkScrollableFrame(frame, corner_radius=12)
        self.hist_scroll.pack(fill="both", expand=True, padx=28, pady=(0, 20))
        self._reg(self.hist_scroll, {"fg_color": "card"})
        return frame

    # ══════════════════════ SETTINGS PAGE ══════════════════════════

    def _build_settings(self):
        frame = ctk.CTkFrame(self.content, fg_color="transparent")
        lbl = ctk.CTkLabel(frame, text="Pengaturan",
                            font=ctk.CTkFont("Segoe UI", 20, "bold"))
        lbl.pack(anchor="w", padx=28, pady=(24, 16))
        self._reg(lbl, {"text_color": "text"})

        pc = self._card(frame)
        self._sec(pc, "Path Executable & Folder")
        self.adb_var    = ctk.StringVar(value=ADB_CMD)
        self.scrcpy_var = ctk.StringVar(value=SCRCPY_EXE)
        self.save_var   = ctk.StringVar(value=SAVE_FOLDER)

        def path_row(lbl_txt, var, is_dir=False):
            r = ctk.CTkFrame(pc, fg_color="transparent")
            r.pack(fill="x", pady=5)
            ml = ctk.CTkLabel(r, text=lbl_txt, width=160, anchor="w",
                               font=ctk.CTkFont("Segoe UI", 12))
            ml.pack(side="left")
            self._reg(ml, {"text_color": "text_muted"})
            e = ctk.CTkEntry(r, textvariable=var, width=380, height=34,
                              font=ctk.CTkFont("Consolas", 11), corner_radius=8)
            e.pack(side="left", padx=(0, 8))
            self._reg(e, {"fg_color": "input_bg", "border_color": "border",
                          "text_color": "text"})
            def browse(v=var, d=is_dir):
                p = filedialog.askdirectory() if d else filedialog.askopenfilename(
                    filetypes=[("Executable", "*.exe;adb")])
                if p:
                    v.set(p)
            b = ctk.CTkButton(r, text="📁", width=34, height=34, corner_radius=8,
                               fg_color="transparent", border_width=1,
                               font=ctk.CTkFont("Segoe UI", 13), command=browse)
            b.pack(side="left")
            self._reg(b, {"border_color": "border", "text_color": "text",
                          "hover_color": "nav_hover"})

        path_row("ADB executable",    self.adb_var)
        path_row("scrcpy executable", self.scrcpy_var)
        path_row("Folder simpan",     self.save_var, is_dir=True)

        sb = ctk.CTkButton(pc, text="Simpan Pengaturan", width=160, height=36,
                            font=ctk.CTkFont("Segoe UI", 12, "bold"), corner_radius=8,
                            fg_color=T("accent"), hover_color=T("accent_hover"),
                            command=self._save_settings)
        sb.pack(anchor="w", pady=(14, 0))

        ic = self._card(frame, pady_top=12)
        self._sec(ic, "Polling Device")
        ir = ctk.CTkFrame(ic, fg_color="transparent")
        ir.pack(fill="x", pady=(8, 0))
        pl = ctk.CTkLabel(ir, text="Interval polling:", width=160, anchor="w",
                           font=ctk.CTkFont("Segoe UI", 12))
        pl.pack(side="left")
        self._reg(pl, {"text_color": "text_muted"})
        self.poll_slider = ctk.CTkSlider(ir, from_=1, to=10, number_of_steps=9,
                                          width=260,
                                          button_color=T("accent"),
                                          button_hover_color=T("accent_hover"),
                                          progress_color=T("accent"))
        self.poll_slider.set(POLL_INTERVAL_MS / 1000)
        self.poll_slider.pack(side="left", padx=10)
        self.poll_lbl = ctk.CTkLabel(ir, text=f"{POLL_INTERVAL_MS//1000}s",
                                      font=ctk.CTkFont("Segoe UI", 12), width=30)
        self.poll_lbl.pack(side="left")
        self._reg(self.poll_lbl, {"text_color": "text"})
        self.poll_slider.configure(
            command=lambda v: self.poll_lbl.configure(text=f"{int(v)}s"))
        return frame

    # ══════════════════════ NAV ════════════════════════════════════

    def _show_page(self, page_id):
        for pid, f in self._pages.items():
            f.pack_forget()
        self._pages[page_id].pack(fill="both", expand=True)
        self._active_pg = page_id
        self._refresh_nav()
        if page_id == "history":
            self._refresh_history_ui()

    def _refresh_nav(self):
        for pid, btn in self._nav_btns.items():
            if pid == self._active_pg:
                btn.configure(fg_color=T("nav_active"), text_color=T("accent"))
            else:
                btn.configure(fg_color="transparent", text_color=T("text_muted"))

    # ══════════════════════ DEVICE POLLING ═════════════════════════

    def _adb_path(self):
        return self.adb_var.get() if hasattr(self, "adb_var") else ADB_CMD

    def _poll_start(self):
        threading.Thread(target=self._do_poll, daemon=True).start()

    def _do_poll(self):
        try:
            self.devices = list_devices(self._adb_path())
        except Exception:
            self.devices = []
        self.after(0, self._update_devices)
        self.after(POLL_INTERVAL_MS, self._poll_start)

    def _update_devices(self):
        count = len(self.devices)
        if count == 0:
            self.device_combo.configure(values=["Tidak ada device"])
            self.device_var.set("Tidak ada device")
            self.status_lbl.configure(text="—", text_color=T("text_muted"))
            self.screenshot_btn.configure(state="disabled",
                                           fg_color="#A0502E",
                                           text_color="#D4A898")
            self.scrcpy_btn.configure(state="disabled")
            self.clear_gt_btn.configure(state="disabled")
            self.dev_dot.configure(text_color=T("danger"))
            self.dev_lbl.configure(text="Tidak ada device",
                                    text_color=T("text_muted"))
            self.last_dev_count = 0
            return

        self.identity_map = {}
        labels = []
        for serial, mg in self.devices:
            try:
                brand, model = get_device_identity(self._adb_path(), serial)
            except Exception:
                brand, model = "Unknown", mg
            lbl = f"{brand} {model}  [{serial}]"
            labels.append(lbl)
            self.identity_map[lbl] = (serial, brand, model)

        self.device_combo.configure(values=labels)
        cur = self.device_var.get()
        if self.last_dev_count == 0 or cur not in labels:
            self.device_var.set(labels[0])
            self._on_device_select(labels[0])

        self.screenshot_btn.configure(state="normal", fg_color=T("accent"),
                                       text_color="#FFFFFF")
        self.scrcpy_btn.configure(state="normal")
        self.clear_gt_btn.configure(state="normal")
        self.dev_dot.configure(text_color=T("success"))
        self.dev_lbl.configure(text=f"{count} device{'s' if count > 1 else ''} terhubung",
                                text_color=T("success"))
        self.last_dev_count = count

    def _on_device_select(self, choice=None):
        lbl = choice or self.device_var.get()
        if lbl not in self.identity_map:
            return
        serial, brand, model = self.identity_map[lbl]
        self.current_serial = serial
        self.current_brand  = brand
        self.current_model  = model
        self.status_lbl.configure(text=f"{brand} {model} — {serial}",
                                   text_color=T("success"))
        self._log(f"Device: {brand} {model} ({serial})")

    # ══════════════════════ ACTIONS: scrcpy & screenshot ═══════════

    def _on_scrcpy(self):
        if not self.current_serial:
            return
        exe = self.scrcpy_var.get() if hasattr(self, "scrcpy_var") else SCRCPY_EXE
        try:
            subprocess.Popen([exe, "-s", self.current_serial],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=NO_WINDOW)
            self._log("scrcpy dijalankan")
        except Exception as e:
            self._toast("Error", str(e), error=True)

    def _on_screenshot(self):
        if not self.current_serial:
            return
        threading.Thread(target=self._do_screenshot, daemon=True).start()

    def _do_screenshot(self):
        adb    = self._adb_path()
        folder = self.save_var.get() if hasattr(self, "save_var") else SAVE_FOLDER
        self.after(0, lambda: self.progress.set(0))
        self.after(0, lambda: self.screenshot_btn.configure(state="disabled"))
        self._log("Memulai screenshot…")
        try:
            brand, model = get_device_identity(adb, self.current_serial)
            ts       = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            filename = f"{sanitize(brand)}_{sanitize(model)}_{sanitize(self.current_serial)}_screenshot_{ts}.png"
            local    = os.path.join(folder, filename)
            dev_path = f"{DEVICE_SCREENSHOT_DIR}/{filename}"
            os.makedirs(folder, exist_ok=True)
            self.after(0, lambda: self.progress.set(0.1))

            try:
                with open(local, "wb") as f:
                    subprocess.run(
                        [adb, "-s", self.current_serial, "exec-out",
                         "screencap", "-p"],
                        stdout=f, stderr=subprocess.PIPE, check=True,
                        timeout=30, creationflags=NO_WINDOW,
                    )
                self._log("Screencap OK ✅")
                self.after(0, lambda: self.progress.set(0.6))
                if self.save_on_device.get():
                    self._push(adb, local, dev_path)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                self._log("exec-out gagal, fallback…")
                self._fallback(adb, dev_path, local)

            if self.save_on_device.get():
                try:
                    run_cmd([adb, "-s", self.current_serial, "shell", "am",
                             "broadcast", "-a",
                             "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                             "-d", f"file://{dev_path}"], timeout=6)
                except Exception:
                    pass

            self.after(0, lambda: self.progress.set(1.0))
            self._log(f"Tersimpan: {filename} ✅")
            self.after(0, lambda: self.file_info_var.set(local))
            if PIL_AVAILABLE:
                self.after(0, lambda: self._show_preview(local))

            self.history.insert(0, {
                "filename":  filename,
                "path":      local,
                "device":    f"{brand} {model}",
                "timestamp": datetime.now().strftime("%d %b %Y  %H:%M:%S"),
            })
            self._save_history()
            self.after(0, lambda: self._toast("Sukses",
                                               f"Tersimpan:\n{filename}"))
        except Exception as e:
            self._log(f"Error: {e} ❌")
            self.after(0, lambda: self._toast("Gagal", str(e), error=True))
        finally:
            self.after(900, lambda: self.progress.set(0))
            self.after(0, lambda: self.screenshot_btn.configure(state="normal"))

    def _push(self, adb, local, dev_path):
        try:
            run_cmd([adb, "-s", self.current_serial, "shell", "mkdir", "-p",
                     DEVICE_SCREENSHOT_DIR])
        except Exception:
            pass
        try:
            run_cmd([adb, "-s", self.current_serial, "push", local, dev_path],
                    timeout=30)
            self._log("Push ke HP ✅")
        except Exception as e:
            self._log(f"Push gagal: {e}")
        if self.remove_on_device.get():
            try:
                run_cmd([adb, "-s", self.current_serial, "shell", "rm",
                         shlex.quote(dev_path)], timeout=6)
            except Exception:
                pass

    def _fallback(self, adb, dev_path, local):
        try:
            run_cmd([adb, "-s", self.current_serial, "shell", "mkdir", "-p",
                     DEVICE_SCREENSHOT_DIR], timeout=6)
        except Exception:
            pass
        run_cmd([adb, "-s", self.current_serial, "shell", "screencap", "-p",
                 dev_path], timeout=45)
        self.after(0, lambda: self.progress.set(0.4))
        run_cmd([adb, "-s", self.current_serial, "pull", dev_path, local],
                timeout=45)
        self._log("Fallback OK ✅")
        if not self.save_on_device.get() or self.remove_on_device.get():
            try:
                run_cmd([adb, "-s", self.current_serial, "shell", "rm",
                         shlex.quote(dev_path)], timeout=6)
            except Exception:
                pass

    # ══════════════════════ ACTIONS: Clear Data ═══════════════════

    def _make_runner(self):
        """Buat ClearDataRunner untuk device aktif. Pakai callback log/progress thread-safe."""
        return ClearDataRunner(
            adb_path=self._adb_path(),
            serial=self.current_serial,
            brand=self.current_brand or "",
            model=self.current_model or "",
            log=self._log,
            progress=lambda v: self.after(0, lambda: self.progress.set(v)),
        )

    def _on_clear_data(self):
        """Dialog pilihan hapus data: per-app + per-metode + gabungan."""
        if not self.current_serial:
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title("Hapus Data App")
        dlg.transient(self)
        dlg.grab_set()
        dlg.configure(fg_color=T("card"))
        w, h = 560, 660
        sx = self.winfo_x() + (self.winfo_width() - w) // 2
        sy = self.winfo_y() + (self.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{sx}+{sy}")
        dlg.resizable(False, False)

        # Ambil strategy untuk display info brand
        from clear_strategies import get_strategy
        strat = get_strategy(self.current_brand or "")

        ctk.CTkLabel(
            dlg, text="🗑  Hapus Data App",
            font=ctk.CTkFont("Segoe UI", 16, "bold"),
            text_color=T("text"),
        ).pack(anchor="w", padx=20, pady=(16, 2))

        info_txt = (f"Device: {self.current_brand} {self.current_model}\n"
                    f"Strategy: {strat.name}")
        if strat.PM_CLEAR_BLOCKED:
            info_txt += "\n⚠ pm clear biasanya di-blok di brand ini — pakai UI auto-tap"
        ctk.CTkLabel(
            dlg, text=info_txt,
            font=ctk.CTkFont("Segoe UI", 10),
            text_color=T("text_muted"), justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 8))

        def make_btn(parent, text, sub, cmd, primary=False, danger=False):
            color = T("danger") if danger else (T("accent") if primary else T("nav_active"))
            f = ctk.CTkFrame(parent, corner_radius=8, fg_color=color)
            f.pack(fill="x", padx=20, pady=3)
            btn = ctk.CTkButton(
                f, text=text, anchor="w", height=36,
                font=ctk.CTkFont("Segoe UI", 11, "bold"),
                fg_color="transparent", hover_color=T("nav_hover"),
                text_color="#FFFFFF" if (primary or danger) else T("text"),
                command=lambda: (dlg.destroy(), cmd()),
            )
            btn.pack(fill="x", padx=4, pady=(3, 0))
            ctk.CTkLabel(
                f, text=sub, anchor="w",
                font=ctk.CTkFont("Segoe UI", 9),
                text_color="#FFE5D8" if (primary or danger) else T("text_muted"),
            ).pack(anchor="w", padx=12, pady=(0, 4))

        def section(text):
            lbl = ctk.CTkLabel(
                dlg, text=text, anchor="w",
                font=ctk.CTkFont("Segoe UI", 10, "bold"),
                text_color=T("text_muted"),
            )
            lbl.pack(anchor="w", padx=22, pady=(10, 2))

        # GABUNGAN
        section("⚡  GABUNGAN")
        make_btn(dlg, "🚀  Auto-tap: Growtopia + Google Play",
                 "Hapus data Growtopia, lalu lanjut hapus data Layanan Google Play",
                 self._clear_both_via_ui, danger=True)

        # GROWTOPIA
        section("🎮  GROWTOPIA")
        make_btn(dlg, "🤖  Auto-tap UI",
                 "App info → Penyimpanan → Hapus data → konfirmasi",
                 lambda: self._run_in_thread(
                     self._action_ui, GROWTOPIA_PACKAGE, "Growtopia"),
                 primary=True)
        make_btn(dlg, "⚡  Cepat (pm clear)",
                 "adb shell pm clear" + (
                     " — kemungkinan gagal" if strat.PM_CLEAR_BLOCKED else ""),
                 lambda: self._confirm_then_run(
                     "Hapus data Growtopia via pm clear?",
                     self._action_pm, GROWTOPIA_PACKAGE, "Growtopia"))
        make_btn(dlg, "🖥  Buka App info saja",
                 "Buka halaman App info Growtopia, hapus manual",
                 lambda: self._run_in_thread(
                     self._action_info, GROWTOPIA_PACKAGE, "Growtopia"))

        # GMS
        section("🔧  LAYANAN GOOGLE PLAY")
        make_btn(dlg, "🤖  Auto-tap UI",
                 "App info → Penyimpanan → Kelola ruang → Hapus semua data",
                 lambda: self._run_in_thread(
                     self._action_ui, GMS_PACKAGE, "Layanan Google Play"),
                 primary=True)
        make_btn(dlg, "⚡  Cepat (pm clear)",
                 "adb shell pm clear com.google.android.gms",
                 lambda: self._confirm_then_run(
                     "Hapus data Layanan Google Play via pm clear?",
                     self._action_pm, GMS_PACKAGE, "Layanan Google Play"))
        make_btn(dlg, "🖥  Buka App info saja",
                 "Buka halaman App info Layanan Google Play, hapus manual",
                 lambda: self._run_in_thread(
                     self._action_info, GMS_PACKAGE, "Layanan Google Play"))

        ctk.CTkButton(
            dlg, text="Batal", height=32, width=80,
            font=ctk.CTkFont("Segoe UI", 11),
            fg_color="transparent", border_width=1,
            border_color=T("border"), text_color=T("text_muted"),
            hover_color=T("nav_hover"),
            command=dlg.destroy,
        ).pack(side="right", padx=20, pady=12)

    def _run_in_thread(self, fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def _confirm_then_run(self, msg, fn, *args):
        if not messagebox.askyesno("Konfirmasi", msg):
            return
        self._run_in_thread(fn, *args)

    def _action_ui(self, pkg, label):
        """Wrapper: konfirmasi + UI auto-tap untuk satu app."""
        if not messagebox.askyesno(
            "Konfirmasi",
            f"Auto-tap UI: hapus data {label}?\n"
            f"Pastikan HP tidak terkunci & layar menyala."
        ):
            return
        try:
            runner = self._make_runner()
            # Untuk Growtopia, resolve package real (handle variasi nama)
            real_pkg = pkg
            if pkg == GROWTOPIA_PACKAGE:
                real_pkg = find_growtopia_package(self._adb_path(),
                                                   self.current_serial)
            ok = runner.clear_via_ui(real_pkg, label)
            self.after(0, lambda: self._toast(
                "Sukses" if ok else "Gagal",
                f"{label}: {'auto-tap selesai' if ok else 'lihat log untuk detail'}",
                error=not ok,
            ))
        except Exception as e:
            self._log(f"Error: {e} ❌")
            self.after(0, lambda: self._toast("Error", str(e), error=True))
        finally:
            self.after(1500, lambda: self.progress.set(0))

    def _action_pm(self, pkg, label):
        """Wrapper: pm clear untuk satu app."""
        try:
            runner = self._make_runner()
            real_pkg = pkg
            if pkg == GROWTOPIA_PACKAGE:
                real_pkg = find_growtopia_package(self._adb_path(),
                                                   self.current_serial)
            ok, last_out = runner.clear_via_pm(real_pkg, label)
            if ok:
                self.after(0, lambda: self._toast(
                    "Sukses", f"{label}: data dihapus."))
            else:
                msg = last_out.splitlines()[0] if last_out else "pm clear gagal"
                # Auto-fallback ke buka App info kalau SecurityException
                if "SecurityException" in last_out:
                    self._log("Auto-fallback: buka App info untuk tap manual…")
                    runner.open_app_info(real_pkg, label)
                    self.after(0, lambda: self._toast(
                        "ADB diblokir OS",
                        f"{label}: stock ROM blok pm clear.\n"
                        "App info dibuka — tap manual.", error=True))
                else:
                    self.after(0, lambda: self._toast(
                        "Gagal", f"{msg}\nCoba 'Auto-tap UI'.", error=True))
        except Exception as e:
            self._log(f"Error: {e} ❌")
            self.after(0, lambda: self._toast("Error", str(e), error=True))
        finally:
            self.after(1500, lambda: self.progress.set(0))

    def _action_info(self, pkg, label):
        """Wrapper: buka App info saja."""
        try:
            runner = self._make_runner()
            real_pkg = pkg
            if pkg == GROWTOPIA_PACKAGE:
                real_pkg = find_growtopia_package(self._adb_path(),
                                                   self.current_serial)
            ok = runner.open_app_info(real_pkg, label)
            self.after(0, lambda: self._toast(
                "Dibuka" if ok else "Gagal",
                f"App info {label} {'terbuka' if ok else 'gagal dibuka'} di HP.",
                error=not ok,
            ))
        except Exception as e:
            self.after(0, lambda: self._toast("Error", str(e), error=True))

    def _clear_both_via_ui(self):
        """Combined: Growtopia + GMS via UI auto-tap."""
        if not messagebox.askyesno(
            "Konfirmasi GABUNGAN",
            "Hapus data berurutan:\n\n"
            "1. Growtopia\n"
            "2. Layanan Google Play\n\n"
            "Pastikan HP tidak terkunci. Lanjutkan?"
        ):
            return
        self._run_in_thread(self._do_clear_both)

    def _do_clear_both(self):
        try:
            runner = self._make_runner()
            gt_pkg = find_growtopia_package(self._adb_path(),
                                             self.current_serial)
            self._log("═══ MULAI HAPUS GABUNGAN ═══")
            # Growtopia: data only (gak ada cache yang perlu di-clear)
            # GMS: data + cache (sesuai flow iQOO)
            results = runner.clear_multiple_via_ui(
                [
                    (gt_pkg,      "Growtopia"),
                    (GMS_PACKAGE, "Layanan Google Play"),
                ],
                with_cache_for={GMS_PACKAGE},
                with_airplane=True,
            )
            ok_count = sum(results)
            total    = len(results)
            self._log(f"═══ SELESAI: {ok_count}/{total} sukses ═══")
            if ok_count == total:
                self.after(0, lambda: self._toast(
                    "Sukses", f"Semua {total} app berhasil dihapus."))
            elif ok_count > 0:
                self.after(0, lambda: self._toast(
                    "Sebagian", f"{ok_count}/{total} sukses — cek log.",
                    error=True))
            else:
                self.after(0, lambda: self._toast(
                    "Gagal", "Tidak ada yang berhasil. Cek log.",
                    error=True))
        except Exception as e:
            self._log(f"Error: {e} ❌")
            self.after(0, lambda: self._toast("Error", str(e), error=True))
        finally:
            self.after(1500, lambda: self.progress.set(0))

    # ══════════════════════ HISTORY ════════════════════════════════

    def _load_history(self):
        try:
            if os.path.exists(HISTORY_FILE):
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    self.history = json.load(f)
        except Exception:
            self.history = []

    def _save_history(self):
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _clear_history(self):
        if not self.history:
            return
        if messagebox.askyesno("Hapus Riwayat", "Hapus semua riwayat screenshot?"):
            self.history = []
            self._save_history()
            self._refresh_history_ui()
            self._log("Riwayat dihapus")

    def _refresh_history_ui(self):
        for w in self.hist_scroll.winfo_children():
            w.destroy()
        if not self.history:
            lbl = ctk.CTkLabel(self.hist_scroll, text="Belum ada screenshot.",
                                font=ctk.CTkFont("Segoe UI", 13))
            lbl.pack(pady=40)
            self._reg(lbl, {"text_color": "text_muted"})
            return

        for item in self.history:
            row = ctk.CTkFrame(self.hist_scroll, corner_radius=10, height=60)
            row.pack(fill="x", pady=4, padx=4)
            row.pack_propagate(False)
            self._reg(row, {"fg_color": "nav_active"})
            bar = ctk.CTkFrame(row, width=4, corner_radius=2,
                                fg_color=T("accent"))
            bar.pack(side="left", fill="y", padx=(10, 12), pady=10)
            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="both", expand=True, pady=8)
            fn = ctk.CTkLabel(info, text=item["filename"],
                               font=ctk.CTkFont("Segoe UI", 11, "bold"),
                               anchor="w")
            fn.pack(anchor="w")
            self._reg(fn, {"text_color": "text"})
            meta = ctk.CTkLabel(info,
                                 text=f"{item['device']}  ·  {item['timestamp']}",
                                 font=ctk.CTkFont("Segoe UI", 10), anchor="w")
            meta.pack(anchor="w")
            self._reg(meta, {"text_color": "text_muted"})
            p = item["path"]
            ob = ctk.CTkButton(row, text="Buka", width=70, height=30,
                                corner_radius=8,
                                font=ctk.CTkFont("Segoe UI", 11),
                                fg_color="transparent", border_width=1,
                                command=lambda path=p: os.startfile(path))
            ob.pack(side="right", padx=12)
            self._reg(ob, {"border_color": "border", "text_color": "text",
                           "hover_color": "nav_hover"})

    # ══════════════════════ SETTINGS SAVE ══════════════════════════

    def _save_settings(self):
        global ADB_CMD, SCRCPY_EXE, SAVE_FOLDER, POLL_INTERVAL_MS
        ADB_CMD          = self.adb_var.get()
        SCRCPY_EXE       = self.scrcpy_var.get()
        SAVE_FOLDER      = self.save_var.get()
        POLL_INTERVAL_MS = int(self.poll_slider.get()) * 1000
        self._log("Pengaturan disimpan ✅")
        self._toast("Tersimpan", "Pengaturan berhasil disimpan!")

    # ══════════════════════ UI HELPERS ═════════════════════════════

    def _card(self, parent, pady_top=12):
        outer = ctk.CTkFrame(parent, fg_color="transparent")
        outer.pack(fill="x", padx=28, pady=(pady_top, 0))
        card = ctk.CTkFrame(outer, corner_radius=12)
        card.pack(fill="x")
        self._reg(card, {"fg_color": "card"})
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)
        return inner

    def _sec(self, parent, text, padx=0, pady_top=0):
        lbl = ctk.CTkLabel(parent, text=text,
                            font=ctk.CTkFont("Segoe UI", 11, "bold"),
                            anchor="w")
        lbl.pack(anchor="w", padx=padx, pady=(pady_top, 0))
        self._reg(lbl, {"text_color": "text_muted"})
        return lbl

    def _mlbl(self, parent, text, width=None):
        kw = {"width": width} if width else {}
        lbl = ctk.CTkLabel(parent, text=text,
                            font=ctk.CTkFont("Segoe UI", 12), anchor="w", **kw)
        self._reg(lbl, {"text_color": "text_muted"})
        return lbl

    def _show_preview(self, path):
        if not PIL_AVAILABLE:
            return
        try:
            img = Image.open(path)
            img.thumbnail((280, 460))
            ci = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
            self.preview_lbl.configure(image=ci, text="")
            self.preview_lbl._ctk_image = ci
        except Exception:
            self.preview_lbl.configure(text="Gagal load preview")

    def _log(self, text):
        def _w():
            ts = datetime.now().strftime("%H:%M:%S")
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"[{ts}]  {text}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _w)

    def _toast(self, title, message, error=False):
        t = ctk.CTkToplevel(self)
        t.title("")
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        w, h = 360, 80
        sx = self.winfo_x() + self.winfo_width()  - w - 20
        sy = self.winfo_y() + self.winfo_height() - h - 20
        t.geometry(f"{w}x{h}+{sx}+{sy}")
        t.configure(fg_color=T("danger") if error else T("success"))
        f = ctk.CTkFrame(t, fg_color="transparent")
        f.pack(fill="both", expand=True, padx=14, pady=10)
        ctk.CTkLabel(f, text=title,
                     font=ctk.CTkFont("Segoe UI", 12, "bold"),
                     text_color="white").pack(anchor="w")
        ctk.CTkLabel(f, text=message,
                     font=ctk.CTkFont("Segoe UI", 10),
                     text_color="white", wraplength=330).pack(anchor="w")
        t.after(2500, t.destroy)

    def _on_close(self):
        self._save_history()
        self._save_config()
        self.destroy()


# ═══════════════════════════════ ENTRY ═════════════════════════════════

if __name__ == "__main__":
    app = App()
    app.mainloop()
