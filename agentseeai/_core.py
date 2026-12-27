#!/usr/bin/env python3
"""
Agentseeai v2.4.1 — THE FAST EDITION (2026-11-21).
Eyes + hands for ANY AI agent. No AI and no API key inside.
The agent you already use (Claude Code, Codex, Gemini CLI, Cursor...) is the brain.

WHAT'S NEW IN v2 (why it is fast — milliseconds):
  1. FAST SERVER  : `agentseeai serve` = persistent process. CLI auto-forwards
                    to it -> no Python startup per action (saves 300-600 ms).
  2. FRAME CACHE : screenshot TTL cache + persistent mss instance
                    (saves 30-80 ms per look; reads reuse, writes invalidate).
  3. OCR UPGRADE  : word BOXES + hash cache + REGION OCR + RapidOCR engine
                    (auto: rapidocr if installed, else tesseract).
                    click_text now works even with no accessibility tree —
                    it clicks text found by OCR.
  4. FUZZY FIND   : "Logn" still finds "Login" (rapidfuzz or difflib).
  5. BATCH `do`   : one call = many actions in one process (macros).
  6. ADAPTIVE     : settle 400ms->120ms (config), instant typing via clipboard,
                    open_app waits for real change instead of fixed sleep,
                    wait_change early-exits.
  7. NEW TOOLS    : find_image (template), pixel, find_color, read_screen(region),
                    do(steps), bench, doctor v2.
  8. MCP BUILT-IN : MCP stdio server implemented inside (no `pip install mcp`
                    needed anymore). `agentseeai mcp` just works.

SETUP (one time)
    pip install mss pyautogui pillow pyperclip
    # Optional (OCR): pip install pytesseract   (+ Tesseract binary)
    # Optional (faster OCR): pip install rapidocr-onnxruntime
    # Optional (template/image find): pip install opencv-python numpy

USE WITH AN MCP AGENT
    agentseeai mcp
    (Claude Code: claude mcp add agentseeai -- agentseeai mcp)

FAST MODE (start once, then every CLI call is milliseconds)
    agentseeai serve            # keep this window running
    agentseeai click 640 360    # auto-forwarded to the server -> ~1-5 ms
    agentseeai do '[{"cmd":"click","args":[640,360]},{"cmd":"type","args":["hi"]}]'

USE WITH ANY AGENT THAT HAS A TERMINAL (same commands as v1)
    agentseeai shot | click | type | key | wait | tree | find | click_text
    agentseeai events | doctor | bench

SAFETY (unchanged from v1)
    - Slam the mouse into any screen corner = instant abort.
    - Move the mouse yourself = agent pauses and must re-look.
    - touch ~/.agentseeai_stop = hard stop. Delete the file to resume.
    - Viewer is read-only control, localhost only, needs a random token.
    - App allowlist/denylist + max actions per minute in config.
    - Fast server binds 127.0.0.1 ONLY (no network exposure).

SCOPE (real desktop, no sandbox needed)
    - Windows / macOS / Linux X11 (Wayland experimental).
    - Run elevated (Administrator) to act on elevated windows.
    - Not 60 fps video: agent thinking time is seconds per STEP,
      but each individual eye/hand operation is now milliseconds.
"""
import contextlib
import hashlib
import hmac
import inspect
import io
import json
import logging
import os
import secrets
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

VERSION = "2.4.1"
__version__ = VERSION
BUILD_DATE = "2026-11-21"

# ---------------------------------------------------------------- config
CONFIG_PATH = Path.home() / ".agentseeai.json"
DEFAULT_CONFIG = {
    "max_width": 1280,
    "port": 8765,
    "monitor": 1,
    "allowlist": [],
    "denylist": ["Taskmgr.exe", "SystemSettings.exe"],
    "require_confirm": ["powershell.exe", "cmd.exe", "terminal", "sudo"],
    # --- speed (v2 defaults; old config file ki values override ho jati hain) ---
    "settle_ms": 120,             # v1: 400 | har action ke baad intna wait
    "frame_ttl_ms": 250,          # screenshot cache TTL (0 = hamesha fresh)
    "ax_ttl_ms": 500,             # accessibility tree cache TTL
    "fast_port": 8700,            # fast server TCP port (127.0.0.1 only)
    "input_pause_ms": 0,          # pyautogui.PAUSE (v1: 30ms har event)
    "input_backend": "pyautogui",  # pyautogui | sendinput | auto (auto = sendinput on win32)
    "move_duration_ms": 0,        # moveTo duration (v1: 150ms)
    "clipboard_min_chars": 60,    # isse lamba text = clipboard paste (instant)
    "max_actions_per_minute": 240,# v1: 60 — v2 fast mode ke liye 4x
    # --- ocr ---
    "ocr_lang": "eng",
    "ocr_engine": "auto",         # auto | windows | rapidocr | tesseract | off
    # --- misc v1 ---
    "change_threshold": 0.5,
    "jpeg_quality": 60,
    "stream_fps": 6,
    "log_actions": True,
    "log_path": str(Path.home() / ".agentseeai_actions.log"),
    "mouse_abort_corner": True,
    "mouse_pause_threshold": 8,
    "mouse_pause_wait": 1.5,
    "events_path": str(Path.home() / ".agentseeai_events.jsonl"),
    "open_app_adaptive": True,    # window change ka wait (fixed 1s nahi)
    # --- v2.3: ephemeral frames / capture ring ---
    "image_format": "jpeg",       # jpeg | png (inline MCP image + saved screenshot)
    "image_quality": 80,         # jpeg quality for agent images
    "capture_ring": True,         # background capture thread in serve/mcp/view
    "capture_fps": 30,            # ring ka max capture rate
    "capture_idle_s": 10,         # koi read na ho to ring itne second baad band
    "ring_max_age_ms": 400,       # fresh look ke liye acceptable frame age
    "shot_ttl_s": 120,            # screenshot file auto-delete age
    "events_max_bytes": 5242880,  # events jsonl rotate size
    "tool_profile": "full",       # full | minimal (kam tools = kam context)
    "image_delivery": "inline",   # inline | resource (resource_link + resources/read)
    "no_effect_threshold": 0.05,  # changed % isse kam = "no visible effect" warning
}
CFG: dict[str, Any] = DEFAULT_CONFIG.copy()
if CONFIG_PATH.exists():
    try:
        with open(CONFIG_PATH) as f:
            user = json.load(f)
        CFG.update(user)
    except Exception:
        pass

MAXW = CFG["max_width"]
PORT = int(os.environ.get("AGENTSEEAI_PORT", CFG["port"]))
FAST_PORT = int(os.environ.get("AGENTSEEAI_FAST_PORT", CFG["fast_port"]))
STOP_FILE = Path.home() / ".agentseeai_stop"
EVENTS_PATH = Path(CFG["events_path"])
SHOT_DIR = Path(tempfile.gettempdir()) / "agentseeai"  # ephemeral screenshots (auto-cleaned)
MONITOR_IDX = CFG["monitor"]

logging.basicConfig(
    level=logging.INFO if CFG["log_actions"] else logging.WARNING,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        RotatingFileHandler(CFG["log_path"], maxBytes=5 * 1024 * 1024, backupCount=1)
        if CFG["log_path"] else logging.NullHandler(),
        logging.StreamHandler(sys.stderr),
    ],
)
log = logging.getLogger("agentseeai")

# shared state
_lock = threading.RLock()
_action_lock = threading.RLock()  # serializes actions; does NOT block the viewer stream
_rate_lock = threading.Lock()
_prev: list[Any] = [None]            # last committed thumbnail (change detection)
_mouse: list[Any] = [None]          # last known mouse pos (human-move detection)
_session_log: list[dict] = []
_approval_queue: dict[str, dict] = {}
_action_times: list[float] = []


def save_config(cfg):
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CONFIG_PATH)


# ---------------------------------------------------------------- lazy deps
# v1 me ye sab module-load pe import hota tha (~200-400 ms extra per process).
# v2 me SIRF zaroorat pe. Doctor/--help/server ka boot turant.
_PIL: Any = None
_MSS: Any = None
_PAG: Any = None
_HAS: dict[str, bool] = {}


def _pil():
    global _PIL
    if _PIL is None:
        from PIL import Image
        _PIL = Image
    return _PIL


def _mss_mod():
    global _MSS
    if _MSS is None:
        import mss
        _MSS = mss
    return _MSS


def _probe(name: str) -> bool:
    if name not in _HAS:
        try:
            __import__(name)
            _HAS[name] = True
        except Exception:
            _HAS[name] = False
    return _HAS[name]


def _has(name):  # runtime probe (cached)
    return _probe(name)


def _pyautogui():
    """Import + configure pyautogui once, lazily."""
    global _PAG
    if _PAG is None:
        import pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = float(CFG.get("input_pause_ms", 0)) / 1000.0
        _PAG = pyautogui
    return _PAG


# DPI awareness on Windows (once, lazily safe)
def _dpi_aware():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


_dpi_aware()


