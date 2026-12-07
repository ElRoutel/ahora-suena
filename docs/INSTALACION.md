# Guía de instalación de «Ahora suena»

Guía para instalar «Ahora suena» desde cero en otra casa, paso a paso. Está escrita para una persona o para un
agente de IA que la siga al pie de la letra: cada paso dice **dónde** se ejecuta, **qué** se ejecuta y **cómo se
comprueba**. Si una comprobación no da lo esperado, no sigas: busca el síntoma en
[SOLUCION-PROBLEMAS.md](SOLUCION-PROBLEMAS.md).

Documentos relacionados: [arquitectura.md](arquitectura.md) (mapa de piezas y flujos),
[instalar-en-otra-casa.md](instalar-en-otra-casa.md) (análisis de riesgos y de Docker; de ahí sale la instalación
por niveles) y [../HALLAZGOS.md](../HALLAZGOS.md) (problemas reales y cómo se arreglaron).

---


> Al terminar cada nivel, corre **`./ahora_doctor.py`** (o `ahora-doctor` si lo enlazaste en `~/.local/bin`): dice
> qué falta y te manda al síntoma de [SOLUCION-PROBLEMAS.md](SOLUCION-PROBLEMAS.md). Instalarlo:
> `ln -sf ~/Projects/ahora-suena/ahora_doctor.py ~/.local/bin/ahora-doctor`.

## 1. Qué es

«Ahora suena» muestra en la TV de la sala una pantalla «Now Playing» al estilo de Apple Music para lo que suena
desde el iPhone: portada en alta (animada si el álbum la tiene), fondo con los colores de la portada y letra
sincronizada (palabra por palabra si es la de Apple). Funciona con SharePlay si el audio llega por una ruta que
Apple permite.

Piezas:

| Pieza | Dónde corre | Qué hace |
|---|---|---|
| `ahora_suena.py` (`ahora-suena.service`) | PC que tiene el «servidor» | Estado, portada, letra; sirve la página en `127.0.0.1:8780` |
| `sala/ahora-bt` (`ahora-bt.service`) | PC de la sala | La sala como bocina Bluetooth «Sala TV»; metadata en `127.0.0.1:8790/bt` |
| `sala/ahora-sala-kiosk` (+ `.desktop`) | PC de la sala | Brave (Flatpak) en pantalla completa con la página |
| `ahora_av_bridge.py` (`ahora-av-bridge.service`) | PC principal | Puente AirPlay hacia un receptor AirPlay 1 certificado (conserva SharePlay) |
| `ahora-sala-tunnel.service` | PC principal | Túnel SSH: la sala ve la página; la PC ve el Bluetooth de la sala |
| `ahora_despertar.py` | PC principal | Enciende TV, receptor y sala al elegir la bocina |
| `applemusic-puente` (otro repo) | PC del servidor | Catálogo de Apple (portada en alta y animada) y, con Brave + extensión, letra de Apple |

Rutas del audio (de la más simple a la más completa):

```
(a) iPhone ──Bluetooth──► PC de la sala ──HDMI──► TV/receptor          SharePlay: sí
(c) iPhone ──AirPlay 1──► puente (PC principal) ──► receptor MFi       SharePlay: sí
(b) iPhone ──AirPlay 2──► shairport-sync (PC principal) ──SSH──► sala  SharePlay: no (opcional)
```

---

## 2. Antes de empezar

### 2.1 Convenciones de esta guía

- Cada bloque de código empieza con un comentario que dice dónde se ejecuta: `# [SALA]` (PC de la sala) o
  `# [PC]` (PC principal). Ejecútalo como tu usuario normal; `sudo` solo donde aparece.
- Todo lo que va entre `<` y `>` es un **marcador**: hay que reemplazarlo por el valor de tu casa (sin `<>`).
- «Comprobar» = ejecuta el comando y compara con la salida esperada. Si no coincide, para.
- Nunca reinicies `ahora-av-bridge` mientras suena música por el puente: corta la música y SharePlay
  (ver 12.7).

Marcadores usados:

| Marcador | Qué es | Cómo obtenerlo |
|---|---|---|
| `<USUARIO>` | tu usuario en la PC principal | `id -un` en la PC |
| `<USUARIO_SALA>` | usuario de la PC de la sala | `id -un` en la sala |
| `<IP_DE_LA_SALA>` | IP de la sala **por cable** | `ip -4 -br addr show <INTERFAZ_SALA>` en la sala |
| `<INTERFAZ_SALA>` | tarjeta de red de cable de la sala | `ip -br link` en la sala (suele empezar con `en`) |
| `<MAC_DE_LA_SALA>` | MAC de la tarjeta de cable de la sala | `ip -br link show <INTERFAZ_SALA>` |
| `<INTERFAZ_LAN>` | tarjeta de red de la PC principal hacia la LAN | `ip -4 route show default \| awk '{print $5; exit}'` |
| `<SUBRED_LAN>` | red local en formato CIDR | `ip -4 route show dev <INTERFAZ_LAN> scope link \| awk '{print $1; exit}'` |
| `<BROADCAST_LAN>` | dirección de broadcast de la LAN | `ip -4 -o addr show <INTERFAZ_LAN> \| awk '{for(i=1;i<=NF;i++) if($i=="brd") print $(i+1)}'` |
| `<IP_PC_PRINCIPAL>` | IP de la PC principal | `ip -4 -br addr show <INTERFAZ_LAN>` |
| `<IP_DEL_RECEPTOR>` | IP del receptor AirPlay (AV) | sección 2.3 |
| `<MODELO_AM>` | valor `am=` del anuncio AirPlay del receptor | sección 2.3 |
| `<IP_DE_LA_TV>` / `<MAC_DE_LA_TV>` | IP y MAC de la TV | menú de red de la TV, o `ip neigh show <IP_DE_LA_TV>` en la PC con la TV encendida |
| `<CODIGO_PAIS>` | tienda de Apple Music, 2 letras en minúscula (`mx`, `es`, `us`…) | el país de la cuenta |
| `<NOMBRE_BOCINA_PUENTE>` | nombre del puente en el iPhone, p. ej. `Sala (Receptor)` | lo eliges tú |
| `<URL_REPO_AHORA_SUENA>` / `<URL_REPO_APPLEMUSIC_PUENTE>` | dónde están los dos repos | te los da quien te pasa el proyecto (son privados) |

### 2.2 Lista de compatibilidad

Marca cada punto. La columna «Si no» dice qué se pierde.

| # | Requisito | Cómo comprobarlo | Si no |
|---|---|---|---|
| C1 | **iPhone** con Apple Music | — | Android no tiene AirPlay; no hay SharePlay de Apple Music |
| C2 | **PC para la sala** con Linux, Bluetooth, salida HDMI a la TV (o al receptor) y **cable de red** | `bluetoothctl list` muestra un adaptador; `ip -br link` muestra una tarjeta `en…` | Sin Bluetooth no hay Nivel 1. Sin cable no hay encendido automático de la sala |
| C3 | En la sala, sesión gráfica **X11** (no Wayland) | en una terminal de la sala: `echo $XDG_SESSION_TYPE` → `x11` | El kiosco no funciona en Wayland (sección 3.1) |
| C4 | **TV**: encendido por red (opcional) | menú de la TV: «Encender por Wi-Fi/LAN», «Mobile TV On», «Network standby» | Sin encendido automático de la TV |
| C5 | **PC principal** con Linux (escritorio), encendida mientras se escucha música | — | Solo Nivel 1 |
| C6 | **Receptor AirPlay 1 certificado (MFi)** (opcional) | sección 2.3 | Sin puente (Niveles 3 y 4); SharePlay sigue por Bluetooth |
| C7 | **Red**: iPhone, PC principal, sala y receptor en la **misma** red y subred, sin «red de invitados» ni «aislamiento de clientes/AP» | en la PC: `avahi-browse -rt _raop._tcp` lista los equipos AirPlay de la casa | El iPhone no ve la bocina del puente |
| C8 | **Router**: reserva DHCP (IP fija) para sala, TV y receptor | menú del router | IPs que cambian rompen el encendido automático (12.4) |
| C9 | **Suscripción a Apple Music** (opcional) | — | Sin letra de Apple palabra por palabra; queda LRCLIB (por líneas) |
| C10 | Acceso a los dos repos (`ahora-suena` y `applemusic-puente`) | `git ls-remote <URL_REPO_AHORA_SUENA>` funciona | No se puede empezar |

### 2.3 ¿Tu receptor es AirPlay 1 o AirPlay 2?

El puente (Niveles 3 y 4) **solo** funciona con receptores AirPlay 1 certificados (MFi), como los Yamaha RX-V
anteriores a MusicCast. Casi todo lo vendido desde ~2018 es AirPlay 2 y **no sirve** para el puente.

```sh
# [PC] con el receptor encendido (requiere avahi; ver 5.1 para instalarlo)
avahi-browse -rtp _raop._tcp | grep '^=' | grep ';IPv4;'
```

Cada línea es un equipo AirPlay: `=;<interfaz>;IPv4;<MAC>@<Nombre>;_raop._tcp;local;<host>;<IP>;<puerto>;"txt" "txt"…`.
En la línea de tu receptor apunta la IP (`<IP_DEL_RECEPTOR>`), el valor de `am=` (`<MODELO_AM>`), y mira `ft=` y
`et=`:

