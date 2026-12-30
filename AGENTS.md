# NopenScript v2 dil anayasası

1. Yerleşik operatörler tek kelime ve küçük harflidir. `oluştur`, `ise`, `değil`, `tekrarla`, `tut`, `sil`, `ile` ve `kat` kanonik biçimlerdir. `>>` çağrıda `ile` ile eşdeğerdir. `.nst` eşlemeleri kanonik biçimleri korur.
2. Nesneler, değişkenler ve şablonlar büyük harfle başlar. Örnekler `Sayaç`, `Tam`, `Tablo` ve `Düğme`.
3. Fiiller küçük harfle başlar. Örnekler `topla`, `yaz`, `başlat` ve `oyun aç`.
4. Adlarda kısa, doğal Türkçe ve tam Türkçe karakterler kullanın. Birden çok kelimeyi boşlukla ayırın. Kaynak adlarında alt çizgi kullanmayın. ABI ve haricî veri anahtarları kendi biçimlerini korur.
5. Türden sonra `oluştur` yazın. `Fiil` bir türdür. `Fiil oluştur |topla|: Tam A, Tam B { (A + B) tut. }` örneğinde çizgiler isteğe bağlıdır.
6. Çağrıları `30, 12 >> topla.` veya `30, 12 ile topla.` biçiminde yazın. Parantezler ifadeleri gruplar. Bir nesne tek şablondan miras alır ve blokta oluşturulan nesneler otomatik olarak üst nesneye eklenir.

`"Merhaba" >> bas.` satır sonu eklemeden yazar. Standart konsol fiili `"Merhaba" >> yaz.` satır sonu ekler. Kütüphane kapsamını `kat "kitap".` veya `Kitap'ı kat.` ile açın. Tırnaklı bildirim dosya kapsamında yazılır. `--export` ile dışa aktarılan fiiller dış yerel değişkenleri yakalayamaz.

Geliştirme ve CI derlemelerinde `--katı` kullanın veya `nopen.project.json` dosyasına `"strict": true` ekleyin. Dil tanıları varsayılan modda sadece uyarı olarak bildirilen ad kusurlarını katı modda hata olarak sunar.

PR öncesinde .NET 10 derleyici ve Lexer testlerini, C11 Runtime testlerini ASan/UBSan/LSan ile, CMake/CTest ve E2E testlerini, ayrıca `python3 scripts/ns-style-check.py --self-test` komutunu çalıştırın.
