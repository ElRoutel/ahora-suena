# Hallazgos

Bitácora de lo que se ha ido descubriendo al armar «Ahora suena»: qué funciona, qué no y por qué.
Lo más nuevo va arriba en cada sección. Fechas en formato AAAA-MM-DD.

---

## Encendido automático (TV, Yamaha, PC de la sala)

- **Corte en el mix de AutoMix con shairport AirPlay 2 → «Routel Desktop» pasa a AirPlay 1** — 2026-12-08 21:17:
  el usuario oía un corte breve «al momento del mix». Descartado lo demás: CPU a 4.4 GHz con carga y sin
  estrangulamiento (los 800 MHz eran reposo), red por cable sin pérdida (~2.7 ms al iPhone), nqptp activo,
  PipeWire sin xruns. Grabando la salida de la PC (`pw-record` del monitor) apareció **un silencio duro de 600 ms
  justo en el cambio de canción** (21:13:28.5, «Maldad» → «Candy», AutoMix natural); otra transición salió limpia.
  Es el problema conocido de shairport-sync con AutoMix en AirPlay 2 (#2152: mejoró en 5.0.1 pero no del todo;
  tenemos 5.6.3; nada nuevo en 5.7-dev). El Yamaha (AirPlay 2 de Apple) no lo tiene. Arreglo: `ahora-airplay-sala`
  usa el shairport clásico (`~/.local/opt/shairport-classic`, solo stdout/pipe) `| pacat` a la salida por defecto:
  en AirPlay 1 el iPhone mezcla y manda un flujo continuo. Se pierde lo de AirPlay 2 en ese receptor.

- **«Routel Desktop» vuelve a sonar en la PC** — 2026-12-08: el usuario ya no podía escuchar música en la PC
  principal con «Routel Desktop» sin que se prendiera la sala: `ahora-airplay-sala.service` mandaba el audio por
  SSH a `ahora-sala-play` y llevaba `-B ahora_despertar.py`. Ahora ese receptor usa `-o pipewire` (salida por
  defecto de la PC) y no lleva `-B`. La sala queda con «Sala (Yamaha)» (puente, despierta) y «Sala (AirPlay 1)».
  La metadata sigue yendo a la página. Copia de la unidad anterior en
  `~/.local/share/ahora-suena/ahora-airplay-sala.service.bak-local`.

**El Yamaha perdió el DHCP** — 2026-12-07 02:15: a media canción se cortó la sesión AirPlay del puente
(«conexión cerrada» sin TEARDOWN) y el AV dejó de contestar en su IP (ni ping, ni YNC, ni RTSP :1024). Se había quedado
con una dirección **link-local 169.254.x** (seguía anunciándose por mDNS como RX-V477). No lo provocó ningún comando:
hasta ese momento solo se le habían mandado consultas YNC `GET`. Por eso el puente y `ahora_despertar.py` ya no
dependen de una IP fija: la buscan por mDNS (anuncio `_raop._tcp`, puerto 1024, `am=RX-V477`; el puente se anuncia
con el mismo TXT pero en :5200) con `AHORA_AV_HOST` de respaldo, y la vuelven a buscar cuando la conexión falla.
Ojo: la PC 1 no tiene ruta a 169.254.0.0/16, así que una IP link-local tampoco sirve desde aquí.
**Recomendación**: reserva DHCP para la MAC del AV en el router (o IP fija en el AV: Setup → Network → IP Address).

**Lo que se comprobó** — 2026-12-07 (solo lecturas):
- Yamaha: `System/Misc/Network/Network_Standby` = **On** (con eso contesta YNC en standby; no se probó apagándolo).
  `Sound_Video/HDMI/Standby_Through_Info` = On: en standby pasa el HDMI de la sala a la TV.
- Cableado: PC de la sala → HDMI → Yamaha → HDMI → TV (el EDID que ve la sala dice «LG TV»: el AV repite el de la
  TV). No se averiguó a qué entrada HDMI del AV va la sala. Entrada actual del AV: **AirPlay** (con el puente, el
  propio Yamaha se pasa a AirPlay al recibir audio). `Assign/Video_Out` de AirPlay = Off. Las entradas **no se
  cambian** automáticamente: para la ruta por la sala (shairport/Bluetooth) el AV debe estar en la entrada HDMI de la
  PC; para el puente, el Yamaha cambia solo.
- TV LG 49UM7100 (webOS): API en TCP 3000/3001; contesta en dos IPs con la misma MAC de Wi-Fi (LG Innotek). El
  anuncio AirPlay trae además la MAC de cable. Se mandan paquetes mágicos a las dos (a un equipo encendido no le
  hacen nada).
- PC de la sala (Mint 22.3): cable `enp1s0` (r8169) + Wi-Fi USB. `/sys/class/net/enp1s0/device/power/wakeup` =
  **disabled**; NetworkManager: `802-3-ethernet.wake-on-lan` = `default` (el driver lo deja apagado). `nmcli general
  permissions`: modificar conexiones pide autenticación (`auth`), así que no se pudo activar sin sudo. Suspensión:
  `s2idle`. `ethtool` sin root no muestra «Wake-on».
- Los paquetes mágicos van al broadcast de la LAN (no a 255.255.255.255: la PC 1 tiene varias interfaces).
- shairport-sync: el programa de `-B` / `run_this_before_play_begins` hereda su stdout, que aquí **es la tubería de
  audio hacia la sala**: escribir ahí metería ruido en el audio. El script redirige su salida al stderr (journal).
- Ruta (b) con la sala dormida: el `ssh` de la tubería falla, shairport muere al escribir audio y systemd lo
  reinicia; el primer intento despierta todo pero se corta. Hay que volver a elegir la bocina a los ~20–30 s.

---

## SharePlay

**Cuándo lo ofrece el iPhone (Apple Music)** — 2026-12-06/07

| Destino del audio | ¿SharePlay? | Notas |
|---|---|---|
| Bluetooth a la PC de la sala («Sala TV») | **Sí** | Hizo falta marcarlo en el iPhone como *Tipo de dispositivo → Bocina*. Antes de eso no salía. |
| AirPlay 1 a un receptor certificado (Yamaha RX-V477) | **Sí** | |
| AirPlay 2 a shairport-sync (receptor de terceros) | No | Apple solo lo ofrece en AirPlay 2 con HomePod / Apple TV (ellos reproducen la cola compartida desde la nube). |
| AirPlay 1 a shairport-sync compilado en modo clásico | No | Conecta y suena bien, pero sin botón de SharePlay. |

**Qué decide el botón (pruebas con anuncios mDNS de prueba)** — 2026-12-07

Se publicaron anuncios `_raop._tcp` extra apuntando al shairport clásico, copiando los campos del Yamaha:

1. Copia completa (`ft=0x44F0A00`, `am`, `vs`, `et=0,1`): **el botón de SharePlay sí aparece** un momento, pero la conexión
   falla: el iPhone pide `POST /auth-setup` (autenticación MFi) y el receptor no puede responderla.
2. Sin el bit 26 (`ft=0x04F0A00`): el iPhone solo manda `OPTIONS` y cierra: no le queda ningún método de autenticación.
3. Con el bit 23 (RSA) en vez del 26 (`ft=0x0CF0A00`) pero con otra MAC en el nombre: manda `Apple-Challenge` y cierra al
   recibir la respuesta — la firma RSA incluye la MAC del receptor y el iPhone la compara con la del nombre anunciado.
4. Igual que 3 con la MAC real: **conecta y suena, sin SharePlay.**

Conclusión: el iPhone ofrece SharePlay en AirPlay 1 solo a receptores con **autenticación MFi** (chip de Apple en
equipos certificados). No se imita: es un mecanismo de autenticación de Apple y no se intenta saltar.
Rutas que sí dan SharePlay: Bluetooth a la sala, o AirPlay al Yamaha.

Bits de `ft` usados (lista de funciones AirPlay): 9 audio, 11 audio redundante, 16–19 metadata/formatos,
22 (sin confirmar), 23 autenticación RSA, 26 autenticación MFi.

---

## Puente AirPlay hacia el Yamaha (tiempo real con SharePlay)

**Funciona, con SharePlay** — 2026-12-07 (confirmado en el iPhone): `ahora_av_bridge.py` (servicio `ahora-av-bridge`) se anuncia como «Sala (Yamaha)» con el
TXT del Yamaha (MAC propia, distinta de la de shairport) y reenvía RTSP (TCP :5200 → Yamaha :1024) y los tres canales
UDP (audio, control, tiempo; reescribe los puertos de `Transport` en SETUP). El `auth-setup` MFi lo contesta el Yamaha,
así que el iPhone acepta la conexión (no depende de la IP). En AirPlay 1 el RTSP va en claro: `progress:` (inicio/actual/fin
en RTP, da la duración), DMAP (título/artista/álbum), FLUSH (pausa/salto) y los paquetes de sincronía (0xd4, cada ~1 s)
con la marca RTP que suena *ya* (descontado el búfer). Posición = (RTP sonando − inicio)/44100. `Audio-Latency` del
RECORD del Yamaha: 4096. Fuente `avb` en ahora_suena.py (prioridad sobre el reloj estimado `av`), desfase AHORA_OFFSET_AVB.
- Al cambiar de canción el iPhone manda 2–3 `progress` seguidos (el primero puede ser de la canción anterior); vale el último.
- **Duración vieja al cambiar de canción** — 2026-12-07: la DMAP con el título nuevo llega ~2 s antes que su `progress`.
  El puente reportaba la canción nueva con la duración de la anterior y la búsqueda en Apple (que puntúa por duración)
  elegía otra versión («Callaita» → Boiler Room de 175 s, sin letra por palabra ni portada animada). Arreglo: al cambiar
  de título el puente borra inicio/fin hasta el `progress` nuevo, y ahora_suena espera hasta 5 s la duración antes de buscar.
