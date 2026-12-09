# Instalar «Ahora suena» en otra casa: qué puede fallar y si Docker ayuda

Análisis hecho el 2026-12-07 leyendo el código (commit `367ce95`, ya con las piezas de Apple Music en
`applemusic-puente`), el README, `docs/arquitectura.md` y `HALLAZGOS.md`. No se instaló ni se ejecutó nada: lo que
dice «no verificado» es una suposición razonable y hay que probarlo en la casa nueva.
Marcadores: `<IP_DEL_AV>`, `<IP_DE_LA_TV>`, `<MAC_DE_LA_SALA>`, `<USUARIO>`, `<INTERFAZ_LAN>`, etc.

---

## 0. Resumen

**Los 5 problemas más graves**

1. **El receptor del amigo no es AirPlay 1 con MFi** (casi todo lo vendido desde ~2018 es AirPlay 2). El puente
   (`ahora_av_bridge.py`) solo funciona con AirPlay 1 en claro. Con AirPlay 2 se pierde la ruta con SharePlay más
   posición exacta más orbes al ritmo; queda Bluetooth a la PC de la sala.
2. **Red y firewall**: mDNS entre Wi-Fi y cable (aislamiento de clientes, redes de invitados, mesh), y un firewall que
   bloquee los puertos UDP **aleatorios** del puente (`ahora_av_bridge.py:368`). Aquí funciona porque el firewall de
   la PC deja pasar todo lo que llega de la LAN por la interfaz de cable.
3. **Rutas y nombres fijos del código y las unidades**: `%h/Projects/ahora-suena` en todas las unidades, interfaz
   `enp2s0` (`ahora_av_bridge.py:48`), modelo `RX-V477` (`ahora_despertar.py:136`, `ahora_av_bridge.py:51-52`),
   API YNC solo de Yamaha, puerto 3000 de TV LG (`ahora_despertar.py:233`), `AHORA_SSH_CONFIG` absoluto y obligatorio.
4. **Letra de Apple palabra por palabra**: hace falta suscripción, un Brave **nativo** (no Flatpak/Snap) abierto
   siempre con music.apple.com, la extensión cargada a mano en modo desarrollador y el host de mensajería nativa
   registrado. Es la pieza más frágil y la que más depende de Apple.
5. **PC de la sala**: Wake-on-LAN en BIOS y tarjeta, solo con cable y desde apagada (S5), inicio de sesión
   automático, sesión **X11** (el kiosco usa `xset`/`xrandr`/libX11), `openssh-server`, Brave Flatpak, y que el
   apagado automático use `org.gnome.SessionManager` (MATE/GNOME; XFCE/KDE no).

**Docker: ayuda poco.** Sirve para las tres piezas de Python (puente, servidor, despertar), que además son lo más
fácil de instalar porque solo usan la biblioteca estándar. Necesitan `network_mode: host`, el socket D-Bus del sistema
(avahi), el D-Bus de la sesión del usuario (MPRIS de shairport) y montar `~/.ssh` y `~/.cache/maclock` con el mismo
UID. shairport-sync/nqptp, Brave con la extensión, y toda la PC de la sala tienen que seguir fuera del contenedor.
De los siete grupos de problemas de abajo, Docker solo ataca una parte del primero (dependencias) y agrega otros.

**Recomendación**: una guía por niveles más un script de instalación con un comando de diagnóstico (`doctor`).
Empezar por el **nivel 1**, que no necesita cambiar código: todo en la PC de la sala por Bluetooth (SharePlay,
posición exacta, portada, letra de LRCLIB). Así se evitan mDNS, firewall, SSH, receptor AirPlay y Wake-on-LAN. Después
se agregan el puente, el encendido automático y la letra de Apple si el equipo del amigo lo permite.

---

## 1. Primero: qué tiene el amigo (compatibilidad)

| Equipo del amigo | Qué funciona | Qué no |
|---|---|---|
| PC Linux con Bluetooth conectada por HDMI a la TV (o al AV) | Ruta Bluetooth: SharePlay, posición exacta (AVRCP), portada, letra | — |
| Receptor **AirPlay 1 certificado (MFi)** en la LAN | Puente: SharePlay + posición exacta + orbes al ritmo + encendido al elegir la bocina | — |
| Receptor **AirPlay 2** (Yamaha MusicCast, Denon/Marantz HEOS, Sonos, barras de sonido recientes…) | Puede seguir usándolo directo, pero sin pantalla sincronizada | El puente: en AirPlay 2 el RTSP va cifrado tras el emparejamiento y el audio va por otro esquema; no se puede reenviar leyendo `progress`/DMAP |
| Receptor Yamaha **anterior a MusicCast** (API YNC en `/YamahaRemoteControl/ctrl`) | Volumen en pantalla, encendido desde standby, respaldo (d) | — |
| Otro receptor AirPlay 1 MFi (otra marca) | El puente, si se ajusta `AHORA_AV_MODEL` | Volumen, encendido por API y respaldo (d): dejar `AHORA_AV_URL` vacío |
| Solo TV, sin receptor | Ruta Bluetooth, y shairport (b) sin SharePlay | Puente |
| TV LG webOS con «Encender por red» | Encendido por WoL y detección por TCP 3000 | — |
| TV de otra marca | WoL si la TV lo soporta (a menudo solo por cable o con «inicio rápido»); hay que cambiar `AHORA_TV_PORT` | No verificado |
| Suscripción a Apple Music | Letra palabra por palabra de Apple (con Brave y la extensión) | — |
| Sin suscripción | Portada en alta y animada (el catálogo usa el token público del reproductor web) + letra de LRCLIB por líneas | Letra de Apple |
| iPhone | Todo lo anterior | Android: no hay AirPlay; por Bluetooth llega la metadata AVRCP (no verificado) pero no hay SharePlay de Apple Music |

**Cómo saber si el receptor es AirPlay 1 o 2** (en la PC, con el receptor encendido):

```sh
avahi-browse -rtp _raop._tcp | grep '^='     # anuncio AirPlay de audio; ver el campo am=<modelo> y ft=/features
avahi-browse -rtp _airplay._tcp | grep '^='  # si el receptor aparece aquí con features de 64 bits ("0x…,0x…"): AirPlay 2
```

