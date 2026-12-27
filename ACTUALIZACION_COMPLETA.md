# Actualización completa de mh_builder_web (27/12/2026)

**Arreglo del 502 del dúo (esta noche)**: al pulsar «Mismo progreso que
yo» contra Barioth Cynodon en Render salía 502 Bad Gateway. La causa:
cada build tenía 40 segundos de presupuesto y las dos del dúo seguidas
sumaban 54 segundos medidos en producción, más de lo que el gateway de
Render espera. Ahora el dúo tiene un presupuesto **total** de 25
segundos para las dos builds juntas (`MH_DUO_BUDGET_SECONDS` en
`render.yaml`, va dentro del ZIP: no tienes que tocar variables en
Render a mano, basta re-descomprimir, commit y push). La primera build
usa como mucho la mitad y la segunda todo lo que sobre; si una entra de
caché, la otra dispone de casi todo. En local, con el presupuesto
escalado, el caso del 502 tarda la mitad y da las mismas armas y
puntuaciones. Y si aun así el servidor tardara demasiado, la web ya no
enseña un 502 seco: dice que lo intentes otra vez (la segunda suele
entrar de caché) con botón de reintento y sin perder tus controles
marcados.

Un solo ZIP con todo lo de ayer y hoy, para no liarte con el orden:

- **Equipo RM**: los monstruos de World que solo tienen misión de Rango
  Alto (Bégimo, Nergigante, Leshen antiguo…) ganan pestaña «Equipo RM»
  con aviso visible y build con equipo de Rango Maestro.
- **Modo dúo**: dos builds con papeles repartidos (estado, partes,
  seguridad y mantos) entre tu arma y la de tu compañero.
- **Compañero con progreso y arma propios** (lo nuevo de hoy): puedes
  marcar qué monstruos ha cazado tu compañero y fijar su arma real, para
  que la recomendación no salga más débil que lo que ya tiene.
- **Vitrina de cazador**: monta tu set en «Mi perfil», publícalo solo si
  quieres y busca a tu amigo por nombre o por su ID público.

## Cómo aplicar (sirve en todos los casos)

Descomprime `parche_actualizacion_completa.zip` sobre tu carpeta del
proyecto y acepta sobrescribir. Da igual si aún no metiste nada de
ayer/hoy, si metiste solo el combinado dúo + Equipo RM o si metiste
también la vitrina: este ZIP trae la versión final de cada archivo, así
que al sobrescribir quedas en el estado bueno. Tampoco necesitas el
parche visual de perfil del 21/12 por separado: sus archivos van dentro
ya en su versión final.

Después, como siempre: prueba en local y, si te convence, commit y push
tuyos. Render desplegará solo.

## Qué probar primero

0. **El caso del 502**: Barioth Cynodon en Rango Maestro, modo Dúo,
   espadas dobles + glaive insecto, y pulsa «Mismo progreso que yo».
   Ya desplegado en Render debe responder sin 502 (puede tardar unos
   25 segundos la primera vez; repetirlo entra de caché y es casi al
   instante).
1. **Dúo con el arma real de tu amigo**: entra en Velkhana (Rango
   Maestro), modo Dúo, espadas dobles + glaive insecto. En «Su arma
   real» busca el glaive que tiene tu amigo y fíjalo: su build se
   recalcula alrededor de esa arma y en su cabecera pone «Arma fijada
   por ti», con botón para quitarla y volver a la recomendada.
2. **Su progreso**: despliega «Monstruos cazados por tu compañero» y
   marca los especiales que él sí ha cazado (o pulsa «Mismo progreso
   que yo» para copiar el tuyo). Su equipo de esos especiales se
   desbloquea solo en su build; si marcas el objetivo, para él ya no
   es primera cacería. Se guarda en tu perfil.
3. **Bégimo, pestaña «Equipo RM»**: aviso de que solo tiene misión de
   Rango Alto y builds (solo y dúo) con equipo de Rango Maestro.
4. **Vitrina**: en «Mi perfil» monta tu set, actívala pública si quieres
   y búscate por tu ID en la vista Vitrina; despublícala y comprueba
   que desapareces. Tu amigo tiene que publicar la suya para que la
   veas.

## Limitaciones honestas

- Tu compañero sigue sin inventario de adornos propio: su build usa
  adornos ideales del rango (la web lo dice). Su progreso y su arma ya
  son los suyos de verdad.
- La vitrina no lleva adornos ni talismán de momento, y no es una
  maqueta 3D: es la tarjeta de gremio con tu equipo en grande.
- No verificado visualmente en navegador ni en Render desde aquí: tu
  prueba en local, sobre todo en móvil, es la que manda.