- **Portada guardada en la TV**: `/cover?id=` tenía `max-age=86400` y la misma URL para la misma canción; al corregir la
  versión, la TV seguía con la portada (y los orbes) viejos. `cover_src` y `/motion` llevan ahora el `album_id`.

---

## Orbes al ritmo: ¿se puede leer el audio del puente?

**No se puede descifrar: la llave va con MFi-SAP** — 2026-12-07, captura pasiva del RTSP en :5200 con `dumpcap`
(tiene `cap_net_raw`, no hace falta root ni reiniciar el puente). En una sesión real con el Yamaha (con SharePlay):
- `POST /auth-setup` de 33 bytes (1 byte de modo + llave pública Curve25519 del iPhone); el modo vino en `0x01`.
- ANNOUNCE (SDP): `a=rtpmap:96 AppleLossless`, `a=fmtp:96 352 0 16 40 10 14 2 255 0 0 44100` (ALAC, 352 muestras por
  paquete, 16 bit, estéreo, 44.1 kHz), **`a=mfiaeskey`** + `a=aesiv`, `a=min-latency`, `a=max-latency`.
  No hay `rsaaeskey` (la que se abre con la llave RSA de AirPort Express) ni `fpaeskey` (FairPlay).
- Los paquetes de audio (RTP pt 96) van cifrados: entropía ~7.8 bits/byte y sin la cabecera ALAC en claro (un ALAC
  estéreo sin cifrar empieza con `0x20`). Los bytes que sobran del último bloque de 16 sí van en claro (como en RAOP).
- Por qué no se abre: la llave AES de la sesión va envuelta con un secreto que sale del intercambio ECDH Curve25519 del
  `auth-setup`; el puente solo ve las dos llaves públicas. Meterse en medio con llaves propias tampoco sirve: el chip
  MFi del Yamaha firma (llave pública del servidor + la del iPhone) y el iPhone lo comprueba (protocolo STS). Es la
  autenticación de Apple y no se intenta saltar.
- Idea descartada por ahora: anunciar el puente solo con `et=0` (sin cifrado, que el Yamaha también acepta) para que el
  iPhone mande el audio en claro. Arriesga el SharePlay y la compatibilidad; habría que probarlo con un segundo anuncio
  de prueba con el usuario presente. No se hizo.

**Lo que sí se puede leer: el tamaño de cada paquete** — 2026-12-07: ALAC es compresión sin pérdida con predicción
lineal; cada paquete trae 352 muestras (8 ms) y su tamaño depende de cuántos bits cuesta el residuo: crece con el
volumen (~1 bit por muestra y canal cada 6 dB) y sobre todo con los golpes (transitorios que la predicción no
adivina). El cifrado (AES por bloques) conserva el tamaño. En 30 s de una canción real: 3760 paquetes, de 419 a 1233
bytes (mediana 826), y la autocorrelación de los aumentos de tamaño marca un pulso claro a 0.479 s (125 BPM,
coeficiente 0.55) con sus armónicos a 2 y 3 tiempos. Es una señal real del audio, a 125 valores por segundo, sin
descifrar nada. No separa graves de agudos: es «cuánto pasa» en el audio, no el RMS exacto.

**Cuánto antes llega el audio** — 2026-12-07: en los paquetes de sincronía (0xd4) la marca «la siguiente» va 1.750 s
(77175 muestras) delante de la que suena; el último paquete de audio recibido va 1.82–1.90 s delante de lo que suena.
O sea: cada valor de ritmo se conoce ~1.8 s antes de oírse; hay tiempo de sobra para mandarlo por el túnel y que la
página lo aplique justo cuando suena (marca RTP del paquete − RTP que suena ahora, de la sincronía).

**Prueba en sombra con música real** — 2026-12-07: sin tocar el puente, `dumpcap` pasivo alimentó las mismas funciones
del puente (`on_audio`/`on_sync`) y un proxy de vista previa sirvió la página a Chromium sin ventana (`?ritmo=debug`
guarda el brillo de cada cuadro). Brillo de los orbes: 0.95–1.21 (mediana 1.09), ~19.4 cuadros/s, salto máximo
entre cuadros 0.10 (sin parpadeo). Correlación brillo ↔ golpes por reloj de pared: r = 0.74 con **70 ms de atraso**
(subida del suavizado de 60 ms + muestreo a 20 fps). Se lee el búfer 60 ms adelantado → atraso 10 ms. Esto mide la
hora que da la sincronía RTP (la misma con la que la letra va bien); falta confirmarlo al oído en la sala.

**CPU de la sala** — 2026-12-07 (/proc/stat 60 s): con música real y la página anterior, 7.9 % total (Brave 24 % de
un núcleo). Página nueva con el ritmo apagado y una canción «sonando» simulada: 7.0 % (Brave 21 %). La medición con
el ritmo prendido quedó **pendiente**: la prueba se interrumpió. Costo esperado: una petición pequeña cada 0.4 s
(además de `/status` cada 0.7 s) y una uniforme más en el shader; los orbes siguen a 20 fps y 1/5 de resolución.
Para medirlo, con música por «Sala (Yamaha)»: `/proc/stat` de la sala 60 s con `curl -d on|off 127.0.0.1:8780/ritmo`.
**Error a no repetir**: para simularlo se paró `ahora-av-bridge` y se puso un puente falso en :8791; «Sala (Yamaha)»
desapareció del iPhone mientras el usuario quería usarla. Las pruebas van en otros puertos sin tocar los servicios.

---

## Uso de los servidores de Apple (auditoría 2026-12-07)

Bien: portada y video en caché por `album_id`, álbum con TTL 7 días, TTML por `songId`; el código Python nunca manda
media-user-token ni cookies; token de la extensión (no se raspa); en reposo no hay peticiones; reinicio = 0 peticiones.
Riesgos, de mayor a menor:
1. **Letras con la cuenta** (extensión, `page.js`): sin cola ni deduplicación (`lyricsDone.delete`), `want/` reescrito
   cada ~4 s hasta 20 s (hasta ~10 peticiones por canción si Brave tarda), cualquier error (401/403/429) se trata
   como 404 → `.none` permanente; no respeta `Retry-After`; pide letras aunque esa cuenta no reproduzca la canción.
2. **Ráfagas**: un hilo `enrich` por cambio de pista, sin límite global; saltar 5 canciones = 5 hilos con búsquedas,
   álbum, portada y video a la vez; `.am.json` se escribe al final (~25 s).
3. **Errores**: sin backoff para 403/429/5xx; un 401 hace raspado del JS de music.apple.com sin candado;
   `fetch_video` reintenta 3× sin caché negativa.
4. **Caché**: clave por hash de título/artista (el mismo tema con otro texto se vuelve a buscar); un error transitorio
   queda guardado como «no encontrada» para siempre.
5. User-Agent de Chrome 131 falso desde Python (huella inconsistente; afecta a la IP, no a la cuenta).
6–8. `lyrics_watch` sigue aunque no suene nada; la extensión pide letra de cada pista del reproductor web; hasta 3
   búsquedas `limit=25` por canción.

### Correcciones (2026-12-07)

Pausa compartida = `~/.cache/maclock/applemusic/cooldown` (JSON `{"until", "level", "status", "source"}`): la escriben
la extensión (vía el host) y `applemusic-motion.py`; la respetan todos (extensión, host, MacLock, ahora-suena).
Ritmo compartido entre procesos (`ratelimit`, cubeta ~1 petición/s, ráfaga 3) en `http()` de `applemusic-motion.py`.

1. **Corregido** — extensión v1.4: cola en serie (≥ 4 s entre peticiones, tope 40/h en la página y en el host),
   deduplicación (en curso / ya resuelta; se quitó `lyricsDone.delete`); 404 → `.none`; 401/403/429/5xx o red →
   pausa compartida (Retry-After o 1→2→4…→60 min), sin `.none`; 400 → se descarta sin pausa. Ya no pide la letra de
   cada pista del reproductor: MacLock la pide con `want/` solo con la pantalla bloqueada. El host filtra los pedidos
   (TTML o `.none` < 7 días, repetidos < 10 s, pedidos de > 2 min, pausa) y los anota en `lyrics.log`.
2. **Corregido** — `lyrics_watch`: `want/` una vez por canción tras ~10 s sonando; máx. 3 reintentos (15 → 60 → 300 s)
   solo sonando y sin pausa; si nadie recogió el pedido (Brave cerrado) no cuenta como intento.
3. **Corregido** — un solo hilo para el catálogo, solo la pista más reciente (antirrebote 3 s; en caché va directo);
   cubeta compartida; `.am.json` justo después de la búsqueda; candado por álbum (`flock`) en portada y video.
4. **Corregido** — `http()` central: pausa compartida para 403/429/5xx (y 401 sin token nuevo); token de la extensión
   primero, raspado ≤ 1 vez cada 6 h con candado y caché negativa (`token-scrape.json`); fallo de video →
   `am-<id>.video-fail` (1 día), sin reintentos; tienda configurada (`MACLOCK_STOREFRONT` o la de la cuenta).
   MacLock: canción → álbum en caché (`am-song-<id>.json`); lo que está en caché no pide token ni red.
5. **Corregido** — «no encontrada» con fecha (7 días; `nf_at` en `.am.json`); error pasajero no se guarda (esa pista
   no se reintenta antes de 1 h); índice `norm(título)|norm(primer artista)` → canción (`am-index.json`, compartido
   con MacLock; si la duración difiere > 5 s se vuelve a buscar); búsquedas `limit=10` con corte en coincidencia
   exacta. User-Agent honesto (`ahora-suena/1.4 …`, `MacLock/1.4 …`); comprobado con una búsqueda real: responde bien.
   `.none` de letras también vence a los 7 días.
Pendiente (riesgo bajo): las letras para ahora-suena las pide la cuenta aunque esa cuenta no reproduzca la canción
(inherente; ahora con tope y pausa). AlbumOrbs baja la portada de MPRIS (mzstatic, CDN público) una vez por cambio
de portada en cada monitor.