En la casa original, el `ft` del receptor es un solo número de 32 bits y lleva el bit 26 (autenticación MFi, ver
HALLAZGOS). Esto es una pista, no una prueba. La prueba real es instalar el puente y ver si el iPhone conecta y
ofrece SharePlay.

---

## 2. Problemas probables, por grupo

Gravedad: **Bloqueante** (no funciona nada de esa ruta), **Alta** (falla seguido o sin avisar), **Media** (se pierde
una función o hay que ajustar a mano), **Baja** (molestia).

### A. Dependencias y versiones (PC principal)

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| A1 | **shairport-sync de la distro sin AirPlay 2 o sin MPRIS.** Aquí corre 5.6.3 de AUR (`-git`) con `AirPlay2`, `mpris`, `dbus`, `stdout`, `soxr`. En Debian/Ubuntu/Mint la versión del repositorio es más vieja (4.x o 3.x según la versión) y puede venir compilada sin AirPlay 2 | Alta (solo ruta b) | `shairport-sync -V` debe incluir `AirPlay2`, `stdout`, `mpris` y `soxr` | Compilar desde el código fuente (y nqptp) o usar el paquete de AUR. La ruta (b) es **opcional**: no da SharePlay |
| A2 | **MPRIS de shairport 4.x no probado**: `ahora_suena.py:206` lee `Position` y `Metadata` con `busctl --user`. Si esa versión no publica `Position`, la letra no avanza | Media | Con algo sonando: `busctl --user get-property org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player Position` | Usar 5.x. `shairport-sync.conf` ya pone `mpris_service_bus = "session"` |
| A3 | **nqptp** (obligatorio para AirPlay 2): necesita UDP 319/320 (puertos privilegiados) y solo puede haber **uno** por máquina | Alta (ruta b) | `systemctl status nqptp`; `ss -ulpn \| grep -E ':(319\|320)\b'` | Servicio de sistema (aquí `DynamicUser` + `CAP_NET_BIND_SERVICE`). No correr otro nqptp, por ejemplo uno dentro de Docker |
| A4 | Un **shairport-sync de sistema** ya activo (Debian lo habilita al instalarlo) choca en TCP 7000 y en el nombre MPRIS | Alta (ruta b) | `systemctl status shairport-sync` (sistema) y `systemctl --user status shairport-sync` | `sudo systemctl disable --now shairport-sync`; la unidad de usuario ya trae `Conflicts=` |
| A5 | **avahi-utils** no instalado: el puente usa `avahi-publish-service` (`ahora_av_bridge.py:464`) y `avahi-browse` (`ahora_despertar.py:118`). En Debian vienen en un paquete aparte del demonio | Bloqueante (puente) | `command -v avahi-publish-service avahi-browse`; `systemctl is-active avahi-daemon` | Debian/Mint: `apt install avahi-daemon avahi-utils`. Arch: `pacman -S avahi` y `systemctl enable --now avahi-daemon` |
| A6 | **ffmpeg** falta: sin portada animada (`applemusic-puente/applemusic-motion.py:514`) | Baja | Bitácora de `ahora-suena`; `command -v ffmpeg` | Instalar ffmpeg |
| A7 | **Python**: todo es biblioteca estándar y la sintaxis pasa con 3.8+ (comprobado con `ast`); aquí se usa 3.14 y Mint 22 trae 3.12. En la sala, `ahora-bt` necesita `python3-dbus` y `python3-gi` | Baja | `python3 -m unittest discover -s tests -v` en la PC | `apt install python3-dbus python3-gi` en la sala |
| A8 | Rutas absolutas de binarios en las unidades: `/usr/bin/shairport-sync` (`ahora-airplay-sala.service:13`) y `~/.local/opt/shairport-classic` (`ahora-airplay1-sala.service:13`, solo si se compiló el modo clásico) | Media | `systemctl --user status ahora-airplay-sala` → «No such file» | Si se compila en `/usr/local/bin`, cambiar la ruta. La variante AirPlay 1 clásica no hace falta (no da SharePlay) |

### B. Red, mDNS, multicast, firewall, puertos

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| B1 | **mDNS no cruza entre Wi-Fi y cable**: aislamiento de clientes, red de invitados, mesh o repetidores que filtran multicast, IGMP snooping mal configurado. El iPhone no ve «Sala (Yamaha)» | Bloqueante (AirPlay) | En la PC: `avahi-browse -rt _raop._tcp` ve el receptor. En el iPhone, la bocina no sale en AirPlay (o una app de exploración DNS-SD no la ve) | iPhone y PC en la misma red y subred, sin red de invitados ni aislamiento de AP; en el router, desactivar «AP isolation» y probar con IGMP snooping apagado |
| B2 | **Firewall con entrada cerrada**: el puente abre los tres canales UDP en **puertos aleatorios** (`ahora_av_bridge.py:368`, `local_addr=("0.0.0.0", 0)`) y los anuncia en `SETUP`. También necesita TCP 5200 y UDP 5353. Aquí funciona porque el firewall deja pasar todo lo de la LAN en la interfaz de cable. Con firewalld (Fedora) o ufw activo sin esa regla, el iPhone conecta pero no hay audio o se corta | Bloqueante (puente) | El iPhone elige la bocina, el log del puente muestra `SETUP` y luego nada, o «conexión cerrada» | Permitir todo lo que entra de la subred de la LAN por esa interfaz (ufw: `allow in on <INTERFAZ_LAN> from <SUBRED_LAN>`). Mejor: fijar un rango UDP en el código (ver cambio 3) |
| B3 | **El receptor pierde su IP** (pasó dos veces aquí: dirección link-local 169.254.x). El puente busca la IP por mDNS, pero una IP 169.254 no se alcanza desde la PC | Alta | Log del puente «no acepta la conexión»; `avahi-browse` muestra 169.254.x | Reserva DHCP o IP fija en el propio receptor. Si se queda en 169.254, desenchufarlo ~10 s |
| B4 | **Puertos fijos** que pueden estar ocupados: 5200 (puente), 8780 (servidor), 8791 (estado del puente), 8790 (Bluetooth de la sala), 7000/5000 (shairport). 8790 está fijo en `sala/ahora-bt:24` y 8780 en `sala/ahora-sala-kiosk:4`; los demás se cambian por variables | Media | `ss -ltnp \| grep -E ':(5200\|8780\|8790\|8791)\b'` | Cambiar `AHORA_BRIDGE_PORT`, `AHORA_PORT`, `AHORA_BRIDGE_HTTP`; para la sala, editar los scripts (ver cambio 7) |
| B5 | **IPv6**: el puente escucha solo en IPv4 (`asyncio.start_server(handle, "0.0.0.0", …)`, `ahora_av_bridge.py:460`), pero avahi lo anuncia también con su IPv6 | Baja (no observado) | El iPhone tarda en conectar o falla en redes con IPv6 | Escuchar en `::` con doble pila, o publicar solo IPv4 |
| B6 | **Varias interfaces** (Docker, libvirt, Tailscale, Wi-Fi más cable): el broadcast de WoL tiene que salir por la LAN. Por defecto va a `255.255.255.255` (`ahora_despertar.py:86`); por eso aquí se configura el broadcast de la subred | Media | Log de despertar «paquete mágico enviado» pero la TV o la sala no despiertan | `AHORA_WOL_BROADCAST=<BROADCAST_DE_LA_LAN>` |
| B7 | **El receptor cambia de puerto AirPlay** al reiniciarse (1024 → 1026). Ya está resuelto (se toma del mDNS), pero con otro modelo el filtro usa `am=` (ver C3) | Media | Log del puente | Configurar `AHORA_AV_MODEL` correctamente |
| B8 | **Audio de la ruta (b) por SSH sobre Wi-Fi** hasta la sala: cortes, y la letra se desfasa con la latencia | Media | Cortes; `~/.cache/ahora-sala-play.log` en la sala (cuenta vaciados) | Cable en la sala; subir `AHORA_PREFILL`; ajustar `AHORA_OFFSET` |

