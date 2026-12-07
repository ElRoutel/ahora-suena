"""Duetos: el TTML de Apple marca quién canta cada línea (ttm:agent); la otra voz va a la derecha."""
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

    def test_segunda_persona_a_la_derecha(self):
        r = A.lados_duo(parse(TTML))
        self.assertEqual([l.get("side") for l in r["apple"]], [None, None, "r", None])

    def test_un_solo_cantante_todo_a_la_izquierda(self):
        r = A.lados_duo(parse(TTML.replace('ttm:agent="v2"', 'ttm:agent="v1"')))
        self.assertFalse(any(l.get("side") for l in r["apple"]))

    def test_principal_es_v1_aunque_empiece_otro(self):
        r = A.lados_duo(parse(TTML.replace('begin="1" end="2" ttm:agent="v1"', 'begin="9" end="10" ttm:agent="v1"')))
        lado = {l["agent"]: l.get("side") for l in r["apple"]}
        self.assertEqual((lado["v1"], lado["v2"]), (None, "r"))

    def test_sin_agentes(self):
        r = A.lados_duo({"apple": [{"t": 0, "text": "a"}]})
        self.assertFalse(r["apple"][0].get("side"))


if __name__ == "__main__":
    unittest.main()
