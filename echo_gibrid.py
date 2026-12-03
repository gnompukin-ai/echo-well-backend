# -*- coding: utf-8 -*-
"""Гибридная память колодца Эхо: векторы (Cloudflare bge-m3, бесплатно) + метки-абстракции + сводки + ключевые слова + временные метки.

Индекс — sqlite поверх живых файлов колодца, ничего не переносим: файлы остаются памятью,
индекс — только окно для машинного поиска. Пересобирается по хешам, дешёвый.

Два слоя единиц памяти:
  stroka      - живая строка страницы или целиком письмо/ответ (с точным временем, где оно есть);
  svodka      - абстракция источника (одна фраза сути от дешёвой модели), тоже векторизована -
                поиск по смыслу крупных кусков, а не только по строчкам.

Запуск:
  echo_gibrid.py rebuild          - досвежить индекс (новые строки, письма, сводки)
  echo_gibrid.py poisk "вопрос" [k] - гибридный поиск, top-k с цитатами и временем
  echo_gibrid.py status           - сколько чего в индексе
"""
import datetime
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import sys
import urllib.request

ECHO = r"F:\echo"
DB = os.path.join(ECHO, "index.db")
KEYS_ENV = r"B:\AI\nexus\keys.env"
ACCOUNT = "13e37ba9c26322f8e3420901fae0bc29"
EMB_MODEL = "@cf/baai/bge-m3"
TAG_MODEL = "@cf/meta/llama-3.1-8b-instruct"