| Lo que ves | Qué significa |
|---|---|
| `ft=` con **una coma** (`ft=0x…,0x…`) | AirPlay 2 → el puente **no** sirve |
| `ft=` sin coma **y** `et=` contiene `4` (p. ej. `et=0,4`) | probable AirPlay 1 MFi → el puente debería servir |
| `ft=` sin coma, sin `4` en `et=` | AirPlay 1 sin MFi → el iPhone no ofrecerá SharePlay |

Comprobación extra del bit MFi (bit 26 de `ft`); reemplaza el valor por el de tu receptor:

```sh
# [PC]
python3 -c 'v=int("<VALOR_FT>",16); print("MFi" if v>>26&1 else "sin MFi")'
```

Esto es una pista, no una prueba. La prueba real es el Nivel 3: el iPhone conecta y muestra SharePlay.

¿Es un Yamaha con la API YNC (volumen en pantalla y encendido desde standby)?

```sh
# [PC]
curl -s -m 3 -d '<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>' \
  http://<IP_DEL_RECEPTOR>/YamahaRemoteControl/ctrl | head -c 120; echo
```

Esperado si es YNC: empieza con `<YAMAHA_AV rsp="GET" RC="0">`. Si sale vacío o un error: no es YNC
(`AHORA_AV_URL` irá vacío).

### 2.4 Qué nivel te conviene

| Tienes | Instala hasta | Resultado |
|---|---|---|
| Solo PC de la sala + TV + iPhone | **Nivel 1** | SharePlay, posición exacta, portada en alta, letra de LRCLIB |
| + PC principal Linux | **Nivel 2** | Lo mismo, con el servidor en la PC principal (base de lo demás) |
| + receptor AirPlay 1 MFi | **Niveles 3 y 4** | Bocina AirPlay con SharePlay, orbes al ritmo |
| + suscripción a Apple Music y Brave nativo en la PC principal | **Nivel 5** | Letra de Apple palabra por palabra |
| + Wake-on-LAN en la sala y encendido por red en la TV | **Nivel 6** | Todo se enciende al elegir la bocina AirPlay |
| + Nivel 6 funcionando | **Nivel 7** | La sala se apaga sola tras N minutos sin música |
| Sin receptor MFi pero quieres AirPlay | **Nivel 8** (opcional) | AirPlay a la PC → audio a la sala, **sin** SharePlay |

Los niveles se instalan en orden. Cada uno termina con una comprobación; no pases al siguiente sin ella.
El encendido automático (Nivel 6) necesita una ruta AirPlay (Nivel 3 u 8): por Bluetooth no hay forma de avisar a
una sala apagada.

### 2.5 Qué corre dónde según el nivel

| Servicio | Nivel 1 | Niveles 2–8 |
|---|---|---|
| `ahora-bt` | sala | sala |
| kiosco | sala | sala |
| `ahora-suena` | **sala** | **PC principal** (en la sala se desactiva) |
| `ahora-sala-tunnel` | — | PC principal |
| `ahora-av-bridge` | — | PC principal (Nivel 3+) |
| Brave nativo + extensión | — | PC principal (Nivel 5) |
| `ahora-airplay-sala` | — | PC principal (Nivel 8) |

---

## 3. Preparar la PC de la sala (base, obligatorio)

Recomendado: **Linux Mint MATE** (es lo que usa la sala original: X11, LightDM y el apagado automático del
Nivel 7 funcionan sin cambios). Otros escritorios X11 sirven para los Niveles 1–6; el Nivel 7 puede no funcionar
(sección 14).

### 3.1 Sesión X11

El kiosco usa `xset`, `xrandr` y libX11: **no funciona en Wayland**.

- Mint MATE / Cinnamon / Xfce: ya es X11.
- Ubuntu con GNOME: en `/etc/gdm3/custom.conf`, sección `[daemon]`, poner `WaylandEnable=false` (ver 3.2).
- Arch: instala un escritorio X11 (p. ej. `sudo pacman -S mate lightdm lightdm-gtk-greeter` y
  `sudo systemctl enable lightdm`).

Comprobar (en una terminal abierta en el escritorio de la sala, no por SSH):

```sh
# [SALA]
echo $XDG_SESSION_TYPE
```

Esperado: `x11`.

### 3.2 Inicio de sesión automático

Sin esto, tras encender la sala la TV se queda en la pantalla de inicio de sesión.

**LightDM** (Mint, Arch con LightDM):

```sh
# [SALA]
sudo mkdir -p /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\n' "$USER" | \
  sudo tee /etc/lightdm/lightdm.conf.d/70-ahora-autologin.conf
sudo groupadd -f autologin && sudo gpasswd -a "$USER" autologin   # Arch lo exige; en Mint no estorba
```

**GDM** (Ubuntu GNOME): editar `/etc/gdm3/custom.conf` y dejar en `[daemon]`:

```
WaylandEnable=false
AutomaticLoginEnable=true
AutomaticLogin=<USUARIO_SALA>
```

Comprobar: reinicia la sala (`sudo reboot`). Esperado: entra sola al escritorio, sin pedir contraseña.

### 3.3 Que la pantalla no se apague ni se bloquee

El kiosco ya ejecuta `xset s off -dpms`, pero el protector de pantalla del escritorio puede bloquear la sesión.
En MATE:

```sh
# [SALA] (MATE; en otros escritorios: Configuración → Energía / Protector de pantalla → nunca)
gsettings set org.mate.screensaver idle-activation-enabled false
gsettings set org.mate.screensaver lock-enabled false
gsettings set org.mate.power-manager sleep-display-ac 0
gsettings set org.mate.power-manager sleep-computer-ac 0
```

Comprobar: `gsettings get org.mate.screensaver lock-enabled` → `false`.

### 3.4 Paquetes de la sala

```sh
# [SALA] Debian / Ubuntu / Mint
sudo apt update
sudo apt install -y git python3 python3-dbus python3-gi bluez rfkill libspa-0.2-bluetooth \
  pipewire-pulse wireplumber pulseaudio-utils curl x11-xserver-utils flatpak ffmpeg ethtool openssh-server
sudo systemctl enable --now bluetooth ssh
```

```sh
# [SALA] Arch
sudo pacman -S --needed git python python-dbus python-gobject bluez bluez-utils pipewire pipewire-pulse \
  pipewire-audio wireplumber libpulse curl xorg-xrandr xorg-xset flatpak ffmpeg ethtool openssh util-linux
sudo systemctl enable --now bluetooth sshd
```

Brave como Flatpak **de usuario** (el kiosco lo lanza con `flatpak run --user` y lo busca por la ruta interna
`/app/brave/brave`; no sirve el Brave nativo para el kiosco):

```sh
# [SALA]
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub com.brave.Browser
```

Comprobar:

```sh
# [SALA]
python3 -c 'import dbus, gi; print("ok")'
command -v pacat xrandr xset flock curl flatpak
flatpak list --user --app | grep -c com.brave.Browser
systemctl is-active bluetooth
```

Esperado: `ok`; seis rutas; `1`; `active`.

### 3.5 Bluetooth desbloqueado

```sh
# [SALA]
rfkill list bluetooth
```

Esperado: `Soft blocked: no` y `Hard blocked: no`. Si dice `Soft blocked: yes`: `sudo rfkill unblock bluetooth`
(el servicio `ahora-bt` también lo intenta al arrancar).

### 3.6 Audio por HDMI

El audio del Bluetooth y de AirPlay sale por la salida **por defecto** de PipeWire; tiene que ser la HDMI.

```sh
# [SALA] (LC_ALL=C: si el sistema está en español, la salida de pactl cambia)
LC_ALL=C pactl list short sinks
LC_ALL=C pactl info | grep 'Default Sink'
```

Si la salida por defecto no es la que contiene `hdmi`:

```sh
# [SALA]
pactl set-default-sink <NOMBRE_DEL_SINK_HDMI>
```

Comprobar: `LC_ALL=C pactl info | grep 'Default Sink'` muestra el sink con `hdmi`.

### 3.7 Entradas de la TV y del receptor

«Ahora suena» **no cambia** las entradas HDMI (decisión de diseño). Deja la TV (o el receptor) en la entrada
donde está conectada la sala. Si la sala va al receptor y este a la TV, activa en el receptor «Standby Through»
(o equivalente) para que la imagen pase con el receptor en reposo.

---

## 4. Nivel 1: todo en la PC de la sala, por Bluetooth

Resultado: el iPhone se conecta por Bluetooth a «Sala TV», suena por la TV y la pantalla muestra portada y letra.
SharePlay funciona. No necesita PC principal, SSH, receptor ni cambios de código.

Requisitos: sección 3 completa.

### 4.1 Clonar los repos (ruta obligatoria)

Las unidades systemd tienen la ruta `~/Projects/ahora-suena` escrita (`%h/Projects/ahora-suena`). Clona
**exactamente** ahí. Si quieres el repo en otro lugar, deja un enlace: `ln -s <RUTA_REAL> ~/Projects/ahora-suena`.

```sh
# [SALA]
mkdir -p ~/Projects
git clone <URL_REPO_AHORA_SUENA> ~/Projects/ahora-suena
git clone <URL_REPO_APPLEMUSIC_PUENTE> ~/Projects/applemusic-puente
```

`applemusic-puente` es necesario para la portada: por Bluetooth el iPhone no manda imagen; la portada sale del
catálogo de Apple (token público del reproductor web, no usa tu Apple ID).

Comprobar:

