# topluyo-ns (`topluyo-bot` v0.1.0)

Saf NopenScript ile yazılmış, NopenOS API 1 (`JSON`, `Koleksiyon.Sözlük`, `Metin`) ve API 3.5 (`os.ag`: `Ağ.*`, `HTTP.*`, `WebSocket.*`) kullanan Topluyo Bot SDK (`.nbl`).

- Protokol doğrulama durumu: **`LIVE_VERIFIED`** (bkz. `docs/PROTOCOL.md`)
- Gerekli politika: `POLICY_REQUEST os:ag` (`--net-allow` uyumlu)
- Derleme çıktısı: `build/topluyo-bot.nbl` (modül: `topluyobot`)

## E2E Derleme ve Doğrulama

```bash
python3 tests/mock_topluyo_e2e.py
```

Betik `src/topluyo.ns` -> `build/topluyo-bot.nbl` ve `examples/yanki-bot.ns` -> `.app` derler, ardından hem normal hem ASan/UBSan/LSan `nopenruntime` üzerinde uçtan uca doğrular.
