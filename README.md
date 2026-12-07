# Ahora suena

Pantalla «Now Playing» al estilo Apple Music en la TV de la sala, para lo que suena desde el iPhone:
portada en alta (y animada si el álbum la tiene), fondo con los colores de la portada y letra
sincronizada **palabra por palabra** (la de Apple), en 16:9 sin barras negras.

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
| `ahora-suena.service` | servicio de usuario del servidor |
| `ahora-airplay-sala.service` + `shairport-sync.conf` | receptor AirPlay que manda el audio a la sala por SSH (stdout fijo en S16_LE 44.1 kHz) |
| `ahora-sala-tunnel.service` | túnel SSH: la sala ve la pantalla en su :8780; la PC ve el Bluetooth de la sala en su :8790 |
| `sala/ahora-bt` (+ `.service`) | bocina Bluetooth: agente de emparejamiento y metadata AVRCP |
| `sala/ahora-sala-play` | reproductor del audio que llega por SSH (búfer anti-cortes + pacat) |
| `sala/ahora-sala-kiosk` (+ `.desktop`) | Brave en kiosco, 1080p60, puntero escondido |
| `sala/ahora-hide-pointer` | manda el puntero a la esquina (libX11 directo, sin xdotool) |

## Instalación

PC 1 (usa los módulos de Apple Music de MacLock en `~/.config/quickshell/MacLock`):

```sh
cp ahora.env.example ahora.env    # y edítalo: nombre en AirPlay, SSH a la sala, tienda, desfases
for u in ahora-suena ahora-airplay-sala ahora-sala-tunnel; do systemctl --user link "$PWD/$u.service"; systemctl --user enable --now $u; done
systemctl --user disable --now shairport-sync   # lo reemplaza ahora-airplay-sala
```

Sala (Linux con PipeWire y BlueZ): copiar `sala/ahora-*` a `~/.local/bin/`, `ahora-sala-kiosk.desktop` a
`~/.config/autostart/` y `ahora-bt.service` a `~/.config/systemd/user/`
(`systemctl --user enable --now ahora-bt`). Brave: `flatpak install --user flathub com.brave.Browser`.

Emparejar el iPhone: `ahora-bt pair 300` en la sala → en el iPhone, Ajustes → Bluetooth → «Sala TV».

## Ajustes

Todo lo propio de cada casa va en `ahora.env` (no se sube al repo; plantilla en `ahora.env.example`):

- `AHORA_AIRPLAY_NAME`: nombre de la PC en AirPlay (también sale en la pantalla de espera).
- `AHORA_SSH_CONFIG` / `AHORA_SALA_HOST`: cómo llegar a la sala por SSH (llave, sin contraseña).
- `AHORA_STOREFRONT` (us): tienda de Apple Music para buscar.
- `AHORA_OFFSET` (AirPlay, -0.5 s) y `AHORA_OFFSET_BT` (Bluetooth, -0.2 s): desfase de la letra.
- Sala: `~/.config/ahora-sala.env` con `AHORA_MODE` / `AHORA_RATE` para la resolución (por defecto 1920x1080 a 60 Hz;
  con HDMI 1.4 el 4K solo llega a 30 Hz).
