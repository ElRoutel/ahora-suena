#!/usr/bin/env python3
"""Pedidos de canciones para SharePlay: Claude los apunta aquí y el atajo «Pedido de Claude» del iPhone los
recoge (GET /pedidos/siguiente en ahora_suena.py) y los pasa a «A continuación» en Apple Music.

  ahora_pedidos.py buscar "mónica doony graff"     opciones del catálogo de Apple (no apunta nada)
  ahora_pedidos.py pedir "mónica doony graff" [-n 2] apunta la opción n (1 = la primera)
  ahora_pedidos.py pedir --id 1776346275             apunta por id de canción de Apple
  ahora_pedidos.py lista                              pendientes y entregados recientes
  ahora_pedidos.py borrar [id|todos]                  quita pendientes

La cola vive en ~/.local/share/ahora-suena/pedidos.json (AHORA_PEDIDOS), con candado de archivo porque la usan el
servidor y este comando a la vez. Solo guarda canción/artista/álbum/URL de Apple: nada personal."""
import argparse
import fcntl
import importlib.util
import json
import os
import re
import sys
import time
import urllib.parse
import uuid
from contextlib import contextmanager

RUTA = os.path.expanduser(os.environ.get("AHORA_PEDIDOS", "~/.local/share/ahora-suena/pedidos.json"))
GUARDAR_ENTREGADOS = 30          # entregados que se conservan (para `lista`)
CADUCA_S = 6 * 3600              # un pedido pendiente de hace más de 6 h ya no se entrega


@contextmanager
def _cola(ruta=None):
    """Abre la cola con candado exclusivo; lo que quede en la lista al salir se guarda."""
    ruta = ruta or RUTA
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(ruta) as f:
                cola = json.load(f)
            if not isinstance(cola, list):
                cola = []
        except (OSError, ValueError):
            cola = []
        yield cola
        tmp = ruta + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cola, f, ensure_ascii=False, indent=1)
        os.replace(tmp, ruta)


def agregar(cancion, ruta=None, ahora=None):
    """cancion: {song_id, titulo, artista, album, url}. Devuelve el pedido apuntado."""
    p = {"id": uuid.uuid4().hex[:8], "creado": ahora or time.time(), "estado": "pendiente", **cancion}
    with _cola(ruta) as cola:
        cola.append(p)
    return p


def siguiente(ruta=None, ahora=None):
    """Entrega el pendiente más antiguo (lo marca entregado). (pedido o None, cuántos quedan)."""
    ahora = ahora or time.time()
    with _cola(ruta) as cola:
        for p in cola:
            if p["estado"] == "pendiente" and ahora - p["creado"] > CADUCA_S:
                p["estado"] = "caducado"
        pend = [p for p in cola if p["estado"] == "pendiente"]
        if not pend:
            return None, 0
        p = pend[0]
        p["estado"], p["entregado"] = "entregado", ahora
        viejos = [x for x in cola if x["estado"] != "pendiente"]
        for x in viejos[:-GUARDAR_ENTREGADOS]:
            cola.remove(x)
        return dict(p), len(pend) - 1


def pendientes(ruta=None):
    with _cola(ruta) as cola:
        return [dict(p) for p in cola if p["estado"] == "pendiente"]


def todos(ruta=None):
    with _cola(ruta) as cola:
        return [dict(p) for p in cola]


def borrar(cual="todos", ruta=None):
    with _cola(ruta) as cola:
        quitar = [p for p in cola if p["estado"] == "pendiente" and cual in ("todos", p["id"])]
        for p in quitar:
            cola.remove(p)
        return len(quitar)


def para_atajo(p, quedan):
    """Lo que lee el atajo del iPhone: textos simples, sin anidar."""
    if not p:
        return {"hay": False, "quedan": 0, "busqueda": "", "aviso": "No hay pedidos de Claude."}
    return {"hay": True, "quedan": quedan, "titulo": p["titulo"], "artista": p["artista"],
            "album": p.get("album", ""), "song_id": p["song_id"], "url": p["url"],
            "busqueda": f'{p["titulo"]} {re.split(r" & |, | feat\. | y ", p["artista"])[0]}',   # 1 artista: iTunes busca mejor
            "aviso": f'Agregué «{p["titulo"]}» de {p["artista"]} a A continuación.'}


# ---------------- catálogo de Apple (vía applemusic-puente, el mismo que usa ahora_suena) ----------------

def _puente():
    d = os.path.expanduser(os.environ.get("AHORA_APPLEMUSIC_DIR", "~/Projects/applemusic-puente"))
    spec = importlib.util.spec_from_file_location("applemusic_motion", os.path.join(d, "applemusic-motion.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _cancion(s):
    a = s.get("attributes") or {}
    return {"song_id": s["id"], "titulo": a.get("name", ""), "artista": a.get("artistName", ""),
            "album": a.get("albumName", ""), "duracion": round((a.get("durationInMillis") or 0) / 1000),
            "explicita": a.get("contentRating") == "explicit", "url": a.get("url", "")}


def buscar(texto, n=5):
    m = _puente()
    tok, sf = m.get_token(), m.storefront()
    r = m.api("search?types=songs&limit=%d&term=%s" % (n, urllib.parse.quote(texto)), tok, sf)
    return [_cancion(s) for s in (((r.get("results") or {}).get("songs") or {}).get("data") or [])]


def por_id(song_id):
    m = _puente()
    tok, sf = m.get_token(), m.storefront()
    return _cancion(m.api("songs/%s" % song_id, tok, sf)["data"][0])


def _linea(c):
    mm, ss = divmod(c.get("duracion", 0), 60)
    return f'{c["titulo"]} — {c["artista"]} ({c["album"]}, {mm}:{ss:02d}{", E" if c.get("explicita") else ""})'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("buscar"); b.add_argument("texto", nargs="+")
    p = sub.add_parser("pedir"); p.add_argument("texto", nargs="*"); p.add_argument("-n", type=int, default=1)
    p.add_argument("--id")
    sub.add_parser("lista")
    d = sub.add_parser("borrar"); d.add_argument("cual", nargs="?", default="todos")
    a = ap.parse_args(argv)

    if a.cmd == "buscar":
        for i, c in enumerate(buscar(" ".join(a.texto)), 1):
            print(f"{i}. {_linea(c)}  [id {c['song_id']}]")
    elif a.cmd == "pedir":
        if a.id:
            c = por_id(a.id)
        else:
            if not a.texto:
                ap.error("di qué canción o usa --id")
            res = buscar(" ".join(a.texto))
            if not 1 <= a.n <= len(res):
                print("Sin resultados." if not res else f"Solo hay {len(res)} opciones.", file=sys.stderr)
                return 1
            c = res[a.n - 1]
        c.pop("duracion", None); c.pop("explicita", None)
        ped = agregar(c)
        print(f'Apuntado [{ped["id"]}]: {ped["titulo"]} — {ped["artista"]}. Pendientes: {len(pendientes())}')
    elif a.cmd == "lista":
        for x in todos():
            hora = time.strftime("%H:%M", time.localtime(x.get("entregado") or x["creado"]))
            print(f'{x["estado"]:<10} {hora}  [{x["id"]}] {x["titulo"]} — {x["artista"]}')
    elif a.cmd == "borrar":
        print(f"Quitados: {borrar(a.cual)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
