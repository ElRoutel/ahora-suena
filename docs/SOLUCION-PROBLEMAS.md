# Solución de problemas de «Ahora suena»

Guía para diagnosticar y arreglar fallos de forma **segura y determinista**, pensada para que la siga un agente de
IA o una persona. Cada problema va así: síntoma → comprobaciones (comandos exactos y qué salida indica cada causa) →
causas en orden de probabilidad → arreglo → verificación → referencia.

- Instalación: [INSTALACION.md](INSTALACION.md). Instalarlo en otra casa: [instalar-en-otra-casa.md](instalar-en-otra-casa.md).
- Arquitectura: [arquitectura.md](arquitectura.md). Bitácora de lo que ya pasó: [../HALLAZGOS.md](../HALLAZGOS.md).
- Las referencias `archivo:línea` corresponden al código del 2026-12-07 (commit `14694e5`). Si no coinciden, busca
  el nombre de la función que va entre paréntesis.
- Las referencias a HALLAZGOS usan el formato `HALLAZGOS › sección › «entrada»`, porque los números de línea
  cambian cuando se agregan entradas.

---


> **Primero: `ahora-doctor`** (en el repo: `./ahora_doctor.py`; instalado: `~/.local/bin/ahora-doctor`). Es de solo
> lectura, revisa la PC, el puente, el receptor, Apple y la sala, y termina cada problema con su síntoma (`→ S03`).
> `ahora-doctor --json` para agentes (código de salida 0/1/2 = ok/avisos/fallas), `--sin-sala` para no entrar por
> SSH. Para reiniciar sin cortar la música: `ahora-doctor esperar-y-reiniciar ahora-av-bridge ahora-suena`
> (sustituye a R02). Las recetas de abajo sirven si el doctor no basta o no está instalado.

## 0. Reglas de seguridad (obligatorias)

