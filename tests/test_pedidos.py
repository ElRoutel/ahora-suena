"""Cola de pedidos para el atajo «Pedido de Claude»."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ahora_pedidos as P

C = {"song_id": "1", "titulo": "Mónica", "artista": "Doony Graff & Ezya", "album": "MÓNICA - Single",
     "url": "https://music.apple.com/mx/album/m%C3%B3nica/1776346271?i=1776346275"}


class Cola(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.r = os.path.join(self.d.name, "pedidos.json")

    def tearDown(self):
        self.d.cleanup()

    def test_vacia(self):
        p, q = P.siguiente(self.r)
        self.assertIsNone(p)
        self.assertFalse(P.para_atajo(p, q)["hay"])

    def test_orden_y_entrega_una_vez(self):
        P.agregar(C, self.r, ahora=100)
        P.agregar({**C, "song_id": "2", "titulo": "Callaíta"}, self.r, ahora=101)
        p, q = P.siguiente(self.r, ahora=102)
        self.assertEqual((p["titulo"], q), ("Mónica", 1))
        j = P.para_atajo(p, q)
        self.assertEqual(j["busqueda"], "Mónica Doony Graff")
        p, q = P.siguiente(self.r, ahora=103)
        self.assertEqual((p["titulo"], q), ("Callaíta", 0))
        self.assertIsNone(P.siguiente(self.r, ahora=104)[0])

    def test_caducan(self):
        P.agregar(C, self.r, ahora=100)
        self.assertIsNone(P.siguiente(self.r, ahora=100 + P.CADUCA_S + 1)[0])

    def test_borrar(self):
        a = P.agregar(C, self.r)
        P.agregar(C, self.r)
        self.assertEqual(P.borrar(a["id"], self.r), 1)
        self.assertEqual(P.borrar("todos", self.r), 1)
        self.assertEqual(P.pendientes(self.r), [])

    def test_recorta_entregados(self):
        for i in range(P.GUARDAR_ENTREGADOS + 10):
            P.agregar(C, self.r, ahora=100 + i)
            P.siguiente(self.r, ahora=100 + i)
        self.assertLessEqual(len(P.todos(self.r)), P.GUARDAR_ENTREGADOS + 1)


if __name__ == "__main__":
    unittest.main()