### C. Hardware (receptor, TV, AirPlay, MFi)

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| C1 | **Receptor AirPlay 2** (ver la sección 1). El puente reenvía RTSP leyéndolo en claro y reescribe puertos en `SETUP`. Con AirPlay 2 eso no es posible | Bloqueante (puente) | `avahi-browse` (sección 1); el iPhone no conecta o conecta sin metadata en el log del puente | No hay arreglo en el código. Usar la ruta Bluetooth (SharePlay) o shairport (sin SharePlay) |
| C2 | **Sin MFi no hay SharePlay** por AirPlay de terceros: shairport (AirPlay 1 o 2) no lo ofrece. Es un mecanismo de autenticación de Apple y no se intenta saltar (HALLAZGOS) | Alta (expectativa) | El botón SharePlay no aparece | Bluetooth a la sala, o puente con un receptor MFi |
| C3 | **Modelo fijo RX-V477**: `AHORA_AV_MODEL` vale `RX-V477` por defecto (`ahora_despertar.py:136`) y el TXT de respaldo del anuncio es el del Yamaha (`ahora_av_bridge.py:51-52`). Con otro receptor y sin ajustar el modelo, el puente no encuentra el AV por mDNS y, si avahi falla al arrancar, se anuncia con las funciones del Yamaha | Alta | Log «AV en … (ahora.env: no apareció por mDNS)» | `AHORA_AV_MODEL=<valor am= del receptor>`; ver cambio 4 |
| C4 | **API YNC solo de Yamaha antiguos**: encender desde standby (`ahora_despertar.py:211,223`), volumen (`ahora_suena.py:187`), respaldo (d) (`ahora_suena.py:274`). Otras marcas y Yamaha MusicCast usan otras API | Media | `curl` a `/YamahaRemoteControl/ctrl` no responde | `AHORA_AV_URL` vacío; queda sin volumen en pantalla ni encendido por API (el puente igual reintenta `AHORA_AV_ESPERA` s; algunos receptores se encienden solos al recibir AirPlay: no verificado) |
| C5 | **«Network Standby»** apagado en el receptor: en standby no contesta ni AirPlay ni API | Alta | Con el AV en standby, el iPhone no lo ve | Activarlo en el menú del receptor (gasta algo más en reposo) |
| C6 | **TV de otra marca**: el «¿está encendida?» mira TCP 3000, que es la API de LG webOS (`ahora_despertar.py:233`). Con otra TV siempre parece apagada y se le manda WoL cada vez (no hace daño, pero el log engaña). Muchas TVs solo despiertan por WoL con cable o con «inicio rápido» activado | Media | `./ahora_despertar.py --solo-comprobar` con la TV encendida dice «apagada» | `AHORA_TV_PORT` = un puerto que la TV abra solo encendida (buscarlo con `nc -zv <IP_DE_LA_TV> <puerto>` encendida y apagada). Activar el encendido por red de la TV |
| C7 | **Entradas HDMI**: no se cambian solas (decisión de diseño). Con la ruta por la sala, el AV o la TV deben estar en la entrada de la PC; las PCs casi nunca tienen HDMI-CEC | Media | Pantalla negra o en otra entrada | Dejar la TV/AV en esa entrada, o usar «Standby Through» del AV |
| C8 | **4K60 en la sala**: con HDMI 1.4, 4K solo llega a 30 Hz (animaciones a saltos). El kiosco fuerza 1920x1080 a 60 Hz (`sala/ahora-sala-kiosk:17-24`) | Baja | Animaciones a saltos | `~/.config/ahora-sala.env` con `AHORA_MODE`/`AHORA_RATE` |

