"""agentseeai v2 headless test-suite (koi display/pyautogui nahi chahiye)."""

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agentseeai as A  # noqa: E402


# ---------------------------------------------------------------- fixtures
class FakePag:
    """pyautogui ka naka — sab calls record karta hai."""

    def __init__(self):
        self.calls = []
        self._size = (1280, 800)

    def position(self):
        return SimpleNamespace(x=400, y=300)

    def size(self):
        return self._size

    def click(self, x, y, clicks=1, button="left"):
        self.calls.append(("click", x, y, clicks, button))

    def moveTo(self, x, y, duration=0):
        self.calls.append(("move", x, y))

    def write(self, text, interval=0):
        self.calls.append(("write", len(text)))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))

    def scroll(self, amount):
        self.calls.append(("scroll", amount))

    def screenshot(self):
        import PIL.Image
        return PIL.Image.new("RGB", self._size, (10, 10, 10))


@pytest.fixture()
def fake_desktop(monkeypatch):
    """poora desktop naka: frame + pag + ocr words."""
    import PIL.Image

    PIL_img = PIL.Image.new("RGB", (1280, 800), (250, 250, 250))

    monkeypatch.setattr(A, "guard", lambda: None)
    monkeypatch.setattr(A, "_foreground_app_name", lambda: "")
    monkeypatch.setattr(A, "_pyautogui", lambda: _pag[0])
    monkeypatch.setattr(A._E, "grab", lambda region=None: PIL_img.copy())
    monkeypatch.setattr(A, "ax_tree", list)
    _pag = [FakePag()]
    # OCR words (scaled coords me) — 'Login' button + 'Sign up' + 'Search'
    words = [
        {"w": "Login", "x": 100, "y": 40, "w_px": 80, "h_px": 20, "conf": 95},
        {"w": "Sign", "x": 300, "y": 300, "w_px": 40, "h_px": 20, "conf": 93},
        {"w": "up", "x": 342, "y": 300, "w_px": 25, "h_px": 20, "conf": 91},
        {"w": "Search", "x": 600, "y": 700, "w_px": 60, "h_px": 22, "conf": 90},
    ]
    monkeypatch.setattr(
        A._OCR, "analyze",
        lambda img: {"text": "Login Sign up Search", "words": words, "engine": "fake"},
    )
    return SimpleNamespace(pag=_pag[0], words=words, img=PIL_img)


# ---------------------------------------------------------------- FrameEngine
def test_frame_ttl_cache(monkeypatch):
    import PIL.Image
    calls = {"n": 0}

    def fake_grab(region=None):
        calls["n"] += 1
        return PIL.Image.new("RGB", (1280, 800), (calls["n"] % 3, 0, 0))

    monkeypatch.setattr(A._E, "grab", fake_grab)
    monkeypatch.setattr(A, "guard", lambda: None)
    A._E.invalidate()
    a = A._E.frame()          # grab 1
    b = A._E.frame()          # TTL ke andar -> cached, koi grab nahi
    assert a is b
    assert calls["n"] == 1
    time.sleep(0.02)
    A.CFG["frame_ttl_ms"] = 10
    try:
        time.sleep(0.02)
        c = A._E.frame()      # TTL guzar gaya -> naya grab
        assert c is not b
        assert calls["n"] == 2
    finally:
        A.CFG["frame_ttl_ms"] = 250


def test_frame_fresh_and_invalidate(monkeypatch):
    import PIL.Image
    calls = {"n": 0}

    def fake_grab(region=None):
        calls["n"] += 1
        return PIL.Image.new("RGB", (1280, 800), (calls["n"], 0, 0))

    monkeypatch.setattr(A._E, "grab", fake_grab)
    A._E.frame(fresh=True)
    A._E.frame()               # cached
    A._E.frame(fresh=True)     # forced
    assert calls["n"] == 2
    A._E.invalidate()
    A._E.frame()
    assert calls["n"] == 3