---

## shairport-sync

- **Salida `stdout` en AirPlay 2** — 2026-12-06: por omisión sale en **S32_LE a 48 kHz**, no S16_LE/44.1 kHz. Si el
  reproductor de la sala lo lee como s16le 44.1 kHz suena ruido blanco en un canal y el otro con el tono bajo.
  Se fija en la configuración propia: `stdout = { output_rate = 44100; output_format = "S16_LE"; }`.
- **Metadata por tubería (AirPlay 2)**: se quedaba con la canción anterior y nunca mandaba `prgr` (progreso); el iPhone
  además manda un «Cargando…» provisional. Se usa **MPRIS** (`org.mpris.MediaPlayer2.ShairportSync`) en su lugar.
- **AirPlay 1 / modo clásico** — 2026-12-07: el paquete de Arch está compilado solo con AirPlay 2. Para modo clásico
  hay que compilar aparte sin `--with-airplay-2` (se dejó en `~/.local/opt/shairport-classic`, servicio
  `ahora-airplay1-sala.service`). Usa el mismo nombre MPRIS: no pueden correr las dos versiones a la vez.
  El iPhone (AirPlay/1005.x) se conecta con `Apple-Challenge` (RSA); el receptor firma con su MAC real.
- `-vv` da el intercambio RTSP completo (útil para ver qué pide el iPhone).

---

## Bluetooth (PC de la sala como bocina)

- El adaptador venía bloqueado por rfkill (soft block).
- Class of Device de la sala: `0x7c0104` (computadora). Aun así SharePlay apareció tras marcarlo en el iPhone como
  «Bocina»; no hizo falta cambiar la clase.
- La metadata (título, artista, álbum, posición, duración) llega por AVRCP (`org.bluez.MediaPlayer1`), con posición
  exacta: es la fuente más precisa. Desfase usado: −0.2 s.

---

## Apple Music / letras

- Catálogo de Apple con el token web de MacLock: la búsqueda debe exigir coincidencia de artista (con iTunes Search
  salía la portada de otra canción con el mismo título).
- Las letras de Apple vienen por **sílabas** («despe» + «luquen»): hay que agruparlas por palabra para que no se
  partan al cambiar de renglón.
- La letra palabra por palabra solo se obtiene a través de la extensión de MacLock en la página de Apple Music abierta
  en Brave (v1.3: pedido `want/<songId>`; v1.4: cola en serie y pausa compartida, ver arriba). Si se recarga la
  extensión, hay que recargar también la pestaña (las páginas viejas conservan el script anterior). El primer pedido
  puede perderse: se reintenta como máximo 3 veces (15 s → 60 s → 300 s).
- `contentRating == "explicit"` del catálogo da la etiqueta «E».
- Pantalla completa de Apple Music web a 1920×1080 (para copiar la maqueta): portada de 595 px a 230 px del borde;
  letra desde x = 960, línea actual al ~38 % de la altura, ~48 px en negrita; demás líneas ~30 % de opacidad y
  desenfocadas; palabras sin cantar ~50 % de blanco.

---

## PC de la sala / TV

- **Encendido automático probado** — 2026-12-07: con todo apagado, al elegir «Sala (Yamaha)» el AV encendió a los 3 s
  (la música sonó a los 7 s, con SharePlay), la TV a los 14 s y la PC de la sala a los 21 s (arranque ~27 s). BIOS
  Biostar: «ErP Control: Disabled» + «PME Wake up from S5: Enabled». El primer intento falló porque el paquete llegó
  12 s después de iniciar el apagado (la PC aún no estaba en S5). Se activó el inicio de sesión automático de LightDM
  (`/etc/lightdm/lightdm.conf.d/70-ahora-autologin.conf`); `sudo` sigue con contraseña y la sala no guarda llaves SSH.
- **Arranque lento de la sala** — 2026-12-07: la página tardaba 48 s desde que el iPhone elige la bocina. `ufw` tardaba
  ~13 s en cargar y estaba ordenado `Before=network-pre.target`, así que la red y LightDM lo esperaban. Arreglo (con
  sudo en la sala): copia de la unidad en `/etc/systemd/system/ufw.service` sin esa línea (ufw carga en paralelo;
  deshacer: borrar la copia) y `ModemManager` deshabilitado (no hay módem, 11.7 s de CPU). Un drop-in con `Before=`
  vacío NO sirve: systemd no reinicia esa lista. Además el túnel se reconecta al despertar y el kiosco revisa cada 1 s.
- **El login automático se caía** — 2026-12-07: al acelerar el arranque, LightDM (7 s) arrancaba sobre `simpledrm` antes
  de que cargara `amdgpu` (22 s); al tomar la pantalla, la sesión gráfica se caía, LightDM mostraba el panel de login
  (el automático es una vez por arranque) y el bucle del kiosco de la sesión vieja quedaba huérfano: dos bucles
  apilaban ventanas de Brave. Arreglo: `amdgpu` en `/etc/initramfs-tools/modules` + `update-initramfs -u` (ahora carga
  a los 13 s, antes que LightDM); el kiosco usa `flock` (una sola copia, espera a que la huérfana salga), sale si
  `xset q` falla, cierra Brave viejos antes de lanzar y Brave no hereda el candado (`9>&-`).
- **Cadena tras los arreglos**: AV 1 s, TV 9 s, sala 29 s, kiosco a los 38 s (antes 48 s). Arranque de la sala 31 s
  (kernel 15.6 s por la GPU Kaveri, espacio de usuario 9.4 s; antes 25 s).
- **Driver de video `radeon` en vez de `amdgpu`** — 2026-12-07: la Kaveri estaba forzada a `amdgpu`
  (`radeon.cik_support=0 amdgpu.cik_support=1` en GRUB y `/etc/modprobe.d/amdgpu.conf`), que tardaba ~11 s en
  inicializar. Con `radeon` (parámetros invertidos y `radeon` en el initramfs): driver listo a los 3.5 s, kernel 5 s
  (antes 15.6 s), sesión automática a los ~12.6 s del espacio de usuario. Respaldos en la sala: `/etc/default/grub.bak`
  y `/etc/modprobe.d/amdgpu.conf.bak-ahora`. Con `radeon` la salida se llama `HDMI-0` (con `amdgpu`, `HDMI-A-0`): el
  kiosco tenía el nombre fijo y dejó la TV en 4K30 (animaciones a saltos); ahora detecta la salida conectada.
- **Suspensión + Wake-on-LAN: no funciona** — la sala solo tiene `s2idle` (sin S3); con `Wake-on: g` y la tarjeta
  habilitada para despertar, el paquete mágico no la despierta desde la suspensión (2 min sin respuesta). Desde
  apagada (S5) sí. Para silencio y consumo: apagarla.
- **Ventilador**: la BIOS mostraba 3901 RPM a 52 °C; Brave usa ~40 % del CPU a 1080p60 con orbes + desenfoque.
- **Página y Brave aligerados para el CPU viejo** — 2026-12-07: orbes a 20/10/6 cuadros por segundo (sonando /
  pausa / espera) y a 1/5 de resolución; letra sin desenfoque (se reactiva con `?fx=1`); Brave con VA-API
  (`AcceleratedVideoDecodeLinuxGL,VaapiVideoDecoder`), `--enable-zero-copy`, sin extensiones, sync ni tareas de
  fondo, `--renderer-process-limit=2`. CPU de la sala: en espera 24 % → 11 %; con música ~40 % → 17 % (Brave página
  107 % → 29 % de un núcleo). A 1080p60 sin desenfoque la letra se ve fluida (confirmado por el usuario).
- **Apagado automático de la sala**: ahora_suena apaga la sala (sesión de MATE por SSH) tras `AHORA_SALA_APAGAR_MIN`
  (10) minutos encendida sin música; se cuenta desde la última música o desde que la sala se encendió.
- **Initramfs de 92 MB**: `MODULES=dep` solo baja los módulos (1.3 MB); 69 MB son firmware de drivers integrados en
  el kernel de Ubuntu que `mkinitramfs` agrega siempre (`add_builtin_firmware`). No vale la pena tocar los scripts del
  sistema por ~1 s. Se quitó `splash` y se puso `GRUB_RECORDFAIL_TIMEOUT=0`.
- **Medición tras optimizar** (03:32): AV 1 s, TV 4 s, sala responde a los 29 s, página en ~27 s (cronómetro del
  usuario). Arranque 32 s: el kernel volvió a 16.5 s porque con `MODULES=dep` el initramfs incluye `amdgpu` (coincide
  con la GPU aunque `cik_support=0`) y cargar ese módulo de 21 MB tarda ~12 s en este CPU antes de descartarlo.
  Solución: `blacklist amdgpu` en `/etc/modprobe.d/` + `update-initramfs -u`.
- **`blacklist amdgpu`: arranque de 32 s → 20.7 s** — 2026-12-07: con `/etc/modprobe.d/ahora-no-amdgpu.conf`
  (`blacklist amdgpu`) + `update-initramfs -u`, `amdgpu` ya no se carga (0 en lsmod). systemd-analyze: firmware
  3.6 s + loader 2.4 s + kernel 4.5 s (antes 16.5 s) + userspace 10.2 s = 20.7 s. Sesión automática a los 9.4 s del
  kernel, Brave arrancando a los 14.8 s. Una sola ventana del kiosco. El usuario lo nota "sumamente rápido".
  Deshacer: `sudo rm /etc/modprobe.d/ahora-no-amdgpu.conf && sudo update-initramfs -u`.
