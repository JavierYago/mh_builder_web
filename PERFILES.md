# Perfiles de cazador y persistencia — qué hay y cómo se pone en marcha

Fecha: 2026-12-17. Parche: `parche_perfiles.zip` (solo archivos cambiados/nuevos).

## Qué se perdía antes

El estado del usuario vivía en claves sueltas de `localStorage` por juego:
`hunted:<juego>` (Mi progreso), `decos:` / `decosActive:` (Mis adornos),
`talismans:` / `talismansOnly:`, `missing:`, `rank:<expansión>` y
`equipment:<juego>` (Mi equipo actual). Un solo perfil implícito por
navegador, sin copia: al cambiar de dispositivo/navegador o limpiar datos
del sitio, todo desaparecía, y no se podía separar tu cazador del de tu
amigo del glaive insecto.

## Qué hace el parche

1. **Perfiles locales múltiples** (`frontend/js/profiles.js`, nuevo): todo
   el estado anterior vive ahora dentro del perfil activo, guardado en una
   sola clave `mh:profiles:v1`. La primera vez se **migran automáticamente**
   las claves antiguas al primer perfil **sin borrarlas** (quedan como copia
   en el navegador). Crear/cambiar/borrar perfiles desde **Mi perfil**.
2. **Exportar/importar perfil en JSON**: copia portable entre dispositivos.
   Importar nunca pisa un perfil existente (crea uno nuevo) y solo acepta
   claves de estado conocidas.
3. **Tarjeta de cazador editable** (`#/perfil`, enlace «Mi perfil» en la
   navegación): nombre de cazador, arma principal, RM, RC y resumen de
   monstruos cazados por juego, con sello **CAZADO** si hay progreso. Es la
   vista «para flexear»; no expone correo ni datos de cuenta.
4. **Inicio de sesión con Google opcional** (`backend/auth.py`, nuevo):
   desactivado si faltan variables de entorno; la web funciona igual con
   perfiles locales. Con variables, OAuth 2.0 de Google, cookie de sesión
   `httpOnly` firmada (30 días) y guardar/recuperar el perfil en servidor
   (`GET/PUT /api/profile/state`, máximo 512 KB).
5. **Almacenamiento intercambiable**: con `DATABASE_URL` de Postgres usa
   Postgres (Neon/Supabase gratis, paquete `psycopg` añadido a
   `requirements-runtime.txt`); sin él, SQLite local
   `data/profiles.sqlite3` (solo desarrollo). **En Render free el disco es
   efímero: sin Postgres externo el perfil guardado se perdería en cada
   despliegue/reinicio.** Por eso Google sin `DATABASE_URL` no basta en
   producción.

## Cómo lo implementas mañana (paso a paso)

### A. Solo perfiles locales (5 minutos, sin cuentas)

1. Descomprime `parche_perfiles.zip` sobre tu carpeta original del proyecto
   (la enlazada a GitHub), sustituyendo archivos. No toca `data/` ni tu `.env`.
2. Prueba en local: arranca como siempre y entra en **Mi perfil**. Tu
   progreso/adornos/talismanes actuales deben aparecer ya en el primer
   perfil. Exporta una copia JSON y guárdala.
3. `git add` de los archivos del parche, commit y push. Render redespliega
   solo. Comprueba en la web pública que Mi perfil carga y que una build
   sigue saliendo.

### B. Activar Google + Postgres (cuando quieras cuentas de verdad)

1. **Postgres gratuito**: crea un proyecto en Neon o Supabase y copia su
   cadena de conexión (`postgresql://...`). No la pegues en el chat ni la
   subas al repo.
2. **Credenciales de Google**: en Google Cloud Console crea un proyecto,
   configura la pantalla de consentimiento OAuth (externa, nombre de la app
   y tu correo de contacto) y crea un **ID de cliente OAuth 2.0** tipo
   «Aplicación web» con estos URI de redirección autorizados:
   - `https://mh-builder-web.onrender.com/auth/google/callback`
   - `http://127.0.0.1:8000/auth/google/callback` (para probar en local)
3. **Variables en Render** (Environment del servicio, nunca en el repo):
   `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SESSION_SECRET` (cadena
   larga aleatoria inventada por ti), `PUBLIC_BASE_URL=https://mh-builder-web.onrender.com`
   y `DATABASE_URL` (la de Neon/Supabase).
4. Redespliega y prueba: **Mi perfil → Iniciar sesión con Google → Guardar
   en mi cuenta**. Borra datos del sitio o usa otro navegador, inicia sesión
   y pulsa **Recuperar de mi cuenta**: debe volver tu perfil.
5. En local, las mismas variables van en tu `.env` (ver `.env.example`
   actualizado), con `PUBLIC_BASE_URL` vacío o `http://127.0.0.1:8000`.

## Pendiente / riesgos

- **Cuenta local con usuario/contraseña**: no incluida a propósito; guardar
  contraseñas bien (hash, recuperación, abuso) es más superficie de riesgo
  que Google y no aporta si Google está activo. Los perfiles locales sin
  contraseña cubren el uso en un mismo navegador.
- **Sincronización automática**: guardar/recuperar es manual con botones,
  para que nunca se pise un perfil sin que lo pidas. Si un día quieres
  autosync, hay que decidir qué gana cuando local y servidor difieren.
- **Perfil público compartible por URL** («flexear» con enlace): la tarjeta
  existe, pero compartirla con enlace público requiere guardar perfiles
  públicos en servidor con un identificador aleatorio; queda para cuando
  Google+Postgres estén activos.
- La migración conserva las claves antiguas como copia; si todo va bien
  durante semanas, se pueden limpiar en un parche futuro.
- `psycopg[binary]` añade peso a la imagen de Render; si no vas a usar
  Postgres, puedes quitar esa línea de `requirements-runtime.txt`.
