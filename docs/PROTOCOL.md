# Topluyo Bot Protokol Özeti (`LIVE_VERIFIED`)

Durum: **`LIVE_VERIFIED`**

Bu belge, Topluyo resmi bot depolarından canlı olarak doğrulanan gerçek REST ve WebSocket protokolünü özetler. Hiçbir uç nokta veya alan uydurulmamıştır.

## Doğrulama Kaynakları

1. `https://github.com/topluyo/TopluyoBOTJS` (`v1.5.3`, dal: `main`):
   - `index.js` (`RouteClass`, `TopluyoBOT`, `sync()`, `connect()`)
   - `index.d.ts` (`BotMessage` birleşimi ve olay payload arayüzleri)
   - `README.md` (olaylar, `bot.post`, `/!api/post/add` örneği)
   - `package.json`
2. `https://github.com/topluyo/TopluyoBOT` (dal: `main`):
   - `nodejs/TopluyoBOT.js` (`RouteClass`, `TopluyoBOT`)
   - `nodejs/index.js` (`/!api/post/add` kullanım örneği)
   - `nodejs/README.md` (olaylar ve hata yönetimi)

## 1. REST API (Toplu İşlem / Batch Uç Noktası)

- **Taban URL**: `https://topluyo.com/` (`topluyo/TopluyoBOTJS:index.js`, `topluyo/TopluyoBOT:nodejs/TopluyoBOT.js`)
- **Uç Nokta**: `POST {baseUrl}!apis` -> `POST https://topluyo.com/!apis`
- **Yetkilendirme ve Başlıklar**:
  - `Content-Type: application/json`
  - `Authorization: Bearer <BOT_TOKEN>`
- **İstek Gövdesi (JSON Dizi)**:
  ```json
  [
    {
      "api": "/!api/post/add",
      "data": {
        "channel_id": "kanal-kimligi",
        "text": "Mesaj içeriği"
      }
    }
  ]
  ```
- **Doğrulanan REST `api` Yolu**:
  - `/!api/post/add`: Kanala yeni gönderi/mesaj ekler (`channel_id`, `text`, isteğe bağlı `code`). (`topluyo/TopluyoBOT:nodejs/index.js`, `topluyo/TopluyoBOTJS:README.md`)
- **Yanıt Gövdesi (JSON Nesne)**:
  ```json
  {
    "data": {
      "0": { "...": "..." }
    }
  }
  ```
  Her öğe kendi içinde hata durumunda `"error"` alanı taşıyabilir (`topluyo/TopluyoBOTJS:index.js`).
- **Hız Sınırı (`429 Too Many Requests`)**:
  - Referans istemci istekleri `1000 ms` aralıkla gruplar (`rateLimitMs = 1000`).
  - `topluyo-ns` SDK'sı HTTP `429` yanıtlarında `Retry-After` başlığını okuyarak çağıran koda (`hiz_siniri = 1`, `tekrar_dene_saniye`) döndürür.

## 2. WebSocket Ağ Geçidi

- **URL**: `wss://topluyo.com/!bot` (`topluyo/TopluyoBOTJS:index.js`, `topluyo/TopluyoBOT:nodejs/TopluyoBOT.js`)
- **Kimlik Doğrulama El Sıkışması**:
  1. Bağlantı açıldığında istemci, ham bot token metnini tek bir WebSocket metin çerçevesi olarak gönderir (`ws.send(token)`).
  2. Sunucu JSON kodlu metin çerçevesi döndürür:
     - `"CONNECTED"` -> Kimlik doğrulama başarılı.
     - `"AUTH_PROBLEM"` -> Token geçersiz/süresi dolmuş (yeniden bağlanılmamalı).
- **Canlı Tutma (Keepalive)**:
  - Referans istemci her `30000 ms` aralıkla RFC 6455 `PING` çerçevesi gönderir (`ws.ping()`).
- **Kapanış**:
  - Temiz kapanış RFC 6455 `Close 1000` ile yapılır.

## 3. WebSocket Olay JSON Şemaları (`index.d.ts` & `index.js`)

Sunucudan gelen olay nesneleri `action` alanı ile ayrılır:

| `action` | Alanlar | Açıklama |
|---|---|---|
| `post/add` | `action`, `message: string`, `channel_id: string`, `user_id: number` | Kanala yeni gönderi eklendi |
| `post/mention` | `action`, `message: string`, `channel_id: string`, `user_id: number` | Bot bir gönderide etiketlendi |
| `post/bumote` | `action`, `message: { form: Record<string,string>, submit: string }`, `post_id: number`, `user_id: number` | Gönderi üzerinde bumote formu gönderildi |
| `message/send` | `action`, `message: string`, `user_id: number` | Kullanıcıdan direkt mesaj geldi |
| `group/join` | `action`, `group_id: number`, `user_id: number` | Kullanıcı gruba katıldı |
| `group/leave` | `action`, `group_id: number`, `user_id: number` | Kullanıcı gruptan ayrıldı |
| `group/kick` | `action`, `group_id: number`, `user_id: number` | Kullanıcı gruptan atıldı |
| `turbo/transfer` | `action`, `message: { message: string, quantity: number }`, `transfer_id: number`, `user_id: number` | Bota turbo transferi yapıldı |

## 4. `topluyo-ns` SDK Güvenlik Kuralları

- Varsayılan olarak yalnızca `https://` ve `wss://` kabul edilir. Düz metin (`http://`, `ws://`) yalnızca yerel test modu açıkça (`YerelTest = 1`) seçildiğinde ve yalnızca loopback (`127.0.0.1`, `localhost`, `[::1]`) adresleri için izin verilir.
- Paket `POLICY_REQUEST os:ag` gerektirir ve `nopenruntime --net-allow` izin listesiyle çalışır.
- Bot token'ı hiçbir hata mesajına, durum alanına veya konsola yazılmaz; sunucu yanıtında geçse dahi `[GIZLI]` olarak maskelenir ve kapatma sırasında oturum sözlüğünden silinir.
- `WebSocket.Bekle` / `WebSocket.Al` çağrıları hem API 3.5 `cancel_flag` hem de SDK iptal bayrağı (`TopluyoİptalEt`) ile temiz biçimde sonlanır.