# ---------------------------------------------------------------- utils
def _hash_bytes(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()[:12]


_SENSITIVE = {"type_text", "clip_set", "type", "clip", "clip_get", "read_screen", "ocr", "ask_approval"}
_SENSITIVE_RESULT = {"type_text", "clip_set", "type", "clip", "clip_get", "read_screen", "ocr", "find_text", "wait_for_text"}


def _event_append(obj: dict) -> None:
    """Append one events line, rotating the file when it gets too big."""
    try:
        max_bytes = int(CFG.get("events_max_bytes", 5 * 1024 * 1024))
        if EVENTS_PATH.exists() and EVENTS_PATH.stat().st_size > max_bytes:
            os.replace(EVENTS_PATH, EVENTS_PATH.with_suffix(EVENTS_PATH.suffix + ".1"))
        with open(EVENTS_PATH, "a") as f:
            f.write(json.dumps(obj) + "\n")
    except Exception:
        pass


def log_action(action, params, result, changed=None):
    safe_params = "[redacted]" if action in _SENSITIVE else params
    safe_result = "[redacted]" if action in _SENSITIVE_RESULT else (result or "")[:200]
    entry = {"t": time.time(), "action": action, "params": safe_params, "result": safe_result}
    _session_log.append(entry)
    if len(_session_log) > 500:
        del _session_log[:-500]
    if CFG["log_actions"]:
        log.info(f"{action}({safe_params}) -> {str(safe_result)[:120]}")
    _event_append({"t": entry["t"], "action": action, "changed": changed})



def _extract_changed(msg: str):
    import re as _re
    m = _re.search(r"changed\s+(\d+\.?\d*)%", str(msg or ""))
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def check_rate_limit():
    with _rate_lock:
        now = time.time()
        window = [t for t in _action_times if now - t < 60]
        if len(window) >= CFG["max_actions_per_minute"]:
            raise RuntimeError(f"Rate limit: {CFG['max_actions_per_minute']} actions/min exceeded. Wait.")
        _action_times.append(now)
        while len(_action_times) > 200:
            _action_times.pop(0)


# ---------------------------------------------------------------- FrameEngine
class FrameEngine:
    """Persistent-mss screenshot engine + TTL cache (THE speed core).

    v1: har frame() pe naya mss instance + full grab. v2: mss instance
    zinda rehta hai (30-80 ms bachat) aur TTL ke andar wali image dobara
    use hoti hai (reads). Likhne wale actions cache ko invalidate karte
    hain taake agent ko hamesha NAYI tasveer mile.
    """

    def __init__(self) -> None:
        self._sct: Any = None
        self._img: Any = None            # scaled cached PIL image
        self._raw: Any = None             # full-res PIL image
        self._ts = 0.0
        self._mon_idx: int | None = None
        self._out = [0, 0]           # scaled size (v1 compat global)
        self._mon_bounds = (0, 0, 1280, 800)  # (left, top, width, height) of captured monitor
        # v2.3 capture ring: one writer thread keeps the latest frame, reads are instant
        self._ring_on = False
        self._ring_thread: threading.Thread | None = None
        self._ring_stop = threading.Event()
        self._last_read = 0.0
        self._dxcam: Any = None
        self._dx_broken = False

    # -- mss lifecycle ---------------------------------------------------
    def _grabber(self):
        if self._sct is None:
            mss_mod = _mss_mod()
            self._sct = mss_mod.MSS()  # mss.mss() is deprecated
        return self._sct

    def _reset(self):
        try:
            if self._sct is not None:
                self._sct.close()
        except Exception:
            pass
        self._sct = None

    # -- raw capture ------------------------------------------------------
    def grab(self, region: dict | None = None):
        """Full-res capture (mss persistent; one retry on stale instance)."""
        PIL = _pil()
        for attempt in (0, 1):
            try:
                s = self._grabber()
                mons = s.monitors
                idx = self._mon_idx if self._mon_idx is not None else MONITOR_IDX
                mon = region or (
                    mons[idx] if 1 <= idx < len(mons) else (mons[1] if len(mons) > 1 else mons[0])
                )
                raw = s.grab(mon)
                if region is None:
                    self._mon_bounds = (int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))
                return PIL.Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            except Exception:
                self._reset()
                if attempt:
                    break
        # fallbacks (headless / odd X servers)
        raw_img = None
        for cmd in (["scrot", "-o", "/tmp/_ld_shot.png"], ["gnome-screenshot", "-f", "/tmp/_ld_shot.png"]):
            try:
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                raw_img = PIL.open("/tmp/_ld_shot.png").convert("RGB")
                break
            except Exception:
                continue
        if raw_img is None:
            try:
                raw_img = _pyautogui().screenshot()
            except Exception:
                raw_img = PIL.new("RGB", (1280, 800), (0, 0, 0))
        return raw_img

    # -- capture ring (v2.3) -------------------------------------------------
    def _grab_fast(self):
        """DXGI (dxcam) frame on Windows. Returns (image, tried).

        (None, False) = unavailable/failed -> caller uses grab().
        (None, True)  = dxcam is active but had no new frame yet.
        """
        if sys.platform != "win32" or not _probe("dxcam") or self._dx_broken:
            return None, False
        try:
            if self._dxcam is None:
                import dxcam
                self._dxcam = dxcam.create(output_idx=max(0, int(MONITOR_IDX) - 1), output_color="RGB")
            arr = self._dxcam.grab()
            if arr is None:
                return None, True
            return _pil().Image.fromarray(arr), True
        except Exception:
            self._dxcam = None
            self._dx_broken = True  # do not pay the failed init again
            return None, False

    def _ring_loop(self):
        """One writer: capture continuously, keep only the latest frame."""
        interval = 1.0 / max(1.0, float(CFG.get("capture_fps", 30)))
        idle = float(CFG.get("capture_idle_s", 10))
        try:
            while not self._ring_stop.is_set():
                if time.time() - self._last_read > idle:
                    break
                t0 = time.time()
                try:
                    if self._img is None:
                        raw = self.grab()  # deterministic first frame
                    else:
                        fast, tried = self._grab_fast()
                        if fast is None and tried:
                            time.sleep(0.005)  # dxcam active, no new frame yet
                            continue
                        raw = fast if fast is not None else self.grab()
                    w = min(MAXW, raw.width)
                    img = raw.resize((w, round(raw.height * w / raw.width)))
                    with _lock:
                        self._img = img
                        self._raw = raw
                        self._ts = time.time()
                        self._out[:] = [img.width, img.height]
                except Exception:
                    time.sleep(0.1)
                dt = time.time() - t0
                if dt < interval:
                    time.sleep(interval - dt)
        finally:
            self._reset()
            with _lock:
                self._ring_on = False

    def start_ring(self) -> bool:
        """Start the background capture thread (False if disabled or already on)."""
        if not CFG.get("capture_ring", True) or self._ring_on:
            return False
        self._ring_on = True
        self._ring_stop.clear()
        self._last_read = time.time()
        self._ring_thread = threading.Thread(target=self._ring_loop, daemon=True, name="agentseeai-capture")
        self._ring_thread.start()
        return True

    def stop_ring(self) -> None:
        self._ring_stop.set()

    def wait_frame(self, after: float = 0.0, timeout: float = 2.0):
        """Ring mode: newest frame captured at/after `after` (proof the action was seen)."""
        if not self._ring_on:
            return self._direct_frame(fresh=True)
        self._last_read = time.time()
        end = time.time() + timeout
        img = None
        while time.time() < end:
            with _lock:
                img, ts = self._img, self._ts
            if img is not None and ts >= after:
                return img
            time.sleep(0.005)
        return img if img is not None else self._direct_frame(fresh=True)

    # -- cached scaled frame -----------------------------------------------
    def frame(self, fresh: bool = False, max_age_ms: float | None = None, monitor_idx=None):
        """Scaled (<= MAXW) frame. Ring latest if running, else TTL cache / grab."""
        if self._ring_on:
            self._last_read = time.time()
            if not fresh and self._img is not None:
                return self._img
            if fresh:
                age = float(CFG.get("ring_max_age_ms", 400)) / 1000.0
                return self.wait_frame(after=time.time() - age)
        return self._direct_frame(fresh=fresh, max_age_ms=max_age_ms, monitor_idx=monitor_idx)

    def _direct_frame(self, fresh: bool = False, max_age_ms: float | None = None, monitor_idx=None):
        with _lock:
            ttl = CFG.get("frame_ttl_ms", 250) if max_age_ms is None else max_age_ms
            stale_mon = monitor_idx is not None and self._mon_idx is not None and monitor_idx != self._mon_idx
            if (
                not fresh
                and self._img is not None
                and not stale_mon
                and (ttl <= 0 or (time.time() - self._ts) * 1000.0 <= ttl)
                and (monitor_idx is None or monitor_idx == self._mon_idx)
            ):
                return self._img
            self._mon_idx = monitor_idx if monitor_idx is not None else MONITOR_IDX
            raw = self.grab()
            w = min(MAXW, raw.width)
            img = raw.resize((w, round(raw.height * w / raw.width)))
            self._img = img
            self._raw = raw
            self._ts = time.time()
            self._out[:] = [img.width, img.height]
            return img

    def raw(self, fresh: bool = False):
        self.frame(fresh=fresh)  # ensures cache + _raw in sync
        return self._raw

    def invalidate(self):
        with _lock:
            self._ts = -1e9  # TTL dead; next read grabs fresh

    # -- change detection ----------------------------------------------------
    def thumb(self, img):
        return img.resize((160, 90)).convert("L").tobytes()

    def change(self, img, commit: bool = True) -> float:
        t, p = self.thumb(img), _prev[0]
        pct = 0.0 if p is None else sum(abs(a - b) for a, b in zip(t, p, strict=False)) / (len(t) * 255) * 100
        if commit:
            with _lock:
                _prev[0] = t
        return round(pct, 1)

    def changed_regions(self, img, grid: int = 16, min_ratio: float = 0.08):
        """Rough changed cells vs the previous look, in scaled image coords.

        Cheap on purpose: compares the 160x90 thumbnails, not full images.
        """
        t, p = self.thumb(img), _prev[0]
        if p is None or len(p) != len(t):
            return []
        tw, th = 160, 90
        cw, ch = tw // grid, th // grid
        if cw < 1 or ch < 1:
            return []
        sx, sy = img.width / tw, img.height / th
        regions = []
        for gy in range(grid):
            for gx in range(grid):
                diff = 0
                for yy in range(gy * ch, (gy + 1) * ch):
                    row = yy * tw
                    for xx in range(gx * cw, (gx + 1) * cw):
                        i = row + xx
                        diff += abs(t[i] - p[i])
                if diff / (cw * ch * 255) >= min_ratio:
                    regions.append((round(gx * cw * sx), round(gy * ch * sy), round(cw * sx), round(ch * sy)))
        return regions


_E = FrameEngine()


def frame(monitor_idx=None):
    """v1-compatible global frame() — TTL-cached (reads fast, writes invalid)."""
    return _E.frame(monitor_idx=monitor_idx)


def get_monitors():
    try:
        s = _E._grabber()
        return s.monitors
    except Exception:
        return [{"left": 0, "top": 0, "width": 1280, "height": 800}]


def encode(img, fmt="PNG", **kw):
    b = io.BytesIO()
    img.save(b, fmt, **kw)
    return b.getvalue()


def encode_img(img):
    """Encode a frame for delivery: (bytes, mimeType). JPEG is ~19x faster than PNG."""
    if str(CFG.get("image_format", "jpeg")).lower() in ("jpg", "jpeg"):
        return encode(img, "JPEG", quality=int(CFG.get("image_quality", 80))), "image/jpeg"
    return encode(img, "PNG"), "image/png"


# ---------------------------------------------------------------- OCR engine
class OCREngine:
    """Multi-engine OCR + word boxes + hash cache + region OCR.

    engine: rapidocr (if installed, bohot fast on CPU) -> tesseract -> off
    cache : image hash -> {text, words[(w, x, y, w, h, conf)]}
    boxes : click_text ab bina accessibility ke bhi kaam karta hai
    """

    def __init__(self) -> None:
        self._cache: dict[str, dict] = {}
        self._rapid: Any = None
        self._engine: str | None = None

    def _pick(self) -> str:
        if self._engine:
            return self._engine
        want = str(CFG.get("ocr_engine", "auto")).lower()
        if want == "off":
            self._engine = "off"
        elif want == "windows":
            self._engine = "windows" if self._win_ok() else "off"
        elif want == "rapidocr":
            self._engine = "rapidocr" if self._load_rapid() else "off"
        elif want == "tesseract":
            self._engine = "tesseract" if _probe("pytesseract") else "off"
        else:  # auto: fastest local engine first
            if self._win_ok():
                self._engine = "windows"
            elif self._load_rapid():
                self._engine = "rapidocr"
            elif _probe("pytesseract"):
                self._engine = "tesseract"
            else:
                self._engine = "off"
        return str(self._engine)

    def _win_ok(self) -> bool:
        return sys.platform == "win32" and _probe("winsdk")

    def _win_words(self, img) -> list[dict]:
        """Windows built-in OCR (fast, local, no extra binary)."""
        import asyncio

        from winsdk.windows.graphics.imaging import BitmapDecoder
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        payload = buf.getvalue()

        def run():
            async def go():
                stream = InMemoryRandomAccessStream()
                writer = DataWriter(stream)
                writer.write_bytes(payload)
                await writer.store_async()
                await writer.flush_async()
                decoder = await BitmapDecoder.create_async(stream)
                bitmap = await decoder.get_software_bitmap_async()
                engine = OcrEngine.try_create_from_user_profile_languages()
                if engine is None:
                    return []
                result = await engine.recognize_async(bitmap)
                out = []
                for line in result.lines:
                    for wd in line.words:
                        r = wd.bounding_rect
                        out.append({"w": wd.text, "x": r.x, "y": r.y,
                                    "w_px": r.width, "h_px": r.height, "conf": 95.0})
                return out

            # Run in a worker thread: safe when a caller has a running asyncio loop,
            # and avoids WinRT/comtypes COM-apartment deadlocks on Windows.
            box: list = []
            err: list = []

            def _worker() -> None:
                try:
                    box.append(asyncio.run(go()))
                except Exception as exc:
                    err.append(exc)

            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            t.join(timeout=30)
            if err:
                raise err[0]
            return box[0] if box else []

        return list(run())

    def _load_rapid(self):
        if self._rapid is not None:
            return True
        if not _probe("numpy"):
            return False
        try:
            try:
                from rapidocr_onnxruntime import RapidOCR  # classic package name
            except ImportError:
                from rapidocr import RapidOCR  # newer
            self._rapid = RapidOCR()
            return True
        except Exception:
            return False

    # -- core ---------------------------------------------------------------
    def _tess_words(self, img) -> list[dict]:
        import pytesseract
        gray = img.convert("L")
        if gray.width < 1300:
            gray = gray.resize((gray.width * 2, gray.height * 2))
            scale = 2.0
        else:
            scale = 1.0
        data = pytesseract.image_to_data(gray, lang=CFG.get("ocr_lang", "eng"), output_type=pytesseract.Output.DICT)
        words = []
        n = len(data.get("text", []))
        for i in range(n):
            w = (data["text"][i] or "").strip()
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            if not w or conf < 30:
                continue
            x = data["left"][i] / scale
            y = data["top"][i] / scale
            ww = data["width"][i] / scale
            hh = data["height"][i] / scale
            words.append({"w": w, "x": x, "y": y, "w_px": ww, "h_px": hh, "conf": conf})
        return words

    def _rapid_words(self, img) -> list[dict]:
        import numpy as np
        arr = np.array(img.convert("RGB"))[:, :, ::-1]  # RGB->BGR
        try:
            out = self._rapid(arr)
        except Exception:
            out = None
        # rapidocr versions differ: some return (result, elapse), some just result
        result = out[0] if isinstance(out, tuple) else out
        words = []
        if result:
            for box, text, score in result:
                try:
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    words.append({
                        "w": str(text), "x": min(xs), "y": min(ys),
                        "w_px": max(xs) - min(xs), "h_px": max(ys) - min(ys),
                        "conf": float(score) if score is not None else 90.0,
                    })
                except Exception:
                    continue
        return words

    def analyze(self, img) -> dict:
        """{text, words} — cached by image hash."""
        h = _hash_bytes(img.tobytes())
        hit = self._cache.get(h)
        if hit is not None:
            return hit
        engine = self._pick()
        words = []
        try:
            if engine == "windows":
                words = self._win_words(img)
            elif engine == "rapidocr":
                try:
                    words = self._rapid_words(img)
                except Exception:
                    # fallback to tesseract if rapidocr breaks
                    if _probe("pytesseract"):
                        engine = "tesseract"
                        words = self._tess_words(img)
                    else:
                        raise
            elif engine == "tesseract":
                words = self._tess_words(img)
            else:
                words = []
        except Exception as e:
            return {"text": f"OCR error: {e}", "words": [], "engine": engine}
        text = " ".join(x["w"] for x in words)
        entry = {"text": text, "words": words, "engine": engine}
        # cache last few frames only
        if len(self._cache) > 6:
            for k in list(self._cache.keys())[:-3]:
                self._cache.pop(k, None)
        self._cache[h] = entry
        return entry

    def text(self, img) -> str:
        if self._pick() == "off":
            return "OCR not available (install winsdk / pytesseract / rapidocr)"
        return str(self.analyze(img)["text"])

    def region_text(self, img, box: tuple[int, int, int, int]) -> str:
        """OCR sirf region (x,y,w,h) — 5-10x faster than full screen."""
        x, y, w, h = box
        crop = img.crop((max(0, x), max(0, y), min(img.width, x + w), min(img.height, y + h)))
        if self._pick() == "off":
            return "OCR not available"
        return str(self.analyze(crop)["text"])


_OCR = OCREngine()


def ocr_text(img):
    """v1-compatible ocr_text."""
    return _OCR.text(img)


# ---------------------------------------------------------------- fuzzy find
def _ratio(a: str, b: str) -> float:
    """Similarity 0..100 (rapidfuzz if installed, else difflib)."""
    a, b = a.lower(), b.lower()
    if not a or not b:
        return 0.0
    try:
        from rapidfuzz import fuzz
        return float(fuzz.ratio(a, b))
    except ImportError:
        pass
    try:
        from difflib import SequenceMatcher
        return SequenceMatcher(None, a, b).ratio() * 100.0
    except Exception:
        return 100.0 if a == b else 0.0


def fuzzy_rank(query: str, candidates: list[str], limit: int = 5) -> list[tuple[float, str]]:
    """Best matches first. Substring bonus ke saath scoring."""
    q = query.lower()
    scored = []
    for c in candidates:
        cl = (c or "").strip()
        if not cl:
            continue
        score = _ratio(q, cl)
        if q and q in cl.lower():
            score = max(score, 90.0 + min(9.0, len(q) * 1.5))
        scored.append((score, cl))
    scored.sort(key=lambda t: -t[0])
    return scored[:limit]


