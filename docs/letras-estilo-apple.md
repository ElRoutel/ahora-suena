# Letras estilo Apple Music: qué hacen los proyectos de código abierto (2026-12-07)

Investigación para mejorar la letra palabra por palabra de `web/index.html` (efectos `?fx=…`). Solo lectura de
código ajeno: los repositorios se clonaron con `--depth 1` en el scratchpad, sin ejecutar nada. Los enlaces
apuntan al commit leído.

## 1. Proyectos (por estrellas)

| Proyecto | ★ | Licencia | Tecnología | Relevancia |
|---|---|---|---|---|
| [WXRIW/Lyricify-App](https://github.com/WXRIW/Lyricify-App) | 7449 | sin licencia | solo publica binarios y README | nula (sin código) |
| [ciderapp/Cider](https://github.com/ciderapp/Cider) (v1, archivado) | 7099 | AGPL-3.0 | Electron + Vue, CSS | baja: por línea, sin relleno por palabra |
| [surfbryce/beautiful-lyrics](https://github.com/surfbryce/beautiful-lyrics) (Spicetify) | 2373 | **sin licencia** (todos los derechos reservados) | TS, DOM, resortes por sílaba en JS | alta |
| [amll-dev/applemusic-like-lyrics](https://github.com/amll-dev/applemusic-like-lyrics) (AMLL) | 2237 | AGPL-3.0 | TS, DOM + Web Animations, máscaras CSS; fondo en PixiJS/WebGL | **la más cercana a Apple** |
| [better-lyrics/better-lyrics](https://github.com/better-lyrics/better-lyrics) (YouTube Music) | 1112 | GPL-3.0 | usa el motor `@braccato/core` ↓ | alta |
| ↳ [better-lyrics/braccato](https://github.com/better-lyrics/braccato) (su motor) | 27 | **MIT** | TS, DOM + Web Animations, relleno **compuesto** (solo `translate`) | **alta y licencia compatible** |
| [Spikerko/spicy-lyrics](https://github.com/Spikerko/spicy-lyrics) (Spicetify) | 785 | AGPL-3.0 | TS, DOM, resortes por letra en JS, virtualizador | alta |
| [aviwadhwa2003/LyricFever](https://github.com/aviwadhwa2003/LyricFever) | 644 | MIT | Swift (macOS) | baja: por línea |
| [ivLis-Studio/ivLyrics](https://github.com/ivLis-Studio/ivLyrics) (Spicetify) | 224 | LGPL-2.1 | JS; tiene «modo TV» | media (no se leyó a fondo) |
| [dokar3/amlv](https://github.com/dokar3/amlv) | 137 | Apache-2.0 | Kotlin/Compose | media: mismo truco de desplazamiento que el nuestro |

Commits leídos: AMLL `4d8e027`, beautiful-lyrics `61ac582`, spicy-lyrics `710ce3f`, braccato `1d6070a`,
better-lyrics `ea23b9b`, Cider `953bb5a`, amlv `f2d9f27`.

**Licencias.** AMLL, spicy-lyrics y Cider son AGPL; better-lyrics, GPL: **no copiar su código**, solo describir la
técnica (lo que hace este informe). beautiful-lyrics no tiene licencia: tampoco se puede copiar. **braccato (MIT)**
y amlv (Apache-2.0) sí se pueden reutilizar conservando el aviso de copyright.

Las citas `[archivo Lxx]` de las tablas tienen su enlace completo (con commit) en el apéndice **Referencias**,
agrupadas por proyecto.

## 2. Técnicas por apartado

### 2.1 Relleno de palabras

| Proyecto | Técnica | Borde suave | Sílabas |
|---|---|---|---|
| AMLL | `mask-image: linear-gradient` en cada palabra, **animando `mask-position` con Web Animations** (una animación pausada por palabra; el reproductor fija `currentTime`). El borde recorre **toda la línea de forma continua**: los fotogramas de cada palabra se calculan con el ancho acumulado de las palabras anteriores y las pausas entre ellas ([animator-web.ts L23-L172]¹). Alternativa sin WAAPI: `mask-position: clamp(… calc(var(--amll-player-time) …))` ([animator-calc.ts L35-L51]). | ancho fijo = **0.5 × alto de la palabra** (`wordFadeWidth = 0.5`, [base/index.ts L284]); gradiente de `--bright-mask-alpha` a `--dark-mask-alpha` ([mask/utils.ts L1-L15]). | Sílabas de una palabra se unen; las «ruby» reparten el ancho (marcado como chapuza en su propio código). |
| AMLL (brillo de línea) | Dos copias de la línea: la «brillante» con la máscara (alfa 1 → 0.4) y una «tenue» sin máscara (opacidad 0.2), con `mix-blend-mode: plus-lighter`; al activar/desactivar la línea solo se cruzan las **opacidades** (0.3–0.45 s), así no se re-rasteriza la máscara ([line-brightness.ts L23-L37], [lyric-player.module.css L153-L183]). Solo existen copias para la línea actual ±2 ([base/index.ts L59]). | — | — |
| beautiful-lyrics | `background-clip: text` + `linear-gradient(90deg, α .85 P%, α .5 (P+20)%)`, `P = −20 + 120·t` escrito por JS en cada cuadro ([SyllableVocals.ts L373], [Lyrics.scss L253-L296]). | 20 % del ancho de **la sílaba** | gradiente por sílaba; agrupa sílabas en `.Word` |
| spicy-lyrics («Bloom») | Igual de base (variable `--SLM_GradientPosition` por palabra/letra), pero el borde es **uno solo para toda la línea**: las palabras se tratan como una tira continua, el borde cruza cada palabra en su tiempo y espera en los huecos; el difuminado «se derrama» a la palabra siguiente. Al terminar la última palabra de un renglón, el resto se ilumina en 500 ms ([LyricsAnimator.ts L473-L513]). Tonos: sin cantar 0.18, cantado 0.94 ([L726]). | **0.882 em** fijo; «alcance» del borde más allá de la palabra: 1 (fin de renglón), 0.5 (≤2 letras), 0.25 (resto) | Opción «Join Split Words» |
| braccato / better-lyrics | **Relleno compuesto**: cada palabra (o letra) es una celda con un contenedor de máscara 3 + *fade* celdas de ancho cuyo gradiente es fijo; la animación **traslada la máscara** (`translate`) y **el texto en sentido contrario** la misma distancia, así el texto queda quieto y el borde lo cruza. Solo se anima `translate` → lo hace el compositor, sin repintar ([lyrics.css L150-L213], [sweepPlans.ts L32-L97], [wordAnimations.ts L166-L190]). | borde = 0.1 palabra (paradas −0.2→1.4 y −0.1→1.5); el barrido **empieza 10 % antes** y dura **1.6 ×** la palabra ([wordAnimations.ts L20-L21], [animationConfig.ts L130-L134]). | sílabas por celda; «letras» para palabras largas |
| Cider v1 | Sin gradiente: cada `verse` pasa de opacidad 0.6 a 1 (0.35 s) ([style.less L1761-L1768]). | — | — |

¹ Las referencias `[archivo Lxx]` remiten al apéndice «Referencias», con el enlace completo al commit.

### 2.2 Énfasis de palabras largas

| Proyecto | Umbral | Qué hace | Valores |
|---|---|---|---|
| AMLL | **≥ 1 s y 2–7 caracteres** (CJK: solo ≥ 1 s) ([base/line.ts L80-L88]) | Divide la palabra **en letras**; cada letra, escalonada `dur/2.5/n`, crece, sube, se separa de sus vecinas y brilla (`text-shadow` animado). 32 fotogramas precalculados por Web Animations ([emphasize/index.ts L105-L189]). Además **todas** las palabras suben 0.05 em (fondo: 0.1 em) durante `max(1 s, dur)`, `ease-out` ([float/index.ts L36-L63]). | `amount = (dur/2000)³` si < 1, si no `√`; ×0.6; **última palabra de la línea ×1.6** (y glow ×1.5, duración ×1.2); tope 1.2. Escala `1 + 0.1·amount` (≤ 12 %), sube `0.025·amount` em, empuje lateral `0.03·amount` em por letra, glow `0 0 ≤0.3em rgba(255,255,255,≤0.8)`. Curva de ida `bezier(.2,.4,.58,1)` y vuelta `bezier(.3,0,.58,1)`, pico a la mitad. |
| spicy-lyrics «Bloom» | **≥ 1 s y 2–7 letras, nunca voces de fondo** ([IsLetterCapable.ts L4-L24]) | Ola por letra: arrancan separadas `min(0.4·dur/n, 400 ms)`, cada una se hincha `2·dur/n` y vuelve; fuerza 0 a 1 s, plena a 2 s; los vecinos se empujan desde el centro de la palabra. Cada palabra **sube 0.0588 em** al empezar con un resorte casi crítico (ω = 5 rad/s, ζ = 0.93) y se queda arriba ([LyricsAnimator.ts L265-L321], [L366-L420]). | escala +14 %, glow α 0.5 con desenfoque `0.17em + 1px`, curva `cubic-bezier(.25,.1,.25,1)`, fases ≤ 3 s |
| beautiful-lyrics | **≥ 1 s y ≤ 12 caracteres** ([SyllableVocals.ts L112-L119]) | Por letra (si es énfasis) o por sílaba: escala, desplazamiento vertical y glow siguen curvas (splines) en función del avance, suavizadas con **resortes en JS cada cuadro** ([L46-L109], [L362-L386]). | escala 0.95 → **1.025** (70 %) → 1; Y +1/100 → −1/60 em (90 %) → 0, ×2 en énfasis; glow 0 → 1 (15 %) → 1 (60 %) → 0; `text-shadow` 4 → 4 + 6 px, α hasta 100 % (énfasis) / 35 %. Resortes ζ/f: escala 0.6/0.7 Hz, Y 0.4/1.25 Hz, glow 0.5/1 Hz |
| braccato | palabra **> 1.5 s** ([inject.ts L54], [L454]) | Ola de letras `translateY(−0.06em)` → asienta en −0.05em, + `scale(1.08)` en palabras largas, 0.9 s, `ease-in-out` ([animationConfig.ts L155-L162], [wordAnimations.ts L226-L243]). Glow = **`filter: drop-shadow(0 0 0.8rem)` → 0** animado durante `max(1.2 s, 1.2 × palabra)` ([wordAnimations.ts L193-L201]). «Wobble» de palabra: `translateX(.05em) scaleX(1.025)` al 12.5 %, 1 s. | |
| **Nosotros** | ≥ 0.9 s (grupo de sílabas) | palabra entera `scale` hasta 1.07 + halo en capa aparte (solo opacidad) | curva suave (smoothstep), vuelve en 0.5 s |

### 2.3 Desplazamiento de la lista

| Proyecto | Técnica | Parámetros |
|---|---|---|
| AMLL | Un resorte por línea (posición Y), resuelto analíticamente en JS cada cuadro y escrito como `translateY` ([utils/spring.ts L141-…], derivado de pushkine, MIT). | Reproducción normal: **rigidez 170–220** según el intervalo con la línea anterior (100–800 ms; cuanto más rápido, más rígido; exponente 0.2), **amortiguación = 2.2·√k** → ζ ≈ **1.1 (sobreamortiguado, sin rebote)**, masa 1 → f ≈ 2.1–2.4 Hz. Salto (seek), interludios, primera/última línea: k = 90, c = 15 (ζ ≈ 0.79, f ≈ 1.5 Hz). Fin de canción: 140/22 ([base/spring.ts L3-L77]). |
| AMLL (escalonado) | Retraso 50 ms acumulado desde la **primera línea visible** (incluye las de arriba); por debajo de la actual el paso se divide por 1.05 en cada línea ([base/index.ts L967-L996]). **Sin escalonado** en seek, cambio de tamaño, interacción ([consts.ts L87-L129]). Detector de seek: salto > 150 ms de desfase ([seek-detector.ts L13-L23]). |
| spicy-lyrics «Bloom» | **Desplazamiento anticipado y cronometrado**: dura 480–750 ms según el hueco con la línea anterior (200–750 ms) y **empieza antes de que se cante la línea** (hasta lo que dure el movimiento, pero nunca antes de que termine la anterior con sus voces de fondo), para llegar justo cuando empieza ([ScrollToActiveLine.ts L363-L403]). La línea que llega crece mientras llega, no al cantarse. |
| braccato | Igual que nuestro muelle: la lista salta y cada línea visible arranca desplazada `deltaPx` y vuelve a 0 con Web Animations ([lineScroll.ts L106-L170]). Escalonado por **duración**, no por retraso: `750 ms + ln(|i|+2)·80 ms + (|i|+1)·20 ms` (abajo) y `750 + min(|i|,6)·20 ms` (arriba), curva **`cubic-bezier(0.86, 0, 0.2, 1)`** ([lineScrollStyle.ts L34-L47], [animationConfig.ts L92]). **Desplazamiento anticipado 0.54 s** ([animationConfig.ts L8]). Prepara `will-change` 120 ms antes ([lineScroll.ts L17-L18]). |
| amlv | Mismo truco: `scrollTo` instantáneo + desplazamiento que vuelve a 0 en 1000 ms; las de abajo se retrasan con un factor `1 + 0.08·(i − actual)` ([LyricsView.kt L133-L173]). |
| beautiful-lyrics | `scrollTop` nativo (sin resorte de líneas) ([LyricsScroller.ts L326-L328]). |
| **Nosotros** | lista salta + cada línea vuelve con resorte Web Animations precalculado; z = 0.8, f = 1.1 Hz (se asienta en ~1.1 s), escalonado 30 ms desde la anterior (tope 6); saltos > 60 % del alto: deslizamiento .8 s sin resorte. Cambio de línea a `pos + 0.12 s`. |

### 2.4 Líneas no actuales, duetos, voces de fondo, interludios

- **Opacidad / escala.** AMLL: líneas inactivas **escala 0.97** (resorte), origen izquierda, a la derecha en duetos
  ([base/group.ts L102-L136], [lyric-player.module.css L59-L62]); capa tenue 0.2. braccato: inactivas
  **escala 0.95**, color al 30 % ([variables.css L23-L31], [L148-L151]); transición de escala 0.166 s.
  beautiful-lyrics: idle 0.51, cantada 0.497, activa 1 ([Lyrics.scss L42-L47]). Cider: escala 0.8 → 1 al activarse
  (0.2 s) ([style.less L1744-L1796]). amlv: activa 1.1, inactiva 1, α 0.35.
- **Desenfoque.** AMLL: `filter: blur((1 + distancia) px)`, tope 5 px, ×0.8 en pantallas ≤ 1024 px, solo se escribe
  si cambia ≥ 0.05 ([base/index.ts L1065-L1086], [lyric-group.ts L184-L193]). **spicy-lyrics y beautiful-lyrics no
  usan `filter`**: texto con relleno transparente + `text-shadow: 0 0 N px color`, N = 1.25 px × distancia
  (tope ≈ 6.8 px / 5 px). spicy lo explica: «Lines blur through text-shadow, never `filter`: hinting filter only
  bought each line an extra offscreen render pass» ([LyricsAnimator.ts L793-L795], [L1339-L1353];
  [LyricsScroller.ts L21-L22], [L213-L223]).
- **Duetos.** AMLL: línea del dueto alineada a la derecha con `transform-origin: right`; los **puntos del interludio
  se alinean a la derecha si la línea siguiente es del dueto** ([base/index.ts L926-L936]). Varias líneas pueden
  estar activas a la vez (`highlightedGroups`) cuando se solapan.
- **Voces de fondo.** AMLL: 0.7 em, opacidad 0.4; **ocultas mientras su línea no está activa** (escala 0.75–0.8,
  deslizadas ±80 % de su alto) y aparecen al activarse con escala 0.8 → 1; su «float» es el doble
  ([lyric-group.ts L200-L220], [base/group.ts L83-L96], [lyric-player.module.css L136-L150]). beautiful-lyrics:
  idle 0.27, activa 0.8. spicy: nunca se dividen en letras.
- **Interludios.** AMLL: solo si el hueco es **≥ 7 s** ([timeline.ts L6]); 3 puntos que entran escalonados 80 ms
  (750 ms cada uno), se encienden por tercios (0.2 → 0.9), respiran con periodo 4 s, y salen en dos fases
  (750 + 250 ms) antes de la línea siguiente ([interlude-dots.ts L54-L89]). braccato: «onda» SVG que se llena.

### 2.5 Rendimiento

- **AMLL** es el más fiel y el más caro: su README pide CPU ≥ 3 GHz para 60 fps y GPU GTX 10 para 1080p
  ([README L68-L76](https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/README.md#L68-L76)).
  Aun así: `content-visibility: auto` y `contain` en cada línea, copias de brillo solo en ±2 líneas, opacidad en
  lugar de cambiar la máscara, escritura de estilos solo si cambian, opciones `enableBlur/enableScale/enableSpring`.
- **braccato**: todo con Web Animations sincronizadas al reloj de la canción (corrige deriva); el relleno solo anima
  `translate` (compositor); `IntersectionObserver` con un alto de pantalla de margen para **pausar líneas fuera de
  vista** ([culling.ts L7-L35]); cada efecto se apaga con una variable CSS (`--blyrics-animate-*`) y respeta
  `prefers-reduced-motion`. El glow sí es caro (`drop-shadow` animado).
- **spicy-lyrics**: virtualizador (solo monta una ventana de líneas), escrituras de estilo en lote con caché,
  desenfoque con `text-shadow`, `backdrop-filter` solo al pasar el ratón ([Mixed.css L1324-L1327]); modo
  «Simple»/«Bloom» con curvas más suaves.
- **beautiful-lyrics**: resortes en JS cada cuadro para cada sílaba y letra + `will-change` en casi todo: el más
  costoso por diseño.

## 3. Comparación con lo nuestro

**Igual (o equivalente):**
- Desplazamiento «salta y vuelve» con Web Animations sobre `transform` y fotogramas precalculados = braccato y amlv;
  AMLL hace lo mismo con resortes en JS (más caro).
- Las palabras suben al rellenarse: nuestro `−0.25u` con letra de 4.4u ≈ **0.057 em**, prácticamente el 0.05 em
  de AMLL y el 0.0588 em de spicy.
- Sílabas agrupadas por palabra antes de animar (como beautiful-lyrics `IsPartOfWord` y spicy `FlameGroup`).
- Inactivas al 30 % (braccato usa lo mismo); saltos grandes sin escalonado (AMLL desactiva el escalonado en seek).
- Nuestro halo (copia con sombra fija, solo se anima la opacidad) es **más barato** que todos los demás (AMLL y
  beautiful animan `text-shadow`; braccato anima `filter: drop-shadow`).

**Distinto:**
- Énfasis por palabra entera (nosotros) vs por letra con ola escalonada (AMLL, spicy, braccato). Umbral: 0.9 s
  nosotros; 1 s y 2–7 letras AMLL/spicy; 1.5 s braccato.
- Escalonado por retraso fijo de 30 ms (AMLL: 50 ms decreciente; braccato: por duración).

**Peor:**
1. **Llegamos tarde**: cambiamos de línea a `pos + 0.12 s` y el movimiento tarda ~1.1 s. spicy empieza hasta
   0.75 s antes y braccato 0.54 s antes, para *llegar* cuando empieza la línea.
2. **Resorte lento y blando**: f = 1.1 Hz, ζ = 0.8 → ~1.1 s. AMLL usa ~2.1–2.4 Hz y ζ ≈ 1.1 en reproducción
   (sin rebote; se asienta en ~0.5 s) y reserva el blando (1.5 Hz, ζ 0.79) para saltos e interludios.
3. **El borde del relleno se reinicia en cada palabra** y su ancho es el 25 % de la palabra (fino en palabras
   cortas, ancho en largas). AMLL y spicy usan un borde de ancho fijo en em que recorre la línea de forma
   continua; braccato además lo adelanta 10 % y lo alarga a 1.6 ×.
4. **Relleno con repintado**: `--p` cambia ~30 veces/s y cada cambio repinta el gradiente de la palabra en el hilo
   principal. braccato lo consigue moviendo solo capas (`translate`), sin repintar.
5. Sin escala de líneas inactivas (0.95–0.97 en AMLL/braccato).
6. Voces de fondo siempre visibles al 70 % y sin relleno; en AMLL aparecen solo con su línea y se rellenan.
7. Desenfoque con `filter` (por eso está apagado); spicy/beautiful lo hacen con `text-shadow`.
8. Interludios: umbral 4.5 s (AMLL 7 s), sin encendido por tercios ni salida, puntos siempre a la izquierda aunque
   siga el dueto.

## 4. Mejoras propuestas (por prioridad)

Costo = carga añadida en la PC de la sala (A8-8650B / Radeon R7 `radeon`), medido contra lo de HALLAZGOS.

| # | Mejora | Inspiración | Costo sala | Licencia |
|---|---|---|---|---|
| 1 | **Desplazamiento anticipado**: elegir la línea con `pos + adelanto`, adelanto = `min(0.5 s, inicio_línea − fin_línea_anterior)` (≥ 0.12 s). La línea llega cuando empieza a cantarse. Mantener el relleno ligado a `pos` real. | spicy «Bloom», braccato (0.54 s) | **nulo** (mismas animaciones) | técnica descrita: OK |
| 2 | **Resorte más firme y según el ritmo**: reproducción normal f ≈ 1.8–2.2 Hz, ζ ≈ 0.95–1.0 (sin rebote visible, ~0.5–0.6 s); más rígido si la línea anterior fue corta (100–800 ms → mapa tipo AMLL). Saltos/interludios: el blando actual. Escalonado 40–50 ms decreciente bajo la actual. | AMLL `spring.ts` | **baja** (animaciones más cortas = menos cuadros) | parámetros/técnica: OK |
| 3 | **Borde de relleno continuo y de ancho fijo**: medir una vez (en `buildLyrics`) el ancho de cada `.w`; en `fillLine` calcular un único borde en px a lo largo de la línea (cruza cada palabra en su tiempo, espera en los huecos) y traducirlo a `--p` de cada palabra con ancho de difuminado ≈ 0.5–0.9 em. Adelantar el borde ~10 % de la palabra. | AMLL, spicy, braccato | **baja** (mismo número de repintados) | técnica: OK |
| 4 | **Escala de inactivas 0.96** con `transform-origin` izquierda (derecha en `.r`), transición 0.3–0.4 s; la actual a 1. Solo `transform` → compositor. Probar que el texto no se vea borroso en la TV durante la transición. | AMLL 0.97, braccato 0.95 | **baja** | OK |
| 5 | **Relleno compuesto** (sin repintar): por palabra, contenedor-máscara con gradiente fijo que se traslada y texto que se traslada al revés, animado con Web Animations sincronizado a la canción (`currentTime` en pausas/saltos); elimina el `setProperty("--p")` a 30 Hz. Medir: menos CPU de renderer, algo más de composición en GPU (2 capas por palabra de la línea actual). | braccato `sweepPlans.ts` + `lyrics.css` | **media** (baja CPU, sube GPU; medir) | **MIT: se puede adaptar su código con aviso** |
| 6 | **Voces de fondo como Apple**: ocultas (opacidad 0, escala 0.8) mientras su línea no está activa; aparecen al activarse y se van al terminar. Si el puente puede pasar los tiempos por palabra de `bgText`, rellenarlas igual que la principal y con el doble de subida. | AMLL `lyric-group.ts` | **baja** | OK |
| 7 | **Duetos e interludios**: puntos a la derecha si la siguiente línea es `.r`; umbral de puntos 7 s (o mantener 4.5 s y probar); encendido por tercios 0.2 → 0.9 (ya existe `--d`) y salida breve (encoger + desvanecer ~0.75 s) antes de la siguiente línea; respiración más lenta (4 s). | AMLL `interlude-dots.ts`, `base/index.ts L926-936` | **baja** | OK |
| 8 | **Desenfoque barato para `?fx=1`**: líneas no actuales con texto transparente + `text-shadow: 0 0 (1.25 px × distancia, tope 5 px)` en vez de `filter: blur`. El desenfoque se rasteriza una vez y la capa se mueve por el compositor. Medir con el mismo método de HALLAZGOS antes de activarlo. | spicy, beautiful-lyrics | **media** (a medir; puede bajar mucho respecto a `filter`) | OK |
| 9 | **Énfasis por letra (opcional, `?fx=ola`)**: palabras ≥ 1 s y 2–7 letras: ola de `translateY(−0.05em)` + escala ≤ 1.08 por letra, escalonada `min(0.4·dur/n, 400 ms)`, por Web Animations (compositor); mantener nuestro halo de opacidad. Última palabra de la línea un poco más fuerte (AMLL ×1.6). | AMLL, spicy, braccato | **media** (más elementos y capas por palabra larga) | técnica: OK; braccato MIT |
| 10 | Varias líneas activas a la vez cuando se solapan (duetos que se pisan): rellenar ambas. | AMLL `highlightedGroups` | baja–media | OK |
| 11 | Pausar/omitir trabajo fuera de vista (`content-visibility: auto` en `.ln` o `IntersectionObserver`). Ganancia pequeña con nuestras listas cortas. | AMLL, braccato | **baja** | OK |

**No recomendados para la sala:** fondos WebGL/PixiJS de AMLL; resortes en JS por letra en cada cuadro
(beautiful-lyrics, spicy «Spring»); glow con `filter: drop-shadow` o `text-shadow` animados (braccato, AMLL):
nuestro halo por opacidad ya es la versión barata.

**Orden sugerido**: 1 → 2 → 3 → 4 (cambios pequeños, casi gratis, que acercan más el «movimiento» a Apple); luego 6
y 7; 5 y 8 solo tras medir en la sala; 9 como experimento detrás de bandera.

## Referencias


**AMLL**

- animator-web.ts L23 a L172 — relleno con máscara + Web Animations: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/animation/mask/animator-web.ts#L23-L172>
- animator-calc.ts L35 a L51 — alternativa con calc(): <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/animation/mask/animator-calc.ts#L35-L51>
- utils.ts L1 a L15 — gradiente de la máscara: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/animation/mask/utils.ts#L1-L15>
- index.ts L284 — wordFadeWidth = 0.5: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/index.ts#L284>
- index.ts L59 — ventana de brillo ±2: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/index.ts#L59>
- index.ts L926 a L936 — puntos a la derecha si sigue dueto: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/index.ts#L926-L936>
- index.ts L967 a L996 — escalonado 50 ms /1.05: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/index.ts#L967-L996>
- index.ts L1036 a L1086 — opacidad y desenfoque por distancia: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/index.ts#L1036-L1086>
- consts.ts L87 a L129 — estrategias por motivo (seek sin escalonado): <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/consts.ts#L87-L129>
- spring.ts L3 a L77 — parámetros de resorte: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/spring.ts#L3-L77>
- spring.ts L141 — solver de resorte (pushkine, MIT): <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/utils/spring.ts#L141>
- seek-detector.ts L13 a L23 — detector de seek: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/seek-detector.ts#L13-L23>
- group.ts L83 a L136 — escala 0.97 / fondo 0.75, deslizado ±80: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/group.ts#L83-L136>
- lyric-group.ts L181 a L220 — translateY/opacidad/blur ≤5 px, voz de fondo 0.8→1: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/lyric-group.ts#L181-L220>
- line-brightness.ts L23 a L37 — capas brillo/tenue: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/line-brightness.ts#L23-L37>
- lyric-player.module.css L59 a L183 — CSS de capas, fondo y dueto: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/styles/lyric-player.module.css#L59-L183>
- line.ts L80 a L88 — umbral de énfasis: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/line.ts#L80-L88>
- index.ts L105 a L189 — énfasis por letra: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/animation/emphasize/index.ts#L105-L189>
- index.ts L36 a L63 — subida de palabras: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/dom/animation/float/index.ts#L36-L63>
- timeline.ts L6 — interludio ≥ 7 s: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/timeline.ts#L6>
- interlude-dots.ts L54 a L89 — puntos del interludio: <https://github.com/amll-dev/applemusic-like-lyrics/blob/4d8e0270e95c49cb061599de9d08ecf93c0147eb/packages/core/src/lyric-player/base/interlude-dots.ts#L54-L89>

**beautiful-lyrics**

- SyllableVocals.ts L46 a L119 — curvas, resortes, umbral: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Modules/LyricsRenderer/Components/SyllableVocals.ts#L46-L119>
- SyllableVocals.ts L362 a L386 — escritura de estilos por cuadro: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Modules/LyricsRenderer/Components/SyllableVocals.ts#L362-L386>
- Lyrics.scss L42 a L47 — gradiente y opacidades: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Stylings/Lyrics.scss#L42-L47>
- Lyrics.scss L253 a L296 — gradiente background-clip: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Stylings/Lyrics.scss#L253-L296>
- LyricsScroller.ts L21 a L22 — desenfoque por distancia: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Modules/LyricsRenderer/LyricsScroller.ts#L21-L22>
- LyricsScroller.ts L213 a L223 — SetBlur: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Modules/LyricsRenderer/LyricsScroller.ts#L213-L223>
- LyricsScroller.ts L326 a L328 — scrollTop nativo: <https://github.com/surfbryce/beautiful-lyrics/blob/61ac582da092311e893423269ca7f09003108705/Extension/Source/Modules/LyricsRenderer/LyricsScroller.ts#L326-L328>

**spicy-lyrics**

- LyricsAnimator.ts L43 a L129 — curvas y resortes: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L43-L129>
- LyricsAnimator.ts L265 a L420 — énfasis Bloom (ola por letra, subida): <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L265-L420>
- LyricsAnimator.ts L473 a L513 — borde continuo por línea: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L473-L513>
- LyricsAnimator.ts L726 — tonos 0.18/0.94: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L726>
- LyricsAnimator.ts L793 a L795 — desenfoque con text-shadow, no filter: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L793-L795>
- LyricsAnimator.ts L1339 a L1353 — cálculo del desenfoque: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Animator/Lyrics/LyricsAnimator.ts#L1339-L1353>
- IsLetterCapable.ts L4 a L24 — umbral por letra: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Lyrics/Applyer/Utils/IsLetterCapable.ts#L4-L24>
- ScrollToActiveLine.ts L363 a L403 — desplazamiento anticipado Bloom: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/utils/Scrolling/ScrollToActiveLine.ts#L363-L403>
- Mixed.css L1324 a L1327 — backdrop-filter solo al pasar: <https://github.com/Spikerko/spicy-lyrics/blob/710ce3fdce6954acb14423b613cbd900e567ecf8/src/css/Lyrics/Mixed.css#L1324-L1327>

**braccato (motor de better-lyrics, MIT)**

- lyrics.css L150 a L213 — CSS del relleno compuesto: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/styles/lyrics.css#L150-L213>
- sweepPlans.ts L32 a L97 — plan del barrido: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/sweepPlans.ts#L32-L97>
- wordAnimations.ts L20 a L21 — adelanto 0.1 y duración 1.6×: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/wordAnimations.ts#L20-L21>
- wordAnimations.ts L166 a L190 — animación del barrido: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/wordAnimations.ts#L166-L190>
- wordAnimations.ts L193 a L201 — glow drop-shadow: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/wordAnimations.ts#L193-L201>
- wordAnimations.ts L226 a L243 — ola de letras: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/wordAnimations.ts#L226-L243>
- animationConfig.ts L8 a L180 — valores por defecto: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/animationConfig.ts#L8-L180>
- lineScrollStyle.ts L34 a L47 — duraciones escalonadas: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/lineScrollStyle.ts#L34-L47>
- lineScroll.ts L17 a L170 — desplazamiento por línea: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/lineScroll.ts#L17-L170>
- inject.ts L54 — umbral palabra larga: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/inject.ts#L54>
- inject.ts L454 — marca de palabra larga: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/inject.ts#L454>
- culling.ts L7 a L35 — culling fuera de vista: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/engine/culling.ts#L7-L35>
- variables.css L23 a L158 — escala/opacidad inactivas: <https://github.com/better-lyrics/braccato/blob/1d6070a331350c5980d6975634b2067d365e1c52/packages/core/src/styles/variables.css#L23-L158>

**Otros**

- Cider `style.less` L1744 a L1800 (líneas por escala 0.8→1 y opacidad): <https://github.com/ciderapp/Cider/blob/953bb5a9e26080bba2bb20438f0ddf38b0a8b260/src/renderer/style.less#L1744-L1800>
- amlv `LyricsView.kt` L133 a L173 (salta y vuelve, factor 0.08) y L223 a L226 (escala/alfa): <https://github.com/dokar3/amlv/blob/f2d9f2774ef465ed2f653970521c1df3cca6d895/amlv/src/main/java/com/dokar/amlv/LyricsView.kt#L133-L173>
- better-lyrics usa `@braccato/core`: <https://github.com/better-lyrics/better-lyrics/blob/ea23b9b68cb36c493373a1ea1a3532c62524d4b2/src/modules/ui/lyricsRenderer.ts#L1-L16>
