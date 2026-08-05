"""UI inspection: uiautomator dump + OCR fallback.

Berisi semua logika untuk:
- Dump UI hierarchy device (XML)
- Cari element by text (dengan prioritas clickable=true)
- Polling sampai element muncul
- OCR fallback via Tesseract kalau dump miss
"""
import os
import re
import time
import subprocess
import xml.etree.ElementTree as ET

from adb_core import run_cmd_raw, NO_WINDOW

# Optional OCR (untuk dialog yang tidak ke-detect uiautomator dump)
try:
    import pytesseract
    from PIL import Image
    import io as _io
    for _p in [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]:
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False


# ──────────────── uiautomator dump ─────────────────────

def ui_dump(adb_path, serial, logger=None):
    """Dump UI hierarchy -> XML root. Return None on failure."""
    try:
        rc, _ = run_cmd_raw([adb_path, "-s", serial,
                             "shell", "uiautomator", "dump",
                             "/sdcard/ui_dump.xml"], timeout=10)
        if rc != 0:
            return None
        rc, xml_str = run_cmd_raw([adb_path, "-s", serial,
                                   "shell", "cat", "/sdcard/ui_dump.xml"],
                                  timeout=8)
        if rc != 0 or not xml_str.strip().startswith("<"):
            return None
        return ET.fromstring(xml_str)
    except Exception as e:
        if logger:
            logger(f"UI dump error: {e}")
        return None


def find_tap_target(root, texts, skip=None):
    """Cari node yang text-nya match. Prioritas:
      1. EXACT match + clickable=true   (paling akurat — pasti tombol)
      2. EXACT match + clickable ancestor (text di dalam Button)
      3. EXACT match (any)              (label biasa)
      4. PARTIAL match + clickable
      5. PARTIAL match (any)
    Return (cx, cy) atau None.
    """
    if root is None:
        return None
    skip = skip or set()
    wanted = [t.lower() for t in texts]
    parent = {c: p for p in root.iter() for c in p}

    def bounds_center(node):
        b = node.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
        if not m:
            return None
        x1, y1, x2, y2 = map(int, m.groups())
        if x2 <= x1 or y2 <= y1:
            return None
        return (x1 + x2) // 2, (y1 + y2) // 2

    def find_clickable_ancestor(node, max_up=4):
        cur = node
        for _ in range(max_up):
            if (cur.get("clickable") or "").lower() == "true":
                return cur
            cur = parent.get(cur)
            if cur is None:
                return None
        return None

    def matches(node, exact_only):
        t = (node.get("text") or "").strip().lower()
        d = (node.get("content-desc") or "").strip().lower()
        if not t and not d:
            return False
        for w in wanted:
            if exact_only:
                if w == t or w == d:
                    return True
            else:
                if len(w) > 3 and (w in t or w in d):
                    return True
        return False

    def try_pass(want_clickable, exact_only):
        for node in root.iter("node"):
            if not matches(node, exact_only):
                continue
            if want_clickable:
                if (node.get("clickable") or "").lower() == "true":
                    c = bounds_center(node)
                else:
                    anc = find_clickable_ancestor(node)
                    if anc is None:
                        continue
                    c = bounds_center(anc)
            else:
                c = bounds_center(node)
            if c and f"{c[0]}_{c[1]}" not in skip:
                return c
        return None

    for wc, eo in [(True, True), (False, True), (True, False), (False, False)]:
        r = try_pass(want_clickable=wc, exact_only=eo)
        if r:
            return r
    return None


def ui_tap(adb_path, serial, x, y):
    run_cmd_raw([adb_path, "-s", serial,
                 "shell", "input", "tap", str(x), str(y)], timeout=5)


def get_screen_size(adb_path, serial):
    """Return (width, height) device, atau None kalau gagal."""
    try:
        rc, out = run_cmd_raw([adb_path, "-s", serial,
                               "shell", "wm", "size"], timeout=5)
        if rc == 0:
            m = re.search(r"(\d+)x(\d+)", out)
            if m:
                return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return None


def ui_swipe(adb_path, serial, direction="down", screen_size=None,
             duration_ms=400):
    """Swipe gesture untuk scroll.

    direction:
      'down' = scroll konten ke bawah (lihat bagian bawah halaman) — swipe up
      'up'   = scroll konten ke atas (lihat bagian atas halaman)   — swipe down
    """
    if screen_size is None:
        screen_size = get_screen_size(adb_path, serial) or (1080, 2400)
    w, h = screen_size
    cx = w // 2
    if direction == "down":
        # Konten naik (lihat bagian bawah): swipe dari bawah ke atas
        y1, y2 = int(h * 0.70), int(h * 0.30)
    else:
        y1, y2 = int(h * 0.30), int(h * 0.70)
    run_cmd_raw([adb_path, "-s", serial,
                 "shell", "input", "swipe",
                 str(cx), str(y1), str(cx), str(y2), str(duration_ms)],
                timeout=5)


