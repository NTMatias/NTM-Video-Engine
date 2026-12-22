# NTM Autonomous Video Engine v2.0 — Estado y Auditoría Técnica

## Estado Final: COMPLETO (v2.0 Verificado — 14/14 pytest + 3 MP4s QC 8/8 + Inspección Visual)

### Hardware y Sistema Operativo
- **SO:** Windows 11 · **CPU:** Intel Core i5-8400 (6C/6T) · **GPU:** Intel UHD Graphics 630 (`h264_qsv` `nv12` OK) · **RAM:** 16 GB · **SSD libre:** ~140 GB

### Novedades Verificadas de v2.0
- **Voces neuronales humanas en español latino (`edge-tts 7.3.1`):**
  - Pools: `es-MX-JorgeNeural`, `es-CO-GonzaloNeural`, `es-MX-DaliaNeural`, `es-AR-TomasNeural` (auto-rotación).
  - Prosodia dinámica por escena (`+10Hz/+10%` en hooks, `+6Hz/+7%` en clímax, `+2Hz/+5%` en demos, `+5Hz/+6%` en cierre).
  - Captura exacta de `WordBoundary` (milisegundo real por palabra) + caché SHA-256 (`.wav` + `.words.json`).
  - Fallback offline automático: `edge_tts → piper → kokoro → windows_sapi`.
- **Capturas y demos reales de las apps (`engines/visuals/app_capture.py`):**
  - Captura programática sin ratón ni teclado (`ICED_BACKEND=tiny-skia` + `PrintWindow` + ajuste DPI/DWM `_fit_window_on_screen`).
  - **0.00% bordes blancos** en las 3 capturas PNG (`assets/screenshots/`) y **54/54 frames válidos** en los 3 videos demo MP4 (`assets/demos/`).
- **6 mundos visuales distintos (`themes.py` + `backgrounds.py`):**
  - `cyber_emerald` (`synth_grid`), `studio_crimson` (`light_beams`), `electric_cobalt` (`aurora_waves`), `sunset_amber` (`sonar_rings`), `arctic_minimal` (**modo claro editorial**, `geo_float`), `neon_violet` (`constellation`).
  - Render rápido: **3.80–14.70 ms/frame** en `1080×1920`.
- **11 layouts cinéticos audio-reactivos (`motion.py`):**
  - `hook_kinetic`, `comparison_split`, `terminal_demo`, `metric_highlight`, `step_cascade`, `feature_grid`, `waveform_callout` (espectro 28 barras movido por el RMS real de la voz), `frame_crop_demo` (morph `16:9 → 9:16`), `app_showcase` (PNG real Ken Burns), `app_demo_video` (MP4 real en vivo) y `cta_card`.
- **3 estilos musicales procedurales libres de derechos (`mixer.py`):** `minimal_tech` (96 BPM), `upbeat_synth` (116 BPM) y `clean_lofi` (86 BPM) con `sidechaincompress` + `loudnorm=-14 LUFS`.
- **Storytelling sutil Problema → Solución + 6 arquetipos narrativos:**
  - El hook plantea una frustración/dato real **sin mencionar la app**; la herramienta aparece de forma orgánica a mitad del video.
  - 6 órdenes distintos (`mystery_discovery`, `pain_to_relief`, `myth_buster`, `speedrun_demo`, `behind_the_scenes`, `rapid_list`) y 8 transiciones `xfade` variadas.

## Videos v2.0 Producidos y Aprobados (QC 8/8, `qc_retries=0`)
| App | Tema | Voz Neural | Música | Arquetipo | Duración | Tamaño | Archivo |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **SafeTune** | `arctic_minimal` *(claro)* | `es-MX-JorgeNeural` | `clean_lofi` | `mystery_discovery` | `38.70 s` | `5.97 MB` | `output/safetune_taskbar_endtask_vertical_20261222_064638.mp4` |
| **StreamLite** | `studio_crimson` | `es-CO-GonzaloNeural` | `upbeat_synth` | `pain_to_relief` | `38.13 s` | `13.84 MB` | `output/streamlite_minimal_obs_vertical_20261222_064731.mp4` |
| **ClipCut** | `electric_cobalt` | `es-MX-DaliaNeural` | `minimal_tech` | `speedrun_demo` | `40.57 s` | `9.90 MB` | `output/clipcut_discord_10mb_vertical_20261222_064822.mp4` |
