# Changelog

## [2.4.1] - 2026-12-27

### Fixed (full line-by-line review)
- Clipboard, OCR and typed text results no longer leak into action logs
- Win32 foreground-app detection sets proper ctypes handle types (no 64-bit truncation)
- Allowlist fails closed when the foreground app cannot be identified
- Windows OCR works when called inside an existing asyncio event loop
- MCP `initialize`/`tools/call`/`resources/read` survive non-object `params`
- Multi-monitor coordinate mapping uses the captured monitor bounds (AX, tree, cursor)
- macOS `focus` escapes AppleScript strings; macOS AX walk has a depth cap
- Cross-process file locks for leases and approvals (no lost approvals or double claims)
- Fast-server actions return configured JPEG instead of PNG (~19x faster encode)
- Viewer rejects non-ASCII tokens with 403 and bad Content-Length safely
- `status` redacts the viewer token; `trace` exposed over MCP
- `ax_tree` caches empty results; `doctor`/`status` no longer walk AX twice
- CLI strips only leading `--local` (text `"--local"` is typeable)
- Optional CDP port is remembered for reconnect; `uia` rejects empty queries
- Docker VNC bound to localhost only (no passwordless public VNC)
- mypy passes with zero errors; CI enforces ruff + mypy

### Changed
- 56 headless tests
- Optional OpenAI driver (`agentseeai_agent.py`) sends the actual screenshot image to vision models and restricts model-chosen actions to a whitelist

## [2.4.0] - 2026-12-27

### Added
- `BODY-GUIDE.md`: brain-body co-design manual for any AI model
- Optional SendInput backend (`input_backend: sendinput` or `auto`) for low-latency Win32 input

### Fixed
- `test_capture_ring_idles_out` isolated from slow DXGI init on unsupported GPUs

### Changed
- 42 headless tests

## [2.3.0] - 2026-12-23

### Added
- Capture ring: one background thread keeps the latest frame; tools read it instantly
- JPEG delivery by default (much faster and smaller than PNG for AI images)
- Ephemeral screenshots: one file max, TTL auto-delete, private dir, `clean` command
- Element IDs (`e1`, `e2`, ...) and `click_element`
- Background UIA actions (`uia`): invoke / set_value / toggle / select / expand without focus steal
- `burst`: full-speed RAM-only capture with real fps
- `window` management: focus / minimize / maximize / restore / close / move / resize
- Browser channel over CDP: tabs, open, eval, text, click, type, screenshot
- Windows built-in OCR engine (auto-preferred when `winsdk` is present)
- Optional DXGI capture backend (dxcam) with automatic fallback
- MCP resources (`agentseeai://screenshot/latest`), progress notifications, and tool profiles (`full` / `minimal`)
- Multi-agent leases (`lease`, `lease_release`, `leases`) with TTL
- `trace` command and changed-region hints + action timing in every result
- Events log rotation
- Single-file exe build (PyInstaller) and release workflow

### Changed
- Windows window/app helpers use pygetwindow + ctypes (no pywin32 / psutil needed)
- 41 headless tests

## [2.2.0] - 2026-11-21

### Fixed (audit pass)
- open_app: no more `cmd /c start` (a name with `&` could run a second command)
- zoom: crash when capture failed (`pag` was undefined)
- pixel/zoom: no longer corrupt the monitor bounds used by click coordinate mapping
- MCP server: a non-object JSON line no longer crashes the process
- CLI: numeric-looking text (`type 123`) stays a string instead of crashing
- require_confirm: fails closed on timeout or denial (was fail-open)
- approvals: shared across processes via `~/.agentseeai_approvals.json`, Approve/Deny buttons in the viewer
- fast server: actions no longer hold the frame lock (viewer keeps streaming during an approval)
- Windows foreground app detection and window list without pywin32 (ctypes + pygetwindow)
- Dockerfile/entrypoint now match the package layout
- batch `do`: a failed step is reported as an error, not success
- screenshot: change % now updates after each look
- `tree`: coordinates are in screenshot space, same as click
- memory: session log capped, approvals pruned, events read as a tail
- packaging: removed unused deps (mcp, pynput), fixed `all` extra on every platform, ruff config updated
- docs: README/setup commands match the real package

## [2.1.0] - 2026-11-21

### Fixed (from code review)
- Multi-monitor: to_screen now uses captured monitor bounds/offset (was primary-screen only)
- Corner abort threshold 50px -> 10px (fewer false aborts on edge clicks)
- guard() no longer runs rate-limit/mouse-pause in read-only ops (screenshot/wait/find no longer blocked)
- Rate limiter now thread-safe (lock)
- Fast server dispatch serialized with _lock (mss thread safety)
- RapidOCR: handle non-tuple return + fallback to tesseract on failure
- find_element: best-match ranking, enabled-only, no id/coordinate matching
- type_text: clipboard save/restore + settle delay (race fix)
- log_action: redact params for sensitive actions (passwords not logged); events now record changed%
- Accessibility tree: removed noisy pane/window/image roles
- Change detection: larger thumbnail (160x90) and lower threshold (0.5%)

## [2.0.0] - 2026-11-21
## [0.1.0] - 2026-10-31

### Added
- 29 tools: screenshot, click, move, drag, scroll, hscroll, type_text, key, hold_key, mouse_down, mouse_up, cursor_position, wait_change, wait_for_text, zoom, record, read_screen, find_text, click_text, elements, windows, focus, open_app, clip_get, clip_set, screens, set_screen, status, ask_approval
- MCP stdio server (works with Claude Code, Cursor, Codex, Gemini CLI)
- CLI twin for every tool plus mcp/view/events/doctor commands
- Live viewer at localhost:8765 (MJPEG stream, STOP/Resume, Approve/Deny)
- Safety: mouse-corner failsafe, human-takeover pause, ~/.agentseeai_stop hard stop, app allow/denylist, rate limit, action log
- OCR cache by frame hash
- DPI awareness on Windows
- RLock on shared state
- Cross-OS key aliases (cmd/ctrl/win/super)
- Windows UIA (uiautomation), Linux AT-SPI, macOS AX support
- Docker sandbox (optional)
- GitHub Actions CI (Ubuntu/Xvfb + Windows/macOS smoke)
- 20 pytest tests

### Security
- hmac.compare_digest token check
- Origin check on POST requests
- POST for stop/resume/answer (not GET)