# Informe: mejora del recomendador de builds por progresión

Fecha: 2026-12-13. Proyecto analizado: `mh_builder_web` (ZIP enviado por Javier).
Copia de trabajo: `project/` junto a este informe. ZIP mejorado: `mh_builder_web_mejorado.zip`.

> ⚠️ **Seguridad:** el ZIP original contenía un archivo `.env` (793 bytes, mismo tamaño que
> `.env.example`). No se ha leído ni se incluye en el ZIP mejorado. Si contenía alguna clave
> real, rótala: ha viajado por WhatsApp. Añade `.env` a tu lista de exclusiones al comprimir
> (ya está en `.gitignore`, pero eso no afecta a un ZIP manual).

## 1. Qué tienes (y es mucho)

- **Stack:** FastAPI + SQLite (15 MB) + frontend vanilla HTML/CSS/JS, sin build step.
- **Datos:** 8.685 armas, 3.900 piezas de armadura, 1.008 adornos, 500 amuletos, 530
  habilidades, 184 monstruos y 616 builds precalculadas. Cobertura World/Iceborne,
  Rise/Sunbreak y Wilds (Outlanders registrado sin datos). Fuentes: MHWorldData + mhw-db
  (World), Kiranico (Rise), mhdb (Wilds), con nombres en español de España en gran parte
  del catálogo.
- **Arquitectura:** scrapers por juego → SQLite relacional (juego → expansión → equipo,
  habilidades, bonificaciones de set, requisitos por monstruo, desbloqueos) → optimizador
  (modelo de daño por arma + beam search de armadura + relleno voraz de adornos) → builds
  precalculadas por escalón de progresión + modo cacería bajo demanda con zonas de golpe
  reales del monstruo, amenazas defensivas y monstruos «no cazados» marcables.
- Esto ya es un proyecto serio para currículum: datos reales, algoritmo propio, explicación
  de la recomendación y UI completa. Lo que fallaba no era la base, era **el supuesto de
  disponibilidad**: recomendaba la mejor build *del rango*, no la mejor build *que puedes
  montar en ese momento*.

## 2. Fallos encontrados, con evidencia

Ejecuté el optimizador tal cual venía, en escalones de Iceborne y cacerías concretas
(espadas dobles y gran espada). Ejemplos reales de la salida anterior:

1. **El escalón RM 24 asumía cazados los especiales que acabas de desbloquear.**
   Build genérica RM 24 de espadas dobles: *Locura Alatreon* + piezas de Brachydios
   Colérico y Alatreon + yelmo γ+ de Velkhana. Es decir, para «empezar el endgame» te
   pedía equipo de Alatreon, Brachydios Colérico y Velkhana Archicurtida (RM 100).
   Contra Safi'jiiva a RM 45 recomendaba lo mismo: equipo de Alatreon y Brachydios
   Colérico a quien aún no los ha derrotado (tu caso exacto).
2. **Adornos infinitos y de endgame desde la historia.** RM 1 permitía adornos de rareza
   10 y RM 6 combinados de nivel 4 de rareza 11, en copias ilimitadas (p. ej. tres
   «Joya de salud/crítica 4» en la misma build). No existía forma de decir «estos son los
   adornos que tengo»: tu restricción real (sin combinados de nivel 4, una Joya de
   destrucción 2) era inexpresable.
3. **La cacería se calculaba con el rango de inicio del escalón, no el tuyo.** A RM 45
   bloqueaba todo lo desbloqueado entre RM 25 y 45, porque `blocked()` usaba `min_rank`
   del escalón (24) en vez del rango del jugador.
4. **Equipo sin requisito en los datos.** Armas de Safi'jiiva/Kulve y armadura de Kulve
   (RM) venían con `requires` vacío: podían recomendarse contra el propio Safi'jiiva.
   La armadura γ+ de Velkhana/Namielle (Archicurtidos, RM 100) solo requería el monstruo
   normal, así que salía en RM 24. La Cigua de artesanía V (materiales de Fatalis) salía
   en RM 24 porque la exclusión era por nombre («Fatalis») y el amuleto no lo lleva.
5. **Alatreon: build sin Ataque de hielo y explicación contraria.** Salía Bergel Vetra
   con **Ataque de hielo 0** (inviable para el derribo elemental) y el texto decía «su
   mayor debilidad es Fuego» porque promediaba las zonas de golpe de los tres estados
   (fuego/hielo/dragón). Además, las zonas supercríticas/rotas de Safi'jiiva inflaban el
   objetivo a 75 % físico / 30 % elemental permanentes.
6. **Afinidad sin techo ni interacción.** Bonus afinidad, Bonus punto débil, Instigador y
   Bonus de afinidad sumaban linealmente sin importar pasar del 100 %; Bonus críticos y
   Elemento crítico valían lo mismo con 20 % que con 100 % de afinidad. Bonus salud
   (prácticamente obligatorio en Iceborne) pesaba 0,6 y se omitía en endgame.
7. **Kjárr excluido como «aleatorio».** Las Kjárr tienen estadísticas fijas y Elemento
   crítico integrado: son el meta elemental pre-Fatalis. Excluirlas dejaba Alatreon como
   respuesta genérica para todo.
8. **Elemento mostrado mal en World.** La UI y la explicación decían «36 de Hielo» en vez
   de 360 (el valor guardado es el real para el modelo; World lo muestra ×10).
9. **Inicio de Iceborne con equipo de Archicurtidos/festival.** RM 1 recomendaba Drachen
   (Bégimo) y piezas γ de Nergigante (Archicurtido, RC 50) a quien acaba de llegar a
   Seliana.

## 3. Cambios hechos (quirúrgicos, sin reescribir)

**Disponibilidad por momento del juego** (`catalog.py`, `optimizer.py`, `hunt.py`)
- Cada escalón puede declarar `exclude_monsters`: monstruos cuyo equipo **no** se asume
  cazado al llegar a ese escalón. En RM 24: Safi'jiiva, Alatreon, Fatalis, Brachydios
  Colérico, Rajang Furioso, Rajang, Zinogre Estigio y Kulve Taroth. En RM 70: Fatalis.
- Rareza de adornos por etapa: RM 1→8, RM 6→9, RM 15→10, RM 24/70→11, RM 100→12. Los
  combinados de nivel 4 ya no aparecen durante la historia.
- γ/Drachen/festival fuera de los primeros escalones; γ+ de Iceborne exige RM 100.
- Armas de Safi'jiiva/Kulve y armadura de Kulve/Safi exigen haber cazado a su monstruo.
- Kjárr permitido (condicionado a Kulve cazada); Taroth sigue excluido por aleatorio.
  Armas de Safi'jiiva valoradas sin despertar, con nota en la explicación.
- La cacería usa el **rango real del jugador** para desbloqueos.
- Nueva casilla en la UI **«Aún no lo he cazado»** (activada por defecto, `first=1`): la
  build para derrotar a un monstruo no usa equipo que requiera sus materiales.

**Inventario de adornos poseídos** (`optimizer.py`, `app.py`)
- `owned_decos=id:cantidad,...` en `/api/hunt/...` y `/api/builds/...`: solo se usan esos
  adornos y nunca más copias de las que tienes. El relleno de huecos ahora usa la
  **ganancia marginal real** del scorer (topes, afinidad, saturación), no suma lineal.

**Objetivo de optimización** (`meta.py`, `optimizer.py`, `hunt.py`)
- Afinidad efectiva estimada (arma + Bonus afinidad + Bonus punto débil ablandado +
  Instigador + Bonus de afinidad + Poder latente + Bonus ataque): pasar del 100 %
  penaliza; Bonus críticos y Elemento/Estado crítico escalan con la afinidad real;
  Ataque de elemento tiene rendimiento decreciente tras el nivel 3 (tope elemental).
- Bonus salud pesa como lo que es en Iceborne; Bonus esprint entra en utilidad.
- Artesanía no se valora si el filo ya está al máximo, y vale menos si ya eres morado.
- Alatreon se asume en estado fuego (primera misión): arma de hielo + Ataque de hielo y
  Elemento crítico con peso alto para el derribo elemental; explicación acorde.
- Safi'jiiva/Kulve (cerco): Bonus rompe-partes, Mejora de balance y Bonus salud con peso
  alto, porque las recompensas dependen de romper partes y se juega en grupo.
- Zonas de golpe en estado normal (sin partes rotas/supercríticas) para el objetivo.
- Explicación: elemento como lo muestra el juego, afinidad efectiva estimada, supuestos
  («puedes forjar equipo de monstruos desbloqueados; marca los no cazados», «solo adornos
  que tienes», «primera cacería sin equipo de este monstruo»).

**Verificación** (`tests/`, `scripts/`)
- `tests/test_progression.py`: 7 tests de regresión por etapa (ver §4).
- `scripts/evaluate_builds.py`: casos fijos reproducibles con expectativas; código de
  salida 1 si algo falla. Sin descargas: usa la SQLite incluida.
- Builds precalculadas de la SQLite recalculadas con el optimizador nuevo
  (`python -m backend.pipeline --builds-only`, sin scrapers).

## 4. Antes / después (medido con los casos de evaluación)

| Caso | Antes | Después |
|---|---|---|
| Escalón RM 1, espadas dobles | Drachen + Nergigante γ, adornos rareza 10 | Hachas de Beo I + armadura de historia, Bonus salud 3, adornos ≤ rareza 8 |
| Escalón RM 24, espadas dobles | Locura Alatreon + Escadora/Brachydios Colérico + γ+ Velkhana | Bergel Vetra + set mixto forjable al llegar, Bonus salud 3, afinidad efectiva 100 % |
| Safi'jiiva RM 45 (tu caso, con tus restricciones) | Locura Alatreon + Escadora, combinados nivel 4 ilimitados, sin Bonus rompe-partes | Rendición duradera (draco 510) + Bonus rompe-partes 3, Bonus salud 3, Ataque de draco 6, solo adornos de tu inventario supuesto |
| Alatreon RM 45 primera vez | Bergel Vetra, Ataque de hielo **0**, «débil a Fuego» | Bergel Vetra, Ataque de hielo **6**, Elemento crítico, explicación de estado fuego |
| Fatalis RM 100 primera vez | Armadura de Fatalis para cazar a Fatalis | Sin equipo de Fatalis (Locura Alatreon + Brachydios Colérico/Escadora) |
| Elemento en UI | «36 de Hielo» | «360 de Hielo» |

Nota sobre tu caso: el inventario usado en la evaluación es el que consta (sin combinados
de nivel 4, una Joya de destrucción 2) más un básico supuesto (experto/ataque/salud/draco
de nivel 1 y una ablandadora 2). Con solo la Joya de destrucción 2 como adorno, la API
también responde (Bergel Vetra en ese caso): pruébalo con
`/api/hunt/64?rank=master&weapon=dual-blades&hr=45&first=1&missing=67,66,65,32&owned_decos=2077:1`.