# ---------------------------------------------------------------- a11y (cached)
AX_TTL = [0.0]
_AX_CACHE: list = []


def ax_tree():
    """Accessibility tree — TTL cache (v1 me har call pe poori walk)."""
    now = time.time()
    if AX_TTL[0] > 0 and (now - AX_TTL[0]) * 1000.0 <= CFG.get("ax_ttl_ms", 500):
        return _AX_CACHE
    nodes = _ax_walk()
    with _lock:
        AX_TTL[0] = now
        _AX_CACHE[:] = nodes
    return nodes


def _ax_walk() -> list:
    """v1 walk logic (Windows UIA / win32 / macOS AX / Linux AT-SPI)."""
    from dataclasses import dataclass as _dc

    @_dc
    class AXNode:
        id: str
        role: str
        name: str
        value: str
        bounds: tuple[int, int, int, int]
        enabled: bool = True
        focused: bool = False
        selected: bool = False

    nodes: list[AXNode] = []
    has_ax = False
    if sys.platform == "win32":
        try:
            import uiautomation as auto
            has_ax = True
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            desktop = auto.GetRootControl()

            def walk(el, depth=0):
                if depth > 12:
                    return
                try:
                    name = el.Name or ""
                    role = el.ControlTypeName or ""
                    rect = el.BoundingRectangle
                    x, y = int(rect.left), int(rect.top)
                    w, h = int(rect.width()), int(rect.height())
                    eid = f"{role}:{name}:{x}:{y}:{w}:{h}"[:120]
                    if w > 0 and h > 0:
                        val = ""
                        with contextlib.suppress(Exception):
                            val = el.GetValuePattern().Value or ""
                        nodes.append(AXNode(eid, role, name, val, (x, y, w, h), bool(el.IsEnabled), bool(el.HasKeyboardFocus), False))
                except Exception:
                    pass
                try:
                    for child in el.GetChildren():
                        walk(child, depth + 1)
                except Exception:
                    pass

            walk(desktop)
        except Exception as e:
            log.warning(f"Windows UIA failed: {e}")
            try:
                import pygetwindow as gw

                for w in gw.getAllWindows():
                    title = w.title
                    if title:
                        x, y, ww, hh = w.left, w.top, w.width, w.height
                        eid = f"window:{title}:{x}:{y}:{ww}:{hh}"[:120]
                        nodes.append(AXNode(eid, "window", title, "", (x, y, ww, hh), True, False, False))
            except Exception:
                pass
    elif sys.platform == "darwin":
        try:
            import atomacos
            has_ax = True
            app = atomacos.getFrontmostApplication()

            def walk(el, depth=0):
                if depth > 12:
                    return
                try:
                    role = el.AXRole or ""
                    name = el.AXTitle or el.AXDescription or ""
                    if not name and el.AXValue is not None:
                        name = str(el.AXValue)
                    pos = el.AXPosition or (0, 0)
                    size = el.AXSize or (0, 0)
                    x, y = int(pos[0]), int(pos[1])
                    w, h = int(size[0]), int(size[1])
                    val = str(el.AXValue) if el.AXValue is not None else ""
                    eid = f"{role}:{name}:{x}:{y}:{w}:{h}"[:120]
                    if w > 0 and h > 0:
                        nodes.append(AXNode(eid, role, name, val, (x, y, w, h), True, False, False))
                except Exception:
                    pass
                try:
                    for child in (el.AXChildren or []):
                        walk(child, depth + 1)
                except Exception:
                    pass

            walk(app)
        except Exception as e:
            log.warning(f"macOS AX failed: {e}")
    else:
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
            has_ax = True
            desktop = Atspi.get_desktop(0)

            def walk(el, depth=0):
                if depth > 12:
                    return
                try:
                    name = el.get_name() or ""
                    role = el.get_role_name() or ""
                    states = el.get_state_set()
                    enabled = bool(states.contains(Atspi.StateType.ENABLED)) if states else True
                    focused = bool(states.contains(Atspi.StateType.FOCUSED)) if states else False
                    selected = bool(states.contains(Atspi.StateType.SELECTED)) if states else False
                    ext = el.get_extents(Atspi.CoordType.SCREEN_COORDS)
                    x, y, w, h = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
                    eid = f"{role}:{name}:{x}:{y}:{w}:{h}"[:120]
                    if w > 0 and h > 0:
                        nodes.append(AXNode(eid, role, name, "", (x, y, w, h), enabled, focused, selected))
                except Exception:
                    pass
                try:
                    for i in range(el.get_child_count()):
                        walk(el.get_child_at_index(i), depth + 1)
                except Exception:
                    pass

            for i in range(desktop.get_child_count()):
                walk(desktop.get_child_at_index(i))
        except Exception as e:
            log.warning(f"AT-SPI error: {e}")

    interactive = {"button", "link", "menuitem", "checkbox", "radiobutton", "slider", "textbox", "combobox", "listitem", "tab", "pushbutton", "menu", "text", "edit", "document", "dialog", "alert", "label", "hyperlink", "dataitem", "treeitem"}

    def _norm_role(r):
        r = (r or "").lower()
        if r.endswith("control"):
            r = r[:-7]
        return r

    if not has_ax:
        return [AXNode("no-ax", "error", "Accessibility not available", "", (0, 0, 0, 0), False, False, False)]
    filtered = [n for n in nodes if _norm_role(n.role) in interactive and n.bounds[2] > 0 and n.bounds[3] > 0]
    seen = set()
    out = []
    for n in filtered:
        if n.id in seen:
            continue
        seen.add(n.id)
        out.append(n)
    return out


AXNode = None  # ax_tree dataclass andar hai; type-only use


_EIDS: dict[str, str] = {}
_EID_N = [0]


def _eid_for(node_id: str) -> str:
    """Stable short id (e1, e2, ...) for an AX node, so agents can target it."""
    eid = _EIDS.get(node_id)
    if eid is None:
        _EID_N[0] += 1
        eid = f"e{_EID_N[0]}"
        _EIDS[node_id] = eid
        if len(_EIDS) > 500:
            for k in list(_EIDS)[:100]:
                _EIDS.pop(k, None)
    return eid


def _real_to_scaled(cx: float, cy: float) -> tuple[int, int]:
    """Real screen pixel -> scaled screenshot pixel of the captured monitor."""
    lb, tb, mw, mh = _E._mon_bounds
    ox, oy = _E._out
    if not (ox and oy and mw and mh):
        return round(cx), round(cy)
    return round((cx - lb) * ox / mw), round((cy - tb) * oy / mh)


