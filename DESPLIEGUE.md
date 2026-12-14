# Despliegue gratuito en Render

La web queda accesible siempre en una URL pública, sin usar tu PC ni tu RAM.
Render construye la imagen desde el `Dockerfile` del proyecto y la sirve en
su plan **free**.

> **Aviso del plan free:** el servicio se duerme tras unos 15 minutos sin
> visitas. La primera visita después tarda alrededor de 1 minuto en despertar;
> luego va normal. Es el precio de que sea gratis.

## Qué viaja y qué no

- **La base de datos** (`data/mh_builder.sqlite3`, unos 16 MB) va dentro de la
  imagen y se sirve de solo lectura. No hace falta base de datos externa.
- **Las imágenes locales** (`data/images`) no viajan: pesan demasiado para
  este plan. En Render se usan las URLs remotas guardadas en la BD
  (Kiranico y similares), y los renders pesados de World se siguen
  miniaturizando con `/thumb`. Qué se pierde: dependes de que esos CDN
  respondan desde el navegador del visitante; en tu PC todo sigue igual,
  con tus imágenes locales.
- **Tu `.env` no se sube** ni hace falta en Render: la web no necesita
  ninguna clave. La única variable es `LOCAL_IMAGES=0`, ya puesta en
  `render.yaml`, y `PORT`, que inyecta Render solo.

## Paso a paso

### 1. Sube el proyecto a GitHub

1. Crea un repositorio nuevo en GitHub (puede ser privado).
2. En la carpeta del proyecto, en tu PC:

   ```powershell
   git init
   git add .
   git commit -m "mh_builder_web"
   git branch -M main
   git remote add origin https://github.com/TU_USUARIO/mh_builder_web.git
   git push -u origin main
   ```

   El `.gitignore` ya deja fuera `.env`, `.venv` y `data/images`, pero
   **incluye la BD** a propósito: comprueba que `data/mh_builder.sqlite3`
   aparece en el repo en GitHub. Sin ella, la web desplegada no tendrá datos.

### 2. Crea el servicio en Render

1. Cuenta gratuita en [render.com](https://render.com) (puedes entrar con GitHub).
2. **New → Blueprint** y elige tu repositorio. Render lee `render.yaml` y
   crea el servicio `mh-builder-web` en plan free, región Frankfurt.
   - Alternativa sin Blueprint: **New → Web Service**, elige el repo,
     Runtime **Docker**, plan **Free**, y añade la variable de entorno
     `LOCAL_IMAGES` con valor `0`.
3. Pulsa **Apply** / **Create Web Service**. El primer despliegue tarda unos
   minutos: construye la imagen e instala solo las dependencias de runtime
   (`requirements-runtime.txt`, sin scrapers).
4. Cuando el estado sea **Live**, tu web estará en
   `https://mh-builder-web.onrender.com` (o el nombre que te asigne).

### 3. Actualizar la web

Cada `git push` a `main` redespliega automáticamente. Si regeneras la BD en
local, súbela también (`git add data/mh_builder.sqlite3`) para que la web
pública tenga los datos nuevos.

## Comprobar que funciona

- Abre la URL: debe cargar la portada con los juegos.
- Pide una build (p. ej. Safi'jiiva con espadas dobles): debe responder igual
  que en local.
- Si una imagen remota tarda o falla, es el CDN de origen, no tu despliegue.

## Límites que conviene saber

- Plan free: 512 MB de RAM y CPU compartida. El optimizador corre con
  1 worker; las builds tardan parecido a tu PC o algo más.
- El disco es efímero: las miniaturas de `/thumb` se regeneran tras cada
  reinicio. Nada de lo que haga un visitante se guarda en el servidor;
  «Mi progreso», «Mis adornos» y «Mi equipo actual» viven en el navegador
  de cada uno.

## Seguridad

Render ya cubre: HTTPS con certificado automático, aislamiento del
contenedor y que el disco sea efímero. No cubre: que alguien sature tu
optimizador a peticiones, ni cabeceras de seguridad de tu app.

Lo que hace la app (sin cuentas ni datos en servidor):

- Cabeceras: CSP estricta (`default-src 'self'`, sin scripts externos),
  `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'` +
  `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy` sin cámara/micrófono/ubicación/pagos y HSTS en HTTPS.
- Límite de tasa por IP en los endpoints caros (`/api/hunt`, `/api/builds`):
  60 peticiones/minuto por defecto (`MH_RATE_LIMIT_PER_MINUTE`), respuesta
  429 con `Retry-After`. El frontend reintenta ante 502/503.
- Topes de tamaño: query ≤ 16 KB, cuerpo POST ≤ 32 KB, listas
  `hunted`/`missing` ≤ 120 ids, `owned_decos` ≤ 400 adornos.
- Validación de ids/rangos y errores genéricos: nunca se exponen rutas,
  trazas ni el eco de la entrada. Consultas SQL parametrizadas; la BD se
  abre de solo lectura. `/thumb` solo acepta URLs de la lista blanca.
- Modo bajo recurso (`MH_LOW_RESOURCE=1` + deadline
  `MH_BUILD_BUDGET_SECONDS=40`): en el plan free la búsqueda se recorta y
  pasado el presupuesto se devuelve la mejor build hasta el momento en vez
  de morir con 502.

Lo que sigue sin cubrir un plan free: un DDoS volumétrico de verdad (eso lo
absorbe la plataforma, no la app) y que la primera visita tras dormir
tarde ~1 minuto. No subas nunca tu `.env` al repo: está en `.gitignore`.
