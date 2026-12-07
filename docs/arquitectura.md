# Arquitectura de «Ahora suena»

Versión gráfica: [arquitectura.svg](arquitectura.svg).

![Mapa de arquitectura](arquitectura.svg)

## Mapa (Mermaid)

Colores de las flechas: **azul** audio, **verde** metadata/estado, **morado punteado** control y autenticación,
**naranja** página web/imagen, **gris punteado** túnel SSH.

```mermaid
flowchart LR
    subgraph IPH["iPhone · Apple Music"]
        BTo["(a) Bluetooth → «Sala TV»"]
        AP2["(b) AirPlay 2 → «PC 1»"]
        AP1["(c) AirPlay 1 → «Sala (Yamaha)»"]
        APD["(d) AirPlay directo al Yamaha<br/>(respaldo)"]
    end

    subgraph PC1["PC 1 · servicios de usuario systemd"]
        SHA["shairport-sync (AirPlay 2)<br/>ahora-airplay-sala.service<br/>stdout S16_LE 44.1 kHz · MPRIS"]
        BRI["ahora_av_bridge.py<br/>ahora-av-bridge.service<br/>RTSP :5200 → Yamaha :1024 · UDP ×3<br/>lee progress/DMAP/FLUSH/sincronía<br/>HTTP 127.0.0.1:8791/status"]
        AS["ahora_suena.py<br/>ahora-suena.service · 127.0.0.1:8780<br/>fuente: bt › airplay › avb › av<br/>caché ~/.cache/ahora-suena"]
        ML["MacLock: applemusic-motion.py / -lyrics.py<br/>Brave + extensión v1.4<br/>want/&lt;songId&gt; → lyrics/&lt;songId&gt;.ttml"]
        DES["ahora_despertar.py<br/>(lo llaman el puente y shairport -B)<br/>WoL TV + sala · YNC Power On"]
        SSH["SSH a la sala<br/>tubería de audio + ahora-sala-tunnel.service<br/>-R 8780 · -L 8790"]
    end

    subgraph SALA["PC de la sala"]
        BT["ahora-bt.service<br/>bocina «Sala TV» · AVRCP<br/>127.0.0.1:8790/bt"]
        SSHD["sshd"]
        PLAY["ahora-sala-play<br/>búfer 0.3 s → pacat"]
        PW["PipeWire"]
        KIO["Brave en kiosco<br/>ahora-sala-kiosk · web/index.html"]
        HDMI["Salida HDMI"]
    end

    subgraph AVTV["Yamaha y TV"]
        YA["Receptor Yamaha RX-V477<br/>AirPlay 1 MFi · API YNC"]
        TV["TV LG"]
    end

    subgraph NUBE["Nube"]
        AM["Apple Music<br/>catálogo · portadas · TTML"]
        LRC["LRCLIB"]
    end

    %% (a) Bluetooth
    BTo -->|A2DP| PW
    BTo -->|AVRCP| BT
    BT -->|:8790| SSHD
    %% (b) AirPlay 2
    AP2 -->|AirPlay 2| SHA
    SHA -->|audio stdout| SSH
    SSH -->|ssh| SSHD
    SSHD --> PLAY
    PLAY -->|pacat| PW
    SHA -->|MPRIS| AS
    %% (c) puente
    AP1 -->|AirPlay 1| BRI
    BRI -->|RTSP + UDP| YA
    BRI <-.->|auth-setup MFi| YA
    BRI -->|:8791| AS
    %% (d) respaldo
    APD -.->|AirPlay 1| YA
    AS -.->|API YNC| YA
    %% enriquecer
    AS <-->|módulos + TTML| ML
    ML --> AM
    AS --> LRC
    %% pantalla
    AS <-.->|túnel :8780 / :8790| SSH
    SSH <-.->|túnel| SSHD
    SSHD -->|:8780 página| KIO
    KIO --> HDMI
    PW --> HDMI
    HDMI -->|HDMI| YA
    YA -->|HDMI| TV

    %% encendido automático (enlaces 25–29)
    BRI -.->|al conectar| DES
    SHA -.->|-B| DES
    DES -.->|WoL| TV
    DES -.->|WoL| SSHD
    DES -.->|YNC Power On| YA

    linkStyle 0,3,4,5,6,7,9,10,13,22 stroke:#2563EB,stroke-width:2px
    linkStyle 1,2,8,12,15,16,17 stroke:#16A34A,stroke-width:2px
    linkStyle 11,14 stroke:#9333EA,stroke-width:2px
    linkStyle 18,19 stroke:#64748B,stroke-width:2px
    linkStyle 25,26,27,28,29 stroke:#9333EA,stroke-width:2px
    linkStyle 20,21,23,24 stroke:#EA580C,stroke-width:2px
```

## Flujos

**(a) Bluetooth a la sala.** El iPhone se conecta a la PC de la sala como bocina «Sala TV» (`ahora-bt.service`:
agente de emparejamiento de BlueZ). El audio A2DP lo toma PipeWire y sale por HDMI. La metadata AVRCP
(`org.bluez.MediaPlayer1`: título, artista, álbum, posición exacta) se sirve en `127.0.0.1:8790/bt`, que llega a la
PC 1 por el túnel SSH (`-L 8790`). Da SharePlay.