def _ax_center_scaled(node) -> tuple[int, int]:
    """AX center (real screen px) in SCALED screenshot coords (click space)."""
    x, y, w, h = node.bounds
    return _real_to_scaled(x + w // 2, y + h // 2)


def ax_to_text(nodes, max_lines=300):
    lines = []
    for n in nodes[:max_lines]:
        x, y, w, h = n.bounds
        flags = []
        if not n.enabled:
            flags.append("DISABLED")
        if n.focused:
            flags.append("FOCUSED")
        if n.selected:
            flags.append("SELECTED")
        flag_str = f" [{', '.join(flags)}]" if flags else ""
        val = f" = '{n.value}'" if n.value else ""
        lines.append(f"{_eid_for(n.id)} {n.id} | {n.role} | '{n.name}'{val} @({x},{y},{w},{h}){flag_str}")
    if len(nodes) > max_lines:
        lines.append(f"... and {len(nodes) - max_lines} more")
    return "\n".join(lines)


def find_element(nodes, query):
    """Best-match element by name/value. Enabled + visible only. No id matching."""
    q = (query or "").lower().strip()
    if not q:
        return None
    candidates = [n for n in nodes if getattr(n, "enabled", True)]
    # exact name match
    for n in candidates:
        if (n.name or "").lower() == q:
            return n
    # name contains full query
    for n in candidates:
        if q in (n.name or "").lower():
            return n
    # value contains full query
    for n in candidates:
        if q in (n.value or "").lower():
            return n
    # word containment (all query words present in name)
    words = [w for w in q.split() if len(w) > 2]
    if words:
        for n in candidates:
            nl = (n.name or "").lower()
            if all(w in nl for w in words):
                return n
    # fuzzy best match by name (threshold higher to avoid wrong picks)
    best, best_score = None, 0.0
    for n in candidates:
        score = _ratio(q, (n.name or "").lower())
        if score > best_score:
            best, best_score = n, score
    if best is not None and best_score >= 70.0:
        return best
    return None


# ---------------------------------------------------------------- guard
def guard():
    check_rate_limit()
    if STOP_FILE.exists():
        raise RuntimeError("Emergency stop file exists (~/.agentseeai_stop). Ask the human.")
    pag = _pyautogui()
    cur = pag.position()
    if CFG["mouse_abort_corner"]:
        W, H = pag.size()
        corners = [(cur.x < 10 and cur.y < 10), (cur.x > W - 10 and cur.y < 10),
                   (cur.x < 10 and cur.y > H - 10), (cur.x > W - 10 and cur.y > H - 10)]
        if any(corners):
            raise RuntimeError("Mouse in screen corner: ABORT")
    if _mouse[0] and abs(cur.x - _mouse[0][0]) + abs(cur.y - _mouse[0][1]) > CFG["mouse_pause_threshold"]:
        quiet_since, last = time.time(), cur
        while time.time() - quiet_since < CFG["mouse_pause_wait"]:
            time.sleep(0.2)
            now = pag.position()
            if now != last:
                last, quiet_since = now, time.time()
        _mouse[0] = (last.x, last.y)
        raise RuntimeError("The human used the mouse, so I paused. Take a new screenshot and re-plan.")


def guard_look():
    """Light guard for read-only operations: stop file + corner abort only.
    Does NOT rate-limit or pause on mouse movement (those block looking)."""
    if STOP_FILE.exists():
        raise RuntimeError("Emergency stop file exists (~/.agentseeai_stop). Ask the human.")
    pag = _pyautogui()
    cur = pag.position()
    if CFG["mouse_abort_corner"]:
        W, H = pag.size()
        corners = [(cur.x < 10 and cur.y < 10), (cur.x > W - 10 and cur.y < 10),
                   (cur.x < 10 and cur.y > H - 10), (cur.x > W - 10 and cur.y > H - 10)]
        if any(corners):
            raise RuntimeError("Mouse in screen corner: ABORT")


def _foreground_app_name() -> str:
    """Best-effort name of the foreground application (lowercase)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
            # Without restype/argtypes, 64-bit HWND/HANDLE values get truncated to c_int.
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
            ]
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ""
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            # PROCESS_QUERY_LIMITED_INFORMATION: works for normal apps without pywin32/psutil
            handle = kernel32.OpenProcess(0x1000, False, pid.value)
            if not handle:
                return ""
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(buf))
                if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    return os.path.basename(buf.value).lower()
            finally:
                kernel32.CloseHandle(handle)
            return ""
        if sys.platform == "darwin":
            from AppKit import NSWorkspace
            return NSWorkspace.sharedWorkspace().frontmostApplication().localizedName().lower()
        out = subprocess.check_output(["xdotool", "getwindowfocus", "getwindowname"], text=True, stderr=subprocess.DEVNULL)
        return out.strip().lower()
    except Exception:
        return ""


def check_app_allowed():
    if not CFG["allowlist"] and not CFG["denylist"]:
        return True
    name = _foreground_app_name()
    if not name:
        # Denylist-only can proceed; an allowlist must fail closed when unknown.
        return not CFG["allowlist"]
    for deny in CFG["denylist"]:
        if deny.lower() in name:
            return False
    if CFG["allowlist"]:
        return any(allow.lower() in name for allow in CFG["allowlist"])
    return True


def to_screen(x, y):
    with _lock:
        if not _E._out[0]:
            _E.frame()
        lb, tb, mw, mh = _E._mon_bounds
        ox, oy = _E._out[0], _E._out[1]
    return round(x * mw / ox) + lb, round(y * mh / oy) + tb


def act(fn, settle=None, no_look: bool = False):
    """v2 act: cache-invalidate on write + optional no_look (fast chains)."""
    guard()
    if not check_app_allowed():
        raise RuntimeError("Current app is denylisted or not in allowlist.")
    held = _leases_read().get("input")
    if held and held.get("owner") != _owner() and float(held.get("expires", 0)) > time.time():
        raise RuntimeError(f"input lease held by '{held['owner']}' ({round(float(held['expires']) - time.time())}s left). Wait or `agentseeai lease-release`.")
    # require_confirm gating: apps in this list need human approval (fail closed)
    name = _foreground_app_name()
    rc = [r.lower() for r in (CFG.get("require_confirm") or [])]
    if name and any(r in name for r in rc):
        _, amsg = ask_approval(f"Confirm action on '{name}'?", timeout=15.0)
        if ": approved" not in str(amsg).lower():
            raise RuntimeError(f"Action not confirmed by human ({amsg}).")
    _E.invalidate()  # action screen badal deta hai — purani image jhoot bolegi
    t_action = time.time()
    fn()
    pag = _pyautogui()
    p = pag.position()
    _mouse[0] = (p.x, p.y)
    s = settle if settle is not None else CFG.get("settle_ms", 120)
    if s:
        time.sleep(s / 1000.0)
    took_ms = round((time.time() - t_action) * 1000.0, 1)
    if no_look:
        return None, f"done (fast, no screenshot) [{took_ms} ms]"
    img = _E.wait_frame(after=t_action) if _E._ring_on else _E.frame(fresh=True)
    regions = _E.changed_regions(img)
    pct = _E.change(img)
    where = f" regions {regions[:4]}" if regions else ""
    warn = " NO visible effect - check if it worked." if pct < float(CFG.get("no_effect_threshold", 0.05)) else ""
    return img, f"done. screen changed {pct}%. image {img.width}x{img.height}{where}. {took_ms} ms.{warn}"


# ---------------------------------------------------------------- SendInput (win32 fast path)
_VK = {
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "option": 0x12,
    "shift": 0x10, "win": 0x5B, "super": 0x5B, "cmd": 0x5B, "command": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
    "f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
    "f11": 0x7A, "f12": 0x7B,
}
_SI_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_SI_CACHE: dict = {}


def si_available() -> bool:
    want = str(CFG.get("input_backend", "auto")).lower()
    if want == "pyautogui" or sys.platform != "win32":
        return False
    return want == "sendinput" or _probe("ctypes")


def _si_structs():
    """Win32 INPUT structs (cached). SendInput is faster and DPI-correct."""
    if _SI_CACHE:
        return _SI_CACHE
    import ctypes
    from ctypes import wintypes
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _SI_CACHE.update(INPUT=INPUT, MOUSEINPUT=MOUSEINPUT, KEYBDINPUT=KEYBDINPUT,
                     user32=ctypes.windll.user32, ctypes=ctypes)
    return _SI_CACHE


def _si_send(*items):
    s = _si_structs()
    INPUT = s["INPUT"]
    arr = (INPUT * len(items))(*items)
    return s["user32"].SendInput(len(items), arr, s["ctypes"].sizeof(INPUT))


def _si_input(kind, **kw):
    s = _si_structs()
    return s["INPUT"](type=kind, **kw)


def _si_move(x: int, y: int) -> None:
    # Absolute coords normalized to 0..65535 of the virtual desktop
    u32 = _si_structs()["user32"]
    W = u32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
    H = u32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
    X = u32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    Y = u32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    dx = round((x - X) * 65535 / max(1, W - 1))
    dy = round((y - Y) * 65535 / max(1, H - 1))
    _si_send(_si_input(0, mi=_si_structs()["MOUSEINPUT"](dx=dx, dy=dy, dwFlags=0x0001 | 0x4000)))


def _si_click(x: int, y: int, button: str = "left", clicks: int = 1) -> None:
    _si_move(x, y)
    down, up = _SI_BUTTONS.get(button, _SI_BUTTONS["left"])
    MOUSEINPUT = _si_structs()["MOUSEINPUT"]
    for _ in range(max(1, int(clicks))):
        _si_send(_si_input(0, mi=MOUSEINPUT(dwFlags=down)))
        _si_send(_si_input(0, mi=MOUSEINPUT(dwFlags=up)))


def _si_key(keys: str) -> None:
    """Send a key combo (e.g. ctrl+s) via SendInput with hardware scancodes."""
    s = _si_structs()
    KEYBDINPUT = s["KEYBDINPUT"]
    u32 = s["user32"]
    parts = [p.strip().lower() for p in str(keys).lower().replace(" ", "").split("+") if p]
    codes: list[tuple[int, int]] = []
    for p in parts:
        vk = _VK.get(p)
        if vk is None and len(p) == 1:
            res = u32.VkKeyScanW(ord(p))
            if res != -1:
                vk = res & 0xFF
                if res & 0x0100:
                    codes.append((0x10, u32.MapVirtualKeyW(0x10, 0)))
        if vk is not None:
            codes.append((vk, u32.MapVirtualKeyW(vk, 0)))
    if not codes:
        return
    press = [_si_input(1, ki=KEYBDINPUT(wVk=vk, wScan=sc, dwFlags=0x0008)) for vk, sc in codes]
    release = [_si_input(1, ki=KEYBDINPUT(wVk=vk, wScan=sc, dwFlags=0x0008 | 0x0002))
               for vk, sc in reversed(codes)]
    _si_send(*(press + release))


# ---------------------------------------------------------------- hands (v1 API + speed)
def screenshot():
    guard_look()
    img = _E.frame(fresh=True)
    pct = _E.change(img)
    return img, f"image {img.width}x{img.height}. changed {pct}% since last look"


def click(x: int, y: int, button: str = "left", clicks: int = 1, no_look: bool = False):
    rx, ry = to_screen(x, y)
    return act(
        (lambda: _si_click(rx, ry, button, clicks)) if si_available()
        else (lambda: _pyautogui().click(rx, ry, clicks=clicks, button=button)),
        no_look=no_look,
    )


def move(x: int, y: int, duration_ms: int | None = None):
    rx, ry = to_screen(x, y)
    d = (CFG.get("move_duration_ms", 0) if duration_ms is None else duration_ms) / 1000.0
    return act(
        (lambda: _si_move(rx, ry)) if si_available()
        else (lambda: _pyautogui().moveTo(rx, ry, duration=d)),
    )


def drag(x1: int, y1: int, x2: int, y2: int):
    def go():
        pag = _pyautogui()
        pag.moveTo(*to_screen(x1, y1))
        pag.dragTo(*to_screen(x2, y2), duration=0.4, button="left")
    return act(go)


def scroll(amount: int, x: int | None = None, y: int | None = None, no_look: bool = False):
    def go():
        pag = _pyautogui()
        if x is not None and y is not None:
            pag.moveTo(*to_screen(x, y))
        pag.scroll(amount)
    return act(go, no_look=no_look)


def hscroll(amount: int, x: int | None = None, y: int | None = None):
    def go():
        pag = _pyautogui()
        if x is not None and y is not None:
            pag.moveTo(*to_screen(x, y))
        pag.hscroll(amount)
    return act(go)


def type_text(text: str, no_look: bool = False):
    """v2: lambi/unicode text = clipboard paste (instant), chhoti = write(0ms)."""
    def go():
        pag = _pyautogui()
        if (len(text) >= CFG.get("clipboard_min_chars", 60)) or not text.isascii():
            import pyperclip
            try:
                old = pyperclip.paste()
            except Exception:
                old = None
            pyperclip.copy(text)
            time.sleep(0.05)  # let clipboard settle before paste
            pag.hotkey("command" if sys.platform == "darwin" else "ctrl", "v")
            time.sleep(0.05)
            # restore clipboard (best effort)
            try:
                if old is not None:
                    pyperclip.copy(old)
            except Exception:
                pass
        else:
            pag.write(text, interval=0)
    return act(go, no_look=no_look)


_KEY_ALIASES = {"cmd": "command", "ctrl": "ctrl", "control": "ctrl", "win": "win", "super": "win", "alt": "alt", "option": "alt", "shift": "shift", "enter": "enter", "return": "enter", "esc": "esc", "escape": "esc", "tab": "tab", "space": "space", "backspace": "backspace", "delete": "delete", "del": "delete", "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown"}


def key(keys: str, no_look: bool = False):
    mapped = [_KEY_ALIASES.get(p, p) for p in keys.lower().replace(" ", "").split("+")]
    return act(
        (lambda: _si_key(keys)) if si_available()
        else (lambda: _pyautogui().hotkey(*mapped)),
        no_look=no_look,
    )


def hold_key(keys: str, duration: float = 1.0):
    parts = keys.lower().replace(" ", "").split("+")
    mapped = [_KEY_ALIASES.get(p, p) for p in parts]

    def go():
        pag = _pyautogui()
        for k in mapped:
            pag.keyDown(k)
        time.sleep(float(duration))
        for k in reversed(mapped):
            pag.keyUp(k)
    return act(go)


def mouse_down(button: str = "left", x: int | None = None, y: int | None = None):
    def go():
        pag = _pyautogui()
        if x is not None and y is not None:
            pag.moveTo(*to_screen(x, y))
        pag.mouseDown(button=button)
    return act(go)


def mouse_up(button: str = "left", x: int | None = None, y: int | None = None):
    def go():
        pag = _pyautogui()
        if x is not None and y is not None:
            pag.moveTo(*to_screen(x, y))
        pag.mouseUp(button=button)
    return act(go)


def cursor_position():
    guard_look()
    pag = _pyautogui()
    p = pag.position()
    if _E._out[0]:
        sx, sy = _real_to_scaled(p.x, p.y)
    else:
        sx, sy = p.x, p.y
    img = _E.frame()
    return img, f"cursor @({sx},{sy}) scaled, real ({p.x},{p.y})"


def wait_change(timeout: float = 5.0):
    """v2: early-exit poll (fixed interval nahi) + har poll pe cached compare."""
    guard_look()
    base = _prev[0]
    end = time.time() + float(timeout)
    last_pct = 0.0
    while time.time() < end:
        img = _E.frame(fresh=True)
        t = _E.thumb(img)
        d = 0 if base is None else sum(abs(a - b) for a, b in zip(t, base, strict=False)) / (len(t) * 255) * 100
        if d > CFG["change_threshold"]:
            time.sleep(min(0.3, CFG.get("settle_ms", 120) / 1000.0))
            break
        last_pct = d
        time.sleep(0.15)
    img = _E.frame(fresh=True)
    pct = _E.change(img)
    return img, f"screen changed {pct}% (last poll delta {round(last_pct,1)}%). image {img.width}x{img.height}"


def wait_for_text(text: str, timeout: float = 10.0, interval: float = 0.5, region: str = ""):
    """v2: OCR + AX dono check + optional region 'x,y,w,h' (10x faster)."""
    guard_look()
    q = text.lower()
    box = _parse_region(region) if region else None
    end = time.time() + float(timeout)
    last = ""
    while time.time() < end:
        img = _E.frame(fresh=True)
        t = _OCR.region_text(img, box) if box else _OCR.text(img)
        if q in t.lower():
            pct = _E.change(img)
            return img, f"FOUND '{text}' on screen. changed {pct}%"
        nodes = ax_tree()
        for n in nodes:
            if q in (n.name or "").lower() or q in (n.value or "").lower():
                pct = _E.change(img)
                return img, f"FOUND '{text}' in UI. changed {pct}%"
        last = t
        time.sleep(float(interval))
    img = _E.frame(fresh=True)
    pct = _E.change(img)
    return img, f"NOT FOUND '{text}' within {timeout}s. last ocr: {last[:200]}"


def zoom(x: int, y: int, w: int = 200, h: int = 200):
    guard()
    _E.frame()
    lb, tb, mw, mh = _E._mon_bounds
    ox, oy = _E._out[0], _E._out[1]
    cx = round(x * mw / ox) + lb
    cy = round(y * mh / oy) + tb
    cw = round(w * mw / ox)
    ch = round(h * mh / oy)
    left = max(lb, cx - cw // 2)
    top = max(tb, cy - ch // 2)
    right = min(lb + mw, left + cw)
    bottom = min(tb + mh, top + ch)
    try:
        region = {"left": left, "top": top, "width": right - left, "height": bottom - top}
        zimg = _E.grab(region=region)
    except Exception:
        full = _pyautogui().screenshot()
        zimg = full.crop((left, top, right, bottom))
    zimg = zimg.resize((zimg.width * 2, zimg.height * 2))
    return zimg, f"zoomed {zimg.width}x{zimg.height} around ({x},{y})"


def burst(seconds: float = 1.0, max_frames: int = 120):
    """Full-speed capture into RAM only: last frame + real fps, zero disk."""
    guard()
    end = time.time() + float(seconds)
    t0 = time.time()
    n = 0
    img = _E.frame(fresh=True)
    while time.time() < end and n < max_frames:
        img = _E.frame(fresh=True)
        n += 1
    dt = max(1e-6, time.time() - t0)
    return img, f"burst {n} frames in {dt:.2f}s = {n / dt:.1f} fps (RAM only, kuch disk par nahi)"


def record(seconds: float = 3.0, fps: float = 2.0):
    guard()
    PIL = _pil()
    frames = []
    end = time.time() + float(seconds)
    while time.time() < end:
        frames.append(_E.frame(fresh=True).copy())
        time.sleep(1.0 / float(fps))
    if not frames:
        return _E.frame(fresh=True), "no frames"
    cols = 4
    rows = (len(frames) + cols - 1) // cols
    tw, th = frames[0].width // 2, frames[0].height // 2
    sheet = PIL.new("RGB", (cols * tw, rows * th), (0, 0, 0))
    for i, f in enumerate(frames):
        r, c = divmod(i, cols)
        sheet.paste(f.resize((tw, th)), (c * tw, r * th))
    return sheet, f"recorded {len(frames)} frames over {seconds}s -> contact sheet {sheet.width}x{sheet.height}"


def _parse_region(region: str) -> tuple[int, int, int, int] | None:
    """'x,y,w,h' string -> tuple (invalid -> None)."""
    try:
        parts = [int(p.strip()) for p in str(region).split(",")]
        if len(parts) == 4 and all(p >= 0 for p in parts):
            return (parts[0], parts[1], parts[2], parts[3])
    except Exception:
        pass
    return None


def read_screen(x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None):
    """v2: region OCR optional (sirf us hisse ki padhai — 5-10x faster)."""
    guard_look()
    img = _E.frame()
    if x is not None and y is not None and w and h:
        text = _OCR.region_text(img, (x, y, w, h))
        return img, f"OCR region({x},{y},{w},{h}) ({len(text)} chars):\n{text[:4000]}"
    try:
        raw = _E.raw()
        text = _OCR.text(raw)
    except Exception:
        text = _OCR.text(img)
    return img, f"OCR ({len(text)} chars):\n{text[:4000]}"


# ---------------------------------------------------------------- smart find (v2)
def _scaled_word_center(word, img):
    """OCR word center in SCALED screenshot coords (click() isi ko use karta hai)."""
    cx = word["x"] + word["w_px"] / 2.0
    cy = word["y"] + word["h_px"] / 2.0
    return round(cx), round(cy)


def find_text(query: str, top: int = 3):
    """v2: AX + OCR + fuzzy, top matches with coords (clickable)."""
    guard_look()
    img = _E.frame()
    matches: list[str] = []

    nodes = ax_tree()
    el = find_element(nodes, query)
    if el:
        sx, sy = _ax_center_scaled(el)
        matches.append(f"AX: {_eid_for(el.id)} {el.id} @({sx},{sy}) role={el.role} name='{el.name}'")

    analysis = _OCR.analyze(img)
    words = [wd for wd in analysis["words"] if wd["w"]]
    ranked = fuzzy_rank(query, [wd["w"] for wd in words], limit=max(1, top))
    for score, wtext in ranked:
        if score < 50:
            continue
        for wd in words:
            if wd["w"] == wtext:
                sx, sy = _scaled_word_center(wd, img)
                matches.append(f"OCR: '{wd['w']}' @({sx},{sy}) conf={round(wd['conf'])} match={round(score)}%")
                break

    if not matches and query.lower() in analysis.get("text", "").lower():
        matches.append(f"OCR text: '{query}' (coords nahi mile — zoom use karo)")
    if not matches:
        return img, f"NOT FOUND: '{query}' in {len(nodes)} elements, {len(words)} OCR words"
    return img, "FOUND:\n" + "\n".join(matches[:top])


def click_text(query: str, button: str = "left", clicks: int = 1):
    """v2: AX -> OCR word fallback (a11y na ho to bhi click ho jata hai)."""
    guard()
    nodes = ax_tree()
    el = find_element(nodes, query)
    if el:
        sx, sy = _ax_center_scaled(el)
        return click(sx, sy, button=button, clicks=clicks)

    img = _E.frame()
    analysis = _OCR.analyze(img)
    words = [wd for wd in analysis["words"] if wd["w"]]
    ranked = fuzzy_rank(query, [wd["w"] for wd in words], limit=1)
    if ranked and ranked[0][0] >= 60:
        target = ranked[0][1]
        for wd in words:
            if wd["w"] == target:
                sx, sy = _scaled_word_center(wd, img)
                res = click(sx, sy, button=button, clicks=clicks)
                return res[0], f"clicked OCR word '{target}' @({sx},{sy}) {round(ranked[0][0])}% match. {res[1]}"
    return img, f"NOT FOUND: '{query}' (AX + OCR dono me nahi)"


def click_element(eid: str, button: str = "left", clicks: int = 1):
    """Click an AX element by its short id from `tree`/`find` (e.g. e12)."""
    guard()
    for n in ax_tree():
        if _eid_for(n.id) == eid:
            sx, sy = _ax_center_scaled(n)
            return click(sx, sy, button=button, clicks=clicks)
    return _E.frame(), f"NOT FOUND element '{eid}' (run tree again for fresh ids)"


def uia_action(query: str, action: str = "invoke", value: str = ""):
    """Act on a UI element by name WITHOUT stealing focus (Windows UIA).

    action: invoke | set_value | toggle | select | expand | collapse | focus
    """
    guard()
    if sys.platform != "win32":
        return _E.frame(), "uia background actions are Windows-only"
    if not _probe("uiautomation"):
        return _E.frame(), "uiautomation not installed (pip install uiautomation)"
    import uiautomation as auto
    q = (query or "").lower().strip()
    if not q:
        return _E.frame(), "empty query (give an element name)"
    found: list[Any] = []

    def walk(el, depth=0):
        if found or depth > 12:
            return
        try:
            if q and q in (el.Name or "").lower():
                found.append(el)
                return
        except Exception:
            pass
        try:
            for child in el.GetChildren():
                walk(child, depth + 1)
        except Exception:
            pass

    walk(auto.GetRootControl())
    if not found:
        return _E.frame(), f"NOT FOUND: '{query}'"
    el = found[0]
    try:
        if action == "invoke":
            el.GetInvokePattern().Invoke()
        elif action in ("set_value", "set_text"):
            el.GetValuePattern().SetValue(value)
        elif action == "toggle":
            el.GetTogglePattern().Toggle()
        elif action == "select":
            el.GetSelectionItemPattern().Select()
        elif action == "expand":
            el.GetExpandCollapsePattern().Expand()
        elif action == "collapse":
            el.GetExpandCollapsePattern().Collapse()
        elif action == "focus":
            el.SetFocus()
        else:
            return _E.frame(), f"unknown action '{action}'"
    except Exception as e:
        return _E.frame(), f"uia {action} failed: {e}"
    return _E.frame(), f"uia {action} ok on '{el.Name}' (no focus steal)"


def find_image(template_path: str, threshold: float = 0.8):
    """v2 NEW: image template find (cv2) — buttons/icons jo text nahi rakhte."""
    guard()
    if not _probe("cv2"):
        return _E.frame(), "opencv not installed (pip install opencv-python)"
    import cv2
    import numpy as np
    img = _E.frame(fresh=True)
    try:
        screen_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        template = cv2.imread(template_path, cv2.IMREAD_COLOR)
        if template is None:
            return img, f"template not readable: {template_path}"
        result = cv2.matchTemplate(screen_cv, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        h, w = template.shape[:2]
        cx, cy = max_loc[0] + w // 2, max_loc[1] + h // 2
        if max_val >= threshold:
            return img, f"FOUND image @({cx},{cy}) score={round(max_val, 2)} (click {cx} {cy})"
        return img, f"NOT FOUND (best score {round(max_val, 2)} < {threshold})"
    except Exception as e:
        return img, f"find_image error: {e}"


def pixel(x: int, y: int):
    """v2 NEW: ek pixel ka color."""
    guard()
    rx, ry = to_screen(x, y)
    img = _E.grab(region={"left": rx, "top": ry, "width": 1, "height": 1})
    rgb = img.getpixel((0, 0))
    return None, f"pixel({x},{y}) = rgb{tuple(rgb)}"


def find_color(r: int, g: int, b: int, tol: int = 16, region: str = ""):
    """v2 NEW: color dhoondo (numpy -> fast, warna PIL scan)."""
    guard()
    box = _parse_region(region) if region else None
    img = _E.frame(fresh=True)
    if box:
        img = img.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
    try:
        import numpy as np
        arr = np.array(img.convert("RGB")).astype(int)
        mask = (abs(arr[:, :, 0] - r) <= tol) & (abs(arr[:, :, 1] - g) <= tol) & (abs(arr[:, :, 2] - b) <= tol)
        ys, xs = mask.nonzero()
        if len(xs):
            x, y = int(xs[0]), int(ys[0])
            off_x = box[0] if box else 0
            off_y = box[1] if box else 0
            return None, f"FOUND color rgb({r},{g},{b}) @({x + off_x},{y + off_y}) ({len(xs)} px)"
        return None, "NOT FOUND color"
    except ImportError:
        rgb_img = img.convert("RGB")
        for yy in range(0, rgb_img.height, 2):
            for xx in range(0, rgb_img.width, 2):
                p = rgb_img.getpixel((xx, yy))
                if abs(p[0] - r) <= tol and abs(p[1] - g) <= tol and abs(p[2] - b) <= tol:
                    off_x = box[0] if box else 0
                    off_y = box[1] if box else 0
                    return None, f"FOUND color rgb({r},{g},{b}) @({xx + off_x},{yy + off_y})"
        return None, "NOT FOUND color"


def _ax_scaled_nodes(nodes):
    """AX bounds are real-screen pixels; screenshot/click use scaled pixels."""
    if not all(_E._out):
        return nodes
    import copy
    out = []
    for n in nodes:
        m = copy.copy(n)
        x, y, w, h = n.bounds
        sx, sy = _real_to_scaled(x, y)
        sx2, sy2 = _real_to_scaled(x + w, y + h)
        m.bounds = (sx, sy, max(0, sx2 - sx), max(0, sy2 - sy))
        out.append(m)
    return out


def elements():
    guard_look()
    img = _E.frame()
    nodes = ax_tree()
    text = ax_to_text(_ax_scaled_nodes(nodes))
    return img, text


# ---------------------------------------------------------------- windows / apps
def windows():
    guard_look()
    out = []
    if sys.platform == "win32":
        try:
            import pygetwindow as gw  # comes with pyautogui on Windows
            for w in gw.getAllWindows():
                if w.title:
                    out.append({"title": w.title, "rect": [w.left, w.top, w.width, w.height]})
        except Exception as e:
            return _E.frame(), f"windows error: {e}"
    elif sys.platform == "darwin":
        try:
            r = subprocess.check_output(["osascript", "-e", 'tell application "System Events" to get name of every process whose background only is false'], text=True)
            for name in r.strip().split(", "):
                out.append({"title": name})
        except Exception as e:
            return _E.frame(), f"windows error: {e}"
    else:
        try:
            out_ids = subprocess.check_output(["xdotool", "search", "--name", ""], text=True, stderr=subprocess.DEVNULL).split()
            for wid in out_ids:
                try:
                    name = subprocess.check_output(["xdotool", "getwindowname", wid], text=True, stderr=subprocess.DEVNULL).strip()
                    out.append({"id": wid, "title": name})
                except Exception:
                    pass
            if not out:
                try:
                    r = subprocess.check_output(["wmctrl", "-l"], text=True, stderr=subprocess.DEVNULL)
                    for line in r.strip().splitlines():
                        parts = line.split(None, 3)
                        if len(parts) >= 4:
                            out.append({"id": parts[0], "desktop": parts[1], "title": parts[3]})
                except Exception:
                    pass
        except Exception as e:
            return _E.frame(), f"windows error: {e}"
    img = _E.frame()
    return img, json.dumps(out, indent=2)[:4000]


def focus(title_query: str):
    guard()
    q = title_query.lower()
    if sys.platform == "win32":
        try:
            import pygetwindow as gw
            matches = [w for w in gw.getAllWindows() if q in (w.title or "").lower()]
            if matches:
                matches[0].activate()
        except Exception as e:
            return _E.frame(), f"focus error: {e}"
    elif sys.platform == "darwin":
        try:
            safe = title_query.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'tell application "{safe}" to activate'], check=False)
        except Exception as e:
            return _E.frame(), f"focus error: {e}"
    else:
        try:
            wids = []
            with contextlib.suppress(Exception):
                wids = subprocess.check_output(["xdotool", "search", "--name", title_query], text=True, stderr=subprocess.DEVNULL).split()
            if not wids:
                with contextlib.suppress(Exception):
                    wids = subprocess.check_output(["xdotool", "search", "--class", title_query], text=True, stderr=subprocess.DEVNULL).split()
            if wids:
                subprocess.run(["xdotool", "windowfocus", wids[0]], check=False, stderr=subprocess.DEVNULL)
                subprocess.run(["xdotool", "windowraise", wids[0]], check=False, stderr=subprocess.DEVNULL)
            else:
                r = subprocess.check_output(["wmctrl", "-l"], text=True, stderr=subprocess.DEVNULL)
                for line in r.strip().splitlines():
                    parts = line.split(None, 3)
                    if len(parts) >= 4 and q in parts[3].lower():
                        subprocess.run(["wmctrl", "-ia", parts[0]], check=False)
                        break
        except Exception as e:
            return _E.frame(), f"focus error: {e}"
    time.sleep(0.15)
    img = _E.frame(fresh=True)
    return img, f"focused '{title_query}'. changed {_E.change(img)}%"


def open_app(name: str):
    """v2: fixed 1s sleep nahi — real screen/window change ka adaptive wait."""
    guard()
    deny = [d.lower() for d in CFG["denylist"]]
    if any(d in name.lower() for d in deny):
        return _E.frame(), f"app '{name}' is denylisted"
    try:
        if sys.platform == "win32":
            # ShellExecute: no cmd.exe, so "&" in the name cannot run a second command.
            try:
                os.startfile(name)
            except OSError:
                subprocess.Popen([name])  # no shell either: only runs a real file
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-a", name])
        else:
            subprocess.Popen([name])
    except Exception as e:
        return _E.frame(), f"open_app error: {e}"
    if CFG.get("open_app_adaptive", True):
        end = time.time() + 3.0
        while time.time() < end:
            img = _E.frame(fresh=True)
            pct = _E.change(img, commit=False)
            if pct > CFG["change_threshold"]:
                return img, f"opened '{name}'. changed {round(pct,1)}% (adaptive, {round(3.0 - (end - time.time()), 1)}s)"
            time.sleep(0.12)
        return img, f"opened '{name}' (screen unchanged after 3s — app background me ho sakta hai)"
    time.sleep(0.6)
    img = _E.frame(fresh=True)
    return img, f"opened '{name}'. changed {_E.change(img)}%"


def window_action(title_query: str, action: str = "focus", x: int | None = None, y: int | None = None, w: int | None = None, h: int | None = None):
    """Manage a window by title: focus/minimize/maximize/restore/close/move/resize."""
    guard()
    if sys.platform == "win32":
        try:
            import pygetwindow as gw
            wins = [win for win in gw.getAllWindows() if title_query.lower() in (win.title or "").lower()]
            if not wins:
                return _E.frame(), f"window NOT FOUND: '{title_query}'"
            win = wins[0]
            if action == "focus":
                win.activate()
            elif action == "minimize":
                win.minimize()
            elif action == "maximize":
                win.maximize()
            elif action == "restore":
                win.restore()
            elif action == "close":
                win.close()
            elif action == "move" and x is not None and y is not None:
                win.moveTo(int(x), int(y))
            elif action == "resize" and w and h:
                win.resizeTo(int(w), int(h))
            else:
                return _E.frame(), f"unknown action '{action}' (or missing x/y/w/h)"
            return _E.frame(fresh=True), f"window '{win.title}' {action} ok"
        except Exception as e:
            return _E.frame(), f"window error: {e}"
    if sys.platform == "darwin":
        return _E.frame(), "window move/resize on macOS not supported yet (use focus)"
    try:
        wid = subprocess.check_output(["xdotool", "search", "--name", title_query], text=True, stderr=subprocess.DEVNULL).split()
        if not wid:
            return _E.frame(), f"window NOT FOUND: '{title_query}'"
        w0 = wid[0]
        if action == "focus":
            subprocess.run(["xdotool", "windowactivate", w0], check=False)
        elif action == "minimize":
            subprocess.run(["xdotool", "windowminimize", w0], check=False)
        elif action == "maximize":
            subprocess.run(["wmctrl", "-r", title_query, "-b", "add,maximized_vert,maximized_horz"], check=False)
        elif action == "close":
            subprocess.run(["xdotool", "windowclose", w0], check=False)
        elif action in ("move", "resize"):
            subprocess.run(["xdotool", "windowmove", w0, str(x or 0), str(y or 0)], check=False)
            subprocess.run(["xdotool", "windowsize", w0, str(w or 800), str(h or 600)], check=False)
        else:
            return _E.frame(), f"unknown action '{action}'"
        return _E.frame(fresh=True), f"window {action} ok on '{title_query}'"
    except Exception as e:
        return _E.frame(), f"window error: {e}"


# ---------------------------------------------------------------- browser (CDP, optional)
_CDP: dict[str, Any] = {"ws": None, "url": None, "port": 9222, "id": 0}


def _cdp_targets(port: int = 9222) -> list[dict]:
    """Debuggable Chrome/Edge pages (browser must run with --remote-debugging-port)."""
    import urllib.request
    with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json", timeout=3) as r:
        data = json.loads(r.read().decode())
    return [t for t in data if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]


def _cdp_close() -> None:
    with contextlib.suppress(Exception):
        if _CDP["ws"] is not None:
            _CDP["ws"].close()
    _CDP["ws"] = None
    _CDP["url"] = None


def _cdp_connect(url: str | None = None, port: int = 9222) -> None:
    if url is None:
        port = int(port)
    if _CDP["ws"] is not None and (url is None or url == _CDP["url"]):
        return
    if url is None:
        targets = _cdp_targets(port)
        if not targets:
            raise RuntimeError(f"koi debuggable page nahi mila (Chrome --remote-debugging-port={port} ke saath chalao)")
        url = targets[0]["webSocketDebuggerUrl"]
    import websocket
    _cdp_close()
    _CDP["ws"] = websocket.create_connection(url, timeout=10)
    _CDP["url"] = url
    _CDP["port"] = int(port)


def _cdp_call(method: str, params: dict | None = None, timeout: float = 10.0) -> dict:
    """One CDP request -> result (events with no id are skipped)."""
    if not _probe("websocket"):
        raise RuntimeError("websocket-client not installed (pip install websocket-client)")
    _cdp_connect(port=_CDP.get("port", 9222))
    _CDP["id"] += 1
    mid = _CDP["id"]
    _CDP["ws"].send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    end = time.time() + timeout
    while time.time() < end:
        msg = json.loads(_CDP["ws"].recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(str(msg["error"].get("message", msg["error"])))
            return dict(msg.get("result") or {})
    raise RuntimeError(f"CDP timeout: {method}")


def browser_tabs(port: int = 9222):
    """List open browser tabs (Chrome/Edge with remote debugging)."""
    guard_look()
    try:
        tabs = _cdp_targets(port)
    except Exception as e:
        return None, f"browser error: {e}"
    return None, "\n".join(f"{i}: {t.get('title')} - {t.get('url')}" for i, t in enumerate(tabs)) or "no tabs"


def browser_open(url: str, port: int = 9222):
    """Open a URL in the connected browser tab."""
    guard_look()
    try:
        _cdp_connect(port=port)
        _cdp_call("Page.navigate", {"url": url})
        time.sleep(0.5)
        title = _cdp_call("Runtime.evaluate", {"expression": "document.title", "returnByValue": True})
        return None, f"opened {url} -> {title.get('result', {}).get('value')}"
    except Exception as e:
        return None, f"browser error: {e}"


def browser_eval(js: str):
    """Run JavaScript in the page and return the value."""
    guard_look()
    try:
        res = _cdp_call("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
        val = res.get("result", {}).get("value")
        return None, (val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))[:4000]
    except Exception as e:
        return None, f"browser error: {e}"


def browser_text():
    """Read the visible text of the page."""
    guard_look()
    try:
        res = _cdp_call("Runtime.evaluate", {
            "expression": "document.body ? document.body.innerText.slice(0, 4000) : ''",
            "returnByValue": True,
        })
        return None, str(res.get("result", {}).get("value", ""))[:4000]
    except Exception as e:
        return None, f"browser error: {e}"


def browser_click(selector: str):
    """Click an element by CSS selector."""
    sel = json.dumps(selector)
    return browser_eval(
        f"(() => {{ const el = document.querySelector({sel}); if (!el) return 'NOT FOUND';"
        " el.click(); return 'clicked ' + el.tagName; })()"
    )


def browser_type(selector: str, text: str):
    """Set an input's value and fire input/change events."""
    sel, txt = json.dumps(selector), json.dumps(text)
    return browser_eval(
        f"(() => {{ const el = document.querySelector({sel}); if (!el) return 'NOT FOUND';"
        f" el.focus(); el.value = {txt};"
        " el.dispatchEvent(new Event('input', {bubbles: true}));"
        " el.dispatchEvent(new Event('change', {bubbles: true})); return 'typed'; })()"
    )


def browser_screenshot():
    """Screenshot the page (not the desktop)."""
    guard_look()
    try:
        res = _cdp_call("Page.captureScreenshot", {"format": "jpeg", "quality": int(CFG.get("image_quality", 80))})
        import base64 as _b64
        img = _pil().open(io.BytesIO(_b64.b64decode(res.get("data", "")))).convert("RGB")
        return img, f"browser screenshot {img.width}x{img.height}"
    except Exception as e:
        return None, f"browser error: {e}"


def browser_close():
    """Close the CDP connection."""
    guard_look()
    _cdp_close()
    return None, "browser connection closed"


def lease(owner: str = "", scope: str = "input", ttl: float = 60.0):
    """Claim control of a scope (e.g. 'input') so two agents do not fight."""
    who = (owner or _owner()).strip()
    try:
        with _file_lock(LEASES_FILE):
            now = time.time()
            data = {k: v for k, v in _leases_read().items() if float(v.get("expires", 0)) > now}
            cur = data.get(scope)
            if cur and cur.get("owner") != who:
                return None, f"LEASE BUSY: '{scope}' held by {cur['owner']} for {round(cur['expires'] - now)}s more"
            data[scope] = {"owner": who, "expires": now + float(ttl), "pid": os.getpid()}
            _leases_write(data)
    except OSError as e:
        return None, f"lease busy (lock): {e}"
    return None, f"lease '{scope}' -> {who} ({round(float(ttl))}s)"


def lease_release(owner: str = "", scope: str = "input"):
    """Release a lease you own."""
    who = (owner or _owner()).strip()
    try:
        with _file_lock(LEASES_FILE):
            data = _leases_read()
            if scope in data and data[scope].get("owner") != who:
                return None, f"not your lease ({data[scope].get('owner')})"
            data.pop(scope, None)
            _leases_write(data)
    except OSError as e:
        return None, f"lease busy (lock): {e}"
    return None, f"lease '{scope}' released"


def leases():
    """List active (non-expired) leases."""
    guard_look()
    now = time.time()
    live = {k: v for k, v in _leases_read().items() if float(v.get("expires", 0)) > now}
    return None, json.dumps(live, indent=2) if live else "no active leases"


def trace(n: int = 30):
    """Human-readable tail of the events log (actions + approvals)."""
    guard_look()
    if not EVENTS_PATH.exists():
        return None, "no events yet"
    from collections import deque
    with open(EVENTS_PATH, errors="replace") as f:
        lines = list(deque(f, maxlen=max(1, int(n))))
    out = []
    for line in lines:
        with contextlib.suppress(Exception):
            e = json.loads(line)
            ts = time.strftime("%H:%M:%S", time.localtime(e.get("t", 0)))
            if "action" in e:
                ch = e.get("changed")
                out.append(f"{ts} {e['action']}" + (f" changed={ch}%" if ch is not None else ""))
            elif "approval" in e:
                out.append(f"{ts} approval {e['approval']}: {str(e.get('question', ''))[:80]}")
    return None, "\n".join(out) if out else "no events yet"


def clip_get():
    guard()
    try:
        import pyperclip
        text = pyperclip.paste()
    except Exception as e:
        return _E.frame(), f"clipboard error: {e}"
    return None, f"clipboard: {text[:2000]}"


def clip_set(text: str):
    guard()
    try:
        import pyperclip
        pyperclip.copy(text)
    except Exception as e:
        return _E.frame(), f"clipboard error: {e}"
    return None, f"clipboard set ({len(text)} chars)"


def screens():
    guard_look()
    mons = get_monitors()
    img = _E.frame()
    return img, json.dumps(mons, indent=2)


def set_screen(idx: int):
    global MONITOR_IDX
    MONITOR_IDX = int(idx)
    CFG["monitor"] = MONITOR_IDX
    save_config(CFG)
    _E.invalidate()
    img = _E.frame(fresh=True)
    return img, f"monitor set to {MONITOR_IDX}. image {img.width}x{img.height}"


def status():
    guard_look()
    img = _E.frame()
    ax_nodes = ax_tree()
    info = {
        "version": VERSION,
        "build": BUILD_DATE,
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "monitor": MONITOR_IDX,
        "monitors": len(get_monitors()),
        "out_size": list(_E._out),
        "ocr_engine": _OCR._pick(),
        "has_tess": _probe("pytesseract"),
        "has_rapidocr": _OCR._rapid is not None,
        "has_cv2": _probe("cv2"),
        "has_ax": bool(ax_nodes) and ax_nodes[0].role != "error",
        "stop_file": STOP_FILE.exists(),
        "token": "[redacted] (use `agentseeai view` to print the viewer URL)",
        "port": PORT,
        "fast_port": FAST_PORT,
        "fast_server_alive": fast_server_alive(),
        "actions_logged": len(_session_log),
    }
    return img, json.dumps(info, indent=2)


APPROVALS_FILE = Path.home() / ".agentseeai_approvals.json"
LEASES_FILE = Path.home() / ".agentseeai_leases.json"


def _owner() -> str:
    return (os.environ.get("AGENTSEEAI_OWNER") or "local").strip()


@contextmanager
def _file_lock(path: Path, timeout: float = 2.0):
    """Cross-process exclusive lock (leases/approvals) — no check-then-write race."""
    import errno
    lock = path.with_name(path.name + ".lock")
    end = time.time() + timeout
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except OSError as e:
            if e.errno != errno.EEXIST or time.time() >= end:
                raise
            time.sleep(0.01)
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            os.close(fd)
        with contextlib.suppress(FileNotFoundError):
            lock.unlink()


def _leases_read() -> dict[str, dict]:
    try:
        with open(LEASES_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _leases_write(data: dict[str, dict]) -> None:
    try:
        tmp = LEASES_FILE.with_suffix(".json.tmp")
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, LEASES_FILE)
    except Exception:
        pass


def _approvals_read() -> dict[str, dict]:
    """Pending approvals shared across processes (viewer may run separately)."""
    try:
        with open(APPROVALS_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _approvals_write(data: dict[str, dict]) -> None:
    try:
        tmp = APPROVALS_FILE.with_suffix(".json.tmp")
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, APPROVALS_FILE)
    except Exception:
        pass


def ask_approval(question: str, timeout: float = 60.0):
    guard_look()  # stop file + corner only (act() already rate-limited)
    aid = secrets.token_urlsafe(6)
    entry = {"status": "pending", "question": question, "answer": None, "created": time.time()}
    _approval_queue[aid] = entry
    for k in [k for k, e in _approval_queue.items() if time.time() - e.get("created", 0) > 600]:
        _approval_queue.pop(k, None)
    try:
        with _file_lock(APPROVALS_FILE):
            pending = _approvals_read()
            pending[aid] = dict(entry)
            _approvals_write(pending)
    except OSError:
        pass  # viewer still polls the in-process queue
    _event_append({"t": time.time(), "approval": aid, "question": question})
    end = time.time() + float(timeout)
    answer = None
    while time.time() < end:
        st = _approval_queue[aid]["status"]
        if st in ("approved", "denied"):
            answer = _approval_queue[aid]["answer"]
            break
        disk = _approvals_read().get(aid) or {}
        if disk.get("status") in ("approved", "denied"):
            _approval_queue[aid]["status"] = disk["status"]
            _approval_queue[aid]["answer"] = disk.get("answer")
            answer = disk.get("answer")
            break
        time.sleep(0.5)
    else:
        _approval_queue[aid]["status"] = "timeout"
    try:
        with _file_lock(APPROVALS_FILE):
            disk = _approvals_read()
            disk.pop(aid, None)
            _approvals_write(disk)
    except OSError:
        pass
    img = _E.frame()
    return img, f"approval {aid}: {_approval_queue[aid]['status']}. answer={answer}"


# ---------------------------------------------------------------- batch `do` (v2 NEW)
CLI_NAMES: dict[str, Any] = {
    "shot": screenshot, "screenshot": screenshot,
    "click": click, "move": move, "drag": drag, "scroll": scroll, "hscroll": hscroll,
    "type": type_text, "type_text": type_text, "key": key, "hold_key": hold_key,
    "mouse_down": mouse_down, "mouse_up": mouse_up, "cursor_position": cursor_position,
    "wait": wait_change, "wait_change": wait_change, "wait_for_text": wait_for_text,
    "zoom": zoom, "record": record, "burst": burst, "read_screen": read_screen, "ocr": read_screen,
    "find": find_text, "find_text": find_text, "click_text": click_text, "click_element": click_element,
    "uia": uia_action,
    "find_image": find_image, "pixel": pixel, "find_color": find_color,
    "tree": elements, "elements": elements,
    "windows": windows, "focus": focus, "open_app": open_app, "window": window_action,
    "browser_tabs": browser_tabs, "browser_open": browser_open, "browser_eval": browser_eval,
    "browser_text": browser_text, "browser_click": browser_click, "browser_type": browser_type,
    "browser_screenshot": browser_screenshot, "browser_close": browser_close,
    "clip_get": clip_get, "clip_set": clip_set, "screens": screens, "set_screen": set_screen,
    "status": status, "ask_approval": ask_approval,
    "lease": lease, "lease_release": lease_release, "leases": leases, "trace": trace,
}


def execute_steps(steps: list[dict], progress=None) -> tuple[Any | None, str]:
    """Batch runner: [{cmd, args, kwargs, no_look}] — ek process, ek journey.

    har step me no_look:true ho to screenshot skip (ms-level chain),
    aakhri step ya jo chahe wo full look karta hai.
    progress: optional callback(step_no, total, message) for MCP progress.
    """
    guard()
    msgs = []
    img = None
    for i, st in enumerate(steps):
        if not isinstance(st, dict):
            return img, f"ERROR: step {i} not an object: {st!r}"
        guard_look()
        cmd = st.get("cmd") or st.get("command") or ""
        fn = CLI_NAMES.get(cmd)
        if fn is None:
            return img, f"ERROR: step {i}: unknown command '{cmd}'"
        args = st.get("args", [])
        kwargs = dict(st.get("kwargs") or {})
        if st.get("no_look"):
            sig = inspect.signature(fn)
            if "no_look" in sig.parameters:
                kwargs["no_look"] = True
        try:
            img, msg = fn(*args, **kwargs)
            msgs.append(f"{i + 1}. {cmd}: {msg}")
        except Exception as e:
            msgs.append(f"{i + 1}. {cmd}: ERROR {e}")
            return img, "ERROR\n" + "\n".join(msgs)
        if progress is not None:
            with contextlib.suppress(Exception):
                progress(i + 1, len(steps), cmd)
    if img is not None:
        pass  # aakhri img wapas
    else:
        img = _E.frame()
    return img, "\n".join(msgs)


def do(steps: str, progress=None):
    """MCP/CLI batch tool — JSON string of steps (bad input -> ValueError).

    Parse pehle, guard baad me: bad JSON pe clean error milta hai bina GUI
    dependencies ke (doctor/headless environments me bhi).
    """
    try:
        parsed = json.loads(steps)
    except Exception as e:
        raise ValueError(f"bad JSON steps: {e}") from e
    if not isinstance(parsed, list):
        raise ValueError("steps must be a JSON array")
    if not parsed:
        raise ValueError("no steps (empty batch)")
    return execute_steps(parsed, progress=progress)


TOKEN = os.environ.get("AGENTSEEAI_TOKEN") or secrets.token_urlsafe(16)


# ---------------------------------------------------------------- viewer (v1 compat)
def _parse_token(path):
    if "t=" in path:
        part = path.split("t=", 1)[1]
        return part.split("&", 1)[0].split(" ", 1)[0]
    return None


class Viewer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _token_ok(self):
        tok = _parse_token(self.path)
        if tok is None:
            return False
        return hmac.compare_digest(tok.encode("utf-8", "replace"), TOKEN.encode("utf-8"))

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        allowed = f"http://127.0.0.1:{PORT}"
        return origin in (allowed, f"http://localhost:{PORT}")

    def do_GET(self):
        if not self._token_ok():
            return self.send_error(403)
        if self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
            self.end_headers()
            try:
                while True:
                    j = encode(_E.frame(fresh=True), "JPEG", quality=CFG["jpeg_quality"])
                    self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(j) + j + b"\r\n")
                    time.sleep(1.0 / CFG["stream_fps"])
            except Exception:
                return
        if self.path.startswith("/approvals"):
            data = _approvals_read()
            for k, v in _approval_queue.items():
                if v.get("status") == "pending":
                    data.setdefault(k, v)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())
            return
        page = (
            f'<meta name=viewport content="width=device-width"><title>Agentseeai v2</title>'
            f'<body style="margin:0;background:#111;color:#eee;font-family:sans-serif">'
            f'<div style="padding:8px"><button onclick="act(\'stop\')">STOP</button> '
            f'<button onclick="act(\'resume\')">Resume</button> <span id=s></span></div>'
            f'<div id=ap style="padding:8px"></div>'
            f'<img style="width:100%" src="/stream?t={TOKEN}">'
            f'<script>'
            f'function act(a){{fetch("/"+a+"?t={TOKEN}",{{method:"POST",headers:{{"Origin":"http://127.0.0.1:{PORT}"}}}}).then(r=>r.text()).then(t=>document.getElementById("s").innerText=t);}}'
            f'function ans(id,st){{fetch("/answer?t={TOKEN}",{{method:"POST",headers:{{"Origin":"http://127.0.0.1:{PORT}","Content-Type":"application/json"}},body:JSON.stringify({{id:id,status:st}})}});}}'
            f'async function poll(){{try{{const d=await (await fetch("/approvals?t={TOKEN}")).json();const el=document.getElementById("ap");el.innerHTML="";for(const id in d){{if(d[id].status!=="pending")continue;const row=document.createElement("div");row.textContent=d[id].question+" ";const ok=document.createElement("button");ok.textContent="Approve";ok.onclick=()=>ans(id,"approved");const no=document.createElement("button");no.textContent="Deny";no.onclick=()=>ans(id,"denied");row.append(ok,no);el.append(row);}}}}catch(e){{}}}}setInterval(poll,1500);poll();'
            f'</script></body>'
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(page)

    def do_POST(self):
        if not self._token_ok():
            return self.send_error(403)
        if not self._origin_ok():
            return self.send_error(403)
        if self.path.startswith("/stop"):
            STOP_FILE.write_text("stopped")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"stopped")
            return
        if self.path.startswith("/resume"):
            with contextlib.suppress(FileNotFoundError):
                STOP_FILE.unlink()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"resumed")
            return
        if self.path.startswith("/answer"):
            length = 0
            with contextlib.suppress(ValueError):
                length = max(0, int(self.headers.get("Content-Length", 0)))
            body = self.rfile.read(length).decode(errors="replace") if length else ""
            try:
                data = json.loads(body)
                aid = data.get("id")
                status = data.get("status", "approved")
                answer = data.get("answer")
                if aid in _approval_queue:
                    _approval_queue[aid]["status"] = status
                    _approval_queue[aid]["answer"] = answer
                try:
                    with _file_lock(APPROVALS_FILE):
                        disk = _approvals_read()
                        if aid in disk:
                            disk[aid]["status"] = status
                            disk[aid]["answer"] = answer
                            _approvals_write(disk)
                except OSError:
                    pass
            except Exception:
                pass
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")
            return
        self.send_error(404)


