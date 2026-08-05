"""Per-brand clear-data strategies.

Setiap brand ROM punya layout & text yang sedikit beda untuk hapus data:
- iQOO/Vivo (Funtouch/OriginOS) — pm clear di-blok
- Realme/OPPO (ColorOS)
- Xiaomi/Redmi/POCO (MIUI/HyperOS) — pm clear sering di-blok
- Samsung (One UI)
- Stock Android / Pixel (Material 3 standar)

Cara nambah strategy baru:
1. Subclass ClearStrategy
2. Override field yang perlu (text candidates, timeout, dll)
3. Tambah ke _BRAND_MAP di bawah
"""


class ClearStrategy:
    """Base strategy — default values cocok untuk kebanyakan device."""
    name = "Default"
    notes = ""

    # Text candidates per step (prioritas dari atas ke bawah)
    STORAGE_MENU = [
        "Penggunaan penyimpanan", "Pengaturan penyimpanan",
        "Penyimpanan",
        "Storage usage", "Storage & cache", "Storage",
    ]
    CLEAR_BUTTON = [
        # Indonesia: "Bersihkan" (iQOO/Vivo/Realme) vs "Hapus" (stock/Samsung)
        "Bersihkan data", "Hapus data", "Clear data",
        "BERSIHKAN DATA", "HAPUS DATA", "CLEAR DATA",
        "Kelola ruang", "Manage space",
        "Hapus semua data", "Bersihkan semua data", "Clear all data",
        "Hapus penyimpanan", "Bersihkan penyimpanan", "Clear storage",
    ]
    POST_KELOLA_CLEAR = [
        "Hapus semua data", "Bersihkan semua data", "Clear all data",
        "Hapus data", "Bersihkan data", "Clear data",
    ]
    CONFIRM_PRIMARY = ["Konfirmasi", "Confirm"]
    CONFIRM_FALLBACK = [
        # iQOO Growtopia dialog pakai "Hapus" sebagai tombol konfirmasi
        "Hapus", "Delete", "HAPUS", "DELETE",
        "OK", "Ok", "Ya", "Yes",
    ]
    # Indicator teks yang menandakan halaman "Penyimpanan total" GMS sudah loaded
    # (setelah tap Kelola ruang, halaman ini perlu waktu render lama)
    KELOLA_LOADED_INDICATOR = [
        "Ini adalah total",                     # ID
        "Total data penyimpanan dari layanan",  # ID — subtitle
        "This is the total",                     # EN
    ]
    # Tombol cache (step opsional setelah hapus data)
    CACHE_CLEAR_BUTTON = [
        "Bersihkan cache", "Hapus cache", "Clear cache",
        "BERSIHKAN CACHE", "HAPUS CACHE", "CLEAR CACHE",
    ]
    # Airplane mode toggle (di quick settings)
    AIRPLANE_TOGGLE = [
        "Mode pesawat", "Mode Pesawat", "Pesawat",
        "Airplane mode", "Airplane Mode",
    ]

    # Timeouts (detik) — bisa override per brand
    UI_PENYIMPANAN_TIMEOUT = 10.0
    UI_CLEAR_TIMEOUT       = 10.0
    UI_KELOLA_WAIT         = 20.0  # extra wait setelah tap Kelola ruang (GMS)
    UI_CONFIRM_TIMEOUT     = 5.0
    UI_CACHE_TIMEOUT       = 5.0
    UI_AIRPLANE_TIMEOUT    = 6.0
    OCR_TIMEOUT            = 8.0

    # Flag flow opsional
    PM_CLEAR_BLOCKED       = False  # True kalau brand ini blok pm clear
    INCLUDE_CACHE_CLEAR    = True   # True = setelah hapus data, lanjut hapus cache
    INCLUDE_AIRPLANE_RESET = True   # True = di akhir GABUNGAN toggle airplane mode


# ─────────── iQOO / Vivo (Funtouch / OriginOS) ────────────

