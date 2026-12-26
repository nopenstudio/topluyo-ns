# topluyo-ns (`topluyo-bot` v0.2.0)

Saf NopenScript ile yazılmış, NopenOS API 1 (`JSON`, `Koleksiyon.Sözlük`, `Metin`) ve API 3.5 (`os.ag`: `Ağ.*`, `HTTP.*`, `WebSocket.*`) kullanan **Topluyo Bot SDK (`.nbl`)**.

- Modül / Ad Alanı: **`Topluyo`** (`module: "topluyo"`)
- Kullanım biçimi: `Topluyo'daki Token Adı.`, `Token >> Topluyo'daki Oturum Aç.` veya `Topluyo'yu Temel Al.` ile doğrudan `Oturum Aç`, `Bağlan`, `Mesaj Gönder`, `Olay Al`, `Kapat`
- Protokol doğrulama durumu: **`LIVE_VERIFIED`** (bkz. `docs/PROTOCOL.md`)
- Gerekli politika: `POLICY_REQUEST os:ag` (`--net-allow` uyumlu)
- Derleme çıktısı: `build/topluyo-bot.nbl`

## Kısa Örnek

```nopen
Topluyo'yu Temel Al.

Token Anahtarı: Topluyo'daki Token Adı.
Oturum: Token >> Oturum Aç.
Bağlandı: Oturum, 5000 >> Bağlan.
Yanıt: Oturum, Kanal, "Merhaba Topluyo!" >> Mesaj Gönder.
Yanıt >> Kayıt Kapat.
Oturum >> Kapat.
```

## E2E Derleme ve Doğrulama

```bash
python3 tests/mock_topluyo_e2e.py
```

Betik `src/topluyo.ns` -> `build/topluyo-bot.nbl` ve `examples/yanki-bot.ns` -> `.app` derler, ardından hem normal hem ASan/UBSan/LSan `nopenruntime` üzerinde uçtan uca doğrular.