def test_act_invalidates_cache(monkeypatch, fake_desktop):
    import PIL.Image
    calls = {"n": 0}

    def fake_grab(region=None):
        calls["n"] += 1
        return PIL.Image.new("RGB", (1280, 800), (calls["n"] * 10, 0, 0))

    monkeypatch.setattr(A._E, "grab", fake_grab)
    A._E.frame()
    before = calls["n"]
    A.settle_ms_backup = A.CFG.get("settle_ms")
    A.CFG["settle_ms"] = 0
    try:
        img, msg = A.click(100, 50, no_look=True)
        assert img is None and "fast" in msg
        A._E.frame()  # act ne invalidate kiya tha -> naya grab
        assert calls["n"] > before
    finally:
        A.CFG["settle_ms"] = A.settle_ms_backup


# ---------------------------------------------------------------- fuzzy
def test_fuzzy_rank():
    ranked = A.fuzzy_rank("Logn", ["Login", "Logout", "Sign in"], limit=2)
    assert ranked[0][1] == "Login" and ranked[0][0] >= 60
    ranked = A.fuzzy_rank("chrome", ["chrome", "Chrome Canary", "notepad"], limit=3)
    assert ranked[0][1] == "chrome"


def test_fuzzy_substring_bonus():
    ranked = A.fuzzy_rank("login", ["catalogue", "login", "blog"], limit=3)
    # exact substring hone wala sab se upar
    assert ranked[0][1] == "login"


# ---------------------------------------------------------------- coercion
def test_coerce_args():
    def fn(x: int, y: int, button: str = "left", clicks: int = 1, no_look: bool = False):
        pass
    out = A.coerce_args(fn, ["640", "360", "right", "2", "true"])
    assert out == [640, 360, "right", 2, True]
    out = A.coerce_args(fn, ["10", "20"])
    assert out == [10, 20]


