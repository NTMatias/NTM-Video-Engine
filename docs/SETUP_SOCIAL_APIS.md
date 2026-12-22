# Guía Rápida — Conectar YouTube Shorts, TikTok e Instagram Reels (NTM Soft)

Las 3 plataformas exigen **verificación personal (correo/SMS/CAPTCHA)** y **autorización OAuth 2.0**, por lo que tú creas las 3 cuentas una única vez y después el motor sube los videos automáticamente desde código.

---

## Paso 1 — Crea tus 3 cuentas de marca (`@ntmsoft`)

Usa los archivos listos en `brand/ntm_soft/`:
- **Foto de perfil (Logo 1:1):** `brand/ntm_soft/logo_ntm_soft.png`
- **Banner de YouTube (16:9):** `brand/ntm_soft/banner_youtube_ntm_soft.png`
- **Nombre, bios y enlaces listos:** `brand/ntm_soft/BRAND_KIT.md`

---

## Paso 2 — YouTube Data API v3 (Gratis · Subida directa a Shorts)

1. Entra a [Google Cloud Console](https://console.cloud.google.com/) y crea un proyecto llamado `NTM-Soft-Uploader`.
2. Ve a **APIs y servicios → Biblioteca** y habilita **YouTube Data API v3**.
3. Ve a **Pantalla de consentimiento de OAuth**:
   - Tipo: **Externo** (en modo *Testing*, añade tu correo de Google como usuario de prueba).
   - Agrega el scope: `https://www.googleapis.com/auth/youtube.upload`.
4. Ve a **Credenciales → Crear credenciales → ID de cliente de OAuth**:
   - Tipo de aplicación: **Aplicación de escritorio (Desktop app)**.
   - Descarga el JSON y guárdalo en:
     `config/tokens/youtube_client_secret.json`
5. Ejecuta una sola vez para autorizar tu canal:
   ```powershell
   python main.py --auth-youtube
   ```
   *(Abre tu navegador, aceptas permisos y guarda el token en `config/tokens/youtube_token.json`, que está ignorado por Git.)*

---

## Paso 3 — TikTok Content Posting API v2 (Gratis)

1. Entra a [TikTok for Developers](https://developers.tiktok.com/) y crea una app.
2. Habilita el producto **Content Posting API** con los scopes `video.upload` (y `video.publish` si deseas publicación directa sin borradores).
3. Genera tu **Access Token** OAuth 2.0 y pégalo en `config/secrets.env`:
   ```env
   TIKTOK_ACCESS_TOKEN=tu_token_aqui
   TIKTOK_PUBLISH_MODE=inbox
   ```
   - `inbox` *(recomendado al empezar)*: sube el video directo a tu bandeja de **Borradores de TikTok** sin necesitar auditoría previa.
   - `direct`: publica directo en tu perfil (requiere aprobar la auditoría gratuita de TikTok).

---

## Paso 4 — Meta Instagram Graph API v21.0 (Reels · Cuenta Creador/Empresa)

1. En la app de Instagram, cambia `@ntmsoft` a **Cuenta Profesional → Creador** y vincúlala a una Página de Facebook.
2. Entra a [Meta for Developers](https://developers.facebook.com/) y crea una app tipo **Empresa**.
3. Agrega el producto **Instagram Graph API** y solicita un token de larga duración con los permisos:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_read_engagement`
4. Obtén tu `INSTAGRAM_USER_ID` (desde Graph API Explorer: `GET /me/accounts?fields=instagram_business_account`).
5. Agrégalos en `config/secrets.env`:
   ```env
   INSTAGRAM_ACCESS_TOKEN=tu_token_aqui
   INSTAGRAM_USER_ID=tu_id_numerico_aqui
   ```

---

## Paso 5 — Comandos de Publicación

```powershell
# 1. Regenerar descripciones, títulos y hashtags de las 3 apps
python main.py --generate-packs

# 2. Simular publicación (sin subir nada)
python main.py --publish-all --platforms youtube,tiktok,instagram --dry-run

# 3. Subir los 3 videos más recientes a las 3 redes
python main.py --publish-all --platforms youtube,tiktok,instagram --privacy public

# 4. Subir solo una app específica
python main.py --publish --app clipcut --platforms youtube,tiktok,instagram
```

> Nunca subas `config/secrets.env` ni `config/tokens/` a GitHub. Ambos están protegidos en `.gitignore`.