- **Duetos: Apple marca quién canta cada línea** — 2026-12-07: el TTML trae `<ttm:agent type="person|group|other"
  xml:id="v1">` (a veces con `<ttm:name>`) y cada `<p>` lleva `ttm:agent="vN"`; los coros de fondo van en spans
  `ttm:role="x-bg"`. En la caché: 57 de 83 letras con agentes, 17 con más de una persona (hasta 6). Regla como Apple
  Music: la voz principal (`v1`, primera persona declarada, aunque no sea la primera en cantar) a la izquierda, las
  demás personas a la derecha; `group` (ambos) y `other` (intros, voces sueltas) a la izquierda. El parser compartido
  con MacLock (`applemusic-lyrics.py`) ahora devuelve `agent` por línea y `agents`; `lados_duo()` en ahora_suena
  marca `side: "r"`. Todo sale de los TTML ya guardados: ninguna petición nueva a Apple.
  **Corregido el mismo día (ver la entrada siguiente): esa regla fija no es la de la app.**
- **Duetos: la app de Apple Music alterna de lado cuando cambia la voz** — 2026-12-07: el usuario veía en la TV
  líneas del lado contrario al del iPhone. Con PASIEMPRE (v2000 + 6 personas) la regla fija dejaba v1 a la izquierda
  y v2…v6 (95 de 113 líneas) a la derecha, y el intro `other` a la izquierda. Fuentes:
  - Apple, guía de TTML para letras: tipos `person`/`group`/`other`; «si hay varios agentes, la función Dueto pone la
    letra en lados opuestos»; `ttm:agent` va en un solo nivel (`<div>` **o** `<p>`).
  - Código de Apple ya en la caché de Brave (MusicKit web, `amp-lyrics-display-synced-line`, sin pedir nada):
    `agent = p["ttm:agent"] || "v1"` y `is-secondary-vocalist = agent !== "v1"` → derecha; dueto = alguna línea no
    v1, ancho 75 %. Es la regla de **music.apple.com**, no la del iPhone (ahí todo lo que no sea v1 va a la derecha,
    incluso `group`/`other`).
  - Implementaciones que imitan la **app** (AMLL `ttml/amll-converter.ts` «Apple Music 风格的对唱识别», Gramophone
    `SemanticLyrics.kt` TTML_AGENT_SMART_SIDES, am-lyrics `calculateLineAlignments`): la primera voz a la izquierda
    (a la derecha si es `other`), **cada cambio de voz cambia de lado**, `group` siempre a la izquierda y no cuenta
    para alternar. En Gramophone #470, alguien que revisó la app: «en la app oficial `other` va a la derecha»; ancho
    de dueto 85 % (`lyrics_karaoke_duet_line_width_percent`). Gramophone y am-lyrics además invierten todo si ≥ 85 %
    queda a la derecha: heurística propia (era un TODO), no se copió.
  Ahora `lados_duo()` alterna así (cambian 36 de las 42 letras con más de una voz; las de dos personas que empiezan
  con v1 quedan igual), y en duetos las líneas ocupan 80 % de la columna (antes `.ln` medía 62u de 64u y `.ln.r` solo se movía
  2u: casi solo cambiaba la alineación). Caché revisada: el `<p>` siempre trae su agente; `<div>` (41 letras) y
  `<body>` (12) también lo traen como resumen (31 `<div>` no coinciden con sus `<p>`): se usa el del `<p>` y, si
  faltara, el del `<div>`/`<body>` (parser compartido, mismo formato para MacLock). Ningún `<span>` trae agente y
  ningún x-bg es de otra voz: el coro de fondo va dentro de su línea y la sigue. Letras por línea (`Line`) también
  traen agentes. LRCLIB no trae: sin lados. La TV necesita recargar la página para el ancho del 80 %.
- **El Yamaha volvió a perder su IP** — 2026-12-07 04:07, ya con la reserva DHCP en el router: la conexión AirPlay se
  cerró y el AV respondió por mDNS en 169.254.x.x (dirección autoasignada); esta PC no tiene ruta a 169.254/16, así
  que ni el relay ni la API YNC lo alcanzan. El puente no se había reiniciado (corre desde 02:46): no lo causó un
  cambio de código. Se arregla reiniciando la red del AV (desenchufarlo ~10 s) para que pida DHCP otra vez.
- **«Sala (Yamaha)» desapareció** (04:10): el agente de los orbes paró `ahora-av-bridge` para una prueba con un
  puente falso (`tools/puente_falso.py`) y lo dejó parado. Se mató el falso y se arrancó el real. Regla: ninguna
  prueba puede parar el puente; se usa otro puerto/servicio.
- **El Yamaha cambia de puerto AirPlay al reiniciarse** (1024 → 1026 tras ponerle IP fija y reiniciar). El puente
  tenía 1024 fijo y además filtraba el mDNS por ese puerto. Ahora toma el puerto del anuncio mDNS del Yamaha
  (descartando el del propio puente, 5200) y `AHORA_AV_RTSP_PORT` queda solo como respaldo. IP fija configurada
  en el propio Yamaha (DHCP off) para que no vuelva a 169.254.
- **Orbes al ritmo confirmados en la TV** — 2026-12-07: el usuario confirma que el pulso coincide con la música.
  CPU de la sala con música y pulso prendido: 15 % total (30 s), 37 °C; antes de optimizar eran ~40 %, así que el
  pulso no se nota en el consumo.
- **Piezas de Apple Music separadas de MacLock** — 2026-12-07: applemusic-motion/lyrics/host y la extensión vivían
  solo en `~/.config/quickshell/MacLock` (copia de 0-ss/MacShell sin enlace al original): actualizar MacLock las
  habría borrado. Ahora están en `~/Projects/applemusic-puente` (historial conservado con `git filter-repo`);
  ahora-suena las carga desde `AHORA_APPLEMUSIC_DIR` y MacLock desde `APPLEMUSIC_DIR` (mismo valor por defecto).
  Caché y estado no se movieron (`~/.cache/maclock/applemusic`), así que no hubo que pedir nada de nuevo a Apple.
  El host de mensajería nativa se registró en la ruta nueva con `instalar.sh`; la extensión sigue cargada desde la
  ruta vieja (enlace) hasta recargarla en brave://extensions (el ID no cambia por la `key`).
- **Títulos con «&amp;»**: la API YNC del Yamaha manda el texto escapado dos veces (`&amp;amp;`); se deshacía una
  sola vuelta. Ahora `desescapar()` usa `html.unescape` hasta que el texto no cambia.
- **Anuncio mDNS sin vigilancia**: si `avahi-publish-service` moría, el servicio seguía «activo» pero el iPhone ya no
  veía «Sala (Yamaha)». El puente lo revisa cada 5 s y lo relanza.
- **ahora-doctor y huecos de diagnóstico** — 2026-12-07: `ahora_doctor.py` (solo lectura, `--json`, `--sin-sala`,
  `esperar-y-reiniciar`) revisa servicios, puente (`GET /salud`: IP/puerto del receptor en uso, anuncio vivo, código
  más nuevo que el arranque), receptor por mDNS (link-local, puerto/IP distintos), Apple (pausa, host, pedidos sin
  recoger) y la sala (bucles/ventanas del kiosco, 1080p60, amdgpu, kiosco distinto del repo) y apunta al síntoma de
  SOLUCION-PROBLEMAS. Lección al probarlo: un puente viejo contesta `/status` a cualquier ruta, así que el doctor
  exige la clave `anuncio_vivo` antes de fiarse de `/salud`.
  Huecos corregidos: el volumen y la lectura YNC usaban la IP fija de `AHORA_AV_URL`; ahora siguen la IP del
  receptor por mDNS (y la vuelven a buscar tras 3 fallos, máx. 1/min). `ahora.env(.example)` tenía valores con
  espacios y paréntesis sin comillas: `source ahora.env` fallaba; ahora van entre comillas (systemd las quita).
- **AutoMix por AirPlay 1 (puente al RX-V477)** — 2026-12-07: funciona (iOS 26.1+). El iPhone **no manda ningún
  estado de «mezclando»**: solo cambia de pista antes de que acabe la anterior, con DMAP nuevo + `progress` cuyo
  `inicio` cae antes del `fin` de la canción anterior. El solape `(fin_anterior − inicio_nuevo) / 44100` es la mezcla:
  medido 1.4 s (SACRIFICIO → ALMAS GEMELAS) y 4.6 s (Candy → LA INOCENTE); en un álbum continuo (Tainy) ~0.03 s.
  Saltar de canción con AutoMix tampoco manda FLUSH (solape de 80–110 s = la canción no terminó). Como el `inicio`
  marca el instante exacto en que empieza la canción nueva dentro del audio, la letra y la portada cambian en el
  momento correcto aunque la anterior siga sonando de fondo unos segundos.
- **Fundido de AutoMix** — 2026-12-07: el puente guarda el `fin` de la canción anterior al llegar el DMAP nuevo y,
  con el primer `progress` de la nueva, publica `mezcla` (s de solape, 0.3–15 s; fuera de ese rango no es mezcla) en
  /status del puente y del servidor. La página congela la portada anterior en un `<canvas>` (también el cuadro
  actual si era animada) y clona su última línea; los funde durante lo que queda de la mezcla (`mezcla − pos`, mín.
  0.8 s) o en 0.4 s si a los 3 s no llegó mezcla. Mientras dura, no se oculta la columna de letra (antes desaparecía
  hasta cargar la nueva). Probado en Chromium sin ventana con un servidor falso, en tiempo real vía CDP (en tiempo
  virtual las transiciones CSS no se ven a medias).
- **Apagar la TV** por red requiere vincular la PC con la TV LG (aviso en pantalla, una vez); el AV en Standby no la
  apaga por HDMI-CEC.