class IqooStrategy(ClearStrategy):
    name = "iQOO / Vivo"
    notes = "Funtouch/OriginOS — pakai 'Bersihkan data' + 'Bersihkan cache' + airplane reset"
    PM_CLEAR_BLOCKED = True
    # iQOO/Vivo pakai "Penggunaan penyimpanan" exact
    STORAGE_MENU = [
        "Penggunaan penyimpanan", "Penyimpanan",
        "Storage usage", "Storage",
    ]
    # iQOO pakai "Bersihkan" — prioritaskan di atas
    CLEAR_BUTTON = [
        "Bersihkan data", "BERSIHKAN DATA",
        "Hapus data", "Clear data",
        "Kelola ruang", "Manage space",
        "Hapus semua data", "Bersihkan semua data", "Clear all data",
    ]
    POST_KELOLA_CLEAR = [
        "Hapus semua data", "Bersihkan semua data", "Clear all data",
    ]
    # Growtopia dialog di iQOO confirm pakai "Hapus", GMS pakai "Konfirmasi"
    CONFIRM_PRIMARY = ["Konfirmasi", "Hapus", "Confirm"]
    CACHE_CLEAR_BUTTON = [
        "Bersihkan cache", "BERSIHKAN CACHE",
        "Hapus cache", "Clear cache",
    ]
    AIRPLANE_TOGGLE = ["Mode pesawat", "Pesawat", "Mode Pesawat"]
    INCLUDE_CACHE_CLEAR    = True
    INCLUDE_AIRPLANE_RESET = True


class VivoStrategy(IqooStrategy):
    name = "vivo"


# ─────────── Realme / OPPO (ColorOS) ──────────────────────

class RealmeStrategy(ClearStrategy):
    name = "Realme / OPPO"
    notes = ("ColorOS — Growtopia: hapus data + 'Hapus'. "
             "GMS: Kelola ruang → SCROLL DOWN → 'Hapus semua data' → "
             "'Konfirmasi' → Bersihkan cache + airplane reset")
    PM_CLEAR_BLOCKED = False
    # ColorOS animasi agak lambat — tambah timeout
    UI_CLEAR_TIMEOUT   = 12.0
    UI_KELOLA_WAIT     = 25.0  # screen Penyimpanan total loading lama
    UI_CONFIRM_TIMEOUT = 6.0
    # ColorOS confirm dialog: utama "Konfirmasi", Growtopia pakai "Hapus"
    CONFIRM_PRIMARY  = ["Konfirmasi", "Hapus", "Confirm"]
    CONFIRM_FALLBACK = ["OK", "Ok", "Ya", "Yes", "Delete"]
    INCLUDE_CACHE_CLEAR    = True
    INCLUDE_AIRPLANE_RESET = True


# ─────────── Xiaomi / Redmi / POCO (MIUI / HyperOS) ───────

class XiaomiStrategy(ClearStrategy):
    name = "Xiaomi / Redmi / POCO"
    notes = "MIUI/HyperOS — pm clear sering di-blok; UI auto-tap aman."
    PM_CLEAR_BLOCKED = True


# ─────────── Samsung (One UI) ─────────────────────────────

class SamsungStrategy(ClearStrategy):
    name = "Samsung"
    notes = "One UI — pm clear biasanya bisa, layout standar."
    # Samsung pakai "Storage" + "Clear data" / "Hapus data"


# ─────────── Stock Android / Pixel ────────────────────────

class StockStrategy(ClearStrategy):
    name = "Stock Android / Pixel"
    notes = "Pixel/stock — pm clear paling reliable, Material 3."
    UI_KELOLA_WAIT = 25.0  # GMS di Pixel kadang lebih lama


# ─────────── Factory ──────────────────────────────────────

_BRAND_MAP = {
    "iqoo":     IqooStrategy,
    "vivo":     VivoStrategy,
    "realme":   RealmeStrategy,
    "oppo":     RealmeStrategy,
    "xiaomi":   XiaomiStrategy,
    "redmi":    XiaomiStrategy,
    "poco":     XiaomiStrategy,
    "samsung":  SamsungStrategy,
    "pixel":    StockStrategy,
    "google":   StockStrategy,
    "nokia":    StockStrategy,
    "motorola": StockStrategy,
}


def get_strategy(brand: str) -> ClearStrategy:
    """Factory: pilih strategy berdasarkan brand string (case-insensitive substring)."""
    b = (brand or "").lower()
    for key, cls in _BRAND_MAP.items():
        if key in b:
            return cls()
    return ClearStrategy()


def list_supported_brands():
    """Untuk debug/tampilan: daftar brand yang dikenal."""
    return sorted(set(cls().name for cls in _BRAND_MAP.values()))
