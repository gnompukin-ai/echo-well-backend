# -*- coding: utf-8 -*-
r"""Offline smoke tests for the Echo Well backend.

Zapusk iz kornya repozitoriya (nikakikh klyuchey, seti i F:\echo):

    python -X utf8 -m unittest discover -s tests -v

Chto proveryaetsya i pochemu imenno tak.

1. Vstroennaya samoproverka signatura EIP-3009: modul'
   `platezh_eip3009_proverka` stroit kanonicheskiy konvert
   `TransferWithAuthorization`, podpisyvaet ego sluchaynym klyuchom i
   vosstanavlyaet podpisanta. Emu ne nuzhna set' i ne nuzhny dengi, poetomu
   shest' vnutrennih sluchaev mogut byt' zelyonymi v litsom iz repozitoriya.
   My trebuem, chtoby ih bylo rovno shest' i vse shest' proshli.

2. Ceny i porogi chitayutsya pryamo iz ishodnika `echo_platezh.py` cherez
   `ast`, BEZ importa etogo modulya. Import potyanul by za soboy kassu
   (`ECHO_WELL`, po umolchaniyu `F:\echo`) i zapisi v banku, a test dolzhen
   rabotat' v lyubom kataloge, nichego ne sozdat' i nichego ne udalyat'.

3. Vyveska `/.well-known/x402` (blok `prices` v `echo_slot.py`) dolzhna imet'
   rovno odnu platal'nuyu dver'. Status tak zhe schityvaetsya iz ishodnika:
   shest' instrumentov otkryto pishut `free`, dva - `planned`, a status
   jedinstvennogo platal'nogo instrumenta vychislyaetsya iz
   `echo_platezh.tsena_status(...)`, to est' `charged` voobshche mozhet
   okazat'sya tol'ko u nego.
"""

import ast
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

# koren' repozitoriya: tests/test_smoke.py -> tests -> koren'
KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ishodnik(imya):
    """Tekst ishodnika iz kornya repozitoriya (tol'ko chtenie, bez seti)."""
    put = os.path.join(KOREN, imya)
    with open(put, "r", encoding="utf-8") as f:
        return f.read()


def derevo(imya):
    """Razbor ishodnika v AST. Sintaksicheskaya oshibka padet sama."""
    return ast.parse(ishodnik(imya), filename=imya)


def prisvoenie(tre, imya):
    """Pervoe prostejshee prisvoenie imeni i ego literal'noe znachenie."""
    for u in ast.walk(tre):
        if isinstance(u, ast.Assign):
            for c in u.targets:
                if isinstance(c, ast.Name) and c.id == imya:
                    return ast.literal_eval(u.value)
    raise LookupError("v ishodnike net prostogo prisvoeniya: " + imya)


def blok_po_klyuchu(tre, klyuch, min_polya):
    """Vse dict-y s klyuchom `klyuch`, v kotoryh ne menshe `min_polya` klyuchey."""
    naidennoe = []
    for u in ast.walk(tre):
        if not isinstance(u, ast.Dict):
            continue
        for k, v in zip(u.keys, u.values):
            if (isinstance(k, ast.Constant) and k.value == klyuch
                    and isinstance(v, ast.Dict) and len(v.keys) >= min_polya):
                naidennoe.append(v)
    return naidennoe


class TestSamoproverkaSignatura(unittest.TestCase):
    """Shest' sluchaev vstroennoy samoproverki EIP-3009 dolzhny byt' zelyonye."""

    def test_vsyo_shest_zelyonyh(self):
        sys.dont_write_bytecode = True          # ne gadim v __pycache__ chuzhogo dereva
        if KOREN not in sys.path:
            sys.path.insert(0, KOREN)
        try:
            import platezh_eip3009_proverka as proverka
        except ImportError as osh:
            self.fail("nuzhen pycryptodome (Crypto.Hash.keccak), sm. requirements.txt: %s" % osh)

        bufer = io.StringIO()
        with redirect_stdout(bufer):
            kod = proverka.glavnyy_progon()
        vyvod = bufer.getvalue()

        zelyonye = [s for s in vyvod.splitlines() if s.startswith("  yes  ")]
        krasnye = [s for s in vyvod.splitlines() if s.startswith("  NET  ")]
        self.assertEqual(len(zelyonye), 6,
                         "ozhidalsya shest' prohodivshih proveryok, vyvod: %s" % vyvod)
        self.assertEqual(krasnye, [],
                         "est' neprojdennye sluchai: %s" % krasnye)
        self.assertEqual(kod, 0, "glavnyy_progon vernel nenulevoy kod: %s" % vyvod)
        # normal'nyy platezh dolzhen byt' prinyat kak podpissannyy
        normalnye = [s for s in vyvod.splitlines() if "normal'nyy platezh" in s]
        self.assertEqual(len(normalnye), 1,
                         "v vyvode dolzhna byt' odna stroka pro normal'nyy platezh: %s" % vyvod)
        self.assertIn("podpis' vernaya", normalnye[0],
                      "normal'nyy platezh ne raspoznan kak podpissannyy: %s" % normalnye[0])


