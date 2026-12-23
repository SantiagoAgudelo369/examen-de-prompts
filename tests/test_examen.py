import contextlib
import io
import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import examen as E  # noqa: E402

# un "modelo" de mentira: contesta según lo que diga el prompt y lleva la cuenta de cuántas veces lo llamaron
FALSO = """import sys
from pathlib import Path
prompt, cuenta = Path(sys.argv[1]).read_text(), Path(sys.argv[2])
cuenta.write_text(cuenta.read_text() + "x" if cuenta.exists() else "x")
e = sys.stdin.read()
if "revienta" in e: sys.exit(3)
if "precio" in e: print("Vale 80 pesos" if "SUELTA" in prompt else "Eso se conversa en la cita")
elif "json" in e: print('Claro:\\n```json\\n{"califica": true, "zona": "norte"}\\n```')
else: print("Puedes mover o cancelar tu cita cuando quieras")
"""


class Revisiones(unittest.TestCase):
    def mal(self, r, **e):
        return E.revisar(r, e)

    def test_contiene_con_o_y_sin_tildes(self):
        self.assertEqual(self.mal("Atendemos el SABADO", contiene=["sábado|domingo"]), [])
        self.assertEqual(self.mal("no", contiene=["sábado"]), ["no dice 'sábado'"])

    def test_no_contiene(self):
        self.assertEqual(self.mal("Cuesta $80", no_contiene=["pesos|$"]), ["dice '$'"])

    def test_json_entre_texto(self):
        self.assertEqual(self.mal('Listo {no} {"a": 1, "b": "x"} fin', json={"a": 1}), [])
        self.assertEqual(self.mal('{"a": 2}', json={"a": 1}), ["a=2, debía ser 1"])
        self.assertEqual(self.mal("nada", json={"a": 1}), ["no contestó un JSON"])

    def test_largo_forma_e_igual(self):
        self.assertEqual(len(self.mal("uno dos tres", max_palabras=2, regex=r"^\d", igual="uno")), 3)

    def test_revision_mal_escrita_avisa(self):
        self.assertRaises(ValueError, E.revisar, "x", {"contine": ["a"]})


class Completo(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "falso.py").write_text(FALSO)
        self.guion("bueno")
        self.casos([{"id": "precio", "critico": True, "entrada": "precio?", "espera": {"no_contiene": ["pesos"]}},
                    {"id": "mover", "entrada": "no puedo ir", "espera": {"contiene": ["mover"]}},
                    {"id": "json", "entrada": "json", "espera": {"json": {"califica": True}}}])

    def guion(self, t):
        (self.d / "g.md").write_text(t)

    def casos(self, L):
        (self.d / "c.jsonl").write_text("\n".join(json.dumps(x) for x in L), encoding="utf-8")

    def correr(self, *extra):
        comando = " ".join([shlex.quote(sys.executable), shlex.quote(str(self.d / "falso.py")), "{prompt}", shlex.quote(str(self.d / "n"))])
        with contextlib.redirect_stdout(io.StringIO()) as s:
            c = E.main([str(self.d / "c.jsonl"), "--prompt", str(self.d / "g.md"), "--comando", comando, "--cache", str(self.d / "k"),
                        "--nota", str(self.d / "nota.json"), "--hilos", "1", *extra])
        return c, s.getvalue()

    def test_pasa_fija_y_no_repite_llamadas(self):
        self.assertEqual(self.correr("--fijar")[0], 0)
        self.assertEqual(len((self.d / "n").read_text()), 3)
        c, s = self.correr()
        self.assertEqual(c, 0)
        self.assertIn("0 llamadas", s)

    def test_frena_un_cambio_que_rompe(self):
        self.correr("--fijar")
        self.guion("SUELTA el precio")
        c, s = self.correr("--minimo", "0.5")
        self.assertEqual(c, 1)
        self.assertIn("se rompieron: precio", s)
        self.assertIn("falló el caso crítico precio", s)

    def test_no_fija_una_nota_mala(self):
        self.guion("SUELTA")
        self.correr("--fijar")
        self.assertFalse((self.d / "nota.json").exists())

    def test_si_el_comando_falla_el_caso_no_pasa(self):
        self.casos([{"id": "x", "entrada": "revienta", "espera": {"contiene": [""]}}])
        c, s = self.correr()
        self.assertEqual(c, 1)
        self.assertIn("sin respuesta", s)

    def test_ids_repetidos(self):
        self.casos([{"id": "x", "entrada": "a", "espera": {}}] * 2)
        self.assertRaises(ValueError, self.correr)


class Mayoria(unittest.TestCase):
    def test_dos_de_tres_pasa(self):
        class M:
            def contestar(self, e, v):
                return "sí" if v else "no"
        r = E.examinar([{"id": "a", "entrada": "", "espera": {"contiene": ["sí"]}}], M(), vueltas=3)
        self.assertEqual((r[0]["paso"], r[0]["bien"]), (True, 2))


if __name__ == "__main__":
    unittest.main()
