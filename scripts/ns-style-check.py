#!/usr/bin/env python3
"""Nopen Studio Dil ve İsimlendirme Anayasası CI Kapısı (ns-style-check).

Kurallar:
  - Kural A (Boşluklu Doğal Türkçe): Geliştiriciye görünen fiil, değişken, katalog kaydı
    veya örnek kodda bitişik PascalCase/camelCase (İstekOluştur, MetinGönder, DurumKodu vb.) yasak.
  - Kural B (Eksiksiz Türkçe Karakter): ASCII bozması Türkçe (BAGLANDI, zaman_asimi,
    yetki_hatasi, basarili, govde, Komut Adi vb.) yasak.
  - Kural C (Alt Çizgisiz Yüzey): Geliştirici yüzeyinde snake_case yasak; haricî protokollerin
    zorunlu kıldığı wire JSON/protokol alanları yalnızca `// @wire` veya `// @wire-begin`..`// @wire-end`
    işaretli kapalı iç katmanda bulunabilir.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

TR_UPPER = "A-ZÇĞİÖŞÜ"
TR_LOWER = "a-zçğıöşü"
TR_LETTER = TR_UPPER + TR_LOWER

# Standart teknik kısaltma / protokol / marka adları (Kural A istisnası).
ALLOWED_PROPER_TOKENS = {
    "WebSocket",
    "NopenOS",
    "NopenScript",
    "NopenBot",
    "NopenStudio",
    "NopenEditor",
    "NopenRuntime",
    "NopenTopluyoSDK",
    "TopluyoBOT",
    "TopluyoBOTJS",
    "NSDemo",
    "Gzip",
    "Deflate",
    "Base64",
    "SHA256",
    "HMACSHA256",
    "PBKDF2HMACSHA256",
    "GitHub",
    "Android",
    "Bearer",
    "HTTP",
    "HTTPS",
    "WSS",
    "WS",
    "UDP",
    "TCP",
    "TLS",
    "JSON",
    "ZIP",
    "UTF",
    "UTC",
    "API",
    "Api",
    "Ms",
    "ID",
    "URL",
    "UUID",
    "OK",
    "U8", "U16", "U32", "U64",
    "I8", "I16", "I32", "I64",
    "F32", "F64",
}

# Kural A: bitişik PascalCase / camelCase veya KISALTMA+Kelime (ör. İstekOluştur, TLSBağlan, UDPAç).
RE_CAMEL_OR_PASCAL = re.compile(rf"[{TR_LOWER}][{TR_UPPER}]|[{TR_UPPER}]{{2,}}[{TR_LOWER}]")

# Kural B: Bilinen ASCII-bozması Türkçe sözcükler (Türkçe küçük harfe çevrilmiş tam sözcük eşleşmesi).
ASCII_TURKISH_CORRUPTIONS = {
    "baglandi", "baglandı", "bagli", "baglı", "baglan", "baglanti", "baglantı",
    "zaman_asimi", "zaman_asımı", "asimi", "asımı", "asim", "asım",
    "yetki_hatasi", "hatasi",
    "basarili", "basarılı", "basarisiz", "basarısız", "baslat", "basla", "baslik", "baslık",
    "govde", "gonder", "gonderi", "gonderildi",
    "hiz", "siniri", "sinir",
    "kapali", "kapanis", "kapanıs", "kapatiliyor",
    "gecerli", "gecersiz",
    "kullanici", "surum", "guvensiz", "guvenli",
    "arguman", "durum_kodu", "tekrar_dene",
    "sayac", "olayi", "bos",
    "calisiyorum", "calısıyorum", "calisiyor", "calısıyor", "dınlenıyor",
    "sozluk", "kucuk", "buyuk", "acik", "acık", "isik", "ısık", "sonuc",
    "yanit", "yanitla", "yanitlandi", "atisi",
    "tur", "adi", "komut_mu", "kanal_id", "kullanici_id",
    "grup_id", "gonderi_id", "transfer_id", "oturum_gecersiz",
    "bos_token", "protokol_hatasi", "el_sikisma_hatasi", "el_sıkısma_hatası",
    "hiz_siniri", "guvensiz_adres", "hazir",
    "yanki", "satir", "kullanim", "ornek", "ozel", "uygulama_hatasi",
    "ıstek", "ıptal",
}

# Kural D: Tüm gömülü operatörler küçük harfle başlar (Bas, Yazdır, İse, Tekrarla, Tut vb. yasak).
BUILTIN_LOWERCASE_OPS = {
    "bas", "yazdır", "sayıyazdır", "satıroku", "yazıyaçevir",
    "ise", "değil", "tekrarla", "tut", "ile",
}
RE_AFTER_LOCATIVE = re.compile(rf"['’](?:ndaki|ndeki|daki|deki|taki|teki)(?:\s+[{TR_LETTER}]+)*\s*$")
RE_SNAKE = re.compile(rf"(?<![{TR_LETTER}0-9_])([{TR_LETTER}][{TR_LETTER}0-9]*_[{TR_LETTER}0-9_]+)(?![{TR_LETTER}0-9_])")
RE_NOPEN_SUBSCRIPT = re.compile(rf"^[{TR_LETTER}][{TR_LETTER}0-9]*_(?:[0-9]+|[{TR_LETTER}][{TR_LETTER}0-9]*)_$")
RE_WORD = re.compile(rf"[{TR_LETTER}0-9]+")
RE_STRING_LIT = re.compile(r'"(?:\\.|[^"\\])*"')
RE_URL_OR_MIME = re.compile(r"^(?:https?|wss?)://|^[a-z0-9.+-]+/[a-z0-9.+_-]+$|^/?!api|^/?!bot|^/?!apis", re.I)
RE_HTTP_HEADER = re.compile(r"^(?:Content-Type|Authorization|User-Agent|Accept|Retry-After|X-[A-Za-z0-9-]+|Bearer\b)", re.I)


def tr_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


def strip_ns_comment(line: str) -> str:
    in_str = False
    esc = False
    for i, ch in enumerate(line):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                return line[:i]
    return line


def check_token_rule_a(token: str) -> bool:
    if token in ALLOWED_PROPER_TOKENS:
        return True
    # Kesme işareti öncesi kökü kontrol et
    base = token.split("'")[0].split("’")[0]
    if base in ALLOWED_PROPER_TOKENS:
        return True
    return RE_CAMEL_OR_PASCAL.search(base) is None


def is_ascii_corrupted(word: str) -> bool:
    return tr_lower(word) in ASCII_TURKISH_CORRUPTIONS


def check_text_rule_b(text: str) -> list[str]:
    bad: list[str] = []
    for m in RE_WORD.finditer(text):
        w = m.group(0)
        if is_ascii_corrupted(w):
            bad.append(w)
    return bad


def check_ns_content(label: str, text: str) -> list[str]:
    errors: list[str] = []
    in_wire_block = False
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        if "@wire-begin" in raw_line:
            in_wire_block = True
            continue
        if "@wire-end" in raw_line:
            in_wire_block = False
            continue
        if in_wire_block or "@wire" in raw_line:
            continue

        code = strip_ns_comment(raw_line)
        if not code.strip():
            continue

        # 1. String literalleri içinde Kural B ve Kural C denetimi (URL/HTTP başlık/regex hariç)
        for sm in RE_STRING_LIT.finditer(code):
            lit = sm.group(0)[1:-1]
            if not lit or RE_URL_OR_MIME.search(lit) or RE_HTTP_HEADER.search(lit):
                continue
            if lit.startswith("^") or lit.startswith("{") or lit.startswith("[") or lit.endswith(".json") or lit.endswith(".txt") or lit.endswith(".nkv"):
                continue
            for m_snake in RE_SNAKE.finditer(lit):
                tok = m_snake.group(1)
                if not RE_NOPEN_SUBSCRIPT.match(tok):
                    errors.append(f"{label}:{lineno}: [Kural C] Metin içinde alt çizgili anahtar/değer yasak: {tok!r}")
            for bad_word in check_text_rule_b(lit):
                errors.append(f"{label}:{lineno}: [Kural B] Metin içinde ASCII bozması Türkçe yasak: {bad_word!r}")

        # 2. Kod yüzeyi (string literalleri temizlenmiş) üzerinde Kural A, B, C, D
        code_no_str = RE_STRING_LIT.sub(" ", code)
        for m_snake in RE_SNAKE.finditer(code_no_str):
            tok = m_snake.group(1)
            if not RE_NOPEN_SUBSCRIPT.match(tok):
                errors.append(f"{label}:{lineno}: [Kural C] Kodda snake_case tanımlayıcı yasak: {tok!r}")

        for wm in re.finditer(rf"[{TR_LETTER}][{TR_LETTER}0-9'’]*", code_no_str):
            tok = wm.group(0)
            base = tok.split("'")[0].split("’")[0]
            if not check_token_rule_a(tok):
                errors.append(f"{label}:{lineno}: [Kural A] Bitişik PascalCase/camelCase yasak (boşluklu Türkçe kullanın): {base!r}")
            if is_ascii_corrupted(base):
                errors.append(f"{label}:{lineno}: [Kural B] ASCII bozması Türkçe tanımlayıcı yasak: {base!r}")
            low = tr_lower(base)
            if low in BUILTIN_LOWERCASE_OPS and base != low:
                before = code_no_str[:wm.start()]
                if not RE_AFTER_LOCATIVE.search(before) and not before.rstrip().endswith("|"):
                    errors.append(f"{label}:{lineno}: [Kural D] Gömülü operatör küçük harfle başlamalı: {base!r} -> {low!r}")

    return errors


def check_modules_tsv(path: Path, root: Path) -> list[str]:
    errors: list[str] = []
    label = str(path.relative_to(root))
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 2:
            continue
        alias = parts[1]
        for seg in alias.split("."):
            for word in seg.split():
                if "_" in word:
                    errors.append(f"{label}:{lineno}: [Kural C] SDK fiil adında alt çizgi yasak: {alias!r}")
                if not check_token_rule_a(word):
                    errors.append(f"{label}:{lineno}: [Kural A] SDK fiil adında bitişik yazım yasak: {alias!r} ({word!r})")
                if is_ascii_corrupted(word):
                    errors.append(f"{label}:{lineno}: [Kural B] SDK fiil adında ASCII bozması Türkçe yasak: {alias!r} ({word!r})")
    return errors


def check_json_catalog(path: Path, root: Path) -> list[str]:
    errors: list[str] = []
    label = str(path.relative_to(root))
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and isinstance(doc.get("exports"), list):
        for i, exp in enumerate(doc["exports"]):
            name = exp.get("name", "")
            for word in name.split():
                if "_" in word:
                    errors.append(f"{label}:exports[{i}]: [Kural C] Dışa aktarım adında alt çizgi yasak: {name!r}")
                if not check_token_rule_a(word):
                    errors.append(f"{label}:exports[{i}]: [Kural A] Dışa aktarım adında bitişik yazım yasak: {name!r}")
                if is_ascii_corrupted(word):
                    errors.append(f"{label}:exports[{i}]: [Kural B] Dışa aktarım adında ASCII bozması Türkçe yasak: {name!r}")
            for p in exp.get("params", []):
                pname = p.get("name", "")
                for word in pname.split():
                    if "_" in word or not check_token_rule_a(word) or is_ascii_corrupted(word):
                        errors.append(f"{label}:exports[{i}].param: [Kural A/B/C] Geçersiz parametre adı: {pname!r}")
    return errors


def check_kotlin_nopen_surfaces(path: Path, root: Path) -> list[str]:
    """NopenEditor içindeki SdkCatalog.kt ve ProjectTemplates.kt NopenScript yüzeylerini denetler."""
    errors: list[str] = []
    label = str(path.relative_to(root))
    text = path.read_text(encoding="utf-8")
    if path.name == "SdkCatalog.kt":
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.search(r'VerbDescriptor\("[^"]+",\s*"([^"]+)"', line)
            if not m:
                continue
            alias = m.group(1)
            for seg in alias.split("."):
                for word in seg.split():
                    if "_" in word or not check_token_rule_a(word) or is_ascii_corrupted(word):
                        errors.append(f"{label}:{lineno}: [Kural A/B/C] SdkCatalog takma adı geçersiz: {alias!r}")
    elif path.name == "ProjectTemplates.kt":
        # Triple-quoted NopenScript şablon gövdelerini çıkarıp doğrudan check_ns_content ile denetle
        for idx, m in enumerate(re.finditer(r'"""\n(.*?)\n\s*"""', text, re.S), 1):
            block = m.group(1)
            errors.extend(check_ns_content(f"{label}#template{idx}", block))
    return errors


def run_self_test() -> int:
    samples = [
        ("Kural A (İstekOluştur)", 'İstek: Ag, "GET", Adres >> HTTP\'deki İstekOluştur.\n'),
        ("Kural A (MetinGönder)", 'WS, "Selam" >> WebSocket\'teki MetinGönder.\n'),
        ("Kural B (BAGLANDI)", '"BAGLANDI" tut.\n'),
        ("Kural B (Komut Adi)", 'Komut Adi: "durum".\n'),
        ("Kural C (zaman_asimi)", 'Tür = "zaman_asimi" ise { 1 tut. }\n'),
        ("Kural D (Bas)", '"Merhaba Dünya" >> Bas.\n'),
        ("Kural D (Tekrarla)", 'Devam = 1 ise Tekrarla.\n'),
    ]
    for title, src in samples:
        errs = check_ns_content("selftest.ns", src)
        if not errs:
            print(f"SELF-TEST FAIL: {title} yakalanamadı!", file=sys.stderr)
            return 1
    clean = '"Merhaba Dünya" >> bas.\nTopluyo\'yu temel al.\nBot: "TOKEN" >> Başlat.\nKomut: Bot >> Komut Bekle.\nBot, "Aktifim!" >> Yanıtla.\n'
    errs = check_ns_content("clean.ns", clean)
    if errs:
        print(f"SELF-TEST FAIL: Temiz kod reddedildi: {errs}", file=sys.stderr)
        return 1
    print("SELF_TEST PASS (7 negative violations caught, clean NopenScript accepted)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Nopen Studio Dil ve İsimlendirme Anayasası CI denetleyici")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="Denetlenecek depo kökü")
    parser.add_argument("--self-test", action="store_true", help="Negatif/pozitif doğrulama testini çalıştır")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    root = Path(args.root).resolve()
    errors: list[str] = []
    checked = 0

    for tsv in sorted(root.glob("api/*/sdk/modules.tsv")):
        checked += 1
        errors.extend(check_modules_tsv(tsv, root))

    for ns_dir in ("api", "src", "examples"):
        base = root / ns_dir
        if not base.exists():
            continue
        for ns in sorted(base.rglob("*.ns")):
            if "build" in ns.parts:
                continue
            checked += 1
            errors.extend(check_ns_content(str(ns.relative_to(root)), ns.read_text(encoding="utf-8")))

    for jf in [root / "nopen.package.json", *sorted(root.glob("packages/*/*/manifest.json"))]:
        if jf.is_file():
            checked += 1
            errors.extend(check_json_catalog(jf, root))

    for kt in [
        root / "app/src/main/java/studio/nopen/editor/editor/SdkCatalog.kt",
        root / "app/src/main/java/studio/nopen/editor/project/ProjectTemplates.kt",
    ]:
        if kt.is_file():
            checked += 1
            errors.extend(check_kotlin_nopen_surfaces(kt, root))

    if errors:
        for err in errors:
            print(f"STYLE_FAIL {err}", file=sys.stderr)
        print(f"NS_STYLE_CHECK FAIL files={checked} violations={len(errors)}", file=sys.stderr)
        return 1

    print(f"NS_STYLE_CHECK PASS root={root.name} files={checked} violations=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
