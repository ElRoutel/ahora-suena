# Yamaha RX-V477: control por la red (YNC)

Cómo se habla con el receptor desde la PC 1, qué comandos usa ahora-suena y qué hace `ahora_av.py`.

Leyenda de la columna **Fuente**:

| Marca | Qué quiere decir |
|---|---|
| **probado** | ya se usó contra este AV (código del repo o HALLAZGOS) |
| **público** | sale de cómo funciona YNC en los RX-V de esa época; falta confirmarlo con este AV (`ahora_av.py desc`) |

## 1. La API en una línea

```
POST http://<IP-DEL-AV>/YamahaRemoteControl/ctrl
Content-Type: text/xml
<YAMAHA_AV cmd="GET|PUT"> …ruta en etiquetas anidadas… </YAMAHA_AV>
```

- Puerto 80, sin contraseña ni vinculación (a diferencia de la TV LG).
- `GET`: la hoja de la ruta lleva `GetParam`. `PUT`: lleva el valor.
- Respuesta: `<YAMAHA_AV rsp="GET" RC="0">…</YAMAHA_AV>`. `RC="0"` es éxito; cualquier otro número es error
  (en la práctica 2–4 = «eso no existe en este modelo / en este estado» o «valor no válido»; el significado exacto de
  cada código no está confirmado).
- Apagado (Standby) **solo** contesta si en el AV está *Setup → Network → Network Standby = On* (**probado**).
- El propio AV publica su lista completa de funciones en `http://<IP>/YamahaRemoteControl/desc.xml`.
  `ahora_av.py desc` la baja, la guarda en `docs/yamaha-rx-v477-desc.xml` y lista sus rutas: con eso las filas
  **público** de abajo se pueden pasar a **probado** o tachar.

Ejemplo con curl (lo mismo que hace `ahora_av.py estado`):

```sh
curl -s -m5 -X POST -H 'Content-Type: text/xml' \
  -d '<YAMAHA_AV cmd="GET"><Main_Zone><Basic_Status>GetParam</Basic_Status></Main_Zone></YAMAHA_AV>' \
  http://192.168.1.141/YamahaRemoteControl/ctrl
```

## 2. Dónde está el AV (IP)

La IP del AV **no es fiable** (ver §6), así que nada del repo la fija:

| Paso | Cómo | Notas |
|---|---|---|
| 1. mDNS | `avahi-browse -rpt _raop._tcp \| grep RX-V477` | El AV se anuncia por AirPlay con `am=RX-V477`. El puente se anuncia igual pero en el puerto 5200: se descarta. Si sale `169.254.x.x`, perdió el DHCP. |
| 2. Respaldo | `AHORA_AV_HOST` o la IP de `AHORA_AV_URL` en `ahora.env` | Última IP conocida: 192.168.1.141 (reserva DHCP en el router). |
| 3. A mano | `ahora_av.py --host 192.168.1.141 estado` | Se salta mDNS y `ahora.env`. |

`ahora_av.py ip` hace los pasos 1 y 2 (la misma función `av_host()` de `ahora_despertar.py` que usa el puente).

## 3. Comandos

### Encendido

| Qué | Método y ruta | Valor | Fuente | `ahora_av.py` |
|---|---|---|---|---|
| Estado general | GET `Main_Zone/Basic_Status` | `GetParam` | probado | `estado` |
| Encender | PUT `Main_Zone/Power_Control/Power` | `On` | probado | `encender` |
| Apagar (Standby) | PUT `Main_Zone/Power_Control/Power` | `Standby` | probado (también por 169.254, RC=0) | `apagar` |
| Alternar | PUT `Main_Zone/Power_Control/Power` | `On/Standby` | público | `ync PUT Main_Zone/Power_Control/Power On/Standby` |
| Todo el equipo | PUT `System/Power_Control/Power` | `On` / `Standby` | público | `ync PUT System/Power_Control/Power Standby` |
| Sleep | PUT `Main_Zone/Power_Control/Sleep` | `Off`, `30 min`, `60 min`, `90 min`, `120 min` | público | `ync PUT Main_Zone/Power_Control/Sleep "30 min"` |

### Volumen y mute

