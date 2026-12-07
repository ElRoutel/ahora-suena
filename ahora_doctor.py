#!/usr/bin/env python3
"""ahora-doctor: diagnóstico de solo lectura de «Ahora suena».

  ahora-doctor                       revisa todo y dice OK / AVISO / FALLA → síntoma (docs/SOLUCION-PROBLEMAS.md)
  ahora-doctor --json                lo mismo en JSON (para agentes)
  ahora-doctor --sin-sala            no entra por SSH a la PC de la sala
  ahora-doctor esperar-y-reiniciar UNIDAD...
                                     espera a que no haya música (puente sin sesión y pantalla inactiva, dos veces
                                     seguidas) y reinicia esas unidades de usuario; es lo único que cambia algo

No imprime IPs, MACs ni títulos de canciones: solo «ip-ok» / «link-local» y estados.
Código de salida: 0 todo bien, 1 hay avisos, 2 hay fallas.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.realpath(__file__))
APPLEMUSIC = os.path.join(os.path.expanduser("~/.cache/maclock/applemusic"))
PUENTE = "http://127.0.0.1:8791"
SERVIDOR = "http://127.0.0.1:8780"


# ---------------- utilidades ----------------
def leer_env(path=os.path.join(REPO, "ahora.env")):
    """ahora.env como lo lee systemd (KEY=valor, comillas opcionales); el entorno del proceso tiene prioridad."""
    env = {}
    try:
        for linea in open(path, encoding="utf-8"):
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", linea.strip())
            if m:
                v = m.group(2).strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                env[m.group(1)] = v
    except OSError:
        pass
    env.update({k: v for k, v in os.environ.items() if k.startswith("AHORA_")})
    return env


def get_json(url, timeout=3):
    try:
        return json.load(urllib.request.urlopen(url, timeout=timeout))
    except Exception:
        return None


def run(cmd, timeout=15, entrada=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=entrada)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 999, "", str(e)


def unidad(nombre, sistema=False):
    """(estado, arranque en epoch o None) de una unidad systemd."""
    base = ["systemctl"] + ([] if sistema else ["--user"])
    _, out, _ = run(base + ["show", nombre, "-p", "ActiveState", "-p", "LoadState",
                            "-p", "ActiveEnterTimestampMonotonic"])
    props = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    if props.get("LoadState") == "not-found":
        return "no-instalada", None
    mono = int(props.get("ActiveEnterTimestampMonotonic") or 0)
    inicio = time.time() - (time.monotonic() - mono / 1e6) if mono else None
    return props.get("ActiveState", "?"), inicio


def es_link_local(ip):
    return ip.startswith("169.254.") or ip.lower().startswith("fe80:")


def raop():
    """Anuncios _raop._tcp IPv4: [{'nombre', 'ip', 'puerto', 'txt'}]."""
    _, out, _ = run(["avahi-browse", "-rtp", "_raop._tcp"], timeout=12)
    res = []
    for l in out.splitlines():
        f = l.split(";")
        if len(f) >= 10 and f[0] == "=" and f[2] == "IPv4":
            txt = dict(t.strip('"').split("=", 1) for t in re.findall(r'"[^"]*"', f[9]) if "=" in t)
            nombre = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), f[3])
            res.append({"nombre": nombre, "ip": f[7], "puerto": int(f[8] or 0), "txt": txt})
    return res


# ---------------- revisiones ----------------
class Informe:
    ORDEN = {"ok": 0, "info": 0, "aviso": 1, "falla": 2}

    def __init__(self):
        self.items = []

    def add(self, area, estado, detalle, sintoma=None):
        self.items.append({"area": area, "estado": estado, "detalle": detalle, "sintoma": sintoma})

    def codigo(self):
        return max([self.ORDEN[i["estado"]] for i in self.items] or [0])


def revisar_pc(inf, env):
    # servicios
    for u, sint, obligatoria in (("ahora-av-bridge", "S01", True), ("ahora-suena", "S21", True),
                                 ("ahora-airplay-sala", "S05", False), ("ahora-sala-tunnel", "S20", False)):
        estado, _ = unidad(u)
        if estado == "active":
            inf.add("servicios", "ok", f"{u} activo")
        elif estado == "no-instalada":
            inf.add("servicios", "falla" if obligatoria else "info", f"{u} no instalada", sint if obligatoria else None)
        else:
            inf.add("servicios", "falla" if obligatoria else "aviso", f"{u}: {estado}", sint)
    estado, _ = unidad("avahi-daemon", sistema=True)
    inf.add("servicios", "ok" if estado == "active" else "falla", f"avahi-daemon {estado}",
            None if estado == "active" else "S01")

    # puente y servidor
    st_p = get_json(PUENTE + "/status")
    salud = get_json(PUENTE + "/salud")
    if salud is not None and "anuncio_vivo" not in salud:     # un puente viejo contesta /status a cualquier ruta
        salud = None
    st_s = get_json(SERVIDOR + "/status")
    inf.add("puente", "ok" if st_p is not None else "falla",
            "responde" + (f" (sesión: {'sí' if st_p.get('connected') else 'no'})" if st_p else "") if st_p is not None
            else "no responde en :8791", None if st_p is not None else "S01")
    inf.add("servidor", "ok" if st_s is not None else "falla",
            f"responde (sonando: {'sí' if st_s.get('active') else 'no'}, fuente: {st_s.get('source') or '-'})"
            if st_s is not None else "no responde en :8780", None if st_s is not None else "S21")
    if salud is None and st_p is not None:
        inf.add("puente", "aviso", "sin /salud: el puente corre código anterior (reinícialo sin música)", "S22")
    if salud:
        inf.add("puente", "ok" if salud.get("anuncio_vivo") else "falla",
                "anuncio mDNS vivo" if salud.get("anuncio_vivo") else "el proceso del anuncio mDNS no está vivo", None
                if salud.get("anuncio_vivo") else "S18")
        if salud.get("codigo_nuevo"):
            inf.add("puente", "aviso", "el código cambió después de arrancar: reinicia sin música", "S22")

    # código del servidor más nuevo que su arranque
    _, inicio = unidad("ahora-suena")
    archivos = [os.path.join(REPO, "ahora_suena.py")]
    am = os.path.expanduser(env.get("AHORA_APPLEMUSIC_DIR", "~/Projects/applemusic-puente"))
    archivos += [os.path.join(am, f) for f in ("applemusic-motion.py", "applemusic-lyrics.py")]
    nuevos = [os.path.basename(f) for f in archivos if os.path.exists(f) and inicio and os.path.getmtime(f) > inicio]
    if nuevos:
        inf.add("servidor", "aviso", "código más nuevo que el arranque: " + ", ".join(nuevos), "S22")
    if not all(os.path.exists(f) for f in archivos[1:]):
        inf.add("apple", "aviso", "no encuentro applemusic-puente (AHORA_APPLEMUSIC_DIR): sin letra de Apple ni portada",
                "S08")

    # mDNS: el anuncio del puente y el receptor
    anuncios = raop()
    nombre_puente = env.get("AHORA_BRIDGE_NAME", "")
    puerto_puente = int(env.get("AHORA_BRIDGE_PORT", "5200"))
    propios = [a for a in anuncios if a["puerto"] == puerto_puente]
    if nombre_puente:
        vis = [a for a in propios if a["nombre"].endswith("@" + nombre_puente) or nombre_puente in a["nombre"]]
        inf.add("mdns", "ok" if vis else "falla", f"«{nombre_puente}» {'se anuncia' if vis else 'NO se anuncia'}",
                None if vis else "S01")
    modelo = env.get("AHORA_AV_MODEL", "RX-V477")
    rec = [a for a in anuncios if a["txt"].get("am") == modelo and a["puerto"] != puerto_puente]
    if not rec:
        inf.add("receptor", "falla", f"el receptor ({modelo}) no aparece por mDNS (¿apagado del todo o sin IP?)", "S03")
    else:
        rec.sort(key=lambda a: es_link_local(a["ip"]))
        r = rec[0]
        ll = es_link_local(r["ip"])
        inf.add("receptor", "falla" if ll else "ok",
                f"anunciado en {'link-local (perdió la IP)' if ll else 'ip-ok'}, puerto {r['puerto']}",
                "S03" if ll else None)
        if salud:
            if salud.get("av_port") != r["puerto"]:
                inf.add("receptor", "falla", f"el puente usa el puerto {salud.get('av_port')} y el receptor anuncia "
                        f"{r['puerto']}", "S03")
            if salud.get("av_host") != r["ip"]:
                inf.add("receptor", "falla", "el puente usa otra IP que la que anuncia el receptor", "S03")
        url = env.get("AHORA_AV_URL", "")
        host_env = urllib.parse.urlsplit(url).hostname if url else env.get("AHORA_AV_HOST", "")
        if host_env and host_env != r["ip"] and not ll:
            inf.add("receptor", "aviso", "la IP de ahora.env (AHORA_AV_URL/AHORA_AV_HOST) ya no es la del receptor; "
                    "se sigue por mDNS, pero conviene actualizarla", "S03")

    # Apple
    cd = os.path.join(APPLEMUSIC, "cooldown")
    try:
        c = json.load(open(cd))
        faltan = int(float(c.get("until", 0)) - time.time())
        if faltan > 0:
            inf.add("apple", "aviso", f"en pausa por {faltan // 60} min más (status {c.get('status')}): no forzar", "S19")
        else:
            inf.add("apple", "ok", "pausa vencida")
    except (OSError, ValueError):
        inf.add("apple", "ok", "sin pausa (cooldown)")
    _, out, _ = run(["pgrep", "-fc", "[a]pplemusic-host"])
    host = int(out.strip() or 0)
    inf.add("apple", "ok" if host else "aviso",
            "host de la extensión conectado" if host else "host de la extensión no corre (¿Brave cerrado o sin "
            "music.apple.com abierto?)", None if host else "S19")
    want = os.path.join(APPLEMUSIC, "want")
    viejos = [f for f in (os.listdir(want) if os.path.isdir(want) else [])
              if time.time() - os.path.getmtime(os.path.join(want, f)) > 120]
    if viejos:
        inf.add("apple", "aviso", f"{len(viejos)} pedido(s) de letra sin recoger hace más de 2 min", "S19")
    return st_p, st_s


def revisar_encendido(inf, env=None):
    _, out, _ = run([sys.executable, os.path.join(REPO, "ahora_despertar.py"), "--solo-comprobar", "--json"], 30)
    try:
        j = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        inf.add("encendido", "aviso", "ahora_despertar --solo-comprobar no respondió", "S12")
        return None
    for k, nombre in (("tv", "TV"), ("sala", "PC de la sala"), ("av", "receptor AV")):
        if k in j:
            inf.add("encendido", "info", f"{nombre}: {'encendido' if j[k] else 'apagado'}"
                    + (f" ({j['av_power']})" if k == "av" and j.get("av_power") else ""))
    revisar_tv(inf, env or {})
    return j


def revisar_tv(inf, env):
    """Solo mira si existe la clave de vinculación (no conecta: conectar a la TV la haría mostrar cosas)."""
    entrada = env.get("AHORA_TV_ENTRADA", "HDMI_1").strip()
    if entrada in ("", "0") or not env.get("AHORA_TV_HOST"):
        return
    sys.path.insert(0, REPO)
    try:
        import ahora_tv
    except Exception as e:
        inf.add("encendido", "aviso", f"ahora_tv no carga ({type(e).__name__}): la TV no cambiará de entrada", "S23")
        return
    if ahora_tv.vinculada():
        inf.add("encendido", "ok", "TV vinculada: al despertar se pone en " + entrada.upper())
    else:
        inf.add("encendido", "aviso", "TV sin vincular: no cambiará de entrada sola (ahora_tv.py vincular)", "S23")


SALA_SCRIPT = r"""
echo "bt=$(systemctl --user is-active ahora-bt 2>/dev/null)"
ps -eo pid=,ppid=,args= | awk '$3=="/bin/sh" && $4 ~ /ahora-sala-kiosk$/ {pid[$1]=$2} END{n=0; for(p in pid) if(!(pid[p] in pid)) n++; print "bucles=" n}'
echo "brave=$(DISPLAY=:0 wmctrl -l 2>/dev/null | grep -c 'Ahora suena')"
echo "pagina=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8780/)"
DISPLAY=:0 xrandr 2>/dev/null | awk '/ connected/{o=$1} /\*/{for(i=2;i<=NF;i++) if($i~/\*/){gsub(/[*+]/,"",$i); print "modo="$1; print "hz="$i; exit}}'
echo "amdgpu=$(lsmod | grep -c '^amdgpu ')"
echo "sink=$(LC_ALL=C pactl list sinks short 2>/dev/null | awk '{print $NF}' | head -1)"
echo "kiosco_md5=$(md5sum ~/.local/bin/ahora-sala-kiosk 2>/dev/null | cut -c1-32)"
"""


def revisar_sala(inf, env, encendido):
    if encendido is not None and not encendido.get("sala"):
        inf.add("sala", "info", "apagada (normal si no hay música; se enciende al elegir la bocina)")
        return
    cfg, host = env.get("AHORA_SSH_CONFIG", ""), env.get("AHORA_SALA_HOST", "")
    if not host:
        inf.add("sala", "info", "sin AHORA_SALA_HOST: no se revisa")
        return
    cmd = ["ssh"] + (["-F", cfg] if cfg else []) + ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host, "bash -s"]
    rc, out, err = run(cmd, 25, entrada=SALA_SCRIPT)
    if rc != 0 and not out:
        inf.add("sala", "falla", "no se pudo entrar por SSH", "S20")
        return
    v = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    bucles = int(v.get("bucles") or 0)
    brave = int((v.get("brave") or "0").split()[0])
    inf.add("sala", "ok" if bucles == 1 else "falla", f"bucles del kiosco: {bucles}", None if bucles == 1 else "S13")
    inf.add("sala", "ok" if brave == 1 else "falla", f"ventanas «Ahora suena»: {brave}",
            None if brave == 1 else "S13")
    pag = v.get("pagina", "")
    inf.add("sala", "ok" if pag == "200" else "falla", f"la página responde en la sala: {pag or 'no'}",
            None if pag == "200" else "S20")
    modo, hz = v.get("modo", ""), v.get("hz", "")
    try:
        hz_ok = float(hz) >= 59
    except ValueError:
        hz_ok = False
    inf.add("sala", "ok" if modo == "1920x1080" and hz_ok else "aviso", f"pantalla {modo or '?'} a {hz or '?'} Hz",
            None if modo == "1920x1080" and hz_ok else "S14")
    if v.get("amdgpu", "0") != "0":
        inf.add("sala", "aviso", "amdgpu cargado (añade ~11 s al arranque; debería ser radeon)", "S13")
    inf.add("sala", "info", f"audio de la sala: {v.get('sink') or '?'}")
    if v.get("bt") not in ("active", None):
        inf.add("sala", "aviso", f"ahora-bt: {v.get('bt')}", "S06")
    try:
        import hashlib
        repo_md5 = hashlib.md5(open(os.path.join(REPO, "sala", "ahora-sala-kiosk"), "rb").read()).hexdigest()
        if v.get("kiosco_md5") and v["kiosco_md5"] != repo_md5:
            inf.add("sala", "aviso", "el kiosco instalado difiere del de sala/ en el repo", "S22")
    except OSError:
        pass


# ---------------- esperar y reiniciar ----------------
def sin_musica():
    p, s = get_json(PUENTE + "/status"), get_json(SERVIDOR + "/status")
    return (p is None or not p.get("connected")) and (s is None or not s.get("active"))


def esperar_y_reiniciar(unidades, max_espera=None, paso=10):
    t0 = time.time()
    avisado = False
    while True:
        if sin_musica():
            time.sleep(3)
            if sin_musica():
                break
        if max_espera is not None and time.time() - t0 > max_espera:
            print(f"hay música desde hace {int(time.time() - t0)} s: no reinicio nada")
            return 3
        if not avisado:
            print("hay música: espero a que pare (Ctrl+C para cancelar)…", flush=True)
            avisado = True
        time.sleep(paso)
    rc, _, err = run(["systemctl", "--user", "restart", *unidades], 60)
    if rc:
        print("no se pudo reiniciar:", err.strip())
        return 2
    time.sleep(3)
    for u in unidades:
        print(u, unidad(u)[0])
    return 0


# ---------------- salida ----------------
MARCA = {"ok": "OK   ", "info": "·    ", "aviso": "AVISO", "falla": "FALLA"}


def imprimir(inf):
    area = None
    orden = list(dict.fromkeys(i["area"] for i in inf.items))
    for i in sorted(inf.items, key=lambda i: orden.index(i["area"])):
        if i["area"] != area:
            area = i["area"]
            print(f"== {area}")
        extra = f"  → {i['sintoma']}" if i["sintoma"] else ""
        print(f"  {MARCA[i['estado']]} {i['detalle']}{extra}")
    malos = [i for i in inf.items if i["estado"] in ("aviso", "falla")]
    print()
    if not malos:
        print("Todo en orden.")
    else:
        sint = sorted({i["sintoma"] for i in malos if i["sintoma"]})
        print(f"{sum(i['estado'] == 'falla' for i in malos)} falla(s), {sum(i['estado'] == 'aviso' for i in malos)} "
              f"aviso(s). Mira docs/SOLUCION-PROBLEMAS.md: {', '.join(sint)}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ahora-doctor", description=__doc__.split("\n")[0])
    ap.add_argument("accion", nargs="?", default="revisar", choices=["revisar", "esperar-y-reiniciar"])
    ap.add_argument("unidades", nargs="*")
    ap.add_argument("--json", action="store_true", help="salida en JSON")
    ap.add_argument("--sin-sala", action="store_true", help="no entrar por SSH a la sala")
    ap.add_argument("--max-espera", type=float, help="esperar-y-reiniciar: rendirse tras N segundos con música")
    a = ap.parse_args(argv)
    if a.accion == "esperar-y-reiniciar":
        if not a.unidades:
            ap.error("di qué unidades reiniciar, p. ej. ahora-av-bridge ahora-suena")
        return esperar_y_reiniciar(a.unidades, a.max_espera)
    env = leer_env()
    inf = Informe()
    revisar_pc(inf, env)
    enc = revisar_encendido(inf, env)
    if not a.sin_sala:
        revisar_sala(inf, env, enc)
    if a.json:
        print(json.dumps({"codigo": inf.codigo(), "revisiones": inf.items}, ensure_ascii=False, indent=1))
    else:
        imprimir(inf)
    return inf.codigo()


if __name__ == "__main__":
    sys.exit(main())