### D. Apple Music

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| D1 | **Suscripción** necesaria solo para la letra de Apple (palabra por palabra). Sin ella: LRCLIB (por líneas, a veces no hay) | Media | La página muestra la letra de LRCLIB o ninguna | Aceptarlo, o usar la cuenta del amigo |
| D2 | **Brave abierto siempre en la PC principal** con music.apple.com y la sesión iniciada; la extensión pide la letra con esa página (`want/<songId>` → `lyrics/<songId>.ttml` en `~/.cache/maclock/applemusic`, `ahora_suena.py:68`). Si Brave está cerrado, no llega letra de Apple (no cuenta como intento) | Alta | `~/.cache/maclock/applemusic/want/` se llena y no aparece `lyrics/*.ttml` | Brave al iniciar sesión con la pestaña fijada. Después de recargar la extensión, recargar también la pestaña (HALLAZGOS) |
| D3 | **Extensión sin publicar**: hay que cargarla «descomprimida» en modo desarrollador. Solo navegadores Chromium (Manifest V3, `world: MAIN`) | Media | No aparece en `brave://extensions` | `brave://extensions` → Modo desarrollador → «Cargar descomprimida» → `applemusic-puente/applemusic-ext/` (el ID es fijo por la `key`) |
| D4 | **Host de mensajería nativa**: `applemusic-puente/instalar.sh:10-15` registra el host para Brave, Brave Nightly, Chromium y Chrome nativos. **No** cubre Brave/Chromium en Flatpak o Snap (el Chromium de Ubuntu es Snap): el manifiesto va en otra carpeta y el sandbox no deja ejecutar el Python del sistema | Alta si el navegador es Flatpak/Snap | La extensión no cambia nada; `~/.cache/maclock/applemusic/now.json` no se actualiza | Usar Brave nativo (repositorio oficial de Brave). Flatpak: manifiesto en `~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser/NativeMessagingHosts/` y un envoltorio con `flatpak-spawn --host` (no probado) |
| D5 | **Tienda (país)**: `AHORA_STOREFRONT` por defecto es la de la cuenta (lo que reporta la extensión) o `us` (`ahora_suena.py:99`). Con otro país no se encuentran canciones o salen otras versiones | Media | Portada o letra de otra versión, o «no encontrada» | `AHORA_STOREFRONT=<código de país>` |
| D6 | **Token raspado del reproductor web** (`applemusic-puente/applemusic-motion.py:244`): si Apple cambia la página, se deja de encontrar la canción en el catálogo (sin portada en alta ni animada, sin id para la letra). No se puede controlar | Media | Bitácora de applemusic-motion; no hay `am-*.json` nuevos | Esperar a que se actualice el código. Mientras tanto quedan la portada del iPhone (solo ruta b) y LRCLIB |
| D7 | **Límites propios para no castigar al Apple ID**: cola en serie, tope de 40 letras por hora y pausa compartida de 1 a 60 min tras 401/403/429/5xx (`~/.cache/maclock/applemusic/cooldown`). Con mucho salto de canción, algunas quedan sin letra de Apple | Baja | Archivo `cooldown` presente; `lyrics.log` | Es intencional; no quitarlo |
| D8 | **Uso no oficial**: token web y letras con la sesión del usuario. Es una zona gris de los términos de Apple (ver memoria del proyecto/HALLAZGOS) | Media (riesgo de cuenta) | — | Uso personal, con la cuenta del amigo y los límites de D7. Avisarle |
| D9 | **Por el puente, la portada solo viene del catálogo de Apple**: `save_pict` (`ahora_suena.py:347`) solo guarda la portada que manda shairport (ruta b). Sin `applemusic-puente` (o con D6), la ruta del puente se queda sin portada | Media | `/status` con `has_cover: false` sonando por el puente | Instalar `applemusic-puente`, o capturar la imagen `image/jpeg` del `SET_PARAMETER` en el puente (cambio 6) |

### E. PC de la sala

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| E1 | **Wake-on-LAN**: hay que activarlo en la BIOS (nombres distintos: «Wake on LAN», «Power On By PCI-E», «PME Wake up from S5»; apagar «ErP/EuP») y en la tarjeta (`nmcli … 802-3-ethernet.wake-on-lan magic`). Solo por cable. Aquí no despierta desde suspensión `s2idle`, solo desde apagada (S5) | Alta (encendido automático) | `./ahora_despertar.py --forzar` con la sala apagada: «sigue sin contestar tras 90 s» | BIOS + `nmcli`; comprobar `ethtool <INTERFAZ_SALA> \| grep Wake-on` = `g`. Apagar en vez de suspender |
| E2 | **Sesión X11 obligatoria**: el kiosco usa `xset`, `xrandr` (`sala/ahora-sala-kiosk:12,19-23`) y `ahora-hide-pointer` llama a libX11. Ubuntu con GNOME arranca en Wayland por omisión | Bloqueante (pantalla) | El kiosco sale enseguida (`xset q` falla) o el puntero no se esconde | Sesión «en Xorg» (Mint MATE/Cinnamon ya es X11) |
| E3 | **Inicio de sesión automático** (LightDM en Mint; GDM/SDDM en otras): sin él, la página no aparece tras el WoL | Alta | La TV se queda en la pantalla de inicio de sesión | Configurar el autologin del gestor que use la sala |
| E4 | **openssh-server no viene en Mint** y el firewall de la sala debe dejar pasar TCP 22 desde la LAN. Además, la primera conexión con `BatchMode=yes` falla por la huella del host («Host key verification failed») | Bloqueante (túnel/audio b) | `ssh -F <SSH_CONFIG> -o BatchMode=yes <HOST_SALA> true` desde la PC | `apt install openssh-server`; copiar la llave de la PC; conectar una vez a mano para aceptar la huella |
| E5 | **Brave Flatpak de usuario**: hace falta flathub con `--user`. El kiosco busca el proceso por `/app/brave/brave` (`sala/ahora-sala-kiosk:36-39`), que es la ruta dentro del Flatpak | Media | El bucle del kiosco no arranca Brave | `flatpak remote-add --user flathub …` y `flatpak install --user flathub com.brave.Browser` |
| E6 | **GPU vieja o drivers**: la página usa WebGL. Los parámetros de VA-API del kiosco son para AMD/Intel con Mesa. **Los ajustes de GRUB, initramfs y `radeon`/`amdgpu` de la sala original son de ese hardware (Kaveri) y no se copian** | Media | CPU alto, ventilador, animaciones lentas; `brave://gpu` dentro del kiosco | Página ligera (por defecto); `?fx=1` solo si sobra CPU. Ajustar drivers según el hardware del amigo |
| E7 | **Apagado automático por `org.gnome.SessionManager`** (`ahora_suena.py:745`): funciona en MATE (la sala original). En XFCE, KDE u otros escritorios no, y por SSH `systemctl poweroff` pide polkit | Baja | Log «sala: no se pudo apagar» | `AHORA_SALA_APAGAR_MIN=0`, o una regla de polkit para el usuario, o adaptar el comando (cambio 7) |
| E8 | **Bluetooth**: adaptador bloqueado por rfkill (aquí lo estaba), PipeWire sin el módulo Bluetooth, el iPhone que no ofrece SharePlay hasta marcar el dispositivo como «Bocina». El nombre «Sala TV» y el puerto 8790 están fijos (`sala/ahora-bt:24-25`) | Alta (ruta Bluetooth) | `rfkill list`; `bluetoothctl show`; en el iPhone no aparece «Sala TV» con `ahora-bt pair 300` | `rfkill unblock bluetooth` (la unidad lo hace); Debian/Mint: `libspa-0.2-bluetooth`. En el iPhone: Bluetooth → (i) → Tipo de dispositivo → Bocina |
| E9 | **Audio a HDMI**: `ahora-sala-play` usa `pacat` (`sala/ahora-sala-play:22`, paquete `pulseaudio-utils`) hacia la salida por defecto, que puede ser la analógica. Cambiar la resolución con audio sonando trabó PipeWire (HALLAZGOS) | Media | No suena; `pactl info \| grep 'Default Sink'` (usar `LC_ALL=C` si el sistema está en español) | `pactl set-default-sink <HDMI>`; si se traba, reiniciar `pipewire pipewire-pulse wireplumber` |
| E10 | **Herramientas del kiosco**: `curl`, `flock`, `xrandr`/`xset` (`x11-xserver-utils`), `flatpak` | Media | El kiosco no arranca; `~/.xsession-errors` | `apt install curl x11-xserver-utils flatpak` |

