#!/usr/bin/env python3
"""Check NopenScript v2 source style without loading project providers."""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

TOKEN = re.compile(r'//[^\n]*|"(?:[^"\\]|\\.)*"|\'(?<!\w\x27)(?:[^\'\\\n]|\\.)\'|\|[^|\n]+\||[^\W\d]\w*|[^\s]', re.UNICODE)
WORD = re.compile(r'[^\W\d]\w*\Z')
OPERATORS = {"oluştur", "ise", "değil", "tekrarla", "tut", "sil", "ile", "kat"}
WRONG = {"sayac", "artir", "genislik", "yukseklik", "icerik", "yardim", "kirmizi",
         "dugme", "yazdir", "olustur", "sabitlemek", "tikla", "gonder", "yukselt",
         "baslat", "calistir", "bagla", "sayfaadresi", "buton", "renksayaci",
         "sayi", "gecici", "islem", "ılk", "ıkıncı", "deger", "sonuc", "acik", "sinir"}


def folded(word: str) -> str:
    return word.translate(str.maketrans({"I": "ı", "İ": "i"})).lower()


def names(text: str):
    tokens = [(item.group(), item.start()) for item in TOKEN.finditer(text)
              if not item.group().startswith("//")]
    for index, (word, at) in enumerate(tokens):
        low = folded(word)
        previous = tokens[index - 1][0] if index else ""
        after = tokens[index + 1][0] if index + 1 < len(tokens) else ""
        if (low, folded(after)) in {("temel", "al"), ("yok", "et")}:
            yield at, "E_OPERATÖR", f"Eski operatör {word} {after}"
        if low in OPERATORS and word != low:
            yield at, "E_OPERATÖR", f"Küçük harfli operatör bekleniyor: {word}"
        if word != "oluştur":
            continue

        tail = tokens[index + 1:]
        parts = []
        for value, _ in tail:
            if value in {".", ":"}:
                break
            if value.startswith("|") and not parts:
                parts.extend(value[1:-1].split())
                break
            if not WORD.fullmatch(value):
                break
            parts.append(value)
        if not parts:
            continue
        name = " ".join(parts)
        is_verb = previous == "Fiil"
        if is_verb and name[0].isupper():
            yield at, "U_FİİL_AD", name
        if not is_verb and name[0].islower():
            yield at, "U_NESNE_AD", name
        if (len(name) > 40 or "_" in name or any(folded(part) in WRONG for part in parts)
                or any(a.islower() and b.isupper() for part in parts for a, b in zip(part, part[1:]))):
            yield at, "U_KISA_AD", name


def self_test() -> None:
    good = '// "Temel Al"\nFiil oluştur |yazı ekle|: { "yok et" tut. }\nTablo oluştur Reçete.\n'
    assert list(names(good)) == []
    bad = 'Fiil oluştur |Yaz Adi|.\noluştur Küçük_ad.\noluştur sayac.\nPanel’i Temel Al.\n'
    assert [code for _, code, _ in names(bad)] == [
        "U_FİİL_AD", "U_KISA_AD", "U_NESNE_AD", "U_KISA_AD", "E_OPERATÖR"
    ]
    print("NS_STYLE_SELF_TEST PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if args.self_test:
        self_test()
    root = args.root.resolve()
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "*.ns"],
                            check=True, capture_output=True, text=True).stdout
    files = [root / name for name in listed.split("\0") if name]
    violations = 0
    for file in files:
        source = file.read_text(encoding="utf-8")
        for at, code, message in names(source):
            line = source.count("\n", 0, at) + 1
            col = at - source.rfind("\n", 0, at)
            print(f"{file.relative_to(root)}:{line}:{col}: {code}: {message}")
            violations += 1
    print(f"NS_STYLE_CHECK {'FAIL' if violations else 'PASS'} files={len(files)} violations={violations}")
    return bool(violations)


if __name__ == "__main__":
    raise SystemExit(main())
