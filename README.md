# Ahora suena — now-playing-tv

Pantalla «Now Playing» al estilo Apple Music en la TV de la sala, para lo que suena desde el iPhone:
portada en alta (y animada si el álbum la tiene), fondo con los colores de la portada y letra
sincronizada **palabra por palabra** (la de Apple), en 16:9 sin barras negras.

**Diagnóstico:** `./ahora_doctor.py` (solo lectura; `--json` para agentes). **Guías:** [instalación por niveles](docs/INSTALACION.md) · [solución de problemas (para personas y agentes de IA)](docs/SOLUCION-PROBLEMAS.md) · [riesgos al instalar en otra casa y Docker](docs/instalar-en-otra-casa.md) · [arquitectura](docs/arquitectura.md)

## Cómo funciona

```
iPhone (Apple Music)
 ├─ Bluetooth → PC de la sala «Sala TV» (bocina A2DP; con esto Apple Music permite SharePlay)
 │     audio → PipeWire → HDMI → AV/TV        metadata AVRCP → ahora-bt (:8790)
 └─ AirPlay  → PC 1 (shairport-sync, nombre en AHORA_AIRPLAY_NAME)
       audio → stdout → SSH → ahora-sala-play (sala, HDMI)     metadata → MPRIS

PC 1: ahora_suena.py (:8780)
  fuente: Bluetooth de la sala si está sonando; si no, MPRIS de shairport-sync
  + catálogo de Apple Music (módulos de MacLock): id de la canción, portada en alta y animada
  + letra de Apple (palabra por palabra) vía la extensión de MacLock en Brave; si no hay, LRCLIB
  → túnel SSH → sala: Brave (Flatpak) en kiosco con web/index.html
```

SharePlay solo lo ofrece iOS con HomePod, Apple TV, CarPlay o bocinas Bluetooth; por AirPlay a un
receptor de terceros no aparece (el HomePod/Apple TV reproducen la cola compartida desde la nube).

## Arquitectura

Mapa completo (máquinas, servicios, puertos y flujos de audio, metadata y control):

- [docs/arquitectura.svg](docs/arquitectura.svg) — diagrama gráfico
- [docs/arquitectura.md](docs/arquitectura.md) — el mismo mapa en Mermaid con la explicación de cada flujo

[![Mapa de arquitectura](docs/arquitectura.svg)](docs/arquitectura.svg)

## Archivos

| Dónde | Qué |
|---|---|
| `ahora_suena.py` | servidor de la PC 1: estado, portada, letra (`/status`, `/cover`, `/motion`, `/lyrics`) |
| `web/index.html` | la pantalla (orbes WebGL, letra con relleno por palabra, «• • •» en silencios) |
| `ahora_ritmo.py` | ritmo para los orbes a partir del tamaño de los paquetes de audio del puente |
| `ahora-suena.service` | servicio de usuario del servidor |
| `ahora-airplay-sala.service` + `shairport-sync.conf` | receptor AirPlay 1 «Routel Desktop» (shairport clásico → pacat): suena en esta PC y no despierta la sala |
| `ahora_despertar.py` | encendido automático: despierta la TV, el AV y la PC de la sala al elegir la bocina |
| `tests/` | pruebas con mocks (`python3 -m unittest discover -s tests -v`) |
| `ahora-sala-tunnel.service` | túnel SSH: la sala ve la pantalla en su :8780; la PC ve el Bluetooth de la sala en su :8790 |
| `sala/ahora-bt` (+ `.service`) | bocina Bluetooth: agente de emparejamiento y metadata AVRCP |
| `sala/ahora-sala-play` | reproductor del audio que llega por SSH (búfer anti-cortes + pacat) |
| `sala/ahora-sala-kiosk` (+ `.desktop`) | Brave en kiosco, 1080p60, puntero escondido |
| `sala/ahora-hide-pointer` | manda el puntero a la esquina (libX11 directo, sin xdotool) |

## Nombre

El repo se llama `now-playing-tv` (antes `ahora-suena`; GitHub redirige el nombre viejo). Por dentro todo
sigue con el prefijo `ahora-`: la carpeta `~/Projects/ahora-suena`, los servicios `ahora-*.service`, las variables
`AHORA_*` y `~/.local/share/ahora-suena` (donde está la llave de la TV LG). No hace falta renombrarlos.

## Apple Music es opcional

Sin nada de Apple, ahora-suena funciona con lo que manda el iPhone (título, artista, portada) y la letra
sincronizada de [LRCLIB](https://lrclib.net). Las piezas de Apple Music (portada en alta y animada, letra palabra por
palabra) viven en un repo aparte, **applemusic-puente**, que no es público: usa el reproductor web de Apple con tu
propia sesión, y eso queda fuera de lo que Apple permite oficialmente. Si no está en `AHORA_APPLEMUSIC_DIR`, el
servidor lo avisa en el log y sigue solo con LRCLIB.

