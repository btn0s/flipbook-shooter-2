#!/opt/homebrew/opt/python@3.14/bin/python3.14
import base64
import os
import shutil
import subprocess
import time
from playwright.sync_api import sync_playwright

OUT_DIR = os.path.abspath("playtest_out")
FRAMES_DIR = os.path.join(OUT_DIR, "_frames")
FINAL_MP4 = os.path.abspath("playtest_recording.mp4")
KEYFRAME_SHEET = os.path.abspath("playtest_keyframes.png")
URL = "http://127.0.0.1:5388/range.html"


def wait_ms(page, ms):
    """Pump Playwright's event loop so CDP screencast frames stream at full FPS."""
    page.wait_for_timeout(int(ms))


def smooth_look(page, total_dx, total_dy, duration_ms, steps=24):
    """Smooth ease-in-out mouse look via pointer-locked movementX/Y."""
    dt_ms = max(8, int(duration_ms / steps))
    prev_e = 0.0
    for i in range(1, steps + 1):
        t = i / steps
        e = t * t * (3.0 - 2.0 * t)
        de = e - prev_e
        prev_e = e
        dx = total_dx * de
        dy = total_dy * de
        page.evaluate(
            "([dx, dy]) => window.dispatchEvent(new MouseEvent('mousemove', { movementX: dx, movementY: dy, bubbles: true }))",
            [dx, dy],
        )
        wait_ms(page, dt_ms)


def tap_fire(page, hold_ms=110):
    """Hold trigger across multiple animation frames so semi-auto/pump/bolt shots always fire."""
    page.mouse.down(button="left")
    wait_ms(page, hold_ms)
    page.mouse.up(button="left")


def wait_weapon_ready(page, expected_substr=None, timeout_s=20.0):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        info = page.evaluate(
            """() => ({
                ready: document.getElementById('agDot')?.classList.contains('ready') || false,
                meta: document.getElementById('agMeta')?.textContent || ''
            })"""
        )
        if info["ready"] and (not expected_substr or expected_substr.lower() in info["meta"].lower()):
            return info["meta"]
        wait_ms(page, 60)
    return None


