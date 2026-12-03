# -*- coding: utf-8 -*-
r"""platezh_eip3009_proverka.py — uchimsya razlichat' Nastoyashchiy platezh ot
ZAYAVKI o platezhe, bez seti i bez zhivoy shcheli.

Smyysl. V dvernoy otvete 402 my prosim shemu `exact` v seti `base`: klient
podpisyvaet EIP-3009 `TransferWithAuthorization` (EIP-712 typed data) i
prilagaet ego v zagalovke X-PAYMENT. Den'gi pri eto lezhat NE v zagalovke, a v
ego vnutrennem sloe, i na blokcheyne ih nikto ne perenes, poka my (ili
facilitator) ne otpravim etot zhe konvert v UDC-kontrakt. Znachit bez proveryki
podpisi my pishem v kassu chuzhie slova: status `zayavka_bez_proverki` (sm.
echo_platezh.prinimayu_platezh) — eto chestno, no eto eche ne dengi.

Zdes' delayem pervyy shag: svoimi rukami (chistyy Python, bez chuzhikh
bibliotek i bez seti) sobiraem kanonicheskiy konvert, podpisyvaem ego sluchaynym
klyuchom Base, i proveryem: kto podpisal, skol'ko ongest, na kakoy seti, kuda
idut dengi, i ne istyok li srok. Eto tot samyy modul', kotoryy pozhe privyazhetsya
k dveri kak rezhim proveryki.

Kuda smotret' dalshe:
  * Ulazhivanie (settle): konvert nado otpravit' v kontrakt USDC 0x833589fCD6...
    ot lica poluchatelya 0x0035d4f8747E418b5FB712C5ED94120b6A3cEF0A — dlya etogo
    nuzhen kluch (on na bumage u Doctor'а) liberator UDC-a.
  * Svoj test s nastoyashchimi dengami (self-pay) tozhe zhdet kluch.

Zapusk:
  & B:\AI\nexus\python\python.exe -X utf8 B:\AI\nexus\state\shum\platezh_eip3009_proverka.py
"""
import hashlib
import json
import os
import secrets
import sys

from Crypto.Hash import keccak

# ---------------------------------------------------------------- secp256k1
P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
TOCHKA = None                      # tochka-v-dalshnom-kontekste (edinstvo)


def to4ka():
    return None


def udvoenie(t):
    if t is None:
        return None
    px, py = t
    if py % P == 0:
        return None
    lam = (3 * px * px * pow(2 * py, P - 2, P)) % P
    x = (lam * lam - 2 * px) % P
    return (x, (lam * (px - x) - py) % P)


def slozhenie(t1, t2):
    if t1 is None:
        return t2
    if t2 is None:
        return t1
    px, py = t1
    qx, qy = t2
    if px == qx:
        if (py + qy) % P == 0:
            return None
        return udvoenie(t1)
    lam = ((qy - py) * pow(qx - px, P - 2, P)) % P
    x = (lam * lam - px - qx) % P
    return (x, (lam * (px - x) - py) % P)


def umnozhenie(k, t):
    """k * t shagami udvoeniya (k — celoe)."""
    r = None
    q = t
    while k:
        if k & 1:
            r = slozhenie(r, q)
        q = udvoenie(q)
        k >>= 1
    return r


def g():
    return (GX, GY)


# ---------------------------------------------------------------- хеши и адреса
def kek(b):
    h = keccak.new(digest_bits=256)
    h.update(b)
    return h.digest()


def sha256(b):
    return hashlib.sha256(b).digest()


def adres_iz_pubyli(p):
    """EVM-adres iz publichnoy tochki: poslednie 20 bajt keccak-ot (x||y)."""
    s = p[0].to_bytes(32, "big") + p[1].to_bytes(32, "big")
    return "0x" + kek(s)[-20:].hex()


def eip55(adres):
    """EIP-55: toj zhe adres, no bukvy v raznyh regitrah (smeshannyj registr)."""
    a = adres.lower().replace("0x", "")
    hg = kek(a.encode()).hex()
    out = "0x" + "".join(ch.upper() if ch.isalpha() and int(hg[i], 16) >= 8 else ch
                         for i, ch in enumerate(a))
    return out