La build recomendada no es tu set actual Káiser/Velkhana porque el optimizador asume que
puedes forjar cualquier equipo de monstruos ya cazados. Esa es la siguiente frontera (§5.1).

## 5. Siguientes pasos, por impacto

1. **Inventario completo del jugador** (armas/armaduras poseídas, no solo adornos y
   monstruos cazados) + selector de adornos en la UI que genere `owned_decos`. Es lo que
   convierte «la mejor build del rango» en «la mejor build que puedes montar hoy», y es
   el caso de uso que un reclutador de IA va a entender en 30 segundos.
2. **Modelo de daño por clase más fiel:** valores de movimiento por combo, filo real con
   Artesanía/Toque del maestro (duración del color), aumentos y despertares de Safi'jiiva
   como perfiles estándar, y elementales con tope según arma. Hoy es un modelo medio
   razonable, no un simulador.
3. **Evaluación contra builds conocidas:** dataset dorado de builds meta por etapa
   (progresión y endgame) y métrica de acuerdo (¿la recomendación está en el top-k o a
   ≤X % del daño de la referencia?). Esto es lo que separa «optimizador» de «proyecto de
   IA evaluado» en un currículum.
4. **Datos de disponibilidad por pieza** en el pipeline (no parches en `optimizer.py`):
   requisito de monstruo para Kulve/Safi, RM 100 para γ+, eventos/festivales marcados
   como tales. Los parches actuales están comentados como tales.
5. **Rise/Wilds con el mismo rigor:** los mecanismos nuevos (primera cacería, adornos
   poseídos, afinidad) aplican, pero los escalones y especiales de Sunbreak/Wilds no se
   han auditado caso a caso como Iceborne.
6. **Presentación para currículum:** README con el problema, la evaluación antes/después
   de este informe y una demo desplegada. El caso «RM 45 sin combinados de nivel 4 contra
   Safi'jiiva» es tu mejor historia de producto: restricción real, recomendación montable.

## 6. Cómo verificar

```bash
python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -r requirements.txt
python -m unittest discover -s tests -v          # 12 tests de progresión y regresión Safi
python scripts/evaluate_builds.py                # casos fijos antes/después
python -m backend.app                            # http://127.0.0.1:8000
```

El ZIP mejorado incluye la SQLite (necesaria para ejecutar sin descargar datos; sin ella
habría que correr el pipeline completo con scrapers, ~8 min y dependencia de webs
externas). No incluye `.env`, `__pycache__`, imágenes ni caché: las imágenes se sirven
desde las URLs remotas o se regeneran con `python -m backend.pipeline --images`.

## 7. Corrección tras la captura de Javier (2026-12-13, Safi'jiiva RM 45)

Javier probó la versión anterior en cacería contra Safi'jiiva (espadas dobles, RM 45)
y preguntó «¿qué es esto?»: Bergel Vetra con set mixto sin Toque del maestro ni
Elemento crítico, Bonus rompe-partes 2, Instigador 5 y varios combinados de nivel 4.
Además, sin descartar nada a mano le recomendaba **Locura Alatreon**: tuvo que excluir
uno a uno Alatreon, Brachydios Colérico, Kulve Taroth, Rajang Rabioso y Tigrex Pardo.
Tenía razón en extrañarse. Diagnóstico ejecutando el código:

1. **Supuesto por defecto invertido.** En cacería se asumía cazado todo lo desbloqueado
   por rango. Ahora, con rango indicado, los especiales de la etapa (Safi'jiiva,
   Alatreon, Brachydios Colérico, Rajang Rabioso, Kulve Taroth, Tigrex Pardo, Fatalis)
   se dan por **no cazados** y el objetivo por primera cacería (`first=1` por defecto
   en API). El jugador marca los que **sí** ha derrotado en el nuevo panel
   **«Mi progreso»** (casillas con buscador, botones «Marcar historia», «Ningún
   especial» y «Todos», persistencia en `localStorage`), que alimenta cacería y builds
   por etapa vía `?hunted=ids`. `missing=` sigue valiendo como exclusión manual.
   La explicación de cada build dice qué se asume no cazado.
2. **Hielo vs draco contra Safi'jiiva.** Sus zonas elementales son idénticas para
   hielo y draco (25 en cabeza, 20 en patas delanteras/cola): no hay ventaja de
   elemento, gana el arma con mejores estadísticas (Bergel Vetra: 378/15 %/360 hielo
   y filo morado frente a Sendero de muerte: 336/20 %/300 draco y filo blanco).
   El sello de anciano de las armas de draco, que drena la energía de Safi'jiiva, no
   estaba en los datos ni en el modelo: ahora suma un 5 % de valor objetivo en el
   cerco, pero no compensa la diferencia de estadísticas. Conclusión honesta: Bergel
   Vetra es mejor arma contra Safi'jiiva que Sendero de muerte; lo que estaba mal era
   la armadura y los adornos, no el elemento.
3. **Elemento crítico y Toque del maestro infravalorados y podados.** Elemento
   crítico valía ~2,4 puntos con peso plano; en realidad es +35 % de daño elemental
   en críticos (≈12 % de daño total con peso elemental 0,36 y afinidad 95 %). Ahora
   se calcula así (Verdadero: +55 %). El filo se valoraba solo por color máximo como
   si durara siempre: ahora `weapon_power` promedia el filo en un tramo de cacería
   (350 golpes en espadas dobles) y Toque del maestro vale la pérdida de filo que
   evita, escalada por afinidad. Y el beam search podaba Káiser/Velkhana antes de
   completar los umbrales (3/2 piezas): se añadió valor potencial parcial, diversidad
   por firma de bonificaciones, semillas de búsqueda por pareja de bonificaciones
   valiosas y candidatas garantizadas de esos sets. Detalle fino: la penalización por
   suelos (punto 4) también podaba la ruta en estados parciales; en el haz no se
   aplica hasta tener armadura+amuleto.