def ui_wait_for(adb_path, serial, texts, timeout=12.0, interval=1.2,
                skip=None, logger=None):
    """Poll uiautomator dump sampai ketemu target, atau timeout.
    Return (root, coord) atau (None, None)."""
    start = time.time()
    attempt = 0
    while time.time() - start < timeout:
        attempt += 1
        root = ui_dump(adb_path, serial, logger)
        target = find_tap_target(root, texts, skip=skip)
        if target:
            return root, target
        elapsed = time.time() - start
        if logger:
            logger(f"  …menunggu UI ({elapsed:.1f}s, attempt {attempt})")
        time.sleep(interval)
    return None, None


def is_manage_space_target(root, target):
    """Cek apakah koordinat target adalah tombol 'Kelola ruang' / 'Manage space'."""
    if root is None or target is None:
        return False
    cx, cy = target
    for node in root.iter("node"):
        b = node.get("bounds") or ""
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        ncx, ncy = (x1 + x2) // 2, (y1 + y2) // 2
        if ncx == cx and ncy == cy:
            t = (node.get("text") or "").lower()
            d = (node.get("content-desc") or "").lower()
            return ("kelola" in t or "manage" in t or
                    "kelola" in d or "manage" in d)
    return False


# ──────────────── OCR fallback ─────────────────────────

def ocr_find_text(adb_path, serial, texts, timeout=8.0, interval=1.5,
                  logger=None):
    """OCR fallback: screenshot device, OCR via Tesseract, cari text.
    Return (cx, cy) atau None."""
    if not OCR_AVAILABLE:
        if logger:
            logger("⚠ pytesseract tidak terinstall — skip OCR fallback")
        return None
    wanted = [t.lower() for t in texts]
    start = time.time()
    attempt = 0
    while time.time() - start < timeout:
        attempt += 1
        try:
            proc = subprocess.run(
                [adb_path, "-s", serial, "exec-out", "screencap", "-p"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=15, creationflags=NO_WINDOW,
            )
            if proc.returncode != 0 or not proc.stdout:
                time.sleep(interval)
                continue
            img = Image.open(_io.BytesIO(proc.stdout))
            try:
                data = pytesseract.image_to_data(
                    img, lang="ind+eng",
                    output_type=pytesseract.Output.DICT)
            except pytesseract.TesseractError:
                data = pytesseract.image_to_data(
                    img, lang="eng",
                    output_type=pytesseract.Output.DICT)

            n = len(data.get("text", []))
            # Pass 1: EXACT
            for i in range(n):
                t = (data["text"][i] or "").strip().lower()
                if not t:
                    continue
                conf = int(data.get("conf", [0] * n)[i] or 0)
                if conf < 30:
                    continue
                for w in wanted:
                    if len(w) > 3 and w in t:
                        x = data["left"][i] + data["width"][i] // 2
                        y = data["top"][i] + data["height"][i] // 2
                        if logger:
                            logger(f"  OCR partial '{w}' in '{t}' @ ({x},{y})")
                        return (x, y)
        except Exception as e:
            if logger:
                logger(f"  OCR error: {e}")

        elapsed = time.time() - start
        if logger:
            logger(f"  …menunggu OCR ({elapsed:.1f}s, attempt {attempt})")
        time.sleep(interval)
    return None


# ──────────────── Smart combined ──────────────────────

def find_text_smart(adb_path, serial, texts, ui_timeout=8.0, ocr_timeout=6.0,
                    skip=None, label="", logger=None):
    """Helper: uiautomator dump dulu (cepat), fallback OCR (akurat)."""
    root, target = ui_wait_for(adb_path, serial, texts,
                                timeout=ui_timeout, interval=1.0,
                                skip=skip, logger=logger)
    if target:
        return target
    if OCR_AVAILABLE and logger:
        tag = f" ({label})" if label else ""
        logger(f"Dump UI miss{tag} — fallback OCR…")
    return ocr_find_text(adb_path, serial, texts,
                         timeout=ocr_timeout, logger=logger)


def find_text_smart_with_scroll(adb_path, serial, texts,
                                  ui_timeout=8.0, ocr_timeout=6.0,
                                  max_scrolls=3, skip=None,
                                  label="", logger=None,
                                  screen_size=None):
    """Seperti find_text_smart, tapi auto-scroll ke bawah kalau gak ketemu."""
    target = find_text_smart(adb_path, serial, texts,
                              ui_timeout=ui_timeout, ocr_timeout=ocr_timeout,
                              skip=skip, label=label, logger=logger)
    if target:
        return target

    if logger:
        logger(f"  Belum ketemu — scroll fallback ({max_scrolls}x)…")
    for i in range(max_scrolls):
        ui_swipe(adb_path, serial, direction="down",
                 screen_size=screen_size)
        time.sleep(0.8)
        if logger:
            logger(f"  Scroll #{i+1} done, retry find…")
        target = find_text_smart(adb_path, serial, texts,
                                  ui_timeout=4.0, ocr_timeout=3.0,
                                  skip=skip, label=label, logger=logger)
        if target:
            return target
    return None