```sh
# [SALA]
ls ~/Projects/ahora-suena/ahora_suena.py ~/Projects/applemusic-puente/applemusic-motion.py
cd ~/Projects/ahora-suena && python3 -m unittest discover -s tests 2>&1 | tail -1
```

Esperado: las dos rutas y `OK`.

### 4.2 Scripts de la sala

```sh
# [SALA]
mkdir -p ~/.local/bin ~/.config/autostart ~/.config/systemd/user
cd ~/Projects/ahora-suena
cp sala/ahora-bt sala/ahora-sala-kiosk sala/ahora-sala-play sala/ahora-hide-pointer ~/.local/bin/
chmod +x ~/.local/bin/ahora-bt ~/.local/bin/ahora-sala-kiosk ~/.local/bin/ahora-sala-play ~/.local/bin/ahora-hide-pointer
cp sala/ahora-sala-kiosk.desktop ~/.config/autostart/
cp sala/ahora-bt.service ~/.config/systemd/user/
systemctl --user daemon-reload
```

(`chmod +x` es necesario: `ahora-sala-kiosk` no tiene permiso de ejecución en el repo.)

Comprobar: `ls -l ~/.local/bin/ahora-*` muestra cuatro archivos con `x`.

### 4.3 Resolución de la TV

El kiosco pone 1920x1080 a 60 Hz si no se le dice otra cosa (con HDMI 1.4, 4K solo llega a 30 Hz y las animaciones
van a saltos). Para otra resolución, crea `~/.config/ahora-sala.env` (sintaxis de `sh`):

```sh
# [SALA] solo si NO quieres 1080p60
printf 'AHORA_MODE=%s\nAHORA_RATE=%s\n' 1920x1080 60 > ~/.config/ahora-sala.env
```

### 4.4 Configuración (`ahora.env`)

`ahora.env` tiene los valores de tu casa; no se sube al repo. `ahora.env.example` trae todas las variables con
comentarios, como referencia. Reglas del archivo (lo lee systemd): una variable por línea `NOMBRE=valor`, sin
comentarios al final de la línea, sin `~` ni `$HOME` en los valores.

```sh
# [SALA] reemplaza <CODIGO_PAIS> antes de ejecutar
cat > ~/Projects/ahora-suena/ahora.env <<'EOF'
AHORA_STOREFRONT=<CODIGO_PAIS>
AHORA_PANTALLA_BOCINA=Sala TV
AHORA_OFFSET_BT=-0.2
AHORA_AV_URL=
AHORA_DESPERTAR=0
AHORA_SALA_APAGAR_MIN=0
EOF
chmod 600 ~/Projects/ahora-suena/ahora.env
```

Comprobar: `grep -n '[<>]' ~/Projects/ahora-suena/ahora.env` no imprime nada (no quedan marcadores).

### 4.5 Activar los servicios

```sh
# [SALA]
systemctl --user link "$HOME/Projects/ahora-suena/ahora-suena.service"
systemctl --user enable --now ahora-bt ahora-suena
```

Comprobar:

```sh
# [SALA]
systemctl --user is-active ahora-bt ahora-suena
curl -s 127.0.0.1:8790/bt; echo
curl -s 127.0.0.1:8780/status | head -c 80; echo
journalctl --user -u ahora-suena -n 5 --no-pager
```

Esperado: `active` dos veces; un JSON que empieza con `{"connected": false`; un JSON que empieza con
`{"active": false`; en el registro, `applemusic-puente: ok` y `ahora-suena en http://127.0.0.1:8780/`.

### 4.6 Emparejar el iPhone

```sh
# [SALA]
~/.local/bin/ahora-bt pair 300
```

Esperado: `Modo emparejar abierto 300 s. En el iPhone: Ajustes → Bluetooth → «Sala TV».`

En el iPhone, dentro de esos 5 minutos:

1. Ajustes → Bluetooth → tocar **«Sala TV»**.
2. Tocar la (i) junto a «Sala TV» → **Tipo de dispositivo → Bocina** (o «Altavoz»). Sin esto el iPhone **no
   ofrece SharePlay**.

Fuera de la ventana de emparejamiento la sala rechaza dispositivos nuevos; el iPhone ya emparejado se reconecta solo.

### 4.7 Arrancar el kiosco

Cierra la sesión de la sala y vuelve a entrar (o reinicia la sala). El kiosco arranca solo con la sesión.

Comprobar:

```sh
# [SALA]
pgrep -f "[a]hora-sala-kiosk" >/dev/null && echo kiosco-ok
pgrep -f "[/]app/brave/brave .*ahora-kiosk" >/dev/null && echo brave-ok
DISPLAY=:0 xrandr | grep '\*'
```

Esperado: `kiosco-ok`, `brave-ok` y una línea con la resolución elegida marcada con `*` (por defecto
`1920x1080` y `60.00*`). La TV muestra la pantalla de espera («En el iPhone: … Sala TV …»).

### 4.8 Comprobación del Nivel 1

1. En el iPhone, Centro de Control → salida de audio → «Sala TV». Reproduce una canción en Apple Music.
2. Ejecuta:

```sh
# [SALA]
curl -s 127.0.0.1:8780/status | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["active"], s["source"], s["title"], s["has_cover"])'
```

Esperado: `True bt <título de la canción> True` (la portada puede tardar unos segundos).
3. En la TV: portada, título y letra avanzando con la canción. Si la letra va adelantada o atrasada, ver 12.1.
4. En el iPhone aparece el botón de SharePlay en la pantalla de reproducción.

---

## 5. Nivel 2: el servidor pasa a la PC principal

Por qué: la letra de Apple (Nivel 5) necesita que el servidor corra en la **misma** PC que Brave con la extensión,
y el puente (Nivel 3) le pasa la posición al servidor por `127.0.0.1:8791`. La sala sigue con el Bluetooth y el
kiosco; un túnel SSH une las dos PCs:

- `-R 8780`: la sala abre `127.0.0.1:8780` y llega al servidor de la PC.
- `-L 8790`: la PC lee `127.0.0.1:8790/bt` y llega al Bluetooth de la sala.

### 5.1 Paquetes de la PC principal

```sh
# [PC] Debian / Ubuntu / Mint
sudo apt update
sudo apt install -y git python3 openssh-client ffmpeg avahi-daemon avahi-utils curl netcat-openbsd
sudo systemctl enable --now avahi-daemon
```

```sh
# [PC] Arch
sudo pacman -S --needed git python openssh ffmpeg avahi nss-mdns curl openbsd-netcat
sudo systemctl enable --now avahi-daemon
```

Comprobar:

```sh
# [PC]
python3 -c 'import sys; print(sys.version_info >= (3, 8))'
command -v busctl avahi-browse avahi-publish-service ffmpeg ssh
systemctl is-active avahi-daemon
ss -ltn | grep -E ':(5200|8780|8790|8791)\b'
```

Esperado: `True`; cinco rutas; `active`; la última línea **sin salida** (esos puertos tienen que estar libres).

### 5.2 Clonar los repos en la PC

```sh
# [PC]
mkdir -p ~/Projects
git clone <URL_REPO_AHORA_SUENA> ~/Projects/ahora-suena
git clone <URL_REPO_APPLEMUSIC_PUENTE> ~/Projects/applemusic-puente
cd ~/Projects/ahora-suena && python3 -m unittest discover -s tests 2>&1 | tail -1
```

Esperado: `OK`. La ruta `~/Projects/ahora-suena` es obligatoria (ver 4.1 para usar otra con un enlace).

### 5.3 IP fija de la sala

En el router, reserva una IP (DHCP) para la MAC **de cable** de la sala. Desde aquí, `<IP_DE_LA_SALA>` es esa IP.

### 5.4 SSH de la PC a la sala, con llave y sin contraseña

Si la sala tiene firewall activo, permite SSH desde la PC:

```sh
# [SALA] solo si `sudo ufw status` dice «Status: active»
sudo ufw allow from <IP_PC_PRINCIPAL> to any port 22 proto tcp
```

En la PC:

```sh
# [PC]
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519_sala
ssh-copy-id -i ~/.ssh/id_ed25519_sala.pub <USUARIO_SALA>@<IP_DE_LA_SALA>
touch ~/.ssh/config && chmod 600 ~/.ssh/config
cat >> ~/.ssh/config <<'EOF'

Host sala
    HostName <IP_DE_LA_SALA>
    User <USUARIO_SALA>
    IdentityFile ~/.ssh/id_ed25519_sala
    IdentitiesOnly yes
EOF
ssh -F ~/.ssh/config sala true     # la primera vez: escribe «yes» para aceptar la huella
```

(Reemplaza los marcadores dentro del bloque `cat` antes de ejecutarlo. El alias `sala` es el valor de
`AHORA_SALA_HOST`; si ya usas ese nombre para otra cosa, elige otro y ponlo igual en los dos sitios.)

Comprobar (sin contraseña y sin preguntas, como lo harán los servicios):

```sh
# [PC]
ssh -F "$HOME/.ssh/config" -o BatchMode=yes sala echo ok
```

Esperado: `ok`. Si sale `Host key verification failed` o `Permission denied`, repite los pasos de arriba.

### 5.5 Desactivar el servidor en la sala

Si venías del Nivel 1, el servidor de la sala ocupa el puerto 8780 y el túnel no podría abrirlo.

```sh
# [SALA]
systemctl --user disable --now ahora-suena
```

Comprobar: `systemctl --user is-active ahora-suena` → `inactive`. `ahora-bt` sigue activo.