4. **Suelos duros.** Bonus salud 3 es obligatorio en Iceborne RM y, en cerco
   (Safi'jiiva/Kulve), Bonus rompe-partes 3 + Mejora de balance 1 también: faltar a
   ellos penaliza fuerte en el valor, con candidatas garantizadas (piezas y amuletos
   con esas habilidades) para poder cumplirlos incluso con inventario mínimo.
5. **Adornos realistas sin inventario.** A RM 45 ya no se asumen combinados de nivel 4
   ilimitados: máximo 3 combinados (4 adornos de nivel 4 en total), sin repetir el
   mismo, y la explicación lo declara. Con `owned_decos` manda el inventario real
   (probado con solo una Joya de destrucción 2: sigue dando Bonus salud 3).
6. **Instigador y Bonus de afinidad sobrevalorados.** Instigador se valora con
   uptime 0,7 (en el cerco no siempre está enfurecido) en valor y afinidad; Bonus de
   afinidad no rinde con espadas dobles/arco (stamina drenada) y ya no se recomienda
   con esas clases; Bonus ataque tiene rendimientos decrecientes tras el nivel 4.

Resultado para el caso de la captura (Safi'jiiva, espadas dobles, RM 45, por defecto
sin descartar nada): **Bergel Vetra + 3 piezas Káiser + 2 Velkhana (Toque del maestro
+ Elemento crítico), Cigua de troceo III, Bonus salud 3, Bonus rompe-partes 3,
Mejora de balance 1, Bonus punto débil 3, afinidad efectiva ~94 %**, con adornos
dentro del supuesto realista declarado. En el propio modelo puntúa por encima del
set real de Javier (Káiser/Velkhana + Sendero de muerte ≈ 30,7) y del set mixto de
la captura. Alatreon sigue saliendo con hielo y Ataque de hielo 6.

Verificación: 12 tests (`tests/test_progression.py`, incluidos 5 de regresión de la
captura y del defecto Alatreon) y `scripts/evaluate_builds.py` con el caso por
defecto añadido. Pendiente: regenerar las builds precalculadas con `--builds-only` (ahora en paralelo, `MH_BUILD_WORKERS`); la SQLite incluida es la anterior, pero cacería y builds con perfil se recalculan al momento con el optimizador nuevo. El recálculo completo tarda ~15 min en esta máquina y se dejó como siguiente paso para no retrasar la entrega.

### Cómo se usa «Mi progreso»

En la barra superior, **Mi progreso** → elige juego → marca con casillas los
monstruos que ya has derrotado (buscador incluido; los especiales van primero y
marcados como «Especial»). Botones rápidos: «Marcar historia (sin especiales)»,
«Ningún especial» y «Todos». Se guarda en el navegador (`localStorage`, clave
`hunted:<juego>`) y se aplica por defecto en cacería y en builds por etapa. En la
vista de cacería puedes ajustar puntualmente con las fichas del panel: pulsa un
especial asumido no cazado para desbloquearlo, o uno cazado para volver a excluirlo.

### Corrección posterior: pieza γ de rango alto y permutaciones Káiser/Velkhana

Con el parche aplicado, Safi RM 45 daba Bergel Vetra + Corona Káiser β+ +
**Cota de Káiser γ** (rareza 8, DEF 92, rango alto/archicurtida) + Brazales
Káiser α+ + Faja/Grebas escarcha α+. El conjunto y los suelos ya eran correctos,
pero la defensa apenas se valora y la pieza γ colaba por sus habilidades.

- **Rareza mínima en Rango Maestro (todos los juegos):** si la expansión MR está
  incluida y el escalón alcanza su rareza mínima, la armadura candidata debe ser
  de esa rareza o superior (World/Iceborne ≥9, Rise/Sunbreak ≥8), salvo que en
  algún hueco no quede ninguna pieza moderna. Nada de piezas de rango bajo/alto
  en builds de rango maestro.
- **Permutaciones de bonificaciones enumeradas de verdad:** las semillas por
  pareja de bonificaciones valiosas ahora enumeran todas las asignaciones de
  huecos y variantes α+/β+ que activan ambas (p. ej. las 320 combinaciones
  3 Káiser + 2 Velkhana), en vez de confiar en que el haz las encuentre. Hizo
  falta además: ampliar las parejas consideradas (Toque del maestro quedaba
  fuera del top-5 por bonificaciones duplicadas de Elemento crítico), no
  penalizar los suelos antes de rellenar adornos, conservar los adornos básicos
  de una habilidad en el recorte de adornos útiles (Joya del experto 1 quedaba
  fuera y los huecos de nivel 1 de las piezas β+ no rendían) y que los suelos
  sean duros en la elección final si algún finalista los cumple.
- **Nota de debilidad con empate:** si varios elementos empatan a estrellas
  (Safi'jiiva: todos ★★) ya no se afirma una «mayor debilidad»; se dice que
  están parejas y que el elemento se elige por daño total del arma.

Resultado Safi RM 45 espadas dobles por defecto: **Bergel Vetra + Yelmo de
escarcha α+ + Cota de Káiser β+ + Brazales de Káiser α+ + Faja escarcha α+ +
Grebas de Káiser β+ + Cigua maestra IV** (Toque del maestro + Elemento
crítico; Bonus punto débil 3, Bonus rompe-partes 3, Bonus salud 3, Ataque de
hielo 3, Bonus afinidad 4, Poder latente 3, afinidad efectiva 100 %). Frente a
la combinación actual de Javier (corona/brazales/faja Káiser β+ + cota/grebas
Velkhana β+), gana por Punto débil 3 inherente (brazales α+), afinidad 100 %
con Poder latente 3 y Protección divina 2 + Coalescencia 2 del yelmo α+, a
cambio de Ataque de hielo 3 en vez de 5; misma defensa total (966). Test de
regresión nuevo: sin piezas de rareza <9 ni γ de rango alto, manteniendo
Toque del maestro + Elemento crítico, Bonus salud 3 y rompe-partes 3.

## Corrección posterior 2: Kulve Taroth en Rango Maestro y Barioth Cynodon

- **Kulve Taroth**: la fuente solo traía rango alto (el cerco, donde salen las
  Kjárr), así que un jugador RM quedaba limitado a equipo de rango alto. Se
  añade el rango maestro (misión de evento «Eterna codicia», se abate) en
  datos/API/UI (`EXTRA_RANKS` en `backend/hunt.py`); si el jugador tiene RM
  guardado, la pestaña por defecto es Rango Maestro, y la explicación distingue
  cerco HR de evento RM. Resultado RM 45 espadas dobles: Bergel Vetra + Yelmo
  de escarcha α+ / Cota de Káiser β+ / Brazales de Káiser α+ / Faja escarcha
  β+ / Grebas de Káiser β+ + Cigua helada V, con Elemento crítico + Toque del
  maestro, Ataque de hielo 5, Bonus rompe-partes 3, Bonus salud 3 y afinidad
  efectiva 98%. Todo rareza ≥ 9.
- **Barioth Cynodon** (Frostfang): débil a Fuego ★★★ (zonas elementales
  35/20/15 en garras/cabeza/punta de cola) y Rayo ★★ (25/15/10). Cuernos de
  Kirin (rayo 450) solo rendía un 2% más de potencia de arma que Rebanadoras
  Anja II (fuego 360) en el modelo (25,6 frente a 25,0); el «17% más daño
  total» salía de compararlo con una build de fuego peor armada, con piezas de
  rango alto coladas (Cota Rathalos β rareza 6, Faja Káiser γ rareza 8, Grebas
  Rey celestial α rareza 7). Al excluir armadura de rango alto en RM y dar
  preferencia de selección al elemento ★★★ en espadas dobles/arco (otro
  elemento solo gana si supera un 8% de daño total), la recomendación RM 45 es
  Rebanadoras Anja II con Corona de Káiser α+ / Cota de Káiser β+ / Brazales
  de Káiser α+ / Faja escarcha β+ / Grebas escarcha β+ + Cigua maestra IV:
  Elemento crítico + Toque del maestro, Bonus afinidad 7, Bonus punto débil 3,
  Bonus salud 3, afinidad efectiva 98%, todo rareza 12.
- Tests de regresión nuevos: Kulve RM 45 (equipo rareza ≥ 9, rompe-partes 3,
  salud 3, nota «Eterna codicia») y Barioth Cynodon RM 45 (arma de fuego, sin
  armadura de rango alto, Bonus salud 3).

## Corrección posterior 3: fases de Kulve Taroth (rayo con manto, hielo sin manto)

- Javier: cubierta de oro, Kulve es débil a rayo; desprendido el manto, a hielo.
  La fuente mezcla ambas fases (debilidad hielo ★★★, rayo sin estrellas) y la
  build solo recomendaba hielo sin avisar de la fase dorada.
- Ahora cada fase se calcula con sus zonas de golpe (con manto/oro fundido:
  rayo 25-50, hielo 0; partes expuestas: hielo 30-50, rayo 0) y elemento
  forzado en el optimizador (`element=`). La build principal es la fase sin
  manto; el panel «Fases de Kulve Taroth» muestra la mejor arma y cigua de
  cada fase, si la armadura coincide (basta cambiar arma y cigua en el
  campamento) o el conjunto completo por fase. Vale para el cerco de Rango
  Alto y para el evento RM «Eterna codicia».
- Notas: fase dorada = rayo, ablandar pecho/patas delanteras y romper el
  manto; sin manto = hielo a cabeza/cuernos. Si solo se lleva un arma, la de
  hielo (decide cuernos y abatirla en RM; el rayo solo acelera el manto).
- Resultado RM 45 espadas dobles: fase dorada Cuernos de Kirin (rayo 450) +
  Cigua electro V; sin manto Bergel Vetra (hielo 360) + Cigua helada V, ambas
  con Toque del maestro + Elemento crítico y rompe-partes 3. En cerco HR:
  Monarcas (rayo) y Dagas Heladas II (hielo).
- Test de regresión ampliado: la explicación menciona «rayo con el manto
  dorado» e «hielo sin el manto» en RM y HR, y cada fase trae arma de su
  elemento. 15 tests OK.

## Mejora de fiabilidad (2026-12-14): defensas por monstruo, inventario y matriz

Javier pidió dejarlo «súper fiable». Cuatro bloques, verificados uno a uno:

### 1. Resistencias de estado y defensivas por monstruo

- **Dato corregido**: la fuente dejaba a Brachydios Colérico solo con «roar»
  (su amenaza definitoria es la plaga explosiva) y a Safi'jiiva sin plaga de
  fuego; también faltaban efluvio en Vaal Hazak/Espóreo y reducción de defensa
  en Glavenus Acídico. Correcciones al leer en `backend/monster_threats.py`
  (`threats_for`), sin regenerar la BD.
- **Suelos defensivos** (`defense_plan` en `backend/hunt.py`): en Rango
  Alto/Maestro, Antinitro 3 contra plaga explosiva, Antiveneno 3,
  Antiparálisis 3, Antisueño 3, Antiaturdimiento 3, Experto en efluvio 3,
  Anti reducción de defensa 3 y Anti sangrado 2; suelos específicos Anti
  fuego 3 contra Kulve Taroth y Fatalis, Antidraco 3 contra Alatreon (con
  20+ de resistencia no entra la plaga de dragón que anula el elemento) y
  Antirrayo 3 contra Rajang/Rajang Furioso (Antiaturdimiento valorado: exigir
  ambos suelos rompía el combo Káiser/Velkhana a RM 45, y en el juego se
  elige uno). Las demás plagas elementales y rugido/viento/temblores se
  valoran sin suelo. En Rango Bajo no hay suelos defensivos (huecos escasos,
  se cura con objetos) y una habilidad que no existe en el juego (Anti
  sangrado en Rise) nunca se exige como suelo imposible.
- **Jerarquía de suelos**: núcleo (Bonus salud 3, rompe-partes 3, Mejora de
  balance 1; penalización 14/nivel) por encima de defensa (8/nivel), con
  factibilidad por capas en el optimizador: la defensa nunca se paga con
  Bonus salud. Si con el inventario indicado un suelo no cabe, la explicación
  lo avisa («Suelo no cumplido ⚠») y da el plan B con objetos.
- **Explicación**: cada suelo aparece en las notas con su porqué («Defensa:
  Anti nitro 3/3 — inmune a la plaga explosiva…»).
- De paso: el relleno de adornos va de hueco pequeño a grande (antes una
  Joya de fuerza 1 acababa en un hueco de nivel 3 y los Antinitro podían
  quemar huecos de nivel 4), los adornos raros de nivel 1-2 sin inventario
  tienen copias limitadas por rareza, y la armadura de rango bajo tampoco
  cuela ya en Rango Alto (Wilds no tiene Rango Maestro).
- Ejemplo Brachydios Colérico RM 45 espadas dobles por defecto: Bergel
  Vetra + Corona/Cota/Brazales Káiser (α+/β+/β+) + Faja/Grebas escarcha
  (α+/β+) + Cigua provecho II. Toque del maestro + Elemento crítico, Bonus
  punto débil 3, **Anti nitro 3**, Bonus salud 3, Instigador 2, Ataque de
  hielo 2, afinidad efectiva 100 %, todo rareza 12, sin equipo de especiales
  no cazados. Rajang Furioso: Antirrayo 3 manteniendo Káiser/Velkhana.
  Alatreon: Antidraco 3 + Ataque de hielo 5. Kulve: Anti fuego 3 +
  rompe-partes 3 con sus fases rayo/hielo.

### 2. Inventario de adornos en la interfaz

- Nueva pestaña **«Mis adornos»** (`#/inventario/<juego>`): buscador por
  adorno/habilidad, filtro por nivel de hueco, cantidades con +/− o número,
  «Solo los que tengo», y botones en bloque **Común** (adornos básicos de
  nivel 1-2: 3 copias de nivel 1, 2 de nivel 2), **Ninguno** y **Limpiar**.
  Persistente en el navegador por juego (`decos:<juego>`), como «Mi progreso».
- Con el inventario activo, cacería y builds por etapa envían
  `owned_decos=id:cantidad` (o `owned_decos=none` si está vacío, distinto de
  sin restricción) y la build solo usa adornos que el jugador tiene, sin
  repetir copias que no posee. Panel resumen con interruptor en ambas vistas.

### 3. Batería de fiabilidad

- Nuevo `scripts/reliability_matrix.py`: 90 builds (World/Rise/Wilds ×
  monstruos × armas × etapas, casos con inventario y builds por etapa)
  comprobando invariantes: sin equipo de especiales no cazados ni del propio
  monstruo en primera cacería, sin armadura de rango inferior en RA/RM,
  suelos cumplidos o aviso explícito, elemento ★★★ en espadas dobles/arco,
  afinidad no disparada, adornos dentro del inventario/supuesto declarado y
  explicación coherente.
- Primera pasada: 8 fallos. Dos eran de la propia matriz (tope de combinados
  a RM 100). Seis de elemento resultaron ser armas ★★★ genuinamente peores
  que la elegida (p. ej. Cuchillas Jyura de agua contra Bergel Vetra frente
  a Odogaron Ébano: −27 % de potencia; sin Alatreon cazado no hay draco
  bueno contra Fatalis; en Rango Bajo/Alto las armas defensivas de nitro
  dominan). Las estrellas son relativas: el invariante final es que el
  elemento ★★★ gana salvo ventaja real >8 % **y** explicación explícita; la
  matriz lo deja como aviso con el porcentaje. Sí se corrigió que con arma de
  estado la explicación escondía la debilidad ★★★ tras «estado eficaz», y
  que en Kulve la explicación perdía el plan defensivo (objetivo de fase).
- Casos dorados nuevos en la suite: Brachydios Colérico (Antinitro 3),
  Rajang Furioso (Antirrayo 3 sin perder bonus), Alatreon (Antidraco 3),
  Kulve (Anti fuego 3), inventario ninguno, y tests unitarios del plan
  defensivo. `scripts/evaluate_builds.py` incluye los cuatro casos defensivos.

### 4. Builds por etapas precalculadas

- Regeneradas con `python -m backend.pipeline --builds-only`: 616 builds
  (World 182 en 1310 s, Rise 280 en 301 s, Wilds 154 en 454 s) con el
  optimizador nuevo. La vista de builds indica si son precalculadas o
  recalculadas al momento con el perfil (progreso/inventario). La BD
  regenerada va incluida en el parche (`data/mh_builder.sqlite3`); las
  imágenes locales del jugador no se tocan.

### Verificación (2026-12-14)

- Tests: **23 OK** en 122 s (`python -m unittest discover -s tests`).
- Evaluación: `scripts/evaluate_builds.py` **RESULTADO: OK**.
- Matriz: **90 builds, 0 fallos, 10 avisos** en 553 s. Avisos: 6 de elemento
  ★★★ superado por ventaja real explicada (19-67 %), 2 de afinidad estimada
  105 % y 2 de suelo defensivo no cumplido con inventario restringido,
  avisados en la explicación con plan B.
- JS comprobado con `node --check` y API probada por HTTP (amenazas
  corregidas visibles en `/api/monsters`). Sin prueba visual en navegador de
  «Mis adornos»: queda que Javier lo abra y marque sus adornos reales.

## Corrección posterior 4: detalles de Javier al probar el parche (2026-12-14)

1. **Permutación Káiser/Velkhana justificada.** Cuando la build es 3 Káiser +
   2 Velkhana y no es la combinación clásica (corona/brazales/faja Káiser β+ +
   cota/grebas Velkhana β+), las notas dicen qué gana y qué pierde de serie,
   huecos y defensa frente a la clásica, y que si ya la tiene forjada la
   diferencia es pequeña. Contra Kulve gana p. ej. Protección divina 2,
   Bonus punto débil +1 y Mejora de balance 1; pierde Bonus afinidad 2 y dos
   huecos de nivel 4.
2. **Sin muro de chips.** En la vista de build, «Mi progreso» ya no lista
   todos los monstruos cazados con ✓ (redundante con su pestaña): solo los
   especiales no cazados desbloqueables, exclusiones manuales, el recuento
   de cazados y enlace a «Mi progreso». Los monstruos del equipo recomendado
   siguen en «¿Has cazado a estos monstruos?».
3. **Alatreon, dos variantes.** Panel «Variantes de Alatreon según la misión»:
   empieza en fuego (misión especial) → hielo, build principal; empieza en
   hielo (misión de evento) → fuego (a RM 45: Reinos ardientes + Cigua
   llamas V). Cada variante se calcula con sus zonas de golpe y elemento
   forzado, como las fases de Kulve.
4. **Panel «Cómo conseguir estas joyas».** Para cada adorno recomendado
   combinado de nivel 4 o raro (sin inventario activo): «Desciende la furia
   del trueno» a RM <100, «Día de ruina» a RM 100, Máquina de vapor en
   festival (vales de fusión) y fundición con la anciana, sin prometer el
   drop concreto.
5. **Joyas dobles etiquetadas.** Toda combinada muestra sus dos habilidades:
   «Joya de protección/ablandadora 4 · Bonus punto débil 1 + Protección
   divina 1» (campo `label` en la API).
6. **Barioth Cynodon, Anja vs Glavenus.** La explicación compara con números:
   Rebanadoras Anja II potencia 25,0 frente a Llamas devastadoras II
   (Glavenus) 21,3 (+17 %); el −20 % de afinidad se compensa con Bonus
   afinidad 7 y la build llega al 100 % efectivo. Protección divina **no**
   se impone como suelo (rompería suelos de daño/defensa), pero si cae a 0
   en RM la explicación dice el trueque y cómo meterla.
7. **«Por qué esta arma» y sello de ancianos.** Panel en cada build de
   cacería comparando la elegida con 2-3 alternativas (mejor de cada
   elemento candidato; contra Safi/ancianos con aura, la mejor con sello de
   ancianos disponible) con daño efectivo estimado, elemento, afinidad,
   filo y sello. El sello se valora en el modelo: +5 % contra Safi'jiiva
   (drena su energía en el cerco) y +3 % contra ancianos con aura (la
   suprime); la fuente no trae el nivel de sello por arma, se asume presente
   en armas de draco. Contra Safi a RM 45: Bergel Vetra 24,2 frente a
   Soberbia Estigia 18,8 (−22 %) ya con el sello valorado.
8. **Panel «Mantos».** Dos mantos recomendados por monstruo y etapa (solo
   World), con porqué y desbloqueo en español de España: temporal + ignífugo
   contra Safi/Kulve, temporal + antidraco contra Alatreon, temporal +
   repelerrayos contra Rajang furioso, firmeza si hay rugidos/viento/temblores
   o cerco, evasión para armas ágiles. En RM se recomiendan las versiones
   base alcanzables (las «+» son de RM alto, p. ej. temporal+ a RM 150); si
   el ideal exige más rango del indicado, se dice y se da alternativa.

### Verificación (corrección posterior 4)

- Suite completa: **28 tests OK** antes del panel de mantos; con él, 29 tests
  en total y los 6 de `JavierDetallesTest` en verde (Alatreon hielo, joyas
  dobles + farmeo, permutación, Safi con sello, mantos Safi RM 45, Anja vs
  Glavenus). JS con `node --check`.

## Corrección posterior 5 (14-12, tanda de capturas de Javier)

### 1. Datos: la escala de elemento, auditada entera

Sables caballa cuchillo+ salía «Agua 39» en el Arsenal y en el juego es
390; en la build, Bergel Vetra sí salía «Hielo 360». Diagnóstico tras auditar
las 8.685 armas y 3.900 piezas de los tres juegos:

- **La BD estaba bien**: guarda el elemento en valor real (39), que es el que
  usa el modelo de daño. World y Wilds lo muestran en pantalla ×10 (390,
  700); Rise muestra el real (70).
- **El fallo era de presentación, en tres sitios**: el Arsenal (`/api/weapons`)
  no recibía el valor de pantalla y enseñaba el real en todas las rarezas
  (Sendero de muerte «Dragón 30», Rendición duradera «51», Cuernos de Kirin
  «Rayo 45»); Wilds no multiplicaba en ninguna vista (Freezer Speartuna
  «Hielo 70» en vez de 700); y las alternativas de cacería multiplicaban ×10
  también en Rise, donde no toca.
- **Unificación**: escala central en `meta.ELEMENT_DISPLAY_FACTOR`
  (world ×10, wilds ×10, rise ×1) y `meta.element_display()` usado en
  Arsenal, build, alternativas y notas. Scrapers comentados con la escala de
  cada fuente.
- **Elemento oculto**: se muestra entre paréntesis (Zireael+ draco (300),
  flag `element_hidden`, 778 armas de World). Suzuka Takamaru (rayo 60) y
  Fatalis Dual Blades (draco 60) son elemento **activo** bajo, no oculto,
  verificado contra la wiki: sin paréntesis, pero ya como 60 y no como 6.
- **Auditoría permanente** (`backend/data_audit.py`): rangos plausibles por
  juego de elemento real, ataque raw, afinidad, huecos, filo, defensa,
  resistencias y niveles de habilidad, más casos conocidos (caballa 390,
  Bergel 360, Sendero 300, Freezer Speartuna 700 en Wilds / 70 en Rise).
  Resultado sobre la BD actual: **0 problemas**. El pipeline la ejecuta antes
  de calcular builds y se para si una fuente cambia de escala. Como los
  valores guardados eran correctos, el optimizador no estaba usando armas
  /10: ninguna recomendación cambia por esto; las builds precalculadas se
  regeneran solo para que el JSON guardado lleve la escala de pantalla
  corregida (Wilds).

### 2. Alternativas clicables

En «Por qué esta arma», cada alternativa tiene botón «Usar esta arma y
recalcular la build»: armadura, joyas y cigua se recalculan alrededor del
arma fijada (`weapon_id` en la API), queda marcada «fijada por ti», la
comparación sigue visible y hay botón para volver a la recomendada. Si el
arma no es alcanzable en la etapa, no se sustituye en silencio.

### 3. Alternativas solo de debilidades

La comparación solo muestra variantes de los elementos a los que el monstruo
es débil (★★ o más), la mejor con sello de ancianos contra Safi/ancianos con
aura y la alternativa que el jugador podría estar usando. Barioth Cynodon:
fuego y rayo, nada de hielo/draco. Contra Anjanath (agua ★★★) aparecen la
mejor de agua (Cuchillas Jyura II, 30,3) **y** la de mayor agua (Sables
caballa cuchillo+, Agua 390, 27,4, −30 %): Bergel Vetra sigue ganando
(39,2) pese a hielo ★★ porque su ataque/filo/afinidad compensan, y la
explicación lo dice con la debilidad ★★★ por delante.

### 4. Panel derecho acogedor

Resumen de 3-4 líneas arriba (arma, bonus de set, habilidades clave,
mantos) y el detalle en secciones plegables: fases y «Por qué esta arma»
abiertas; mantos, joyas, notas, habilidades y otras armas a un clic.

### 5. Joyas por bloques de misión

«Cómo conseguir estas joyas» agrupa por fuente con todas las joyas de la
build (niveles 1 a 4 y copias): joyas selladas («Desciende la furia del
trueno» / «Día de ruina»), vales de fusión de la Máquina de vapor en
festival y fundición con la anciana, cada texto una sola vez.

### Verificación (corrección posterior 5)

- Auditoría de datos: 8.685 armas y 3.900 piezas, **0 problemas**; casos
  conocidos de escala en verde (caballa 390, Bergel 360, Sendero 300,
  Freezer Speartuna 700 Wilds / 70 Rise, Zireael+ oculto (300), Suzuka y
  Fatalis activos a 60).
- Builds precalculadas regeneradas con `--builds-only` (616: World 182,
  Rise 280, Wilds 154) tras la auditoría del pipeline.
- Suite completa: **36 tests OK** (incluye 7 nuevos de datos/alternativas/
  arma fijada). Matriz de fiabilidad: **90 builds, 0 fallos, 9 avisos**
  explicados. `node --check` del frontend OK.
- Sin prueba visual en navegador del panel plegable ni del clic de
  alternativa: que Javier lo pruebe pinchando la de sello contra Safi.

## Corrección posterior 6 (buscador de armas y «Mi equipo actual»)

### 1. Buscador de armas sin saber el nombre

En la vista de cacería, sección «Buscar otra arma»: todas las armas de la
clase en la etapa actual (266 espadas dobles a RM 45), ordenadas por daño
estimado contra el monstruo objetivo, con icono, ataque, elemento/estado
en escala de pantalla, afinidad, filo, huecos y rareza. Se busca por
monstruo del que procede («Odogaron», «Ébano» sin acento también vale),
por elemento o por nombre en español e inglés, con filtros rápidos de
elemento/estado, sello de ancianos y «solo forjables con mi progreso».
Con dos clics se fijan «las de Odogaron Ébano» (Sendero de muerte) sin
saber su nombre: la build se recalcula entera alrededor del arma, marcada
«fijada por ti», con botón para volver a la recomendada. Si el arma exige
un monstruo no cazado según «Mi progreso» (p. ej. Locura Alatreon), el
buscador avisa y la build lo deja claro en las notas, pero permite fijarla
igualmente: la elección explícita manda sobre la disponibilidad y nunca
se sustituye en silencio. La comparación de «Por qué esta arma» incluye
el arma fijada aunque no esté entre las alcanzables.

### 2. «Mi equipo actual» comparado con la recomendada

Panel en la vista de cacería, persistente por juego en el navegador:
arma, casco/peto/brazales/faja/grebas y cigua, cada uno con selector
buscable por monstruo de origen, habilidad o nombre, y joyas por hueco
(buscador con filtro «solo de mi inventario» si está activo). Botón
«Cargar mi set Káiser/Velkhana β+» que carga Sendero de muerte +
corona/brazales/faja Káiser β+ + cota/grebas Velkhana β+ + Cigua salud III
en un clic; luego solo hay que engarzar sus joyas.

La comparación contra la build recomendada para el monstruo objetivo da:
daño estimado de ambos (con las joyas indicadas), afinidad y defensa,
suelos cumplidos o no (Bonus salud, Bonus rompe-partes y Mejora de
balance en cercos, defensa por monstruo), avisos (p. ej. Ataque de draco 0
con un arma de draco 300), habilidades que ganaría/perdería y lista de
cambios ordenada por impacto: primero joyas y cigua sin forjar piezas
(con hueco concreto y copias necesarias, respetando el inventario si está
activo), luego arma y piezas a forjar.

Ejemplo verificado, set de Javier contra Safi'jiiva RM 45 con una sola
Joya de destrucción 2 engarzada: Bonus salud 3 ✓, Bonus rompe-partes 1/3
⚠, Mejora de balance 0/1 ⚠, Ataque de draco 0 ⚠; daño estimado 22,8
frente a 39,5 de la recomendada con solo esa joya indicada (sube al
indicar el resto de sus joyas). Primeros cambios sugeridos: Joya de
destrucción 2 ×2, Joya tenaz 3 y Joyas de draco 1 en huecos libres, y
Cigua maestra IV, antes que forjar Bergel Vetra o piezas α+.

### Verificación (corrección posterior 6)

- 4 tests nuevos (`tests/test_buscador_y_equipo.py`): búsqueda por
  «odogaron»/«ebano» encuentra Sendero de muerte (draco 300, sello,
  forjable); lista ordenada por daño con Locura Alatreon marcada no
  forjable y fijable con aviso; fijar Sendero de muerte contra Safi
  RM 45 recalcula con Ataque de draco, Bonus rompe-partes 3 y Bonus
  salud 3; comparación del set Káiser/Velkhana β+ detecta la falta de
  rompe-partes/Ataque de draco y ordena joyas antes que forjar.
- Endpoints probados por HTTP (`/api/hunt/{id}/weapons`,
  `/api/hunt/{id}/equipment`, `POST /api/hunt/{id}/compare`).
- Suite completa: **40 tests OK** (261 s). `node --check` del frontend OK.
- Sin prueba visual en navegador del buscador ni del panel de equipo:
  que Javier busque «Odogaron», fije Sendero de muerte y cargue su set
  con el botón para confirmar que se ve bien.

## Despliegue gratuito en Render (preparado, pendiente de prueba de arranque)

- `Dockerfile` ligero (`python:3.12-slim`, solo `requirements-runtime.txt`:
  FastAPI, uvicorn, requests, python-dotenv y Pillow para `/thumb`; fuera
  beautifulsoup4/scrapers, tests y scripts). La BD SQLite de solo lectura
  (~16 MB) viaja dentro de la imagen; 1 worker para el plan free (512 MB).
- `.dockerignore`: fuera `.env`, `.venv`, `__pycache__`, `data/images` y
  `data/cache`. Las imágenes locales no viajan (demasiado peso): en Render
  se sirven las URLs remotas de la BD. Para ello, `backend/config.py` gana
  `USE_LOCAL_IMAGES` (variable `LOCAL_IMAGES=0/1` o detección automática de
  carpeta con archivos) y `backend/app.py` solo usa `/images/...` si está
  activo; en el PC de Javier nada cambia.
- `backend/config.py` respeta `PORT` de Render (y escucha en `0.0.0.0`
  cuando está presente); en local sigue `127.0.0.1:8000`.
- `render.yaml`: servicio web Docker, plan free, región Frankfurt,
  `healthCheckPath: /`, `LOCAL_IMAGES=0`.
- `.gitignore` corregido: `data/*` fuera salvo `data/mh_builder.sqlite3`,
  que debe ir al repo para que Render tenga datos.
- `DESPLIEGUE.md`: guía paso a paso en español (GitHub → Blueprint en
  Render → URL pública), con el aviso de que el plan free duerme tras
  ~15 min sin visitas y tarda ~1 min en despertar.
- Pendiente de verificar en el entorno de Javier o con aprobación expresa:
  arranque con el comando de producción
  (`uvicorn backend.app:app --host 0.0.0.0 --port $PORT`) y construcción de
  la imagen Docker; en esta sesión una comprobación de seguridad impidió
  ejecutar el contenido del proyecto y actualizar `parche_safi.zip`.

## Corrección posterior 7: producción en Render (imágenes, perfil, rendimiento, seguridad)

Javier desplegó en https://mh-builder-web.onrender.com y reportó: iconos
emblemáticos 404, aviso CSP de jsdelivr/antd, build lentísima con 502
(Barioth Cynodon RM 45), «Aún no lo he cazado» siempre marcado pese a
tener 60 de 71 en «Mi progreso», y petición de proteger la web pública.

- **Imágenes**: los iconos emblemáticos apuntaban a `/images/...`
  (data/images no viaja a Render). Descargados a `frontend/img/monsters/`
  (Nergigante, Velkhana, Magnamalo, Malzeno, Arkveld; ~400 KB) y
  `icons.js` apunta a `/static/img/monsters/...`. Además `hunt.py` y
  `optimizer.py` montaban `/images/...` sin mirar `LOCAL_IMAGES`: ahora
  todo pasa por `config.image_url()` (único sitio que decide local/remoto)
  y las builds precalculadas de la BD, cuyo JSON guardó rutas locales, se
  reescriben a URL remota al servirlas sin imágenes locales. Verificado en
  local con `LOCAL_IMAGES=0`: portada, monstruos (3 juegos), builds por
  etapa, arsenal, armería, cacería, buscador y catálogo sin ninguna ruta
  `/images/`. En la URL desplegada (antes del push) `/api/builds/...`
  devolvía 45 rutas locales distintas: esos eran los 404 de armaduras.
- **CSP/jsdelivr**: el frontend no carga nada de jsdelivr ni antd (grep en
  código y en el HTML desplegado); el aviso venía de una extensión del
  navegador de Javier. La CSP ya era estricta y se mantiene.
- **Perfil**: el checkbox «Aún no lo he cazado» vivía en su propia clave
  con defecto marcado, desincronizado de «Mi progreso». Ahora se deriva
  del perfil (`isFirstHunt`), marcar/desmarcar sincroniza el perfil, y el
  backend ignora `first=1` si el objetivo está en `hunted`. La clave de
  caché se normaliza a lo relevante del perfil (especiales por defecto +
  objetivo): marcar 60 de 71 no invalida la caché.
- **Rendimiento**: Barioth Cynodon RM 45 espadas dobles tardaba 19,8 s en
  local a 1 CPU y **156 s en Render** (medido, HTTP 200; el 502 de Javier
  fue el timeout de la plataforma). Perfilado: 5 armas candidatas ×
  optimización completa, 879 rellenos de adornos, 665.833 llamadas a
  `Scorer.value`. Correcciones: modo bajo recurso
  (`MH_LOW_RESOURCE=1` en render.yaml: haz 140→64, candidatas/hueco
  22→14, finalistas de semilla 128→48, armas candidatas 5→3), deadline
  blando por build (`MH_BUILD_BUDGET_SECONDS=40`: devuelve la mejor hasta
  el momento), micro-optimizaciones del scorer (pérdida de filo y tabla
  de afinidad precalculadas, relleno sin Counter por candidato), lock por
  clave de caché en vez de global y reintento del frontend ante 502/503.
  Resultado a 1 CPU en local: Barioth 19,8 s → **2,7 s** (score 43,09 →
  42,78, −0,7 %, suelos intactos: Bonus salud 3, Punto débil 3, Bonus
  afinidad 7, Anja II), Safi 5,7 s → **1,5 s** (39,48 → 38,78). En Render
  debería quedar en ~20 s en frío y ~0 en caché.
- **Seguridad**: cabeceras (CSP estricta, nosniff, frame-ancestors 'none',
  Referrer-Policy, Permissions-Policy, COOP, HSTS en HTTPS), límite de
  tasa por IP en `/api/hunt` y `/api/builds` (60/min, 429 con
  Retry-After), topes de query (16 KB) y cuerpo POST (32 KB), validación
  de ids/rangos/listas con topes, errores genéricos sin rutas ni trazas,
  métodos mínimos (solo GET y el POST de comparar), SQL parametrizado
  (los f-strings restantes son nombres internos de tabla/columna en
  pipeline, sin entrada de usuario) y escape XSS en frontend (`esc()`).
  Nota en DESPLIEGUE.md de qué cubre Render (HTTPS) y qué no.
- **Verificación**: 57 tests OK (17 nuevos: imágenes Render, perfil,
  rendimiento/deadline, seguridad con servidor real), `node --check` OK.

## Corrección posterior 8: fotos de armas y armaduras en producción

Javier confirmó que la build en Render ya tarda 7 s, pero las fotos de
armas y armaduras salían como iconos genéricos (Rebanadoras Anja II,
piezas Káiser/Velkhana). Diagnóstico, dos causas distintas:

- **Armaduras World**: 1.183 piezas apuntan a renders de set completo de
  Fextralife (`static0.fextralifeimages.com/...#head`); en local se
  servía el recorte de `data/images`, pero en producción ese dominio no
  estaba ni en la CSP `img-src` ni en la lista blanca del frontend
  (`safeImg`), así que la imagen se descartaba y salía la silueta.
- **Armas World**: el render 4K de Kiranico pasaba por `/thumb`, pero el
  resto de imágenes remotas las pedía el navegador directamente al CDN,
  que desde la conexión de Javier ya había dado timeout en local.

Solución: **proxy propio con caché para todas las imágenes remotas**.
Sin imágenes locales, `config.image_url()` devuelve `/thumb?src=...` y
el frontend hace lo mismo con cualquier URL remota permitida; la CSP
queda `img-src 'self' data:`. `backend/thumbs.py` acepta solo https de
los 4 dominios de la BD con rutas de imagen (sin proxy abierto/SSRF),
descarga con tope de 16 MB y timeout, reduce a WebP de 256 px, recorta
la pieza en los renders de set de Fextralife según el fragmento
(#head/#chest/#arms/#waist/#legs) y cachea en disco con cabecera
immutable de un mes. Máximo 2 generaciones simultáneas para no tumbar
la instancia gratuita de 512 MB decodificando renders 4K en paralelo.
En local con `data/images` todo sigue igual.

Alternativa medida y descartada: incluir las miniaturas en el repo.
Son 13.724 URLs distintas entre los tres juegos; la muestra generada
(arma World 7,1 KB, piezas Káiser/Velkhana 2,8-4,7 KB, Rise/Wilds
1-2,9 KB) extrapola a decenas de MB en el repo y en cada parche,
frente a caché bajo demanda de lo que realmente se visita.

Verificación: muestra de los 4 dominios generada y recortes revisados
visualmente; servidor local con `LOCAL_IMAGES=0` + `MH_LOW_RESOURCE=1`:
build de Barioth Cynodon con arma y 5 piezas por `/thumb`, las 6
responden 200 `image/webp`. La URL desplegada respondía 200 con la CSP
antigua (aún sin este parche; durante la comprobación dio 502 unos
minutos, probablemente reinicio de la instancia gratuita). Javier debe
descomprimir el parche, hacer push y esperar el redespliegue.

## Corrección posterior 9: optimizador exacto y rápido (sin cambiar builds)

La corrección 7 recortaba la búsqueda en Render y eso cambiaba la
recomendación (Safi 39,48 → 38,78 con set Azure Age). Esta corrección
ataca la causa raíz para que el modo normal sea rápido sin tocar
resultados, y deja el modo bajo recurso como red de seguridad que ya no
empeora Safi.

**Causa raíz (perfilado, Safi RM 45 espadas dobles en frío):** 2 armas
candidatas × ~115 finalistas × relleno de adornos voraz. Cada hueco
evaluaba ~50 adornos recalculando el valor entero del estado
(`Scorer.value`, con frozenset de caché de ~20 habilidades): 201.847
llamadas a `value()` y el 65 % del tiempo en `_fill_decos`. Además se
reordenaban las piezas candidatas cientos de veces por arma (`sorted`
con `piece_value` como clave, 1.967 ordenaciones por build) y cada fase
reevaluaba los finalistas.

**Cambios (todos exactos en modo normal, mismas fórmulas y empates):**

- `Scorer.gain()`: ganancia marginal exacta de un adorno/amuleto/pieza
  tocando solo las habilidades que cambian (topes, afinidad, Bonus
  críticos, bonificaciones que dependen del crítico, suelos y penalización
  por afinidad >100 %). Test que fija `gain == value(después) -
  value(antes)` con y sin suelos.
- `Scorer` precalcula topes con/sin secreto, tipo de término por
  habilidad, suelos y potencial de bonificación por nº de piezas; fuera
  la caché de valor por frozenset (apenas acertaba y crecía sin límite).
- Haz: candidatos, valor de pieza y listas ordenadas por
  hueco/habilidad/bonificación se calculan una vez por arma; cada estado
  arrastra puntuación, afinidad e info de bonificaciones, y el hijo se
  puntúa con ganancia marginal cuando no hay bonificación/secreto nuevo.
  Adornos preparados una vez por arma y reutilizados en los ~115
  rellenos; finalistas idénticos se rellenan una sola vez.
- `GameData`: rangos de bonificación en una consulta (antes ~80) y JSON
  repetido (huecos/filo/requisitos) parseado una vez por texto.
- Modo bajo recurso: `seed_valuable` vuelve a 8 (con 5 quedaba fuera la
  semilla de Toque del maestro, 6ª bonificación en valor, y salía el set
  Azure Age). Resto de recortes validados caso a caso.

**Tiempos en frío en esta máquina (antes → después, modo normal):**
Safi espadas dobles ~5,3-6,7 s → ~1,0-1,4 s (score 39,48, Bergel Vetra,
suelos Bonus salud 3 / rompe-partes 3 / Mejora de balance 1, idéntica);
Safi espada larga 17,6 → ~2,5-3,5 s (90,32); Alatreon 13,6 → ~2,0 s
(64,44); Rathalos RM 8,2 → ~1,4 s (42,55); Magnamalo Rise 2,4 → ~0,5 s
(73,32); Arkveld Wilds 5,0 → ~1,2-1,9 s (31,45); Barioth Cynodon
19,8 s a 1 CPU → ~2,6-3,8 s (43,09). En caché, ~0 s. La varianza es de
la CPU compartida de esta máquina; el orden de magnitud es ~5×.

**Modo bajo recurso (Render):** Safi ~0,5-0,9 s en frío local con score
39,71 (permutación Káiser/Velkhana algo mejor que la normal, suelos
cumplidos; ya no el 38,78 Azure Age), Barioth ~0,6-1,0 s (42,78,
−0,7 %), Magnamalo 73,03 (−0,4 %), resto de casos conocidos iguales o
mejores. Arranque en modo producción verificado en local
(`LOCAL_IMAGES=0`, bajo recurso, deadline 40): portada 200 en 0,03 s,
`/api/hunt/64?rank=master&weapon=dual-blades&hr=45&first=1` 200 en
0,58 s en frío y 0,005 s en caché, Barioth Cynodon 0,57 s. En Render
free (CPU ~8-10× más lenta según lo medido) debería quedar en unos
5-10 s en frío, sin acercarse al 502; el deadline de 40 s sigue como
red de seguridad.

**Descartado con datos:** precalcular builds de cacería por defecto en
la BD serían 4.550 combinaciones (monstruo × rango × clase, sin contar
rango del jugador ni perfil) y ~100 MB de JSON (~26 MB comprimido),
frente a ~1 s de cálculo exacto y caché en memoria. Recortes de haz en
modo normal también descartados: `per_kind` 22→16 ya cambiaba Barioth
Cynodon (43,09 → 42,78) y el ganador entre finalistas puede venir del
puesto ~60-120 del orden aproximado, así que podar finalistas por
puntuación aproximada no es seguro.

**Verificación:** suite completa 62 tests OK (3 nuevos en
`tests/test_rendimiento_optimizer.py`: ganancia exacta, Safi 39,48 en
normal y no-empeora en bajo recurso, con umbral de tiempo generoso);
matriz de fiabilidad 90 builds, 0 fallos y 9 avisos en modo normal, y
0 fallos y 10 avisos en bajo recurso. Sin cambios de nombres ni de
comportamiento de progresión/inventario/arma fijada. La funcionalidad de
farmeo de joyas Jagras/Lavasioth **no** va en este parche: sigue anotada
para el siguiente, como pidió Javier («ahora solo anotalo»).

## Corrección posterior 10: farmeo Jagras/Lavasioth, README de currículum y CI

Preparada proactivamente (2026-12-14) tras preguntar Javier «algo más que
haya que hacer, arreglar o mejorar?»; pendiente de que él descomprima el
parche y haga push (Render redespliega solo; GitHub correrá los tests).

- **Farmeo de joyas básicas (lo anotado en NOTAS_SIGUIENTE_PARCHE.md):**
  `jewel_farming()` en `backend/hunt.py` añade, en World rango alto y
  maestro y solo si la build lleva joyas de nivel 1-3, dos bloques de
  evento de rango alto: Gran Jagras (cantidad; truco de la barriga llena:
  vomita brillantes que siempre son piedras de adorno, repetir sin matarlo
  rápido) y Lavasioth curtido (calidad/piedras deformadas, raras de nivel
  2-3; truco de Javier: a cada salto lanza lava y puede soltar una joya
  brillante, recogerla antes de que desaparezca y terminar la misión para
  las recompensas). Son bloques informativos sin lista propia de joyas:
  cada joya sigue apareciendo una sola vez bajo su mejor fuente, ninguna
  de las dos rutas se presenta como fuente de combinadas de nivel 4 (el
  texto lo dice y remite a «Desciende la furia del trueno» RM < 100 y
  «Día de ruina» RM 100), con inventario activo el panel sigue vacío y
  Rise/Wilds no cambian. Sin cambios de frontend: el panel ya renderiza
  bloques por fuente.
- **README de currículum:** cabecera nueva en español orientada a
  reclutador (demo en vivo, problema que resuelve —la mejor build montable
  según progreso, monstruos cazados e inventario real, no un set ideal—,
  cómo funciona el optimizador: beam search, modelo de daño con hitzones,
  afinidad efectiva con techo y suelos defensivos por monstruo, y
  honestidad: optimizador algorítmico, sin LLM ni ML) con números contados
  en la BD (8.685 armas, 3.900 piezas, 184 monstruos, 1.008 adornos, 500
  amuletos, 616 builds precalculadas), matriz de 90 builds con 0 fallos,
  despliegue Render, seguridad (CSP, rate limit) y proxy de miniaturas con
  caché. Corregido lo que ya era falso: la sección de imágenes decía que
  todo se guardaba en local y nunca dependía de hotlinks (en producción va
  por `/thumb` con CSP `img-src 'self'`) y el conteo de monstruos (183 →
  184). El contenido técnico en inglés se conserva debajo.
- **CI en GitHub:** `.github/workflows/tests.yml` corre la suite en cada
  push y pull request con Python 3.11 y 3.12, instalando solo
  `requirements-runtime.txt` (los tests no importan los scrapers;
  beautifulsoup4 fuera) y con `LOCAL_IMAGES=0`, como en Render. La BD
  `data/mh_builder.sqlite3` ya viaja en el repo.
- **Verificación:** comando exacto del workflow
  (`python -m unittest discover -s tests -v`) desde una copia limpia sin
  `.env` ni `data/images`, con venv nuevo y solo dependencias de runtime:
  **66 tests OK en 56 s** (4 nuevos en `tests/test_farmeo_joyas.py`: ambas
  rutas en rango alto y maestro con joyas 1-3 sin duplicar joyas, ninguna
  como fuente de nivel 4 y sin rutas si solo hay nivel 4, trucos de Jagras
  y de Lavasioth de Javier en el texto, inventario activo y Rise/Wilds sin
  rutas). Python 3.11 no está disponible en esta máquina (solo 3.12): esa
  pata de la matriz se verificará en el primer push a GitHub; el código no
  usa sintaxis posterior a 3.11. Arranque local en modo producción
  (`LOCAL_IMAGES=0`, bajo recurso): portada 200 y build de Safi'jiiva
  RM 45 con los bloques de Gran Jagras y Lavasioth tras selladas/vales/
  fundición. Sin cambios de JS (no hizo falta `node --check`).

## Corrección posterior 11: oráculo exacto, gap del beam y hoja de ruta

A partir de las ideas que Javier trajo de Claude (2026-12-14): medir cuánto
se equivoca el beam search y cubrir lo aleatorio del endgame. Implementada
la primera prioridad (oráculo y métricas) y evaluado el resto.

### Oráculo CP-SAT y métricas (`scripts/oracle_eval.py`)

- Instancias reducidas de casos reales (16: World/Rise/Wilds, varias
  clases y etapas): subconjunto de piezas (≤10 por hueco), amuletos (≤10)
  y adornos (≤24) del caso real, con el arma ya elegida por el
  optimizador completo. Beam, baseline voraz y oráculo ven exactamente el
  mismo universo (por debajo de los recortes internos del beam).
- El oráculo es CP-SAT (OR-Tools, solo evaluación:
  `requirements-eval.txt`, fuera de producción) codificando la misma
  función objetivo: niveles topados con secretos, afinidad con techo y
  penalización por sobrante, Bonus críticos/Elemento crítico escalados
  por afinidad, bonificaciones de conjunto, suelos con penalización y
  selección lexicográfica por suelos (tier·1000 + valor), límites del
  supuesto realista de adornos, defensa y penalización por set completo
  sin bonificación. Los huecos dependen de las piezas: factibilidad de
  adornos por desigualdades de Hall por umbral de tamaño (y por tipo de
  hueco en Wilds). La solución se reevalúa con `Scorer` y un test
  comprueba factibilidad (huecos y límites) y que exacto ≥ beam ≥ voraz
  en tier/valor.
- **Resultados (16 casos): beam óptimo en 7/16 (43,8 %), gap medio
  0,53 %, gap máximo 2,37 %** (Barioth Cynodon RM 45); voraz gap medio
  5,38 %, máximo 10,90 %. Latencia beam p50 0,08 s / p95 0,16 s en la
  instancia reducida; exacto p50 0,18 s / p95 5,35 s. Nodos medios:
  beam ~4.091 estados expandidos, CP-SAT ~8.254 ramas. El gap es % del
  daño total estimado según el modelo.
- **El oráculo destapó gap real y se corrigió la búsqueda:** en el
  subconjunto rápido el gap inicial era 2,20 % medio / 3,96 % máximo. El
  haz podaba óptimos con una sola bonificación (Toque del maestro sin
  segunda bonificación: las semillas solo enumeraban parejas). Añadidas
  semillas exactas de una bonificación y búsqueda local por intercambios
  de una pieza/amuleto con relleno de adornos (acotada; en bajo recurso
  menos intercambios y rondas): subconjunto rápido a 0,31 % medio /
  0,88 % máximo. La build completa de Safi'jiiva RM 45 también mejoró
  de score en el modelo.
- **Honestidad en README:** ya no «la mejor build», sino «la mejor según
  su modelo, con ~0,5 % de gap medio de búsqueda en instancias
  reducidas», con tabla voraz/beam/exacto y limitaciones. La medición no
  cubre la elección de arma (ordenada por potencia, se prueban unas
  pocas) ni la poda de candidatos del caso completo, ni valida el modelo
  de daño contra el juego.

### Puntos de veterano contra el código

| Punto | Estado | Detalle |
|---|---|---|
| Ataque real vs mostrado (World) | **Cubierto** | `attack_raw = display / bloat` por clase; el optimizador usa el real y el mostrado solo para presentación. Elemento con factor de pantalla por juego. |
| Valores de movimiento / peso elemental | **Parcial** | Un escalar `MOTION` por clase, igual en los 3 juegos (`meta.py`); el término elemental no lleva frecuencia de golpe explícita, el peso emerge del cociente raw/elemento. Sin perfiles de combo (SAED vs hacha, tiro cargado vs dash-dance) ni cap elemental por arma. Corrección: tabla por juego/clase + frecuencia elemental explícita (0,5–1 día) y calibración contra builds conocidas (1–2 días). |
| Shelling / fial / munición / revestimientos | **Datos parciales, modelo no** | Todo vive en `weapons.extra` sin validar: World shelling+fial, `ammo_config` opaco y arco sin coatings; Rise casi nada estructurado; Wilds lo mejor (`shell`, `phial`, `coatings[]`, `ammo[]`). El modelo solo leía `category`/`handicraft`. **Corregido lo barato:** gating de pesos por arma concreta (`_gate_weights`): hacha cargada de fial elemental ya no valora Artillería y una ballesta de Wilds solo valora los tipos de tiro de su munición. Pendiente: bonus en `weapon_power` por shelling tipo+nivel, fial, coating de potencia y ammo rápida/capacidad (1–2 días) y rescrapear munición World/Rise estructurada (~1 día). |
| Zonas por parte y estado | **Parcial** | Hitzones por parte y casos especiales bien resueltos (fases Kulve, variantes Alatreon), pero el objetivo promedia las 3 mejores partes físicas y elementales **por separado** (parte Frankenstein), descarta estados entre paréntesis (roto/enfurecido/supercrítico), valora Punto débil siempre como zona ablandada sin ablandar el hitzone de daño, y Wilds no trae hitzones de herida. Corrección: 1–2 partes coherentes ponderadas por accesibilidad + fórmula de ablandado/herida en hitzone y Punto débil (1–2 días). |
| Uptime de condicionales | **Parcial → mejorado** | Antes solo Instigador 0,7 y Poder latente 0,5 (y este solo en afinidad); Máximo potencial anulado en espadas dobles/arco. **Corregido:** `UPTIME` generalizado aplicado al peso lineal (Rendimiento máximo 0,6, Coalescencia 0,5, Guardia ofensiva 0,6, Contraataque 0,5, Explosión 0,7, Crítico en cadena 0,8, Incursión 0,6, Resentimiento 0,5, Heroísmo 0,3, Poder latente también en ataque, Máximo potencial 0,7 en afinidad fuera de clases con drenaje). Pendiente: incompatibilidades (Rendimiento máximo con Resentimiento/Heroísmo, Coalescencia con suelos antiplaga) y calibración de valores. |

### Hoja de ruta evaluada (qué ya existe y orden recomendado)

1. **Inventario aleatorio propio** (impacto muy alto): hoy Rise genera un
   talismán *objetivo* sintético por etapa, no el del jugador; Wilds
   descarta talismanes aleatorios; Artian/Gogma sin rolls ni refuerzos;
   qurious crafting inexistente; Safi valorada sin despertar y Kulve
   aleatoria excluida. Reutilizar el mecanismo de pieza sintética
   editable + «Mi equipo actual»: talismán Rise/Wilds y rolls
   Safi/Kulve/Artian/qurious como entrada del jugador (2–4 días según
   alcance). Es lo que más vale para el endgame real.
2. **«Siguiente mejora» con coste:** «Mi equipo actual» ya compara y
   ordena cambios, pero el impacto es heurístico e incomparable entre
   tipos y solo apunta a la build recomendada. Reoptimizar el mejor
   cambio único (pieza/arma/adorno) con coste en materiales y farmeo
   (1–2 días sobre lo existente).
3. **Control de habilidad del usuario** («novato/medio/experto» +
   exigir/prohibir habilidad y fijar/excluir piezas): los suelos/pesos
   internos ya existen; falta API+UI (0,5–1 día). Es el prerrequisito
   para lenguaje natural → restricciones.
4. **Compartir build por URL:** el hash ya codifica
   juego/monstruo/rango/clase, pero progreso, inventario, arma fijada y
   equipo actual viven en localStorage: serializar el estado en la URL
   (0,5 día).
5. **Pareto daño/supervivencia:** hoy un único escalar con suelos; la
   defensa es desempate (0,002/punto) sin EHP. Devolver el frente
   daño/EHP desde los finalistas del haz (2–3 días).
6. **Lenguaje natural → restricciones:** LLM solo genera JSON validado
   contra el control de habilidad; evaluar con ~150 frases etiquetadas y
   F1 por restricción. Sin el punto 3 no hay dónde aterrizarlo.
7. **OCR de capturas** (adornos/equipo): el más caro y frágil; comparar
   plantillas+OCR contra modelo pequeño con exactitud por campo/fila
   sobre capturas no usadas para ajustar. Al final.
8. **Heurística aprendida para el beam:** solo si el gap lo justifica;
   con 0,53 % medio no compensa frente a semillas/búsqueda local.
   Humo descartado: red que prediga daño, RL para builds, RAG sobre la
   wiki y recomendadores sin usuarios.
9. **Datos por parche:** versionar la BD por actualización de contenido
   (Wilds sigue recibiendo contenido; la expansión Ascendance llega en
   2027 según la prensa que trajo Javier) y comprobar la última
   actualización incluida en los scrapers antes de darla por cubierta.

## Corrección posterior 12: inventario de talismanes propios («Mis talismanes»)

Primera entrega del punto 1 de la hoja de ruta (inventario aleatorio propio),
solo talismanes: **armas Artian/Gogma con rolls y qurious crafting quedan
para la siguiente entrega, no están implementados.**

### Qué se ha añadido

- **Panel «Mis talismanes»** (`#/talismanes`, en la navegación principal):
  por juego, guardado en `localStorage`, hasta 20 talismanes con nombre
  opcional (40 caracteres), hasta 3 habilidades buscadas por su nombre en
  español de España (selector con buscador sobre `/api/skills/{juego}`,
  nivel acotado al `max_level` real de la habilidad) y hasta 3 huecos de
  adorno de nivel 1-4. Añadir, editar y borrar. Un talismán de solo huecos
  también vale. En las vistas de cacería y de builds por etapa hay un panel
  resumen con el interruptor, como el de «Mis adornos».
- **World:** se permite como cigua personalizada opcional. Decisión: encaja
  sin complicar (mismo pool), pero la UI dice claramente que en World las
  ciguas son forjables y no hace falta indicarlas.
- **API:** `owned_talismans` (JSON compacto
  `[{"name":...,"skills":[[id,nivel],...],"slots":[...]}]`) +
  `talismans_only=0|1` en `/api/hunt/...`, `/api/builds/...` y en el cuerpo
  de `/api/hunt/.../compare`. Las habilidades van por id y se validan contra
  la BD del juego: solo `kind` armor/weapon (fuera bonus de set/grupo y
  secretos), nivel ≤ `max_level` real, sin habilidad repetida, huecos 1-4,
  topes de 20 talismanes / 3 habilidades / 3 huecos / 6.000 caracteres, y
  errores genéricos sin eco de la entrada ni rutas. La clave de caché de
  builds (cacería y etapas) incluye el inventario normalizado: dos
  inventarios distintos nunca comparten build, y el orden de la lista no
  importa.
- **Optimizador:** los tuyos entran en el pool de amuletos con sus
  habilidades y huecos reales (siempre compiten, aunque solo aporten
  huecos; garantía acotada de hasta 8 propios más allá del corte de 24 del
  pool para no multiplicar el coste en Render free). Sus huecos se rellenan
  con joyas respetando «Mis adornos» si ese inventario está activo. En la
  ficha se marcan «TUYO» frente a «ALEATORIO · OBJETIVO» del objetivo de
  fusión, y la explicación distingue «es uno de los tuyos» de «objetivo de
  fusión: aún no lo tienes» / «amuleto forjable: no es uno de tus
  talismanes». «Mi equipo actual» compara contra la recomendada ya con tus
  talismanes y el cambio sugerido dice si es equipar el tuyo o buscar el
  objetivo.

### Semántica exacta del interruptor

- **Sin talismanes y sin interruptor:** comportamiento idéntico al anterior
  (regresión dorada fijada en test: Rise/Malzeno RM 50 espadas dobles,
  49,41 y misma firma con talismán sintético).
- **Por defecto (compiten):** tus talismanes se enfrentan al objetivo
  (sintético de fusión en Rise; amuleto/cigua forjable en Wilds/World) y a
  igualdad gana el tuyo. Si gana el objetivo, la explicación lo dice y no
  lo presenta como tuyo.
- **«Usar solo mis talismanes»:** el pool es solo los tuyos. En Rise, nada
  de sintéticos; en Wilds y World, nada de amuletos/ciguas de BD (excluye
  también los forjables, y la UI lo avisa). Sin ninguno indicado, la build
  va sin talismán y lo explica.

### Limitaciones honestas

- Sin bonus de set/grupo ni habilidades secretas en el talismán (solo
  armor/weapon): si un roll real los trae, aún no se puede registrar tal
  cual.
- El inventario se aplica también a las etapas tempranas de progresión
  (igual que «Mis adornos»): en una etapa antigua puede salir un talismán
  mejor del que tenías entonces.
- «Mi equipo actual» sigue eligiendo tu cigua actual del catálogo forjable,
  no de «Mis talismanes» (la recomendada contra la que compara sí los usa).
- Pendiente de la hoja de ruta: rolls de armas Artian/Gogma, qurious
  crafting, despertar Safi y Kulve aleatoria como entrada del jugador.

### Verificación (corrección posterior 12)

- `tests/test_talismanes.py` (7 tests nuevos): propio fuerte gana con sus
  huecos 4-2-1 rellenados; huecos propios respetan «Mis adornos» vacío;
  objetivo gana y se declara no tuyo (Rise sintético y Wilds forjable);
  «solo los míos» sin sintético ni BD en Rise/Wilds y sin talismán si está
  vacío; regresión dorada sin inventario idéntica; validación rechaza nivel
  > `max_level`, hueco 5, 4 huecos, 4 habilidades, 21 talismanes, id de
  otro juego, bonus de set, nombre largo, etc.; la caché distingue
  inventarios y el orden no importa.
- Suite completa: **79 tests en verde** (72 anteriores + 7 nuevos).
- Matriz de fiabilidad: **90 builds, 0 fallos, 8 avisos** (los de siempre).
- Arranque local en modo producción (`LOCAL_IMAGES=0`, bajo recurso):
  portada 200 con «Mis talismanes» en la navegación; cacería Rise/Malzeno
  con talismán propio por HTTP 200 y el talismán «TUYO» elegido con sus
  huecos rellenados; nivel imposible → 400 genérico. Sintaxis JS verificada
  con `node --check`. **Sin prueba visual en el navegador de Javier**: el
  panel hay que mirarlo al instalar el parche.

## Corrección posterior 13: estados de zonas de golpe (Lavasioth de fuego)

Fallo real de Javier (15-12): contra Lavasioth (agua ★★★, fuego 0★) la build
de espadas dobles RM 45 recomendaba Rebanadoras Anja II de fuego.

### Causa

`target_of` descartaba todas las filas de zona con sufijo entre paréntesis y
se quedaba con el estado «normal» sin sufijo. En Lavasioth ese estado es la
coraza **endurecida** (cabeza: corte 15, fuego 50, agua 15 — el fuego la
funde, no es debilidad) y el estado **fundido** (cabeza: corte 55, agua 45,
fuego 0) iba como «Head (Molten)» y se descartaba. Resultado: factor
elemental fuego 0,233 > agua 0,133 y el fuego ganaba por goleada en el modelo
(Anja 16,0 de potencia frente a 11,9 de la mejor de agua).

### Corrección general (`backend/hunt.py: combat_hitzones`)

Una fila por parte, eligiendo su estado de combate: estados ablandados
(`Molten`, `Heated`, `Sharpened`, `White`, `Released`, `Exposed`) mandan
sobre el estado base, y el base manda sobre estados temporales que inflan o
endurecen (parte rota, ablandada con la garra, Safi supercrítico, furia,
carga, barro/nieve, púas negras, deshidratado...). Las partes que solo
existen en estado temporal no entran si el monstruo ya tiene partes en
estado de combate; si todas son de estado (variante de Alatreon pasada como
subconjunto), se quedan. Kulve (fases rayo/hielo), Alatreon (variantes) y
Safi (sin supercrítico) quedan como estaban; Barroth sigue de fuego (el agua
80 con barro lava el barro, no es debilidad) y Namielle sigue de fuego.

### Antes / después (Lavasioth, espadas dobles, RM 45, progreso por defecto)

- Antes: Rebanadoras Anja II (fuego 360), potencia 16,0; mejor de agua
  Cuchillas Jyura II 11,9 (−26 %).
- Después: **Cuchillas Jyura II (agua 300)**, potencia 24,6, con Ataque de
  agua en la build y explicación «Arma de Agua: es su mayor debilidad (sus
  zonas débiles reciben un 38% de ese elemento)». Bergel Vetra (hielo ★★)
  da 25,4 de potencia bruta (+4 %), pero la regla del 8 % mantiene el
  elemento ★★★.

### Verificación

- 3 tests nuevos en `tests/test_datos_y_alternativas.py`: Lavasioth nunca
  fuego y sí agua; invariante sobre **todos** los monstruos de la BD (un
  elemento 0★ nunca tiene mejor zona elemental que el ★★★); estados
  inflados fuera (Safi, Barroth) y ablandados dentro (Lavasioth fundido).
- Lavasioth y Barroth añadidos a la matriz de fiabilidad: **92 builds,
  0 fallos, 8 avisos** (los de siempre).
- Suite completa: **82 tests en verde** (79 anteriores + 3 nuevos).

## Mejora posterior 14: «¿Por qué esta pieza?» y sello «CAZADO»

Peticiones de Javier (15-12): debatir la build pieza a pieza sin un asistente
que invente, y sustituir la casilla «Aún no lo he cazado» por un sello rojo
de cazado acorde con la temática.

### «¿Por qué esta pieza?» (`backend/optimizer.py`, `frontend/js/app.js`)

Botón en cada pieza de la build recomendada que despliega la explicación
generada desde los datos del modelo, sin LLM: habilidades innatas útiles,
habilidades muertas marcadas como tales con su motivo (también en la ficha,
tachadas y con «sin efecto»), bonificación de conjunto que la pieza sostiene
y si es la que la enciende, huecos con las joyas engarzadas, defensa, niveles
por encima del tope y qué se perdería al cambiarla.

La mejor alternativa de cada hueco se evalúa con el evaluador del propio
optimizador (mismos pesos, suelos, inventario de adornos y relleno de joyas),
solo para el arma ganadora y solo si queda presupuesto de tiempo; en Render
free, si el presupuesto se agotó, la explicación se queda en el trueque
cualitativo y nunca retrasa la build.

Ejemplo real de Javier (Safi'jiiva, espadas dobles, RM 45): la faja Azure
Age Obi α+ lleva Ataque de agua 3 en una build de hielo con Bergel Vetra.
La explicación dice que Ataque de agua está muerta porque el arma es de
hielo, que la faja es una de las 4 piezas que encienden Elemento crítico
real, que sus huecos son ④①① según la BD, y que la mejor alternativa
(Faja triunfal β+) bajaría la build un 7,7 % y apagaría esa bonificación.

### Sello «CAZADO» (`frontend/js/app.js`, `frontend/css/styles.css`)

La casilla «Aún no lo he cazado» pasa a ser una tarjeta con sello: si el
monstruo está cazado según «Mi progreso», aparece un sello rojo «CAZADO»
tipo tampón, girado, sobre la tarjeta, con el texto «Ya lo has cazado / Su
equipo está permitido en la build»; si no, sin sello y «Aún no lo has
cazado / Sin equipo de este monstruo». La casilla nativa sigue existiendo
(oculta visualmente pero enfocable, con etiqueta accesible y foco visible
sobre la tarjeta; el sello es decorativo, `aria-hidden`). Marcado ahora
significa cazado, y el cambio se guarda en la misma lista de «Mi progreso»:
sincronizado en ambos sentidos como antes.

### Verificación

- 6 tests nuevos en `tests/test_pieza_y_sello.py`: todas las piezas traen
  explicación; el caso Azure Age/Ataque de agua muerto con motivo,
  bonificación y alternativa con delta negativo; habilidades útiles nunca
  marcadas muertas; sello solo si está cazado, accesible y sincronizado;
  botón con `aria-expanded`/`aria-controls`. Test del checkbox anterior
  actualizado a la nueva semántica (marcado = cazado).
- Suite completa: **88 tests en verde** (82 anteriores + 6 nuevos).
- Matriz de fiabilidad: **92 builds, 0 fallos, 8 avisos** (los de siempre).
- `node --check frontend/js/app.js` OK. Build de Safi RM 45 en bajo
  recurso con alternativas calculadas: ~1,3 s en local, misma puntuación
  (40,27). **Sin prueba visual en el navegador de Javier**: el sello y el
  panel hay que mirarlos al instalar el parche.
