from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from core.config import EngineConfig

logger = logging.getLogger("ntm_engine.social_publisher")

BRAND_INFO: dict[str, str] = {
    "name": "NTM Soft",
    "handle": "@ntmsoft",
    "github_org": "https://github.com/NTMatias",
    "logo_path": "brand/ntm_soft/logo_ntm_soft.png",
    "banner_path": "brand/ntm_soft/banner_youtube_ntm_soft.png",
}

YOUTUBE_UPLOAD_SCOPE = ["https://www.googleapis.com/auth/youtube.upload"]
TIKTOK_API_BASE = "https://open.tiktokapis.com"
IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"
IG_UPLOAD_BASE = "https://rupload.facebook.com/ig-api-upload/v21.0"

_APP_PACK_SPECS: dict[str, dict[str, Any]] = {
    "clipcut": {
        "display_name": "ClipCut",
        "repo_url": "https://github.com/NTMatias/clipcut",
        "youtube_title": "¿Discord te rechazó el clip? Arréglalo en 1 clic con ClipCut #Shorts",
        "youtube_description": (
            "¿Cansado de que Discord o WhatsApp te rechacen videos por pesar demasiado?\n\n"
            "ClipCut es una app GRATIS, open source y sin marcas de agua para Windows (escrita en Rust) "
            "que comprime y recorta tus clips directo en tu PC, sin subir archivos a ninguna web.\n\n"
            "✅ Presets listos: Discord (<10 MB), WhatsApp (<25 MB) y GIF HD\n"
            "✅ Convierte cualquier clip a vertical 9:16 o cuadrado 1:1\n"
            "✅ Control de velocidad (0.5x–2x) y audio\n"
            "✅ Recorte sin pérdida cuando el formato lo permite\n"
            "✅ 100% local (usa FFmpeg en tu Windows)\n\n"
            "Descárgalo gratis en GitHub:\n"
            "https://github.com/NTMatias/clipcut\n\n"
            "Más apps ultraligeras en NTM Soft (@ntmsoft):\n"
            "https://github.com/NTMatias\n\n"
            "#ClipCut #Discord #Windows #OpenSource #Rust #EdicionDeVideo #NTMSoft #Shorts"
        ),
        "youtube_tags": [
            "clipcut",
            "discord 10mb",
            "comprimir video gratis",
            "windows",
            "open source",
            "rust",
            "ffmpeg",
            "ntm soft",
            "shorts",
        ],
        "tiktok_caption": (
            "¿Discord te rechazó el clip por pesado? 😩 Arréglalo en 1 clic directo en tu PC "
            "sin subir nada a ninguna web. Gratis, sin marca de agua y open source. "
            "Link en el perfil (@ntmsoft) 🔗 #ClipCut #Discord #Windows #PCGaming #OpenSource #TechES #NTMSoft"
        ),
        "instagram_caption": (
            "¿Discord o WhatsApp te rechazaron el video por pesar demasiado? 😩\n\n"
            "Con ClipCut (gratis y open source para Windows) lo arreglas en segundos directo en tu PC:\n"
            "• Presets Discord (<10 MB) y WhatsApp (<25 MB)\n"
            "• Pasa cualquier clip a 9:16 para Reels/TikTok\n"
            "• Velocidad 0.5x–2x y exportación GIF HD\n"
            "• Sin anuncios ni marcas de agua\n\n"
            "Descárgalo gratis en el enlace de nuestra bio (github.com/NTMatias/clipcut) y guárdalo para tu próximo clip 🚀\n\n"
            "#ClipCut #Windows #OpenSource #Discord #EdicionDeVideo #TechTips #NTMSoft"
        ),
        "pinned_comment": (
            "Descarga oficial GRATIS y open source aquí 👉 https://github.com/NTMatias/clipcut "
            "(Solo Windows + FFmpeg). ¿Qué otra función te gustaría que agreguemos?"
        ),
    },
    "safetune": {
        "display_name": "SafeTune",
        "repo_url": "https://github.com/NTMatias/safetune",
        "youtube_title": "Optimiza Windows SIN miedo a romper nada | SafeTune (Gratis) #Shorts",
        "youtube_description": (
            "¿Tu Windows está lento y lleno de anuncios, pero te da miedo usar optimizadores raros?\n\n"
            "SafeTune es una herramienta GRATIS, open source (licencia MIT) y ultraligera para Windows "
            "escrita en Rust. Simula cada cambio antes de aplicarlo y guarda una copia JSON reversible.\n\n"
            "✅ 38 tweaks HKCU verificables y reversibles\n"
            "✅ Modo Dry-Run (simular primero antes de tocar nada)\n"
            "✅ Perfiles listos: PC Modesta (4–8 GB), Gaming Seguro, Anti-IA y Power User\n"
            "✅ Snapshots JSON para revertir en 1 clic\n"
            "✅ Sin anuncios ni programas basura\n\n"
            "Descárgalo gratis en GitHub:\n"
            "https://github.com/NTMatias/safetune\n\n"
            "Más apps ultraligeras en NTM Soft (@ntmsoft):\n"
            "https://github.com/NTMatias\n\n"
            "#SafeTune #OptimizarWindows #Windows11 #PCModesta #OpenSource #Rust #NTMSoft #Shorts"
        ),
        "youtube_tags": [
            "safetune",
            "optimizar windows 11",
            "optimizar windows 10",
            "pc bajos recursos",
            "tweaks reversibles",
            "open source",
            "rust",
            "ntm soft",
            "shorts",
        ],
        "tiktok_caption": (
            "Optimiza Windows SIN miedo a romper tu PC 🛡️ SafeTune simula todo primero y tiene "
            "copia automática para revertir en 1 clic. 100% gratis y open source. "
            "Link en el perfil (@ntmsoft) 🔗 #SafeTune #Windows11 #OptimizarPC #PCBajosRecursos #OpenSource #NTMSoft"
        ),
        "instagram_caption": (
            "¿Quieres un Windows más limpio sin arriesgar tu PC? 🛡️\n\n"
            "SafeTune es gratis, open source (MIT) y está escrito en Rust:\n"
            "• 38 tweaks HKCU reversibles\n"
            "• Simula cada cambio antes de aplicarlo (Dry-Run)\n"
            "• Perfiles: PC Modesta, Gaming Seguro y Anti-IA\n"
            "• Snapshots JSON para volver atrás en 1 clic\n\n"
            "Descarga oficial en el enlace de nuestra bio (github.com/NTMatias/safetune) 💾\n\n"
            "#SafeTune #Windows11 #OptimizarWindows #PCModesta #OpenSource #TechES #NTMSoft"
        ),
        "pinned_comment": (
            "Descarga oficial GRATIS y open source aquí 👉 https://github.com/NTMatias/safetune "
            "¿Qué PC tienes (RAM/CPU)?"
        ),
    },
    "streamlite": {
        "display_name": "StreamLite",
        "repo_path_hint": "streamlite",
        "repo_url": "https://github.com/NTMatias/streamlite",
        "youtube_title": "Graba pantalla y haz stream SIN lag en PCs modestas | StreamLite #Shorts",
        "youtube_description": (
            "¿Tu grabador de pantalla te come la RAM y te baja los FPS mientras juegas?\n\n"
            "StreamLite es una app minimalista, GRATIS y open source para Windows (escrita en Rust con FFmpeg) "
            "diseñada para grabar y transmitir directo a RTMP usando pocos recursos.\n\n"
            "✅ Captura de pantalla y audio con medidores en vivo\n"
            "✅ Pensado para grabación local y streaming RTMP\n"
            "✅ Interfaz limpia, minimalista y rápida\n"
            "✅ Sin anuncios ni marcas de agua\n"
            "✅ Gratis y código abierto\n\n"
            "Descárgalo gratis en GitHub:\n"
            "https://github.com/NTMatias/streamlite\n\n"
            "Más apps ultraligeras en NTM Soft (@ntmsoft):\n"
            "https://github.com/NTMatias\n\n"
            "#StreamLite #GrabarPantalla #Streaming #PCGaming #PCBajosRecursos #OpenSource #Rust #NTMSoft #Shorts"
        ),
        "youtube_tags": [
            "streamlite",
            "grabar pantalla sin lag",
            "alternativa obs ligera",
            "streaming rtmp",
            "pc bajos recursos",
            "windows",
            "open source",
            "rust",
            "ntm soft",
            "shorts",
        ],
        "tiktok_caption": (
            "Si grabar pantalla te congela el juego, prueba StreamLite ⚡ Minimalista, "
            "para grabar y transmitir RTMP sin cargar tu PC. Gratis y open source. "
            "Link en el perfil (@ntmsoft) 🔗 #StreamLite #GrabarPantalla #PCGaming #OBS #OpenSource #NTMSoft"
        ),
        "instagram_caption": (
            "¿Grabar pantalla te mata los FPS? 🎮\n\n"
            "StreamLite es nuestra app minimalista, gratis y open source para Windows (Rust + FFmpeg):\n"
            "• Captura de pantalla y audio con medidores en vivo\n"
            "• Grabación local y streaming RTMP\n"
            "• Interfaz limpia y sin bloat innecesario\n"
            "• Sin marcas de agua ni suscripciones\n\n"
            "Descarga oficial en nuestra bio (github.com/NTMatias/streamlite) 🚀\n\n"
            "#StreamLite #GrabarPantalla #Streaming #PCGaming #OpenSource #Windows #NTMSoft"
        ),
        "pinned_comment": (
            "Descarga oficial GRATIS y open source aquí 👉 https://github.com/NTMatias/streamlite "
            "¿Lo usarías para grabar clips o hacer directo?"
        ),
    },
    "video_engine": {
        "display_name": "NTM Video Engine",
        "repo_url": "https://github.com/NTMatias/NTM-Video-Engine",
        "youtube_title": "Este video lo hizo un solo comando | NTM Video Engine (Gratis) #Shorts",
        "youtube_description": (
            "¿Y si te digo que este video completo se creó con un solo comando en mi PC?\n\n"
            "NTM Video Engine es mi motor modular, GRATIS y open source en Python para Windows "
            "que automatiza la producción completa de videos cortos:\n\n"
            "✅ Investiga el tema, arma el guion y genera la narración + efectos SFX\n"
            "✅ Animaciones deterministas con GSAP / HyperFrames + Chrome CDP y FFmpeg\n"
            "✅ Subtítulos sincronizados palabra por palabra y capturas reales de tus apps\n"
            "✅ Control de calidad automático 10/10 antes de exportar el MP4\n"
            "✅ Soporta voces gratuitas (Edge / Piper) y ElevenLabs opcional\n"
            "✅ Packs y publicador oficial OAuth para YouTube Shorts, TikTok e Instagram Reels\n\n"
            "Código fuente (MIT):\n"
            "https://github.com/NTMatias/NTM-Video-Engine\n\n"
            "Más herramientas en NTM Soft (@ntmsoft):\n"
            "https://github.com/NTMatias\n\n"
            "#NTMVideoEngine #Python #FFmpeg #Automatizacion #OpenSource #IA #NTMSoft #Shorts"
        ),
        "youtube_tags": [
            "ntm video engine",
            "automatizar videos python",
            "ffmpeg",
            "shorts automaticos",
            "open source",
            "windows",
            "ntm soft",
            "shorts",
        ],
        "tiktok_caption": (
            "Este video completo lo generó UN SOLO COMANDO en mi PC 🤖 NTM Video Engine: "
            "guion, voz, efectos, animaciones, subtítulos y QC 10/10 automático. "
            "Gratis y open source en GitHub (@ntmsoft) 🔗 #Python #Automatizacion #FFmpeg #OpenSource #TechES #NTMSoft"
        ),
        "instagram_caption": (
            "¿Y si te digo que ESTE video lo creó un solo comando en mi PC? 🤖\n\n"
            "NTM Video Engine (Python + FFmpeg + GSAP, gratis y open source):\n"
            "• Investiga, redacta guion y sincroniza subtítulos\n"
            "• Voz gratis (Edge/Piper) o ElevenLabs opcional + SFX\n"
            "• Capturas reales y control de calidad 10/10\n"
            "• Packs listos para Shorts, TikTok y Reels\n\n"
            "Repositorio oficial en la bio (github.com/NTMatias/NTM-Video-Engine) 🚀\n\n"
            "#NTMVideoEngine #Python #Automatizacion #FFmpeg #OpenSource #NTMSoft"
        ),
        "pinned_comment": (
            "Código fuente GRATIS (MIT): https://github.com/NTMatias/NTM-Video-Engine "
            "¿Te gustaría un tutorial paso a paso para correrlo en tu PC?"
        ),
    },
}