def start_viewer():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Viewer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Live view: http://127.0.0.1:{PORT}/?t={TOKEN}", file=sys.stderr)
    return srv


# ---------------------------------------------------------------- FastServer (v2 core)
"""Millisecond engine: ek persistent process, TCP localhost JSON-lines.

  agentseeai serve                     # window khula rakho
  -> ab HAR CLI call auto-forward hota hai is server pe:
     python startup (300-600 ms) GAYA, mss/imports warm, frames cached.
"""

_STATS: dict[str, Any] = {"served": 0, "cache_hits": 0, "started": time.time()}


class _FastHandler(socketserver.BaseRequestHandler):
    def _read_line(self) -> bytes | None:
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = self.request.recv(65536)
            if not chunk:
                return buf if buf else None
            buf += chunk
            if len(buf) > 1024 * 1024:
                return None
        return buf

    def _send(self, obj: dict):
        with contextlib.suppress(Exception):
            self.request.sendall((json.dumps(obj) + "\n").encode())

    def handle(self):
        while True:
            try:
                line = self._read_line()
            except Exception:
                return
            if line is None:
                return
            try:
                req = json.loads(line.decode("utf-8", errors="replace"))
            except Exception:
                self._send({"ok": False, "msg": "bad JSON"})
                continue
            if not isinstance(req, dict):
                self._send({"ok": False, "msg": "request must be an object"})
                continue
            t0 = time.time()
            try:
                # __ping/__stats/__shutdown never wait behind a long action (e.g. approval)
                if str(req.get("cmd", "")).startswith("__"):
                    resp = _fast_dispatch(req)
                else:
                    with _action_lock:
                        resp = _fast_dispatch(req)
            except Exception as e:
                resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
            resp["ms"] = round((time.time() - t0) * 1000.0, 2)
            with _rate_lock:
                _STATS["served"] += 1
            self._send(resp)


