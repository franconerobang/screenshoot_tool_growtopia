"""ADB low-level utilities & device identification.

Semua fungsi shell ADB ada di sini. Tidak ada GUI / UI automation.
"""
import subprocess
import re

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW — supaya CMD tidak muncul (Windows)


def run_cmd(cmd, timeout=15):
    """Run command, return decoded stdout (+stderr). Raises CalledProcessError."""
    return subprocess.check_output(
        [str(c) for c in cmd],
        stderr=subprocess.STDOUT, timeout=timeout,
        creationflags=NO_WINDOW,
    ).decode(errors="ignore")


def run_cmd_raw(cmd, timeout=15):
    """Run command, return (returncode, stdout+stderr). Tidak raise."""
    res = subprocess.run(
        [str(c) for c in cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        timeout=timeout, creationflags=NO_WINDOW,
    )
    return res.returncode, res.stdout.decode(errors="ignore")


def sanitize(name):
    if not name:
        return "unknown"
    s = re.sub(r"[^A-Za-z0-9_\-\.]", "",
               name.replace(" ", "_").replace("/", "_").replace("\\", "_"))
    return s or "unknown"


def infer_brand(model):
    """Tebak brand dari string model (mis. 'iQOO 9' -> 'iQOO')."""
    if not model:
        return None
    m = model.lower()
    for k, v in {
        "iqoo": "iQOO", "vivo": "vivo", "realme": "realme",
        "samsung": "Samsung", "xiaomi": "Xiaomi", "oppo": "OPPO",
        "poco": "POCO", "oneplus": "OnePlus", "huawei": "Huawei",
        "pixel": "Pixel",
    }.items():
        if k in m:
            return v
    return "iQOO" if re.match(r"^i\d+", m) else None


def get_device_identity(adb_path, serial):
    """Return (brand, model) untuk device."""
    def prop(p):
        try:
            return run_cmd([adb_path, "-s", serial, "shell", "getprop", p],
                           timeout=3).strip()
        except Exception:
            return ""
    brand = prop("ro.product.brand")
    mfr   = prop("ro.product.manufacturer")
    model = prop("ro.product.model") or serial
    return (brand or mfr or infer_brand(model) or "Unknown"), model


def get_current_user(adb_path, serial):
    """Get current Android user ID (handle multi-user)."""
    try:
        out = run_cmd([adb_path, "-s", serial,
                       "shell", "am", "get-current-user"],
                      timeout=5).strip()
        if out.isdigit():
            return out
    except Exception:
        pass
    return "0"


def find_package(adb_path, serial, partial_name):
    """Cari package yang nama-nya mengandung partial_name (case-insensitive).
    Return string package terpendek yang match, atau None."""
    try:
        out = run_cmd([adb_path, "-s", serial,
                       "shell", "pm", "list", "packages"], timeout=8)
    except Exception:
        return None
    candidates = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            pkg = line[8:]
            if partial_name.lower() in pkg.lower():
                candidates.append(pkg)
    if not candidates:
        return None
    return sorted(candidates, key=len)[0]


def list_devices(adb_path):
    """Return list of (serial, model_guess) untuk semua device yang terhubung."""
    try:
        out = run_cmd([adb_path, "devices", "-l"], timeout=4)
    except Exception:
        return []
    devs = []
    for line in out.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == "device":
            serial = parts[0]
            model = next((p.split("model:")[1] for p in parts
                          if p.startswith("model:")), serial)
            devs.append((serial, model))
    return devs