def _env(key: str, default: str = "") -> str:
    return (os.environ.get(key) or default).strip()


def _load_secrets_env_if_present(cfg: EngineConfig) -> None:
    """Load config/secrets.env into os.environ without overwriting existing vars or printing values."""
    secrets_path = cfg.root / "config" / "secrets.env"
    if not secrets_path.is_file():
        return
    for raw_line in secrets_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ and v:
            os.environ[k] = v


def build_publish_pack(
    app_key: str,
    video_path: Path | str | None = None,
    brand: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build platform-specific, fact-grounded publishing metadata for one app."""
    key = app_key.strip().lower()
    if key not in _APP_PACK_SPECS:
        raise ValueError(f"Unsupported app_key '{app_key}'. Expected one of: {sorted(_APP_PACK_SPECS)}")
    spec = _APP_PACK_SPECS[key]
    br = brand or BRAND_INFO
    yt_title = str(spec["youtube_title"])
    if len(yt_title) > 95:
        yt_title = yt_title[:92].rstrip() + "..."
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "brand": br["name"],
        "handle": br["handle"],
        "app_key": key,
        "display_name": spec["display_name"],
        "repo_url": spec["repo_url"],
        "video_path": str(video_path) if video_path else "",
        "youtube": {
            "title": yt_title,
            "description": spec["youtube_description"],
            "tags": list(spec["youtube_tags"]),
            "category_id": "28",
            "pinned_comment": spec["pinned_comment"],
        },
        "tiktok": {
            "caption": spec["tiktok_caption"],
            "pinned_comment": spec["pinned_comment"],
        },
        "instagram": {
            "caption": spec["instagram_caption"],
            "pinned_comment": spec["pinned_comment"],
        },
    }


def find_latest_app_videos(output_dir: Path) -> dict[str, Path]:
    """Return the most recently modified MP4 for each of clipcut, safetune, streamlite."""
    latest: dict[str, Path] = {}
    if not output_dir.is_dir():
        return latest
    for app_key in ("clipcut", "safetune", "streamlite", "video_engine"):
        candidates = sorted(
            output_dir.glob(f"{app_key}_*_vertical_*.mp4"),
            key=lambda p: (p.stat().st_mtime, p.name),
            reverse=True,
        )
        if not candidates:
            candidates = sorted(
                output_dir.glob(f"{app_key}_*.mp4"),
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )
        if candidates:
            latest[app_key] = candidates[0]
    return latest


def write_all_publish_packs(cfg: EngineConfig) -> dict[str, Any]:
    """Generate JSON publish packs + a copy-paste-ready Markdown sheet for all 3 apps."""
    packs_dir = cfg.output_dir / "publish_packs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    videos = find_latest_app_videos(cfg.output_dir)
    written_packs: dict[str, str] = {}
    md_sections: list[str] = [
        f"# Packs de Publicación — {BRAND_INFO['name']} ({BRAND_INFO['handle']})",
        "",
        f"- **Logo:** `{BRAND_INFO['logo_path']}`",
        f"- **Banner YouTube:** `{BRAND_INFO['banner_path']}`",
        f"- **GitHub:** {BRAND_INFO['github_org']}",
        "",
        "Textos listos para copiar/pegar hoy mismo o publicar automáticamente con `integrations/social_publisher.py`.",
        "",
        "---",
        "",
    ]

    for app_key in ("clipcut", "safetune", "streamlite", "video_engine"):
        vp = videos.get(app_key)
        pack = build_publish_pack(app_key, vp, brand=BRAND_INFO)
        out_json = packs_dir / f"{app_key}_publish_pack.json"
        out_json.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
        written_packs[app_key] = str(out_json)

        md_sections += [
            f"## {pack['display_name']}",
            f"- **Archivo MP4:** `{vp.name if vp else 'NO ENCONTRADO'}`",
            f"- **Ruta completa:** `{vp if vp else ''}`",
            f"- **Repositorio:** {pack['repo_url']}",
            "",
            "### YouTube Shorts",
            f"**Título:** `{pack['youtube']['title']}`",
            "",
            "```text",
            pack["youtube"]["description"],
            "```",
            "",
            f"**Tags:** `{', '.join(pack['youtube']['tags'])}`",
            "",
            "### TikTok",
            "```text",
            pack["tiktok"]["caption"],
            "```",
            "",
            "### Instagram Reels",
            "```text",
            pack["instagram"]["caption"],
            "```",
            "",
            "### Comentario fijado (las 3 redes)",
            "```text",
            pack["youtube"]["pinned_comment"],
            "```",
            "",
            "---",
            "",
        ]

    md_path = packs_dir / "PUBLICAR_EN_REDES.md"
    md_path.write_text("\n".join(md_sections), encoding="utf-8")
    return {
        "packs_dir": str(packs_dir),
        "markdown_guide": str(md_path),
        "packs": written_packs,
        "videos": {k: str(v) for k, v in videos.items()},
    }


def _resolve_repo_path(cfg: EngineConfig, raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (cfg.root / p)


class YouTubePublisher:
    """Official YouTube Data API v3 uploader using OAuth 2.0 Desktop flow."""

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        _load_secrets_env_if_present(cfg)
        self.client_secrets_file = _resolve_repo_path(
            cfg, _env("YOUTUBE_CLIENT_SECRETS_FILE", "config/tokens/youtube_client_secret.json")
        )
        self.token_file = _resolve_repo_path(
            cfg, _env("YOUTUBE_TOKEN_FILE", "config/tokens/youtube_token.json")
        )

    def authorize(self) -> Path:
        """Run interactive OAuth 2.0 authorization in the user's browser and save token JSON."""
        if not self.client_secrets_file.is_file():
            raise FileNotFoundError(
                f"Falta el archivo OAuth de Google Cloud: {self.client_secrets_file}. "
                "Sigue docs/SETUP_SOCIAL_APIS.md (sección YouTube)."
            )
        from google_auth_oauthlib.flow import InstalledAppFlow

        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        flow = InstalledAppFlow.from_client_secrets_file(str(self.client_secrets_file), YOUTUBE_UPLOAD_SCOPE)
        creds = flow.run_local_server(port=0)
        self.token_file.write_text(creds.to_json(), encoding="utf-8")
        logger.info("YouTube OAuth token guardado en %s", self.token_file)
        return self.token_file

    def _get_service(self) -> Any:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        if not self.token_file.is_file():
            raise FileNotFoundError(
                f"No hay token OAuth de YouTube en {self.token_file}. "
                "Ejecuta primero: python main.py --auth-youtube"
            )
        creds = Credentials.from_authorized_user_file(str(self.token_file), YOUTUBE_UPLOAD_SCOPE)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                self.token_file.write_text(creds.to_json(), encoding="utf-8")
            else:
                raise RuntimeError(
                    "Token de YouTube vencido o inválido. Ejecuta de nuevo: python main.py --auth-youtube"
                )
        return build("youtube", "v3", credentials=creds)

    def upload(
        self,
        video_path: Path,
        pack: dict[str, Any],
        privacy: str = "public",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not video_path.is_file():
            raise FileNotFoundError(f"Video no encontrado: {video_path}")
        yt = pack["youtube"]
        body = {
            "snippet": {
                "title": yt["title"][:100],
                "description": yt["description"],
                "tags": yt.get("tags", []),
                "categoryId": str(yt.get("category_id", "28")),
            },
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": False,
            },
        }
        if dry_run:
            return {
                "platform": "youtube",
                "status": "dry_run",
                "video_path": str(video_path),
                "title": body["snippet"]["title"],
                "privacy": privacy,
                "token_ready": self.token_file.is_file(),
            }
        from googleapiclient.http import MediaFileUpload

        service = self._get_service()
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
        request = service.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            _, response = request.next_chunk()
        vid_id = response.get("id", "")
        return {
            "platform": "youtube",
            "status": "uploaded",
            "video_id": vid_id,
            "url": f"https://youtube.com/shorts/{vid_id}" if vid_id else "",
            "privacy": privacy,
        }


class TikTokPublisher:
    """Official TikTok Content Posting API v2 uploader (FILE_UPLOAD)."""

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        _load_secrets_env_if_present(cfg)
        self.access_token = _env("TIKTOK_ACCESS_TOKEN")
        mode = _env("TIKTOK_PUBLISH_MODE", "inbox").lower()
        self.publish_mode = mode if mode in {"inbox", "direct"} else "inbox"

    def upload(
        self,
        video_path: Path,
        pack: dict[str, Any],
        privacy: str = "public",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if not video_path.is_file():
            raise FileNotFoundError(f"Video no encontrado: {video_path}")
        caption = pack["tiktok"]["caption"][:2200]
        file_size = video_path.stat().st_size
        endpoint = (
            f"{TIKTOK_API_BASE}/v2/post/publish/video/init/"
            if self.publish_mode == "direct"
            else f"{TIKTOK_API_BASE}/v2/post/publish/inbox/video/init/"
        )
        if dry_run:
            return {
                "platform": "tiktok",
                "status": "dry_run",
                "mode": self.publish_mode,
                "endpoint": endpoint,
                "video_path": str(video_path),
                "file_size": file_size,
                "caption_preview": caption[:120],
                "token_ready": bool(self.access_token),
            }
        if not self.access_token:
            raise RuntimeError(
                "Falta TIKTOK_ACCESS_TOKEN en config/secrets.env. Sigue docs/SETUP_SOCIAL_APIS.md (sección TikTok)."
            )

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }
        privacy_map = {
            "public": "PUBLIC_TO_EVERYONE",
            "unlisted": "MUTUAL_FOLLOW_FRIENDS",
            "private": "SELF_ONLY",
        }
        payload: dict[str, Any] = {
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": file_size,
                "total_chunk_count": 1,
            }
        }
        if self.publish_mode == "direct":
            payload["post_info"] = {
                "title": caption,
                "privacy_level": privacy_map.get(privacy, "SELF_ONLY"),
                "disable_duet": False,
                "disable_stitch": False,
                "disable_comment": False,
            }

        init_resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
        init_data = init_resp.json() if init_resp.content else {}
        if init_resp.status_code >= 400 or (init_data.get("error", {}).get("code") not in (None, "ok")):
            err_msg = init_data.get("error", {}).get("message") or init_resp.text
            raise RuntimeError(f"TikTok init error ({init_resp.status_code}): {err_msg}")

        data = init_data.get("data") or {}
        publish_id = data.get("publish_id", "")
        upload_url = data.get("upload_url", "")
        if not upload_url:
            raise RuntimeError("TikTok no devolvió upload_url en la respuesta de inicialización.")

        with video_path.open("rb") as fh:
            put_resp = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Range": f"bytes 0-{file_size - 1}/{file_size}",
                    "Content-Length": str(file_size),
                },
                data=fh,
                timeout=300,
            )
        if put_resp.status_code >= 400:
            raise RuntimeError(f"TikTok upload error ({put_resp.status_code}): {put_resp.text}")

        status_resp = requests.post(
            f"{TIKTOK_API_BASE}/v2/post/publish/status/fetch/",
            headers=headers,
            json={"publish_id": publish_id},
            timeout=30,
        )
        status_json = status_resp.json() if status_resp.content else {}
        return {
            "platform": "tiktok",
            "status": "submitted" if self.publish_mode == "direct" else "sent_to_inbox_draft",
            "mode": self.publish_mode,
            "publish_id": publish_id,
            "tiktok_status": (status_json.get("data") or {}).get("status", "UNKNOWN"),
        }