### 5.6 `ahora.env` de la PC

`AHORA_SSH_CONFIG` tiene que ser una ruta **absoluta** (systemd no expande `~`), por eso se escribe con `echo`:

```sh
# [PC] reemplaza <CODIGO_PAIS> antes de ejecutar
cat > ~/Projects/ahora-suena/ahora.env <<'EOF'
AHORA_STOREFRONT=<CODIGO_PAIS>
AHORA_PANTALLA_BOCINA=Sala TV
AHORA_SALA_HOST=sala
AHORA_OFFSET_BT=-0.2
AHORA_AV_URL=
AHORA_DESPERTAR=0
AHORA_SALA_APAGAR_MIN=0
EOF
echo "AHORA_SSH_CONFIG=$HOME/.ssh/config" >> ~/Projects/ahora-suena/ahora.env
chmod 600 ~/Projects/ahora-suena/ahora.env
```

Comprobar:

```sh
# [PC]
grep -n '[<>~]' ~/Projects/ahora-suena/ahora.env
grep '^AHORA_SSH_CONFIG=/' ~/Projects/ahora-suena/ahora.env
```

Esperado: la primera sin salida; la segunda muestra `AHORA_SSH_CONFIG=/home/<USUARIO>/.ssh/config`.

### 5.7 Activar los servicios de la PC

```sh
# [PC]
cd ~/Projects/ahora-suena
systemctl --user link "$PWD/ahora-suena.service" "$PWD/ahora-sala-tunnel.service"
systemctl --user enable --now ahora-suena ahora-sala-tunnel
```

Opcional: los servicios de usuario arrancan al iniciar sesión. Si la PC principal a veces está encendida **sin**
sesión iniciada y quieres que el servidor y el puente funcionen igual:

```sh
# [PC]
sudo loginctl enable-linger "$USER"
loginctl show-user "$USER" -p Linger      # esperado: Linger=yes
```

(La letra de Apple del Nivel 5 necesita igualmente la sesión gráfica con Brave abierto.)

### 5.8 Comprobación del Nivel 2

```sh
# [PC]
systemctl --user is-active ahora-suena ahora-sala-tunnel
curl -s 127.0.0.1:8790/bt | head -c 40; echo
```

```sh
# [SALA]
curl -s 127.0.0.1:8780/status | head -c 40; echo
```

Esperado: `active` dos veces; en la PC, `{"connected": …` (es el Bluetooth de la sala a través del túnel); en la
sala, `{"active": …` (es el servidor de la PC). Reinicia la sesión de la sala para que el kiosco cargue la página
nueva y repite la prueba de 4.8, pero ejecutando el `curl` de `/status` en la **PC**: esperado `True bt …`.

---

## 6. Nivel 3: puente AirPlay hacia el receptor (SharePlay)

Resultado: en el iPhone aparece una bocina AirPlay nueva (`<NOMBRE_BOCINA_PUENTE>`). Al elegirla, el audio va al
receptor sin pasar por la sala, con SharePlay, y la pantalla tiene la posición exacta.

Requisitos: Nivel 2; receptor AirPlay 1 MFi (2.3); red según C7.

Cómo funciona: el puente se anuncia por mDNS copiando los datos del receptor y reenvía todo (RTSP por TCP y tres
canales UDP) al receptor. La autenticación MFi la contesta el propio receptor, por eso el iPhone conserva
SharePlay. Mientras reenvía, lee la canción y la posición, que van sin cifrar en AirPlay 1.

### 6.1 Firewall de la PC principal

El puente abre sus tres canales UDP en **puertos aleatorios** en cada conexión, así que no se puede abrir un puerto
concreto: hay que dejar pasar todo lo que llega de la LAN.

```sh
# [PC] ¿hay firewall activo?
systemctl is-active ufw firewalld 2>/dev/null
```

Si `ufw` está activo:

```sh
# [PC]
sudo ufw allow in on <INTERFAZ_LAN> from <SUBRED_LAN>
sudo ufw status | grep -F '<SUBRED_LAN>'
```

Si `firewalld` está activo:

```sh
# [PC]
sudo firewall-cmd --permanent --zone=trusted --add-source=<SUBRED_LAN>
sudo firewall-cmd --reload
sudo firewall-cmd --zone=trusted --list-sources
```

Esperado: la regla o la subred aparecen en la salida. Si ninguno está activo, no hace falta nada.

### 6.2 IP fija del receptor

Reserva DHCP en el router para la MAC del receptor **y**, si el receptor lo permite, IP fija en su propio menú de
red. En la casa original el receptor perdió el DHCP dos veces (se quedó en `169.254.x.x`, inalcanzable), una de
ellas ya con reserva; con IP fija en el receptor no volvió a pasar. El puente busca la IP por mDNS en cada fallo,
pero una IP `169.254.x.x` no sirve. Si pasa: desenchufa el receptor ~10 s.

### 6.3 Encender «Network Standby» en el receptor

Sin esto, con el receptor en reposo no contesta AirPlay. Yamaha: Setup → Network → **Network Standby: On**. Otras
marcas tienen un ajuste equivalente («Network standby», «Red en espera»).

### 6.4 Variables del puente en `ahora.env`

Edita `~/Projects/ahora-suena/ahora.env` (p. ej. `nano`) y deja estas líneas así (si una no existe, agrégala; si
existe, cambia su valor; no dupliques):

```
AHORA_BRIDGE_NAME=<NOMBRE_BOCINA_PUENTE>
AHORA_PANTALLA_BOCINA=<NOMBRE_BOCINA_PUENTE>
AHORA_AV_MODEL=<MODELO_AM>
AHORA_AV_HOST=<IP_DEL_RECEPTOR>
AHORA_BRIDGE_IFACE=<INTERFAZ_LAN>
AHORA_AV_URL=http://<IP_DEL_RECEPTOR>/YamahaRemoteControl/ctrl
AHORA_OFFSET_AVB=0
AHORA_AV_ESPERA=20
```

- `AHORA_AV_URL`: **solo** si 2.3 confirmó la API YNC de Yamaha. Si no, déjala vacía: `AHORA_AV_URL=`.
- `AHORA_AV_MODEL` es obligatoria si tu receptor no es un Yamaha RX-V477 (es el valor por defecto del código): con
  ella el puente encuentra el receptor por mDNS.
- `AHORA_BRIDGE_IFACE`: el código usa `enp2s0` si no la pones. Con una interfaz que no existe, el puente usa una
  MAC fija genérica para su anuncio (funciona, pero dos puentes en la misma red chocarían).
- Puertos (solo si 5200 u 8791 están ocupados): `AHORA_BRIDGE_PORT` (5200) y `AHORA_BRIDGE_HTTP` (8791; si la
  cambias, pon también `AHORA_BRIDGE_URL=http://127.0.0.1:<PUERTO>/status`).

Comprobar:

```sh
# [PC]
grep -E '^AHORA_(BRIDGE_NAME|PANTALLA_BOCINA|AV_MODEL|AV_HOST|BRIDGE_IFACE|AV_URL)=' ~/Projects/ahora-suena/ahora.env
grep -n '[<>]' ~/Projects/ahora-suena/ahora.env
ip -br link show "$(sed -n 's/^AHORA_BRIDGE_IFACE=//p' ~/Projects/ahora-suena/ahora.env)"
```

Esperado: seis líneas con tus valores; la segunda sin salida; la tercera muestra tu interfaz con `UP`.

### 6.5 Activar el puente

Con el receptor **encendido** (si no aparece por mDNS al arrancar, el puente se anuncia con los datos de un Yamaha
RX-V477 de respaldo, que no sirven para otro modelo):

```sh
# [PC]
cd ~/Projects/ahora-suena
systemctl --user link "$PWD/ahora-av-bridge.service"
systemctl --user enable --now ahora-av-bridge
systemctl --user restart ahora-suena      # para que lea las variables nuevas (no corta nada)
```

Comprobar:

```sh
# [PC]
systemctl --user is-active ahora-av-bridge
journalctl --user -u ahora-av-bridge -n 10 --no-pager
avahi-browse -rtp _raop._tcp | grep '^=' | grep ';IPv4;' | grep ';5200;'
curl -s 127.0.0.1:8791/status | head -c 60; echo
```

Esperado:

- `active`.
- En el registro: `AV en <IP_DEL_RECEPTOR> (mDNS)` y
  `puente «<NOMBRE_BOCINA_PUENTE>» en :5200 → Yamaha <IP_DEL_RECEPTOR>:<puerto>; estado en 127.0.0.1:8791/status`
  (el registro dice «Yamaha» con cualquier marca). Si dice `(ahora.env: no apareció por mDNS)`: el receptor está
  apagado o `AHORA_AV_MODEL` no coincide con su `am=`. Corrígelo y reinicia el puente (no hay música sonando
  todavía, así que es seguro).
- Una línea del anuncio del puente que contiene `"am=<MODELO_AM>"`.
- `{"connected": false, …`.

### 6.6 Comprobación del Nivel 3

1. En el iPhone: Centro de Control → AirPlay → **`<NOMBRE_BOCINA_PUENTE>`** (no el nombre propio del receptor:
   directo al receptor no hay posición exacta ni encendido automático). Reproduce una canción.
2. Ejecuta:

