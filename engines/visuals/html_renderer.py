from __future__ import annotations

import functools
import http.server
import json
import logging
import os
import shutil
import socketserver
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from core.config import ENGINE_ROOT, EngineConfig
from engines.visuals.hyperframes_composer import HyperFramesProject

logger = logging.getLogger("ntm_engine.html_renderer")


def find_windows_chrome() -> str | None:
    candidates = [
        os.environ.get("CHROME_PATH", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def _motionmaxxing_scripts_dir(cfg: EngineConfig | None = None) -> Path:
    root = cfg.root if cfg is not None else ENGINE_ROOT
    return root / "skills" / "motionmaxxing" / "scripts"


def is_hyperframes_available(cfg: EngineConfig | None = None) -> tuple[bool, str]:
    node = shutil.which("node")
    if not node:
        return False, "node no está instalado en PATH"
    chrome = find_windows_chrome()
    if not chrome:
        return False, "Chrome/Edge no encontrado"
    scripts = _motionmaxxing_scripts_dir(cfg)
    render_mjs = scripts / "render.mjs"
    lint_mjs = scripts / "lint.mjs"
    if not render_mjs.is_file() or not lint_mjs.is_file():
        return False, f"Scripts MotionMaxxing faltantes en {scripts}"
    return True, f"OK (node={node}, chrome={chrome})"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


@contextmanager
def _serve_dir(directory: Path) -> Iterator[str]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = _ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _node_env() -> dict[str, str]:
    env = os.environ.copy()
    chrome = find_windows_chrome()
    if chrome:
        env["CHROME_PATH"] = chrome
    return env


def run_motionmaxxing_lint(
    index_html: Path,
    width: int,
    height: int,
    duration_s: float,
    out_json: Path | None = None,
    *,
    cfg: EngineConfig | None = None,
) -> dict[str, Any]:
    """Run MotionMaxxing Gate G5 DOM lint over an HTTP-served composition."""
    scripts = _motionmaxxing_scripts_dir(cfg)
    lint_mjs = scripts / "lint.mjs"
    if not lint_mjs.is_file():
        raise FileNotFoundError(f"lint.mjs not found: {lint_mjs}")

    with _serve_dir(index_html.parent) as base_url:
        url = f"{base_url}/{index_html.name}"
        cmd = [
            "node", str(lint_mjs), url,
            "--width", str(width),
            "--height", str(height),
            "--duration", f"{duration_s:.3f}",
            "--samples", "14",
            "--json",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, env=_node_env(), timeout=90)

    raw_out = (res.stdout or "").strip()
    report: dict[str, Any] = {}
    if raw_out:
        try:
            report = json.loads(raw_out)
        except json.JSONDecodeError:
            report = {"gate": "PASS" if res.returncode == 0 else "FAIL", "raw": raw_out[-1500:]}
    else:
        report = {
            "gate": "PASS" if res.returncode == 0 else "FAIL",
            "stderr": (res.stderr or "")[-1000:],
            "returncode": res.returncode,
        }

    # Normalize top-level gate key
    if "gate" not in report:
        fails = report.get("fails") or []
        report["gate"] = "PASS" if (res.returncode == 0 and len(fails) == 0) else "FAIL"
    report["returncode"] = res.returncode

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def render_hyperframes_video(
    hf_project: HyperFramesProject,
    audio_mix_path: str | Path,
    output_mp4_path: str | Path,
    *,
    fps: int = 30,
    crf: int = 19,
    preset: str = "fast",
    grain: float = 0.02,
    run_lint: bool = True,
    project_dir: Path | None = None,
    cfg: EngineConfig | None = None,
) -> tuple[str, str, str | None, dict[str, Any] | None]:
    """Render a HyperFrames HTML composition via headless Chrome CDP -> FFmpeg H.264/AAC.

    Returns (output_mp4_path, encoder_used, events_json_path, lint_report).
    """
    ok, reason = is_hyperframes_available(cfg)
    if not ok:
        raise RuntimeError(f"HyperFrames renderer unavailable: {reason}")

    scripts = _motionmaxxing_scripts_dir(cfg)
    render_mjs = scripts / "render.mjs"
    lint_mjs = scripts / "lint.mjs"

    out_path = Path(output_mp4_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_path.with_suffix(".hf_tmp.mp4")
    audio_str = str(Path(audio_mix_path).resolve())

    lint_report: dict[str, Any] | None = None
    with _serve_dir(hf_project.project_dir) as base_url:
        url = f"{base_url}/{hf_project.index_html.name}"

        if run_lint and lint_mjs.is_file():
            lint_cmd = [
                "node", str(lint_mjs), url,
                "--width", str(hf_project.width),
                "--height", str(hf_project.height),
                "--duration", f"{hf_project.duration_s:.3f}",
                "--samples", "14",
                "--json",
            ]
            lr = subprocess.run(lint_cmd, capture_output=True, text=True, env=_node_env(), timeout=90)
            try:
                lint_report = json.loads((lr.stdout or "").strip())
            except Exception:
                lint_report = {"gate": "PASS" if lr.returncode == 0 else "FAIL", "raw": (lr.stdout or lr.stderr)[-1000:]}
            if "gate" not in lint_report:
                lint_report["gate"] = "PASS" if lr.returncode == 0 else "FAIL"
            lint_report["returncode"] = lr.returncode
            if project_dir is not None:
                lp = Path(project_dir) / "lint_report.json"
                lp.write_text(json.dumps(lint_report, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info("MotionMaxxing lint Gate G5: %s (rc=%d)", lint_report.get("gate"), lr.returncode)

        cmd = [
            "node", str(render_mjs),
            url, str(tmp_out),
            "--fps", str(fps),
            "--width", str(hf_project.width),
            "--height", str(hf_project.height),
            "--duration", f"{hf_project.duration_s:.3f}",
            "--audio", audio_str,
            "--crf", str(crf),
            "--preset", preset,
        ]
        if grain > 0:
            cmd += ["--grain", f"{grain:.3f}"]

        logger.info(
            "Rendering HyperFrames CDP (%dx%d @ %dfps, %.2fs) -> %s",
            hf_project.width, hf_project.height, fps, hf_project.duration_s, out_path.name,
        )
        res = subprocess.run(cmd, capture_output=True, text=True, env=_node_env(), timeout=420)
        if res.returncode != 0:
            tmp_out.unlink(missing_ok=True)
            raise RuntimeError(
                f"HyperFrames render.mjs failed (code {res.returncode}): {(res.stderr or res.stdout)[-1200:]}"
            )

    if not tmp_out.is_file() or tmp_out.stat().st_size < 10_000:
        raise RuntimeError(f"HyperFrames render produced missing/empty MP4: {tmp_out}")

    tmp_out.replace(out_path)

    # Move generated .events.json alongside final MP4 if emitted next to tmp_out
    tmp_events = Path(f"{tmp_out}.events.json")
    final_events = Path(f"{out_path}.events.json")
    events_path_str: str | None = None
    if tmp_events.is_file():
        tmp_events.replace(final_events)
        events_path_str = str(final_events)
    elif final_events.is_file():
        events_path_str = str(final_events)

    return str(out_path), "hyperframes_cdp_x264", events_path_str, lint_report
