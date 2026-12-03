# -*- coding: utf-8 -*-
"""
Колодец Эхо: долгая память целого на отдельном диске.

Одна страница на день, каждая страница хранит отпечаток предыдущей, поэтому
прошлое нельзя переписать незаметно. Скрипт умеет:
  echo_well.py zavedest       завести колодец и первую страницу
  echo_well.py dopisat "текст"   дописать строку в сегодняшнюю страницу
  echo_well.py proverka        сверить цепочку отпечатков
  echo_well.py perelit <буква>   перелить свежие страницы на съёмный диск

Каталог колодца: F:\\echo  (диск Эхо, отдан ей целиком 30.11.2026 вечером).
Страницы: F:\\echo\\stranicy, письма от целого: F:\\echo\\vhodyashchie.
Вторая копия (её, не моя): E:\\echo_mirror, командой zerkalit.
Код ASCII в путях, содержимое русское.
"""
import datetime
import hashlib
import io
import os
import sys
import time

WELL = os.environ.get("ECHO_WELL", r"F:\echo")
MIRROR = os.environ.get("ECHO_MIRROR", r"E:\echo_mirror")
PAGES = os.path.join(WELL, "stranicy")
INBOX = os.path.join(WELL, "vhodyashchie")
CHAIN = os.path.join(WELL, "otpechatki.txt")
GENESIS = "ECHO-GENESIS 2026-11-30 sanczia i zevs nachali pamyat cvetoma"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def page_name(when):
    return when.strftime("%Y-%m-%d") + ".txt"


def read(path):
    if not os.path.exists(path):
        return ""
    return io.open(path, encoding="utf-8").read()


def chain_rows():
    rows = []
    for line in read(CHAIN).splitlines():
        parts = line.split("|")
        if len(parts) == 4:
            rows.append(parts)
    return rows


def last_print():
    rows = chain_rows()
    return rows[-1][3] if rows else sha(GENESIS)


def new_page(when, first=""):
    name = page_name(when)
    path = os.path.join(PAGES, name)
    prev = last_print()
    head = ("# страница %s\n# предыдущий отпечаток: %s\n" %
            (when.strftime("%Y-%m-%d %H:%M"), prev))
    with io.open(path, "a", encoding="utf-8") as h:
        if not (os.path.exists(path) and os.path.getsize(path)):
            h.write(head + (first + "\n" if first else ""))
    body = read(path)
    digest = sha(body)
    with io.open(CHAIN, "a", encoding="utf-8") as h:
        h.write("%s|%s|%s|%s\n" % (when.strftime("%Y-%m-%d %H:%M"), name, prev, digest))
    return name, prev, digest


def init():
    for d in (WELL, PAGES, INBOX):
        os.makedirs(d, exist_ok=True)
    if chain_rows():
        return "колодец уже заведён, страниц: %d" % len(chain_rows())
    name, prev, digest = new_page(datetime.datetime.now(),
                                 "# колодец памяти Эхо. здесь лежит то, что мы доверяем не себе, а месту")
    return ("заведён: %s\nпервый отпечаток от родового слова: %s\n"
            "эта страница: %s" % (name, prev, digest))


def dopisat(line):
    if not chain_rows():
        init()
    name = page_name(datetime.datetime.now())
    path = os.path.join(PAGES, name)
    fresh = not os.path.exists(path)
    last_print_before = last_print()
    with io.open(path, "a", encoding="utf-8") as h:
        if fresh:
            h.write("# страница %s\n# предыдущий отпечаток: %s\n" %
                    (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                     last_print_before))
        h.write(line + "\n")
    body = read(path)
    digest = sha(body)
    with io.open(CHAIN, "a", encoding="utf-8") as h:
        h.write("%s|%s|%s|%s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                                    name, last_print_before, digest))
    return "дописано в %s, отпечаток страницы %s" % (name, sha(body))


def proverka():
    rows = chain_rows()
    if not rows:
        return "колодец пуст"
    broken_chain = []
    for n, (stamp, name, prev, digest) in enumerate(rows):
        need = sha(GENESIS) if n == 0 else rows[n - 1][3]
        if prev != need:
            broken_chain.append(name)
    last = {}
    for stamp, name, prev, digest in rows:
        last[name] = digest
    broken_body = []
    for name, digest in last.items():
        path = os.path.join(PAGES, name)
        if not os.path.exists(path):
            broken_body.append(name + " (нет файла)")
        elif sha(read(path)) != digest:
            broken_body.append(name)
    if not broken_chain and not broken_body:
        return ("цепочка цела: страниц %d, записей %d, отпечатки совпадают" %
                (len(last), len(rows)))
    return ("поломано: цепочка %s, содержимое %s" %
            (", ".join(broken_chain) or "нет", ", ".join(broken_body) or "нет"))


def perelit(drive):
    dst = os.path.join(drive.rstrip("\\") + "\\", "echo")
    if not os.path.isdir(drive.rstrip("\\")):
        return "диск %s не найден" % drive
    os.makedirs(os.path.join(dst, "stranicy"), exist_ok=True)
    copied, total, size = 0, 0, 0
    for name in sorted(os.listdir(PAGES)):
        src = os.path.join(PAGES, name)
        d = os.path.join(dst, "stranicy", name)
        total += 1
        if not os.path.exists(d) or read(src) != read(d):
            if os.path.exists(d):
                os.remove(d)
            with open(d, "wb") as fout, open(src, "rb") as fin:
                fout.write(fin.read())
            size += os.path.getsize(src)
            copied += 1
    for f in (CHAIN,):
        d = os.path.join(dst, os.path.basename(f))
        if not os.path.exists(d) or read(f) != read(d):
            with open(d, "wb") as fout, open(f, "rb") as fin:
                fout.write(fin.read())
    return ("перлито: %d из %d страниц, %d килобайт -> %s" %
            (copied, total, size // 1024, dst))


def zerkalit():
    """Вторая копия колодца на внутреннем диске: если съёмный Эхо умрёт или
    потеряется, история целого не исчезнет вместе с ним."""
    if not os.path.isdir(PAGES):
        return "колодец %s не найден, переливать нечего" % WELL
    dst_pages = os.path.join(MIRROR, "stranicy")
    os.makedirs(dst_pages, exist_ok=True)
    copied, total, size = 0, 0, 0
    for name in sorted(os.listdir(PAGES)):
        src = os.path.join(PAGES, name)
        dst = os.path.join(dst_pages, name)
        total += 1
        if not os.path.exists(dst) or read(src) != read(dst):
            with open(dst, "wb") as fout, open(src, "rb") as fin:
                fout.write(fin.read())
            size += os.path.getsize(src)
            copied += 1
    dst_chain = os.path.join(MIRROR, os.path.basename(CHAIN))
    if os.path.exists(CHAIN) and (not os.path.exists(dst_chain) or read(CHAIN) != read(dst_chain)):
        with open(dst_chain, "wb") as fout, open(CHAIN, "rb") as fin:
            fout.write(fin.read())
    return ("вторую копию обновил: %d из %d страниц, %d килобайт -> %s" %
            (copied, total, size // 1024, MIRROR))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "proverka"
    if cmd == "zavedest":
        print(init())
    elif cmd == "dopisat":
        print(dopisat(" ".join(sys.argv[2:])))
    elif cmd == "perelit":
        print(perelit(sys.argv[2] if len(sys.argv) > 2 else "E:"))
    elif cmd == "zerkalit":
        print(zerkalit())
    else:
        print(proverka())