```sh
# [PC]
curl -s 127.0.0.1:8791/status | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["connected"], s["playing"], s.get("title"))'
curl -s 127.0.0.1:8780/status | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["source"], s["title"])'
journalctl --user -u ahora-av-bridge -n 15 --no-pager | grep -E 'SETUP|pista|iPhone conectado'
```

Esperado: `True True <título>`; `avb <título>`; líneas `iPhone conectado desde …`, `SETUP: puertos del Yamaha …`
y `pista: …`.
3. Suena por el receptor, la TV muestra la canción y en el iPhone aparece **SharePlay**.

Si hay `SETUP` pero no suena, o se corta enseguida: es el firewall (6.1). Si el iPhone no ve la bocina: es la red
(C7).

Variante sin PC principal: si la sala queda siempre encendida, el puente puede correr en la sala junto al servidor
del Nivel 1 (el servidor lo busca en `127.0.0.1:8791` de su propia máquina). Se pierde el encendido automático de
la sala. No probado.

---

## 7. Nivel 4: orbes al ritmo

Resultado: con la bocina del puente, el brillo de los orbes del fondo late con la música. Viene activado con el
Nivel 3 (`AHORA_RITMO=1` por defecto). El audio va cifrado y no se abre: el puente mide solo el **tamaño** de cada
paquete, después de reenviarlo (no retrasa el audio). Por Bluetooth o por el Nivel 8 no hay pulso.

Comprobar, con música sonando por el puente:

```sh
# [PC]
curl -s '127.0.0.1:8791/ritmo?desde=0' | head -c 60; echo
curl -s '127.0.0.1:8780/ritmo?desde=0' | head -c 60; echo
```

Esperado: las dos empiezan con `{"ok": true` y traen cuadros en `"f": [[…`. En la TV, los orbes laten.

Encender/apagar sin reiniciar nada (se recuerda): `curl -d off 127.0.0.1:8780/ritmo` / `curl -d on 127.0.0.1:8780/ritmo`.
Apagado de entrada: `AHORA_RITMO=0` en `ahora.env` (lo leen el puente y el servidor). Ajuste fino: 12.2.

---

## 8. Nivel 5: letra de Apple palabra por palabra

Resultado: la letra de Apple (sincronizada por palabra, con duetos y coros) reemplaza a la de LRCLIB.

Requisitos: Nivel 2; suscripción a Apple Music; Brave **nativo** (no Flatpak ni Snap) en la PC principal, abierto
con music.apple.com mientras suena música. Lee 12.5 (cuidar el Apple ID) antes de empezar.

Cómo funciona: el servidor deja un pedido `~/.cache/maclock/applemusic/want/<songId>` cuando la canción lleva ~10 s
sonando; la extensión de Brave lo toma (vía el host de mensajería nativa) y pide la letra con la sesión de la
propia página; el host la guarda en `~/.cache/maclock/applemusic/lyrics/<songId>.ttml`. La sesión nunca sale del
navegador.

### 8.1 Instalar Brave nativo

```sh
# [PC] Debian / Ubuntu / Mint (repositorio oficial de Brave; si cambia, ver brave.com/linux)
sudo apt install -y curl
sudo curl -fsSLo /usr/share/keyrings/brave-browser-archive-keyring.gpg \
  https://brave-browser-apt-release.s3.brave.com/brave-browser-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/brave-browser-archive-keyring.gpg] https://brave-browser-apt-release.s3.brave.com/ stable main" | \
  sudo tee /etc/apt/sources.list.d/brave-browser-release.list
sudo apt update && sudo apt install -y brave-browser
```

```sh
# [PC] Arch (AUR, con el ayudante que uses)
paru -S brave-bin        # o: yay -S brave-bin
```

Comprobar: `command -v brave-browser brave` muestra al menos una ruta que **no** empieza con `/var/lib/flatpak`
ni `/snap`.

### 8.2 Registrar el host de mensajería nativa

```sh
# [PC]
~/Projects/applemusic-puente/instalar.sh            # Brave. Otros: instalar.sh brave-nightly | chromium | chrome
```

Esperado: `host registrado en …/BraveSoftware/Brave-Browser/NativeMessagingHosts → …/applemusic-host.py`.

Comprobar: `cat ~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts/com.maclock.applemusic.json` muestra
`"path"` apuntando a `applemusic-host.py` dentro de `~/Projects/applemusic-puente`.

### 8.3 Cargar la extensión

1. Abre Brave → `brave://extensions`.
2. Activa **Modo desarrollador** (arriba a la derecha).
3. **Cargar descomprimida** → elige la carpeta `~/Projects/applemusic-puente/applemusic-ext`.

Comprobar: la tarjeta «MacLock Apple Music bridge» 1.4 aparece activada y su ID es igual a:

```sh
# [PC]
cat ~/Projects/applemusic-puente/applemusic-ext/id.txt
```

### 8.4 Abrir Apple Music en Brave

1. Abre `https://music.apple.com/` en Brave e inicia sesión con la cuenta con suscripción.
2. Fija la pestaña (clic derecho → Fijar). Brave tiene que quedar **abierto** mientras se escucha música.
3. Opcional, para que se abra solo al iniciar sesión (escritorios que usan `~/.config/autostart`):

```sh
# [PC] usa «brave-browser» (Debian) o «brave» (Arch) en Exec
cat > ~/.config/autostart/ahora-applemusic.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Apple Music (letras para Ahora suena)
Exec=brave-browser https://music.apple.com/
EOF
```

Comprobar (con la pestaña abierta):

```sh
# [PC]
pgrep -af "[a]pplemusic-host.py" | head -1
```

Esperado: una línea con `applemusic-host.py` (la extensión mantiene el host abierto mientras la pestaña existe).

### 8.5 Comprobación del Nivel 5

Reproduce desde el iPhone (por Bluetooth o por el puente) una canción conocida y espera ~30 s.

```sh
# [PC]
ID=$(curl -s 127.0.0.1:8780/status | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"] or "")')
curl -s "127.0.0.1:8780/lyrics?id=$ID" | python3 -c 'import json,sys; j=json.load(sys.stdin); print("apple" if j.get("apple") else "lrclib" if (j.get("synced") or j.get("plain")) else "sin letra", j.get("timing", ""))'
ls -t ~/.cache/maclock/applemusic/lyrics/ | head -3
journalctl --user -u ahora-suena -n 30 --no-pager | grep -i 'letra'
```

Esperado: `apple Word` (o `apple Line` si Apple solo la tiene por líneas); archivos `.ttml` recientes; en el
registro, `letra de Apple: <id> Word`. Algunas canciones no tienen letra en Apple: entonces queda `lrclib`.

Si después de recargar la extensión en `brave://extensions` deja de llegar la letra: recarga también la pestaña de
music.apple.com (la página vieja conserva el script anterior).

---

## 9. Nivel 6: encendido automático (TV, receptor y sala)

Resultado: al elegir en el iPhone la bocina del puente (o la del Nivel 8), se encienden la TV, el receptor y la PC
de la sala; solo lo que esté apagado.

Requisitos: Nivel 3 (o Nivel 8); sala por **cable**; IPs fijas de TV y sala (C8).

| Equipo | ¿Encendido? (cómo lo mira) | Cómo lo enciende |
|---|---|---|
| TV | puerto TCP `AHORA_TV_PORT` abierto (3000 = LG webOS) | Wake-on-LAN a `AHORA_TV_MAC` |
| PC de la sala | puerto TCP 22 (SSH) abierto | Wake-on-LAN a `AHORA_SALA_MAC` (cable) |
| Receptor | API YNC `Power` (solo Yamaha) | `Power On` si está en `Standby` |

### 9.1 Wake-on-LAN en la PC de la sala

1. **BIOS/UEFI** de la sala: activar «Wake on LAN» / «Power On By PCI-E» / «PME Wake up from S5» / «Resume by LAN»
   y **desactivar «ErP» / «EuP»**.
2. En la tarjeta de red. Con NetworkManager (Mint, Ubuntu):

```sh
# [SALA]
nmcli -t -f NAME,DEVICE connection show --active      # anota el NAME de <INTERFAZ_SALA>
sudo nmcli connection modify "<NOMBRE_CONEXION_CABLE>" 802-3-ethernet.wake-on-lan magic
sudo nmcli connection up "<NOMBRE_CONEXION_CABLE>"
```

Sin NetworkManager (persistente, con un archivo `.link` de udev):

```sh
# [SALA]
printf '[Match]\nMACAddress=%s\n\n[Link]\nNamePolicy=kernel database onboard slot path\nMACAddressPolicy=persistent\nWakeOnLan=magic\n' \
  '<MAC_DE_LA_SALA>' | sudo tee /etc/systemd/network/50-ahora-wol.link
sudo reboot      # el archivo .link se aplica al arrancar
```

Comprobar:

```sh
# [SALA]
sudo ethtool <INTERFAZ_SALA> | grep 'Wake-on'
cat /sys/power/mem_sleep
```

Esperado: `Supports Wake-on: …g…` y `Wake-on: g`. Si `mem_sleep` muestra solo `[s2idle]`, la suspensión **no**
despertará por red (pasó en la sala original): la sala debe **apagarse**, no suspenderse (el Nivel 7 la apaga).
Wake-on-LAN no funciona por Wi-Fi.

### 9.2 Encendido por red en la TV

- LG webOS: Ajustes → General → Dispositivos → «Encender por Wi-Fi/LAN» (o «Mobile TV On») activado.
- Otras marcas: buscar «Wake on LAN», «Encender con dispositivo móvil», «Network standby». Muchas TVs solo
  despiertan por cable o con «inicio rápido» activado (no verificado).