class InstagramPublisher:
    """Official Meta Instagram Graph API v21.0 Reels uploader (local resumable upload)."""

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        _load_secrets_env_if_present(cfg)
        self.access_token = _env("INSTAGRAM_ACCESS_TOKEN")
        self.ig_user_id = _env("INSTAGRAM_USER_ID")

    def upload(
        self,
        video_path: Path,
        pack: dict[str, Any],
        privacy: str = "public",  # Instagram API publishes immediately to the account
        dry_run: bool = False,
        poll_timeout_s: int = 120,
    ) -> dict[str, Any]:
        del privacy
        if not video_path.is_file():
            raise FileNotFoundError(f"Video no encontrado: {video_path}")
        caption = pack["instagram"]["caption"][:2200]
        file_size = video_path.stat().st_size
        if dry_run:
            return {
                "platform": "instagram",
                "status": "dry_run",
                "video_path": str(video_path),
                "file_size": file_size,
                "caption_preview": caption[:120],
                "token_ready": bool(self.access_token and self.ig_user_id),
            }
        if not self.access_token or not self.ig_user_id:
            raise RuntimeError(
                "Faltan INSTAGRAM_ACCESS_TOKEN o INSTAGRAM_USER_ID en config/secrets.env. "
                "Sigue docs/SETUP_SOCIAL_APIS.md (sección Instagram)."
            )

        # 1. Create resumable REELS container
        create_resp = requests.post(
            f"{IG_GRAPH_BASE}/{self.ig_user_id}/media",
            data={
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption,
                "share_to_feed": "true",
                "access_token": self.access_token,
            },
            timeout=30,
        )
        create_json = create_resp.json() if create_resp.content else {}
        if create_resp.status_code >= 400 or "id" not in create_json:
            raise RuntimeError(f"Instagram container error ({create_resp.status_code}): {create_json}")
        container_id = str(create_json["id"])

        # 2. Upload local MP4 bytes to Meta rupload endpoint
        with video_path.open("rb") as fh:
            up_resp = requests.post(
                f"{IG_UPLOAD_BASE}/{container_id}",
                headers={
                    "Authorization": f"OAuth {self.access_token}",
                    "offset": "0",
                    "file_size": str(file_size),
                    "Content-Type": "application/octet-stream",
                },
                data=fh,
                timeout=300,
            )
        if up_resp.status_code >= 400:
            raise RuntimeError(f"Instagram upload error ({up_resp.status_code}): {up_resp.text}")

        # 3. Poll processing status until FINISHED
        deadline = time.monotonic() + max(10, poll_timeout_s)
        status_code = "IN_PROGRESS"
        while time.monotonic() < deadline:
            st_resp = requests.get(
                f"{IG_GRAPH_BASE}/{container_id}",
                params={"fields": "status_code,status", "access_token": self.access_token},
                timeout=30,
            )
            st_json = st_resp.json() if st_resp.content else {}
            status_code = str(st_json.get("status_code", "UNKNOWN"))
            if status_code == "FINISHED":
                break
            if status_code in {"ERROR", "EXPIRED"}:
                raise RuntimeError(f"Instagram container processing failed: {st_json}")
            time.sleep(3)
        if status_code != "FINISHED":
            raise RuntimeError(f"Instagram processing timeout (last status: {status_code})")

        # 4. Publish container
        pub_resp = requests.post(
            f"{IG_GRAPH_BASE}/{self.ig_user_id}/media_publish",
            data={"creation_id": container_id, "access_token": self.access_token},
            timeout=30,
        )
        pub_json = pub_resp.json() if pub_resp.content else {}
        if pub_resp.status_code >= 400 or "id" not in pub_json:
            raise RuntimeError(f"Instagram publish error ({pub_resp.status_code}): {pub_json}")

        return {
            "platform": "instagram",
            "status": "uploaded",
            "media_id": str(pub_json["id"]),
            "container_id": container_id,
        }


