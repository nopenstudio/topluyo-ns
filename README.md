# topluyo-ns — Topluyo Bot SDK (`v2.0.0`)

Saf **NopenScript v2 (`--katı`)** ile yazılmış, **NopenOS API 1–4** (`os.ag`, `os.bayt`, `os.json`, `os.koleksiyon`, `os.metin`, `os.zaman`) üzerine kurulu deklaratif **Topluyo Bot SDK (`.nbl`)** kütüphanesi.

- **Modül:** `topluyo` (`kat "topluyo".`)
- **Şablonlar (ABI 1.2):** `Bot`, `Komut`, `Zamanlayıcı`, `Duyuru`
- **Dışa Aktarımlar:** 31 küçük harfli doğal Türkçe fiil (`oturum`, `özel oturum`, `bağlan`, `istek`, `mesaj gönder`, `bekle`, `al`, `ping`, `ayrıştır`, `iptal`, `kapat`, `durum`, `hata` + yaşam döngüsü yardımcıları)
- **Protokol Doğrulaması:** `LIVE_VERIFIED` ([`docs/PROTOCOL.md`](docs/PROTOCOL.md)) — `wss://topluyo.com/!bot` ve `POST /!apis` (`/!api/post/add`, sayısal tırnaksız `channel_id`)
- **Gerekli Politika:** `POLICY_REQUEST os:ag` (varsayılan ret; `--net-allow topluyo.com:443`)
- **Derleme Çıktısı:** `build/topluyo-bot.nbl`

## 14 Satırlık Deklaratif Bot (`examples/yanki-bot.ns`)

```nopenscript
kat "topluyo".

Bot oluştur Yankı Bot: {
    (0 >> Sistem'deki argüman) >> anahtar.
    "!" >> önek. 1 >> yeniden bağlan. 30 >> kalp atışı.
    Fiil oluştur hazır: { "BAĞLANDI" tut. }
    Fiil oluştur kopma: { "KOPMA" tut. }
    Fiil oluştur hata: { (>> bu'daki hata bilgisi) tut. }
    Komut oluştur Durum: { "Bot durumunu gösterir" >> açıklama. Fiil oluştur çalış: { "Aktifim - NopenScript Topluyo Bot v2" >> bu'daki yanıtla. } }
    Komut oluştur Yardım: { "Komutları listeler" >> açıklama. Fiil oluştur çalış: { "Komutlar: !durum, !yardım" >> bu'daki yanıtla. } }
    İzler: "". { Olay: >> adım. Olay = "hazır" ise { İzler: İzler + (>> hazır) + "|". } Olay = "kopma" ise { İzler: İzler + (>> kopma) + "|". } Olay = "hata" ise { İzler: İzler + (>> hata) + "|". } (Kutu, "durum" >> Durum'daki uygun mu) = 1 ise { >> Durum'daki çalış. } (Kutu, "yardım" >> Yardım'daki uygun mu) = 1 ise { >> Yardım'daki çalış. } Olay = "komut:kapat" ise { >> durdur. } (>> aktif mi) = 1 ise tekrarla. } İzler tut.
}
```

## Şablonlar

- **`Bot`**: `anahtar`, `önek` (`"!"`), `adres` (özel `baseUrl`/`wsUrl`), `yeniden bağlan` (kademeli bekleme / backoff ile otomatik bot diriltme), `kalp atışı` (periyodik RFC 6455 Ping), `adım`, `yanıtla`, `gönder`, `durdur`, `aktif mi`; olay kancaları: `Fiil oluştur hazır:`, `Fiil oluştur mesaj:`, `Fiil oluştur kopma:`, `Fiil oluştur hata:`.
- **`Komut`**: `açıklama`, `bekleme` (cooldown), `yetki`, `uygun mu` ve `Fiil oluştur çalış:`; blok içinden `yanıtla`, `gönder`, `yazar`, `kanal`, `içerik`, `argüman` erişimi.
- **`Zamanlayıcı`**: `süre` (saniye), `zamanı mı`, `gönder` ve `Fiil oluştur tetikle:`.
- **`Duyuru`**: `bağla`, `kanal`, `başlık`, `metin`, `gönder` ile hedef kanala tek çağrıda biçimli duyuru gönderimi.

## Güvenlik ve Doğrulama

- Varsayılan olarak yalnızca `https://` ve `wss://` kabul edilir; düz metin yalnızca açık yerel loopback testinde (`1 >> yerel.`) izin verilir.
- Bot anahtarı konsola, hata mesajlarına veya yanıt gövdesine sızmaz (`[GİZLİ]` maskesi) ve kapanışta bellekten silinir.
- `429 Retry-After` yanıtlarında bot otomatik bekleyip yeniden dener; kopmada kademeli bekleme ile yeniden bağlanır; kapanışta RFC 6455 `Close 1000` gönderir.

```bash
python3 scripts/ns-style-check.py --self-test
python3 scripts/ns-style-check.py
python3 tests/mock_topluyo_e2e.py
```

## Lisans

Topluyo Bot SDK kaynakları, örnek bot projeleri ve üretilen `.nbl` paketi [MIT](LICENSE) ile lisanslanır.