Si la TV no es LG, busca un puerto que la TV abra **solo encendida**: prueba con la TV encendida y luego en reposo.

```sh
# [PC] puertos habituales (no verificados): LG 3000/3001, Samsung 8001/8002, Android TV 8008/6466, Roku 8060, Philips 1925
for p in 3000 3001 8001 8002 8008 6466 8060 1925; do nc -z -w1 <IP_DE_LA_TV> $p && echo "abierto: $p"; done
```

El que salga abierto con la TV encendida y cerrado en reposo es tu `<PUERTO_TV>`. La MAC: menú de red de la TV, o
`ip neigh show <IP_DE_LA_TV>` con la TV encendida. Si la TV tiene Wi-Fi y cable, pon las dos MACs separadas por
coma.

### 9.3 Variables en `ahora.env`

Deja estas líneas (agregar o cambiar):

```
AHORA_DESPERTAR=1
AHORA_DESPERTAR_PAUSA=120
AHORA_WOL_BROADCAST=<BROADCAST_LAN>
AHORA_TV_HOST=<IP_DE_LA_TV>
AHORA_TV_MAC=<MAC_DE_LA_TV>
AHORA_TV_PORT=<PUERTO_TV>
AHORA_SALA_IP=<IP_DE_LA_SALA>
AHORA_SALA_MAC=<MAC_DE_LA_SALA>
```

- `AHORA_WOL_BROADCAST`: el broadcast de **tu** LAN, no `255.255.255.255` (con varias interfaces el paquete puede
  salir por la equivocada).
- `AHORA_TV_PORT=3000` para LG. Sin TV con encendido por red: deja `AHORA_TV_HOST=` y `AHORA_TV_MAC=` vacías.
- Sin receptor YNC, el receptor no se enciende por API (algunos se encienden solos al recibir AirPlay con «Network
  Standby»: no verificado).

Aplicar (el encendido corre dentro del puente; reiniciarlo solo **sin** música sonando):

```sh
# [PC]
curl -s 127.0.0.1:8791/status | grep -q '"connected": false' && systemctl --user restart ahora-av-bridge && echo reiniciado
systemctl --user restart ahora-suena
```

Esperado: `reiniciado`. Si no lo imprime, hay una sesión AirPlay activa: espera a que termine.

### 9.4 Comprobación del Nivel 6

```sh
# [PC] con todo encendido: no manda nada, solo mira
cd ~/Projects/ahora-suena && ./ahora_despertar.py --solo-comprobar
```

Esperado: `despertar: origen manual: TV encendida, PC de la sala encendida, AV On` (sin YNC: `AV sin configurar`).

Prueba real:

1. Apaga la TV y el receptor con sus controles. Apaga la sala (`sudo poweroff` en la sala) y espera **30 s** (si
   el paquete llega mientras la sala todavía se está apagando, se pierde).
2. Ejecuta:

```sh
# [PC]
cd ~/Projects/ahora-suena && ./ahora_despertar.py --forzar
```

Esperado (en ~1–40 s): `paquete mágico enviado`, `AV en Standby → Power On`, y luego `TV encendida a los N s`,
`PC de la sala encendida a los N s`. Si dice `PC de la sala: sigue sin contestar tras 90 s (¿WoL activado en la
BIOS y en la tarjeta?)`: revisa 9.1.
3. Prueba de punta a punta: apaga todo otra vez, espera 2 min (antirrebote) y elige `<NOMBRE_BOCINA_PUENTE>` en el
   iPhone. Esperado: suena enseguida por el receptor, y la TV y la página aparecen solas (en la casa original, la
   página en ~27 s tras los ajustes de la sección 13).

```sh
# [PC] registro del encendido
journalctl --user -u ahora-av-bridge --since '10 min ago' --no-pager | grep despertar
```

---

## 10. Nivel 7: apagado automático de la sala

Resultado: si la sala lleva `AHORA_SALA_APAGAR_MIN` minutos encendida sin música, el servidor la apaga. Se vuelve a
encender con el Nivel 6, así que **no** actives este nivel sin el 6 funcionando.

Requisitos: Nivel 6; en la sala, un escritorio que ofrezca `org.gnome.SessionManager` (MATE: probado; GNOME:
probable, no verificado; ver sección 14). El apagado se pide a la sesión gráfica por SSH porque `systemctl poweroff` por SSH pide contraseña.

Prueba previa (no apaga nada, solo pregunta si se puede):

```sh
# [PC]
ssh -F "$HOME/.ssh/config" -o BatchMode=yes sala \
  'export DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus; dbus-send --session --print-reply --dest=org.gnome.SessionManager /org/gnome/SessionManager org.gnome.SessionManager.CanShutdown'
```

Esperado: una respuesta con `boolean true`. Si sale `org.freedesktop.DBus.Error.ServiceUnknown`, tu escritorio no
tiene ese servicio: no actives este nivel. Si sale `UnknownMethod`, el servicio existe pero no contesta esta
pregunta (no verificado): puedes activarlo y comprobarlo con la prueba de abajo.

Activar: en `ahora.env` deja `AHORA_SALA_APAGAR_MIN=10` (minutos; `0` = nunca) y comprueba que también están
`AHORA_SALA_IP`, `AHORA_SALA_HOST` y `AHORA_SSH_CONFIG`. Luego:

```sh
# [PC]
systemctl --user restart ahora-suena
```

Comprobar: deja la sala encendida sin música más de 10 min. Esperado: la sala se apaga y en el registro
`journalctl --user -u ahora-suena --no-pager | grep 'sala:'` aparece `sala: 10 min sin música → apagada`.
Si aparece `sala: no se pudo apagar (…)`, repite la prueba previa.

---

## 11. Nivel 8 (opcional): AirPlay a la PC y audio a la sala por SSH

Resultado: la PC principal aparece en AirPlay con el nombre `AHORA_AIRPLAY_NAME`; el audio va por SSH a la sala y
sale por la TV. **Sin SharePlay** (el iPhone solo lo ofrece con receptores certificados). Útil solo si no hay
receptor MFi y a veces no quieres Bluetooth. Si la sala estaba apagada, el primer intento la despierta pero el
audio se corta: vuelve a elegir la bocina a los ~20–30 s.

Requisitos: Nivel 2; `pulseaudio-utils` (o `libpulse`) en la sala (3.4).

### 11.1 shairport-sync con AirPlay 2, stdout y MPRIS

```sh
# [PC] Arch
sudo pacman -S --needed shairport-sync nqptp
```

```sh
# [PC] Debian / Ubuntu / Mint
sudo apt install -y shairport-sync
```

Comprobar:

```sh
# [PC]
shairport-sync -V
```

Esperado: la línea contiene `AirPlay2`, `stdout`, `mpris` y `soxr`. Si falta alguno (frecuente en Debian/Ubuntu),
compila shairport-sync y nqptp desde el código fuente siguiendo `BUILD.md` de
`https://github.com/mikebrady/shairport-sync` (opciones de `configure`: `--with-airplay-2 --with-stdout
--with-dbus-interface --with-mpris-interface --with-soxr --with-avahi --with-ssl=openssl --with-metadata
--sysconfdir=/etc`). La unidad usa la ruta fija `/usr/bin/shairport-sync`; si quedó en `/usr/local/bin`:

```sh
# [PC] solo si /usr/bin/shairport-sync no existe
[ -e /usr/bin/shairport-sync ] || sudo ln -s /usr/local/bin/shairport-sync /usr/bin/shairport-sync
```

### 11.2 nqptp y el shairport-sync del sistema

```sh
# [PC]
sudo systemctl enable --now nqptp
sudo systemctl disable --now shairport-sync 2>/dev/null; systemctl --user disable --now shairport-sync 2>/dev/null; true
```

Comprobar: `systemctl is-active nqptp` → `active`; `systemctl is-active shairport-sync` → `inactive`. Solo puede
haber **un** nqptp por máquina.

### 11.3 Activar

En `ahora.env` agrega `AHORA_AIRPLAY_NAME=<NOMBRE_DE_LA_PC_EN_AIRPLAY>` y `AHORA_OFFSET=-0.5`. Luego:

```sh
# [PC]
cd ~/Projects/ahora-suena
systemctl --user link "$PWD/ahora-airplay-sala.service"
systemctl --user enable --now ahora-airplay-sala
```

No actives `ahora-airplay1-sala.service` (variante AirPlay 1 clásica compilada a mano; tampoco da SharePlay y no
puede correr a la vez).

### 11.4 Comprobación del Nivel 8

Elige `<NOMBRE_DE_LA_PC_EN_AIRPLAY>` en el iPhone y reproduce algo.

```sh
# [PC]
systemctl --user is-active ahora-airplay-sala
busctl --user get-property org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player PlaybackStatus
curl -s 127.0.0.1:8780/status | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s["source"], s["title"])'
```

```sh
# [SALA]
tail -3 ~/.cache/ahora-sala-play.log
```

Esperado: `active`; `s "Playing"`; `airplay <título>`; en la sala, `conexión nueva`. Suena por la TV sin ruido. Si
suena ruido blanco en un canal, el formato no coincide: no cambies `shairport-sync.conf` del repo (fija S16_LE a
44.1 kHz).

---

## 12. Ajustes finos

### 12.1 Desfase de la letra

Cada ruta tiene su desfase en segundos; se suma a la posición. **Negativo = el audio llega tarde** (la letra se
retrasa para esperarlo).

