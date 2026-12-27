# Vitrina de cazador

Parche nuevo e independiente. Se aplica **después** de
`parche_duo_equipo_rm.zip` (Equipo RM + modo dúo). Si aún no habías
aplicado el parche visual de perfil del 21/12, el orden seguro es:
visual de perfil → dúo/Equipo RM → este de vitrina. Descomprime el ZIP
sobre tu carpeta del proyecto y sustituye los archivos.

## Qué trae

- En **Mi perfil**, sección **Vitrina de cazador**: eliges juego
  (World / Rise / Wilds), clase de arma y buscas tu arma y las cinco
  piezas por nombre o por set/monstruo (p. ej. «Azure Age» o
  «Cynodon»). La tarjeta se previsualiza en vivo: arma y piezas en
  grande, defensa, resistencias, huecos, habilidades totales y bonus
  de conjunto activos.
- La vitrina se guarda en tu perfil local aunque no inicies sesión.
- Interruptor **Vitrina pública**, desactivado por defecto. Al
  activarlo se publica en el servidor (misma base de datos de cuentas
  que tu perfil: Neon en Render) y se genera tu **ID de cazador** de
  8 caracteres, estable aunque despubliques y vuelvas a publicar.
  Pásale ese ID a tu amigo.
- Nueva pestaña **Vitrina**: buscar cazadores por ID exacto o por
  nombre parcial (sin importar acentos) y ver su tarjeta en solo
  lectura. Solo salen vitrinas públicas; el nombre no es único, el
  ID manda.
- Publicar y buscar requieren **iniciar sesión con Google**. Tu amigo
  también necesita cuenta en la web y publicar su vitrina para que tú
  puedas ver la suya, y al revés.
- Privacidad: en servidor solo se guarda nombre de cazador, juego,
  rangos y los ids de arma/piezas. La búsqueda nunca enseña correo,
  cuenta de Google ni tu perfil completo. Despublicar la hace
  desaparecer de búsqueda y detalle al instante.

## Qué probar primero

1. En **Mi perfil → Vitrina**, monta tu set: Bergel Vetra y Azure Age
   α+ con la Cota Cynodon β+. Comprueba defensa, resistencias y que
   sale el bonus de conjunto que lleves activo.
2. Inicia sesión, activa **Vitrina pública** y copia tu ID.
3. Desde otra sesión o navegador (o que lo haga tu amigo), entra en
   **Vitrina**, búscate por ID y luego por tu nombre: debe salir tu
   tarjeta completa.
4. Despublica y repite la búsqueda: ya no debes aparecer. Vuelve a
   publicar: el ID debe ser el mismo.
5. Échale un ojo en móvil: la tarjeta se apila en una columna.

## Limitaciones honestas

- Sin adornos ni talismán en la vitrina (MVP): habilidades de las
  piezas y bonus de conjunto, sin joyas.
- No es una maqueta 3D: las imágenes de pieza vienen recortadas y no
  se pueden montar sobre un cuerpo sin que quede un collage. Es una
  tarjeta de gremio con el equipo en grande.
- Una vitrina por cuenta (la del perfil que publiques). Si cambias de
  perfil local, la selección local cambia, pero la publicada sigue
  siendo la de tu cuenta hasta que la actualices.
- No verificado visualmente en navegador ni en Render por muse: la
  prueba en local es la tuya, como con los parches anteriores.
  Backend verificado con tests y servidor real en local.