| Qué | Método y ruta | Valor | Fuente | `ahora_av.py` |
|---|---|---|---|---|
| Leer volumen | GET `Main_Zone/Basic_Status` → `Volume/Lvl` | `<Val>-370</Val><Exp>1</Exp>` = −37.0 dB | probado | `volumen` |
| Poner volumen | PUT `Main_Zone/Volume/Lvl` | `<Val>-350</Val><Exp>1</Exp><Unit>dB</Unit>` | público | `volumen -35` |
| Subir / bajar | igual, con el valor calculado | pasos de 0.5 dB (Val múltiplo de 5) | público | `volumen subir 2`, `volumen bajar` |
| Leer mute | GET `Basic_Status` → `Volume/Mute` | `On` / `Off` | probado | `estado` |
| Poner mute | PUT `Main_Zone/Volume/Mute` | `On`, `Off`, `On/Off` | público | `mute on`, `mute off`, `mute` (alterna) |

Rango del RX-V477: **−80.0 a +16.5 dB** (probado). `ahora_av.py` no deja pasar de `AHORA_AV_VOL_MAX`
(−10 dB si no está en `ahora.env`) salvo con `--forzar`, para que un error de dedo no mande el AV a +16 dB.

### Entradas y escenas

| Qué | Método y ruta | Valor | Fuente | `ahora_av.py` |
|---|---|---|---|---|
| Entrada actual | GET `Basic_Status` → `Input/Input_Sel` | `AirPlay`, `HDMI1`… | probado (lectura) | `entrada` |
| Lista de entradas | GET `Main_Zone/Input/Input_Sel_Item` | `Item_1…`: `Param`, `Title`, `RW` | público | `entradas` |
| Cambiar entrada | PUT `Main_Zone/Input/Input_Sel` | el `Param` exacto de la lista | público | `entrada HDMI1`, `entrada airplay` |
| Lista de escenas | GET `Main_Zone/Scene/Scene_Sel_Item` | `Scene 1`…`Scene 4` con su nombre | público | `escenas` |
| Cargar escena | PUT `Main_Zone/Scene/Scene_Load` | `Scene 1`…`Scene 4` | público | `escena 1`, `escena tv` |

`entrada` y `escena` aceptan el nombre sin importar mayúsculas, espacios o guiones bajos (`hdmi 1`, `net_radio`)
porque primero leen la lista del AV y mandan el `Param` exacto. Las entradas del RX-V477 (HDMI1–5, AV, AUDIO,
TUNER, USB, NET RADIO, SERVER, AirPlay…) salen de `ahora_av.py entradas`; no las copio aquí sin verlas.

### Sonido, sistema y red

| Qué | Método y ruta | Valor | Fuente | `ahora_av.py` |
|---|---|---|---|---|
| Programa de sonido | `Basic_Status` → `Surround/Program_Sel/Current` | `Sound_Program`, `Straight` | público | `estado` |
| Straight | PUT `Main_Zone/Surround/Program_Sel/Current/Straight` | `On` / `Off` | público | `ync PUT …/Straight On` |
| Pure Direct | PUT `Main_Zone/Sound_Video/Pure_Direct/Mode` | `On` / `Off` | público | `ync PUT …/Mode On` |
| Modelo y versión | GET `System/Config` | `Model_Name`, `Version` | público | `info` |
| Red | GET `System/Misc/Network/Info` | IP, puerta, DNS, MAC | probado | `info` |
| Network Standby | GET/PUT `System/Misc/Network/Network_Standby` | `On` / `Off` | probado (lectura; PUT público) | `standby-red [on\|off]` |
| HDMI en standby | GET `System/Sound_Video/HDMI/Standby_Through_Info` | `On` / `Off` | probado (lectura) | `ync GET …` |
| Lo que suena por AirPlay | GET `AirPlay/Play_Info` | `Song`, `Artist`, `Album`, `Playback_Info` | probado | `ync GET AirPlay/Play_Info` |

Notas de HALLAZGOS: el texto de `Play_Info` viene escapado dos veces (`&amp;amp;`); en red, el `desc.xml` del
RX-V477 solo expone `Network_Name`, `Network_Standby` y `DMC_Control` (no hay forma de renovar el DHCP por YNC).

## 4. Lo que el repo ya hace con el AV