### F. Configuración y suposiciones del código

| # | Problema | Gravedad | Cómo se detecta | Cómo se arregla |
|---|---|---|---|---|
| F1 | **Repositorio en `~/Projects/ahora-suena` obligatorio**: todas las unidades lo tienen fijo (`ahora-av-bridge.service:6-7`, `ahora-suena.service:6-7`, `ahora-sala-tunnel.service:6`, `ahora-airplay-sala.service:12-13`, `ahora-airplay1-sala.service:12-13`) | Alta | `systemctl --user status` → «Failed to load environment files» o «No such file» | Clonar exactamente ahí, o generar las unidades con la ruta real (cambio 2) |
| F2 | **`AHORA_SSH_CONFIG` absoluto y obligatorio**: `EnvironmentFile` no expande `~`, y en `ahora-sala-tunnel.service:7` va como `-F ${AHORA_SSH_CONFIG}`. Si está vacío, ssh recibe una ruta vacía y falla | Alta | Túnel reiniciándose cada 10 s | `AHORA_SSH_CONFIG=/home/<USUARIO>/.ssh/config` con un `Host` para la sala |
| F3 | **Interfaz `enp2s0` fija** (`ahora_av_bridge.py:48`) para calcular la MAC del anuncio. Si no existe, se usa la MAC fija `0A0B0C0D0E0F` (`:442`). Funciona, pero dos casas o dos puentes quedarían con la misma | Baja | `ip -br link` | `AHORA_BRIDGE_IFACE=<INTERFAZ_LAN>`; mejor detectarla (cambio 3) |
| F4 | **IP del AV fija en el volumen y en el respaldo YNC**: `ahora_suena.py:187` y `:274` usan `AHORA_AV_URL` tal cual. El puente y despertar ya siguen la IP por mDNS | Media | Desaparece el volumen tras un cambio de IP | Usar `ahora_despertar.av_url()` también ahí (cambio 5) |
| F5 | **`ahora.env` con valores de la casa**: IPs y MACs de la TV y la sala, broadcast, `AHORA_AV_HOST`, `AHORA_AV_URL`, tienda, nombres en AirPlay, desfases. Con `AHORA_DESPERTAR=1` y las MACs de la plantilla, el log engaña | Media | `./ahora_despertar.py --solo-comprobar` | Rellenar todo desde `ahora.env.example`; poner `AHORA_DESPERTAR=0` hasta configurar WoL |
| F6 | **Servicios de usuario**: sin `loginctl enable-linger <USUARIO>` no arrancan hasta que el usuario inicia sesión. `After=network-online.target` no tiene efecto en el gestor de usuario, así que a veces arrancan antes que la red o avahi | Media | Tras reiniciar la PC, «Sala (Yamaha)» no aparece hasta iniciar sesión | `loginctl enable-linger`; supervisar el anuncio (cambio 3) |
| F7 | **El anuncio mDNS no se vigila**: si `avahi-publish-service` muere (por ejemplo al reiniciar avahi-daemon o en una actualización), el puente sigue vivo pero el iPhone ya no lo ve (`ahora_av_bridge.py:464`, el proceso hijo no se revisa) | Alta (silencioso) | `avahi-browse -rt _raop._tcp` no muestra el puente; `systemctl --user status` dice «active» | `systemctl --user restart ahora-av-bridge` **solo si no hay sesión**: comprobar `curl -s 127.0.0.1:8791/status` con `connected=false`. Arreglo en el código: cambio 3 |
| F8 | **applemusic-puente es privado**: este repo es público (`now-playing-tv`, antes `ahora-suena`); las piezas de Apple Music no | Solo para la letra de Apple y la portada animada | — | Sin ellas funciona con LRCLIB y la portada del iPhone; si hacen falta, darle acceso al repo privado |
| F9 | El README de instalación usa valores de esta casa: `enp1s0`, «Conexión cableada 1» (nombre de la conexión en español), alias SSH | Baja | — | Ponerlos como marcadores en la guía |
| F10 | Nombre MPRIS fijo `org.mpris.MediaPlayer2.ShairportSync` (`ahora_suena.py:77`) | Baja | — | No cambiarle el nombre MPRIS a shairport |

### G. Funcionamiento diario (lo que el amigo va a notar)

- **Reiniciar el puente corta la música** (y SharePlay) en curso. Antes de reiniciar, revisar `127.0.0.1:8791/status`.
- **Ruta (b) con la sala dormida**: la primera vez despierta todo pero el audio se corta; hay que volver a elegir la
  bocina a los 20–30 s.