# ---------------------------------------------------------------- batch do
def test_do_batch(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    steps = [
        {"cmd": "click", "args": [100, 50], "no_look": True},
        {"cmd": "type", "args": ["hello"], "no_look": True},
        {"cmd": "key", "args": ["enter"]},
    ]
    img, msg = A.execute_steps(steps)
    lines = msg.splitlines()
    assert len(lines) == 3 and lines[0].startswith("1. click:")
    [c[0] for c in fake_desktop.pag.calls]
    assert "click" in str(fake_desktop.pag.calls)
    assert ("write", 5) in fake_desktop.pag.calls


def test_do_batch_unknown_step(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    img, msg = A.execute_steps([{"cmd": "sabotage"}])
    assert "unknown command" in msg


def test_do_json_parse():
    # bad input -> clean ValueError (GUI deps ki zaroorat nahi)
    for bad in ("not json {{{", '{"cmd":"click"}', "[]"):
        with pytest.raises(ValueError):
            A.do(bad)


# ---------------------------------------------------------------- smart find
def test_find_text_fuzzy_ocr(fake_desktop):
    img, msg = A.find_text("Logn")   # jaan-boojh kar galt imla
    assert "FOUND" in msg
    assert "OCR:" in msg and "Login" in msg


def test_click_text_ocr_fallback(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    A.CFG["settle_ms"] = 0
    img, msg = A.click_text("Sign")
    assert "clicked OCR word 'Sign'" in msg
    clicked = [c for c in fake_desktop.pag.calls if c[0] == "click"]
    assert clicked and clicked[0][1] == 320  # 300 + 40/2 word center


def test_click_text_not_found(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    A.CFG["settle_ms"] = 0
    img, msg = A.click_text("zyada_alag_cheez")
    assert "NOT FOUND" in msg


# ---------------------------------------------------------------- region parse
def test_parse_region():
    assert A._parse_region("10,20,300,200") == (10, 20, 300, 200)
    assert A._parse_region("bad") is None
    assert A._parse_region("1,2,3") is None


# ---------------------------------------------------------------- FastServer (pytest)
def test_fast_server_roundtrip(monkeypatch):
    port = 8792
    A.start_fast_server(port=port, quiet=True)
    time.sleep(0.15)
    try:
        resp = A.fast_send({"cmd": "__ping"}, port=port)
        assert resp["ok"] and resp["msg"] == "pong"
        ts = []
        for _ in range(30):
            t0 = time.perf_counter()
            A.fast_send({"cmd": "__ping"}, port=port)
            ts.append((time.perf_counter() - t0) * 1000)
        ts.sort()
        print(f"30x round-trip median: {ts[15]:.2f} ms")
        assert ts[15] < 300  # CI jitter margin; Windows localhost TCP is slower (~80-250 ms)
        resp = A.fast_send({"cmd": "nope"}, port=port)
        assert resp["ok"] is False
        # 'do' dispatch
        monkeypatch.setattr(A, "do", lambda s: (None, f"echo:{s}"))
        resp = A.fast_send({"cmd": "do", "args": ["[]"]}, port=port)
        assert resp["ok"] and resp["msg"].startswith("echo:")
    finally:
        A.fast_send({"cmd": "__shutdown"}, port=port)
        time.sleep(0.25)


# ---------------------------------------------------------------- MCP schema
def test_mcp_schema():
    sch = A._schema_for(A.click)
    assert sch["properties"]["x"]["type"] == "integer"
    assert sch["required"] == ["x", "y"]
    sch = A._schema_for(A.read_screen)
    # sab optional
    assert sch["required"] == []


def test_mcp_tool_entry():
    e = A._mcp_tool_entry("do")
    assert e["name"] == "do" and e["inputSchema"]["properties"]["steps"]["type"] == "string"


# ---------------------------------------------------------------- CLI guard paths
def test_run_cli_local_when_server_down(monkeypatch, fake_desktop, tmp_path):
    monkeypatch.setattr(A, "SHOT_DIR", tmp_path / "shots")
    monkeypatch.setattr(A, "fast_server_alive", lambda port=None, timeout=0.25: False)
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    A.CFG["settle_ms"] = 0
    rc = A.run_cli(["click", "100", "200"])
    assert rc == 0
    clicked = [c for c in fake_desktop.pag.calls if c[0] == "click"]
    assert clicked


def test_run_cli_unknown(monkeypatch, capsys):
    rc = A.run_cli(["sabotage_cmd"])
    assert rc == 1
    assert "unknown command" in capsys.readouterr().out


def test_require_confirm_fails_closed(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "_foreground_app_name", lambda: "powershell.exe")
    monkeypatch.setattr(A, "ask_approval", lambda q, timeout=0: (None, "approval x: timeout after 1s"))
    with pytest.raises(RuntimeError):
        A.click(10, 10, no_look=True)


def test_require_confirm_approved_runs(fake_desktop, monkeypatch):
    monkeypatch.setattr(A, "_foreground_app_name", lambda: "powershell.exe")
    monkeypatch.setattr(A, "ask_approval", lambda q, timeout=0: (None, "approval x: approved. answer=yes"))
    A.CFG["settle_ms"] = 0
    img, msg = A.click(10, 10, no_look=True)
    assert img is None and "fast" in msg


def test_do_tool_in_cli_names_registry():
    # 'do' khud CLI se chalta hai
    assert A.do.__name__ == "do"


# ---------------------------------------------------------------- v2.3: ephemeral / speed
def _wait_until(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def test_encode_img_jpeg_and_png():
    import PIL.Image
    img = PIL.Image.new("RGB", (32, 32), (1, 2, 3))
    data, mime = A.encode_img(img)
    assert mime == "image/jpeg" and data[:2] == b"\xff\xd8"
    A.CFG["image_format"] = "png"
    try:
        data, mime = A.encode_img(img)
        assert mime == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        A.CFG["image_format"] = "jpeg"


def test_ephemeral_shot_single_file(monkeypatch, tmp_path):
    import PIL.Image
    monkeypatch.setattr(A, "SHOT_DIR", tmp_path / "shots")
    p1 = A._save_shot(PIL.Image.new("RGB", (64, 48), (255, 0, 0)))
    p2 = A._save_shot(PIL.Image.new("RGB", (64, 48), (0, 255, 0)))
    assert p1 and p2 and p1.name == p2.name
    assert len(list((tmp_path / "shots").glob("last.*"))) == 1
    # TTL sweeper deletes old files
    old = tmp_path / "shots" / "old.png"
    old.write_bytes(b"x")
    past = time.time() - 999
    os.utime(old, (past, past))
    A._sweep_shots()
    assert not old.exists()
    assert p2.exists()
    # explicit clean removes everything
    assert "cleaned" in A.clean_shots()
    assert list((tmp_path / "shots").glob("*")) == []


def test_save_shot_bytes_detects_jpeg(monkeypatch, tmp_path):
    import PIL.Image
    monkeypatch.setattr(A, "SHOT_DIR", tmp_path / "shots")
    data, _ = A.encode_img(PIL.Image.new("RGB", (8, 8)))
    path = A._save_shot_bytes(data)
    assert path is not None and path.suffix == ".jpg"


def test_capture_ring(monkeypatch):
    import PIL.Image
    n = {"i": 0}

    def fake_grab(region=None):
        n["i"] += 1
        return PIL.Image.new("RGB", (320, 200), (n["i"] % 255, 0, 0))

    monkeypatch.setattr(A._E, "grab", fake_grab)
    A._E.stop_ring()
    assert _wait_until(lambda: not A._E._ring_on)
    A._E._img = None
    assert A._E.start_ring()
    try:
        assert _wait_until(lambda: A._E._img is not None)
        img = A._E.frame()
        assert img is A._E._img
        assert n["i"] >= 1
    finally:
        A._E.stop_ring()
    assert _wait_until(lambda: not A._E._ring_on)


def test_capture_ring_idles_out(monkeypatch):
    import PIL.Image
    monkeypatch.setattr(A._E, "grab", lambda region=None: PIL.Image.new("RGB", (64, 48)))
    monkeypatch.setattr(A._E, "_grab_fast", lambda: (None, False))  # isolate idle logic from DXGI hardware
    A._E.stop_ring()
    assert _wait_until(lambda: not A._E._ring_on)
    monkeypatch.setitem(A.CFG, "capture_idle_s", 0.05)
    try:
        assert A._E.start_ring()
        assert _wait_until(lambda: not A._E._ring_on)
    finally:
        A._E.stop_ring()


def test_changed_regions():
    import PIL.Image
    saved = A._prev[0]
    try:
        A._prev[0] = A._E.thumb(PIL.Image.new("RGB", (1280, 800), (0, 0, 0)))
        regs = A._E.changed_regions(PIL.Image.new("RGB", (1280, 800), (255, 255, 255)))
        assert regs and all(r[2] > 0 and r[3] > 0 for r in regs)
        white = PIL.Image.new("RGB", (1280, 800), (255, 255, 255))
        A._prev[0] = A._E.thumb(white)
        assert A._E.changed_regions(white) == []
    finally:
        A._prev[0] = saved


@pytest.mark.skipif(not A._OCR._win_ok(), reason="Windows OCR (winsdk) not available")
def test_windows_ocr():
    import PIL.Image
    import PIL.ImageDraw
    import PIL.ImageFont
    img = PIL.Image.new("RGB", (600, 200), "white")
    d = PIL.ImageDraw.Draw(img)
    try:
        font = PIL.ImageFont.truetype("arial.ttf", 40)
    except Exception:
        font = PIL.ImageFont.load_default()
    d.text((20, 60), "HELLO WORLD 123", fill="black", font=font)
    words = A._OCR._win_words(img)
    text = " ".join(w["w"] for w in words).upper()
    assert "HELLO" in text and "123" in text
    assert all(w["w_px"] > 0 and w["h_px"] > 0 for w in words)


def test_grab_fast_never_raises():
    # DXGI is optional: unsupported GPU/driver must degrade, never crash
    out = A._E._grab_fast()
    assert isinstance(out, tuple) and len(out) == 2
    img, tried = out
    assert img is None or img.width > 0
    assert isinstance(tried, bool)


def test_cdp_roundtrip():
    import json as _json
    import socket as _socket
    import threading
    ws_mod = pytest.importorskip("websockets.sync.server")

    seen = {}

    def handler(conn):
        for raw in conn:
            req = _json.loads(raw)
            seen["method"] = req["method"]
            conn.send(_json.dumps({"id": req["id"], "result": {"result": {"value": "pong"}}}))

    sock = _socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ws_mod.serve(handler, "127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    A._cdp_close()
    try:
        A._cdp_connect(url=f"ws://127.0.0.1:{port}")
        res = A._cdp_call("Runtime.evaluate", {"expression": "1"})
        assert res["result"]["value"] == "pong"
        assert seen["method"] == "Runtime.evaluate"
    finally:
        A._cdp_close()
        server.shutdown()


# ---------------------------------------------------------------- v2.3: MCP resources / progress
def test_mcp_resources(monkeypatch, capsys):
    import io
    monkeypatch.setattr(A._E, "start_ring", lambda: False)
    monkeypatch.setattr(A, "fast_server_alive", lambda port=None, timeout=0.25: True)
    A._LAST_SHOT.update(data=b"\xff\xd8fake", mime="image/jpeg")
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}},
        {"jsonrpc": "2.0", "id": 2, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": A.SCREENSHOT_URI}},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "agentseeai://nope"}},
    ]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\n"))
    A.run_mcp()
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert "resources" in out[0]["result"]["capabilities"]
    assert "BODY-GUIDE.md" in out[0]["result"]["instructions"]
    assert out[1]["result"]["resources"][0]["uri"] == A.SCREENSHOT_URI
    assert out[2]["result"]["contents"][0]["blob"]
    assert "error" in out[3]


def test_progress_notifications(capsys):
    A._progress("tok", 1, 2, "step")
    note = json.loads(capsys.readouterr().out.strip())
    assert note["method"] == "notifications/progress"
    assert note["params"]["progressToken"] == "tok" and note["params"]["progress"] == 1


def test_execute_steps_reports_progress(monkeypatch):
    import PIL.Image
    monkeypatch.setattr(A, "guard", lambda: None)
    monkeypatch.setattr(A, "guard_look", lambda: None)
    monkeypatch.setitem(A.CLI_NAMES, "fake_step", lambda: (PIL.Image.new("RGB", (8, 8)), "ok"))
    calls = []
    img, msg = A.execute_steps([{"cmd": "fake_step"}, {"cmd": "fake_step"}],
                               progress=lambda v, t, m=None: calls.append((v, t, m)))
    assert calls == [(1, 2, "fake_step"), (2, 2, "fake_step")]
    assert "1. fake_step: ok" in msg


# ---------------------------------------------------------------- v2.3: leases / trace
def test_leases(monkeypatch, tmp_path):
    monkeypatch.setattr(A, "LEASES_FILE", tmp_path / "leases.json")
    img, msg = A.lease("agent-a", ttl=60)
    assert "agent-a" in msg
    img, msg = A.lease("agent-b", ttl=60)
    assert "LEASE BUSY" in msg
    img, msg = A.lease_release("agent-b")
    assert "not your lease" in msg
    img, msg = A.lease_release("agent-a")
    assert "released" in msg
    img, msg = A.lease("agent-b", ttl=60)
    assert "agent-b" in msg
    # expiry frees it
    data = A._leases_read()
    data["input"]["expires"] = time.time() - 1
    A._leases_write(data)
    img, msg = A.lease("agent-c", ttl=60)
    assert "agent-c" in msg
    A.lease_release("agent-c")


def test_act_blocks_on_foreign_lease(fake_desktop, monkeypatch, tmp_path):
    monkeypatch.setattr(A, "LEASES_FILE", tmp_path / "leases.json")
    monkeypatch.delenv("AGENTSEEAI_OWNER", raising=False)
    A._leases_write({"input": {"owner": "other-agent", "expires": time.time() + 60, "pid": 1}})
    with pytest.raises(RuntimeError):
        A.click(10, 10, no_look=True)
    A._leases_write({"input": {"owner": "local", "expires": time.time() + 60, "pid": 1}})
    A.CFG["settle_ms"] = 0
    img, msg = A.click(10, 10, no_look=True)
    assert img is None and "fast" in msg
    A._leases_write({})


def test_trace(monkeypatch, tmp_path, capsys):
    events = tmp_path / "events.jsonl"
    monkeypatch.setattr(A, "EVENTS_PATH", events)
    A._event_append({"t": time.time(), "action": "click", "changed": 4.2})
    A._event_append({"t": time.time(), "approval": "abc", "question": "Allow?"})
    img, msg = A.trace()
    assert "click" in msg and "approval abc" in msg


# ---------------------------------------------------------------- v2.3: SendInput
@pytest.mark.skipif(A.sys.platform != "win32", reason="Windows SendInput only")
def test_sendinput_structs_and_dispatch(monkeypatch):
    s = A._si_structs()
    assert s["ctypes"].sizeof(s["INPUT"]) in (28, 40)
    calls = []
    monkeypatch.setattr(s["user32"], "SendInput", lambda n, arr, size: calls.append((n, size)) or n)
    monkeypatch.setitem(A.CFG, "input_backend", "sendinput")
    A._si_click(100, 200)
    # 1 move + (down, up) for one click
    assert len(calls) == 3 and all(c[1] == s["ctypes"].sizeof(s["INPUT"]) for c in calls)
    calls.clear()
    A._si_key("ctrl+s")
    assert len(calls) == 1 and calls[0][0] == 4  # 2 keys x (press + release)
    monkeypatch.setitem(A.CFG, "input_backend", "auto")



def test_event_log_rotation(monkeypatch, tmp_path):
    events = tmp_path / "events.jsonl"
    monkeypatch.setattr(A, "EVENTS_PATH", events)
    monkeypatch.setitem(A.CFG, "events_max_bytes", 50)
    for i in range(20):
        A._event_append({"i": i})
    assert events.exists()
    assert events.with_suffix(".jsonl.1").exists()
    assert events.stat().st_size < 100


# ---------------------------------------------------------------- v2.3: control core
def test_element_ids_and_click(fake_desktop, monkeypatch):
    from types import SimpleNamespace
    node = SimpleNamespace(
        id="button:TestBtn:10:20:100:30", role="button", name="TestBtn", value="",
        bounds=(10, 20, 100, 30), enabled=True, focused=False, selected=False,
    )
    monkeypatch.setattr(A, "ax_tree", lambda: [node])
    A.CFG["settle_ms"] = 0
    A._E.invalidate()
    A._E.frame(fresh=True)  # fresh 1280x800 fake, stale ring state clear
    img, msg = A.elements()
    eid = A._eid_for(node.id)
    assert eid in msg
    img, msg = A.click_element(eid)
    clicked = [c for c in fake_desktop.pag.calls if c[0] == "click"]
    assert clicked and clicked[-1] == ("click", 60, 35, 1, "left"), (clicked, A._E._out, A._E._mon_bounds)
    img, msg = A.click_element("e999999")
    assert "NOT FOUND" in msg


def test_control_tools_registered():
    assert "click_element" in A.CLI_NAMES and "uia" in A.CLI_NAMES
    assert "click_element" in A._MCP_TOOLS and "uia" in A._MCP_TOOLS


def test_burst_ram_only(fake_desktop):
    A.CFG["settle_ms"] = 0
    img, msg = A.burst(0.05, max_frames=5)
    assert "burst" in msg and "disk" in msg


def test_window_action_not_found(fake_desktop):
    img, msg = A.window_action("zz_no_such_window_zz_123")
    assert "NOT FOUND" in msg or "error" in msg


# ---------------------------------------------------------------- review fixes (regressions)
def test_log_action_redacts_sensitive_results(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "_session_log", [])
    monkeypatch.setattr(A, "EVENTS_PATH", tmp_path / "events.jsonl")
    A.log_action("clip_get", {}, "clipboard: super_secret_password")
    assert A._session_log[-1]["result"] == "[redacted]"
    A.log_action("click", {"args": [10, 20]}, "done. screen changed 1%")
    assert "changed 1%" in A._session_log[-1]["result"]


def test_ax_tree_caches_empty_tree(monkeypatch):
    calls = {"n": 0}

    def fake_walk():
        calls["n"] += 1
        return []

    monkeypatch.setattr(A, "_ax_walk", fake_walk)
    A.AX_TTL[0] = 0.0
    A.CFG["ax_ttl_ms"] = 5000
    try:
        assert A.ax_tree() == []
        assert A.ax_tree() == []
        assert calls["n"] == 1
    finally:
        A.AX_TTL[0] = 0.0


def test_multimonitor_scaling(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(A._E, "_mon_bounds", (1920, 0, 1920, 1080))
    monkeypatch.setattr(A._E, "_out", [1280, 720])
    monkeypatch.setattr(A, "_pyautogui", lambda: SimpleNamespace(size=lambda: (3840, 1080),
                                                                  position=lambda: SimpleNamespace(x=2500, y=300)))
    assert A._real_to_scaled(2500, 300) == (387, 200)
    assert A._real_to_scaled(1920, 0) == (0, 0)
    assert A.to_screen(387, 200) == (2500, 300)
    node = SimpleNamespace(bounds=(2500, 300, 100, 40))
    assert A._ax_center_scaled(node) == (420, 213)
    scaled = A._ax_scaled_nodes([node])
    assert scaled[0].bounds == (387, 200, 66, 27)
    _, msg = A.cursor_position()
    assert "@(387,200)" in msg
    A._E._mon_bounds = (0, 0, 1280, 800)


def test_mcp_bad_params_do_not_crash(monkeypatch, capsys):
    import io
    monkeypatch.setattr(A._E, "start_ring", lambda: False)
    monkeypatch.setattr(A, "fast_server_alive", lambda port=None, timeout=0.25: True)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": "bad"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": [1, 2]},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": 42},
    ]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\n"))
    A.run_mcp()
    out = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(out) == 3
    assert out[0]["result"]["protocolVersion"] == "2026-07-28"
    assert "error" in out[2]


def test_viewer_bad_token_and_content_length():
    import urllib.error
    import urllib.request
    os.environ["AGENTSEEAI_TOKEN"] = "tok123"
    A.TOKEN = "tok123"
    A.PORT = 8898
    srv = A.start_viewer()
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen("http://127.0.0.1:8898/?t=%C3%A9")
        assert e.value.code == 403
        req = urllib.request.Request(
            "http://127.0.0.1:8898/answer?t=tok123", data=b"{}",
            headers={"Origin": "http://127.0.0.1:8898", "Content-Length": "not-a-number"}, method="POST",
        )
        assert urllib.request.urlopen(req).read() == b"ok"
    finally:
        srv.shutdown()
        srv.server_close()


def test_fast_dispatch_jpeg(monkeypatch):
    import base64 as _b64

    import PIL.Image
    monkeypatch.setattr(A, "guard_look", lambda: None)
    monkeypatch.setattr(A._E, "frame", lambda fresh=False: PIL.Image.new("RGB", (8, 8)))
    resp = A._fast_dispatch({"cmd": "screenshot", "args": [], "want_img": True})
    assert resp["ok"] and resp["img_mime"] == "image/jpeg"
    assert _b64.b64decode(resp["img_b64"])[:2] == b"\xff\xd8"


def test_run_cli_only_strips_leading_local(monkeypatch, fake_desktop, tmp_path):
    monkeypatch.setattr(A, "SHOT_DIR", tmp_path / "shots")
    monkeypatch.setattr(A, "fast_server_alive", lambda port=None, timeout=0.25: False)
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    A.CFG["settle_ms"] = 0
    assert A.run_cli(["--local", "type", "--local"]) == 0
    assert ("write", 7) in fake_desktop.pag.calls


def test_status_redacts_token(fake_desktop):
    _, msg = A.status()
    assert A.TOKEN not in msg
    assert "redacted" in msg


def test_allowlist_fails_closed_when_unknown(monkeypatch):
    monkeypatch.setattr(A, "_foreground_app_name", lambda: "")
    A.CFG["allowlist"] = ["notepad.exe"]
    try:
        assert A.check_app_allowed() is False
    finally:
        A.CFG["allowlist"] = []


def test_uia_empty_query(fake_desktop):
    _, msg = A.uia_action("")
    expected = "empty query" if A.sys.platform == "win32" else "Windows-only"
    assert expected in msg


def test_file_lock_mutual_exclusion(tmp_path):
    import threading
    lockfile = tmp_path / "leases.json"
    hits = []
    def worker():
        with A._file_lock(lockfile, timeout=3.0):
            hits.append(1)
            time.sleep(0.02)
            hits.append(2)
    ts = [threading.Thread(target=worker) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert hits == [1, 2, 1, 2, 1, 2]


@pytest.mark.skipif(not A._OCR._win_ok(), reason="Windows OCR not available")
def test_windows_ocr_inside_running_loop():
    import asyncio

    import PIL.Image
    async def caller():
        return A._OCR._win_words(PIL.Image.new("RGB", (60, 30), "white"))
    assert isinstance(asyncio.run(caller()), list)


# ---------------------------------------------------------------- optional OpenAI driver
def test_agent_driver_sends_image_and_blocks_bad_action(monkeypatch, tmp_path):
    pytest.importorskip("openai")
    import importlib.util
    from types import SimpleNamespace
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("agentseeai_agent", root / "agentseeai_agent.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    shot = tmp_path / "last.jpg"
    shot.write_bytes(b"\xff\xd8fakejpeg")
    img = mod._image_message(str(shot))
    assert img and img["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert mod._image_message(str(tmp_path / "missing.jpg")) is None

    calls = []
    monkeypatch.setattr(mod, "run_cli", lambda *a: calls.append(a) or ("screenshot: " + str(shot) if a == ("shot",) else "ok"))
    decisions = iter([
        '{"action": "click", "args": [10, 20], "done": false}',
        '{"action": "shell", "args": ["evil"], "done": false}',
        '{"action": null, "done": true}',
    ])
    seen = []

    class FakeChat:
        def create(self, model, messages, temperature):
            seen.append(messages[-1])
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(decisions)))])

    monkeypatch.setattr(mod, "OpenAI", lambda **kw: SimpleNamespace(chat=SimpleNamespace(completions=FakeChat())))
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(sys, "argv", ["agentseeai_agent.py", "--task", "test"])
    mod.main()
    assert ("click", "10", "20") in calls
    assert ("shell", "evil") not in calls
    assert any(isinstance(m["content"], list) and len(m["content"]) == 2 for m in seen)


def test_soak_ring_actions_shots_and_logs(fake_desktop, monkeypatch, tmp_path):
    """Short deterministic soak: ring + actions + ephemeral shots + event rotation."""
    import PIL.Image
    monkeypatch.setattr(A, "SHOT_DIR", tmp_path / "shots")
    monkeypatch.setattr(A, "EVENTS_PATH", tmp_path / "events.jsonl")
    monkeypatch.setattr(A, "_session_log", [])
    monkeypatch.setattr(A, "_action_times", [])
    monkeypatch.setattr(A, "check_rate_limit", lambda: None)
    monkeypatch.setattr(A._E, "grab", lambda region=None: PIL.Image.new("RGB", (320, 200), (10, 20, 30)))
    monkeypatch.setitem(A.CFG, "events_max_bytes", 1000)
    monkeypatch.setitem(A.CFG, "settle_ms", 0)
    A._E._img = None
    A._E.start_ring()
    try:
        assert _wait_until(lambda: A._E._img is not None)
        for _ in range(10):
            img, msg = A.click(10, 10, no_look=True)
            A.log_action("click", {}, msg, changed=0.0)
            A._save_shot(img or A._E.frame())
        for _ in range(10):
            assert A._E.frame() is not None
        shots = list((tmp_path / "shots").glob("last.*"))
        assert len(shots) == 1
        assert (tmp_path / "events.jsonl").exists()
    finally:
        A._E.stop_ring()
    assert _wait_until(lambda: not A._E._ring_on)