| Variable | Ruta | Valor inicial |
|---|---|---|
| `AHORA_OFFSET_BT` | Bluetooth a la sala | `-0.2` |
| `AHORA_OFFSET_AVB` | puente al receptor | `0` |
| `AHORA_OFFSET` | AirPlay a la PC (Nivel 8) | `-0.5` |
| `AHORA_OFFSET_AV` | iPhone directo al receptor Yamaha (respaldo, posición estimada) | `-2.0` |

Procedimiento: si la letra se marca **antes** que la voz, baja el valor 0.1 (más negativo); si va **después**,
súbelo 0.1. Después de cada cambio:

```sh
# [PC] (en el Nivel 1: [SALA]) — reiniciar el servidor no corta la música
systemctl --user restart ahora-suena
```

### 12.2 Orbes al ritmo

| Variable | Qué hace | Valor inicial |
|---|---|---|
| `AHORA_RITMO_DESFASE` | segundos extra del pulso; `+` = más tarde | `0` |
| `AHORA_RITMO_FUERZA` | intensidad del pulso; `<1` más suave, `>1` más marcado | `1` |

Se aplican con `systemctl --user restart ahora-suena`. `AHORA_RITMO` (0/1) lo leen el puente y el servidor.

### 12.3 Qué reiniciar después de cambiar `ahora.env`

| Cambiaste | Reinicia | ¿Corta la música? |
|---|---|---|
| `AHORA_OFFSET*`, `AHORA_STOREFRONT`, `AHORA_PANTALLA_BOCINA`, `AHORA_RITMO_DESFASE`, `AHORA_RITMO_FUERZA`, `AHORA_SALA_APAGAR_MIN` | `ahora-suena` | No |
| `AHORA_AV_URL`, `AHORA_RITMO`, `AHORA_SALA_IP` | `ahora-suena` **y** `ahora-av-bridge` | El puente sí, si suena por él |
| `AHORA_BRIDGE_*`, `AHORA_AV_MODEL`, `AHORA_AV_HOST`, `AHORA_AV_ESPERA`, variables de encendido (`AHORA_DESPERTAR*`, `AHORA_TV_*`, `AHORA_SALA_MAC`, `AHORA_WOL_*`) | `ahora-av-bridge` | **Sí**, si suena por el puente |
| `AHORA_SSH_CONFIG`, `AHORA_SALA_HOST` | `ahora-sala-tunnel` y `ahora-suena` (y `ahora-airplay-sala` si lo usas) | El túnel corta la página unos segundos |
| `AHORA_AIRPLAY_NAME`, variables de encendido (si usas el Nivel 8) | `ahora-airplay-sala` | Sí, si suena por esa ruta |

Ante la duda: reiniciar `ahora-suena` nunca corta la música; el puente, solo sin música (12.7).

### 12.4 IPs fijas (lección de la casa original)

- Receptor: reserva DHCP **y** IP fija en el propio receptor (6.2). Si cae a `169.254.x.x`, desenchufarlo ~10 s.
- El receptor puede cambiar su **puerto** AirPlay al reiniciarse: el puente lo toma del mDNS; no hace falta tocar
  nada (`AHORA_AV_RTSP_PORT` es solo el respaldo).
- TV y sala: reserva DHCP; `AHORA_TV_HOST` y `AHORA_SALA_IP` son fijas en `ahora.env`.

### 12.5 Cuidar el Apple ID

La portada y el catálogo usan el token **público** del reproductor web (no tu cuenta). Solo la letra de Apple
(Nivel 5) usa la sesión de tu cuenta, dentro de Brave. Es un uso no oficial (zona gris de los términos de Apple):
úsalo solo en casa, con tu cuenta.

Límites que ya trae el código (no los quites ni los bajes):

- Letra de Apple: una petición por canción tras ~10 s sonando; máximo 3 reintentos (15 s → 60 s → 300 s); en la
  extensión, cola en serie (≥ 4 s entre peticiones) y tope de **40 letras por hora**.
- Catálogo: un solo hilo, ~1 petición por segundo (ráfaga 3); las canciones que se saltan antes de ~3 s no piden
  nada; todo en caché (portadas, videos, letras, «no encontrada» por 7 días).
- Pausa compartida tras errores 401/403/429/5xx: de 1 a 60 min, en `~/.cache/maclock/applemusic/cooldown`.

No borres `cooldown` para «forzar», no corras dos copias del servidor sobre la misma caché, y no uses el Nivel 5
con una cuenta que no sea la tuya. Para ver el estado:

```sh
# [PC]
cat ~/.cache/maclock/applemusic/cooldown 2>/dev/null || echo "sin pausa"
tail -5 ~/.cache/maclock/applemusic/lyrics.log
```

### 12.6 Firewall y puertos

| Puerto | Dónde | Quién lo usa | ¿Abrir a la LAN? |
|---|---|---|---|
| TCP 5200 (`AHORA_BRIDGE_PORT`) | PC | puente (RTSP del iPhone) | Sí |
| UDP aleatorios | PC | puente (audio, control, tiempo; iPhone y receptor) | Sí: regla para toda la `<SUBRED_LAN>` (6.1) |
| UDP 5353 | PC | mDNS (avahi) | Sí |
| TCP 7000, UDP 319/320 y otros | PC | shairport-sync + nqptp (Nivel 8) | Sí (cubierto por la regla de subred) |
| TCP 22 | sala | SSH desde la PC | Solo desde `<IP_PC_PRINCIPAL>` |
| 8780, 8790, 8791 | PC y sala | servidor, Bluetooth, estado del puente | No: solo `127.0.0.1` (van por el túnel) |
| UDP 9 (salida, broadcast) | PC | Wake-on-LAN | No hace falta regla de entrada |

El puente escucha solo en IPv4.

### 12.7 Antes de reiniciar el puente

Reiniciar `ahora-av-bridge` corta la música y SharePlay en curso. Hazlo solo si:

```sh
# [PC]
curl -s 127.0.0.1:8791/status | grep -o '"connected": [a-z]*'
```

dice `"connected": false`.

---

## 13. PC de la sala: arranque rápido (opcional)

Solo importa con el Nivel 6 (cuánto tarda la página en aparecer). Los ajustes de la sala original eran para **su**
hardware (GPU AMD Kaveri): no los copies a ciegas. Mide primero:

```sh
# [SALA]
systemd-analyze
systemd-analyze blame | head -15
systemd-analyze critical-chain
```

| Síntoma | Ajuste | Deshacer |
|---|---|---|
| `ufw.service` tarda varios segundos y la red y el gestor de sesión lo esperan (`systemctl cat ufw` muestra `Before=network-pre.target`) | `sudo cp /usr/lib/systemd/system/ufw.service /etc/systemd/system/ufw.service`, borrar `network-pre.target` de la línea `Before=` de la copia, `sudo systemctl daemon-reload`. Un *drop-in* no sirve: no puede vaciar esa lista | `sudo rm /etc/systemd/system/ufw.service && sudo systemctl daemon-reload` |
| `ModemManager.service` en `blame` y no hay módem | `sudo systemctl disable --now ModemManager` | `sudo systemctl enable --now ModemManager` |
| Tras el inicio automático aparece la pantalla de login, o se apilan ventanas del kiosco: el gestor de sesión arrancó antes que el driver de video | Cargar el driver en el initramfs. Módulo: `lspci -k \| grep -A3 -E 'VGA\|Display'` → «Kernel driver in use». Debian: `echo <MODULO> \| sudo tee -a /etc/initramfs-tools/modules && sudo update-initramfs -u`. Arch: agregarlo a `MODULES=(…)` en `/etc/mkinitcpio.conf` y `sudo mkinitcpio -P` | Quitar la línea y regenerar el initramfs |
| El kernel tarda mucho y `lspci -k` muestra dos módulos candidatos («Kernel modules: radeon, amdgpu») de los que solo se usa uno | `echo 'blacklist <MODULO_QUE_NO_SE_USA>' \| sudo tee /etc/modprobe.d/ahora-no-<MODULO_QUE_NO_SE_USA>.conf && sudo update-initramfs -u` (en la sala original: 32 s → 20.7 s) | `sudo rm /etc/modprobe.d/ahora-no-<MODULO_QUE_NO_SE_USA>.conf && sudo update-initramfs -u` |
| Pantalla de arranque gráfica (splash) y espera de GRUB | `sudo cp /etc/default/grub /etc/default/grub.bak`; quitar `splash` de `GRUB_CMDLINE_LINUX_DEFAULT`; en Ubuntu/Mint agregar `GRUB_RECORDFAIL_TIMEOUT=0`; `sudo update-grub` (Arch: `sudo grub-mkconfig -o /boot/grub/grub.cfg`) | Restaurar `grub.bak` y regenerar |

No vale la pena reducir el tamaño del initramfs (en la sala original ahorraba ~1 s). Resultado en la casa original:
de 48 s a ~27 s desde que el iPhone elige la bocina hasta que se ve la página.

---

## 14. Limitaciones conocidas (valores fijos del código)