## Sobre el puente «Sala (Yamaha)»

`ahora_av_bridge.py` es un relé transparente hacia **tu propio** receptor AirPlay 1 (aquí un Yamaha RX-V477): se
anuncia en la red con los datos del receptor, reenvía la sesión RTSP/UDP del iPhone tal cual y la autenticación MFi la
contesta el receptor real. No descifra el audio ni rompe ninguna protección; lo que lee son los mensajes de control
(posición, metadata, pausa) para sincronizar la pantalla. Sin un receptor AirPlay 1 con MFi propio no sirve de nada.

## Instalación

PC 1 (las piezas opcionales de Apple Music van en `AHORA_APPLEMUSIC_DIR`, por defecto `~/Projects/applemusic-puente`; ver arriba):

```sh
cp ahora.env.example ahora.env    # y edítalo: nombre en AirPlay, SSH a la sala, tienda, desfases
for u in ahora-suena ahora-airplay-sala ahora-sala-tunnel; do systemctl --user link "$PWD/$u.service"; systemctl --user enable --now $u; done
systemctl --user disable --now shairport-sync   # lo reemplaza ahora-airplay-sala
```

Sala (Linux con PipeWire y BlueZ): copiar `sala/ahora-*` a `~/.local/bin/`, `ahora-sala-kiosk.desktop` a
`~/.config/autostart/` y `ahora-bt.service` a `~/.config/systemd/user/`
(`systemctl --user enable --now ahora-bt`). Brave: `flatpak install --user flathub com.brave.Browser`.

Emparejar el iPhone: `ahora-bt pair 300` en la sala → en el iPhone, Ajustes → Bluetooth → «Sala TV».

## Encendido automático

Al elegir en el iPhone la bocina de la sala se encienden solos la TV LG, el receptor Yamaha y la PC de la sala
(`ahora_despertar.py`, solo biblioteca estándar). Disparos:

- **«Sala (Yamaha)»** (puente): al abrir el iPhone la conexión RTSP, en un hilo aparte (no detiene el relé ni
  afecta SharePlay). Si el Yamaha no acepta la conexión TCP (apagado), el puente lo enciende por YNC y reintenta
  cada segundo hasta `AHORA_AV_ESPERA` (20 s) antes de rendirse.
- **«Sala (AirPlay 1)»** (shairport-sync clásico): `-B` en el servicio (= `run_this_before_play_begins`, sin
  esperar). Su salida va al journal, nunca a la tubería de audio. «Routel Desktop» **no** despierta nada: suena en
  la PC principal (desde 2026-12-08).

Primero comprueba qué ya está encendido y solo despierta lo apagado:

| Equipo | ¿Encendido? | Cómo se enciende |
|---|---|---|
| TV LG (webOS) | puerto TCP 3000 abierto | paquete mágico (WoL) a `AHORA_TV_MAC` (Wi-Fi y cable; «Encender por red» en la TV) |
| PC de la sala | puerto TCP 22 abierto | paquete mágico a `AHORA_SALA_MAC` (la tarjeta de **cable**) |
| Yamaha | YNC `Basic_Status` → `Power` | `PUT Power On` solo si dice `Standby` (requiere «Network Standby» en el AV) |

La IP del Yamaha no se fija: se busca por mDNS (su anuncio AirPlay) con `AHORA_AV_HOST` de respaldo, y se vuelve a
buscar si la conexión falla (el AV puede perder el DHCP; mejor una reserva DHCP en el router).
Paquetes mágicos: 6 × FF + 16 × MAC, UDP al broadcast de la LAN (`AHORA_WOL_BROADCAST`), puerto 9, 3 veces.
Antirrebote: no se repite antes de `AHORA_DESPERTAR_PAUSA` (120 s), compartido entre procesos
(`$XDG_RUNTIME_DIR/ahora-despertar.json` con candado). `AHORA_DESPERTAR=0` lo apaga. Tras despertar algo, anota
en el journal cuánto tardó cada equipo en contestar (hasta 90 s).

**Entrada de la TV** (`ahora_tv.py`, API local de webOS): en cada despertar, en cuanto la TV contesta, la pone en
`AHORA_TV_ENTRADA` (`HDMI_1`) si no está ya, aunque estuviera encendida en otra cosa. Hace falta **vincular una
vez** con la TV encendida: `./ahora_tv.py vincular` y aceptar el aviso con el control (la clave queda en
`~/.local/share/ahora-suena/tv-lg.json`, fuera del repo). Sin vincular no hace nada. `AHORA_TV_APAGAR=1` apaga
también la TV cuando la sala se apaga sola. La entrada del Yamaha no se toca.