class SocialPublisher:
    """Orchestrator for uploading NTM Soft videos across YouTube Shorts, TikTok and Instagram Reels."""

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        self.youtube = YouTubePublisher(cfg)
        self.tiktok = TikTokPublisher(cfg)
        self.instagram = InstagramPublisher(cfg)
        self.log_path = cfg.output_dir / "publish_packs" / "publish_log.json"

    def _record_log(self, entry: dict[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        existing: list[dict[str, Any]] = []
        if self.log_path.is_file():
            try:
                existing = json.loads(self.log_path.read_text(encoding="utf-8"))
                if not isinstance(existing, list):
                    existing = []
            except Exception:
                existing = []
        existing.append(entry)
        self.log_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")

    def publish_video(
        self,
        app_key: str,
        video_path: Path,
        platforms: list[str],
        privacy: str = "public",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        pack = build_publish_pack(app_key, video_path, brand=BRAND_INFO)
        results: dict[str, Any] = {}
        dispatch = {
            "youtube": self.youtube.upload,
            "tiktok": self.tiktok.upload,
            "instagram": self.instagram.upload,
        }
        for raw_p in platforms:
            plat = raw_p.strip().lower()
            if plat not in dispatch:
                results[plat] = {"platform": plat, "status": "error", "error": f"Plataforma no soportada: {plat}"}
                continue
            try:
                results[plat] = dispatch[plat](video_path, pack, privacy=privacy, dry_run=dry_run)
            except Exception as exc:
                results[plat] = {"platform": plat, "status": "error", "error": str(exc)}

        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "app_key": app_key,
            "video_path": str(video_path),
            "dry_run": dry_run,
            "privacy": privacy,
            "results": results,
        }
        if not dry_run:
            self._record_log(record)
        return record

    def publish_all_latest(
        self,
        platforms: list[str],
        privacy: str = "public",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        videos = find_latest_app_videos(self.cfg.output_dir)
        out: dict[str, Any] = {}
        for app_key in ("clipcut", "safetune", "streamlite", "video_engine"):
            vp = videos.get(app_key)
            if vp is None:
                out[app_key] = {"app_key": app_key, "status": "skipped", "reason": "No MP4 found in output/"}
                continue
            out[app_key] = self.publish_video(app_key, vp, platforms=platforms, privacy=privacy, dry_run=dry_run)
        return out
