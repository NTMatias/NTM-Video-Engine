from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from core.config import EngineConfig

logger = logging.getLogger("ntm_engine.visuals.app_capture")

# Win32 constants
PW_RENDERFULLCONTENT = 0x00000002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DIB_RGB_COLORS = 0
BI_RGB = 0
SRCCOPY = 0x00CC0020
SPI_GETWORKAREA = 0x0030
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SM_CXSCREEN = 0
SM_CYSCREEN = 1

_DPI_INITIALIZED = False


def enable_dpi_awareness() -> None:
    """Activate per-monitor DPI awareness once on Windows."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return
    try:
        shcore = ctypes.windll.shcore
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    _DPI_INITIALIZED = True


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


def _configure_win32_apis() -> tuple[Any, Any, Any] | None:
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    dwmapi = getattr(ctypes.windll, "dwmapi", None)

    enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc_t, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.SystemParametersInfoW.argtypes = [
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    user32.SystemParametersInfoW.restype = wintypes.BOOL

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BITMAPINFO),
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    if dwmapi is not None:
        dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    return user32, gdi32, dwmapi


_WIN32_ENUM_PROC = (
    ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    if sys.platform == "win32"
    else None
)


def _get_window_rects(hwnd: int, user32: Any, dwmapi: Any) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Return (window_rect, extended_frame_rect) as (left, top, right, bottom)."""
    win_rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(win_rect))
    wr = (int(win_rect.left), int(win_rect.top), int(win_rect.right), int(win_rect.bottom))

    if dwmapi is not None:
        ext_rect = wintypes.RECT()
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(ext_rect),
            ctypes.sizeof(ext_rect),
        )
        if hr == 0:
            er = (int(ext_rect.left), int(ext_rect.top), int(ext_rect.right), int(ext_rect.bottom))
            if er[2] > er[0] and er[3] > er[1]:
                return wr, er
    return wr, wr


def find_largest_hwnd_for_pid(pid: int) -> int | None:
    """Return the visible top-level HWND with the largest area belonging to pid."""
    apis = _configure_win32_apis()
    if apis is None or _WIN32_ENUM_PROC is None:
        return None
    user32, _, dwmapi = apis
    best_hwnd: int | None = None
    best_area = 0

    def callback(hwnd: int, _lparam: int) -> bool:
        nonlocal best_hwnd, best_area
        if not user32.IsWindowVisible(hwnd):
            return True
        proc_id = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if int(proc_id.value) != int(pid):
            return True
        _, er = _get_window_rects(hwnd, user32, dwmapi)
        w = er[2] - er[0]
        h = er[3] - er[1]
        if w < 120 or h < 80:
            return True
        area = w * h
        if area > best_area:
            best_area = area
            best_hwnd = int(hwnd)
        return True

    user32.EnumWindows(_WIN32_ENUM_PROC(callback), 0)
    return best_hwnd