- **Entrada de la TV por la red** — 2026-12-07: la Radeon de la sala no tiene HDMI-CEC (casi ninguna tarjeta de PC),
  así que la TV no cambia sola a la entrada de la sala. Se usa la API local de webOS (`ahora_tv.py`, websocket 3001
  cifrado / 3000): `ssap://tv/switchInput` `HDMI_1`, tras comprobar `getForegroundAppInfo` (`com.webos.app.hdmi1`)
  para no repetir. El registro necesita el manifiesto firmado público de LG (el de aiowebostv); sin firma la TV
  niega permisos. Con la TV apagada no aparece en la red (ni mDNS, ni SSDP, ni ping): solo despierta con WoL.
  Pendiente de probar con la TV real: vincular (aviso en pantalla, una vez) y medir cuánto tarda en aceptar
  `switchInput` tras abrir el puerto (se reintenta hasta 60 s).
- **TV vinculada; la sala está en HDMI 2** — 2026-12-07: `ahora_tv.py entradas` muestra HDMI 1 y HDMI 2 conectados;
  la PC de la sala (vía Yamaha) entra por **HDMI 2** (`AHORA_TV_ENTRADA=HDMI_2`). Al cambiar la variable hay que
  reiniciar el puente (systemd le pasa `ahora.env` solo al arrancar).
- **Apagar la sala por SSH** pide autenticación de polkit; desde la sesión gráfica sí se puede:
  `dbus-send --session --dest=org.gnome.SessionManager /org/gnome/SessionManager org.gnome.SessionManager.RequestShutdown`.
- **Ventanas acumuladas del kiosco** — 2026-12-07: matar Brave a la fuerza para recargar la TV hacía que al reabrir
  restaurara la sesión anterior; se juntaron 13+ ventanas «Ahora suena» y la del frente quedó en blanco. El script del
  kiosco ahora borra las sesiones del perfil y marca `exit_type: Normal` antes de cada arranque. Ojo: un script de `sh`
  que ya corre no relee los cambios; hay que matar el bucle y relanzarlo (`setsid nohup … &` con `DISPLAY=:0`).
- **Volumen del Yamaha**: API YNC `Main_Zone/Basic_Status` → `<Volume><Lvl><Val>-370</Val><Exp>1</Exp>` (= −37.0 dB)
  y `<Mute>`; RX-V477 de −80 a +16.5 dB. Se consulta cada 1 s mientras suena (10 s si no) y se muestra abajo a la izquierda.
- **4K a 60 Hz imposible**: la tarjeta madre de la sala solo tiene HDMI 1.4 (4K máx. 30 Hz) y el AV también se queda en
  4K30. Se usa 1080p60. Para 4K60 haría falta una tarjeta de video con HDMI 2.0 conectada directo a la TV.
- **Cambiar la resolución con audio sonando** dejó trabado PipeWire en la sala (la salida HDMI en RUNNING pero sin
  datos). Se arregla reiniciando `pipewire pipewire-pulse wireplumber`, reconectando el iPhone por Bluetooth y
  reiniciando el receptor AirPlay de la PC. El kiosco ahora solo cambia el modo si es distinto.
- La sala tiene el sistema en español: para leer la salida de `pactl` usar `LC_ALL=C`.
- Con la página nueva (desenfoque en las líneas de letra) el CPU queda ~80 % libre con el fondo animado.

---

## Efectos estilo Apple Music y margen de la sala (2026-12-07)

**Qué hay** (`web/index.html`, apagado por defecto; la TV no cambia hasta poner la bandera en la URL del kiosco):
`?fx=2` = los tres; sueltos `?fx=muelle,crece,brillo`; `?fx=1` sigue siendo el desenfoque (se pueden juntar: `?fx=1,2`).
- **muelle**: al cambiar de línea la lista salta sin transición y cada línea visible (3 arriba, 9 abajo) arranca
  desplazada lo que saltó y vuelve con un resorte amortiguado (z = 0.62, 1.4 Hz: se pasa ~8 % y se asienta en
  ~1.1 s), escalonado 45 ms por línea desde la anterior a la actual (tope 8). Web Animations sobre `transform` con
  fotogramas precalculados (sin `linear()`), así que lo anima el compositor sin repintar. Si llega otro cambio a
  medio camino, cada línea parte desde donde iba (no da tirones).
- **crece**: palabras (grupo `.wd`, no sílabas sueltas) que duran ≥ 0.9 s: `scale` hasta 1.07 mientras se llenan
  (curva suave) y vuelven en 0.5 s al terminar. Se calcula con la posición de la canción (`--g` en `fillLine`, ~30/s),
  así que respeta pausas y saltos.
- **brillo**: las mismas palabras: copia del texto en `::after` (transparente, `text-shadow` fijo) detrás de la
  palabra, en capa propia (`will-change: opacity`) y solo se anima su opacidad con `--g`. El desenfoque de la sombra
  se dibuja una vez. Con la bandera, el recorte de `.lyr` se abre 3u a la izquierda para que el halo de la primera
  palabra no se corte (sin la bandera, la maqueta es idéntica: medido, la línea empieza en x = 960 en ambos casos).
- Cálculos puros en el bloque `FX` (entre marcas `---8<---`), probados con node en `tests/test_efectos.py`.

**CPU de la sala**: AMD PRO A8-8650B (Godavari/Kaveri, 4 núcleos, 3.2 GHz, GPU integrada Radeon R7 con driver
`radeon`), 3.3 GB de RAM. Temperatura (`k10temp`/`radeon`/`acpitz`): 38–44 °C en todas las pruebas; las RPM del
ventilador no se exponen.

**Base real (kiosco sin tocar, música real, /proc/stat)**: canción **sin** portada animada: 9.8 % del CPU total
(Brave del kiosco 30 % de un núcleo: renderer 13.5 + GPU 14.5; Xorg 6 %). Canción **con** portada animada:
33.5 % total (renderer 87–135 % de un núcleo, GPU 29 %). Margen con la página actual: ~90 % libre sin video,
~65 % con video.

**Portada animada decodificada por software** — causa del renderer al 87–135 %: Brave (Flatpak) usa
`FFmpegVideoDecoder` (`kIsPlatformVideoDecoder: false`) para el MP4 H.264 High 1080×1080 a 30 fps; solo el video
cuesta ~66–69 % de un núcleo. En el Flatpak `vaInitialize` falla con `radeonsi_drv_video.so … init failed /
resource allocation failed`, aunque el driver está en el runtime (`org.freedesktop.Platform.GL.default` 25.08) y en
el sistema `vainfo` sí funciona (Mesa 25.2.8, radeonsi sobre `radeon`, H.264 VLD). No es el sandbox de la GPU
(igual con `--disable-gpu-sandbox`), ni `LIBVA_DRIVER_NAME=radeonsi`, ni `VaapiIgnoreDriverChecks`. Probado en una
instancia aparte, sin tocar el kiosco. Opciones (sin probar): Brave/Chromium nativo (.deb, usa el Mesa del sistema;
`[SUDO → USUARIO]`), volver a `amdgpu` (arranque ~11 s más lento) o servir la portada animada reducida (p. ej.
540×540: ~¼ del costo de decodificar).

**Cómo se midió** (sin tocar el kiosco: el usuario estaba viendo la TV con música): en la sala, servidor falso en
otro puerto (canción de 900 s con letra palabra por palabra; modo estrés: 2 palabras sostenidas por línea y línea
cada ~2.5 s) y un segundo Brave Flatpak **sin ventana** (`--headless=new` con `DISPLAY=:0`, perfil aparte, CDP solo
en 127.0.0.1) con las mismas banderas del kiosco: usa la Radeon (ANGLE radeonsi, WebGL y composición por hardware;
sin `DISPLAY` no hay WebGL y no sirve). CPU por proceso según el `--user-data-dir` de cada proceso (el Flatpak
cuelga los renderers de otro zygote: por árbol de procesos no aparecen). Escenarios intercalados en rondas (20 s
cada uno) para que el vaivén del kiosco afecte a todos por igual; se descartaron dos ventanas que se pisaron con
otra prueba. Cuadros: traza CDP (`PipelineReporter`) y contador de `requestAnimationFrame`.

| Escenario (instancia de prueba) | Normal: renderer + GPU (% de 1 núcleo) | Estrés: renderer + GPU | CPU total sala (estrés) |
|---|---|---|---|
| base (página actual) | 77 (28 + 46) | 77 (29 + 45) | 33.9 % |
| muelle | 78.5 (+1.5) | 81 (+3.5) | 34.8 % |
| crece | 77 (+0) | 80 (+3) | 34.7 % |
| brillo (capa + opacidad) | 77.5 (+0.5) | 87 (+10; renderer +4.5, GPU +5) | 35.2 % |
| todos (`?fx=2`) | 81 (+3.5) | 86 (+9) | 37.1 % |
| brillo «caro» (`text-shadow` animado) | 82 (+5) | 90 (+13; renderer +9.5) | 37.1 % |

(La base de la instancia de prueba sale más alta que el kiosco solo porque las dos páginas comparten la GPU y el
servidor falso tiene letra todo el tiempo; lo que vale es la diferencia contra su base.) El CPU total incluye el
kiosco con música real. En «normal» las palabras sostenidas están activas ~25 % del tiempo; en estrés ~80 %.

- **Cuadros**: en la PC principal la misma instancia sin ventana da 60 cuadros/s sin perder ninguno. En la sala, con
  el kiosco dibujando a la vez, la de prueba da ~38–40 rAF/s y ~35–40 % de cuadros perdidos **en todos los
  escenarios por igual** (base incluida): el límite ahí es compartir la GPU entre dos páginas, no los efectos.
  **Pendiente**: medir los cuadros del kiosco mismo con `?fx=2` (necesita relanzarlo con CDP sin música, o verlo
  en la TV).
- El brillo «caro» (sombra animada sin capa) cuesta el doble de renderer que el de capa (+9.5 contra +4.5 puntos en
  estrés): se queda el de capa. El de capa sube la GPU ~5 puntos en estrés (composición de las capas extra).
- Con todo activado en el peor caso la sala pasa de ~34 % a ~37 % del CPU total (4 núcleos): caben los tres. Lo
  que de verdad carga la sala es la portada animada por software (~1 núcleo), no los efectos.