def cf_token():
    with open(KEYS_ENV, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("CLOUDFLARE_AI_TOKEN=") and not line.startswith("#"):
                return line.split("=", 1)[1].strip()
    raise SystemExit("нет CLOUDFLARE_AI_TOKEN в keys.env")


def cf_run(model, payload, tries=3):
    url = "https://api.cloudflare.com/client/v4/accounts/%s/ai/run/%s" % (ACCOUNT, model)
    body = json.dumps(payload).encode("utf-8")
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(
                url, data=body, method="POST",
                headers={"Authorization": "Bearer " + cf_token(),
                         "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.loads(r.read().decode("utf-8"))
            if d.get("success"):
                return d.get("result") or {}
            last = str(d)[:200]
        except Exception as exc:
            last = str(exc)[:200]
    raise RuntimeError("cf_run %s: %s" % (model, last))


def embed_many(texts):
    """батч текстов -> список векторов (по порядку)."""
    out = []
    for i in range(0, len(texts), 16):
        chunk = texts[i:i + 16]
        res = cf_run(EMB_MODEL, {"text": chunk})
        data = res.get("data") or res.get("embedding") or []
        if data and isinstance(data[0], list):
            pass
        elif data and isinstance(data[0], float):
            data = [data]
        if len(data) != len(chunk):
            raise RuntimeError("эмбеддингов %s, а запросов %s" % (len(data), len(chunk)))
        out.extend(d["embedding"] if isinstance(d, dict) else d for d in data)
    return out


def blob(vec):
    return struct.pack("%sf" % len(vec), *vec)


def unblob(b):
    n = len(b) // 4
    return list(struct.unpack("%sf" % n, b))


def cosine(a, b):
    num = sum(x * y for x, y in zip(a, b))
    da = math.sqrt(sum(x * x for x in a))
    db = math.sqrt(sum(y * y for y in b))
    return num / (da * db) if da and db else 0.0


def vremya_file(path):
    """время записи: из имени письма (ггггммдд-ччммсс) точнее всего, иначе mtime файла."""
    m = re.match(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})", os.path.basename(path))
    if m:
        return "%s-%s-%sT%s:%s:%s" % m.groups()
    try:
        return datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%dT%H:%M:%S")
    except OSError:
        return ""


def source_rows():
    """все текущие единицы памяти: (zona, istochnik, data, stroke, text, vremya)."""
    rows = []
    pdir = os.path.join(ECHO, "stranicy")
    if os.path.isdir(pdir):
        for name in sorted(os.listdir(pdir)):
            if not name.endswith(".txt"):
                continue
            dat = name[:-4]
            path = os.path.join(pdir, name)
            vm = vremya_file(path)
            with open(path, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    rows.append(("stranica", name, dat, i, line, vm))
    for zona, sub in (("pismo", "razobrannye"), ("otvet", "otvety")):
        d = os.path.join(ECHO, sub)
        if os.path.isdir(d):
            for name in sorted(os.listdir(d)):
                if not name.endswith(".txt"):
                    continue
                path = os.path.join(d, name)
                with open(path, encoding="utf-8") as f:
                    body = [l.strip() for l in f if l.strip() and not l.startswith("#")]
                if not body:
                    continue
                m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
                dat = m.group(1) if m else ""
                rows.append((zona, name, dat, 0, " ".join(body)[:2000], vremya_file(path)))
    # живые (неразобранные) письма тоже
    d = os.path.join(ECHO, "vhodyashchie")
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if not name.endswith(".txt"):
                continue
            path = os.path.join(d, name)
            with open(path, encoding="utf-8") as f:
                body = [l.strip() for l in f if l.strip() and not l.startswith("#")]
            if not body:
                continue
            m = re.match(r"(\d{4}-\d{2}-\d{2})", name)
            rows.append(("pismo", name, m.group(1) if m else "", 0,
                         " ".join(body)[:2000], vremya_file(path)))
    return rows


def tags_for(text):
    """абстракция: три слова темы от дешёвой модели; тихо пусто при отказе."""
    try:
        res = cf_run(TAG_MODEL, {
            "messages": [{"role": "user", "content":
                "Назови ровно три слова темы этого текста, через запятую, по-русски, без объяснений:\n\n"
                + text[:600]}],
            "max_tokens": 24}, tries=1)
        out = (res.get("result") or res.get("response") or "")
        if isinstance(out, list):
            out = " ".join(str(x) for x in out)
        return re.sub(r"\s+", " ", str(out)).strip()[:120]
    except Exception:
        return ""


def svodka_dlya(text):
    """слой абстракций: одна фраза сути источника; честная цитата-огрызок при отказе модели."""
    try:
        res = cf_run(TAG_MODEL, {
            "messages": [{"role": "user", "content":
                "Одной короткой фразой, по-русски, в 25 слов, передай суть этого текста. "
                "Без оценок и пояснений:\n\n" + text[:3000]}],
            "max_tokens": 70}, tries=1)
        out = (res.get("result") or res.get("response") or "")
        out = re.sub(r"\s+", " ", str(out)).strip()[:300]
        if out:
            return out
    except Exception:
        pass
    return text[:160] + " ..."


def rebuild():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS zapisi(klyuch TEXT PRIMARY KEY, zona TEXT, istochnik TEXT, data TEXT, stroke INTEGER, text TEXT, vec BLOB, metki TEXT, hash TEXT)")
    cols = [c[1] for c in con.execute("PRAGMA table_info(zapisi)")]
    if "vremya" not in cols:
        con.execute("ALTER TABLE zapisi ADD COLUMN vremya TEXT DEFAULT ''")
    have = {k: (h, v or "") for k, h, v in
            con.execute("SELECT klyuch, hash, vremya FROM zapisi")}
    rows = source_rows()
    touched = set()
    nuzhno = []
    metki_src = {}
    for zona, src, dat, stroke, text, vm in rows:
        key = "%s|%s|%d" % (zona, src, stroke)
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()
        touched.add(key)
        staro = have.get(key)
        if staro and staro[0] == h and (staro[1] == vm or not vm):
            continue
        nuzhno.append((zona, src, dat, stroke, text, vm, key, h))
    if nuzhno:
        vecs = embed_many([r[4] for r in nuzhno])
        for (zona, src, dat, stroke, text, vm, key, h), vec in zip(nuzhno, vecs):
            if src not in metki_src:
                metki_src[src] = tags_for(text)
            con.execute(
                "INSERT OR REPLACE INTO zapisi(klyuch,zona,istochnik,data,stroke,text,vec,metki,hash,vremya) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (key, zona, src, dat, stroke, text, blob(vec), metki_src[src], h, vm))
    # слой абстракций: одна сводка на источник, тоже вектор и метки
    tel = {}
    for zona, src, dat, stroke, text, vm in rows:
        info = tel.setdefault(src, {"zona": zona, "dat": dat, "vm": "", "parts": []})
        info["parts"].append(text)
        if vm > info["vm"]:
            info["vm"] = vm
    sv_novye = []
    for src, info in tel.items():
        polny = " ".join(info["parts"])[:4000]
        h = hashlib.sha1(polny.encode("utf-8")).hexdigest()
        key = "svodka|%s" % src
        touched.add(key)
        if have.get(key, ("", ""))[0] == h:
            continue
        sv_novye.append((key, info, polny, h))
    if sv_novye:
        teкsty = [svodka_dlya(polny) for _, _, polny, _ in sv_novye]
        svecs = embed_many(teкsty)
        for (key, info, polny, h), svt, vec in zip(sv_novye, teкsty, svecs):
            met = metki_src.get(key.split("|", 1)[1]) or tags_for(polny)
            con.execute(
                "INSERT OR REPLACE INTO zapisi(klyuch,zona,istochnik,data,stroke,text,vec,metki,hash,vremya) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (key, "svodka", key.split("|", 1)[1], info["dat"], -1, svt, blob(vec), met, h, info["vm"]))
    # чистим то, чего больше нет (передвинутые/снятые строки и осиротевшие сводки)
    for key in list(have):
        if key not in touched:
            con.execute("DELETE FROM zapisi WHERE klyuch=?", (key,))
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM zapisi").fetchone()[0]
    ns = con.execute("SELECT COUNT(*) FROM zapisi WHERE zona='svodka'").fetchone()[0]
    con.close()
    print("индекс свеж: %d записей (сводок %d), обновлено %d" % (n, ns, new_count(nuzhno, sv_novye)))


def new_count(nuzhno, sv_novye):
    return len(nuzhno) + len(sv_novye)


def words(q):
    return [w for w in re.split(r"[^\wà-ÿÀ-ŸёЁ0-9-]+", q.lower()) if len(w) > 2]


def poisk(query, k=6):
    con = sqlite3.connect(DB)
    rows = con.execute("SELECT zona,istochnik,data,stroke,text,vec,metki,vremya FROM zapisi").fetchall()
    con.close()
    if not rows:
        return []
    try:
        qv = embed_many([query])[0]
    except Exception:
        qv = None
    qw = words(query)
    scored = []
    for zona, src, dat, stroke, text, vb, metki, vm in rows:
        try:
            vec = unblob(vb)
        except Exception:
            continue
        cos = cosine(qv, vec) if qv else 0.0
        tl = text.lower()
        kw = sum(1 for w in qw if w in tl) / max(1, len(qw)) if qw else 0.0
        ml = (metki or "").lower()
        bonus = 0.15 * sum(1 for w in qw if w in ml) / max(1, len(qw)) if qw else 0.0
        scored.append((cos + 0.4 * kw + bonus, cos, kw, zona, src, dat, stroke, text, metki, vm))
    scored.sort(key=lambda t: -t[0])
    return scored[:k]


def status():
    con = sqlite3.connect(DB)
    try:
        per = dict(con.execute("SELECT zona, COUNT(*) FROM zapisi GROUP BY zona").fetchall())
        withm = con.execute("SELECT COUNT(*) FROM zapisi WHERE metki != ''").fetchone()[0]
        svrem = con.execute("SELECT COUNT(*) FROM zapisi WHERE vremya != ''").fetchone()[0]
        print("индекс: %s, с метками %d, со временем %d" % (per, withm, svrem))
    except sqlite3.OperationalError:
        print("индекса ещё нет")
    con.close()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "rebuild":
        rebuild()
    elif cmd == "poisk":
        q = sys.argv[2]
        k = int(sys.argv[3]) if len(sys.argv) > 3 else 6
        for s, cos, kw, zona, src, dat, stroke, text, metki, vm in poisk(q, k):
            print("[%.3f v=%.3f k=%.2f] %s %s %s %s: %s" % (s, cos, kw, zona, src, dat, vm, text[:160]))
    else:
        status()


if __name__ == "__main__":
    main()