def main():
    if os.path.exists(FRAMES_DIR):
        shutil.rmtree(FRAMES_DIR)
    os.makedirs(FRAMES_DIR, exist_ok=True)

    headless = os.environ.get("HEADLESS", "1") != "0"
    captured_frames = []  # list of (filepath, timestamp_s)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=headless,
            args=[
                "--enable-unsafe-webgpu",
                "--use-angle=metal",
                "--enable-features=Vulkan,WebGPU",
                "--ignore-gpu-blocklist",
                "--autoplay-policy=no-user-gesture-required",
                "--window-size=1280,760",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            device_scale_factor=1,
        )
        page = context.new_page()
        console_errors = []
        http_404s = []
        page.on("pageerror", lambda err: console_errors.append(str(err)))
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda res: http_404s.append(f"{res.status} {res.url}") if res.status >= 400 else None)

        page.goto(URL, wait_until="domcontentloaded")
        meta = wait_weapon_ready(page, "M4A1", timeout_s=25.0)
        err_visible = page.evaluate("() => document.getElementById('errorBanner')?.classList.contains('visible') || false")
        err_body = page.evaluate("() => document.getElementById('errorBody')?.textContent || ''")
        print(f"HEADLESS={headless} META='{meta}' ERROR_VISIBLE={err_visible} ERR='{err_body}'", flush=True)
        if err_visible:
            raise RuntimeError(f"WebGPU error banner shown: {err_body}")

        # Click canvas to engage pointer lock and dismiss the lock overlay
        page.mouse.click(640, 360)
        wait_ms(page, 180)
        locked = page.evaluate("() => document.pointerLockElement === document.getElementById('gpuCanvas')")
        print(f"POINTER_LOCKED={locked}", flush=True)
        if not locked:
            page.evaluate("() => document.getElementById('lockPrompt')?.classList.add('hidden')")

        # Start CDP screencast right before action begins
        cdp = context.new_cdp_session(page)
        frame_idx = 0

        def on_frame(event):
            nonlocal frame_idx
            sid = event["sessionId"]
            try:
                cdp.send("Page.screencastFrameAck", {"sessionId": sid})
            except Exception:
                return
            frame_idx += 1
            fpath = os.path.join(FRAMES_DIR, f"f_{frame_idx:05d}.jpg")
            with open(fpath, "wb") as fh:
                fh.write(base64.b64decode(event["data"]))
            ts = event.get("metadata", {}).get("timestamp") or time.time()
            captured_frames.append((fpath, float(ts)))

        cdp.on("Page.screencastFrame", on_frame)
        cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": 92,
                "maxWidth": 1280,
                "maxHeight": 720,
                "everyNthFrame": 1,
            },
        )
        wait_ms(page, 250)

        # 0. Clean Equip raise of 1: M4 AI (MW2019 Restyled)
        page.keyboard.press("KeyX")  # holster
        wait_ms(page, 380)
        page.keyboard.press("KeyX")  # equip
        wait_ms(page, 850)

        # 1. M4A1 MW (AI): Idle breathing + smooth range sweep
        smooth_look(page, -110, -14, 650, steps=20)
        smooth_look(page, 220, 10, 850, steps=26)
        smooth_look(page, -110, 4, 650, steps=20)
        wait_ms(page, 220)

        # 2. Hipfire burst on center steel target + strafe-fire
        page.mouse.down(button="left")
        wait_ms(page, 520)
        page.mouse.up(button="left")
        wait_ms(page, 280)

        page.keyboard.down("KeyD")
        page.mouse.down(button="left")
        wait_ms(page, 480)
        page.mouse.up(button="left")
        page.keyboard.up("KeyD")
        wait_ms(page, 220)

        # 3. Aim Down Sights (ADS) + controlled bursts on center & left steel targets
        page.keyboard.down("KeyA")
        wait_ms(page, 460)
        page.keyboard.up("KeyA")
        page.mouse.down(button="right")
        wait_ms(page, 420)
        page.mouse.down(button="left")
        wait_ms(page, 420)
        page.mouse.up(button="left")
        smooth_look(page, -120, 4, 420, steps=16)
        page.mouse.down(button="left")
        wait_ms(page, 400)
        page.mouse.up(button="left")
        page.mouse.up(button="right")
        smooth_look(page, 120, -4, 420, steps=16)
        wait_ms(page, 260)

        # 4. Reload (Diagonal MW2019 Mag Out -> Mag Seat -> Centered Bolt Slap)
        page.keyboard.press("KeyR")
        wait_ms(page, 1650)

        # 5. Inspect Mag (Hero M4 tilt + STANAG mag check)
        page.keyboard.press("KeyI")
        wait_ms(page, 1550)

        # 6. Locomotion: Walk -> Sprint -> Tac-Sprint -> Crouch + Q/E Lean peek
        page.keyboard.down("KeyW")
        wait_ms(page, 480)
        page.keyboard.press("ShiftLeft")  # Sprint
        wait_ms(page, 620)
        page.keyboard.press("ShiftLeft")  # Tac-Sprint (vertical 1-hand)
        wait_ms(page, 820)
        page.keyboard.up("KeyW")
        wait_ms(page, 250)

        page.keyboard.press("KeyC")  # Crouch
        wait_ms(page, 320)
        page.keyboard.down("KeyE")   # Lean right
        wait_ms(page, 520)
        page.keyboard.up("KeyE")
        page.keyboard.down("KeyQ")   # Lean left
        wait_ms(page, 520)
        page.keyboard.up("KeyQ")
        page.keyboard.press("KeyC")  # Stand back up
        wait_ms(page, 320)

        # 7. Switch to 4: M870 Shotgun -> heavy hipfire + ADS buckshot blasts!
        page.keyboard.press("Digit4")
        wait_ms(page, 200)
        wait_weapon_ready(page, "M870", timeout_s=15.0)
        wait_ms(page, 700)
        tap_fire(page, 110)          # Hipfire 12-gauge blast + pump!
        wait_ms(page, 950)
        page.mouse.down(button="right")
        wait_ms(page, 420)
        tap_fire(page, 110)          # ADS 12-gauge blast + red shell ejection!
        wait_ms(page, 950)
        page.mouse.up(button="right")
        wait_ms(page, 320)

        # 8. Switch to 5: AWM .338 Sniper -> 2-stage optical scope zoom + shot!
        page.keyboard.press("Digit5")
        wait_ms(page, 200)
        wait_weapon_ready(page, "AWM", timeout_s=15.0)
        wait_ms(page, 750)
        page.mouse.down(button="right")
        wait_ms(page, 650)           # Watch 2-stage raise -> optical 4x scope snap-in!
        smooth_look(page, -40, 8, 500, steps=18)
        tap_fire(page, 120)          # Fire .338 Lapua through optical scope!
        wait_ms(page, 950)
        page.mouse.up(button="right")
        smooth_look(page, 40, -8, 350, steps=12)
        wait_ms(page, 400)

        # 9. Switch to 6: USP .45 Sidearm -> crisp hipfire + ADS double-tap
        page.keyboard.press("Digit6")
        wait_ms(page, 200)
        wait_weapon_ready(page, "USP", timeout_s=15.0)
        wait_ms(page, 650)
        tap_fire(page, 95)
        wait_ms(page, 240)
        tap_fire(page, 95)
        wait_ms(page, 300)
        page.mouse.down(button="right")
        wait_ms(page, 360)
        tap_fire(page, 95)
        wait_ms(page, 240)
        tap_fire(page, 95)
        wait_ms(page, 360)
        page.mouse.up(button="right")
        wait_ms(page, 350)

        # 10. Return to 1: M4 AI for clean hero ending pose
        page.keyboard.press("Digit1")
        wait_ms(page, 200)
        wait_weapon_ready(page, "M4A1", timeout_s=15.0)
        wait_ms(page, 850)

        try:
            cdp.send("Page.stopScreencast")
        except Exception:
            pass
        wait_ms(page, 120)
        context.close()
        browser.close()

    print(f"CAPTURED_FRAMES={len(captured_frames)} CONSOLE_ERRORS={len(console_errors)}", flush=True)
    if http_404s:
        print("HTTP_404S:", http_404s[:6], flush=True)
    if console_errors:
        print("ERRORS:", console_errors[:5], flush=True)
    if len(captured_frames) < 20:
        raise RuntimeError(f"Too few screencast frames captured ({len(captured_frames)})")

    # Write ffmpeg concat demuxer file using true wall-clock frame intervals
    concat_path = os.path.join(OUT_DIR, "frames.txt")
    with open(concat_path, "w") as fh:
        for i, (fpath, ts) in enumerate(captured_frames):
            if i + 1 < len(captured_frames):
                dt = max(0.008, min(0.35, captured_frames[i + 1][1] - ts))
            else:
                dt = 0.033
            fh.write(f"file '{fpath}'\n")
            fh.write(f"duration {dt:.6f}\n")
        fh.write(f"file '{captured_frames[-1][0]}'\n")

    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_path,
            "-vf", "fps=30,scale=1280:720:flags=lanczos",
            "-c:v", "libx264", "-preset", "fast", "-crf", "17",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            FINAL_MP4,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    dur = float(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", FINAL_MP4],
            text=True,
        ).strip()
    )

    # Extract 4x3 (12-frame) keyframe contact sheet across the full playtest for visual QA
    fps_sample = 12.0 / max(dur, 1.0)
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", FINAL_MP4,
            "-vf", f"fps={fps_sample:.5f},scale=426:240,tile=4x3",
            "-frames:v", "1", KEYFRAME_SHEET,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    sz_mb = os.path.getsize(FINAL_MP4) / (1024 * 1024)
    avg_fps = len(captured_frames) / max(dur, 0.1)
    print(f"PLAYTEST_MP4_OK path={FINAL_MP4} duration={dur:.1f}s size={sz_mb:.2f}MB src_fps={avg_fps:.1f}", flush=True)


if __name__ == "__main__":
    main()