- **Desfases**: `AHORA_OFFSET`, `AHORA_OFFSET_BT` y `AHORA_OFFSET_AVB` dependen de la red y del receptor; hay que
  ajustarlos de oído.
- **Antirrebote del encendido**: 120 s compartidos en `$XDG_RUNTIME_DIR/ahora-despertar.json`.

---

## 3. ¿Y si lo empaquetamos en Docker?

### 3.1 Pieza por pieza

| Pieza | ¿En contenedor? | Por qué |
|---|---|---|
| `ahora_av_bridge.py` (puente) | Sí, con `network_mode: host` | Anuncia por mDNS y recibe UDP en puertos aleatorios que se anuncian dentro del protocolo; con la red puente de Docker habría que publicar puertos que no se conocen de antemano y la NAT cambiaría las direcciones. Para avahi: montar `/run/dbus/system_bus_socket` y usar el avahi-daemon del **host** (un segundo avahi en el contenedor compite por UDP 5353). Lee `/sys/class/net/<if>/address`, que con red del host funciona |
| `ahora_despertar.py` | Sí (lo importa el puente) | WoL por broadcast: solo con red del host. `reconectar_tunel()` llama a `systemctl --user restart` (`ahora_despertar.py:335`), que dentro del contenedor falla: la página tarda hasta 10 s más (`RestartSec` del túnel). El antirrebote se comparte con shairport `-B` solo si ambos ven el mismo `XDG_RUNTIME_DIR` |
| `ahora_suena.py` (servidor) | Sí, con condiciones | MPRIS por `busctl --user` (`ahora_suena.py:206`): hay que montar el D-Bus de la **sesión del usuario** (`/run/user/<UID>/bus`) con el mismo UID. Necesita `~/.cache/maclock/applemusic` compartido con la extensión, `applemusic-puente`, `ffmpeg` y `~/.ssh` (apagado de la sala; ssh necesita una entrada en `/etc/passwd` para ese UID). Escucha en 127.0.0.1: red del host |
| Túnel SSH a la sala | Sí (es solo `ssh -N`) | Llaves montadas. Si sale de systemd, `reconectar_tunel()` ya no lo puede reiniciar |
| shairport-sync + nqptp | No conviene | Existe una imagen oficial de shairport-sync, pero nqptp necesita UDP 319/320, solo puede haber uno por máquina, y el MPRIS que lee el servidor va al bus de sesión. Aquí además la salida es una tubería a `ssh` y `-B` llama a despertar. Todo eso funciona mejor nativo |
| Brave + extensión + sesión de Apple Music | No | Es el navegador de escritorio del usuario, con su sesión, en modo desarrollador y con mensajería nativa. Meterlo en un contenedor gráfico no tiene sentido |
| PC de la sala (kiosco X11, BlueZ, PipeWire, autologin, WoL de BIOS, drivers) | No | Es configuración del sistema y del hardware. Además, la sala es vieja: Docker le costaría RAM y CPU que no tiene |
| Unidades systemd de usuario | Se reemplazan en parte | `restart: unless-stopped` y arranque con el demonio de Docker (sin linger). Pero si se monta `/run/user/<UID>` igual hace falta linger: si no existe al arrancar, Docker lo **crea como root** y rompe la sesión del usuario (por eso `create_host_path: false` en el ejemplo) |

### 3.2 Arquitectura realista con Docker

```
Host (PC principal)                                   Contenedores (network_mode: host, UID del usuario)
  avahi-daemon ◄── D-Bus del sistema ─────────────────  puente  (ahora_av_bridge.py + ahora_despertar.py)
  shairport-sync + nqptp (nativos) ── MPRIS (sesión) ─► servidor (ahora_suena.py, ffmpeg, busctl, ssh)
  Brave + extensión ── ~/.cache/maclock/applemusic ───► servidor
  ahora-airplay-sala.service (nativo: shairport | ssh)  tunel   (ssh -N -R 8780 -L 8790)  [opcional]
PC de la sala: todo nativo (como hoy)
```

### 3.3 Ejemplo de `docker-compose.yml` (solo de referencia; no está probado)

```dockerfile
# Dockerfile
FROM debian:trixie-slim
ARG UID=1000
ARG GID=1000
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 avahi-utils ffmpeg openssh-client systemd ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g ${GID} ahora && useradd -m -u ${UID} -g ${GID} -d /home/ahora ahora
# systemd: solo por busctl (MPRIS). ssh necesita que el UID exista en /etc/passwd.
WORKDIR /app
COPY ahora_av_bridge.py ahora_despertar.py ahora_ritmo.py ahora_suena.py ./
COPY web ./web
USER ahora
```

```yaml
# docker-compose.yml
x-comun: &comun
  build: { context: ., args: { UID: "1000", GID: "1000" } }   # el UID real del usuario (id -u)
  network_mode: host            # mDNS, UDP aleatorios del puente, broadcast WoL, 127.0.0.1 compartido
  restart: unless-stopped
  env_file: ahora.env
  environment:
    HOME: /home/ahora
    XDG_RUNTIME_DIR: /run/user/1000
    AHORA_TUNEL_UNIT: ""        # dentro no hay systemctl --user (el túnel se reconecta solo en ≤ 10 s)
    AHORA_SSH_CONFIG: /home/ahora/.ssh/config

services:
  puente:
    <<: *comun
    command: python3 /app/ahora_av_bridge.py
    environment:
      AHORA_BRIDGE_IFACE: <INTERFAZ_LAN>
    volumes:
      - /run/dbus/system_bus_socket:/run/dbus/system_bus_socket   # avahi del host (publicar y buscar)
      - type: bind                                                 # antirrebote compartido con shairport -B
        source: /run/user/1000
        target: /run/user/1000
        bind: { create_host_path: false }                          # si no hay linger, fallar en vez de crearla como root

  servidor:
    <<: *comun
    command: python3 /app/ahora_suena.py
    environment:
      DBUS_SESSION_BUS_ADDRESS: unix:path=/run/user/1000/bus        # MPRIS de shairport-sync (bus de sesión)
      AHORA_APPLEMUSIC_DIR: /opt/applemusic-puente
    volumes:
      - type: bind
        source: /run/user/1000
        target: /run/user/1000
        bind: { create_host_path: false }
      - ${HOME}/Projects/applemusic-puente:/opt/applemusic-puente:ro
      - ${HOME}/.cache/maclock:/home/ahora/.cache/maclock          # token, TTML y pausa compartida con la extensión
      - ${HOME}/.cache/ahora-suena:/home/ahora/.cache/ahora-suena
      - ${HOME}/.ssh:/home/ahora/.ssh:ro                           # apagado automático de la sala

  tunel:                          # opcional: reemplaza a ahora-sala-tunnel.service
    <<: *comun
    command: >
      ssh -F /home/ahora/.ssh/config -N -o BatchMode=yes -o ExitOnForwardFailure=yes
      -o ServerAliveInterval=10 -o ServerAliveCountMax=3
      -R 127.0.0.1:8780:127.0.0.1:8780 -L 127.0.0.1:8790:127.0.0.1:8790 <HOST_SALA>
    volumes:
      - ${HOME}/.ssh:/home/ahora/.ssh:ro
```