**(b) AirPlay 2 a la PC 1.** `shairport-sync` (`ahora-airplay-sala.service`, configuración propia
`shairport-sync.conf`) saca el audio crudo por stdout en S16_LE a 44.1 kHz; en la misma unidad, una tubería
`ssh` lo lleva a `ahora-sala-play` en la sala (búfer anti-cortes de 0.3 s → `pacat` → PipeWire → HDMI). La
metadata y la posición se leen por MPRIS (D-Bus de sesión). La alternativa `ahora-airplay1-sala.service` usa un
shairport-sync compilado en modo clásico (AirPlay 1); no corren a la vez. Ninguna de las dos da SharePlay.

**(c) Puente AirPlay 1 hacia el Yamaha.** `ahora_av_bridge.py` (`ahora-av-bridge.service`) se anuncia por mDNS
como «Sala (Yamaha)» con el TXT del receptor y hace de relé transparente: RTSP por TCP (:5200 → Yamaha :1024) y los
tres canales UDP (audio, control, tiempo), reescribiendo los puertos en `SETUP`. La autenticación MFi
(`auth-setup`) la contesta el propio Yamaha, así el iPhone ve un receptor certificado y conserva SharePlay. De paso
lee lo que va en claro: `progress` (marcas RTP de inicio/fin → duración), DMAP (título, artista, álbum), `FLUSH`
(pausa o salto) y los paquetes de sincronía (RTP que suena en ese instante). Posición = (RTP sonando − inicio) /
44100, servida en `127.0.0.1:8791/status`. El audio va cifrado con llave MFi y no se abre, pero tras reenviar cada
paquete el puente anota su tamaño (`ahora_ritmo.py`): nivel y golpe ~31 veces por segundo con su marca RTP, en
`127.0.0.1:8791/ritmo?desde=N` (`en` = segundos hasta que suena).

**(d) AirPlay directo al Yamaha (respaldo).** Si el iPhone va directo al receptor, `ahora_suena.py` consulta la
API YNC del Yamaha: canción y play/pausa, con la posición estimada desde el cambio de canción.

**Servidor `ahora_suena.py` (PC 1, :8780).** Cada 0.5 s elige la fuente por prioridad **bt › airplay › avb › av**.
Con canción nueva busca en el catálogo de Apple Music (módulos de MacLock y su token): id, versión correcta (por
duración), portada en alta y portada animada. La letra palabra por palabra la pide a la extensión de MacLock en
Brave (deja `want/<songId>` una vez, cuando la pista lleva ~10 s sonando, y espera `lyrics/<songId>.ttml`); mientras,
usa LRCLIB, y reintenta la de Apple como máximo 3 veces (15 s → 60 s → 300 s). El catálogo lo consulta un solo hilo
(solo la pista más reciente) con ritmo y pausa compartidos con MacLock (ver HALLAZGOS.md). Todo se guarda en `~/.cache/ahora-suena`. Sirve `/`, `/status`, `/cover`, `/motion`, `/lyrics` y `/ritmo` (paso del puente con el desfase; `POST /ritmo` on/off).

**Pantalla de la TV.** `ahora-sala-tunnel.service` abre `ssh -R 8780 -L 8790`: la sala ve el servidor en su
`127.0.0.1:8780`. Brave (Flatpak) en modo kiosco (`ahora-sala-kiosk`, autoarranque) abre esa página
(`web/index.html`: orbes WebGL con los colores de la portada, que laten con la música por el puente, y letra con
relleno por palabra) a 1080p60 y la
manda por HDMI al Yamaha, que la pasa a la TV LG.

**Encendido automático (`ahora_despertar.py`).** Al elegir la bocina se encienden la TV, el Yamaha y la PC de la
sala. Disparos: el puente (c) cuando el iPhone abre la conexión RTSP (en un hilo aparte: el relé y SharePlay no se
enteran) y shairport-sync (b) con `-B` (= `run_this_before_play_begins`, sin esperar; su salida va al journal, no a la
tubería de audio). Primero comprueba qué está encendido y solo despierta lo apagado: TV LG (TCP 3000 cerrado →
paquete mágico WoL a su MAC), PC de la sala (TCP 22 cerrado → WoL a la tarjeta de cable), Yamaha (YNC
`Basic_Status` en `Standby` → `Power On`; con «Network Standby» contesta apagado). Paquetes mágicos al broadcast de
la LAN, UDP 9, ×3. Antirrebote compartido entre procesos: una vez cada 2 min. La IP del Yamaha se busca por mDNS
(su anuncio `_raop._tcp`, puerto 1024, `am=RX-V477`; el puente se anuncia igual pero en :5200) con la de
`ahora.env` de respaldo. Si el Yamaha no acepta la conexión TCP, el puente vuelve a buscar su IP, lo enciende por
YNC y reintenta cada segundo hasta 20 s. Las entradas de la TV y del AV no se tocan.

**Regla de SharePlay.** iOS solo ofrece SharePlay con receptores certificados MFi (HomePod, Apple TV, CarPlay,
receptores AirPlay 1 certificados como el Yamaha) o con bocinas Bluetooth. Con shairport-sync (AirPlay 2 o
clásico) no aparece. Por eso el puente no responde la autenticación: la reenvía al Yamaha. Rutas con SharePlay:
(a), (c) y (d).