1. **Nunca reiniciar ni parar** `ahora-av-bridge`, `ahora-airplay-sala`, `ahora-airplay1-sala` ni `ahora-suena` si
   hay una sesión activa. Comprueba justo antes: `curl -s http://127.0.0.1:8791/status` debe tener
   `"connected": false` y `curl -s http://127.0.0.1:8780/status` debe tener `"active": false`. Si hay música,
   espera con el bucle de la receta [R02](#r02--esperar-a-que-no-haya-música-y-reiniciar-un-servicio).
2. **Ninguna prueba puede parar el puente**, ni siquiera un momento. Ya pasó: un agente lo paró para probar con un
   puente falso y «Sala (Yamaha)» desapareció del iPhone mientras el usuario quería usarla. Las pruebas van en otros
   puertos y con otros nombres, sin tocar los servicios.
3. **No hacer peticiones a Apple a mano.** Nada de `curl` a `*.apple.com` ni a `*.mzstatic.com`, ni ejecutar
   `applemusic-motion.py` a mano, ni crear archivos en `~/.cache/maclock/applemusic/want/`. Respeta la pausa
   compartida: **nunca borres** `~/.cache/maclock/applemusic/cooldown`. Lo único permitido es lo que marca
   `[APPLE]`: dejar que el servidor busque una canción por su camino normal, que ya tiene limitador, una sola vez y
   sin pausa activa.
4. **`pgrep -f` / `pkill -f` con patrón `[x]`** (por ejemplo `'[a]hora-sala-kiosk'`) para que no se encuentren a sí
   mismos. Sin eso, el comando se mata solo y devuelve el código 255 o 144.
5. **El shell remoto de la sala es zsh.** Manda los scripts por stdin a `sh -s` (función `sala` de
   [R01](#r01--preparar-el-shell-variables-y-función-sala)) y **pon las URL entre comillas**: zsh trata `?` y
   `[…]` como comodines y falla con «no matches found». En la PC principal el shell también es zsh.
6. **No escribas IPs, MACs, tokens, nombres de usuario ni rutas `/home/<usuario>` en archivos versionados.** Usa
   marcadores (`<IP_DEL_RECEPTOR>`) o `~`. Los valores reales solo viven en `ahora.env`, que no se sube.
7. **Anota en `HALLAZGOS.md`** cada cosa nueva que descubras, en cuanto la descubras: fecha, qué pasó, causa,
   arreglo y cómo deshacerlo.
8. **Lo que necesita `sudo` no lo ejecutes:** dale al usuario el comando exacto. En esta guía va marcado con
   `[SUDO → USUARIO]`. Lo mismo con las acciones físicas o en el iPhone, la TV o la BIOS: `[FÍSICO → USUARIO]`.
9. **Solo lectura primero.** Empieza siempre por [R00](#r00--diagnóstico-rápido-solo-lectura). No cambies nada hasta
   tener una causa comprobada.

Marcas que se usan en los arreglos:

| Marca | Significado |
|---|---|
| `[SEGURO]` | No corta la música ni toca servicios de audio. |
| `[CORTA LA MÚSICA]` | Solo después de [R02](#r02--esperar-a-que-no-haya-música-y-reiniciar-un-servicio) (sin sesión). |
| `[TV PARPADEA]` | No corta el audio, pero la página de la TV desaparece unos segundos. |
| `[SUDO → USUARIO]` | Dárselo al usuario; no ejecutarlo. |
| `[FÍSICO → USUARIO]` | Acción en el equipo, el iPhone, la TV, el AV o la BIOS. |
| `[APPLE]` | Provoca como mucho una petición a Apple por el camino limitado. Solo sin `cooldown`. |

---

## 1. Mapa rápido

### 1.1 Componentes, puertos y registros

| Máquina | Componente | Unidad / cómo arranca | Puertos | Registro |
|---|---|---|---|---|
| PC principal | Puente AirPlay → Yamaha (`ahora_av_bridge.py`) | `ahora-av-bridge.service` (usuario) | TCP `0.0.0.0:5200` (RTSP), 3 UDP aleatorios por sesión, HTTP `127.0.0.1:8791` (`/status`, `/ritmo?desde=N`) | `journalctl --user -u ahora-av-bridge` |
| PC principal | Anuncio mDNS del puente | proceso hijo `avahi-publish-service` (lo vigila el puente cada 5 s) | UDP 5353 | mismo registro del puente |
| PC principal | Servidor de la pantalla (`ahora_suena.py`) | `ahora-suena.service` | HTTP `127.0.0.1:8780` (`/status`, `/cover`, `/motion`, `/lyrics`, `/ritmo`) | `journalctl --user -u ahora-suena` |
| PC principal | Receptor AirPlay 1 «Routel Desktop» → bocinas de la PC (shairport clásico → pacat; no despierta la sala) | `ahora-airplay-sala.service` (`ahora-airplay1-sala.service` sí va a la sala; no pueden correr las dos a la vez) | TCP 5000 (AirPlay 1); la sala por AirPlay 2: TCP 7000, nqptp UDP 319/320 | `journalctl --user -u ahora-airplay-sala` |
| PC principal | Túnel SSH a la sala | `ahora-sala-tunnel.service` | `-R 8780` (la sala ve el servidor), `-L 127.0.0.1:8790` (la PC ve el Bluetooth de la sala) | `journalctl --user -u ahora-sala-tunnel` |
| PC principal | Encendido automático (`ahora_despertar.py`) | lo llaman el puente y shairport (`-B`); a mano con `--solo-comprobar` | WoL UDP 9 (broadcast), TCP 3000 (TV), TCP 22 (sala), YNC HTTP (AV) | líneas `despertar:` en el registro del puente y de shairport |
| PC principal | Host de la extensión de Apple Music (`applemusic-host.py`) | lo arranca Brave mientras la extensión está conectada | — | `~/.cache/maclock/applemusic/lyrics.log` |
| PC principal | avahi-daemon | servicio del sistema | UDP 5353 | `journalctl -u avahi-daemon` |
| Sala | sshd | sistema | TCP 22 | — |
| Sala | Bocina Bluetooth «Sala TV» (`ahora-bt`) | `ahora-bt.service` (usuario) | HTTP `127.0.0.1:8790/bt` | `journalctl --user -u ahora-bt` |
| Sala | Kiosco (`ahora-sala-kiosk`: bucle `sh` + Brave Flatpak) | autoarranque `~/.config/autostart/ahora-sala-kiosk.desktop`; candado `$XDG_RUNTIME_DIR/ahora-sala-kiosk.lock` | — | `~/.xsession-errors` |
| Sala | Reproductor de la ruta shairport (`ahora-sala-play`) | lo lanza el SSH de `ahora-airplay1-sala` | — | `~/.cache/ahora-sala-play.log` (cuenta los vaciados del búfer) |
| Yamaha | AirPlay 1 (MFi) y API YNC | — | RTSP en el puerto que anuncia por mDNS (1024, 1026…; **cambia al reiniciarse**); YNC `http://<IP_DEL_RECEPTOR>/YamahaRemoteControl/ctrl` | — |
| TV LG | API webOS | — | TCP 3000 abierto = encendida | — |

### 1.2 Archivos de estado

| Archivo | Qué es | ¿Se puede borrar? |
|---|---|---|
| `~/.cache/ahora-suena/<id>.am.json` | canción de Apple elegida para la pista `<id>` (`song_id`, `album_id`, `duration`, `explicit`; `nf_at` = no encontrada) | Solo la de una canción mal identificada ([S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas)) `[APPLE]` |
| `~/.cache/ahora-suena/<id>.pict` | portada que mandó el iPhone (solo por la ruta shairport) | sí |
| `~/.cache/ahora-suena/ritmo-apagado` | si existe, los orbes no laten | se quita con `curl -s -d on http://127.0.0.1:8780/ritmo` |
| `~/.cache/maclock/applemusic/cooldown` | pausa compartida con Apple (`until`, `level`, `status`, `source`) | **NO** |
| `~/.cache/maclock/applemusic/ratelimit` | cubeta compartida (~1 petición/s) | **NO** |
| `~/.cache/maclock/applemusic/lyrics/<songId>.ttml` / `.none` | letra de Apple / «Apple no tiene letra» (vale 7 días) | `.ttml` no; `.none` solo si el usuario lo pide |
| `~/.cache/maclock/applemusic/want/<songId>` | pedido de letra pendiente; el host lo recoge y lo borra en < 1 s | **no crear a mano** |
| `~/.cache/maclock/applemusic/lyrics.log` | pedidos y errores de letras | solo lectura |
| `~/.cache/maclock/canvas/am-index.json` | índice título\|artista → canción (compartido con MacLock) | solo la entrada de una canción mal identificada |
| `~/.cache/maclock/canvas/am-<album>-cover.jpg`, `.mp4`, `.video-fail` | portada, portada animada, fallo de video (1 día) | `.video-fail` sí `[APPLE]` |
| `$XDG_RUNTIME_DIR/ahora-despertar.json` | antirrebote del encendido (`t` = hora del último) | sí, pero mejor usar `--forzar` |
| sala: `~/.config/ahora-sala.env` | `AHORA_MODE` / `AHORA_RATE` (resolución del kiosco) | — |
| sala: `~/.var/app/com.brave.Browser/ahora-kiosk/` | perfil de Brave del kiosco | no hace falta: el kiosco limpia las sesiones solo |

### 1.3 Diagnóstico de una línea por componente

Antes, carga [R01](#r01--preparar-el-shell-variables-y-función-sala). Cada comando es de solo lectura.

| Componente | Comando | Salida sana |
|---|---|---|
| Servicios PC | `systemctl --user is-active ahora-av-bridge ahora-suena ahora-airplay-sala ahora-sala-tunnel` | cuatro líneas `active` |
| Puente | `curl -s --max-time 2 http://127.0.0.1:8791/status \| jq -c '{connected,playing,pos,duration,title}'` | sin música `{"connected":false,"playing":false,"pos":null,"duration":0,"title":null}`; con música `connected:true`, `playing:true` y `pos` que avanza |
| Servidor | `curl -s --max-time 2 http://127.0.0.1:8780/status \| jq -c '{active,paused,source,title,lyrics_v,cover_src,ritmo}'` | con música por el puente: `active:true`, `source:"avb"`, `lyrics_v:2`, `cover_src:"apple-<album>"`, `ritmo:{"fuerza":1}` |
| Túnel | `curl -s --max-time 3 http://127.0.0.1:8790/bt \| jq -c '{connected,status}'` | cualquier JSON (p. ej. `{"connected":false,"status":"stopped"}`) = túnel arriba; vacío = túnel caído |
| Anuncio mDNS | `pgrep -fc '[a]vahi-publish-service .*_raop._tcp 5200'` | `1` |
| Receptor por mDNS | receta [R06](#r06--ver-la-ip-y-el-puerto-del-receptor-por-mdns) | una línea `RX-V477…  puerto <N>  ip-ok` (no `LINK-LOCAL`) |
| Encendido | `./ahora_despertar.py --solo-comprobar --json \| tail -n 1` | `{"tv": true, "sala": true, "av": true, "av_power": "On"}` con todo encendido |
| Apple | `ls ~/.cache/maclock/applemusic/cooldown 2>/dev/null \|\| echo sin cooldown` | `sin cooldown` |
| Extensión | `pgrep -fc '[a]pplemusic-host'` | `1` (Brave abierto con la extensión) |
| Sala: kiosco | `sala <<'EOF'` … `pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk'` … `EOF` | `1` (una sola copia del bucle) |
| Sala: Brave | `pgrep -fc '[/]app/brave/brave .*--kiosk'` (en la sala) | `1` |
| Sala: página | `curl -s -o /dev/null -w '%{http_code}' --max-time 3 'http://127.0.0.1:8780/'` (en la sala) | `200` |
| Sala: modo | `DISPLAY=:0 xrandr \| grep '\*'` (en la sala) | `1920x1080 … 60.00*` |
| Sala: audio | `LC_ALL=C pactl info \| grep 'Default Sink'` (en la sala) | `…hdmi-stereo` |
| Sala: Bluetooth | `systemctl --user is-active ahora-bt` (en la sala) | `active` |

---

## 2. Índice de síntomas

| Id | Síntoma | Primera comprobación |
|---|---|---|
| [S01](#s01--sala-yamaha-no-aparece-en-el-iphone) | «Sala (Yamaha)» no aparece en el iPhone | `systemctl --user is-active ahora-av-bridge` |
| [S02](#s02--el-iphone-conecta-a-sala-yamaha-pero-no-suena) | El iPhone conecta a «Sala (Yamaha)» pero no suena | registro del puente |
| [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) | El receptor perdió la IP (169.254) o cambió de puerto | [R06](#r06--ver-la-ip-y-el-puerto-del-receptor-por-mdns) |
| [S04](#s04--se-corta-el-audio-o-se-cae-shareplay) | Se corta el audio o se cae SharePlay | registro del puente: `conexión cerrada` / `TEARDOWN` |
| [S05](#s05--ruta-airplay-a-la-pc-shairport-no-suena-suena-ruido-o-se-corta) | Ruta AirPlay a la PC (shairport): no suena, ruido o cortes | `~/.cache/ahora-sala-play.log` en la sala |
| [S06](#s06--bluetooth-sala-tv-no-aparece-no-conecta-o-no-da-shareplay) | Bluetooth «Sala TV»: no aparece, no conecta o sin SharePlay | `systemctl --user is-active ahora-bt` en la sala |
| [S07](#s07--la-letra-va-desfasada) | La letra va desfasada | `/status` → `source` |
| [S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas) | Letra equivocada, de otra versión o solo por líneas | `.am.json` contra la duración del puente |
| [S09](#s09--los-lados-del-dueto-salen-mal) | Los lados del dueto salen mal | `/lyrics` → `agent` / `side` |
| [S10](#s10--portada-o-portada-animada-mal-o-de-caché-vieja) | Portada o portada animada mal o de caché vieja | `/status` → `cover_src`, `motion` |
| [S11](#s11--los-orbes-no-laten) | Los orbes no laten | `/status` → `ritmo` |
| [S12](#s12--la-tv-la-pc-de-la-sala-o-el-av-no-encienden) | La TV, la PC de la sala o el AV no encienden | `./ahora_despertar.py --solo-comprobar` |
| [S13](#s13--la-sala-tarda-en-arrancar-pide-login-o-abre-varias-ventanas) | La sala tarda en arrancar, pide login o abre varias ventanas o bucles | `systemd-analyze` y conteo de bucles en la sala |
| [S14](#s14--animación-a-tirones-o-resolución-en-4k30) | Animación a tirones o resolución en 4K30 | `xrandr` en la sala |
| [S15](#s15--ventilador-ruidoso-o-cpu-alto-en-la-sala) | Ventilador ruidoso o CPU alto en la sala | [R04](#r04--medir-el-cpu-de-la-sala) |
| [S16](#s16--la-sala-no-se-apaga-sola) | La sala no se apaga sola | `journalctl --user -u ahora-suena \| grep 'sala:'` |
| [S17](#s17--el-título-sale-con-entidades-amp) | El título sale con entidades (`&amp;`) | `/status` → `source`, `title` |
| [S18](#s18--el-anuncio-mdns-se-cayó) | El anuncio mDNS se cayó | `pgrep -fc '[a]vahi-publish-service .*_raop._tcp 5200'` |
| [S19](#s19--apple-en-pausa-cooldown-o-extensión-desconectada) | Apple en pausa (cooldown) o extensión desconectada | archivo `cooldown`, `pgrep -fc '[a]pplemusic-host'` |
| [S20](#s20--el-túnel-a-la-sala-está-caído) | El túnel a la sala está caído | `curl -s http://127.0.0.1:8790/bt` |
| [S21](#s21--la-tv-muestra-la-pantalla-de-espera-aunque-suena-música) | La TV muestra la pantalla de espera aunque suena música | `/status` → `active` |
| [S22](#s22--cambié-el-código-y-no-se-nota) | Cambié el código y no se nota | [R08](#r08--comprobar-que-cada-servicio-corre-el-código-actual) |
| [S23](#s23--la-tv-no-se-pone-en-la-entrada-de-la-sala) | La TV no se pone en la entrada de la sala | `ahora_tv.py estado` |

---

## 3. Síntomas

### S01 — «Sala (Yamaha)» no aparece en el iPhone

**Síntoma.** En el iPhone (Centro de control → AirPlay) no sale «Sala (Yamaha)», o sale y desaparece.

**Comprobaciones.**

```sh
systemctl --user is-active ahora-av-bridge
journalctl --user -u ahora-av-bridge -n 30 --no-pager -o cat
pgrep -fc '[a]vahi-publish-service .*_raop._tcp 5200'
systemctl is-active avahi-daemon
timeout 10 avahi-browse -rtp _raop._tcp | awk -F';' '$1=="=" && $3=="IPv4" && $9==5200 {print "puente anunciado"}' | sort -u
ss -ltnp | grep -E ':5200\b'
```

| Salida | Causa |
|---|---|
| `inactive` o `failed` | El puente está parado. Una prueba lo paró o se cayó al arrancar. |
| `active`, `pgrep` = `0` o `avahi-browse` no imprime nada | El anuncio mDNS se cayó → [S18](#s18--el-anuncio-mdns-se-cayó) |
| `avahi-daemon` ≠ `active` | avahi del sistema caído → [S18](#s18--el-anuncio-mdns-se-cayó) |
| El registro dice `Address already in use` o `ss` muestra otro proceso en :5200 | Otro programa (p. ej. un puente de prueba) ocupa el 5200 |
| Todo sano en la PC | Problema de red del iPhone: otra red o red de invitados, aislamiento de clientes en el AP, o la PC principal suspendida |

**Causas probables (en orden).** 1) Puente parado por una prueba. 2) Anuncio mDNS caído. 3) Puerto 5200 ocupado.
4) El iPhone está en otra red o hay aislamiento de clientes. 5) La PC principal está suspendida o sin red.

**Arreglo.**

- Puente parado: `systemctl --user start ahora-av-bridge` `[SEGURO]`. Si está parado no puede haber sesión, pero
  comprueba igual con `curl -s http://127.0.0.1:8791/status` (debe fallar o dar `connected:false`).
- Puerto ocupado por un proceso de prueba: identifícalo con `ss -ltnp | grep -E ':5200\b'` y pide permiso al usuario
  antes de matarlo. Después arranca el puente.
- Red del iPhone: `[FÍSICO → USUARIO]` misma Wi-Fi que la PC, sin red de invitados ni aislamiento de AP.

**Verificación.** `avahi-browse` imprime `puente anunciado`, `pgrep` da `1` y el usuario ve «Sala (Yamaha)» en el iPhone.

**Referencia.** HALLAZGOS › PC de la sala / TV › «"Sala (Yamaha)" desapareció»; `ahora_av_bridge.py:460-487` (`main`).

---

### S02 — El iPhone conecta a «Sala (Yamaha)» pero no suena

**Síntoma.** El iPhone marca «Sala (Yamaha)» como elegida, pero no se oye nada, o se desconecta a los pocos segundos.

**Comprobaciones.**

```sh
journalctl --user -u ahora-av-bridge --since -10min --no-pager -o cat \
  | grep -E 'iPhone conectado|no acepta|ya acepta|no se pudo conectar|ANNOUNCE|SETUP|progress|conexión cerrada|AV en|cambió de puerto|despertar'
curl -s --max-time 2 http://127.0.0.1:8791/status | jq -c '{connected,playing,pos}'
curl -s --max-time 2 http://127.0.0.1:8780/status | jq -c '.av_volume'
./ahora_despertar.py --solo-comprobar --json | tail -n 1
```

Y la receta [R06](#r06--ver-la-ip-y-el-puerto-del-receptor-por-mdns).

| Salida | Causa |
|---|---|
| `no se pudo conectar al Yamaha` o `no acepta la conexión` sin `ya acepta` después | El AV no se alcanza: apagado sin «Network Standby», IP 169.254 o puerto cambiado → [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) |
| R06 muestra `LINK-LOCAL` | El AV perdió el DHCP → [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) |
| `"av_power": null` y `AV: no responde la API YNC` | AV desenchufado, sin «Network Standby» o con otra IP |
| Hay `SETUP` pero `connected:false` y no llegan `progress` | Los UDP aleatorios del puente están bloqueados (firewall) |
| `connected:true`, `playing:true`, `pos` avanza | El audio llega al AV: mira el volumen (`av_volume.db`), `mute:true`, la zona o los altavoces del AV |

**Causas probables (en orden).** 1) El AV perdió su IP o cambió de puerto. 2) El AV estaba apagado y tardó más que
`AHORA_AV_ESPERA` (20 s). 3) AV en silencio o con el volumen muy bajo. 4) Firewall de la PC bloqueando UDP de la LAN.
5) «Network Standby» apagado en el AV.

**Arreglo.**

- [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) para la IP o el puerto.
- AV apagado: `./ahora_despertar.py --forzar` `[SEGURO]` (solo manda Power On si el AV dice `Standby`); luego el
  usuario vuelve a elegir la bocina.
- Silencio o volumen: `[FÍSICO → USUARIO]` subir el volumen o quitar el silencio en el AV o en el iPhone.
- Firewall: `[SUDO → USUARIO]` permitir lo que entra de la LAN por la interfaz de cable, por ejemplo
  `sudo ufw allow in on <INTERFAZ_LAN> from <SUBRED_LAN>`.
- «Network Standby»: `[FÍSICO → USUARIO]` en el AV: Setup → Network → Network Standby → On.

**Verificación.** `curl -s http://127.0.0.1:8791/status | jq -c '{connected,playing,pos}'` da `connected:true`,
`playing:true` y `pos` aumenta entre dos llamadas; el usuario oye la música.

**Referencia.** `ahora_av_bridge.py:310-336` (`conectar_av`), `:366-369` (UDP en puertos aleatorios);
`ahora_despertar.py:218-229` (`av_encender`); instalar-en-otra-casa.md B2 y C5.

---

### S03 — El receptor perdió la IP (169.254) o cambió de puerto

**Síntoma.** El puente no alcanza al Yamaha. En el registro aparece `no acepta la conexión`, el AV ya no responde en
su IP y desaparecen el volumen y el encendido por red.

**Comprobaciones.** Primero [R06](#r06--ver-la-ip-y-el-puerto-del-receptor-por-mdns). Después:

```sh
journalctl --user -u ahora-av-bridge -n 200 --no-pager -o cat | grep -E 'AV en|cambió de puerto|puente «'
ping -c 1 -W 1 <IP_DEL_RECEPTOR>
```

(`<IP_DEL_RECEPTOR>` es la que da R06 o `AHORA_AV_HOST` en `ahora.env`.)

| Salida | Causa |
|---|---|
| R06: `LINK-LOCAL` | El AV perdió el DHCP y se quedó con una 169.254.x. La PC 1 tiene una dirección link-local de respaldo en la LAN, así que el puente lo sigue alcanzando (por mDNS). |
| Registro: `SETUP` y luego `conexión cerrada` ~32 s después, sin `progress` | Con el puente en modo detallado se ve `RECORD … 500 Internal Server Error`: el AV no recibió respuesta a sus preguntas de tiempo (UDP). Pasaba con el AV en 169.254 porque ufw solo deja entrar a la LAN; desde 2026-12-09 el puente abre el canal tras el SETUP (`abrir_udp`). Si reaparece: `journalctl -k | grep "UFW BLOCK" \| grep SRC=169.254` |
| R06: no aparece `RX-V477` | El AV está apagado del todo, sin «Network Standby» o fuera de la red |
| Registro: `AV en … (ahora.env: no apareció por mDNS)` | Al arrancar el puente, el AV no estaba en mDNS y usa la IP y el puerto de respaldo (`AHORA_AV_HOST`, `AHORA_AV_RTSP_PORT`=1024). Lo vuelve a buscar cada 30 s. |
| Registro: `AV: AirPlay cambió de puerto A → B` | El AV se reinició y cambió de puerto. El puente ya usa el nuevo. |
| R06: `ip-ok` pero el `ping` falla | La IP de `ahora.env` está vieja: el AV tiene otra |

**Causas probables (en orden).** 1) DHCP perdido (169.254); pasó el 2026-12-07 (02:15, 04:07, 21:27) y el
2026-12-09 (17:14, 17:29), ya con reserva DHCP. El router le da al AV una concesión de **60 s** (la PC recibe
86400 s): si el AV pierde las renovaciones de un minuto, cae a 169.254 y vuelve solo minutos después. 2) AV reiniciado con otro puerto (1024 → 1026). 3) IP del AV cambiada sin actualizar `ahora.env`.

**Arreglo.**

- 169.254: normalmente no hay que hacer nada: el puente sigue al AV por mDNS y la música por «Sala (Yamaha)»
  funciona igual (link-local de respaldo en la PC + `abrir_udp`). El AV vuelve solo a su IP en unos minutos.
  La API YNC no tiene ningún comando para pedir DHCP otra vez (solo `Network_Name`, `Network_Standby`,
  `DMC_Control`); si urge, `[FÍSICO → USUARIO]` desenchufar el AV unos 10 s. Solución de fondo `[USUARIO]`:
  en el router, subir el tiempo de concesión de la reserva del AV (hoy 60 s) a horas o días.
- Puerto cambiado: no hay que hacer nada. El puente lo toma del mDNS en cada fallo de conexión
  (`ahora_despertar.py:144-156`).
- IP nueva y fija: editar `AHORA_AV_HOST` y `AHORA_AV_URL` en `ahora.env` y reiniciar `ahora-suena` y
  `ahora-av-bridge` con [R02](#r02--esperar-a-que-no-haya-música-y-reiniciar-un-servicio) `[CORTA LA MÚSICA]`.
  Hace falta porque `ahora_suena.py` usa `AHORA_AV_URL` tal cual para el volumen y la ruta directa (no la sigue por
  mDNS).

**Verificación.** R06 da `ip-ok`; `./ahora_despertar.py --solo-comprobar` dice `AV On` o `AV Standby` (no
`no responde`); `/status` vuelve a traer `av_volume`.

**Referencia.** HALLAZGOS › Encendido automático › «El Yamaha perdió el DHCP»; HALLAZGOS › PC de la sala / TV ›
«El Yamaha volvió a perder su IP» y «El Yamaha cambia de puerto AirPlay al reiniciarse»;
`ahora_despertar.py:132-173`; `ahora_av_bridge.py:476-480`; `ahora_suena.py:174-197` y `:280-297` (URL fija).

---

### S04 — Se corta el audio o se cae SharePlay

**Síntoma.** La música se corta a media canción, el iPhone suelta la bocina o el botón de SharePlay no aparece.

**Comprobaciones.**

```sh
journalctl --user -u ahora-av-bridge --since -30min --no-pager -o cat | grep -E 'TEARDOWN|conexión cerrada|error en la conexión|FLUSH'
journalctl --user -u ahora-av-bridge --since -30min --no-pager | grep -E 'Stopping|Started|SIGTERM'
systemctl --user show -p ActiveEnterTimestamp --value ahora-av-bridge
```

Y [R06](#r06--ver-la-ip-y-el-puerto-del-receptor-por-mdns). Para la ruta shairport, en la sala:

```sh
sala <<'EOF'
tail -n 5 ~/.cache/ahora-sala-play.log
EOF
```

| Salida | Causa |
|---|---|
| `conexión cerrada` **sin** `TEARDOWN` justo antes y R06 en `LINK-LOCAL` | El AV perdió la red → [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) |
| `Stopping` / `SIGTERM` / `Started` a la hora del corte | Alguien reinició o paró el puente (viola la regla 1) |
| `TEARDOWN` | El iPhone cerró la sesión (el usuario cambió de bocina o terminó el SharePlay) |
| `fin (vaciados: N)` con N alto (sala) | Ruta shairport: el búfer se vació (red o Wi-Fi lenta) |
| Sin SharePlay, con la ruta shairport (nombre `AHORA_AIRPLAY_NAME`) | Es lo esperado: shairport no da SharePlay |

Rutas con SharePlay: Bluetooth «Sala TV» (con el iPhone marcando el dispositivo como «Bocina»), «Sala (Yamaha)» (el
puente) y el Yamaha directo. **Sin SharePlay**: shairport, tanto AirPlay 2 como clásico. Lo decide Apple: solo lo
ofrece a receptores con autenticación MFi. No se intenta saltar.

**Causas probables (en orden).** 1) El AV perdió la red. 2) Se reinició el puente. 3) Ruta sin SharePlay.
4) Bluetooth sin marcar como «Bocina». 5) Vaciados del búfer en la ruta shairport.

**Arreglo.**

- AV: [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto).
- Puente reiniciado: no hay nada que reparar. Anótalo en HALLAZGOS y revisa quién lo hizo.
- SharePlay: `[FÍSICO → USUARIO]` elegir «Sala (Yamaha)» o «Sala TV». En el iPhone: Ajustes → Bluetooth → (i) de
  «Sala TV» → Tipo de dispositivo → Bocina.
- Vaciados: cable en la sala, o subir `AHORA_PREFILL` (s, 0.3 por omisión) para `ahora-sala-play`.

**Verificación.** El usuario confirma una canción completa sin cortes; el registro no muestra `conexión cerrada`
sin `TEARDOWN` antes.

**Referencia.** HALLAZGOS › SharePlay (tabla y «Qué decide el botón»); HALLAZGOS › Encendido automático › «El
Yamaha perdió el DHCP»; `ahora_av_bridge.py:401-417` (`handle`, cierre).

---

### S05 — Ruta AirPlay a la PC (shairport): no suena, suena ruido o se corta

**Síntoma.** Con la bocina de shairport (nombre de `AHORA_AIRPLAY_NAME`) no se oye nada en la TV, se oye ruido
blanco en un canal o se corta en el primer intento.

**Comprobaciones.**

```sh
systemctl --user is-active ahora-airplay-sala ahora-airplay1-sala shairport-sync
journalctl --user -u ahora-airplay-sala -n 30 --no-pager -o cat
grep -A3 '^stdout' ~/Projects/ahora-suena/shairport-sync.conf
sala <<'EOF'
tail -n 5 ~/.cache/ahora-sala-play.log
LC_ALL=C pactl info | grep 'Default Sink'
LC_ALL=C pactl list short sink-inputs
LC_ALL=C pactl list short sinks
EOF
```

| Salida | Causa |
|---|---|
| Registro: errores de `ssh` (`No route to host`, `Broken pipe`) y reinicios | La sala estaba dormida o apagada: el primer intento despierta todo pero se corta |
| `shairport-sync` o `ahora-airplay1-sala` = `active` a la vez que `ahora-airplay-sala` | Dos receptores pelean por el puerto 7000 y por el nombre MPRIS |
| `stdout` sin `output_format = "S16_LE"` y `output_rate = 44100` | Formato S32_LE a 48 kHz: ruido blanco en un canal |
| `Default Sink` no es `…hdmi…` | El audio sale por otra salida |
| sink HDMI `RUNNING` y la entrada `ahora-suena` presente, pero mudo | PipeWire trabado (pasó al cambiar la resolución con audio) |
| Todo sano | El AV o la TV no están en la entrada HDMI de la PC de la sala (las entradas no se cambian solas) |

**Causas probables (en orden).** 1) Sala dormida al elegir la bocina. 2) AV en otra entrada. 3) PipeWire trabado.
4) Sink por defecto equivocado. 5) Dos receptores a la vez. 6) Formato de stdout.

**Arreglo.**

- Sala dormida: `[FÍSICO → USUARIO]` volver a elegir la bocina a los 20–30 s.
- Entrada: `[FÍSICO → USUARIO]` poner el AV en la entrada HDMI de la PC de la sala.
- PipeWire trabado `[CORTA LA MÚSICA]` (Bluetooth y ruta shairport), solo tras R02:

  ```sh
  sala <<'EOF'
  systemctl --user restart pipewire pipewire-pulse wireplumber
  EOF
  ```

  Después: `[FÍSICO → USUARIO]` reconectar el iPhone por Bluetooth si se usaba, y reiniciar
  `ahora-airplay-sala` con R02.
- Sink: `sala` → `pactl set-default-sink <SINK_HDMI>` `[CORTA LA MÚSICA]` (el nombre sale de `pactl list short sinks`).
- Dos receptores: `[SUDO → USUARIO]` `sudo systemctl disable --now shairport-sync` (el del sistema). Para la
  variante de usuario, con R02: `systemctl --user stop ahora-airplay1-sala`.

**Verificación.** En la sala, `tail ~/.cache/ahora-sala-play.log` muestra `conexión nueva` sin `fin` inmediato; el
usuario oye la música.

**Referencia.** HALLAZGOS › shairport-sync (formato `stdout`, AirPlay 1 / modo clásico); HALLAZGOS › Encendido
automático › «Ruta (b) con la sala dormida»; HALLAZGOS › PC de la sala / TV › «Cambiar la resolución con audio
sonando»; `ahora-airplay-sala.service`; `sala/ahora-sala-play`.

---

### S06 — Bluetooth «Sala TV»: no aparece, no conecta o no da SharePlay

**Síntoma.** El iPhone no ve «Sala TV», no se conecta, o conecta pero sin SharePlay o sin letra.

**Comprobaciones.**

```sh
sala <<'EOF'
systemctl --user is-active ahora-bt
journalctl --user -u ahora-bt -n 20 --no-pager -o cat
rfkill list bluetooth
bluetoothctl show | grep -E 'Powered|Alias|Pairable|Discoverable'
curl -s 'http://127.0.0.1:8790/bt'
EOF
```

| Salida | Causa |
|---|---|
| `ahora-bt` ≠ `active` | Servicio caído (por ejemplo, sin adaptador) |
| `Soft blocked: yes` | rfkill bloquea el adaptador |
| Registro: `rechazado (fuera del modo emparejar)` | El iPhone no está emparejado o confiable y la ventana de emparejamiento está cerrada |
| `connected:true` pero `title` vacío | El iPhone aún no manda AVRCP (pasa al cambiar de canción) |
| Conecta, pero sin SharePlay | En el iPhone falta marcar «Sala TV» como «Bocina» |

**Arreglo.**

- Abrir la ventana de emparejamiento `[SEGURO]`, en la sala: `~/.local/bin/ahora-bt pair 300`. También desde la PC,
  por el túnel: `curl -s -X POST 'http://127.0.0.1:8790/pair?s=300'`. Después, `[FÍSICO → USUARIO]` en el iPhone:
  Ajustes → Bluetooth → «Sala TV».
- rfkill: el servicio lo desbloquea al arrancar (`ExecStartPre=-/usr/sbin/rfkill unblock bluetooth`). En la sala:
  `systemctl --user restart ahora-bt` `[CORTA LA MÚSICA]` si había un iPhone por Bluetooth.
- SharePlay: `[FÍSICO → USUARIO]` en el iPhone: Bluetooth → (i) → Tipo de dispositivo → Bocina.

**Verificación.** `curl -s http://127.0.0.1:8790/bt | jq -c '{connected,status,title}'` desde la PC da
`connected:true`, `status:"playing"` y un título; `/status` da `source:"bt"`.

**Referencia.** HALLAZGOS › Bluetooth (PC de la sala como bocina); `sala/ahora-bt`, `sala/ahora-bt.service`.

---

### S07 — La letra va desfasada

**Síntoma.** La palabra resaltada va antes o después de lo que se oye.

**Comprobaciones.**

```sh
curl -s http://127.0.0.1:8780/status | jq -c '{source,pos,duration,lyrics_v}'
curl -s http://127.0.0.1:8791/status | jq -c '{pos,duration}'
grep -E '^AHORA_OFFSET' ~/Projects/ahora-suena/ahora.env
journalctl --user -u ahora-suena -n 20 --no-pager -o cat | grep -E 'fuente:|letra'
```

| `source` | De dónde sale la posición | Desfase que aplica |
|---|---|---|
| `avb` | puente: sincronía RTP real | `AHORA_OFFSET_AVB` (0) |
| `bt` | AVRCP de la sala: exacta | `AHORA_OFFSET_BT` (−0.2) |
| `airplay` | MPRIS de shairport | `AHORA_OFFSET` (−0.5) |
| `av` | Yamaha directo: **estimada** desde el cambio de canción | `AHORA_OFFSET_AV` (−2.0) |

Posición que se muestra = posición de la fuente + desfase (`ahora_suena.py:154`). Si la letra va **adelantada**,
haz el desfase más negativo; si va **atrasada**, menos negativo.

| Salida | Causa |
|---|---|
| `source:"av"` | El iPhone eligió el Yamaha directo, no «Sala (Yamaha)». La posición es estimada y se desfasa tras una pausa o un salto. |
| `lyrics_v:1` | Letra de LRCLIB (por líneas, a veces de otra versión) → [S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas) |
| `pos` del servidor ≠ `pos` del puente + `AHORA_OFFSET_AVB` (más de ~0.1 s) | El servidor no está leyendo el puente (otra fuente con prioridad) |
| `duration` del servidor muy distinta de la del puente | Versión equivocada → [S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas) |
| Todo coincide y el desfase es constante | Desfase mal ajustado para esa fuente |

**Causas probables (en orden).** 1) Fuente `av` (Yamaha directo). 2) Letra de LRCLIB o de otra versión.
3) Desfase de la fuente mal ajustado. 4) Página vieja en la TV.

**Arreglo.**

- Fuente `av`: `[FÍSICO → USUARIO]` elegir «Sala (Yamaha)» en el iPhone.
- Desfase: editar `AHORA_OFFSET_*` en `ahora.env` (en pasos de 0.1–0.2 s) y reiniciar `ahora-suena` con R02.
  Reiniciar el servidor no corta el audio, pero la regla 1 lo prohíbe con sesión activa.
- Página vieja: [R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas) `[TV PARPADEA]`.

**Verificación.** Con una canción por la misma fuente, el usuario confirma que la palabra resaltada coincide.

**Referencia.** `ahora_suena.py:47-56` (desfases), `:144-168` (`snapshot`), `:300-321` (prioridad de fuentes
bt › airplay › avb › av); HALLAZGOS › Puente AirPlay hacia el Yamaha.

---

### S08 — Letra equivocada, de otra versión o solo por líneas

**Síntoma.** La letra es de otra canción o de otra versión (en vivo, remix), sale por líneas en vez de por palabras,
o no sale.

**Comprobaciones.**

```sh
ID=$(curl -s http://127.0.0.1:8780/status | jq -r .id)
jq -c . ~/.cache/ahora-suena/$ID.am.json
curl -s http://127.0.0.1:8791/status | jq '.duration'
curl -s "http://127.0.0.1:8780/lyrics?id=$ID" | jq -c '{timing, provider, lineas: (.apple // [] | length)}'
SID=$(jq -r '.song_id // empty' ~/.cache/ahora-suena/$ID.am.json)
ls -la ~/.cache/maclock/applemusic/lyrics/$SID.* ~/.cache/maclock/applemusic/want/ 2>&1
grep "$SID" ~/.cache/maclock/applemusic/lyrics.log | tail -n 5
journalctl --user -u ahora-suena -n 40 --no-pager -o cat | grep -E 'pista|listo|letra|búsqueda Apple'
```

| Salida | Causa |
|---|---|
| `duration` del `.am.json` difiere más de 5 s de la del puente | Apple eligió otra versión. Pasó porque la duración llegó tarde: «Callaita» se identificó como la versión de Boiler Room. |
| `.am.json` con `song_id: null` y `nf_at` | «No encontrada» (vale 7 días) |
| `timing:"Word"` | Letra de Apple palabra por palabra (correcto) |
| `timing:"Line"` | Apple solo tiene esa canción por líneas |
| `provider:"lrclib"` y existe `<SID>.none` | Apple no tiene letra (vale 7 días) |
| `provider:"lrclib"`, sin `.ttml` ni `.none` | La letra de Apple aún no llega: se pide tras ~10 s sonando y se reintenta 3 veces (15/60/300 s). Si no llega → [S19](#s19--apple-en-pausa-cooldown-o-extensión-desconectada) |
| `{"pending": true}` | El servidor aún no termina de preparar la pista (espera hasta 5 s la duración del puente) |
| `búsqueda Apple (pasajero, no se guarda; reintento en ≥ 1 h)` | Error pasajero o pausa de Apple: esa pista no se vuelve a buscar en 1 h |

**Causas probables (en orden).** 1) Versión equivocada en la caché. 2) La letra de Apple todavía no llega
(extensión, pausa). 3) Apple no tiene letra o solo la tiene por líneas. 4) Canción no encontrada en el catálogo
(tienda `AHORA_STOREFRONT` equivocada).

**Arreglo.**

- Versión equivocada `[APPLE]` (solo si `ls ~/.cache/maclock/applemusic/cooldown` no existe). Borra la caché de esa
  pista y su entrada del índice compartido. Se vuelve a buscar una vez, la próxima vez que suene:

  ```sh
  ID=<id de /status>; TITULO='<título exacto de /status>'; ARTISTA='<artista exacto de /status>'
  rm -f ~/.cache/ahora-suena/$ID.am.json
  python3 - "$ARTISTA" "$TITULO" <<'EOF'
  import importlib.util, os, sys
  p = os.path.expanduser("~/Projects/applemusic-puente/applemusic-motion.py")
  s = importlib.util.spec_from_file_location("am", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
  k = m.index_key(sys.argv[1], sys.argv[2])
  with m.flock(m.INDEX_FILE + ".lock"):
      idx = m.read_json(m.INDEX_FILE) or {}
      print("borrada" if idx.pop(k, None) is not None else "no estaba", k)
      m.write_json(m.INDEX_FILE, idx)
  EOF
  ```

  El servidor guarda la pista en memoria: el cambio se nota la próxima vez que cambie a esa canción.
- Letra que no llega: [S19](#s19--apple-en-pausa-cooldown-o-extensión-desconectada).
- Sin letra de Apple o solo por líneas: no hay arreglo; es lo que tiene Apple.
- Tienda: `AHORA_STOREFRONT=<código de país>` en `ahora.env` y R02 para `ahora-suena`.

**Verificación.** El `.am.json` nuevo tiene una `duration` a ±2 s de la del puente; `/lyrics` da `timing:"Word"`.

**Referencia.** HALLAZGOS › Puente AirPlay hacia el Yamaha › «Duración vieja al cambiar de canción»; HALLAZGOS ›
Uso de los servidores de Apple › Correcciones 2 y 5; `ahora_suena.py:536-573` (`enrich`), `:697-749`
(`lyrics_watch`); `applemusic-puente/applemusic-motion.py:333-393` (`index_key`, `find_song`).

---

### S09 — Los lados del dueto salen mal

**Síntoma.** En un dueto, las líneas en la TV salen en el lado contrario al del iPhone, o todas a un lado.

**Comprobaciones.**

```sh
ID=$(curl -s http://127.0.0.1:8780/status | jq -r .id)
curl -s "http://127.0.0.1:8780/lyrics?id=$ID" | jq -c '{timing, provider, agents, lineas: (.apple // [] | length), derecha: ([.apple[]? | select(.side == "r")] | length)}'
curl -s "http://127.0.0.1:8780/lyrics?id=$ID" | jq -r '.apple[]? | "\(.t)\t\(.agent // "v1")\t\(.side // "l")\t\(.text[0:40])"'
```

La regla del código imita la app del iPhone: la primera voz va a la izquierda, salvo que sea de tipo `other`, que
empieza a la derecha; cada cambio de voz cambia de lado; `group` (coro) va siempre a la izquierda y no cuenta para
alternar. Solo se aplica si cantan al menos dos voces que no sean coro.

| Salida | Causa |
|---|---|
| `provider:"lrclib"` | LRCLIB no trae voces: no hay lados |
| `agents` con una sola voz que no es `group` | No es dueto para la regla |
| La columna `side` sigue la regla, pero la TV muestra otra cosa | Página vieja o servidor con código viejo |
| La columna `side` no sigue la regla | Error en `lados_duo()`: anótalo en HALLAZGOS con la canción y las líneas |
| Sigue la regla, pero el iPhone lo muestra distinto | La regla es una aproximación (se dedujo de implementaciones de terceros). Anota la canción y el caso. |

**Arreglo.**

- Página vieja: [R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas) `[TV PARPADEA]`. El ancho del 80 %
  en duetos necesita recargar la página.
- Código viejo: [R08](#r08--comprobar-que-cada-servicio-corre-el-código-actual) y R02.
- Regla distinta a la app: no cambies el código sin un caso documentado. Anótalo en HALLAZGOS y agrega un test en
  `tests/test_duo.py`.

**Verificación.** La salida de `jq -r` coincide con lo que se ve en la TV y en el iPhone.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Duetos: la app de Apple Music alterna de lado cuando cambia la
voz»; `ahora_suena.py:441-469` (`tipo_agente`, `lados_duo`); `tests/test_duo.py`.

---

### S10 — Portada o portada animada mal o de caché vieja

**Síntoma.** Sale la portada de otra versión, no sale la portada animada o la TV sigue con la portada (y los colores
de los orbes) de antes.

**Comprobaciones.**

```sh
curl -s http://127.0.0.1:8780/status | jq -c '{id,source,has_cover,cover_src,motion}'
ID=$(curl -s http://127.0.0.1:8780/status | jq -r .id); ALB=$(jq -r '.album_id // empty' ~/.cache/ahora-suena/$ID.am.json)
ls -la ~/.cache/maclock/canvas/am-$ALB* 2>&1
journalctl --user -u ahora-suena -n 60 --no-pager -o cat | grep -E 'listo|portada|álbum'
command -v ffmpeg
```

| Salida | Causa |
|---|---|
| `cover_src:"apple-<album>"` de otro álbum | Versión equivocada → [S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas) |
| `has_cover:false`, `source:"avb"` | Por el puente la portada solo viene de Apple. No hay `.am.json` válido, o hay pausa de Apple. |
| `motion:null` y `listo: … animada: no` | El álbum no tiene portada animada (lo normal en muchos) |
| Existe `am-<album>.video-fail` | La descarga del video falló; no se reintenta en 1 día |
| `ffmpeg` no encontrado | Sin portada animada |
| `/status` bien, pero la TV muestra la anterior | Página vieja (antes del arreglo, la URL de la portada no llevaba el álbum) |

**Arreglo.**

- Versión: [S08](#s08--letra-equivocada-de-otra-versión-o-solo-por-líneas).
- `video-fail` `[APPLE]`: `rm ~/.cache/maclock/canvas/am-<album>.video-fail` solo si el usuario lo pide y no hay
  pausa de Apple.
- ffmpeg: `[SUDO → USUARIO]` instalarlo con el gestor de paquetes.
- TV vieja: [R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas).

**Verificación.** `/status` → `cover_src` con el álbum correcto; la TV la muestra tras el siguiente sondeo (0.7 s) o
tras recargar.

**Referencia.** HALLAZGOS › Puente AirPlay hacia el Yamaha › «Portada guardada en la TV»; `ahora_suena.py:157-160`,
`:415-430` (`apple_art`); `web/index.html:417-436`; instalar-en-otra-casa.md A6 y D9.

---

### S11 — Los orbes no laten

**Síntoma.** El fondo se mueve, pero el brillo de los orbes no sigue el ritmo de la música.

**Comprobaciones.**

```sh
curl -s http://127.0.0.1:8780/status | jq -c '{source,paused,ritmo}'
ls ~/.cache/ahora-suena/ritmo-apagado 2>/dev/null && echo "APAGADO por POST" || echo "sin marca de apagado"
grep -E '^AHORA_RITMO' ~/Projects/ahora-suena/ahora.env
curl -s 'http://127.0.0.1:8791/ritmo?desde=0' | jq -c '{ok, n, cuadros: (.f | length)}'
curl -s 'http://127.0.0.1:8780/ritmo?desde=0' | jq -c '{ok, n, cuadros: (.f | length)}'
journalctl --user -u ahora-av-bridge -n 200 --no-pager -o cat | grep -E 'sin ahora_ritmo|ritmo'
```

| Salida | Causa |
|---|---|
| `source` ≠ `"avb"` | Por diseño, solo hay pulso por «Sala (Yamaha)» (Bluetooth, shairport y el Yamaha directo no pasan por el puente) |
| `ritmo:null` con `source:"avb"` | Apagado: archivo `ritmo-apagado` o `AHORA_RITMO=0` |
| Puente `ok:false` | El puente arrancó sin `ahora_ritmo` (`sin ahora_ritmo` en el registro) o con `AHORA_RITMO=0` |
| Puente `ok:true`, `cuadros:0` | Pausa, o todavía sin sincronía (normal en el primer segundo) |
| `n` del puente no aumenta sonando | El puente no ve paquetes de audio (código viejo → [S22](#s22--cambié-el-código-y-no-se-nota)) |
| Todo bien en la PC | Página vieja o URL con `?ritmo=0` |

**Arreglo.**

- Prender `[SEGURO]`: `curl -s -d on http://127.0.0.1:8780/ritmo` → `{"ritmo": true}`. El estado se recuerda.
- `AHORA_RITMO=0` en `ahora.env`: quitarlo y reiniciar con R02 `ahora-av-bridge` `[CORTA LA MÚSICA]` y
  `ahora-suena`.
- Página: [R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas).

**Verificación.** Sonando por el puente, `/ritmo?desde=0` del servidor da `ok:true` y `cuadros` > 0; el usuario ve
el pulso.

**Referencia.** README › Orbes al ritmo; HALLAZGOS › Orbes al ritmo; `ahora_suena.py:103-120`, `:166`, `:681-694`;
`ahora_av_bridge.py:114-129`; `web/index.html:236-238`.

---

### S12 — La TV, la PC de la sala o el AV no encienden

**Síntoma.** Al elegir la bocina, uno o más equipos siguen apagados.

**Comprobaciones.**

```sh
cd ~/Projects/ahora-suena && ./ahora_despertar.py --solo-comprobar --json | tail -n 1
journalctl --user -u ahora-av-bridge -u ahora-airplay-sala --since -15min --no-pager -o cat | grep despertar
jq -c '{t, hace_s: (now - .t | floor)}' "$XDG_RUNTIME_DIR/ahora-despertar.json"
grep -E '^AHORA_(DESPERTAR|TV_MAC|SALA_MAC|WOL_BROADCAST)=' ahora.env | sed -E 's/=.+/=<definida>/'
```

| Salida en el registro | Causa |
|---|---|
| `ya se despertó hace poco; no se repite` | Antirrebote de 120 s (`hace_s` < 120) |
| `desactivado (AHORA_DESPERTAR=0)` | Encendido apagado en `ahora.env` |
| `PC de la sala: sigue sin contestar tras 90 s (¿WoL activado…?)` | La sala estaba suspendida (`s2idle`: el WoL no la despierta), recién apagada (aún no en S5) o sin WoL en la BIOS o en la tarjeta |
| `TV: sigue sin contestar` | «Encender por red» apagado en la TV, o la TV cambió de IP (entonces `--solo-comprobar` la da apagada aunque esté encendida) |
| `AV: no responde la API YNC` | AV sin «Network Standby», desenchufado o con otra IP → [S03](#s03--el-receptor-perdió-la-ip-169254-o-cambió-de-puerto) |
| `sin AHORA_…_MAC en ahora.env` | Falta la MAC |
| `paquete mágico enviado` y nada después | Broadcast equivocado (`AHORA_WOL_BROADCAST`) o MAC del Wi-Fi en vez de la del cable |
| Todo encendido, pero la TV muestra otra cosa | La TV o el AV están en otra entrada: las entradas no se cambian solas |

**Causas probables (en orden).** 1) La sala estaba suspendida, no apagada. 2) Antirrebote. 3) La sala se apagó hace
menos de ~15 s. 4) AV sin red → S03. 5) Ajustes de WoL (BIOS, tarjeta, TV).

**Arreglo.**

- Forzar el encendido `[SEGURO]`: `./ahora_despertar.py --forzar` (solo actúa sobre lo apagado; no corta la música).
- Sala suspendida: `[FÍSICO → USUARIO]` encenderla con el botón. Para el futuro, apagar en vez de suspender.
- WoL de la sala `[SUDO → USUARIO]`, en la sala:

  ```sh
  sudo nmcli connection modify "<CONEXION_CABLEADA>" 802-3-ethernet.wake-on-lan magic
  sudo nmcli connection up "<CONEXION_CABLEADA>"
  sudo ethtool <INTERFAZ_SALA> | grep Wake-on      # debe decir: Wake-on: g
  ```

  En la BIOS: «ErP» Disabled y «PME Wake up from S5» Enabled `[FÍSICO → USUARIO]`.
- TV: `[FÍSICO → USUARIO]` Ajustes → General → Dispositivos → «Encender por Wi-Fi/LAN».
- Entradas: `[FÍSICO → USUARIO]`.

**Verificación.** [R05](#r05--probar-el-wake-on-lan); en el registro: `<equipo> encendida a los N s`.

**Referencia.** README › Encendido automático; HALLAZGOS › Encendido automático; HALLAZGOS › PC de la sala / TV ›
«Encendido automático probado» y «Suspensión + Wake-on-LAN: no funciona»; `ahora_despertar.py:253-357`.

---

### S13 — La sala tarda en arrancar, pide login o abre varias ventanas

**Síntoma.** La página tarda mucho más de ~30 s en aparecer tras el encendido, la TV muestra la pantalla de inicio
de sesión, o se apilan ventanas «Ahora suena» o una ventana en blanco tapa la buena.

**Comprobaciones.**

```sh
sala <<'EOF'
systemd-analyze | head -n 1
systemd-analyze blame | head -n 8
lsmod | awk '$1=="amdgpu"||$1=="radeon"{print "modulo=" $1}'
ls /etc/modprobe.d/ahora-no-amdgpu.conf /etc/lightdm/lightdm.conf.d/70-ahora-autologin.conf /etc/systemd/system/ufw.service 2>&1
systemctl is-enabled ModemManager 2>&1
echo "bucle_kiosco=$(pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk') brave_kiosco=$(pgrep -fc '[/]app/brave/brave .*--kiosk')"
export DISPLAY=:0
for w in $(xprop -root _NET_CLIENT_LIST | grep -o '0x[0-9a-f]*'); do xprop -id "$w" WM_NAME; done | grep -c '"Ahora suena"'
EOF
```

Salida sana (2026-12-07): `Startup finished in … = ~21 s`, `modulo=radeon`, los tres archivos existen,
`ModemManager` = `disabled`, `bucle_kiosco=1 brave_kiosco=1`, y `1` ventana «Ahora suena».

| Salida | Causa |
|---|---|
| `modulo=amdgpu` o el kernel tarda más de 10 s | Falta el blacklist de `amdgpu` o no se regeneró el initramfs (una actualización del kernel puede deshacerlo) |
| Falta `70-ahora-autologin.conf` | Sin inicio de sesión automático |
| Falta `/etc/systemd/system/ufw.service` | La red espera a ufw (~13 s) |
| `ModemManager` = `enabled` | 11.7 s de CPU en el arranque |
| `bucle_kiosco` > 1 | Bucle huérfano de una sesión gráfica caída o script viejo sin `flock` |
| Más de una ventana «Ahora suena» | Brave restauró la sesión anterior (script viejo) o hay dos bucles |

**Causas probables (en orden).** 1) Una actualización deshizo el ajuste del initramfs o de GRUB. 2) La sesión
gráfica se cayó y dejó un bucle huérfano. 3) El script del kiosco instalado es viejo (`sh` no relee el script en
marcha).

**Arreglo.**

- Varias ventanas o bucles: [R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas), opción B (relanzar el
  bucle) `[TV PARPADEA]`.
- Script viejo: copiar `sala/ahora-sala-kiosk` a `~/.local/bin/` de la sala y después R03 opción B.
- `[SUDO → USUARIO]`, en la sala, según lo que falte:

  ```sh
  echo 'blacklist amdgpu' | sudo tee /etc/modprobe.d/ahora-no-amdgpu.conf && sudo update-initramfs -u
  sudo systemctl disable --now ModemManager
  ```

  Para ufw y LightDM, repetir lo que dice HALLAZGOS (copia de la unidad sin `Before=network-pre.target`; un drop-in
  con `Before=` vacío **no** sirve). Deshacer el blacklist:
  `sudo rm /etc/modprobe.d/ahora-no-amdgpu.conf && sudo update-initramfs -u`.

**Verificación.** Se repiten las comprobaciones y la salida es la sana; el usuario cronometra unos 30 s desde que
elige la bocina hasta que aparece la página.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Arranque lento de la sala», «El login automático se caía»,
«Driver de video radeon en vez de amdgpu», «blacklist amdgpu», «Ventanas acumuladas del kiosco»;
`sala/ahora-sala-kiosk:8-11`, `:28-38`.

---

### S14 — Animación a tirones o resolución en 4K30

**Síntoma.** Los orbes o la letra van a saltos.

**Comprobaciones.**

```sh
sala <<'EOF'
export DISPLAY=:0
xrandr | awk '/ connected/{o=$1} /\*/{for(i=2;i<=NF;i++) if($i~/\*/) {print "salida="o, "modo="$1, "hz="$i; exit}}'
cat ~/.config/ahora-sala.env 2>/dev/null
pgrep -fa '[/]app/brave/brave .*--kiosk' | grep -o -- '--app=[^ ]*'
echo "bucle_kiosco=$(pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk')"
EOF
```

| Salida | Causa |
|---|---|
| `modo=3840x2160 hz=30…` | 4K a 30 Hz: el HDMI 1.4 de la sala no da 4K60 |
| `ahora-sala.env` con `AHORA_MODE=3840x2160` | Alguien lo pidió así |
| `--app=…?fx=1` | Desenfoque activado: es caro para el CPU de la sala |
| `--app=…?fx=2` (o `muelle`, `crece`, `brillo`) | Efectos estilo Apple Music: medidos baratos (+3 puntos del CPU total en el peor caso); quítalos para descartar |
| 1080p60 y CPU alto | → [S15](#s15--ventilador-ruidoso-o-cpu-alto-en-la-sala) |

**Arreglo.**

- 4K30 por nombre de salida viejo (`HDMI-A-0` contra `HDMI-0`) o por arrancar antes del driver: relanzar el kiosco
  ([R03](#r03--recargar-el-kiosco-de-la-sala-sin-apilar-ventanas) opción B), que pone 1920x1080 a 60 Hz si hace
  falta. **Cambiar la resolución con audio sonando trabó PipeWire**, así que hazlo solo sin sesión (R02)
  `[CORTA LA MÚSICA]` si hay audio por Bluetooth o shairport.
- `ahora-sala.env`: quitar `AHORA_MODE` y `AHORA_RATE`, o poner `1920x1080` y `60`, y R03 opción B.

**Verificación.** `hz=60.00*` y `modo=1920x1080`; el usuario confirma que se ve fluido.

**Referencia.** HALLAZGOS › PC de la sala / TV › «4K a 60 Hz imposible», «Driver de video radeon…» (nombre de la
salida) y «Cambiar la resolución con audio sonando»; `sala/ahora-sala-kiosk:13-24`.

---

### S15 — Ventilador ruidoso o CPU alto en la sala

**Síntoma.** El ventilador de la sala suena fuerte o la sala va lenta.

**Comprobaciones.** [R04](#r04--medir-el-cpu-de-la-sala) y el conteo de ventanas de
[S13](#s13--la-sala-tarda-en-arrancar-pide-login-o-abre-varias-ventanas).

Valores de referencia medidos (2026-12-07): en espera ~11 % del CPU total; con música y pulso, 15–17 %; Brave
~20–30 % de un núcleo; unos 37 °C (`k10temp`). El sistema no expone las RPM del ventilador: solo se ven en la BIOS.

| Salida | Causa |
|---|---|
| Total > 30 % y varios procesos de Brave arriba | Varias ventanas o dos bucles → S13 |
| `--app=…?fx=1` | Desenfoque activado |
| Renderer de Brave ~90–135 % con la canción actual | Portada animada decodificada por software (VA-API falla dentro del Flatpak): HALLAZGOS › Efectos estilo Apple Music |
| `modulo=amdgpu` (S13) | Driver lento, sin la aceleración esperada |
| Otro proceso arriba (no Brave ni Xorg) | Algo ajeno al proyecto: díselo al usuario |

**Arreglo.** Según la causa: R03 opción B `[TV PARPADEA]`, quitar `?fx=1`, S13. Para descartar el pulso, apágalo un
momento `[SEGURO]` con `curl -s -d off http://127.0.0.1:8780/ritmo`, mide con R04 y **vuelve a prenderlo** con
`curl -s -d on http://127.0.0.1:8780/ritmo`.

**Verificación.** R04 da valores parecidos a los de referencia.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Ventilador», «Página y Brave aligerados para el CPU viejo»;
HALLAZGOS › Orbes al ritmo › «CPU de la sala» y «Orbes al ritmo confirmados en la TV».

---

### S16 — La sala no se apaga sola

**Síntoma.** La sala sigue encendida mucho más de `AHORA_SALA_APAGAR_MIN` minutos (10 por omisión) sin música.

**Comprobaciones.**

```sh
journalctl --user -u ahora-suena --since -2h --no-pager -o cat | grep -E 'sala:'
grep -E '^AHORA_(SALA_APAGAR_MIN|SALA_HOST|SSH_CONFIG|SALA_IP)=' ~/Projects/ahora-suena/ahora.env | sed -E 's/=.+/=<definida>/'
curl -s http://127.0.0.1:8780/status | jq -c '{active,paused,source}'
busctl --user get-property org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player PlaybackStatus
curl -s http://127.0.0.1:8790/bt | jq -c '{connected,status}'
systemctl --user show -p ActiveEnterTimestamp --value ahora-suena
sala <<'EOF'
pgrep -c mate-session
EOF
```

| Salida | Causa |
|---|---|
| `sala: no se pudo apagar (…)` | Falló el SSH o la orden a la sesión gráfica (sin sesión MATE, o la sesión pidió confirmación) |
| `AHORA_SALA_APAGAR_MIN=0` | Apagado automático desactivado |
| Falta `AHORA_SALA_HOST`, `AHORA_SSH_CONFIG` o `AHORA_SALA_IP` | El hilo no arranca (`ahora_suena.py:782-783`) o no ve la sala (`:756-764`) |
| `active:true, paused:false`, o shairport `"Playing"`, o bt `"playing"` | Algo cuenta como música y reinicia el contador |
| `ahora-suena` arrancó hace menos de 10 min | El contador empieza de nuevo al reiniciar el servidor |
| `pgrep -c mate-session` = `0` | Sin sesión MATE: la orden `RequestShutdown` no tiene a quién llegar |

Ojo: la música **en pausa no cuenta** como música (`sonando = active and not paused`); la sala se apaga a los 10 min
de pausa.

**Arreglo.** Completar las variables en `ahora.env` y R02 para `ahora-suena`. Si una fuente se quedó en
«Playing» sin sonar, anótalo en HALLAZGOS con la salida. No pruebes el apagado a mano con sesión activa: apaga la
sala `[CORTA LA MÚSICA]` si suena por Bluetooth o shairport.

**Verificación.** En el registro aparece `sala: 10 min sin música → apagada` y `ahora_despertar.py --solo-comprobar`
la da apagada.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Apagado automático de la sala» y «Apagar la sala por SSH»;
`ahora_suena.py:753-796`.

---

### S17 — El título sale con entidades (`&amp;`)

**Síntoma.** El título o el artista salen como `Omar Courtz &amp; Arca`.

**Comprobaciones.**

```sh
curl -s http://127.0.0.1:8780/status | jq -c '{source,title,artist}'
```

Y [R08](#r08--comprobar-que-cada-servicio-corre-el-código-actual) para `ahora-suena`.

| Salida | Causa |
|---|---|
| `source:"av"` con `&amp;` y R08 dice código sin cargar | El servidor corre código anterior al arreglo (`desescapar` repetido) |
| `source:"av"` con `&amp;` y código cargado | Un escape triple o una entidad nueva: anótalo en HALLAZGOS y agrega el caso a `tests/test_robustez.py` |
| `source:"avb"` o `"bt"` con `&amp;` | No debería pasar (DMAP y AVRCP vienen sin escapar): anótalo |

**Arreglo.** R02 para `ahora-suena`.

**Verificación.** `/status` → `title` sin `&amp;`.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Títulos con "&amp;"»; `ahora_suena.py:269-277` (`desescapar`);
`tests/test_robustez.py`.

---

### S18 — El anuncio mDNS se cayó

**Síntoma.** `ahora-av-bridge` está `active`, pero «Sala (Yamaha)» no aparece en el iPhone.

**Comprobaciones.**

```sh
pgrep -fa '[a]vahi-publish-service .*_raop._tcp 5200' | wc -l
systemctl is-active avahi-daemon
journalctl --user -u ahora-av-bridge -n 100 --no-pager -o cat | grep -E 'anuncio mDNS caído|Established under name|Failed|Daemon'
```

| Salida | Causa |
|---|---|
| `anuncio mDNS caído (código N): lo vuelvo a publicar` seguido de `Established under name` | Ya se recuperó solo (el vigía revisa cada 5 s) |
| `0` procesos y sin esa línea | El puente corre código anterior al vigía → [S22](#s22--cambié-el-código-y-no-se-nota) |
| `avahi-daemon` ≠ `active` | avahi del sistema caído: `avahi-publish-service` no puede publicar |
| Mensajes repetidos de anuncio caído | avahi reiniciándose en bucle, o choque de nombre |

**Arreglo.**

- avahi: `[SUDO → USUARIO]` `sudo systemctl restart avahi-daemon`. El puente vuelve a publicar en ≤ 5 s. No está
  comprobado si reiniciar avahi corta una sesión AirPlay en curso: pídelo sin sesión.
- Código viejo: R02 para `ahora-av-bridge` `[CORTA LA MÚSICA]`.

**Verificación.** `pgrep` da `1` y [S01](#s01--sala-yamaha-no-aparece-en-el-iphone) muestra `puente anunciado`.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Anuncio mDNS sin vigilancia»; `ahora_av_bridge.py:467-483`
(`publicar`, `vigilar_anuncio`); `tests/test_robustez.py`.

---

### S19 — Apple en pausa (cooldown) o extensión desconectada

**Síntoma.** No llega la letra de Apple (solo LRCLIB), no hay portada en alta o el registro dice `cooldown`.

**Comprobaciones.**

```sh
A=~/.cache/maclock/applemusic
[ -f $A/cooldown ] && jq -c '{status, source, level, faltan_s: ((.until - now) | floor)}' $A/cooldown || echo "sin cooldown"
[ -f $A/cooldown ] && date -d @"$(jq -r '.until | floor' $A/cooldown)" '+pausa hasta %H:%M:%S'
pgrep -fc '[a]pplemusic-host'
ls -la $A/want/
tail -n 15 $A/lyrics.log
jq -r '.path' ~/.config/BraveSoftware/*/NativeMessagingHosts/com.maclock.applemusic.json 2>/dev/null
journalctl --user -u ahora-suena -n 60 --no-pager -o cat | grep -Ei 'cooldown|pasajero|token|álbum'
```

| Salida | Causa |
|---|---|
| `faltan_s` > 0 | Pausa compartida activa tras un 401/403/429/5xx. Dura de 1 a 60 min, o lo que diga Retry-After. |
| `pgrep` = `0` | La extensión no está conectada: Brave cerrado, sin la pestaña de music.apple.com o extensión deshabilitada |
| Archivos en `want/` de más de 2 min | Nadie los recoge (host caído) |
| `lyrics.log`: `no se pide <id>: tope por hora` | Tope de 40 pedidos por hora |
| `lyrics.log`: `error <id>: 401/403/429…` | Apple rechazó: de ahí sale la pausa |
| `.path` no apunta a `~/Projects/applemusic-puente/applemusic-host.py` | Host registrado en una ruta vieja |
| La extensión se recargó, pero sin `pedido` nuevos en `lyrics.log` | La pestaña conserva el script viejo |

**Causas probables (en orden).** 1) Brave cerrado o sin la pestaña. 2) Pausa compartida activa. 3) Extensión
recargada sin recargar la pestaña. 4) Tope por hora. 5) Host registrado en otra ruta.

**Arreglo.**

- Pausa: **esperar**. No borres `cooldown` ni hagas peticiones para «probar».
- Brave: `[FÍSICO → USUARIO]` abrir Brave con music.apple.com y la sesión iniciada.
- Extensión recargada: `[FÍSICO → USUARIO]` recargar también la pestaña de music.apple.com.
- Host: `~/Projects/applemusic-puente/instalar.sh` `[SEGURO]` (solo escribe el manifiesto) y después, en
  `brave://extensions`, quitar la extensión y volver a cargar `applemusic-ext/` `[FÍSICO → USUARIO]`.

**Verificación.** `pgrep -fc '[a]pplemusic-host'` = `1`; sin `cooldown`; en `lyrics.log` aparece
`pedido <id>` y luego `letra <id> (…)`; `/status` → `lyrics_v:2`.

**Referencia.** HALLAZGOS › Uso de los servidores de Apple (riesgos y correcciones); HALLAZGOS › Apple Music /
letras; `applemusic-puente/applemusic-motion.py:128-220` (`cooldown_*`, `throttle`, `http`);
`applemusic-puente/applemusic-host.py:167-205` (`watch_requests`).

---

### S20 — El túnel a la sala está caído

**Síntoma.** La TV muestra un error o se queda en blanco, la metadata de Bluetooth no llega, o
`curl http://127.0.0.1:8790/bt` no responde.

**Comprobaciones.**

```sh
systemctl --user is-active ahora-sala-tunnel
journalctl --user -u ahora-sala-tunnel -n 20 --no-pager -o cat
curl -s --max-time 3 http://127.0.0.1:8790/bt | jq -c '{connected,status}'
cd ~/Projects/ahora-suena && ./ahora_despertar.py --solo-comprobar --json | tail -n 1
sala <<'EOF'
curl -s -o /dev/null -w 'pagina=%{http_code}\n' --max-time 3 'http://127.0.0.1:8780/'
ss -ltn | grep -E ':8780\b'
EOF
```

| Salida | Causa |
|---|---|
| `No route to host` / `Connection timed out` y `"sala": false` | La sala está apagada. Es normal: el túnel reintenta cada 10 s y el encendido lo reconecta en cuanto la sala contesta. |
| `Host key verification failed` | La huella SSH de la sala cambió (por ejemplo, tras reinstalarla) |
| `Permission denied (publickey)` | La llave no está autorizada en la sala |
| `remote port forwarding failed for listen port 8780` | Una sesión SSH vieja sigue ocupando el 8780 en la sala |
| `bind … 8790: Address already in use` | Algo ocupa el 8790 local |
| `pagina=200` en la sala, pero la TV en blanco | El túnel está bien: la página o el Brave están trabados → R03 |

**Arreglo.**

- Reconectar `[TV PARPADEA]` (el túnel no lleva audio): `systemctl --user restart ahora-sala-tunnel`.
- Puerto 8780 ocupado en la sala: esperar unos 30 s (`ServerAliveInterval=10` × 3) a que caiga la sesión vieja y
  reconectar.
- Huella o llave: `[FÍSICO → USUARIO]` conectarse una vez a mano para aceptar la huella, o copiar la llave.

**Verificación.** `curl -s http://127.0.0.1:8790/bt` devuelve JSON y en la sala `pagina=200`.

**Referencia.** `ahora-sala-tunnel.service`; `ahora_despertar.py:328-338` (`reconectar_tunel`); HALLAZGOS › PC de
la sala / TV › «Arranque lento de la sala» (el túnel se reconecta al despertar).

---

### S21 — La TV muestra la pantalla de espera aunque suena música

**Síntoma.** Suena música, pero la TV sigue en la pantalla de espera, que invita a elegir la bocina.

**Comprobaciones.**

```sh
curl -s http://127.0.0.1:8780/status | jq -c '{active,paused,source,title}'
curl -s http://127.0.0.1:8791/status | jq -c '{connected,playing,title}'
curl -s http://127.0.0.1:8790/bt | jq -c '{connected,status,title}'
busctl --user get-property org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player PlaybackStatus
systemctl --user is-active ahora-suena
```

| Salida | Causa |
|---|---|
| Todo `false` / `stopped`, y el AV suena | El iPhone eligió el Yamaha directo (nombre `RX-V477 …`) y la API YNC no responde en la IP de `AHORA_AV_URL` (fija) → elegir «Sala (Yamaha)», o S03 |
| `/bt` sin respuesta | Túnel caído → [S20](#s20--el-túnel-a-la-sala-está-caído) |
| `ahora-suena` ≠ `active` | El servidor se cayó (`Restart=on-failure`): mira su registro |
| `/status` con `active:true` y la TV en espera | Página trabada → R03 |
| El iPhone suena en otro equipo | No es este sistema |

**Arreglo.** Según la causa: `[FÍSICO → USUARIO]` elegir «Sala (Yamaha)»; S20; `systemctl --user start ahora-suena`
si está parado `[SEGURO]`; R03.

**Verificación.** `/status` → `active:true` y la TV muestra la canción en ≤ 1 s.

**Referencia.** `ahora_suena.py:250-321` (`bridge_get`, `av_get`, `read_source`), `:324-352` (`poll_mpris`).

---

### S22 — Cambié el código y no se nota

**Síntoma.** Se hizo un arreglo (commit o archivo nuevo), pero el comportamiento sigue igual.

**Comprobaciones.** [R08](#r08--comprobar-que-cada-servicio-corre-el-código-actual). Para la sala, compara el script
instalado con el del repositorio:

```sh
for f in ahora-sala-kiosk ahora-bt ahora-sala-play ahora-hide-pointer; do
  printf '%s ' "$f"; sala <<EOF
md5sum < "\$HOME/.local/bin/$f" | cut -c1-12
EOF
  md5sum < ~/Projects/ahora-suena/sala/$f | cut -c1-12
done
```

(Cada archivo da dos sumas: la de la sala y la del repositorio. Deben coincidir.)

| Salida | Causa |
|---|---|
| R08: `cambió después del arranque` | El servicio corre el código anterior |
| Sumas distintas | El script de la sala no se copió |
| Script del kiosco igual, pero el comportamiento viejo | El bucle `sh` que ya corre no relee el archivo |
| Cambio solo en `web/index.html` | El servidor lo sirve sin caché (`no-cache`), pero la página abierta en la TV es la vieja |

**Arreglo.** Servicio: R02 `[CORTA LA MÚSICA]` si es el puente o shairport. Sala: copiar el script a
`~/.local/bin/` y, para el kiosco, R03 opción B; para `ahora-bt`, `systemctl --user restart ahora-bt` en la sala
(sin iPhone por Bluetooth). Página: R03 opción A.

### S23 — La TV no se pone en la entrada de la sala

**Síntoma.** Al elegir la bocina la TV se enciende, pero se queda en otra entrada o en una app (no en HDMI 1).

**Comprobaciones.**

```sh
journalctl --user -u ahora-av-bridge -u ahora-airplay1-sala -u ahora-airplay-sala --since -10min | grep 'ahora-tv\|TV'
cd ~/Projects/ahora-suena && ./ahora_tv.py estado     # con la TV encendida: app en primer plano
./ahora_tv.py entradas                                # en qué HDMI está conectado el AV
```

| Salida | Causa |
|---|---|
| `TV sin vincular` | Falta la clave (primera vez, o se borró `~/.local/share/ahora-suena/tv-lg.json`) |
| `la TV rechazó la clave guardada` | La TV se restableció o se borraron sus dispositivos vinculados |
| `no se pudo poner en HDMI_1 tras 60 s (no contesta)` | La TV no despertó (WoL: «Encender por red» en la TV) o su IP cambió (`AHORA_TV_HOST`) |
| `estado` da `com.webos.app.hdmi2` cuando se ve la sala | La sala no está en HDMI 1: ajustar `AHORA_TV_ENTRADA` |
| `ahora_tv no carga` en el doctor | Falta el módulo `websockets` de Python (`pacman -S python-websockets`) |

**Arreglo.** `[FÍSICO → USUARIO]` con la TV encendida, `./ahora_tv.py vincular` y aceptar el aviso con el control
(una vez). Entrada distinta: `AHORA_TV_ENTRADA=HDMI_2` en `ahora.env` y reiniciar el puente sin música
(`ahora-doctor esperar-y-reiniciar ahora-av-bridge`: lee `ahora.env` solo al arrancar; shairport lo relee en cada
despertar). Para no tocar la entrada: `AHORA_TV_ENTRADA=`.

**Verificación.** R08 sin avisos; sumas iguales.

**Referencia.** HALLAZGOS › PC de la sala / TV › «Ventanas acumuladas del kiosco» (un `sh` en marcha no relee los
cambios).

---

## 4. Recetas seguras

### R00 — Diagnóstico rápido (solo lectura)

No cambia nada. Primero define lo de R01. Las IPs no se imprimen (solo `ip-ok` o `LINK-LOCAL`).

```sh
cd ~/Projects/ahora-suena || exit 1
envv() { sed -n "s/^$1=//p" ahora.env | tail -n 1 | sed 's/^"\(.*\)"$/\1/'; }
SSHCFG=$(envv AHORA_SSH_CONFIG); SALA=$(envv AHORA_SALA_HOST)
sala() { ssh -F "$SSHCFG" -o BatchMode=yes -o ConnectTimeout=5 "$SALA" sh -s; }
pide() { r=$(curl -s --max-time 3 "$1"); if [ -n "$r" ]; then printf '%s\n' "$r" | jq -c "$2"; else echo "SIN RESPUESTA"; fi; }
echo "== servicios PC"
for u in ahora-av-bridge ahora-suena ahora-airplay-sala ahora-airplay1-sala ahora-sala-tunnel; do
  printf '%-22s %s\n' "$u" "$(systemctl --user is-active "$u")"
done
printf '%-22s %s\n' avahi-daemon "$(systemctl is-active avahi-daemon)"
echo "== puente";   pide http://127.0.0.1:8791/status '{connected,playing,pos,duration,title}'
echo "== servidor"; pide http://127.0.0.1:8780/status '{active,paused,source,title,lyrics_v,cover_src,ritmo}'
echo "== túnel";    pide http://127.0.0.1:8790/bt '{connected,status}'
echo "== mDNS (_raop)"
timeout 10 avahi-browse -rtp _raop._tcp | awk -F';' '$1=="=" && $3=="IPv4" {sub(/^[0-9A-Fa-f]+\\064/,"",$4); print $4, "puerto", $9, ($8 ~ /^169\.254\./ ? "LINK-LOCAL" : "ip-ok")}' | sort -u
echo "anuncio del puente: $(pgrep -fc '[a]vahi-publish-service .*_raop._tcp 5200')"
echo "== Apple"
[ -f ~/.cache/maclock/applemusic/cooldown ] && jq -c '{status,source,level,faltan_s:((.until - now)|floor)}' ~/.cache/maclock/applemusic/cooldown || echo "sin cooldown"
echo "host de la extensión: $(pgrep -fc '[a]pplemusic-host')   pedidos sin recoger: $(ls ~/.cache/maclock/applemusic/want | wc -l)"
echo "== encendido"; ./ahora_despertar.py --solo-comprobar --json 2>/dev/null | tail -n 1
echo "== sala"
sala <<'EOF'
echo "ahora-bt=$(systemctl --user is-active ahora-bt) bucle_kiosco=$(pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk') brave_kiosco=$(pgrep -fc '[/]app/brave/brave .*--kiosk')"
echo "pagina=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 'http://127.0.0.1:8780/')"
DISPLAY=:0 xrandr 2>/dev/null | awk '/ connected/{o=$1} /\*/{for(i=2;i<=NF;i++) if($i~/\*/) {print "salida="o, "modo="$1, "hz="$i; exit}}'
echo "sink=$(LC_ALL=C pactl info 2>/dev/null | sed -n 's/^Default Sink: //p')"
EOF
```

Salida sana con música por el puente (valores de ejemplo):

```text
== servicios PC
ahora-av-bridge        active
ahora-suena            active
ahora-airplay-sala     active
ahora-airplay1-sala    inactive
ahora-sala-tunnel      active
avahi-daemon           active
== puente
{"connected":true,"playing":true,"pos":151.052,"duration":175.192,"title":"<título>"}
== servidor
{"active":true,"paused":false,"source":"avb","title":"<título>","lyrics_v":2,"cover_src":"apple-<album>","ritmo":{"fuerza":1.0}}
== túnel
{"connected":false,"status":"stopped"}
== mDNS (_raop)
<AHORA_AIRPLAY_NAME> puerto 7000 ip-ok
RX-V477\032<SUFIJO> puerto 1026 ip-ok
Sala\032\040Yamaha\041 puerto 5200 ip-ok
anuncio del puente: 1
== Apple
sin cooldown
host de la extensión: 1   pedidos sin recoger: 0
== encendido
{"tv": true, "sala": true, "av": true, "av_power": "On"}
== sala
ahora-bt=active bucle_kiosco=1 brave_kiosco=1
pagina=200
salida=HDMI-0 modo=1920x1080 hz=60.00*
sink=alsa_output.pci-0000_00_01.1.hdmi-stereo
```

`avahi-browse -p` escapa los nombres: `\032` es un espacio, `\040` es `(` y `\041` es `)`. Con la sala apagada, la
parte `== sala` falla con `No route to host`, y es normal.

### R01 — Preparar el shell: variables y función `sala`

Funciona en zsh y en bash. No usa `source ahora.env`, porque ese archivo tiene sintaxis de systemd y puede romper
el shell (p. ej. `AHORA_BRIDGE_NAME=Sala (Yamaha)` sin comillas).

```sh
cd ~/Projects/ahora-suena
envv() { sed -n "s/^$1=//p" ~/Projects/ahora-suena/ahora.env | tail -n 1 | sed 's/^"\(.*\)"$/\1/'; }
SSHCFG=$(envv AHORA_SSH_CONFIG); SALA=$(envv AHORA_SALA_HOST)
sala() { ssh -F "$SSHCFG" -o BatchMode=yes -o ConnectTimeout=5 "$SALA" sh -s; }
# uso:
sala <<'EOF'
uptime -p
EOF
```

`<<'EOF'` (con comillas) evita que el shell local expanda `$…` antes de mandarlo; dentro va un script `sh` normal
que corre en la sala.

### R02 — Esperar a que no haya música y reiniciar un servicio

```sh
sin_sesion() {
  b=$(curl -s --max-time 2 http://127.0.0.1:8791/status | jq -r '.connected')
  s=$(curl -s --max-time 2 http://127.0.0.1:8780/status | jq -r '.active')
  t=$(curl -s --max-time 2 http://127.0.0.1:8790/bt | jq -r '.status')
  m=$(busctl --user get-property org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 org.mpris.MediaPlayer2.Player PlaybackStatus 2>/dev/null)
  echo "$(date +%T) puente.connected=${b:-?} servidor.active=${s:-?} bt.status=${t:-?} shairport=${m:-?}"
  [ "$b" != "true" ] && [ "$s" != "true" ] && [ "$t" != "playing" ] && case "$m" in *Playing*) false;; *) true;; esac
}
esperar_silencio() {
  while :; do
    until sin_sesion; do sleep 30; done
    sleep 5
    sin_sesion && return 0          # segunda comprobación: una sesión pudo empezar en esos 5 s
  done
}
# ejemplo: reiniciar el puente
esperar_silencio && systemctl --user restart ahora-av-bridge
```

- Ojo: con jq, `.connected // "x"` trata `false` como vacío. Por eso se compara con `"true"`.
- Si el servicio está caído, su `curl` sale vacío (`?`) y cuenta como «sin sesión» para ese servicio. Los otros
  tres siguen vigilando.
- Si tu entorno no permite esperas largas en primer plano, corre `esperar_silencio && …` en segundo plano y revisa su
  salida. No la acortes ni te saltes la espera.
- Después de reiniciar el puente: `journalctl --user -u ahora-av-bridge -n 5 --no-pager -o cat` debe mostrar
  `puente «Sala (Yamaha)» en :5200 → Yamaha …:<puerto>` y `Established under name`.

### R03 — Recargar el kiosco de la sala sin apilar ventanas

`[TV PARPADEA]`: no corta el audio (el audio no pasa por Brave), pero la página desaparece unos 5 s.

**Opción A: solo recargar Brave** (página vieja, ventana en blanco). El bucle del kiosco limpia la sesión guardada y
lo vuelve a abrir en ~3 s:

```sh
sala <<'EOF'
pkill -f '[/]app/brave/brave .*--kiosk'
sleep 10
echo "bucle=$(pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk') brave=$(pgrep -fc '[/]app/brave/brave .*--kiosk')"
EOF
```

Sano: `bucle=1 brave=1`.

**Opción B: relanzar el bucle** (script nuevo, bucles de más, resolución mal). Mata los bucles y los Brave del
kiosco, y lanza una sola copia nueva, separada de la sesión SSH:

```sh
sala <<'EOF'
pkill -f '^/bin/sh .*[a]hora-sala-kiosk'
pkill -f '^sh -c .*[a]hora-sala-kiosk'
pkill -f '[/]app/brave/brave .*ahora-kiosk'; sleep 3; pkill -9 -f '[/]app/brave/brave .*ahora-kiosk'
DISPLAY=:0 setsid -f "$HOME/.local/bin/ahora-sala-kiosk" >/dev/null 2>&1 </dev/null
sleep 15
echo "bucle=$(pgrep -fc '^/bin/sh .*[a]hora-sala-kiosk') brave=$(pgrep -fc '[/]app/brave/brave .*--kiosk')"
export DISPLAY=:0
for w in $(xprop -root _NET_CLIENT_LIST | grep -o '0x[0-9a-f]*'); do xprop -id "$w" WM_NAME; done | grep -c '"Ahora suena"'
EOF
```

Sano: `bucle=1 brave=1` y `1` ventana. El candado (`flock -w 90`) impide una segunda copia. Si la resolución cambia,
hazlo solo sin sesión (S14).

### R04 — Medir el CPU de la sala

Solo lectura. Mide 60 s del CPU total (de `/proc/stat`) y lista los procesos que más gastan.

```sh
sala <<'EOF'
read -r _ u n s i w q sq st _ < /proc/stat; t1=$((u+n+s+i+w+q+sq+st)); i1=$((i+w))
sleep 60
read -r _ u n s i w q sq st _ < /proc/stat; t2=$((u+n+s+i+w+q+sq+st)); i2=$((i+w))
echo "cpu_total=$(( 100*((t2-t1)-(i2-i1))/(t2-t1) ))%"
top -b -n 2 -d 5 -o %CPU | awk '/^top -/{n++} n==2' | sed -n '7,14p'
for z in /sys/class/hwmon/hwmon*; do printf '%s %s\n' "$(cat $z/name)" "$(cat $z/temp1_input 2>/dev/null)"; done
EOF
```

Para comparar con el pulso prendido o apagado, mide una vez con cada estado (`curl -s -d off|on
http://127.0.0.1:8780/ritmo`) y **déjalo prendido** al terminar. `ps -o pcpu` no sirve para esto: da el promedio
desde que arrancó el proceso.

### R05 — Probar el Wake-on-LAN

Requisitos: **sin sesión** (R02), la sala **apagada** (S5, no suspendida) y al menos 30 s desde que se apagó (a los
12 s todavía no estaba en S5). Apagar la sala corta la música si suena por Bluetooth o shairport.

```sh
cd ~/Projects/ahora-suena
./ahora_despertar.py --solo-comprobar --json | tail -n 1          # debe decir "sala": false
# 1) solo el paquete mágico a la sala (no toca la TV ni el AV; no imprime la MAC)
python3 -c 'import ahora_despertar as D; D.cargar_env(); [D.enviar_wol(m) for m in D.macs(D.cfg("AHORA_SALA_MAC"))]; print("enviado")'
# 2) esperar hasta 90 s a que conteste el SSH
for i in $(seq 1 90); do
  python3 -c 'import ahora_despertar as D, sys; D.cargar_env(); sys.exit(0 if D.sala_encendida() else 1)' && { echo "sala arriba a los ${i} s"; break; }
  sleep 1
done
```

Esperado: `sala arriba a los ~20–30 s`. Si a los 90 s no contesta, sigue con [S12](#s12--la-tv-la-pc-de-la-sala-o-el-av-no-encienden).
Prueba de punta a punta (todo apagado y el usuario elige «Sala (Yamaha)»): en el registro del puente aparece
`AV encendida a los ~1–3 s`, `TV … ~4–14 s` y `PC de la sala … ~21–29 s`.

Para apagar la sala antes de la prueba (sin sesión y con permiso del usuario):

```sh
sala <<'EOF'
export DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus
dbus-send --session --print-reply --dest=org.gnome.SessionManager /org/gnome/SessionManager org.gnome.SessionManager.RequestShutdown >/dev/null && echo apagando
EOF
```

### R06 — Ver la IP y el puerto del receptor por mDNS

Solo lectura. El anuncio del propio puente copia el TXT del Yamaha (`am=RX-V477`), pero usa el puerto 5200: hay que
descartarlo.

```sh
timeout 10 avahi-browse -rtp _raop._tcp \
  | awk -F';' -v modelo="${AHORA_AV_MODEL:-RX-V477}" '$1=="=" && $3=="IPv4" && $10 ~ ("\"am=" modelo "\"") && $9 != 5200 {print "receptor", $8, "puerto", $9, ($8 ~ /^169\.254\./ ? "LINK-LOCAL" : "ip-ok")}' \
  | sort -u
```

| Salida | Significado |
|---|---|
| `receptor <IP_DEL_RECEPTOR> puerto 1026 ip-ok` | Sano. El puerto puede ser 1024, 1026… |
| `… LINK-LOCAL` | Perdió el DHCP → S03 |
| Nada | El AV no está en la red (apagado sin «Network Standby», desenchufado) |

La IP que imprime es dato de la casa: no la copies a archivos versionados. Lo que usa el puente:
`journalctl --user -u ahora-av-bridge -o cat | grep -E 'AV en|cambió de puerto|puente «' | tail -n 3`.

### R07 — Correr los tests

Seguros: usan mocks y puertos efímeros (`127.0.0.1:0`), no tocan los servicios ni piden nada a Apple ni a la red.
Para no tocar el antirrebote real, se apunta `XDG_RUNTIME_DIR` a una carpeta temporal.

```sh
cd ~/Projects/ahora-suena
XDG_RUNTIME_DIR=$(mktemp -d) python3 -m unittest discover -s tests -v
```

Esperado (2026-12-07): `Ran 60 tests` y `OK`. Archivos: `tests/test_despertar.py` (encendido, mDNS, puerto, túnel),
`tests/test_ritmo.py` (pulso), `tests/test_duo.py` (lados de dueto), `tests/test_robustez.py` (entidades, vigía del
anuncio).

### R08 — Comprobar que cada servicio corre el código actual

Solo lectura. Compara la hora de arranque de cada servicio con la de modificación de los archivos que carga.

```sh
codigo_cargado() {
  u=$1; shift
  ini=$(date -d "$(systemctl --user show -p ActiveEnterTimestamp --value "$u")" +%s)
  for f in "$@"; do
    if [ "$(stat -c %Y "$f")" -gt "$ini" ]; then echo "$u: $f cambió después del arranque (código sin cargar)"; else echo "$u: ok $f"; fi
  done
}
cd ~/Projects/ahora-suena
codigo_cargado ahora-av-bridge ahora_av_bridge.py ahora_despertar.py ahora_ritmo.py
codigo_cargado ahora-suena ahora_suena.py ~/Projects/applemusic-puente/applemusic-motion.py ~/Projects/applemusic-puente/applemusic-lyrics.py
codigo_cargado ahora-airplay-sala shairport-sync.conf ahora_despertar.py
```

`web/index.html` no aparece porque se sirve del disco en cada petición: basta con recargar la página (R03 opción A).
Para reiniciar un servicio con código sin cargar: R02.

---

## 5. Huecos conocidos (sin diagnóstico fácil)

- **Volumen y ruta directa al Yamaha con IP fija**: `ahora_suena.py` usa `AHORA_AV_URL` tal cual (`:174-197`,
  `:280-297`). Si el AV cambia de IP, el volumen desaparece y la ruta directa falla sin aviso en el registro.
- **Sin RPM del ventilador**: la sala no las expone; solo se ven en la BIOS.
- **Desfases**: no hay medición automática; se ajustan de oído.
- **Lados de dueto**: la regla de la app del iPhone se dedujo de implementaciones de terceros. No hay forma
  automática de compararla con el iPhone.
- **Reiniciar avahi-daemon con sesión activa**: no se sabe si corta el audio.
- **Estado de la extensión**: solo se ve indirectamente (proceso `applemusic-host`, `want/` sin recoger,
  `lyrics.log`).
- **PipeWire trabado**: el sink sale `RUNNING`, así que solo se nota al oído.