A mano:

```sh
./ahora_despertar.py --solo-comprobar   # qué está encendido; no manda nada
./ahora_despertar.py                    # despierta lo apagado (con antirrebote); --forzar lo ignora
./ahora_despertar.py --d 1               # solo la PC de la sala (1=pc, 2=tv, 3=yamaha; --d 1,3 combina)
./ahora_despertar.py --d 1 --hora 10:30  # lo programa (24 h); --timers lista, --cancelar 10:30 borra
./ahora_despertar.py --help              # explica todas las opciones
journalctl --user -u ahora-av-bridge -u ahora-airplay-sala | grep despertar
```

Lo que hay que preparar una vez:

1. **PC de la sala**: activar Wake-on-LAN en la BIOS (suele llamarse «Wake on LAN», «Power On By PCI-E» o
   «Resume by LAN»; desactivar «ErP/EuP»). Luego en la sala, para que la tarjeta lo deje activado (persiste):
   ```sh
   sudo nmcli connection modify "Conexión cableada 1" 802-3-ethernet.wake-on-lan magic
   sudo nmcli connection up "Conexión cableada 1"
   sudo ethtool enp1s0 | grep Wake-on     # debe decir «Wake-on: g»
   ```
   (sin NetworkManager: `sudo ethtool -s enp1s0 wol g`, que no persiste tras reiniciar). Desde suspensión
   (`s2idle`) y desde apagado (si la BIOS lo permite) despierta igual. Por Wi-Fi no despierta.
2. **TV LG**: Ajustes → General → Dispositivos → «Encender por Wi-Fi/LAN» (o «Mobile TV On») activado.
3. **Yamaha**: Setup → Network → «Network Standby» en On (sin eso, apagado no contesta YNC ni AirPlay).

Prueba de punta a punta: apagar la TV y el AV con sus controles y suspender la sala; esperar 2 min (antirrebote);
elegir «Sala (Yamaha)» en el iPhone. Por la ruta de shairport («Sala (AirPlay 1)»), si la sala estaba dormida la
tubería SSH de audio falla y el servicio se reinicia: el primer intento despierta todo pero puede cortarse; a los
~20–30 s se vuelve a elegir la bocina.

## Orbes al ritmo

Con «Sala (Yamaha)» el brillo de los orbes del fondo late con la canción. El audio va cifrado con la llave MFi del
Yamaha y no se puede abrir (ver HALLAZGOS), pero el **tamaño** de cada paquete ALAC (352 muestras, 8 ms) sube con el
volumen y con cada golpe. `ahora_ritmo.py` lo convierte en `nivel` y `golpe` ~31 veces por segundo, en el puente y
**después** de reenviar cada paquete (el audio al Yamaha no espera). Cada valor lleva su marca RTP; con la sincronía
se sabe cuándo suena (~1.8 s después de llegar), y la página lo aplica a esa hora con suavizado.

- Apagar/prender en caliente: `curl -d off 127.0.0.1:8780/ritmo` / `curl -d on 127.0.0.1:8780/ritmo` (se recuerda).
- De entrada: `AHORA_RITMO=0` en `ahora.env` (puente y servidor). En la página: `?ritmo=0`.
- Ajustes: `AHORA_RITMO_DESFASE` (s; + = pulso más tarde), `AHORA_RITMO_FUERZA` (1 = normal).
- Por Bluetooth o por shairport no hay pulso (no pasan por el puente); los orbes quedan como siempre.

## Ajustes

Todo lo propio de cada casa va en `ahora.env` (no se sube al repo; plantilla en `ahora.env.example`):

- `AHORA_AIRPLAY_NAME`: nombre de la PC en AirPlay (también sale en la pantalla de espera).
- `AHORA_SSH_CONFIG` / `AHORA_SALA_HOST`: cómo llegar a la sala por SSH (llave, sin contraseña).
- `AHORA_STOREFRONT` (us): tienda de Apple Music para buscar.
- `AHORA_TV_HOST` / `AHORA_TV_MAC`, `AHORA_SALA_IP` / `AHORA_SALA_MAC`, `AHORA_WOL_BROADCAST`: encendido automático.
- `AHORA_OFFSET` (AirPlay, -0.5 s) y `AHORA_OFFSET_BT` (Bluetooth, -0.2 s): desfase de la letra.
- Sala: `~/.config/ahora-sala.env` con `AHORA_MODE` / `AHORA_RATE` para la resolución (por defecto 1920x1080 a 60 Hz;
  con HDMI 1.4 el 4K solo llega a 30 Hz).

## Licencia

[MIT](LICENSE).
