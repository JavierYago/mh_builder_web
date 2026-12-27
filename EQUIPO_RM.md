# Parche: equipo RM contra misiones solo de Rango Alto

## Qué estaba bien y qué faltaba

Los datos de misión estaban bien: Bégimo, Nergigante, Deviljho, Bazelgeuse,
Vaal Hazak, Leshen, Leshen antiguo, Xeno'jiiva y Zorah Magdaros **no tienen
misión de Rango Maestro en Iceborne** (a varios los sustituyeron variantes
—Nergigante Regio, Deviljho Salvaje, Bazelgeuse Magma, Vaal Hazak Espóreo—
y Bégimo/Leshen son colaboraciones solo de Rango Alto). No se ha inventado
ninguna misión RM y la base de datos no se toca.

Lo que faltaba era práctico: si ya eres RM y vas a cazar a Bégimo en su
misión RA, la web solo te dejaba ver build con equipo RA. Ahora misión y
equipo van por separado.

## Qué cambia

- En la lista de monstruos, las pastillas RB/RA/RM siguen enseñando solo
  las misiones reales: Bégimo solo RA, Kulve Taroth RA+RM (su evento RM
  «Eterna codicia» sí existe).
- En la ficha de esos 9 monstruos aparece una pestaña extra **«Equipo RM»**
  con «MISIÓN RA» debajo. En la propia ficha se lee el aviso: «solo tiene
  misión de Rango Alto, no de Rango Maestro. Si quieres una build con
  equipo de Rango Maestro, es esta», y se repite en la cabecera de la build
  para no tener que salir a mirar otra cosa.
- Si tienes tu Rango Maestro guardado, esa pestaña se abre por defecto
  (igual que Kulve); si no, se abre Rango Alto. El campo «Tu Rango Maestro»
  funciona en la pestaña «Equipo RM» y ajusta la build a tu RM.
- La explicación dice «Bégimo (misión de Rango Alto, equipo de Rango
  Maestro): débil a…», nunca «Bégimo en Rango Maestro» como si hubiera
  misión. Mantos y farmeo de joyas de esa pestaña son los de equipo RM
  (joyas selladas, etc.).
- La regla es general, no una lista de nombres: en un juego con expansión
  RM (World/Rise), todo monstruo con misión RA y sin misión RM permite
  build con equipo RM. En Rise hoy todos tienen misión RM, así que no se
  ve cambio; en Wilds (sin RM) tampoco.
- API: cada monstruo trae `quest_ranks` (misiones), `build_ranks` (equipo)
  y `master_gear_only`; `ranks` se mantiene como alias de las misiones.
  La build trae `quest_rank`, `build_rank` y `master_gear_only`.
  `rank=master` vale ahora en build, buscador de armas, catálogo de
  «Mi equipo actual» y comparación para esos monstruos.

## Cómo aplicarlo

Descomprime `parche_equipo_rm.zip` sobre tu carpeta del proyecto y acepta
sustituir los archivos. Trae solo lo cambiado:

- `backend/hunt.py`
- `backend/app.py`
- `frontend/js/app.js`
- `tests/test_equipo_rm.py` (nuevo)
- `EQUIPO_RM.md` (esta guía)

**Orden con el parche visual de perfil del 21/12:** este parche se hizo
sobre la copia que ya incluye aquel parche, y su `frontend/js/app.js` lo
contiene entero. Si aún no has aplicado el visual, aplica primero
`parche_perfil_visual.zip` y después este; así no pierdes ni el perfil
visual (profiles.js, styles.css, test_perfiles.py) ni esto. Si ya lo
aplicaste, da igual: este encima y listo.

Sin cambios de base de datos ni de dependencias. Después, tu commit/push
habitual para que llegue a Render.

## Qué probar primero

1. **Bégimo** con tu RM guardado (56): se abre en «Equipo RM · MISIÓN RA»,
   aviso visible en la ficha y build con arma/armadura de rareza 9 o más.
   En la lista de monstruos sigue saliendo solo con pastilla RA.
2. **Nergigante** igual: pestaña «Equipo RM», build RM, explicación
   «misión de Rango Alto, equipo de Rango Maestro».
3. **Kulve Taroth**: sin cambios, pestañas RA y RM de misión («Eterna
   codicia» en RM).
4. Un monstruo RM normal (p. ej. Velkhana): sin cambios.
5. Sin RM guardado, Bégimo se abre en Rango Alto y la pestaña «Equipo RM»
   sigue ahí para pincharla.

## Verificación hecha por muse

- Tests nuevos `tests/test_equipo_rm.py` (7): lista exacta de World sin
  misión RM, regla general Rise/Wilds, build RM 56 de Bégimo y Nergigante
  con equipo rareza ≥ 9 y explicación honesta, Kulve RM como misión,
  Velkhana sin cambios, buscador/catálogo/comparación con `rank=master` y
  pestaña/aviso en el frontend.
- Suite completa: 101 tests en verde (94 anteriores + 7 nuevos) y sintaxis
  JS comprobada con `node --check`.
- No verificado visualmente en tu navegador ni en Render: eso queda para
  tu prueba en local, sobre todo que el aviso se vea bien en móvil.