def _fast_dispatch(req: dict) -> dict:
    cmd = req.get("cmd", "")
    if cmd == "__ping":
        return {"ok": True, "msg": "pong", "uptime_s": round(time.time() - _STATS["started"], 1)}
    if cmd == "__stats":
        return {"ok": True, "msg": json.dumps(_STATS)}
    if cmd == "__shutdown":
        def _bye():
            time.sleep(0.05)
            try:
                _fast_server[0].shutdown()
                _fast_server[0].server_close()
            except Exception:
                pass
            if _serve_mode[0]:
                os._exit(0)  # serve process poori tarah band (port free)
        threading.Thread(target=_bye, daemon=True).start()
        return {"ok": True, "msg": "shutting down"}
    if cmd == "do":
        steps = (req.get("args") or [""])[0] if req.get("args") else ""
        img, msg = do(steps)
        out: dict = {"ok": not str(msg).startswith("ERROR"), "msg": str(msg)}
        if img is not None and req.get("want_img"):
            import base64 as _b64
            data, mime = encode_img(img)
            out["img_b64"] = _b64.b64encode(data).decode()
            out["img_mime"] = mime
        return out
    fn = CLI_NAMES.get(cmd)
    if fn is None:
        return {"ok": False, "msg": f"unknown command: {cmd}"}
    args = coerce_args(fn, req.get("args", []))
    kwargs = dict(req.get("kwargs") or {})
    img, msg = fn(*args, **kwargs)
    if cmd not in ("__ping", "__stats", "__shutdown"):
        with contextlib.suppress(Exception):
            log_action(cmd, {"args": args, "kwargs": kwargs}, msg, changed=_extract_changed(msg))
    out = {"ok": True, "msg": str(msg)}
    if img is not None and req.get("want_img"):
        import base64 as _b64
        data, mime = encode_img(img)
        out["img_b64"] = _b64.b64encode(data).decode()
        out["img_mime"] = mime
    return out