def grab_hwnd_rgb(hwnd: int) -> np.ndarray | None:
    """Capture an HWND's real pixels via PrintWindow(PW_RENDERFULLCONTENT) and crop DWM shadow bounds."""
    apis = _configure_win32_apis()
    if apis is None:
        return None
    user32, gdi32, dwmapi = apis

    wr, er = _get_window_rects(hwnd, user32, dwmapi)
    win_w = wr[2] - wr[0]
    win_h = wr[3] - wr[1]
    if win_w <= 0 or win_h <= 0:
        return None

    hdc_win = None
    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_win = user32.GetWindowDC(hwnd)
        if not hdc_win:
            return None
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        if not hdc_mem:
            return None
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, win_w, win_h)
        if not hbmp:
            return None
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)

        ok = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
        if not ok:
            # Fallback flag 0 if PW_RENDERFULLCONTENT fails
            ok = user32.PrintWindow(hwnd, hdc_mem, 0)
        if not ok:
            return None

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = win_w
        bmi.bmiHeader.biHeight = -win_h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        buf_len = win_w * win_h * 4
        buf = ctypes.create_string_buffer(buf_len)
        rows = gdi32.GetDIBits(hdc_mem, hbmp, 0, win_h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if rows == 0:
            return None

        bgra = np.frombuffer(buf, dtype=np.uint8).reshape((win_h, win_w, 4))
        rgb = bgra[:, :, [2, 1, 0]].copy()

        # Crop invisible DWM shadow border if extended frame bounds sit inside window rect
        cl = max(0, min(win_w - 1, er[0] - wr[0]))
        ct = max(0, min(win_h - 1, er[1] - wr[1]))
        cr = max(cl + 1, min(win_w, er[2] - wr[0]))
        cb = max(ct + 1, min(win_h, er[3] - wr[1]))
        if (cr - cl) >= 120 and (cb - ct) >= 80:
            rgb = rgb[ct:cb, cl:cr, :].copy()
        return rgb
    except Exception as exc:
        logger.debug("grab_hwnd_rgb failed for hwnd=%s: %s", hwnd, exc)
        return None
    finally:
        if hdc_mem and old_obj:
            try:
                gdi32.SelectObject(hdc_mem, old_obj)
            except Exception:
                pass
        if hbmp:
            try:
                gdi32.DeleteObject(hbmp)
            except Exception:
                pass
        if hdc_mem:
            try:
                gdi32.DeleteDC(hdc_mem)
            except Exception:
                pass
        if hdc_win:
            try:
                user32.ReleaseDC(hwnd, hdc_win)
            except Exception:
                pass


def image_frame_stats(arr: np.ndarray) -> tuple[float, float]:
    """Return (mean, std) luminance statistics across RGB channels."""
    arr_f = arr.astype(np.float32)
    return float(arr_f.mean()), float(arr_f.std())


def is_valid_capture(arr: np.ndarray | None, min_mean: float = 5.0, min_std: float = 8.0) -> bool:
    if arr is None or arr.size == 0 or arr.ndim != 3:
        return False
    mean_v, std_v = image_frame_stats(arr)
    return mean_v > min_mean and std_v > min_std


def is_valid_png(png_path: Path, min_mean: float = 5.0, min_std: float = 8.0) -> bool:
    if not png_path.is_file() or png_path.stat().st_size < 1024:
        return False
    try:
        with Image.open(png_path) as im:
            rgb = np.asarray(im.convert("RGB"))
        return is_valid_capture(rgb, min_mean=min_mean, min_std=min_std)
    except Exception:
        return False


def probe_video_file(mp4_path: Path) -> dict[str, Any] | None:
    """Validate an MP4 file using ffprobe and return basic stream metadata."""
    if not mp4_path.is_file() or mp4_path.stat().st_size < 4096:
        return None
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"size": mp4_path.stat().st_size}
    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,codec_name,r_frame_rate,nb_frames:format=duration,size",
        "-of", "json",
        str(mp4_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            return None
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        fmt = data.get("format") or {}
        if not streams:
            return None
        dur = float(fmt.get("duration") or 0.0)
        if dur <= 0.1:
            return None
        st = streams[0]
        return {
            "width": int(st.get("width") or 0),
            "height": int(st.get("height") or 0),
            "codec": str(st.get("codec_name") or ""),
            "r_frame_rate": str(st.get("r_frame_rate") or ""),
            "nb_frames": st.get("nb_frames"),
            "duration": dur,
            "size": int(fmt.get("size") or mp4_path.stat().st_size),
        }
    except Exception:
        return None


def _launch_app(exe_path: Path) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["ICED_BACKEND"] = "tiny-skia"
    return subprocess.Popen(
        [str(exe_path)],
        cwd=str(exe_path.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _kill_process_cleanly(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3.0)
    except Exception:
        pass
    # Safety fallback on Windows to clear any lingering process tree
    if sys.platform == "win32":
        try:
            if proc.poll() is None:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
        except Exception:
            pass


def _fit_window_on_screen(hwnd: int) -> bool:
    """Ensure hwnd sits completely inside the desktop work area so PrintWindow never clips off-screen.

    On smaller displays (e.g. 1024x768) iced/tiny-skia windows that spill past the right/bottom
    edge leave pure white unrendered L-shaped borders in PrintWindow captures.
    """
    apis = _configure_win32_apis()
    if apis is None:
        return False
    user32, _, dwmapi = apis
    wr, er = _get_window_rects(hwnd, user32, dwmapi)

    work = wintypes.RECT()
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(work), 0):
        wa_l, wa_t, wa_r, wa_b = int(work.left), int(work.top), int(work.right), int(work.bottom)
    else:
        wa_l, wa_t = 0, 0
        wa_r = int(user32.GetSystemMetrics(SM_CXSCREEN))
        wa_b = int(user32.GetSystemMetrics(SM_CYSCREEN))

    if wa_r <= wa_l or wa_b <= wa_t:
        return False

    # Already fully visible inside the work area — leave natural dimensions alone
    if er[0] >= wa_l and er[1] >= wa_t and er[2] <= wa_r and er[3] <= wa_b:
        return False

    # Compute exact invisible DWM shadow margins so visible frame aligns flush to the work area
    pad_l = max(0, er[0] - wr[0])
    pad_t = max(0, er[1] - wr[1])
    pad_r = max(0, wr[2] - er[2])
    pad_b = max(0, wr[3] - er[3])

    cur_w = er[2] - er[0]
    cur_h = er[3] - er[1]
    avail_w = wa_r - wa_l
    avail_h = wa_b - wa_t

    vis_w = min(cur_w, avail_w)
    vis_h = min(cur_h, avail_h)
    vis_l = wa_l + max(0, (avail_w - vis_w) // 2)
    vis_t = wa_t + max(0, (avail_h - vis_h) // 2)

    target_x = vis_l - pad_l
    target_y = vis_t - pad_t
    target_w = vis_w + pad_l + pad_r
    target_h = vis_h + pad_t + pad_b

    user32.SetWindowPos(
        hwnd,
        0,
        int(target_x),
        int(target_y),
        int(target_w),
        int(target_h),
        SWP_NOZORDER | SWP_NOACTIVATE,
    )
    return True


def _wait_for_ready_hwnd(
    proc: subprocess.Popen[bytes],
    wait_s: float,
    max_window_wait_s: float = 8.0,
) -> tuple[int | None, np.ndarray | None]:
    """Wait for the app window to appear, fit on-screen, settle wait_s, and return (hwnd, first_valid_rgb)."""
    deadline = time.perf_counter() + max(wait_s, max_window_wait_s)
    hwnd: int | None = None
    while time.perf_counter() < deadline:
        if proc.poll() is not None:
            return None, None
        hwnd = find_largest_hwnd_for_pid(proc.pid)
        if hwnd is not None:
            break
        time.sleep(0.15)

    if hwnd is None:
        return None, None

    # Fit window inside desktop work area BEFORE waiting/capturing so tiny-skia paints full frame
    _fit_window_on_screen(hwnd)

    # Allow app UI initialization / FFmpeg GPU probe to finish
    if wait_s > 0:
        time.sleep(wait_s)

    # Re-resolve & re-fit in case window resized during splash/init
    for _ in range(8):
        if proc.poll() is not None:
            return None, None
        latest = find_largest_hwnd_for_pid(proc.pid)
        if latest is not None:
            hwnd = latest
        if _fit_window_on_screen(hwnd):
            time.sleep(0.35)
        frame = grab_hwnd_rgb(hwnd)
        if is_valid_capture(frame):
            return hwnd, frame
        time.sleep(0.5)

    return hwnd, None


def _default_wait_for_app(app_key: str, requested_wait_s: float) -> float:
    if app_key.lower() in ("streamlite", "clipcut") and requested_wait_s < 4.0:
        return 4.2
    return requested_wait_s


def capture_app_screenshot(
    app_key: str,
    exe_path: str | Path,
    out_png: Path,
    wait_s: float = 3.2,
) -> Path | None:
    """Launch app with ICED_BACKEND=tiny-skia, capture a real PrintWindow PNG, validate, and close."""
    enable_dpi_awareness()
    exe = Path(exe_path)
    if not exe.is_file():
        logger.warning("Executable not found for %s: %s", app_key, exe)
        return None

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    effective_wait = _default_wait_for_app(app_key, wait_s)

    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = _launch_app(exe)
        hwnd, frame = _wait_for_ready_hwnd(proc, wait_s=effective_wait)
        if hwnd is None or frame is None:
            logger.warning("Failed to capture valid screenshot for %s (hwnd=%s)", app_key, hwnd)
            return None

        mean_v, std_v = image_frame_stats(frame)
        tmp_png = out_png.with_suffix(".tmp.png")
        Image.fromarray(frame, mode="RGB").save(tmp_png, format="PNG")
        tmp_png.replace(out_png)
        logger.info(
            "Captured real screenshot for %s: %s (%dx%d, mean=%.2f, std=%.2f)",
            app_key,
            out_png.name,
            frame.shape[1],
            frame.shape[0],
            mean_v,
            std_v,
        )
        return out_png
    except Exception as exc:
        logger.warning("capture_app_screenshot error for %s: %s", app_key, exc)
        return None
    finally:
        _kill_process_cleanly(proc)


def capture_app_demo_video(
    app_key: str,
    exe_path: str | Path,
    out_mp4: Path,
    duration_s: float = 5.0,
    fps: int = 12,
    wait_s: float = 3.2,
) -> Path | None:
    """Capture consecutive real PrintWindow frames into an H.264 MP4 demo clip."""
    enable_dpi_awareness()
    exe = Path(exe_path)
    if not exe.is_file():
        logger.warning("Executable not found for %s: %s", app_key, exe)
        return None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        logger.warning("ffmpeg not found in PATH; cannot record demo for %s", app_key)
        return None

    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = out_mp4.with_suffix(".tmp.mp4")

    effective_wait = _default_wait_for_app(app_key, wait_s)
    fps = max(1, int(fps))
    duration_s = max(1.0, float(duration_s))
    total_frames = max(1, int(round(duration_s * fps)))
    frame_interval = 1.0 / fps

    proc: subprocess.Popen[bytes] | None = None
    ff_proc: subprocess.Popen[bytes] | None = None
    try:
        proc = _launch_app(exe)
        hwnd, first_frame = _wait_for_ready_hwnd(proc, wait_s=effective_wait)
        if hwnd is None or first_frame is None:
            logger.warning("Failed to get ready window for demo capture of %s", app_key)
            return None

        src_h, src_w = first_frame.shape[:2]
        # Ensure even width/height for libx264 yuv420p
        enc_w = src_w if src_w % 2 == 0 else src_w - 1
        enc_h = src_h if src_h % 2 == 0 else src_h - 1
        if enc_w < 64 or enc_h < 64:
            return None

        def _fit_frame(arr: np.ndarray) -> np.ndarray:
            if arr.shape[1] == enc_w and arr.shape[0] == enc_h:
                return np.ascontiguousarray(arr, dtype=np.uint8)
            img = Image.fromarray(arr, mode="RGB").resize((enc_w, enc_h), Image.Resampling.BILINEAR)
            return np.ascontiguousarray(np.asarray(img, dtype=np.uint8))

        last_valid = _fit_frame(first_frame)

        cmd = [
            ffmpeg,
            "-y",
            "-loglevel", "error",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-pix_fmt", "rgb24",
            "-s", f"{enc_w}x{enc_h}",
            "-r", str(fps),
            "-i", "-",
            "-an",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(tmp_mp4),
        ]
        ff_proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert ff_proc.stdin is not None

        t_start = time.perf_counter()
        valid_captured = 0
        repeated_frames = 0

        for idx in range(total_frames):
            if idx == 0:
                frame_out = last_valid
                valid_captured += 1
            else:
                latest_hwnd = find_largest_hwnd_for_pid(proc.pid)
                if latest_hwnd is not None:
                    hwnd = latest_hwnd
                raw = grab_hwnd_rgb(hwnd)
                if is_valid_capture(raw):
                    last_valid = _fit_frame(raw)  # type: ignore[arg-type]
                    valid_captured += 1
                else:
                    repeated_frames += 1
                frame_out = last_valid

            ff_proc.stdin.write(frame_out.tobytes())

            # Pace loop to match real wall-clock FPS so live UI animation progresses naturally
            target_t = t_start + (idx + 1) * frame_interval
            sleep_s = target_t - time.perf_counter()
            if sleep_s > 0.002:
                time.sleep(sleep_s)

        ff_proc.stdin.close()
        stderr_bytes = ff_proc.stderr.read() if ff_proc.stderr else b""
        ret = ff_proc.wait(timeout=30)
        if ret != 0:
            logger.warning(
                "ffmpeg failed for %s demo (rc=%s): %s",
                app_key,
                ret,
                stderr_bytes.decode("utf-8", errors="ignore").strip()[:300],
            )
            if tmp_mp4.is_file():
                tmp_mp4.unlink(missing_ok=True)
            return None

        meta = probe_video_file(tmp_mp4)
        if meta is None:
            logger.warning("Generated demo MP4 failed ffprobe validation for %s", app_key)
            tmp_mp4.unlink(missing_ok=True)
            return None

        tmp_mp4.replace(out_mp4)
        logger.info(
            "Captured real demo video for %s: %s (%dx%d, %.2fs, %d fps, valid=%d/%d, repeated=%d)",
            app_key,
            out_mp4.name,
            meta.get("width", enc_w),
            meta.get("height", enc_h),
            meta.get("duration", duration_s),
            fps,
            valid_captured,
            total_frames,
            repeated_frames,
        )
        return out_mp4
    except Exception as exc:
        logger.warning("capture_app_demo_video error for %s: %s", app_key, exc)
        if tmp_mp4.is_file():
            try:
                tmp_mp4.unlink(missing_ok=True)
            except Exception:
                pass
        return None
    finally:
        if ff_proc is not None and ff_proc.poll() is None:
            try:
                if ff_proc.stdin and not ff_proc.stdin.closed:
                    ff_proc.stdin.close()
            except Exception:
                pass
            try:
                ff_proc.kill()
                ff_proc.wait(timeout=3.0)
            except Exception:
                pass
        _kill_process_cleanly(proc)


def ensure_app_media(
    cfg: EngineConfig,
    app_key: str,
    force: bool = False,
    demo_duration_s: float | None = None,
    demo_fps: int | None = None,
) -> tuple[list[Path], list[Path]]:
    """Ensure real screenshots and demo MP4 clips exist for app_key (or ecosystem).

    Reuses existing valid assets when force=False.
    """
    key = (app_key or "").strip().lower()
    if key == "video_engine":
        ve_dir = cfg.screenshots_dir / "video_engine"
        ve_shots = [p for p in sorted(ve_dir.glob("*.png")) if is_valid_png(p)] if ve_dir.is_dir() else []
        return ve_shots, []
    if key == "ecosystem":
        all_shots: list[Path] = []
        all_demos: list[Path] = []
        for sub_key in ("safetune", "streamlite", "clipcut"):
            shots, demos = ensure_app_media(
                cfg,
                sub_key,
                force=force,
                demo_duration_s=demo_duration_s,
                demo_fps=demo_fps,
            )
            all_shots.extend(shots)
            all_demos.extend(demos)
        return all_shots, all_demos

    shot_dir = cfg.screenshots_dir / key
    demo_dir = cfg.demos_dir / key
    shot_dir.mkdir(parents=True, exist_ok=True)
    demo_dir.mkdir(parents=True, exist_ok=True)

    existing_shots = (
        [] if force else [p for p in sorted(shot_dir.glob("*.png")) if is_valid_png(p)]
    )
    existing_demos = (
        [] if force else [p for p in sorted(demo_dir.glob("*.mp4")) if probe_video_file(p) is not None]
    )

    app_info = cfg.apps.get(key) or {}
    exe_str = str(app_info.get("exe_path") or "").strip()
    if not exe_str:
        return existing_shots, existing_demos

    exe_path = Path(exe_str)
    if not existing_shots:
        shot_out = shot_dir / f"{key}_main.png"
        captured = capture_app_screenshot(key, exe_path, shot_out)
        if captured is not None:
            existing_shots = [captured]

    if not existing_demos:
        vis_cfg = cfg.raw.get("visuals", {}) if isinstance(cfg.raw, dict) else {}
        dur = float(demo_duration_s if demo_duration_s is not None else vis_cfg.get("demo_duration_s", 4.5))
        fps_v = int(demo_fps if demo_fps is not None else vis_cfg.get("demo_fps", 12))
        demo_out = demo_dir / f"{key}_demo.mp4"
        recorded = capture_app_demo_video(key, exe_path, demo_out, duration_s=dur, fps=fps_v)
        if recorded is not None:
            existing_demos = [recorded]

    return existing_shots, existing_demos


__all__ = [
    "capture_app_demo_video",
    "capture_app_screenshot",
    "enable_dpi_awareness",
    "ensure_app_media",
    "find_largest_hwnd_for_pid",
    "grab_hwnd_rgb",
    "image_frame_stats",
    "is_valid_capture",
    "is_valid_png",
    "probe_video_file",
]
