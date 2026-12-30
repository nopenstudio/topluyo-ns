# topluyo-ns — Topluyo Bot SDK (`v0.3.0`)

Saf **NopenScript** ile yazılmış, **NopenOS API 1** (`JSON`, `Koleksiyon`, `Metin`) ve **API 3.5** (`os.ag`: `Ağ`, `HTTP`, `WebSocket`) üzerine kurulu resmi **Topluyo Bot SDK (`.nbl`)** kütüphanesi.

- **Modül / Ad Alanı:** `Topluyo` (`module: "topluyo"`)
- **Dışa Aktarımlar:** 22 doğal Türkçe fiil (5 yüksek seviyeli ergonomi fiili + 17 alt düzey kontrol fiili)
- **Protokol Doğrulaması:** `LIVE_VERIFIED` ([`docs/PROTOCOL.md`](docs/PROTOCOL.md)) — Topluyo sunucusunun `Route_Post_Add` uç noktası için **sayısal (tırnaksız) `channel_id`** uyumlu
- **Gerekli Politika:** `POLICY_REQUEST os:ag` (varsayılan ret; `--net-allow topluyo.com:443`)
- **Derleme Çıktısı:** `build/topluyo-bot.nbl`
- **Kodlama Anayasası:** Katkılar ve yapay zekâ ajanları için [AGENTS.md](AGENTS.md) zorunludur; CI üzerinde `scripts/ns-style-check.py` çalışır.

## 10 Satırlık Hızlı Bot (`v0.3.0`)

```nopenscript
// Topluyo Bot SDK v0.3.0 — 10 Satırlık Hızlı Bot
Topluyo'yu temel al.

"Bot başlatılıyor...\n" >> bas.
Bot: "TOPLUYO BOT TOKEN" >> Başlat.
{
    Komut: Bot >> Komut Bekle.
    Ad: Komut, "ad" >> Metin Al.
    Ad = "durum" ise { Bot, "Aktifim! NopenScript ile çalışıyorum." >> Yanıtla. }
    Ad = "kapat" ise { Bot >> Durdur. }
    (Bot >> Aktif Mi) = 1 ise tekrarla.
}
```

### Yüksek Seviyeli Ergonomi Fiilleri
- `Bot: "TOKEN" >> Başlat.` — Varsayılan güvenli Topluyo uç noktalarına (`https://topluyo.com/` + `wss://topluyo.com/!bot`) bağlanıp el sıkışmayı tamamlar.
- `Komut: Bot >> Komut Bekle.` — Zaman aşımı sayacını, periyodik Ping canlılık sinyalini (her 6 zaman aşımında / 30 sn), `PONG`/ikili çerçeve tahliyesini, `post/add` + `post/mention` filtrelemeyi, `!` komut ayrıştırmayı ve bir önceki geçici kaydın otomatik kapatılmasını kendisi yönetir.
- `Bot, "Aktifim!" >> Yanıtla.` — Son gelen mesajın kanalına doğrudan tırnaksız sayısal `channel_id` ile yanıt gönderir.
- `Bot >> Durdur.` — WebSocket bağlantısını `Close 1000` ile kapatır, geçici kayıtları ve token'ı bellekten temizler.
- `Bot >> Aktif Mi.` — Oturum bağlı ve aktifse `1`, aksi hâlde `0` döndürür.

### Alt Düzey Fiiller ve Sözlük Anahtarları
İleri düzey kullanım için 17 alt düzey fiil korunmuştur: `Token Adı`, `Oturum Aç`, `Özel Oturum Aç`, `Bağlan`, `İstek Gönder`, `Mesaj Gönder`, `Olay Bekle`, `Olay Al`, `Ping Gönder`, `Komut Ayrıştır`, `İptal Et`, `Kapat`, `Son Hata`, `Durum`, `Metin Al`, `Sayı Al`, `Kayıt Kapat`.

Tüm geliştirici sözlük anahtarları boşluklu ve eksiksiz Türkçedir: `"durum kodu"`, `"hız sınırı"`, `"tekrar dene saniye"`, `"gövde"`, `"zaman aşımı"`, `"yetki hatası"`, `"kanal"`, `"kanal numarası"`, `"kullanıcı"`, `"ad"`, `"argüman"`.

## Derleme ve Doğrulama

```bash
# Dil Anayasası CI kapısı
python3 scripts/ns-style-check.py --self-test
python3 scripts/ns-style-check.py

# Deterministik build/topluyo-bot.nbl üretimi + Normal & ASan/UBSan/LSan E2E doğrulama
python3 tests/mock_topluyo_e2e.py
```

`tests/mock_topluyo_e2e.py`, `src/topluyo.ns` → `build/topluyo-bot.nbl` ve `examples/*.ns` → `.app` derlemesini yapar; sayısal `channel_id` zorunluluğu, `POLICY_REQUEST os:ag` varsayılan ret, `429 Retry-After`, token gizliliği ve `Close 1000` kapanışını hem normal hem ASan/UBSan/LSan `nopenruntime` üzerinde doğrular.

## Lisans

Topluyo Bot SDK kaynakları, örnek bot projeleri ve bunlardan üretilen SDK paketi [MIT](LICENSE) ile lisanslanır. NopenScript derleyicisi ve NopenOS çalışma zamanı kendi depo lisansları kapsamındadır.