_fast_server: list[Any] = [None]
_serve_mode = [False]   # True jab `serve` command ka main process ho


class _FastTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_fast_server(port: int | None = None, quiet: bool = False):
    port = port or FAST_PORT
    srv = _FastTCPServer(("127.0.0.1", port), _FastHandler)
    _fast_server[0] = srv
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not quiet:
        print(f"fast server: 127.0.0.1:{port} (millisecond mode ON)")
    return srv


def fast_send(obj: dict, port: int | None = None, timeout: float = 60.0) -> dict | None:
    """TCP JSON-lines client (CLI forward isi se karta hai)."""
    port = port or FAST_PORT
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.sendall((json.dumps(obj) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(1 << 20)
                if not chunk:
                    break
                data += chunk
        if not data:
            return None
        parsed = json.loads(data.decode("utf-8", errors="replace"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def fast_server_alive(port: int | None = None, timeout: float = 0.25) -> bool:
    resp = fast_send({"cmd": "__ping"}, port=port, timeout=timeout)
    return bool(resp and resp.get("ok"))


def cmd_serve(argv: list[str]):
    port = FAST_PORT
    if "--port" in argv:
        with contextlib.suppress(Exception):
            port = int(argv[argv.index("--port") + 1])
    if fast_server_alive(port):
        print(f"fast server already running on 127.0.0.1:{port}")
        return 0
    _E.start_ring()
    _serve_mode[0] = True
    try:
        start_fast_server(port)
    except OSError as e:
        print(f"fast server start fail: {e}")
        print("TIP: `agentseeai server-stop` (zombie kill), ya --port doosra (e.g. --port 8701)")
        return 1
    if "--view" in argv:
        start_viewer()
    print("commands yahin se bhi chalein (nayi terminal me): agentseeai <cmd> ...")
    print("Ctrl+C = band. CLI bina server ke bhi chalti hai (slow mode).")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        with contextlib.suppress(Exception):
            _fast_server[0].server_close()
    print("\nfast server band.")
    return 0


# ---------------------------------------------------------------- CLI (auto-forward)
def coerce_args(fn, argv_list: list[str]) -> list[Any]:
    """CLI strings -> the types the signature declares.

    Only an int/float/bool annotation converts. A str parameter stays a
    string, so `type 123` types "123" instead of crashing on an int.
    """
    params = list(inspect.signature(fn).parameters.values())
    args: list[Any] = []
    for pp, v in zip(params, argv_list, strict=False):
        ann = pp.annotation
        if ann is int:
            args.append(int(v))
        elif ann is float:
            args.append(float(v))
        elif ann is bool:
            args.append(str(v).lower() in ("true", "1", "yes"))
        elif ann is str:
            args.append(v)
        else:
            try:
                args.append(int(v))
            except (ValueError, TypeError):
                try:
                    args.append(float(v))
                except (ValueError, TypeError):
                    args.append(v)
    return args


def _sweep_shots(max_age_s: float | None = None) -> None:
    """Delete screenshot files older than the TTL (called on every save)."""
    max_age = float(CFG.get("shot_ttl_s", 120)) if max_age_s is None else max_age_s
    now = time.time()
    with contextlib.suppress(Exception):
        for p in SHOT_DIR.glob("*"):
            with contextlib.suppress(Exception):
                if p.is_file() and now - p.stat().st_mtime > max_age:
                    p.unlink()


def _shot_path(ext: str) -> Path:
    return SHOT_DIR / f"last.{ext}"


def _drop_old_shots() -> None:
    with contextlib.suppress(Exception):
        for old in SHOT_DIR.glob("last.*"):
            with contextlib.suppress(FileNotFoundError):
                old.unlink()


def _prepare_shot_dir() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(Exception):
        os.chmod(SHOT_DIR, 0o700)


def _save_shot(img) -> Path | None:
    """Save one frame, replacing the previous one. Never grows on disk."""
    try:
        _prepare_shot_dir()
        _sweep_shots()
        _drop_old_shots()
        data, mime = encode_img(img)
        path = _shot_path("jpg" if mime == "image/jpeg" else "png")
        path.write_bytes(data)
        with contextlib.suppress(Exception):
            os.chmod(path, 0o600)
        return path
    except Exception:
        return None


def _save_shot_bytes(data: bytes) -> Path | None:
    try:
        _prepare_shot_dir()
        _sweep_shots()
        _drop_old_shots()
        path = _shot_path("jpg" if data[:2] == b"\xff\xd8" else "png")
        path.write_bytes(data)
        with contextlib.suppress(Exception):
            os.chmod(path, 0o600)
        return path
    except Exception:
        return None


def clean_shots() -> str:
    n = 0
    with contextlib.suppress(Exception):
        for p in SHOT_DIR.glob("*"):
            with contextlib.suppress(Exception):
                p.unlink()
                n += 1
    return f"cleaned {n} screenshot file(s) from {SHOT_DIR}"


def _print_result(img, msg) -> None:
    print(msg)
    if img is not None:
        path = _save_shot(img)
        if path:
            print("screenshot:", path)


def run_cli(argv):
    argv = list(argv)
    while argv and argv[0] == "--local":
        argv.pop(0)
    if not argv:
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "serve":
        return cmd_serve(argv[1:])
    if cmd == "server-stop":
        resp = fast_send({"cmd": "__shutdown"})
        print("server stopped" if resp and resp.get("ok") else "server nahi chal raha")
        return 0
    if cmd == "mcp":
        run_mcp()
        return 0
    if cmd == "view":
        _E.start_ring()
        start_viewer()
        with contextlib.suppress(KeyboardInterrupt):
            threading.Event().wait()
        return 0
    if cmd == "events":
        if not EVENTS_PATH.exists():
            print("no events yet")
            return 0
        from collections import deque
        with open(EVENTS_PATH, errors="replace") as f:
            for line in deque(f, maxlen=50):
                print(line.rstrip())
        return 0
    if cmd == "doctor":
        return doctor()
    if cmd == "bench":
        return bench()
    if cmd == "clean":
        print(clean_shots())
        return 0
    if cmd == "version":
        print(f"agentseeai {VERSION} ({BUILD_DATE})")
        return 0
    if cmd not in CLI_NAMES and cmd != "do":
        print(f"unknown command: {cmd}")
        print("commands:", ", ".join(sorted(set(CLI_NAMES) | {"mcp", "serve", "view", "events", "doctor", "bench", "clean", "do", "server-stop"})))
        return 1

    # ---- v2 FAST PATH: running server pe forward (no process startup) ----
    if os.environ.get("AGENTSEEAI_NO_SERVER") != "1" and fast_server_alive():
        if cmd == "do":
            req = {"cmd": "do", "args": [argv[1] if len(argv) > 1 else ""], "want_img": True}
        else:
            req = {"cmd": cmd, "args": argv[1:], "want_img": True}
        resp = fast_send(req, timeout=float(CFG.get("agents_timeout_s", 120) or 120))
        if resp is not None:
            import base64 as _b64
            print(resp.get("msg", ""))
            img_b64 = resp.get("img_b64") or resp.get("img_b64_png")
            if img_b64:
                path = _save_shot_bytes(_b64.b64decode(img_b64))
                if path:
                    print("screenshot:", path)
            print(f"[fast {resp.get('ms', '?')} ms]")
            return 0 if resp.get("ok") else 1
        print("[--] server gayab ho gaya — local mode me chal raha hoon")

    # ---- local mode (back-compat) ----
    if cmd == "do":
        try:
            img, msg = do(argv[1] if len(argv) > 1 else "")
        except ValueError as e:
            print(f"do: {e}")
            return 1
        _print_result(img, msg)
        return 0 if not str(msg).startswith("ERROR") else 1
    fn = CLI_NAMES[cmd]
    args = coerce_args(fn, argv[1:])
    img, msg = fn(*args)
    with contextlib.suppress(Exception):
        log_action(cmd, {"args": args}, msg, changed=_extract_changed(msg))
    _print_result(img, msg)
    return 0


# ---------------------------------------------------------------- MCP (built-in stdio, no SDK dep)
def _schema_for(fn) -> dict:
    props: dict[str, dict] = {}
    required = []
    for name, p in inspect.signature(fn).parameters.items():
        if name == "progress":  # internal hook, not part of the MCP schema
            continue
        ann = p.annotation
        t = "string"
        if ann is int or ann is float:
            t = "integer" if ann is int else "number"
        elif ann is bool:
            t = "boolean"
        elif ann is inspect.Parameter.empty or ann is None:
            t = "string"
        props[name] = {"type": t}
        if p.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "object", "properties": props, "required": required}


_MCP_TOOLS = ["screenshot", "click", "move", "drag", "scroll", "hscroll", "type_text", "key", "hold_key",
              "mouse_down", "mouse_up", "cursor_position", "wait_change", "wait_for_text", "zoom", "record", "burst",
              "read_screen", "find_text", "click_text", "click_element", "uia", "find_image", "pixel", "find_color",
              "elements", "windows", "focus", "open_app", "window",
              "browser_tabs", "browser_open", "browser_eval", "browser_text", "browser_click", "browser_type",
              "browser_screenshot", "browser_close", "clip_get", "clip_set", "screens", "set_screen",
              "status", "ask_approval", "lease", "lease_release", "leases", "trace", "do"]


def _enabled_mcp_tools() -> list[str]:
    """Tool profile: 'minimal' saves context, 'full' exposes everything."""
    prof = str(os.environ.get("AGENTSEEAI_TOOL_PROFILE") or CFG.get("tool_profile", "full")).lower()
    if prof == "minimal":
        keep = {"screenshot", "click", "type_text", "key", "wait_change", "find_text", "click_text", "do", "status"}
        return [n for n in _MCP_TOOLS if n in keep]
    return list(_MCP_TOOLS)


def _mcp_tool_entry(name: str) -> dict:
    fn = do if name == "do" else CLI_NAMES[name]
    doc = (fn.__doc__ or "").strip().splitlines()
    desc = doc[0] if doc else name
    return {"name": name, "description": desc, "inputSchema": _schema_for(fn)}


SCREENSHOT_URI = "agentseeai://screenshot/latest"
_LAST_SHOT: dict[str, Any] = {"data": None, "mime": "image/jpeg"}


def _progress(token, value, total=None, message=None) -> None:
    """MCP progress notification (only when the client sent a progressToken)."""
    if token is None:
        return
    params = {"progressToken": token, "progress": value}
    if total is not None:
        params["total"] = total
    if message:
        params["message"] = message
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/progress", "params": params}) + "\n")
    sys.stdout.flush()


def _mcp_call(name: str, arguments: dict, progress_token=None) -> dict:
    import base64 as _b64
    fn = do if name == "do" else CLI_NAMES.get(name)
    if fn is None:
        return {"content": [{"type": "text", "text": f"unknown tool: {name}"}], "isError": True}
    if progress_token is not None and name == "do":
        arguments = dict(arguments)
        arguments["progress"] = lambda v, t, m=None: _progress(progress_token, v, t, m)
    try:
        img, msg = fn(**arguments)
    except Exception as e:
        return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
    with contextlib.suppress(Exception):
        log_action(name, arguments, msg, changed=_extract_changed(msg))
    content = [{"type": "text", "text": str(msg)}]
    if img is not None:
        data, mime = encode_img(img)
        _LAST_SHOT["data"], _LAST_SHOT["mime"] = data, mime
        if str(CFG.get("image_delivery", "inline")).lower() == "resource":
            content.append({"type": "resource_link", "uri": SCREENSHOT_URI, "name": "screenshot", "mimeType": mime})
        else:
            content.append({"type": "image", "data": _b64.b64encode(data).decode(), "mimeType": mime})
    result: dict = {"content": content}
    if name == "do" and str(msg).startswith("ERROR"):
        result["isError"] = True
    return result


def _rpc_result(resp_id, result):
    return json.dumps({"jsonrpc": "2.0", "id": resp_id, "result": result}) + "\n"


def _rpc_error(resp_id, code, message):
    return json.dumps({"jsonrpc": "2.0", "id": resp_id, "error": {"code": code, "message": message}}) + "\n"


def _mcp_params(req: dict) -> dict:
    p = req.get("params")
    return p if isinstance(p, dict) else {}


def run_mcp():
    """MCP stdio server — built-in JSON-RPC (no `pip install mcp` needed).

    v1 me ye SDK pe depend karta tha; v2 me protocol andar hai.
    """
    _E.start_ring()
    if CFG.get("server_in_mcp", True) and not fast_server_alive():
        with contextlib.suppress(Exception):
            # port busy ho to MCP phir bhi chalega (tools in-process hain)
            start_fast_server(quiet=True)  # CLI + MCP dono millisecond mode me
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            out.write(_rpc_error(None, -32700, "parse error"))
            out.flush()
            continue
        if not isinstance(req, dict):
            out.write(_rpc_error(None, -32600, "invalid request"))
            out.flush()
            continue
        method = req.get("method", "")
        rid = req.get("id")
        if method == "initialize":
            req_ver = _mcp_params(req).get("protocolVersion")
            supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28")
            result = {
                "protocolVersion": req_ver if req_ver in supported else "2026-07-28",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "agentseeai", "version": VERSION},
                "instructions": "Read BODY-GUIDE.md beside this server for the body contract: tool choice, scaled coords, ephemeral frames, safety and failure recovery. Brain decides; agentseeai sees and acts.",
            }
            out.write(_rpc_result(rid, result))
        elif method == "notifications/initialized":
            pass  # notification — no response
        elif method == "ping":
            out.write(_rpc_result(rid, {}))
        elif method == "tools/list":
            out.write(_rpc_result(rid, {"tools": [_mcp_tool_entry(n) for n in _enabled_mcp_tools()]}))
        elif method == "tools/call":
            params = _mcp_params(req)
            token = _mcp_params(params).get("progressToken")
            out.write(_rpc_result(rid, _mcp_call(params.get("name", ""), params.get("arguments") or {}, progress_token=token)))
        elif method == "resources/list":
            out.write(_rpc_result(rid, {"resources": [
                {"uri": SCREENSHOT_URI, "name": "Latest screenshot", "mimeType": _LAST_SHOT["mime"]},
            ]}))
        elif method == "resources/read":
            uri = _mcp_params(req).get("uri")
            if uri != SCREENSHOT_URI or _LAST_SHOT["data"] is None:
                out.write(_rpc_error(rid, -32602, f"resource not found: {uri}"))
            else:
                import base64 as _b64
                out.write(_rpc_result(rid, {"contents": [{
                    "uri": uri, "mimeType": _LAST_SHOT["mime"],
                    "blob": _b64.b64encode(_LAST_SHOT["data"]).decode(),
                }]}))
        elif rid is not None:
            out.write(_rpc_error(rid, -32601, f"method not found: {method}"))
        out.flush()


# ---------------------------------------------------------------- doctor / bench
def doctor():
    """v2 doctor: asli probes + fast server + engine status."""
    alive = fast_server_alive()
    ax_nodes = ax_tree()
    info = {
        "version": f"{VERSION} ({BUILD_DATE})",
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "has_mss": _probe("mss"),
        "has_pyautogui": _probe("pyautogui"),
        "has_pillow": _probe("PIL"),
        "has_pyperclip": _probe("pyperclip"),
        "has_ocr_tess": _probe("pytesseract"),
        "has_ocr_rapid": _probe("rapidocr") or _probe("rapidocr_onnxruntime"),
        "has_ocr_windows": sys.platform == "win32" and _probe("winsdk"),
        "ocr_engine_picked": _OCR._pick(),
        "has_cv2": _probe("cv2"),
        "has_ax": bool(ax_nodes) and ax_nodes[0].role != "error",
        "input_backend": CFG.get("input_backend"),
        "image_format": CFG.get("image_format"),
        "monitors": len(get_monitors()),
        "stop_file": STOP_FILE.exists(),
        "fast_server": f"{'RUNNING' if alive else 'not running'} (127.0.0.1:{FAST_PORT})",
        "speed_config": {
            "settle_ms": CFG.get("settle_ms"),
            "frame_ttl_ms": CFG.get("frame_ttl_ms"),
            "input_pause_ms": CFG.get("input_pause_ms"),
            "max_actions_per_minute": CFG.get("max_actions_per_minute"),
        },
    }
    print(json.dumps(info, indent=2))
    if not alive:
        print("\nTIP: `agentseeai serve` chalao -> phir har CLI call milliseconds me.")
    return 0


def bench():
    """Latency micro-benchmarks (jo sandbox/PC par napna mumkin hai)."""
    print(f"agentseeai v{VERSION} bench\n" + "-" * 46)
    t0 = time.perf_counter()
    _probe("mss"), _probe("PIL"), _probe("pyautogui")
    print(f"lazy imports probe        : {(time.perf_counter() - t0) * 1000:8.2f} ms")
    t0 = time.perf_counter()
    img = _E.frame(fresh=True)
    print(f"frame (fresh, fallback)   : {(time.perf_counter() - t0) * 1000:8.2f} ms  -> {img.width}x{img.height}")
    t0 = time.perf_counter()
    _E.frame()
    print(f"frame (TTL cached)        : {(time.perf_counter() - t0) * 1000:8.2f} ms")
    t0 = time.perf_counter()
    _OCR.analyze(img)
    print(f"ocr ({_OCR._pick():8s})       : {(time.perf_counter() - t0) * 1000:8.2f} ms")
    t0 = time.perf_counter()
    _OCR.analyze(img)
    print(f"ocr (hash cache hit)      : {(time.perf_counter() - t0) * 1000:8.2f} ms")
    alive = fast_server_alive()
    if alive:
        ts: list[float] = []
        for _ in range(20):
            t0 = time.perf_counter()
            fast_send({"cmd": "__ping"})
            ts.append((time.perf_counter() - t0) * 1000)
        ts.sort()
        print(f"server round-trip (20x)   : median {ts[len(ts) // 2]:8.2f} ms | min {ts[0]:.2f}")
    else:
        print("server round-trip         : (server band hai — `agentseeai serve` chalao)")
    t0 = time.perf_counter()
    fuzzy_rank("login", ["Login", "Logout", "Sign in", "Sign up"], limit=3)
    print(f"fuzzy rank (4 candidates) : {(time.perf_counter() - t0) * 1000:8.2f} ms")
    print("-" * 46)
    return 0


def main():
    # Windows consoles are often cp1252; UIA names can contain unicode that
    # would otherwise crash print(). Replace instead of crash.
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    except Exception:
        pass
    sys.exit(run_cli(sys.argv[1:]) or 0)


if __name__ == "__main__":
    main()


