# NTM Autonomous Video Engine — Estado y Auditoría Técnica

## Estado Final: COMPLETO (Fases 1–7 Verificadas)

### Hardware y Sistema Operativo (Auditado)
- **SO:** Windows 11
- **CPU:** Intel Core i5-8400 (6 núcleos / 6 hilos @ 2.80 GHz)
- **GPU detectada:** Intel UHD Graphics 630 (`h264_qsv` funcional con `exit=0` y `nv12`; `h264_nvenc` y `h264_amf` no disponibles en este entorno)
- **RAM:** 16 GB · **SSD libre en C::** ~140 GB

### Herramientas Verificadas
- **Python:** 3.12.0 (64-bit) · **FFmpeg:** 9.1 (`ass`, `subtitles`, `drawtext`, `xfade`, `sidechaincompress`, `loudnorm`, `blackdetect`, `silencedetect`)
- **Voz local (TTS):** **Piper TTS** (MIT) con modelo **`es_MX-ald-medium.onnx`** en `assets/voices/` (opcional: Kokoro ONNX; respaldo: Windows SAPI `System.Speech`)
- **Audio/SFX:** 100% procedural libre de derechos (`numpy` + `scipy`) con ducking `sidechaincompress` y `loudnorm` EBU R128 (`-14 LUFS`, `-1.5 dBFS`)
- **Proveedores IA:** `GeminiProvider` (opcional vía `GEMINI_API_KEY`) → `OllamaProvider` (auto-detectado si está encendido) → `GroundedLocalProvider` (100% offline con 11 blueprints verificados)

### Auditoría Honesta: Suscripción Gemini Pro vs Gemini API
| Capacidad | Google AI Pro (Suscripción consumidor) | Gemini API Free Tier (AI Studio) | Decisión del sistema |
| --- | --- | --- | --- |
| App web / móvil de Gemini | Incluida | No aplica | **NO automatizar UI web** |
| Acceso programático por código | **NO** incluido | **Sí**, con `GEMINI_API_KEY` | Proveedor **opcional** con límites RPM/RPD |
| Veo / Imagen (video e imágenes) | Límites de app web | Requieren **facturación independiente** | **Descartado**; gráficos programáticos locales |

---

## Tracker de Fases
- [x] **Fase 1 — Auditoría del entorno, Gemini Pro vs API, FFmpeg, TTS y licencias**
- [x] **Fase 2 — Arquitectura modular y contratos Pydantic v2 (`core/`)**
- [x] **Fase 3 — MVP funcional (Voice, Audio, Subtitles, Visuals, Render)**
- [x] **Fase 4 — Automatización completa (TrendResearch, Ideas, Research, Scripts, Providers)**
- [x] **Fase 5 — Control de calidad y auto-reparación (`QualityControl`: 8/8 checks)**
- [x] **Fase 6 — Caché SHA-256, checkpoints, resiliencia y `pytest` (10/10 OK)**
- [x] **Fase 7 — Producción real de MP4s verificados para ClipCut, SafeTune y StreamLite**

## Resultados de Producción Autónoma (Verificados con QC 8/8 y `ffprobe`)
| App | Título | Formato | Duración | Tamaño | Encoder | QC | Archivo |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `clipcut` *(auto)* | *Cómo bajar cualquier clip a menos de 10 MB para Discord sin webs* | `1080×1920` @ 30 FPS | `30.93 s` | `3.35 MB` | `h264_qsv` | **8/8 PASS** | `output/clipcut_discord_10mb_vertical_20261222_055647.mp4` |
| `safetune` | *La función oculta de Windows 11 para cerrar apps colgadas* | `1080×1920` @ 30 FPS | `30.00 s` | `3.09 MB` | `h264_qsv` | **8/8 PASS** | `output/safetune_taskbar_endtask_vertical_20261222_055738.mp4` |
| `streamlite` | *¿Un grabador minimalista estilo OBS escrito en Rust?* | `1080×1920` @ 30 FPS | `32.73 s` | `3.65 MB` | `h264_qsv` | **8/8 PASS** | `output/streamlite_minimal_obs_vertical_20261222_055819.mp4` |