def adresa_ravny(a, b):
    return str(a or "").lower().replace("0x", "") == str(b or "").lower().replace("0x", "")


# ---------------------------------------------------------------- EIP-712
def nabor_tipov(name, polya):
    # polya zadany parami (imya, tip); v tipe EIP-712 pishetsya NAOBOLOT:
    # `<tip> <imya>`, naprimer `string name`. Oshibka v poryadke pechataet
    # sovsem drugoy tipHash, a znachit i chuzhoy digest — proveryalsya na
    # vektoryah (vektory_eip712.py).
    return f"{name}(" + ",".join(f"{tip} {im}" for im, tip in polya) + ")"


def hash_type(name, polya):
    return kek(nabor_tipov(name, polya).encode())


def enc32(celoe):
    return int(celoe).to_bytes(32, "big")


def enc_adres(a):
    return int(str(a).replace("0x", ""), 16).to_bytes(32, "big")


def enc_stroka(s):
    return kek(str(s).encode("utf-8"))


def enc_b32(zn):
    if isinstance(zn, str):
        zn = zn.replace("0x", "")
        return bytes.fromhex(zn.zfill(64))
    return bytes(zn)


TIPY_TRANSFER = [("address", "from"), ("address", "to"), ("value", "uint256"),
                 ("validAfter", "uint256"), ("validBefore", "uint256"),
                 ("nonce", "bytes32")]
TIPY_TRANSFER = [("from", "address"), ("to", "address"), ("value", "uint256"),
                 ("validAfter", "uint256"), ("validBefore", "uint256"),
                 ("nonce", "bytes32")]
TIPY_DOMEN = [("name", "string"), ("version", "string"),
              ("chainId", "uint256"), ("verifyingContract", "address")]

# USDC na Base: kontrakt i set' (chainId 8453). Adres poluchatelya — nasha kassa.
UDC_BASE = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
SET_BASE = 8453
KASSA_EVM = "0x0035d4f8747E418b5FB712C5ED94120b6A3cEF0A"
# 04.12.2026 01:40, zhivoy RPC base-rpc.publicnode.com: DOMAIN_SEPARATOR()
# kontrakta = 0x02fa7265e7c5d81118673727957699e4d68f74cd74b7db77da710fe8a2c7834f.
# Emu sovmestaet tol'ko domen ("USD Coin", version "2", 8453, kontrakt). S
# versiej "1" (kak v rannih primerah seti) vyhodit 24efcce7…, a znachit proverya
# podpis' doménom versii 1 my by otvergli NASTOYASHCHIE platezhi.
# Perechital v eksperiment_domen_usdc.py; domennye kandidaty pereborom nize.
VERSII_DOMENA = ("2", "1")


def domen_razdel(name, version, chain_id, kontrakt):
    th = hash_type("EIP712Domain", TIPY_DOMEN)
    return kek(th + enc_stroka(name) + enc_stroka(version) + enc32(chain_id)
               + enc_adres(kontrakt))


def struktura_hash(razmer, dannye):
    th = hash_type("TransferWithAuthorization", TIPY_TRANSFER)
    return kek(th + enc_adres(dannye["from"]) + enc_adres(dannye["to"])
               + enc32(dannye["value"]) + enc32(dannye["validAfter"])
               + enc32(dannye["validBefore"]) + enc_b32(dannye["nonce"]))


def digest_platezha(dannye, name="USD Coin", version="2",
                    chain_id=SET_BASE, kontrakt=UDC_BASE):
    """Tot zhe digest, kotoryy podpisyvayut klienty x402 shemy `exact`.
    Versiya domena po defaultu 2 — tak vyveseno v real'nom kontrakte USDC na
    Base ( DOMAIN_SEPARATOR() sovpadal; sm. kompent eksperiment_domen_usdc.py)."""
    ds = domen_razdel(name, version, chain_id, kontrakt)
    sh = struktura_hash(name, dannye)
    return kek(b"\x19\x01" + ds + sh), ds, sh


