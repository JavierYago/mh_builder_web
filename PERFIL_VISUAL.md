# Mejora visual de «Mi perfil» y rangos por juego

Fecha: 2026-12-21. Parche: `parche_perfil_visual.zip` (solo archivos cambiados).

## Qué cambia

1. **Rangos por juego**: la tarjeta guarda ahora `card.ranks` con
   `world {mr, hr}`, `rise {mr, hr}` y `wilds {hr}` (Wilds aún sin RM).
   En «Editar tarjeta» cada juego tiene su bloque (World/Iceborne RM+RC,
   Rise/Sunbreak RM+RC, Wilds RC).
2. **Migración automática**: si tu tarjeta antigua solo tenía `mr`/`hr`,
   pasan a `ranks.world` al cargar. No tienes que hacer nada: tu RM 56 /
   RC 83 aparecerán como rangos de World. Lo mismo vale para copias JSON
   exportadas antes y para el perfil guardado en tu cuenta (se sanea al
   recuperar). `mr`/`hr` se siguen guardando como espejo de World para
   compatibilidad.
3. **Tarjeta de cazador rediseñada**: cabecera con nombre y arma, total de
   monstruos cazados y un panel por juego con su color (verde World, rojo
   Rise, naranja Wilds) integrando RM, RC y cazados de ese juego. El sello
   CAZADO se mantiene.
4. **Toolbar de perfiles**: selector, nuevo/borrar y exportar/importar en
   un panel ordenado con botones decentes (antes eran chips pequeños).
5. **Panel de cuenta rediseñado**: texto y botones claros (guardar en mi
   cuenta destacado, recuperar y cerrar sesión secundarios).
6. **Responsive**: en móvil todo se apila y los botones ocupan el ancho.

Sin assets externos ni imágenes del juego: solo CSS con las variables y
texturas que ya usa la web.

## Cómo aplicar

1. Descomprime `parche_perfil_visual.zip` sobre tu carpeta original del
   proyecto (la enlazada a GitHub), sustituyendo archivos. No toca `data/`
   ni tu `.env`.
2. Prueba en local: entra en **Mi perfil**, comprueba que tus rangos de
   World están migrados, rellena los de Rise/Wilds y guarda.
3. Commit y push; Render redespliega solo.

Archivos del parche: `frontend/js/profiles.js`, `frontend/js/app.js`,
`frontend/css/styles.css`, `tests/test_perfiles.py` y este `PERFIL_VISUAL.md`.
