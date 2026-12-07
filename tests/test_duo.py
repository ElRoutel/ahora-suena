"""Duetos: el TTML de Apple marca quién canta cada línea (ttm:agent); como la app de Apple Music, el lado alterna\ncada vez que cambia la voz (other empieza a la derecha; el coro, group, a la izquierda y no cuenta)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ahora_suena as A  # noqa: E402

TTML = """<tt xmlns="http://www.w3.org/ns/ttml" xmlns:ttm="http://www.w3.org/ns/ttml#metadata"
 xmlns:itunes="http://music.apple.com/lyric-ttml-internal" itunes:timing="Line"><head><metadata>
 <ttm:agent type="person" xml:id="v1"/><ttm:agent type="person" xml:id="v2"/>
 <ttm:agent type="group" xml:id="v3"/><ttm:agent type="other" xml:id="v2000"><ttm:name type="full">X</ttm:name></ttm:agent>
</metadata></head><body><div>
 <p begin="0.5" end="1" ttm:agent="v2000">intro</p>
 <p begin="1" end="2" ttm:agent="v1">uno</p>
 <p begin="2" end="3" ttm:agent="v2">dos</p>
 <p begin="3" end="4" ttm:agent="v3">ambos</p>
</div></body></tt>"""


def parse(texto):
    with tempfile.NamedTemporaryFile("w", suffix=".ttml", delete=False) as f:
        f.write(texto)
    try:
        return A.AL.parse(f.name)
    finally:
        os.unlink(f.name)


class Duo(unittest.TestCase):
    def test_parser_da_agente_y_tipos(self):
        r = parse(TTML)
        self.assertEqual([l["agent"] for l in r["apple"]], ["v2000", "v1", "v2", "v3"])
        self.assertEqual(r["agents"]["v3"]["type"], "group")
        self.assertEqual(r["agents"]["v2000"]["name"], "X")

    def test_alterna_cuando_cambia_la_voz(self):
        # other (intro) a la derecha; v1 cambia → izquierda; v2 cambia → derecha; coro (group) a la izquierda
        r = A.lados_duo(parse(TTML))
        self.assertEqual([l.get("side") for l in r["apple"]], ["r", None, "r", None])

    def test_un_solo_cantante_todo_a_la_izquierda(self):
        r = A.lados_duo(parse(TTML.replace('ttm:agent="v2"', 'ttm:agent="v1"').replace('ttm:agent="v2000"', 'ttm:agent="v1"')))
        self.assertFalse(any(l.get("side") for l in r["apple"]))

    def test_cantante_y_other_other_a_la_derecha(self):
        # solo v1 + v2000 (tags, samples): en la app de Apple el «other» va a la derecha
        r = A.lados_duo(parse(TTML.replace('ttm:agent="v2"', 'ttm:agent="v1"')))
        self.assertEqual([l.get("side") for l in r["apple"]], ["r", None, None, None])

    def test_primera_voz_a_la_izquierda_aunque_no_sea_v1(self):
        r = A.lados_duo(parse(TTML.replace('<p begin="0.5" end="1" ttm:agent="v2000">intro</p>', "")
                              .replace('begin="1" end="2" ttm:agent="v1"', 'begin="9" end="10" ttm:agent="v1"')))
        self.assertEqual([(l["agent"], l.get("side")) for l in r["apple"]], [("v2", None), ("v3", None), ("v1", "r")])

    def test_tres_o_mas_voces_alternan_y_el_coro_no_cuenta(self):
        voces = ["v1", "v1", "v2", "v1000", "v3", "v2", "v2"]
        r = A.lados_duo({"agents": {"v1": {"type": "person"}, "v2": {"type": "person"}, "v3": {"type": "person"},
                                    "v1000": {"type": "group"}},
                         "apple": [{"t": i, "text": "x", "agent": a} for i, a in enumerate(voces)]})
        self.assertEqual([l.get("side") for l in r["apple"]], [None, None, "r", None, None, "r", "r"])

    def test_sin_tipos_declarados_v1000_es_coro_y_v2000_other(self):
        r = A.lados_duo({"apple": [{"t": 0, "text": "a", "agent": "v2000"}, {"t": 1, "text": "b", "agent": "v1"},
                                   {"t": 2, "text": "c", "agent": "v1000"}, {"t": 3, "text": "d", "agent": "v1"}]})
        self.assertEqual([l.get("side") for l in r["apple"]], ["r", None, None, None])

    def test_solo_coro_y_una_voz_no_hay_dueto(self):
        r = A.lados_duo(parse(TTML.replace('ttm:agent="v2"', 'ttm:agent="v1"').replace('ttm:agent="v2000"', 'ttm:agent="v3"')))
        self.assertFalse(any(l.get("side") for l in r["apple"]))

    def test_agente_heredado_del_div(self):
        # la norma de Apple deja poner ttm:agent en el <div> en vez de en cada <p>
        t = TTML.replace("<body><div>", '<body ttm:agent="v1"><div ttm:agent="v2">').replace(' ttm:agent="v2">dos', ">dos")
        t = t.replace('<p begin="2" end="3">dos</p>', '<p begin="2" end="3">dos</p></div><div>')
        r = parse(t)
        self.assertEqual([l["agent"] for l in r["apple"]], ["v2000", "v1", "v2", "v3"])

    def test_coro_de_fondo_sigue_a_su_linea(self):
        t = TTML.replace("itunes:timing=\"Line\"", "itunes:timing=\"Word\"").replace(
            '<p begin="2" end="3" ttm:agent="v2">dos</p>',
            '<p begin="2" end="3" ttm:agent="v2"><span begin="2" end="2.5">dos</span>'
            '<span ttm:role="x-bg"><span begin="2.5" end="3">(eco)</span></span></p>')
        r = A.lados_duo(parse(t))
        l = r["apple"][2]
        self.assertEqual((l["text"], l["bgText"], l.get("side")), ("dos", "(eco)", "r"))

    def test_sin_agentes(self):
        r = A.lados_duo({"apple": [{"t": 0, "text": "a"}]})
        self.assertFalse(r["apple"][0].get("side"))


if __name__ == "__main__":
    unittest.main()