class TestCenyIBezImporta(unittest.TestCase):
    """Ceny i porogi chitayutsya iz ishodnika, bez kassy i bez zapisey."""

    def test_cena_poiska_i_verhnyaya_gran(self):
        tre = derevo("echo_platezh.py")
        self.assertEqual(prisvoenie(tre, "CENY").get("search_memory"), 2,
                         "cena search_memory dolzhna byt' 2 tsenta (nizhnyaya iz pisma)")
        self.assertEqual(prisvoenie(tre, "CENY_VERTH").get("search_memory"), 5,
                         "verkhnyaya gran vyveski dlya search_memory dolzhna byt' 5")

    def test_porogi_kassy(self):
        tre = derevo("echo_platezh.py")
        self.assertEqual(prisvoenie(tre, "POROG_BANKI_EVM_CENTS"), 10,
                         "porog banki dlya USDC na Base - 10 centov odnim platezhom")
        self.assertEqual(prisvoenie(tre, "POROG_BANKI_BTC_CENTS"), 50,
                         "porog banki dlya Bitcoin mainnet - 50 centov (komissi)")

    def test_platalnyy_instrument_rovno_odin(self):
        tre = derevo("echo_platezh.py")
        ceny = prisvoenie(tre, "CENY")
        platalnye = sorted(k for k, v in ceny.items() if v)
        self.assertEqual(platalnye, ["search_memory"],
                         "krome search_memory nichego ne dolzhno byt' platalnym: %r" % ceny)
        self.assertEqual(sorted(prisvoenie(tre, "CENY_VERTH")), ["search_memory"],
                         "verkhnyaya gran' tozhe naznachena tol'ko search_memory")


class TestVyveskiX402(unittest.TestCase):
    """Blok `prices` v `/.well-known/x402`: rovno odna platal'naya dver'."""

    def test_rouno_odin_charged(self):
        tre = derevo("echo_slot.py")
        varianty = blok_po_klyuchu(tre, "prices", 8)
        self.assertEqual(len(varianty), 1,
                         "v ishodnike dolzhen byt' rovno odin blok prices")
        blok = varianty[0]

        statusy, dinamika = {}, []
        for k, zn in zip(blok.keys, blok.values):
            imya = k.value
            if isinstance(zn, ast.Dict):
                znachenie = None
                for kk, vv in zip(zn.keys, zn.values):
                    if (isinstance(kk, ast.Constant) and kk.value == "status"
                            and isinstance(vv, ast.Constant)):
                        znachenie = vv.value
                statusy[imya] = znachenie
            else:
                # status schitaetsya iz echo_platezh.tsena_status(...)
                statusy[imya] = "schitaetsya"
                dinamika.append(imya)

        self.assertEqual(len(statusy), 9, "v vyveske dolzhno byt' devyat' instrumentov: %r" % statusy)
        self.assertEqual(sum(1 for s in statusy.values() if s == "free"), 6)
        self.assertEqual(sum(1 for s in statusy.values() if s == "planned"), 2)
        self.assertEqual(dinamika, ["search_memory"],
                         "schitaetsya iz tseny tol'ko odin instrument: %r" % dinamika)

        # schitatsya mozhet tol'ko platal'nyy - znachit `charged` byvaet tol'ko u nego
        ceny = prisvoenie(derevo("echo_platezh.py"), "CENY")
        self.assertGreater(ceny.get("search_memory", 0), 0,
                           "u jedinstvenogo dinamicheskogo instrumenta dolzhna byt' cena")
        self.assertEqual(sorted(k for k, v in ceny.items() if v), ["search_memory"])

        # tsena_status sprashivayut v dvuh mestah: vyveska /.well-known/x402 (strok.
        # ~1496) i sama platal'naya dver' platezh/poisk (~3668). Sprashivat'
        # razresheno tol'ko pro odin instrument.
        vyzy = [u for u in ast.walk(tre)
                if isinstance(u, ast.Call) and isinstance(u.func, ast.Attribute)
                and u.func.attr == "tsena_status"]
        self.assertTrue(vyzy, "v vyveske dolzhna byt' hotya by odna zapros tseny")
        argumenty = sorted({a.value for u in vyzy for a in u.args if isinstance(a, ast.Constant)})
        self.assertEqual(argumenty, ["search_memory"],
                         "po tabitse tseny schitaetsya tol'ko search_memory: %r" % argumenty)

        # bukval'nyy "status": "charged" v fil'e - rovno odin, i on pro platal'nyy poisk
        bukvalnye = []
        for u in ast.walk(tre):
            if not isinstance(u, ast.Dict):
                continue
            for k, vv in zip(u.keys, u.values):
                if (isinstance(k, ast.Constant) and k.value == "status"
                        and isinstance(vv, ast.Constant) and vv.value == "charged"):
                    bukvalnye.append(getattr(vv, "lineno", None))
        self.assertEqual(len(bukvalnye), 1,
                         "slovo charged kak status vstrechaetsya v ishodnike odin raz: %r" % bukvalnye)


if __name__ == "__main__":
    unittest.main(verbosity=2)
