# Parche combinado: modo dúo + Equipo RM

Este ZIP sustituye al `parche_equipo_rm.zip` de anoche: un solo
descomprimir y tienes los dos cambios. No apliques el de anoche además de
este.

## Qué trae

### 1. Equipo RM (el de anoche)

Bégimo, Nergigante, Deviljho, Bazelgeuse, Vaal Hazak, Leshen, Leshen
antiguo, Xeno'jiiva y Zorah Magdaros no tienen misión de Rango Maestro en
Iceborne, y la web sigue sin inventarla: en la lista salen solo con RA.
Lo nuevo es la pestaña **«Equipo RM»** en su ficha, con el aviso «solo
tiene misión de Rango Alto, no de Rango Maestro. Si quieres una build con
equipo de Rango Maestro, es esta». Kulve Taroth no cambia: su RM sí es
misión real («Eterna codicia»).

### 2. Modo dúo (nuevo)

En la ficha de cualquier monstruo, junto a tu rango, hay selector
**Solo / Dúo**. En Dúo eliges el arma del compañero (por defecto glaive
insecto), su rango (por defecto el tuyo; vacío = mejor equipo del rango)
y quién va más seguro. Se recuerda en tu perfil para la próxima vez.

Las dos builds se calculan juntas con papeles repartidos:

- **Estado**: lo lleva uno solo, el que menos daño estimado pierde al
  pasar a un arma de estado, y el otro va a daño sin estado. Ejemplo
  real a RM 56 contra Velkhana: tu amigo lleva nitro con la Electrovara
  (pierde un 18% de daño estimado de arma; Velkhana es débil a nitro
  ★★★) y tú vas con las Rebanadoras Anja II de fuego. Si forzar estado
  cuesta demasiado no se fuerza y el plan lo dice con el número: contra
  Brachydios Colérico costaría más de un 30%, así que los dos vais a
  hielo.
- **Partes por alcance**: usando las zonas de golpe reales, tú a las
  partes bajas (patas delanteras de Velkhana, 45% a corte) y el glaive a
  las altas (cabeza, 55%, y alas de segunda). Cada uno tiene parte
  principal distinta y una secundaria.
- **Seguridad**: quien va más seguro lleva Bonus salud 3 y Protección
  divina 3 como suelos y el manto temporal; el otro va a daño con Bonus
  rompe-partes. Los dos llevan Mejora de balance 1 para no interrumpirse.
- **Mantos complementarios**: nada de repetir el mismo par; si tu amigo
  lleva temporal + firmeza, tú llevas firmeza + el elemental que toque
  (anticongelante contra Velkhana, por ejemplo).
- **Plan de dúo** visible arriba: quién lleva estado y por qué, a qué
  parte va cada uno, quién va seguro, mantos y 2-3 notas de coordinación
  (qué hacer cuando se duerma o quede paralizado, ablandar la parte del
  compañero con la garra, etc.).

Tu build respeta tu progreso, tus adornos y tus talismanes como siempre.
La del compañero usa tu mismo progreso desbloqueado, pero **sin
inventario propio**: adornos ideales del rango con el supuesto realista.
Eso se dice en la pantalla; si su caja de adornos es peor, su build real
rendirá algo menos. El dúo también funciona en la pestaña «Equipo RM»
(Bégimo con las dos builds de equipo RM para su misión RA).

En el móvil las dos builds se apilan una debajo de otra. En dúo no salen
el buscador de armas, «Por qué esta arma» ni «Mi equipo actual»: son
herramientas de solitario y estorbaban; en Solo siguen igual que siempre.

## Cómo aplicarlo

Descomprime `parche_duo_equipo_rm.zip` sobre tu carpeta del proyecto y
acepta sustituir los archivos. Trae solo lo cambiado de los dos parches:

- `backend/hunt.py`, `backend/app.py`, `backend/optimizer.py`
- `frontend/js/app.js`, `frontend/css/styles.css`, `frontend/index.html`
- `tests/test_equipo_rm.py`, `tests/test_duo.py` (nuevos)
- `EQUIPO_RM.md` y `DUO_Y_EQUIPO_RM.md` (las guías)

**Orden con el parche visual de perfil del 21/12:** este parche se hizo
sobre la copia que ya incluye aquel parche, y sus archivos lo contienen
entero. Si aún no has aplicado el visual, aplica primero
`parche_perfil_visual.zip` y después este. Si ya lo aplicaste, este
encima y listo.

## Qué probar primero

1. **Bégimo** en World: pestaña «Equipo RM», aviso de misión RA y build
   con equipo RM (Bergel Vetra a RM 56).
2. **Velkhana en dúo** con tus espadas dobles y glaive del compañero a
   vuestro rango: plan de dúo arriba, tu amigo con nitro y más seguro,
   tú a fuego y a las patas delanteras, mantos distintos.
3. **Brachydios Colérico en dúo**: sin estado asignado y el plan
   explicando por qué (costaría demasiado), los dos a hielo.
4. **Kulve Taroth**: sin cambios, RA cerco y RM «Eterna codicia».
5. En el móvil: que las dos builds se apilen bien y los controles del
   compañero se puedan tocar sin zoom.

Si todo eso se ve bien en local, commit y push como siempre. La primera
carga en Render puede tardar por el arranque en frío de siempre; el dúo
calcula dos builds, pero reutiliza la caché (en modo bajo recurso,
Velkhana dúo tardó unos 3 segundos en la prueba).

## Limitaciones honestas

- El compañero no tiene inventario de adornos ni progreso propios en
  esta primera versión: se asume tu progreso y adornos ideales del
  rango. Si queréis, la siguiente vuelta es darle su propio perfil.
- La decisión de estado usa el daño estimado de arma del modelo, no una
  simulación de cuántas veces se aplicará el estado en la cacería real.
  Por eso hay umbral: si cuesta demasiado, no se fuerza.
- No está verificado visualmente en navegador ni en Render: eso es tu
  prueba en local, sobre todo el aviso y la rejilla dúo en móvil.
