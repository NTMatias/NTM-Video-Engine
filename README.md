# NTM Autonomous Video Engine (v3.0)

Sistema modular y autónomo de producción de video tecnológico en español para **Windows 10/11**, capaz de investigar tendencias, elegir una idea, verificar hechos contra repositorios reales, escribir guion y storyboard, generar voz humana (**ElevenLabs** con timestamps exactos, o fallback a Gemini TTS / Fish Audio / Edge Multilingual V2 / Piper), crear música/SFX procedurales, componer escenas editoriales animadas con **HyperFrames + MotionMaxxing + Disney 12 Principles**, renderizar determinísticamente vía **Chrome headless CDP → FFmpeg**, y validar **10/10 gates de calidad**.

## Novedades v3.0

- **3 skills open source integradas en `skills/` (con sus licencias):**
  - **HyperFrames** (`heygen-com/hyperframes`, **Apache-2.0**): composición HTML/CSS/JS/GSAP determinista frame a frame.
  - **MotionMaxxing** (`Tejashmakwana/motionmaxxing`, **Apache-2.0**): runtime `motion.js` + `gsap.min.js` con curvas de easing medidas, `lint.mjs` (Gate G5 anti-"AI slop" / HUD chrome), `render.mjs` (adaptado a Windows) y `look.py` (Gates G0/G2/G3 + `sheet.jpg`).
  - **Animation Principles** (`dylantarre/animation-principles`, **MIT**): los 12 principios clásicos de Disney traducidos a helpers seek-safe en `engines/visuals/disney_choreography.js` (`squashLand`, `squashPress`, `anticipateLaunch`, `overlapGroup`, `arcCursor`, `rippleBurst`, `oversizeArrival`, `livingDrift`, `drawStroke`).
- **Nuevo mundo visual editorial `paper_studio`:** fondo papel arquitectónico crema con cuadrícula fina, tipografía display bi-tono negro/naranja (`#FF6B1A`), pedestales 3D táctiles, tarjetas inclinadas de código, subtítulos inline word-by-word sin caja pesada, cursores SVG en arco Bézier y capturas/demos reales de cada app al ~90% del ancho.
- **7 mundos visuales rotativos:** `paper_studio`, `cyber_emerald`, `studio_crimson`, `electric_cobalt`, `sunset_amber`, `arctic_minimal`, `neon_violet`.
- **ElevenLabs activo por API:** lee `ELEVENLABS_API_KEY` desde `config/secrets.env` (ignorado por git), usa `eleven_multilingual_v2` con `/with-timestamps` (`normalized_alignment`) y voz por defecto `TX3LPaxmHKxFdv7VOQHJ` (Liam), con caché SHA-256 para evitar consumir créditos al re-renderizar visuales.
- **Demo real sin latencia de seek:** los clips MP4 de demostración se pre-extraen a secuencias JPEG ligeras sincronizadas síncronamente frame a frame.
- **10/10 controles de calidad (`qc_report.json`):** los 8 checks FFprobe/FFmpeg/fact-grounding previos + `motionmaxxing_lint` (Gate G5) + `motionmaxxing_look` (Gates G0/G2/G3 + hoja de contacto `look/sheet.jpg`).
- **Fallback clásico intacto:** se conserva el motor Pillow + FFmpeg seleccionable con `--renderer pillow`.

## Configuración de claves (opcional)

Copia `config/secrets.env.example` a `config/secrets.env` (este archivo está en `.gitignore` y nunca debe subirse a git):

- `ELEVENLABS_API_KEY`: voz principal `eleven_multilingual_v2` con timestamps por palabra.
- `GEMINI_API_KEY` *(opcional)*: Gemini API Free Tier para guiones/TTS (`gemini-2.5-flash`). La suscripción personal Google AI Pro no incluye créditos de API.
- `FISH_AUDIO_API_KEY` *(opcional)*: motor TTS alternativo.

## Uso rápido

```powershell
# Diagnóstico del entorno (incluye Node, Chrome, skills, ElevenLabs, FFmpeg)
python main.py --check-env

# Producción 100% autónoma (HyperFrames + ElevenLabs + vertical 1080x1920)
python main.py --mode autonomous

# Elegir app, tema editorial o renderer
python main.py --mode autonomous --app safetune --theme paper_studio --format vertical
python main.py --mode autonomous --app streamlite --theme cyber_emerald --format vertical
python main.py --mode autonomous --app clipcut --theme electric_cobalt --format vertical
python main.py --mode autonomous --renderer pillow --app safetune

# Listar o reanudar proyectos (sin volver a gastar créditos de voz si ya está cacheada)
python main.py --list-projects
python main.py --resume <project_id>
```

## Tests

```powershell
pytest -v
```

## Licencias

- Código propio de **NTM Autonomous Video Engine**: MIT.
- Componentes vendoreados en `skills/`: conservan sus respectivos `LICENSE`/`NOTICE` (Apache-2.0 para `hyperframes` y `motionmaxxing`; MIT para `animation-principles`; SIL OFL 1.1 para `InterVariable.woff2`).