---

## Herramientas y trampas

- `pgrep -f` / `pkill -f` con un patrón que también aparece en la línea de comandos propia (por SSH o en el mismo
  shell) se encuentra a sí mismo y se mata (código 255 / 144). Usar el truco `"[a]hora-…"`.
- Captura de la pantalla de la sala: `ffmpeg -f x11grab` por SSH; si se mezcla texto en la salida, recortar todo lo que
  hay antes del inicio del JPEG (`FF D8`).
- En la PC 1, `install` es un alias de `paru -S`: para copiar binarios usar `cp` + `chmod`.
- Vista previa sin iPhone: un proxy que reenvía todo al servidor y cambia `/status` (`paused=false`, posición que
  avanza) + Chromium sin ventana controlado por CDP para las capturas.

- **Muelle de la letra corregido** — 2026-12-07: en la TV el rebote se veía exagerado y «no seguía el desplazamiento».
  Tres causas: (1) cada línea arrancaba desplazada `+d` en vez de `−d`: saltaba al lado contrario y se movía contra
  la lista (medido en Chromium: la línea pasaba de 348 px a 116 px en el primer cuadro y luego bajaba a 231);
  (2) amortiguación 0.62 → se pasaba ~8 % y oscilaba; ahora 0.8 / 1.1 Hz: se pasa ~1.5 % (1 px en una línea);
  (3) solo se animaban las líneas i−3…i+9: las demás visibles saltaban de golpe; ahora todas las que se ven antes o
  después. Saltos grandes (adelantar/retroceder, > 60 % del alto) van sin resorte, con el deslizamiento normal.
  Escalonado 30 ms por línea (tope 6). Medido tras el arreglo: arranca en 348, llega a 231, mínimo 230.
- **Última palabra cortada al crecer/brillar** — 2026-12-07: en la TV, la última palabra de la línea, al crecer y
  brillar, se salía de `.lyr` (`overflow: hidden`, mismo ancho que el texto) y se cortaba a la derecha. El recorte
  se abre 5u a la derecha (y 3u a la izquierda, como ya se hacía para el halo) con `crece` o `brillo`; el texto no
  se mueve porque la lista se mete lo mismo hacia dentro.

- **Letras estilo Apple en proyectos abiertos** — 2026-12-07: informe en `docs/letras-estilo-apple.md` (AMLL,
  beautiful-lyrics, spicy-lyrics, better-lyrics/braccato, Cider, amlv). Lo que más nos falta: desplazamiento
  **anticipado** (spicy/braccato empiezan 0.5–0.75 s antes de la línea; nosotros 0.12 s), resorte más firme
  (AMLL: ~2.1–2.4 Hz, ζ ≈ 1.1 en reproducción; el nuestro 1.1 Hz tarda ~1.1 s), borde de relleno continuo de ancho
  fijo en em a lo largo de la línea, escala 0.95–0.97 de las líneas inactivas, voces de fondo que solo aparecen con
  su línea. Para la sala: braccato (MIT) rellena moviendo solo capas (`translate`, sin repintar) y spicy/beautiful
  desenfocan con `text-shadow` en vez de `filter` — ambos a medir antes de activar. AMLL/spicy/Cider son AGPL y
  better-lyrics GPL: solo técnica, no código.
- **Mejoras de letra tomadas del estudio de GitHub** (docs/letras-estilo-apple.md) — 2026-12-07, en `?fx=2`:
  (1) desplazamiento anticipado: la línea pasa a ser la actual hasta 0.5 s antes (el hueco con la anterior, mín.
  0.12 s) para que llegue cuando se canta; (2) resorte firme ζ 0.85 / 2 Hz (~0.6 s) en reproducción normal y suave
  (0.79 / 1.5 Hz) al entrar o salir de puntos; escalonado 50 ms −5 % por línea; (3) borde del relleno de ancho fijo
  0.6em y arranque 10 % antes de cada palabra (antes: 25 % de la palabra); (4) `?fx=escala`: líneas inactivas al
  96 % desde su borde. El muelle anima ahora la propiedad `translate` (va antes que `scale`, así no se encoge el
  salto). Comprobado en Chromium: la línea arranca donde estaba (348 px), llega a 178 px, se pasa 1 px.

- **Confirmado en la TV** — 2026-12-07: el usuario ve la letra con `?fx=2` (anticipado, resorte firme, borde fijo,
  escala) «muy al estilo verdadero de iOS / macOS». Queda como configuración del kiosco.
- **Puntos de interludio estilo Apple** — 2026-12-07 (técnica de AMLL `interlude-dots.ts`, sin copiar código): entran
  escalonados 80 ms (0.75 s, desde escala 0), se encienden uno tras otro 0.25 → 0.95 hasta 0.75 s antes del final,
  respiran con periodo de 4 s (antes 2.4 s), y en los últimos 0.75 s se inflan a 1.15 y se van (escala 0) justo
  cuando llega la línea siguiente (el adelanto de esa línea es el hueco de 0.3 s). Fuera de su momento no se ven
  (antes quedaban tenues en las líneas pasadas). En dueto van del lado de la voz que sigue. Umbral sin cambios
  (4.5 s; AMLL usa 7 s). Comprobado en Chromium con la intro de la canción falsa, sin errores.
- **El Yamaha volvió a 169.254 con IP fija puesta** — 2026-12-07 21:27–21:29: el iPhone cerró y reabrió la sesión
  dos veces (TEARDOWN 21:27:28 y 21:28:21), a las 21:28:57 la conexión se cortó sin TEARDOWN y a las 21:29:23 el AV
  ya no aceptaba conexión; mDNS lo anunciaba en **169.254.x.x** (misma MAC, puerto 1026). Ni ping ni YNC en la
  IP fija. No coincide con ninguna orden nuestra (solo se recargó el kiosco de la sala, que no habla con el AV). Con
  IP fija un equipo no debería caer a link-local: o la IP fija no quedó guardada (DHCP sigue en On) o el AV se
  reinició y su red arrancó antes que el router respondiera. Pendiente revisar en el AV: Setup → Network → DHCP.
- **Red de respaldo link-local en la PC 1** — 2026-12-07 21:40: el menú del RX-V477 no deja editar la IP fija (al
  ponerla fija se va a otro segmento), así que el AV sigue con DHCP y, si el router no contesta a tiempo, cae a
  169.254. Arreglo en la PC 1: `nmcli con mod "Wired connection 2" ipv4.link-local enabled` + `nmcli dev reapply
  enp2s0` (sudo; sin cortar la conexión). La PC tiene ahora también una dirección 169.254.x/16 con su ruta, así que
  el puente y `ahora_despertar` (que ya siguen la IP del AV por mDNS) llegan al AV aunque caiga a link-local. El
  iPhone no se entera: habla con el puente. Tras esto el AV volvió solo a <IP_DEL_AV> (YNC `Network/Info`: puerta
  y DNS <IP_DEL_ROUTER>). Pendiente: reserva DHCP para la MAC del AV en el router (lo más limpio).


## Letra equivocada de LRCLIB en canciones homónimas (2026-12-09)
- Síntoma: Canserbero «Epílogo» (Can + Zoo Índigos, 3:17) mostraba la letra del «Epílogo» de *Vida* (7 min, «Competiré hasta que me muera…»).
- Causa: en LRCLIB la entrada de 197 s está mal etiquetada (sus marcas llegan a 6:31). Ninguna entrada de LRCLIB trae la letra real; Apple sí («Ando con pie derecho en un país de izquierda…»).
- La letra de Apple no llegó porque Apple Music web estaba cerrado: la extensión necesita la página abierta. Al abrir la PWA (special:music) la letra de Apple llegó en segundos y reemplazó a LRCLIB (v2), confirmado en la TV.
- Arreglo: `lrc_cabe()` descarta letras sincronizadas cuya última marca pasa de la duración + 5 s, y las de solo texto con el mismo inicio. Mejor no mostrar letra que mostrar la de otra canción.

## Legibilidad de la letra en la TV (2026-12-09)
- Síntoma (captura de la TV, «Ojitos Lindos»): un orbe amarillo-ocre casi blanco detrás de la columna de letra; la
  línea actual (blanca) pierde contraste y las inactivas (opacidad .3) casi no se ven desde el sofá. Con `?fx=2` no
  hay desenfoque (solo con `?fx=1`): el problema es solo el fondo claro + la opacidad baja.
- Causa: la paleta «aviva» los colores de la portada hasta HSL l = .56 con saturación ×1.3: un amarillo queda con
  luminancia relativa ~0.57 (el blanco es 1.0: contraste ~1.7:1), y el pulso del ritmo lo aclara hasta ×1.3. El
  velo `.shade` solo oscurecía 4–14 % en el centro.
- Cómo lo resuelven otros: AMLL (lo más parecido a Apple) atenúa siempre su fondo: Pixi `brightness(0.6)`; el mesh
  baja contraste a 0.4 y brillo ×0.75 (`bg-render/mesh-renderer/index.ts` L1247-L1266, commit 4d8e027). Apple Music
  también muestra el fondo oscurecido. Nadie usa sombra en el texto para esto.