# ---------------------------------------------------------------- ECDSA: подпись и восстановление
def podpisat(z, privatnyy):
    """Podpis EIP-191/712 po digestu z: vozvraschaet (r, s, recid), s nizkim s."""
    zc = int.from_bytes(z, "big") % N
    while True:
        k = secrets.randbelow(N - 1) + 1
        R = umnozhenie(k, g())
        if R is None:
            continue
        r = R[0] % N
        if r == 0:
            continue
        try:
            s = (pow(k, -1, N) * (zc + r * privatnyy)) % N
        except Exception:                                   # noqa: BLE001
            continue
        if s == 0:
            continue
        recid = (R[1] & 1) | (2 if R[0] >= N else 0)
        if s > N // 2:
            s = N - s
            recid ^= 1
        return r, s, recid


def vosstanovit(z, r, s, recid):
    """Publichnaya tochka po podpisi; None, esli podpis' neizlechimaya."""
    if not (1 <= r < N and 1 <= s < N):
        return None
    x = r + (N if recid >= 2 else 0)
    if x >= P:
        return None
    alpha = (pow(x, 3, P) + 7) % P
    beta = pow(alpha, (P + 1) // 4, P)
    if pow(beta, 2, P) != alpha:
        return None
    y = beta if (beta & 1) == (recid & 1) else (P - beta)
    R = (x, y)
    if umnozhenie(N, R) is not None:
        return None                        # R ne na krivoy prvyadnogo poryadka
    zc = int.from_bytes(z, "big") % N
    r_inv = pow(r, -1, N)
    u1 = (-zc * r_inv) % N
    u2 = (s * r_inv) % N
    return slozhenie(umnozhenie(u1, g()), umnozhenie(u2, R))


def klyuch_sluchaynyy():
    while True:
        k = int.from_bytes(secrets.token_bytes(32), "big") % N
        if 1 <= k < N:
            return k


# ---------------------------------------------------------------- канонический конверт x402 v1
def konvert_kanonicheskiy(podpis_s_logom, set_, skhema, vkladysh):
    """Troynoe vkladysh, kak ego prisylyayut sostoyatel'nye klienty:
    payload.signature + payload.payload (den'gi vnutri)."""
    return {"x402Version": 1, "scheme": skhema, "network": set_,
            "payload": {"signature": podpis_s_logom, "payload": vkladysh}}


def _set_nazvanie(zn):
    """Odin i tot zhe Base mainnet pishut po-dvumy: klient v x402-podpolnoshaet
    stavit' korotkoe «base», a CAIP-2 (togda zhe, v nashem zhaloba-402) —
    «eip155:8453». Eto odna set', a digest platezha privyazan k chainId 8453, ne
    k slovu. Sivaem obe formuly v odnu, chtoby chestnyy klient ne poluchal
    «platezh s zamechaniem» iz-za napisa. Chuzhaya set' («base-sepolia»,
    «eip155:84532», «bip122:...») tak i ostaetsya chuzhoj."""
    s = str(zn or "").strip().lower()
    if s in ("base", "eip155:8453", "eip155:0x2105"):
        return "base"
    return s


# ---------------------------------------------------------------- проверка входящего платежа
def proveryt_platezh(konvert, my_adres=KASSA_EVM, porog_atomic=20000,
                     seychas=None, ozhidaemaya_set="base",
                     udc=UDC_BASE, nazvanie="USD Coin", versiya=None,
                     chain_id=SET_BASE):
    """Otvechaet na glavnye voprosy dveri: kto zaplatil, skol'ko, kuda, vozmozhno
    li eto vzyat'. Vozvraschaet dict s statusom i prichinami ot kazhdoy proveryki;
    deneg na blokcheyne zdes' ne spytyvaem — tol'ko podpis' i usloviya konverta."""
    it = {"status": "otkaz", "prichiny": [], "podpisant": "", "otkuda": "",
          "skolko_atomic": 0, "tsyent": 0, "kuda": "", "set": "", "schema": "",
          "nonce": "", "okno": {}, "versiya_domena": "", "digest": ""}
    if not isinstance(konvert, dict):
        it["prichiny"].append("konvert ne slovar'")
        return it
    it["set"] = str(konvert.get("network") or "")
    it["schema"] = str(konvert.get("scheme") or "")
    if str(konvert.get("x402Version")) != "1":
        it["prichiny"].append(f"x402Version={konvert.get('x402Version')} (ozhidali 1)")
    if _set_nazvanie(it["set"]) != _set_nazvanie(ozhidaemaya_set):
        it["prichiny"].append(f"set' {it['set']!r} ne {ozhidaemaya_set!r}")
    v = konvert.get("payload")
    if not isinstance(v, dict):
        it["prichiny"].append("net payload")
        return it
    sig = str(v.get("signature") or "")
    vnut = v.get("payload")
    if not isinstance(vnut, dict):
        it["prichiny"].append("deneg net vnutri payload (ozhidali vkladysh EIP-3009)")
        return it
    it["otkuda"] = str(vnut.get("from") or "")
    it["kuda"] = str(vnut.get("to") or "")
    it["nonce"] = str(vnut.get("nonce") or "")[:80]
    atom = str(vnut.get("value") or "0")
    it["skolko_atomic"] = int(atom, 16) if atom.lower().startswith("0x") else int(str(atom) or "0")
    it["tsyent"] = int(round(it["skolko_atomic"] / 10000.0))     # USDC 6 znak: 1 cent = 10 000

    if not adresa_ravny(it["kuda"], my_adres):
        it["prichiny"].append(f"platezh adresovan ne nam: {it['kuda'][:14]}…")
    if it["skolko_atomic"] < porog_atomic:
        it["prichiny"].append(f"malo: {it['tsyent']} cent. pri poroge {porog_atomic} atomic")

    try:
        va = int(vnut.get("validAfter") or 0)
        vb = int(vnut.get("validBefore") or 0)
    except (TypeError, ValueError):
        it["prichiny"].append("srok v konverte ne chislo")
        va = vb = 0
    if seychas is not None and vb:
        if seychas < va:
            it["prichiny"].append(f"eshchyo ne otkryto (validAfter {va})")
        if seychas > vb:
            it["prichiny"].append(f"srok istyok (validBefore {vb}, seychas {seychas})")
    it["okno"] = {"validAfter": va, "validBefore": vb,
                  "otkryto": (seychas is None or (va <= seychas <= (vb or 2**63 - 1)))}

    if not sig.startswith("0x") or len(sig) != 132:
        it["prichiny"].append(f"podpis' strannoy dliny: {len(sig)} simvolov")
        return it
    try:
        r = int(sig[2:66], 16)
        s = int(sig[66:130], 16)
        recid = int(sig[130:132], 16)
        if recid >= 27:
            recid -= 27
    except ValueError:
        it["prichiny"].append("podpis' ne shestnadcatrichnaya")
        return it

    # Domen, krepjashchiy podpis', podbirayetsya iz kandidatom (real'nyj USDC na
    # Base vyvesil version "2"; starye klianty byvayut s "1"). Kandidat schitaetsya
    # podoshyushchim tol'ko esli publichnyy klyuch vosstanavlivaetsya v adres
    # platchika — podtasyushchij kandidat ne vozmozhen bez podbora klyucha.
    kandidaty = [versiya] if versiya else list(VERSII_DOMENA)
    ad = ""
    pb = None
    for v_k in kandidaty:
        dig, _, _ = digest_platezha(vnut, name=nazvanie, version=v_k,
                                    chain_id=chain_id, kontrakt=udc)
        pb = vosstanovit(dig, r, s, recid)
        if pb is None:
            continue
        ad = eip55(adres_iz_pubyli(pb))
        if adresa_ravny(ad, it["otkuda"]):
            it["versiya_domena"] = v_k
            it["digest"] = dig.hex()
            break
    if pb is None:
        it["prichiny"].append("podpis' ne rasshifrovivaetsya (ne iz etoy seti/kontrakta?)")
        return it
    it["podpisant"] = ad
    if not adresa_ravny(ad, it["otkuda"]):
        it["prichiny"].append(f"podpisal ne platchik: {ad[:12]}… protivi {it['otkuda'][:12]}…")
        return it
    if it["prichiny"]:
        it["status"] = "podpis' vernaya, no est' zamechaniya"
        return it
    it["status"] = "podpis' vernaya"
    it["digest"] = dig.hex()
    return it


# ---------------------------------------------------------------- self-test
def glavnyy_progon():
    pechatay = lambda s: print(s, flush=True)   # noqa: E731
    pechatay("razreshaem: chistyu Python + pumpy secp256k1 (Crypto.Hash.keccak)")
    proverki = []

    # 1. vlastnyy klyuch: adres iz klyucha = adres iz podpisi
    priv = klyuch_sluchaynyy()
    pub = umnozhenie(priv, g())
    platchik = eip55(adres_iz_pubyli(pub))
    pechatay(f"\n[1] sluchaynyy klyuch Base, platchik: {platchik}")

    seychas = 1764840000                     # 04.12.2026 ~00:00 UTC, fixirovannoe chislo
    dannye = {"from": platchik, "to": KASSA_EVM, "value": 20000,   # 2 tsenta USDC
              "validAfter": seychas - 60, "validBefore": seychas + 600,
              "nonce": "0x" + secrets.token_bytes(32).hex()}
    dig, ds, sh = digest_platezha(dannye)
    r, s, recid = podpisat(dig, priv)
    sig = "0x%064x%064x%02x" % (r, s, recid)
    konv = konvert_kanonicheskiy(sig, "base", "exact", dannye)
    b64 = __import__("base64").b64encode(json.dumps(konv).encode()).decode()
    pechatay(f"    digest EIP-712: {dig.hex()[:32]}…")
    pechatay(f"    konvert v X-PAYMENT (base64) zanimaet {len(b64)} simvolov")

    # 2. proverka kak vyse, plus otricatel'nye sluchai
    rez = proveryt_platezh(konv, seychas=seychas)
    pechatay(f"\n[2] normal'nyy platezh: status={rez['status']!r} podpisant={rez['podpisant']} "
             f"{rez['tsyent']} cent. otkuda={rez['otkuda'][:10]}…")
    proverki.append(("podpis' vosstanavlivayetsya v adres platchika",
                     rez["status"] == "podpis' vernaya" and adresa_ravny(rez["podpisant"], platchik)))

    # podmeny sums i adresa dolzhny slomat' sovmestenie
    for men, kop in (("summa 20000 -> 200", lambda d: d.update(value=200)),
                     ("poluchatel' smyagchen", lambda d: d.update(to=eip55("0x" + "11" * 20))),
                     ("srok istyok", lambda d: d.update(validBefore=seychas - 1))):
        import copy as _c
        d2 = _c.deepcopy(dannye)
        kop(d2)
        k2 = dict(konv)
        k2["payload"] = dict(konv["payload"])
        k2["payload"]["payload"] = d2
        r2 = proveryt_platezh(k2, seychas=seychas)
        zad = "; ".join(r2["prichiny"])[:70]
        pechatay(f"    {men:22s} -> status={r2['status']!r} | {zad}")
        proverki.append((f"podmena polya: {men}", r2["status"] != "podpis' vernaya"))

    # platezh v drugoy seti (Base Sepolia) ne projdyot proveryku nashego dogovora
    d3 = dict(dannye)
    k3 = konvert_kanonicheskiy(sig, "base-sepolia", "exact", d3)
    r3 = proveryt_platezh(k3, seychas=seychas)
    pechatay(f"    set' base-sepolia     -> status={r3['status']!r} | {'; '.join(r3['prichiny'])[:70]}")
    proverki.append(("chuzhaya set' otvergnuta", r3["status"] != "podpis' vernaya"))

    # ploskiy nash vid (summa srazu v payload) — my ego tozhe chitaem, no bez podpisi
    ploskiy = {"x402Version": 1, "scheme": "exact", "network": "base",
               "payload": {"from": platchik, "to": KASSA_EVM, "amount": "20000"}}
    r4 = proveryt_platezh(ploskiy, seychas=seychas)
    pechatay(f"    nash ploskiy vid      -> status={r4['status']!r} | {'; '.join(r4['prichiny'])[:70]}")
    proverki.append(("ploskiy vid bez podpisi ne prinyat kak garantirovannyj",
                     r4["status"] != "podpis' vernaya"))

    # 3. svodka
    ok = sum(1 for _, v in proverki if v)
    print(f"\nitog: provereniy proйдeno {ok} iz {len(proverki)}")
    for nazhenie, v in proverki:
        print(("  yes  " if v else "  NET  ") + nazhenie)
    return 0 if ok == len(proverki) else 1


if __name__ == "__main__":
    sys.exit(glavnyy_progon())