| Qué está fijo | Dónde | Cómo adaptarlo sin tocar código |
|---|---|---|
| Ruta del repo `~/Projects/ahora-suena` | todas las unidades `.service` (`%h/Projects/ahora-suena`) | Clonar ahí o enlace simbólico `ln -s <RUTA_REAL> ~/Projects/ahora-suena` |
| `AHORA_SSH_CONFIG` absoluta y obligatoria | `ahora-sala-tunnel.service`, apagado automático | Ruta completa, escrita como en 5.6 |
| Binario `/usr/bin/shairport-sync` | `ahora-airplay-sala.service` | Enlace simbólico (11.1) |
| Interfaz `enp2s0` por defecto | `ahora_av_bridge.py` | `AHORA_BRIDGE_IFACE` |
| Modelo `RX-V477` por defecto y datos de anuncio de respaldo del Yamaha | `ahora_despertar.py`, `ahora_av_bridge.py` | `AHORA_AV_MODEL`; arrancar el puente con el receptor encendido. **Limitación**: si el receptor no aparece al arrancar, se anuncia con datos del Yamaha |
| Solo receptores AirPlay 1 MFi | protocolo | **Limitación**: con AirPlay 2 no hay puente; usar Bluetooth (Nivel 1/2) |
| API YNC solo de Yamaha antiguos (volumen, encendido) | `ahora_suena.py`, `ahora_despertar.py` | `AHORA_AV_URL=` vacío; se pierde el volumen en pantalla y el encendido del receptor por API |
| Comprobación de TV por TCP 3000 (LG) | `ahora_despertar.py` | `AHORA_TV_PORT` (9.2) |
| Nombre Bluetooth «Sala TV» y puerto 8790 | `sala/ahora-bt` | **Limitación** (solo editando el script) |
| URL del kiosco `127.0.0.1:8780`, sin `?fx=1` ni `?ritmo=0` | `sala/ahora-sala-kiosk` | El servidor en el puerto 8780; el ritmo se apaga con `AHORA_RITMO=0` o `POST /ritmo off`. **Limitación** para `?fx=1` |
| Brave Flatpak de usuario en el kiosco | `sala/ahora-sala-kiosk` | Instalarlo así (3.4) |
| Sesión X11 | kiosco, `ahora-hide-pointer` | Sesión «en Xorg» (3.1) |
| Búfer de audio de la sala (`AHORA_PREFILL`, 0.3 s, Nivel 8) | `sala/ahora-sala-play` | **Limitación**: no le llega ninguna variable por SSH; solo editando el script |
| Apagado por `org.gnome.SessionManager` | `ahora_suena.py` | MATE (probado); GNOME y Cinnamon no verificados; Xfce y KDE no. Si no hay: `AHORA_SALA_APAGAR_MIN=0` |
| Host de mensajería nativa solo para navegadores nativos | `applemusic-puente/instalar.sh` | Brave nativo (8.1). **Limitación**: Flatpak/Snap no soportados |
| Letra de Apple solo si el servidor corre en la PC de Brave | intercambio por archivos en `~/.cache/maclock/applemusic` | Nivel 2 |
| Estado del puente solo en `127.0.0.1:8791` | `ahora_av_bridge.py` | El puente en la misma PC que el servidor |
| Puertos UDP aleatorios del puente | `ahora_av_bridge.py` | Regla de firewall para toda la subred (6.1) |
| Puente solo IPv4 | `ahora_av_bridge.py` | Ninguna necesaria (no se observaron fallos) |
| Encendido automático solo por AirPlay | diseño | Por Bluetooth una sala apagada no puede enterarse |
| Wake-on-LAN de la sala solo desde apagada (S5) y por cable | hardware | Apagar en vez de suspender (Nivel 7) |
| Servicios de usuario sin *linger* solo arrancan al iniciar sesión; `After=network-online.target` no tiene efecto en el gestor de usuario | unidades | `loginctl enable-linger` (5.7) |
| Entradas HDMI | diseño | Dejar la TV/receptor en la entrada de la sala (3.7) |

---

## 15. Desinstalar o volver atrás

Haz solo las partes de los niveles que instalaste. Ninguna borra tus datos fuera de estas rutas.

### 15.1 PC principal

```sh
# [PC]
systemctl --user disable --now ahora-airplay-sala ahora-av-bridge ahora-sala-tunnel ahora-suena 2>/dev/null
rm -f ~/.config/systemd/user/ahora-*.service
systemctl --user daemon-reload
rm -f ~/.config/autostart/ahora-applemusic.desktop
rm -rf ~/.cache/ahora-suena
```

- Linger (si lo activaste solo para esto): `sudo loginctl disable-linger "$USER"`.
- Letra de Apple: en `brave://extensions` quitar «MacLock Apple Music bridge»;
  `rm -f ~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts/com.maclock.applemusic.json`;
  caché: `rm -rf ~/.cache/maclock` (**no** si usas MacLock, que comparte esa carpeta).
- Firewall: `sudo ufw status numbered` y `sudo ufw delete <NUMERO_DE_LA_REGLA>`; o
  `sudo firewall-cmd --permanent --zone=trusted --remove-source=<SUBRED_LAN> && sudo firewall-cmd --reload`.
- shairport-sync: si antes usabas el del sistema, `sudo systemctl enable --now shairport-sync`; el enlace de 11.1:
  `sudo rm /usr/bin/shairport-sync` **solo** si es un enlace (`ls -l /usr/bin/shairport-sync` muestra `->`).
- SSH: borrar el bloque `Host sala` de `~/.ssh/config` y `rm ~/.ssh/id_ed25519_sala ~/.ssh/id_ed25519_sala.pub`.
- Repos: `rm -rf ~/Projects/ahora-suena ~/Projects/applemusic-puente`.

Comprobar: `systemctl --user list-unit-files 'ahora*'` → `0 unit files listed.`

### 15.2 PC de la sala

```sh
# [SALA]
systemctl --user disable --now ahora-bt ahora-suena 2>/dev/null
pkill -f "[a]hora-sala-kiosk"; pkill -f "[/]app/brave/brave .*ahora-kiosk"
rm -f ~/.config/systemd/user/ahora-bt.service ~/.config/systemd/user/ahora-suena.service
rm -f ~/.config/autostart/ahora-sala-kiosk.desktop ~/.config/ahora-sala.env
rm -f ~/.local/bin/ahora-bt ~/.local/bin/ahora-sala-kiosk ~/.local/bin/ahora-sala-play ~/.local/bin/ahora-hide-pointer
rm -rf ~/.var/app/com.brave.Browser/ahora-kiosk ~/.cache/ahora-suena ~/.cache/ahora-sala-play.log
systemctl --user daemon-reload
```

- Olvidar el iPhone: `bluetoothctl devices` y `bluetoothctl remove <MAC_DEL_IPHONE>`; en el iPhone, «Sala TV» →
  Omitir dispositivo.
- Brave Flatpak (si no lo usas para otra cosa): `flatpak uninstall --user -y com.brave.Browser`.
- Inicio automático: `sudo rm /etc/lightdm/lightdm.conf.d/70-ahora-autologin.conf` (GDM: quitar las líneas de
  3.2 en `/etc/gdm3/custom.conf`).
- Wake-on-LAN: `sudo nmcli connection modify "<NOMBRE_CONEXION_CABLE>" 802-3-ethernet.wake-on-lan default`, o
  `sudo rm /etc/systemd/network/50-ahora-wol.link`.
- Ajustes de arranque: columna «Deshacer» de la sección 13.
- SSH desde la PC: borrar su llave de `~/.ssh/authorized_keys`; regla de firewall: `sudo ufw delete allow from <IP_PC_PRINCIPAL> to any port 22 proto tcp`.

### 15.3 Volver un nivel atrás

| Para quitar | Haz |
|---|---|
| Nivel 8 | `systemctl --user disable --now ahora-airplay-sala` |
| Nivel 7 | `AHORA_SALA_APAGAR_MIN=0` y reiniciar `ahora-suena` |
| Nivel 6 | `AHORA_DESPERTAR=0` y reiniciar `ahora-av-bridge` (sin música) |
| Nivel 5 | quitar la extensión en Brave (queda LRCLIB) |
| Nivel 4 | `curl -d off 127.0.0.1:8780/ritmo` |
| Nivel 3 | `systemctl --user disable --now ahora-av-bridge` |
| Nivel 2 → 1 | en la PC: `systemctl --user disable --now ahora-sala-tunnel ahora-suena`; en la sala: `systemctl --user enable --now ahora-suena` y reiniciar la sesión |

---

## 16. Referencia rápida

Estado general:

```sh
# [PC]
systemctl --user --no-pager status ahora-suena ahora-av-bridge ahora-sala-tunnel | grep -E '●|Active:'
curl -s 127.0.0.1:8780/status; echo
curl -s 127.0.0.1:8791/status; echo
curl -s 127.0.0.1:8790/bt; echo
journalctl --user -u ahora-suena -u ahora-av-bridge -n 40 --no-pager
```

```sh
# [SALA]
systemctl --user is-active ahora-bt
journalctl --user -u ahora-bt -n 20 --no-pager
```

Pruebas del código (no tocan nada real): `cd ~/Projects/ahora-suena && python3 -m unittest discover -s tests` →
termina en `OK`.

Recargar el kiosco sin reiniciar la sala (por SSH desde la PC o en una terminal de la sala):

```sh
# [SALA]
pkill -f "[a]hora-sala-kiosk"; pkill -f "[/]app/brave/brave .*ahora-kiosk"
DISPLAY=:0 setsid nohup ~/.local/bin/ahora-sala-kiosk >/dev/null 2>&1 &
```

Problemas: [SOLUCION-PROBLEMAS.md](SOLUCION-PROBLEMAS.md).