Lo que **sigue nativo** en ese esquema: `avahi-daemon`, `shairport-sync` + `nqptp` + `ahora-airplay-sala.service`
(con `-B` llamando a `ahora_despertar.py` del host), Brave con la extensión y `applemusic-puente/instalar.sh`, y
**toda** la PC de la sala.

### 3.4 Qué resuelve y qué no

| Grupo de problemas | ¿Lo resuelve Docker? |
|---|---|
| A. Dependencias | **En parte.** Fija Python, avahi-utils, ffmpeg, ssh y busctl, que de todos modos son paquetes estándar. No resuelve shairport-sync/nqptp (A1–A4), que es lo difícil de este grupo |
| B. Red/mDNS/firewall | **No.** Con red del host el firewall del host decide igual; el multicast del router es el mismo. Docker agrega interfaces y reglas de iptables propias que pueden confundir a ufw |
| C. Hardware (AirPlay 1/2, MFi, TVs) | **No** |
| D. Apple Music | **No.** Brave, la extensión, la sesión y el host nativo quedan fuera; además hay que compartir `~/.cache/maclock` con el UID correcto |
| E. PC de la sala | **No** |
| F. Configuración | **En parte.** Quita las rutas `%h/Projects/ahora-suena` de las unidades (F1) y el linger para el puente. Pero `ahora.env` sigue igual y aparecen otras rutas en el compose (UID, `/run/user/<UID>`, `.ssh`) |
| G. Funcionamiento | Igual; más una capa que revisar (`docker logs` además de `journalctl`) |

**Veredicto**: Docker no resuelve los problemas que de verdad van a aparecer. Resuelve, a medias, el grupo más
barato (A) y la ruta fija de las unidades (F1), que también se arregla con un `sed` en un script de instalación. A
cambio exige instalar Docker y montar sockets de D-Bus, y el UID, `XDG_RUNTIME_DIR` y la red del host tienen que
coincidir; si falla alguno, falla sin avisar (sin MPRIS, sin avahi). Para un amigo sin experiencia en Docker es **peor**
que un script. Solo vale la pena si el amigo ya tiene Docker en una máquina siempre encendida, y aun así esa máquina
necesita un escritorio con Brave para la letra de Apple, o renunciar a ella.

---

## 4. Recomendación

### 4.1 Lo mínimo para que funcione: instalación por niveles

**Nivel 0, lista de compatibilidad (15 min, antes de instalar nada)**

- [ ] PC para la sala con Linux, sesión **X11**, HDMI a la TV/AV, **cable** de red y Bluetooth.
- [ ] ¿Receptor AirPlay? Sacar `am=` y `ft=` con `avahi-browse -rtp _raop._tcp` (sección 1). ¿AirPlay 1 MFi o 2?
- [ ] ¿Receptor Yamaha con YNC? `curl -s -d '<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>' http://<IP_DEL_AV>/YamahaRemoteControl/ctrl`
- [ ] Marca de la TV, si tiene encendido por red y qué puerto abre encendida.
- [ ] Router: iPhone y PCs en la misma red, sin red de invitados ni aislamiento de clientes. Reserva DHCP para el
      AV, la TV y la sala.
- [ ] ¿Suscripción a Apple Music? ¿Una PC de escritorio que pueda tener Brave abierto siempre?

**Nivel 1, una sola PC (la de la sala) por Bluetooth: no necesita cambios de código**

Todo corre en la PC de la sala. El servidor ya lee el Bluetooth en `127.0.0.1:8790` (`ahora_suena.py:48`) y el
kiosco abre `127.0.0.1:8780`, así que no hacen falta túnel, SSH, mDNS, firewall ni receptor AirPlay. Da SharePlay,
posición exacta, portada (catálogo de Apple con el token público) y letra de LRCLIB.

```sh
# en la PC de la sala (Mint/Ubuntu)
sudo apt install git python3 python3-dbus python3-gi bluez libspa-0.2-bluetooth pulseaudio-utils \
                 curl x11-xserver-utils flatpak ffmpeg
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub com.brave.Browser
git clone <repo ahora-suena> ~/Projects/ahora-suena           # en esa ruta exacta (F1)
git clone <repo applemusic-puente> ~/Projects/applemusic-puente   # opcional: portada en alta/animada
cd ~/Projects/ahora-suena && cp ahora.env.example ahora.env      # tienda; AHORA_DESPERTAR=0; AHORA_SALA_APAGAR_MIN=0
mkdir -p ~/.local/bin ~/.config/autostart ~/.config/systemd/user
cp sala/ahora-bt sala/ahora-sala-kiosk sala/ahora-hide-pointer ~/.local/bin/ && chmod +x ~/.local/bin/ahora-*
cp sala/ahora-sala-kiosk.desktop ~/.config/autostart/
cp sala/ahora-bt.service ~/.config/systemd/user/
systemctl --user link "$PWD/ahora-suena.service"
systemctl --user enable --now ahora-bt ahora-suena
ahora-bt pair 300     # en el iPhone: Ajustes → Bluetooth → «Sala TV»; luego (i) → Tipo de dispositivo → Bocina
```

