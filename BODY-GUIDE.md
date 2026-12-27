# agentseeai — Body Guide for AI Agents

> This file is the contract between ANY brain (Claude, GPT, Gemini, Qwen, local model)
> and the agentseeai body. The body does not think. The brain does not need to know
> Windows APIs. Together they get full 100/100 desktop control.

## 1. The loop (one step at a time)

```
look  ->  decide ONE action  ->  act  ->  read result (changed %, regions, ms)  ->  repeat
```

- Call `screenshot` (or `tree` for exact elements) **once per decision**.
- Never guess coordinates from an old frame after an action: every action returns a fresh frame.
- If `changed 0.0%` or `NO visible effect`, the action did not land. Re-look and try another strategy (element ID / `uia` / focus window first).

## 2. Tool selection (fastest reliable path wins)

| Goal | First try | Fallback |
|---|---|---|
| Click a named button | `tree` -> `click_element("e12")` | `click_text("Submit")` (AX, then OCR) |
| Click an icon / canvas / game | `find_image("button.png")` -> `click x y` | `zoom x y` then look yourself |
| Read exact UI text/labels | `tree` (accessibility, exact strings) | `read_screen` (OCR) |
| Read a document / article on screen | `read_screen x y w h` (region OCR) | `screenshot` and read the image |
| Set a text field without stealing focus | `uia "Field name" set_value "text"` | `focus` -> `click_element` -> `type_text` |
| Press a button without stealing focus | `uia "Button name" invoke` | `click_element` |
| Type a password / long / Unicode text | `type_text` (uses clipboard automatically) | `clip_set` + `key ctrl+v` |
| Wait for a page/app to load | `wait_for_text("Loading...")` inverted, or `wait_change` | `wait 3` |
| Open an app | `open_app("notepad")` (adaptive wait) | `focus` by title |
| Control a browser tab | `browser_tabs` -> `browser_open/click/type/eval/text` | desktop `click_element` |
| Move/resize/close a window | `window("Title", "maximize"/"move", ...)` | `focus` + `key alt+space` |
| Record what happened | `burst 1.0` (RAM only) or `trace 30` | `record 3` |

## 3. Coordinates (the #1 source of mistakes)

- All screenshot/click coordinates are in **scaled image pixels** (max width 1280), NOT monitor pixels.
- `tree` prints short IDs (`e1`, `e2`, ...) and scaled center coords. Prefer `click_element("e12")` — zero coordinate math.
- Never mix coordinates from a 1920x1080 screenshot with `click()`; rescale or re-look.
- On multi-monitor, call `screens` then `set_screen 2` before looking.

## 4. Speed rules

- `agentseeai serve` once -> every CLI call forwards to the warm process.
- `capture_ring` keeps the latest frame in RAM: looks are instant, no Python startup.
- Use `do` to chain actions with `"no_look": true` and take ONE look at the end:
  `agentseeai do '[{"cmd":"click","args":[100,50],"no_look":true},{"cmd":"type","args":["hi"],"no_look":true}]'`
- Never call OCR on full screen repeatedly; use `read_screen x y w h` or `tree` first.
- `burst` captures at full speed into RAM only — zero disk, real fps.
- Every result includes `ms` timing. If a step is slow, prefer AX over OCR and `no_look` chains.

## 5. Privacy / disk rules

- Screenshots are **ephemeral**: at most one file (`last.jpg`), auto-deleted on TTL
  (`shot_ttl_s`, default 120s), overwritten on the next screenshot, private folder.
- MCP image content is inline memory (or `image_delivery: "resource"`).
- `agentseeai clean` deletes all temporary screenshots immediately.
- Logs rotate (5 MB). Desktop actions and approvals are audit-recorded; typed text,
  clipboard contents and OCR results are redacted from logs.

## 6. Safety contract (human stays in control)

- Mouse into any screen corner = instant abort.
- Human moves mouse = pause + must re-look.
- `~/.agentseeai_stop` = hard stop. Viewer STOP button writes it; Resume deletes it.
- `require_confirm` apps (powershell, cmd, terminal, sudo) require a human Approve;
  timeout or deny = blocked (fail closed).
- `allowlist` / `denylist` + `max_actions_per_minute` in `~/.agentseeai.json`.
- With multiple agents: `lease("my-agent")` claims input; others wait or use `uia`.
- Never bypass a denial. Ask the human when blocked.

## 7. Failure recovery recipe

1. `NO visible effect` -> `tree` (fresh IDs) -> `focus` window -> `click_element` -> re-check.
2. `NOT FOUND` in `click_text` -> `read_screen` region -> `zoom` -> `find_image`.
3. `LEASE BUSY` -> wait, or `lease_release`, or retry later.
4. `Emergency stop` / `Mouse in screen corner` -> stop acting, tell the human.
5. `Rate limit` -> wait until next minute; use `do` batches instead of many calls.
6. `browser error` -> launch Chrome/Edge with `--remote-debugging-port=9222`.
7. Unsupported (UAC secure desktop, lock screen, anti-cheat, DRM, raw-input games)
   -> report honestly to the human; do not fake success.

## 8. MCP profile for token-limited brains

Set `"tool_profile": "minimal"` (or `AGENTSEEAI_TOOL_PROFILE=minimal`) to expose
9 core tools instead of the full set: screenshot, click, type_text, key, wait_change,
find_text, click_text, status, do. Combine complex actions in `do`.

## 9. What NOT to expect

- agentseeai has no reasoning inside. You are the brain; it is the eyes and hands.
- It cannot control secure desktop / UAC prompts / anti-cheat input / DRM frames.
- Elevated windows need agentseeai running elevated (Administrator).
- macOS/Linux native capture varies by display server (X11 well supported; Wayland needs portal).