| Pieza | Qué manda | Cuándo |
|---|---|---|
| `ahora_despertar.py` | GET `Basic_Status`; PUT `Power On` si dice `Standby` | al elegir «Sala (Yamaha)» o «Sala (AirPlay 1)»; `AHORA_DESPERTAR=0` lo apaga |
| `ahora_av_bridge.py` | (vía ahora_despertar) `Power On` si el AV no acepta la conexión | el puente reintenta hasta `AHORA_AV_ESPERA` (20 s) |
| `ahora_suena.py` | GET `Basic_Status` (volumen/mute en pantalla), GET `AirPlay/Play_Info` | cada 1 s sonando, cada 10 s en reposo |
| `ahora_av.py` | lo de §3, a mano, y el switch de §5 | cuando tú lo corres (o tu tecla / botón) |

Nada del repo cambia la entrada del AV ni lo apaga solo. `ahora_av.py` tampoco lo hace por su cuenta; deja
`apagar_av()` y `estado()` para usarlos desde otros scripts si algún día se quiere.

## 5. AirPlay de la PC 1 directo al AV

Es la ruta PC 1 → Yamaha sin pasar por el puente ni por la sala (Apple Music en Brave, o cualquier sonido de la
PC 1, saliendo por una salida AirPlay de PipeWire).

**Por qué se prende el AV solo.** Con *Network Standby = On*, el Yamaha se enciende y se pasa a la entrada AirPlay
en cuanto alguien le abre una sesión AirPlay. Eso no lo hace ningún script del repo: lo hace el propio AV, así que
`AHORA_DESPERTAR=0` no lo frena. Si la salida del Yamaha es la **salida por defecto** de la PC 1, cualquier sonido
(Brave, una notificación) abre la sesión y lo prende. Esto es una deducción: no lo he visto pasar en tu PC.

### El switch: `ahora_av.py salida`

| Comando | Qué hace |
|---|---|
| `salida on` | carga `module-raop-discover` en PipeWire, espera (hasta `AHORA_PC_AV_ESPERA`, 15 s) a que aparezca la salida AirPlay del RX-V477, enciende el AV por YNC, intenta ponerlo en la entrada AirPlay y deja esa salida por defecto, moviendo lo que esté sonando |
| `salida off` | vuelve a la salida de la PC que había antes (o `AHORA_PC_SINK`), mueve lo que suena, suspende la salida del Yamaha (cierra la sesión AirPlay), descarga `module-raop-discover` y manda el AV a Standby (`--sin-apagar` para no apagarlo) |
| `salida` | alterna entre los dos |
| `salida estado [--json]` | salida activa, si el AirPlay de PipeWire está cargado y si el AV está encendido |

Con `off`, la PC 1 ya no ve ninguna bocina AirPlay, así que nada en ella puede mandarle audio al AV ni prenderlo.
El puente «Sala (Yamaha)» y el iPhone siguen funcionando igual: no pasan por PipeWire. La salida del puente (que
también aparece como AirPlay en la PC) nunca se elige como «la del AV».

**Requisito: que solo el switch cargue el módulo.** Si `module-raop-discover` viene de un archivo de
configuración, `pactl unload-module` no lo puede quitar y `salida off` lo avisa («sigue cargado»). Para revisarlo:

```sh
grep -rl raop ~/.config/pipewire/ /etc/pipewire/ 2>/dev/null   # el archivo que lo carga, si hay
pactl list short modules | grep raop                            # si está cargado ahora
```

Si aparece un archivo (por ejemplo `~/.config/pipewire/pipewire.conf.d/raop-discover.conf`), muévelo fuera de esa
carpeta y reinicia PipeWire (`systemctl --user restart pipewire pipewire-pulse`). Desde ahí lo carga y lo descarga
solo el switch. Ojo: tras reiniciar sesión el módulo arranca descargado, o sea en `off`.

Variables nuevas en `ahora.env` (todas opcionales): `AHORA_PC_SINK` (salida de la PC a la que volver si no hay una
guardada), `AHORA_PC_AV_SINK` (nombre exacto de la salida del Yamaha si no la encuentra sola),
`AHORA_PC_AV_ESPERA` (15). Usa `pactl` (paquete `libpulse`).

Para Hyprland (tecla) y Waybar (botón):

```ini
# ~/.config/hypr/hyprland.conf
bind = SUPER, F12, exec, ~/Projects/ahora-suena/ahora_av.py salida
```

```jsonc
// ~/.config/waybar/config.jsonc, dentro de "modules-right" agrega "custom/av"
"custom/av": {
  "exec": "~/Projects/ahora-suena/ahora_av.py salida estado --json",
  "return-type": "json",
  "interval": 10,
  "on-click": "~/Projects/ahora-suena/ahora_av.py salida; pkill -RTMIN+8 waybar",
  "signal": 8
}
```