Comprobar: `curl -s 127.0.0.1:8790/bt` (Bluetooth) y `curl -s 127.0.0.1:8780/status` (servidor), y que la TV
muestre la página. Configurar el inicio de sesión automático y la salida HDMI por defecto (E3, E9).

**Nivel 2, puente AirPlay 1 (solo con receptor AirPlay 1 MFi)**

Necesita una máquina siempre encendida en la LAN (puede ser la misma sala si no se apaga, o una PC principal):
`avahi-daemon` + `avahi-utils`, `ahora.env` con `AHORA_AV_MODEL`, `AHORA_AV_HOST`, `AHORA_BRIDGE_IFACE` y
`AHORA_BRIDGE_NAME`, firewall abierto a la LAN (B2), `systemctl --user enable --now ahora-av-bridge` y
`loginctl enable-linger`. Si el puente corre en otra PC distinta de la del servidor, hoy hace falta el túnel SSH
(`ahora-sala-tunnel.service`), porque el servidor busca el puente en `127.0.0.1:8791`.

**Nivel 3, encendido automático**: WoL en BIOS y tarjeta de la sala (E1), encendido por red en la TV (C6),
«Network Standby» en el AV (C5), MACs y broadcast en `ahora.env`, `AHORA_DESPERTAR=1`. Probar con
`./ahora_despertar.py --solo-comprobar` y luego `--forzar`.

**Nivel 4, letra de Apple**: en una PC con escritorio que esté prendida mientras suena música: Brave nativo,
`applemusic-puente/instalar.sh`, extensión descomprimida, music.apple.com abierto con la sesión. El servidor tiene que
correr en **esa misma PC**, porque se comunican por archivos en `~/.cache/maclock/applemusic`.

**Opcional**: ruta (b) shairport → SSH → sala (sin SharePlay), solo si hace falta AirPlay sin receptor MFi y sin
Bluetooth.

### 4.2 Script de instalación y diagnóstico (en lugar de Docker)

Un `instalar.sh` (PC) y un `sala/instalar.sh` (sala) que:

1. detecten la distro e instalen paquetes (Debian/Mint y Arch);
2. generen las unidades con la ruta real del repo en vez de `%h/Projects/ahora-suena` y hagan `enable-linger`;
3. creen `ahora.env` preguntando lo mínimo y detecten la interfaz LAN, el broadcast y los receptores `_raop` (para
   elegir `AHORA_AV_MODEL`);
4. no activen nada que dependa de hardware no confirmado (`AHORA_DESPERTAR=0` y sin puente hasta pasar el diagnóstico).

Más un **`ahora-doctor`** que solo lea y diga «OK / falta X / cómo se arregla» para: `shairport-sync -V` (AirPlay2,
mpris, stdout), nqptp y puertos 319/320, avahi-daemon y avahi-utils, el AV por mDNS (y si es 169.254), heurística
AirPlay 1/2, firewall activo y regla para la LAN, puertos 5200/8780/8790/8791 libres, `ssh -o BatchMode=yes` a la
sala, MPRIS presente, `applemusic-puente` y su manifiesto de mensajería nativa, ffmpeg, y en la sala: X11, autologin,
`Wake-on`, rfkill, sink HDMI por defecto. Esto ataca los grupos A, B, D, E y F, que es donde están los problemas.

### 4.3 Cambios de código para hacerlo portable (de mayor a menor impacto)

1. **`ahora-doctor` + instaladores** (4.2). Lo que más falla es el entorno, no el código.
2. **Unidades sin ruta fija**: plantillas con `@REPO@` que llena el instalador, o `WorkingDirectory=` +
   `EnvironmentFile=` relativo al repo; quitar `After=network-online.target` (no hace nada en el gestor de usuario) y
   el `After=shairport-sync.service` sobrante de `ahora-suena.service`; validar `AHORA_SSH_CONFIG` antes de usarlo.
3. **Puente robusto y sin suposiciones de red**: detectar la interfaz de la ruta por defecto en vez de `enp2s0`
   (`ahora_av_bridge.py:48`); rango UDP configurable (`AHORA_BRIDGE_UDP_BASE`, p. ej. 6100–6102 por sesión) en vez
   de puertos aleatorios (`:368`), para poder escribir una regla de firewall concreta; vigilar `avahi-publish-service`
   y relanzarlo si muere (`:464`); escuchar en doble pila o publicar solo IPv4 (`:460`).
4. **Receptor genérico**: no usar `RX-V477` por omisión. Si `AHORA_AV_MODEL` no está, elegir el único `_raop` con
   bit MFi (26) o pedir que se configure. Usar el TXT de respaldo solo si coincide el modelo, y avisar claramente en
   el log cuando el receptor sea AirPlay 2 («el puente no sirve con este equipo»).
5. **API del AV opcional y que siga la IP**: `AvVolume` y `av_get` (`ahora_suena.py:187`, `:274`) con
   `ahora_despertar.av_url()`; aislar YNC detrás de una interfaz pequeña (estado/encender/volumen) para poder agregar
   otras marcas.
6. **Portada por el puente sin Apple**: guardar la imagen `image/jpeg` que el iPhone manda en `SET_PARAMETER` al
   receptor (AirPlay 1 la manda en claro), como respaldo igual al `.pict` de shairport (D9). No verificado que el
   iPhone la mande a este tipo de receptor.
7. **Sala configurable**: URL/puerto del kiosco y nombre/puerto/dirección de escucha de `ahora-bt` por variables
   (`sala/ahora-sala-kiosk:4`, `sala/ahora-bt:24-25,195`); comando de apagado configurable con alternativas
   (`ahora_suena.py:745`); que el kiosco avise si la sesión es Wayland. Con `ahora-bt` escuchando en la LAN, la PC
   principal podría leerlo sin túnel.
8. **TV genérica**: documentar `AHORA_TV_PORT` por marca y permitir «sin comprobación» (mandar siempre el WoL).
9. **`applemusic-puente/instalar.sh` para Flatpak/Snap** (D4), o al menos detectarlos y avisar.
10. **Documentación**: quitar del README los valores de esta casa (`enp1s0`, «Conexión cableada 1») y enlazar esta
    guía.
