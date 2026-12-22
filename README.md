# NTM Autonomous Video Engine

Sistema modular y autónomo de producción de video tecnológico en español latino para **Windows 10/11**, capaz de investigar tendencias, elegir una idea, verificar hechos contra repositorios reales, escribir guion y storyboard, generar voz local (**Piper TTS**), crear música/SFX procedurales, animar gráficos a **30 FPS**, sincronizar subtítulos **ASS/SRT**, renderizar con **FFmpeg** (GPU/CPU) y validar la calidad del MP4 final con auto-reparación.

## Características principales

- **Ejecución autónoma en 1 comando:** `python main.py --mode autonomous`
- **Sin costos adicionales:** 100% funcional offline con `Piper TTS`, `Pillow`, `NumPy/SciPy` y `FFmpeg`.
- **Fuente de verdad verificada (`core/truth_base.py`):** lee directamente los repositorios reales de **SafeTune**, **StreamLite** y **ClipCut** (bloqueando exageraciones prohibidas).
- **Cadena de proveedores IA intercambiables:** `Gemini API (opcional)` → `Ollama (local si está encendido)` → `GroundedLocalProvider (offline)`.
- **Caché SHA-256 + checkpoints:** no vuelve a sintetizar narración ni escenas ya cacheadas; permite reanudar proyectos interrumpidos.
- **Control de calidad automatizado:** valida existencia, codecs H.264/AAC, resolución/FPS, duración coherente, `blackdetect`, `silencedetect`/`volumedetect`, límites ASS y veracidad de datos, con hasta 2 reintentos de auto-reparación.
- **Licencia:** MIT.

## Nota importante sobre Gemini Pro vs Gemini API

La suscripción personal **Google AI Pro (Gemini Advanced)** es únicamente para la interfaz web/móvil y **no incluye créditos de Gemini API** (tampoco se automatiza la web).  
Si deseas añadir generación opcional de texto con Gemini API Free Tier, copia `config/secrets.env.example` a `config/secrets.env` y define `GEMINI_API_KEY` (obtenida en Google AI Studio). El motor respeta cuotas RPM/RPD, oculta la clave en logs y sigue funcionando sin ella.

## Uso rápido

```powershell
# Diagnóstico del entorno
python main.py --check-env

# Producción 100% autónoma (vertical 1080x1920 por defecto)
python main.py --mode autonomous

# Elegir aplicación o formato
python main.py --mode autonomous --app safetune --format vertical
python main.py --mode autonomous --app streamlite --format horizontal
python main.py --mode autonomous --app clipcut --format square

# Listar o reanudar proyectos
python main.py --list-projects
python main.py --resume <project_id>
```

## Capturas reales de las apps

Para mostrar capturas auténticas con efecto Ken Burns en la escena `app_showcase`, coloca archivos `.png`/`.jpg` en:
- `assets/screenshots/safetune/`
- `assets/screenshots/streamlite/`
- `assets/screenshots/clipcut/`

Si no hay capturas presentes, el motor muestra automáticamente un panel de código y especificaciones reales leídas del repositorio correspondiente (sin inventar interfaces falsas).

## Tests

```powershell
pytest -v
```