- Opciones evaluadas (criterio: nada que se repinte en cada cuadro):
  1. **Tope de luminancia de los orbes** (elegida): en `paletteFrom`, cada color se oscurece con la misma tinta
     hasta luminancia relativa 0.13 (los azules/morados ya están debajo y no cambian; un amarillo .57 → .13). Se
     calcula una vez por portada: costo cero por cuadro.
  2. **Velo estático en la mitad de la letra** (elegida): un `linear-gradient` horizontal (0 → 20 % de negro desde
     el 42–55 % del ancho) sumado al `.shade` que ya existía: es la misma capa, rasterizada una vez, así que no
     agrega composición.
  3. **Inactivas .3 → .42** (elegida): solo cambia la opacidad ya compuesta.
  - Descartada: `text-shadow` en las líneas. La línea actual se repinta ~30/s (relleno `--p` con `background-clip:
    text`): la sombra se recalcularía en cada repintado (el «brillo caro» medido el 2026-12-07 costó +9.5 puntos de
    renderer). En las inactivas sería barata, pero no hace falta con el fondo atenuado.
  - Descartada: `backdrop-filter`/`filter` de desenfoque u oscurecimiento detrás de la columna: se recalcula cada
    vez que el fondo cambia (20 fps) y es lo más caro para la GPU de la sala.
  - Descartada: más peso/tamaño de fuente: ya es 700 a 4.4u (~48 px a 1080p); con el fondo atenuado se lee bien y
    cambiar el tamaño mueve toda la maqueta de Apple.
  - «Quitar el desenfoque de las inactivas»: con `?fx=2` (el kiosco) ya no hay desenfoque; solo existe con `?fx=1`.
- **Medición A/B en la sala** (kiosco real `?fx=2`, música real, 1080p60): se alternó la página vieja (A) y la nueva (B)
  copiando el archivo, recargando el kiosco (matar su Brave principal por PID), 25 s de asentamiento y 30 s de
  `/proc/stat` + CPU por proceso del perfil del kiosco. Pares válidos (la misma canción en A y B, sin cambio de
  portada en medio):
  | Canción (portada) | A total (renderer + GPU) | B total (renderer + GPU) |
  |---|---|---|
  | estática | 10.6 % (17.5 + 14.8) | 9.5 % (15.7 + 12.7) |
  | animada | 19.4 % (51.1 + 16.2) | 19.6 % (51.6 + 16.1) |
  | animada | 23.1 % (62.5 + 19.3) | 23.6 % (63.6 + 20.1) |
  Diferencia dentro del ruido (±1 punto): **sin costo medible**. Se descartaron 4 muestras que cruzaron un cambio de
  canción (estática ↔ animada cambia 10 → 30 %: la portada animada por software sigue siendo lo que más carga).
- Capturas de la TV: antes, el ocre casi blanco detrás de la letra; después, el fondo de la letra queda marrón/granate
  oscuro con la misma tinta, la línea actual con buen contraste y las inactivas legibles desde el sofá. El kiosco
  ya usa la página nueva (se lee del disco en cada carga; no hizo falta reiniciar el servidor).

- Legibilidad (commit 4aa369d) confirmada por el usuario en la TV el 2026-12-09.

## Aviso «Abre Apple Music» en la TV (2026-12-09)
- La letra de Apple depende de que la página de Apple Music esté abierta en Brave (la extensión pide ahí la letra).
  Si está cerrada, la TV cae a LRCLIB sin avisar: así pasó lo del «Epílogo».
- La página ya mandaba un `hello` cada 20 s, pero el service worker de la extensión lo descartaba. Extensión v1.5:
  el hello llega al host, que toca `~/.cache/maclock/applemusic/page.alive`. `/status` trae `apple_page`
  (false si el archivo tiene más de 120 s, solo cuando suena algo cuya letra no es de Apple) y la página muestra
  un aviso que sube desde abajo. Fondo sólido, sin `backdrop-filter`; solo anima al entrar o salir.
- Medido: con la PWA oculta en special:music, el hello sigue llegando cada 20 s.
- **Reiniciar Brave NO recarga el service worker de una extensión descomprimida**: el manifiesto decía 1.5 pero corría
  el background.js viejo (en caché). Hay que recargar la extensión (brave://extensions → recargar, o
  `chrome.runtime.reload()` desde su contexto) y luego la página.

## Portada animada a la medida de la sala (2026-12-09)
- Apple ofrece el loop en h264 a 360, 408, 456, 486, 768, 960 y 1080 px (y HEVC hasta 2160). Se bajaba siempre
  la de 1080 (hasta ~10 Mbps). La sala sale a 1080p y la portada mide 55u ≈ 594 px: la de 768 (~2.3 Mbps) basta.
- `fetch_video(..., side)` en applemusic-puente elige la variante más chica que llega a `side` y la guarda aparte
  (`am-<álbum>-<side>.mp4`), para no pisar la de 1080 que usa MacLock. ahora-suena: `AHORA_VIDEO_SIDE` (640 por
  defecto). La URL de `/motion` lleva `&s=` para que la TV no reutilice el video viejo.

## El Yamaha volvió a 169.254, con reserva DHCP (2026-12-09 17:14)
- A media canción se cerró la sesión; el AV respondía por YNC en 169.254.x.x sin puerta ni DNS (0.0.0.0).
  El usuario confirma que la reserva DHCP por MAC está puesta en el router.
- La PC 1 llegó al AV por su dirección link-local de respaldo y el puente lo encontró por mDNS (17:14:26), pero el
  iPhone cerró la sesión tras SETUP (17:15:00) sin RECORD. No se sabe si es el puente o el AV (sin modo detallado).
- Minutos después el AV volvió solo a su IP reservada (misma MAC; el puerto AirPlay 1026 contesta). O sea: la
  reserva funciona, pero a veces el AV no recibe a tiempo la respuesta del router (o la pide en mal momento),
  cae a link-local y vuelve en el siguiente reintento de DHCP.
- Si se repite: reiniciar el puente con `AHORA_BRIDGE_VERBOSE=1` (solo con `connected=false`) mientras el AV
  está en 169.254 y ver dónde se corta.
- **Causa del corte con el AV en 169.254: el cortafuegos de la PC** (17:33, modo detallado + `dumpcap`, que tiene
  `cap_net_raw`). El intercambio llega bien hasta RECORD (OPTIONS, `auth-setup`, ANNOUNCE, SETUP, GET_PARAMETER
  contestan al instante), pero RECORD tarda **32 s** y el AV responde `500 Internal Server Error`; el iPhone cierra.
  La captura muestra que el AV sí manda sus preguntas de tiempo (UDP desde su `timing_port` al puerto del relé,
  a la dirección link-local de la PC, ~1 por segundo), pero el relé nunca las recibe: el kernel registra
  `[UFW BLOCK] SRC=169.254.x.x DST=169.254.x.x PROTO=UDP SPT=<timing del AV>`, y los puertos bloqueados coinciden
  con los de las cuatro sesiones fallidas del día (17:14, 17:30, 17:31, 17:33). ufw solo acepta entrada por la
  interfaz LAN desde <SUBRED_LAN>; el tiempo lo inicia el AV (no es respuesta a nada que mandó la PC), así que
  con el AV en 169.254 se descarta en silencio. Sin sincronía de tiempo el AV no contesta RECORD.
  No era la IP del SDP (`c=`/`o=` llevan la del iPhone, pero el AV pregunta a la IP de la conexión RTSP), ni mDNS,
  ni la IP de origen elegida por la PC (sale de la link-local, bien).
- **Arreglo** (`abrir_udp` en ahora_av_bridge.py): en cuanto llega la respuesta al SETUP, cada relé (control y
  tiempo) manda un datagrama vacío al puerto correspondiente del AV. Con eso conntrack ya conoce el flujo y lo que
  manda el AV entra como `ESTABLISHED`, sin depender de las reglas de ufw. Probado con un cliente RTSP propio (et=0,
  sin audio) contra el AV en su IP normal: el AV ignora los datagramas vacíos (RECORD 200 en 0.5 s, `Audio-Latency:
  4096`, preguntas de tiempo normales). Test: `tests/test_robustez.py::AbrirUdp`. Alternativa con sudo (no hecha):
  `sudo ufw allow in on <INTERFAZ_LAN> from 169.254.0.0/16`.
- Modo detallado: además del RTSP, ahora registra los 3 primeros datagramas UDP de cada canal y sentido
  (`udp timing: 32 B de av … tipo 0x52`), para ver de un vistazo si llegan el tiempo y el control del AV.
- **Por qué pierde la IP: concesión DHCP de 60 s.** En la captura el router contesta al AV (OFFER/ACK en difusión)
  con `lease time = 60` y el AV renueva cada ~31 s; la PC 1 recibe 86400 s del mismo router. Con un minuto de
  margen, cualquier tropiezo (router ocupado, AV ocupado con AirPlay, paquete perdido) lo deja sin IP y cae a
  169.254; vuelve en el siguiente intento de DHCP (hoy: cayó 17:29, volvió 17:34:54). Las dos caídas de hoy fueron
  con música sonando. Mientras está en 169.254, el AV pregunta por ARP cada ~55 s quién tiene su IP reservada
  (nadie contesta: no hay conflicto de IP). Pendiente `[USUARIO]`: en el router, subir la concesión de la reserva
  del AV (o la global, si la reserva hereda otra cosa) a horas/días.
- La PC le hace ~1.7 conexiones TCP nuevas por segundo al puerto 80 del AV (volumen `Basic_Status` cada 1 s +
  `Play_Info`) mientras suena algo. No se pudo demostrar que influya en las renovaciones perdidas; queda anotado.
- **No hay forma de forzar el DHCP por red**: el `desc.xml` del RX-V477 (API YNC) solo expone en red
  `Network_Name`, `Network_Standby` y `DMC_Control`; nada de renovar/reiniciar la red. Standby→On no toca la red
  (con Network Standby On sigue activa). Quedan: esperar (vuelve solo) o desenchufarlo ~10 s.
- Medido en la sala (2026-12-09, misma canción con portada animada, 2 rondas alternadas, kiosco recargado en cada
  turno, 25 s de espera + 30 s de medición):

  | Video | CPU total | renderer | GPU proc. |
  |---|---|---|---|
  | 1080×1080 (~10 Mbps) | 23.0 % / 22.1 % | 60 % / 57 % | 21 % / 20 % |
  | 768×768 (~2.2 Mbps) | 16.0 % / 16.0 % | 37 % / 35 % | 18 % / 17 % |

  Unos 6.5 puntos menos (−30 %) y sin diferencia visible en la TV. El archivo de ese álbum pasó de 15 MB a 5 MB.