`salida estado --json` ya trae `text` (PC o AV), `class` y `tooltip` para Waybar.

### Otras formas de que no se prenda

| Opción | Cómo | Qué pierdes |
|---|---|---|
| El switch en `off` | `ahora_av.py salida off` | nada; `on` lo regresa |
| Mandarlo a Standby después | `ahora_av.py apagar` | nada; se vuelve a prender con el siguiente AirPlay |
| Apagar *Network Standby* | `ahora_av.py standby-red off` o en el menú del AV | **todo** el encendido por red: YNC en standby, el puente y `ahora_despertar.py` ya no lo prenden |

No encontré en el repo ni en lo público de YNC un ajuste aparte de «encender al recibir AirPlay» en el RX-V477;
si existe, aparecerá en `ahora_av.py desc`.

**Si el problema es que el audio falla** (corta, no suena o tarda), lo que ya está documentado que afecta a
cualquier AirPlay hacia este AV:

- **IP 169.254**: el router le da una concesión DHCP de 60 s; si se le pasa una renovación, el AV cae a
  link-local unos minutos y la sesión se corta (§6).
- **Cortafuegos**: con el AV en 169.254, ufw tira los paquetes de tiempo que el AV inicia hacia la PC; sin ellos el
  AV no arranca el audio. El puente lo resolvió abriendo el flujo primero; no sé si la salida AirPlay de PipeWire hace algo así.
  Arreglo con sudo (no hecho): `sudo ufw allow in on <INTERFAZ_LAN> from 169.254.0.0/16`.

Para ver qué pasa en tu PC (solo lectura):

```sh
wpctl status | sed -n '/Sinks/,/Sources/p'           # ¿hay una salida RAOP/Yamaha y es la de por defecto (*)?
ls ~/.config/pipewire/pipewire.conf.d/ 2>/dev/null   # ¿qué archivo carga module-raop-discover?
journalctl --user -u pipewire --since '-1h' | grep -i raop
./ahora_av.py ip && ./ahora_av.py estado
```

## 6. Problemas conocidos

| Síntoma | Causa | Qué hacer |
|---|---|---|
| No contesta en su IP; mDNS lo muestra en 169.254.x.x | concesión DHCP de 60 s; a veces no renueva a tiempo | esperar (vuelve solo en minutos) o desenchufarlo ~10 s. Pendiente: subir la concesión de la reserva en el router a horas/días |
| Apagado no contesta | *Network Standby* en Off | `ahora_av.py standby-red on` con el AV encendido, o en el menú |
| El puerto AirPlay cambia (1024 → 1026) | el AV lo cambia al reiniciarse | nada: el puente lo toma de mDNS |
| `RC` distinto de 0 | ruta que este modelo no tiene, o valor no válido | revisar con `ahora_av.py desc` |

La PC 1 tiene una dirección link-local de respaldo (`ipv4.link-local enabled`), así que YNC funciona también con el
AV en 169.254 (probado: standby aceptado con RC=0).

## 7. `ahora_av.py` en corto

```
ahora_av.py estado [--json]      ahora_av.py entradas
ahora_av.py encender             ahora_av.py entrada [HDMI1]
ahora_av.py apagar               ahora_av.py escenas
ahora_av.py volumen [-35]        ahora_av.py escena 1
ahora_av.py volumen subir|bajar [dB]
ahora_av.py mute [on|off]        ahora_av.py info
ahora_av.py standby-red [on|off] ahora_av.py ip
ahora_av.py desc [archivo]       ahora_av.py ync GET|PUT ruta [valor]
ahora_av.py salida [on|off|estado]   (switch PC 1 → AV, §5)
```

Opción global `--host IP`. Variables de `ahora.env`: `AHORA_AV_URL`, `AHORA_AV_HOST`, `AHORA_AV_MODEL`
(las mismas de siempre) y las nuevas `AHORA_AV_VOL_MAX` (−10 por defecto), `AHORA_PC_SINK`, `AHORA_PC_AV_SINK` y `AHORA_PC_AV_ESPERA`,
todas opcionales.
Pruebas con un Yamaha falso: `python3 -m unittest tests.test_ahora_av -v`.
