# Nopen Studio — NopenScript Kodlama Tertibi ve Yapay Zekâ Kılavuzu (`AGENTS.md`)

Bu depo ve tüm Nopen Studio depolarında çalışan **tüm geliştiriciler ve yapay zekâ ajanları** aşağıdaki **NopenScript Dil ve İsimlendirme Anayasası**'na birebir uymak zorundadır.

## 1. Gömülü Operatör Kanunu (Zorunlu)
- **Tüm gömülü operatörler küçük harfle başlar.**
  - Dil çekirdeği operatörleri: `oluştur`, `fiil`, `sil`, `ise`, `değil`, `tekrarla`, `tut`, `ile`, `bu`, `temel al`
  - Gömülü standart G/Ç operatörleri: `bas`, `yazdır`, `sayıyazdır`, `satıroku`, `yazıyaçevir`
- **`bas` ile `yazdır` farkı:**
  - `"Merhaba Dünya" >> bas.` — Metni ekrana anında yazar, **otomatik satır atlamaz** (satır sonu için açık `\n` veya `yazdır` kullanılır).
  - `"Merhaba Dünya" >> yazdır.` — Metni ekrana yazar ve **satır atlar**.
- Gömülü bir operatörü büyük harfle başlatmak (`Bas`, `Yazdır`, `İse`, `Tekrarla`, `Tut` vb.) kodlama tertibine aykırıdır.

## 2. İsimlendirme Anayasası
- **Kural A (Boşluklu Doğal Türkçe):** Geliştiriciye görünen hiçbir fiil, değişken, katalog kaydı veya örnek kodda bitişik `PascalCase` / `camelCase` kullanılmaz.
  - Yanlış: `İstekOluştur`, `MetinGönder`, `DurumKodu`, `topluyoTokenAdı`
  - Doğru: `İstek Oluştur`, `Metin Gönder`, `Durum Kodu`, `Topluyo'daki Token Adı`
  - Alt kattaki C11/NPM2 ABI sembolleri geriye dönük uyumluluk için korunur; geliştirici yüzeyi her zaman boşluklu doğal Türkçedir.
- **Kural B (Eksiksiz Türkçe Karakter):** Kullanıcıya görünen fiil, anahtar, değişken ve çıktılarda ASCII bozması (`ı→i`, `ğ→g`, `ş→s`, `ö→o`, `ü→u`, `ç→c`) yasaktır.
  - Yanlış: `BAGLANDI`, `zaman_asimi`, `yetki_hatasi`, `Komut Adi`, `Sayac`
  - Doğru: `BAĞLANDI`, `zaman aşımı`, `yetki hatası`, `Komut Adı`, `Sayaç`
- **Kural C (Alt Çizgisiz Yüzey):** Geliştirici yüzeyinde `snake_case` yasaktır. Haricî protokollerin zorunlu kıldığı wire JSON/protokol alanları (`channel_id`, `post/add` vb.) yalnızca `// @wire` işaretli kapalı iç protokol katmanında yer alabilir.
- **Görsel Ayrım:** Gömülü operatörler **küçük harfle** (`bas`, `ise`, `tekrarla`, `tut`, `oluştur`), kullanıcı değişkenleri ve SDK/kütüphane fiilleri **Baş Harfleri Büyük ve boşluklu** (`Bot`, `Komut Bekle`, `HTTP'deki İstek Oluştur`) yazılır.

## 3. NopenScript Sözdizimi Tertibi
- **Parantezli çağrı (`func(a, b)`) yasaktır (`E_PARSE`).** Çağrılar yalnızca boru (`>>`) veya `ile` operatörüyle yapılır:
  ```nopenscript
  "Merhaba Dünya" >> bas.
  30, 12 >> Topla tut.
  İstek: Oturum, "GET", "https://example.com" >> HTTP'deki İstek Oluştur.
  ```
- **Modül / kütüphane kapsam açma:** Sürekli `Topluyo'daki ...` yazmamak için `Topluyo'yu temel al.` (veya `Topluyo'yu Temel Al.`) kullanılır.
- **Kütüphane (`.nbl`) kuralları:** `--export` edilen fiiller kapsamsız (capture-free) yazılır; `{ ... tekrarla. }` döngüsü içinde dış fiilin parametresini doğrudan okumak yerine döngü öncesinde yerel bir değişkene kopyalayın.
- **Doğrulama:** PR açmadan önce derleyici, C11 runtime (ASan/UBSan dâhil), E2E testleri ve (varsa) `python3 scripts/ns-style-check.py` eksiksiz çalıştırılmalıdır.