- 2026-12-09 ~18:20: tercera caída del día a 169.254.x.x, esta vez sin música sonando (se notó al mandar el AV a
  standby: la IP reservada no contestaba y mDNS lo anunciaba en link-local). Encaja con la concesión DHCP de 60 s.
  El YNC por la link-local funciona (standby aceptado, RC=0).

## Auditoría de código: rendimiento, HTTP y bugs (2026-12-11)
Revisión de solo lectura (no se cambió código). Medido en vivo: `ahora_suena.py` gasta ~1.5 % de CPU en reposo
(9 s de CPU en 10 min sin música), 40 MB RSS, caché 24 MB / 377 archivos.
- **Range mal validado** (`send_file`): `Range: bytes=99999999-`, `bytes=500-100` o `bytes=-99999999` → el hilo
  revienta y la conexión se corta sin respuesta (curl exit 52, probado contra /cover). Debe responder 416.
  Además lee el rango entero a RAM (con `bytes=0-` el video completo, cada vez que el `<video>` hace bucle).
- **HTTP/1.0 sin keep-alive** (BaseHTTPRequestHandler por defecto): la TV pide /status cada 700 ms y /ritmo cada
  400 ms → ~4 conexiones TCP nuevas por segundo, cada una un canal SSH nuevo en el túnel -R.
- **`setInterval(poll, 700)` sin candado**: si /status tarda >700 ms (túnel lento) se encadenan peticiones y la
  respuesta vieja puede pisar a la nueva (`st` retrocede).
- **`setMotion(null)` en cada sondeo**: sin portada animada hace `removeAttribute("src")` + `v.load()` cada 700 ms,
  y no borra `dataset.src` → si vuelve la misma canción/álbum, `dataset.src === url` y el video ya no se pone.
- **Bucle de 0.5 s siempre activo** (`poll_mpris` → `read_source`): sin música igual hace por vuelta HTTP al BT de la
  sala (túnel), un `busctl` (fork) y, si el puente no tiene sesión, YNC `Play_Info` al Yamaha: ~2 peticiones/s al
  Yamaha en reposo, más el volumen cada 10 s. Sin espera progresiva cuando no hay nada.
- **mDNS bloqueante en el bucle**: `av_url_actual()` → `ahora_despertar.av_host()` (ttl 600 s) corre
  `avahi-browse` (hasta 8 s) dentro de `av_get`/`AvVolume.poll` y con `_AV_LOCK`: cada 10 min el estado puede
  congelarse varios segundos.
- **Memoria que solo crece**: `S.extra` (con letras completas), `_transient`, `_pict_done`, `asked` de
  `lyrics_watch` nunca se podan. LRCLIB no se guarda en disco: cada reinicio/repetición vuelve a pedirla (hasta 3
  peticiones de 8 s de timeout, sin gzip; /search trae letras completas de todos los resultados).
- **E/S con `S.lock` tomado**: `save_pict` (copia de archivo) y `snapshot()` (2× `os.path.exists` + `getmtime`) por
  cada /status; bloquea al bucle de sondeo.
- **Puente sin timeouts RTSP**: si el iPhone desaparece sin FIN (Wi-Fi cae), `read_msg` espera para siempre,
  `connected` queda True y la TV muestra la canción en pausa indefinidamente. Sin SO_KEEPALIVE.
- **Relé UDP acepta de cualquiera**: todo lo que no viene del Yamaha se trata como del iPhone (audio y sincronía):
  un datagrama de otro equipo de la LAN mueve el reloj de la letra. Filtrar por `iphone_ip`.
- **`ahora-sala-play` con búfer sin tope**: tras un atasco (red/SSH/PipeWire) el búfer crece y nunca se recorta → la
  latencia extra queda permanente (letra desfasada hasta reiniciar) y la RAM sin límite.
- Menores: kiosco con `?fx=2` (todos los efectos) en una CPU vieja; `frame()` hace `querySelector` y escribe
  `textContent` 10×/s aunque no cambie; `ahora-suena.service` tiene `After=shairport-sync.service` (deshabilitado);
  `nohup.out` sin ignorar en git; archivos abiertos sin `with` (`open(f).read()`); `ahora-bt` refresca todo
  `GetManagedObjects` con cada PropertiesChanged de BlueZ.
- **Corregido 2026-12-11** (servicio reiniciado y probado en vivo):
  - Range → función `rango()`: inválidos dan **416** (`Content-Range: bytes */N`), sufijos y finales de más se
    recortan; `send_file` manda por trozos de 64 KB (ya no carga el video a RAM). Pruebas en `tests/test_http.py`.
  - **HTTP/1.1** (`protocol_version`, `timeout = 60`): 2 peticiones = 1 conexión (`num_connects`). Al ser
    persistente, `POST /ritmo` ahora lee el cuerpo entero (antes leía 16 bytes y el resto ensuciaba la siguiente).
  - Página: `poll()` con candado (un /status a la vez) y `setMotion(null)` suelta el video una sola vez y borra
    `dataset.src`. Comprobado en Chromium headless contra el servidor real (sin errores de JS).
  - **Bug aparte en applemusic-puente** (`fetch_cover`, desde el commit 83c1b87 del 2026-12-09): usaba `tag`, que
    solo existe en `fetch_video` → `NameError` atrapado como «portada: name 'tag' is not defined» (44 veces en el
    journal). Todos los álbumes nuevos desde el 9 salían con la portada chica del iPhone. Cambiado a `album_id`;
    al reiniciar, «Callaita» volvió a `cover_src: apple-…`.
- **Dónde guardar (PC1 vs sala), medido**: PC1 93 GB libres (79 % usado); sala 413 GB libres (SSD 860 EVO, 5 %).
  Caché de ahora-suena 24 MB (json + pict); `~/.cache/maclock/canvas` 598 MB, de ellos videos de 768 px 47 MB y
  portadas 66 MB (el resto son los videos de 1080 de MacLock); letras TTML 3.3 MB. Crece ~20 álbumes cada 5 días.
  El perfil del kiosco en la sala ya ocupa 273 MB (caché HTTP de Brave).
- **Decisión de almacenamiento (2026-12-11, con el usuario)**: PC1 es el origen (ahí se genera todo: extensión de
  Brave, token y ritmo de Apple, caché compartida con MacLock; la sala se apaga sola), con tope; la sala guarda lo
  que muestra en la caché HTTP de Brave. Las letras se quedan en PC1: ocupan poco (TTML de Apple ~17 KB, LRCLIB
  ~5–14 KB; 10 000 canciones ≈ 170 MB) y el servidor las necesita (duración, lados del dueto, Apple vs LRCLIB).
  - LRCLIB en disco: `<key>.lrc.json`; encontrada = para siempre, «no hay» = 7 días, error de red = no se guarda.
    Medido: 339 ms la primera vez, 0 ms la segunda.
  - Tope `AHORA_CACHE_MAX_MB` (300) cada hora, borra lo que lleva más tiempo sin usarse (mtime, se renueva al servir,
    1 vez/día). Solo toca lo propio: `*.pict`, `*.lrc.json` y `am-<álbum>-<lado>.mp4`; nunca lo de la canción actual
    ni los `am-<álbum>.mp4` de 1080 de MacLock, las portadas de Apple o los `.am.json`. Hoy: 22 MB + 47 MB → no borra.
  - /cover con `s=` y /motion con `a=` → `Cache-Control: public, max-age=31536000, immutable` (la URL ya cambia si
    cambia el archivo). Kiosco con `--disk-cache-size=2147483648` (en el repo; falta instalarlo en la sala, que
    estaba apagada: ahora-doctor marcará el md5 distinto hasta entonces).
- **Punto 2 de la auditoría, corregido 2026-12-11** (puente y servidor reiniciados con `connected=false`; 127 pruebas,
  `tests/test_punto2.py`):
  - Bucle de 0.5 s: `Espaciado` — sin música, el Bluetooth de la sala se pregunta cada 2 s y el YNC `Play_Info` cada
    3 s (en cuanto contestan algo, en cada vuelta). Medido en reposo: **12 conexiones al Yamaha en 30 s** (antes,
    por código, ~60) y CPU de ahora_suena **~0.5 %** (antes ~1.7 %: 58.6 s en 56 min).
  - mDNS: `av_url_actual()` arma la URL con la IP ya conocida y renueva en un hilo aparte (cada 10 min o tras 3
    fallos); nunca espera a `avahi-browse`.
  - Memoria: `S.extra` se queda con las 50 pistas más recientes (siempre la actual); `_transient` vencidas fuera;
    `_pict_done` y `asked` acotados. `save_pict` ya no copia con `S.lock` tomado.
  - Puente: keepalive de TCP (30 + 10×3 s) en las dos conexiones RTSP → un iPhone que desaparece se nota en ~60 s.
  - Relé UDP: lo que no viene del iPhone de la sesión ni del Yamaha se tira (con log ×1/×100/×10000).
  - `ahora-sala-play`: tope `AHORA_MAX_BUF` (1.5 s) → tira lo más viejo hasta PREFILL y lo anota en el log; el código
    pasó a `main()` (se puede probar). **Falta instalarlo en la sala** (apagada), junto con el kiosco.
- **Instalado en la sala (2026-12-11 17:42)**: cadena encendida con `ahora_despertar.py --forzar` (AV 1 s, sala 17 s,
  TV ya encendida → HDMI_2). Las copias de la sala eran idénticas a la versión anterior del repo (md5); respaldos
  `~/.local/bin/*.bak-auditoria`. Kiosco reiniciado: 1 bucle, Brave con `--disk-cache-size`. ahora-doctor: «Todo en
  orden». Nota: `git switch` + merge reescriben los archivos y cambian su mtime → el doctor avisa «código más nuevo
  que el arranque» (S22) aunque el contenido sea el mismo; se limpia con `esperar-y-reiniciar`.
