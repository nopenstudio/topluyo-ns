#!/usr/bin/env python3
"""End-to-end compiler + mock Topluyo REST/WebSocket test suite for topluyo-bot.nbl.

Compiles src/topluyo.ns -> build/topluyo-bot.nbl and examples/yanki-bot.ns -> .app,
then executes full E2E and security gates against both normal and ASan/UBSan/LSan
nopenruntime binaries.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
SECRET_TOKEN = "TOPLUYO_GIZLI_TOKEN_987654321"

REPO_ROOT = Path(__file__).resolve().parents[1]
NOPENOS_DIR = Path(os.environ.get("NOPENOS_DIR", "/home/antigravity/nopenstudio/nopenos")).resolve()
NOPENSCRIPT_DIR = Path(os.environ.get("NOPENSCRIPT_DIR", "/home/antigravity/nopenstudio/NopenScript")).resolve()
DOTNET = os.environ.get("DOTNET", "dotnet")
COMPILER = NOPENSCRIPT_DIR / "Compiler/bin/Release/net10.0/Nopen.Compiler.dll"
NOPENOS_BUILD = NOPENOS_DIR / "build"
SDK_DIR = NOPENOS_BUILD / "api35-sdk"
RUNTIME_NORMAL = NOPENOS_BUILD / "nopenruntime"
RUNTIME_ASAN = NOPENOS_BUILD / "asan/nopenruntime"

SDK_NATIVE_VERBS = [
    "Ağ.Aç", "Ağ.Kapat",
    "Bayt.Kapat",
    "HTTP.İstek Oluştur", "HTTP.Başlık Ekle", "HTTP.Gövde Ayarla", "HTTP.Gönder",
    "HTTP.Durum Kodu", "HTTP.Başlık Al", "HTTP.Başlıklar", "HTTP.Gövde", "HTTP.Kapat",
    "WebSocket.Bağlan", "WebSocket.Metin Gönder", "WebSocket.Ping Gönder",
    "WebSocket.Bekle", "WebSocket.Al", "WebSocket.Bayt Al", "WebSocket.Kapat",
    "JSON.Ayrıştır", "JSON.Üret", "JSON.Liste Üret", "JSON.Yazı Üret", "JSON.Değer", "JSON.Alan",
    "JSON.Anahtarlar", "JSON.Tür", "JSON.Kapat",
    "Koleksiyon.Sözlük.Oluştur", "Koleksiyon.Sözlük.Koy", "Koleksiyon.Sözlük.Koy Tam",
    "Koleksiyon.Sözlük.Al", "Koleksiyon.Sözlük.Var Mı", "Koleksiyon.Sözlük.Sil",
    "Koleksiyon.Kapat",
    "Metin.Uzunluk", "Metin.Parçala", "Metin.Böl", "Metin.Birleştir", "Metin.Kırp",
    "Metin.Değiştir", "Metin.İçerir", "Metin.Başlar Mı", "Metin.Biter Mi", "Metin.Küçük Harf",
    "Metin.Sayıya Çevir", "Metin.Yazıya Çevir", "Metin.Ondalığı Yazıya Çevir",
]


def load_catalog():
    catalog = json.loads((SDK_DIR / "api35.editor.json").read_text(encoding="utf-8"))
    return {
        entry["alias"]: (provider, entry["symbol"])
        for provider, entries in catalog["providers"].items()
        for entry in entries
    }


def run_cmd(args, expected=0, env=None, forbid_secret=True):
    proc = subprocess.run(args, capture_output=True, text=True, timeout=30, env=env)
    assert proc.returncode == expected, (
        f"Unexpected exit {proc.returncode} (expected {expected})\n"
        f"CMD: {args}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    assert "Sanitizer" not in proc.stderr and "LeakSanitizer" not in proc.stderr, proc.stderr
    if forbid_secret:
        assert SECRET_TOKEN not in proc.stdout, f"TOKEN LEAKED TO STDOUT:\n{proc.stdout}"
        assert SECRET_TOKEN not in proc.stderr, f"TOKEN LEAKED TO STDERR:\n{proc.stderr}"
    return proc.stdout, proc.stderr


def native_compile_args(aliases, verbs, extra_manifests=()):
    args = []
    seen = set()
    for prov in extra_manifests:
        if prov not in seen:
            args += ["--native-manifest", str(SDK_DIR / f"{prov}.npm2")]
            seen.add(prov)
    for alias in verbs:
        provider, symbol = aliases[alias]
        if provider not in seen:
            args += ["--native-manifest", str(SDK_DIR / f"{provider}.npm2")]
            seen.add(provider)
        args += ["--native-import", alias, provider, symbol]
    return args


def recv_exact(conn, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("premature EOF")
        buf.extend(chunk)
    return bytes(buf)


def ws_send(conn, opcode, payload: bytes, fin=True):
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    plen = len(payload)
    if plen <= 125:
        hdr = bytes([b0, plen])
    else:
        hdr = struct.pack("!BBH", b0, 126, plen)
    conn.sendall(hdr + payload)


def ws_recv_masked(conn):
    h = recv_exact(conn, 2)
    opcode = h[0] & 0x0F
    masked = (h[1] & 0x80) != 0
    assert masked, "Client WebSocket frame MUST be masked (RFC 6455)"
    plen = h[1] & 0x7F
    if plen == 126:
        plen = struct.unpack("!H", recv_exact(conn, 2))[0]
    elif plen == 127:
        plen = struct.unpack("!Q", recv_exact(conn, 8))[0]
    mask = recv_exact(conn, 4)
    data = bytearray(recv_exact(conn, plen))
    for i in range(plen):
        data[i] ^= mask[i & 3]
    return opcode, bytes(data)


class MockTopluyoServer:
    """Loopback mock Topluyo REST (/!apis) + WebSocket (/!bot) server."""

    def __init__(self, *, mode="normal", use_tls=False, certfile=None, keyfile=None):
        self.mode = mode
        self.use_tls = use_tls
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.listen(16)
        self.ssl_ctx = None
        if use_tls:
            self.ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self.ssl_ctx.load_cert_chain(certfile=certfile, keyfile=keyfile)
        self.events = []
        self.rest_requests = []
        self.stop_flag = False
        self.ws_ready_for_rest = threading.Event()
        self.rest_done = threading.Event()
        self.thread = threading.Thread(target=self._accept_loop, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_flag = True
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(timeout=3)

    def _accept_loop(self):
        while not self.stop_flag:
            try:
                raw, _ = self.sock.accept()
            except OSError:
                break
            t = threading.Thread(target=self._handle_conn, args=(raw,), daemon=True)
            t.start()

    def _handle_conn(self, raw):
        conn = raw
        try:
            conn.settimeout(10.0)
            if self.ssl_ctx:
                conn = self.ssl_ctx.wrap_socket(raw, server_side=True)
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, rest = data.split(b"\r\n\r\n", 1)
            lines = head.decode("utf-8", errors="replace").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if method == "POST" and target == "/!apis":
                self._handle_rest(conn, headers, rest)
            elif method == "GET" and target == "/!bot":
                self._handle_ws(conn, headers)
            else:
                conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
        except Exception as exc:
            self.events.append(f"err:{exc}")
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _handle_rest(self, conn, headers, rest):
        cl = int(headers.get("content-length", "0"))
        while len(rest) < cl:
            chunk = conn.recv(4096)
            if not chunk:
                break
            rest += chunk
        auth = headers.get("authorization", "")
        assert auth == f"Bearer {SECRET_TOKEN}", f"Unexpected Authorization header: {auth!r}"
        raw_json = rest[:cl].decode("utf-8")
        body = json.loads(raw_json)
        self.rest_requests.append(body)
        self.events.append("rest_apis")

        # Real Topluyo Route_Post_Add -> Int(param, "channel_id") rejects string channel_id with permission denied!
        for item in body:
            if item.get("api") == "/!api/post/add":
                ch = item.get("data", {}).get("channel_id")
                if not isinstance(ch, int) or isinstance(ch, bool) or f'"channel_id":{ch}' not in raw_json:
                    err_body = json.dumps({"data": {"0": {"error": "permission denied"}}}).encode("utf-8")
                    resp = (
                        "HTTP/1.1 403 Forbidden\r\n"
                        "Content-Type: application/json\r\n"
                        f"Content-Length: {len(err_body)}\r\n\r\n"
                    ).encode("utf-8") + err_body
                    conn.sendall(resp)
                    self.rest_done.set()
                    return

        if self.mode == "rate_limit":
            # Deliberately include the token in the error body to verify SDK redaction.
            resp_body = json.dumps({
                "error": "rate_limited",
                "debug_echo": f"leak-check:{SECRET_TOKEN}",
            }).encode("utf-8")
            resp = (
                "HTTP/1.1 429 Too Many Requests\r\n"
                "Content-Type: application/json\r\n"
                "Retry-After: 7\r\n"
                f"Content-Length: {len(resp_body)}\r\n\r\n"
            ).encode("utf-8") + resp_body
            conn.sendall(resp)
            self.rest_done.set()
            return

        resp_body = json.dumps({"data": {"0": {"ok": True, "id": 501}}}).encode("utf-8")
        resp = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(resp_body)}\r\n\r\n"
        ).encode("utf-8") + resp_body
        conn.sendall(resp)
        self.rest_done.set()

    def _handle_ws(self, conn, headers):
        ws_key = headers["sec-websocket-key"]
        accept = base64.b64encode(
            hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
        )
        self.events.append("ws_open")

        # 1. Expect raw token text frame
        op, pl = ws_recv_masked(conn)
        assert op == 0x1, f"Expected text auth frame, got opcode {op}"
        token_sent = pl.decode("utf-8")
        assert token_sent == SECRET_TOKEN, "Auth token mismatch"
        self.events.append("ws_auth_recv")

        if self.mode == "auth_problem":
            ws_send(conn, 0x1, json.dumps("AUTH_PROBLEM").encode("utf-8"))
            self.events.append("ws_auth_problem")
            op, pl = ws_recv_masked(conn)
            assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000
            self.events.append("ws_close_1000")
            ws_send(conn, 0x8, pl[:2])
            return

        ws_send(conn, 0x1, json.dumps("CONNECTED").encode("utf-8"))
        self.events.append("ws_connected")

        if self.mode == "sdk_features":
            # 1. Expect Ping -> reply ONLY Pong (wait for client's second Ping to prove Olay Al returned "pong" without waiting for text!)
            op, pl = ws_recv_masked(conn)
            assert op == 0x9 and pl == b"kalp"
            self.events.append("ws_ping")
            ws_send(conn, 0xA, pl)
            op2, pl2 = ws_recv_masked(conn)
            assert op2 == 0x9 and pl2 == b"sonra"
            self.events.append("ws_ping2")
            ws_send(conn, 0xA, pl2)
            # 2. Send post/bumote event with nested JSON object
            ws_send(conn, 0x1, json.dumps({
                "action": "post/bumote",
                "message": {"form": {"ad": "Nopen"}, "submit": "Gonder"},
                "post_id": 61406,
                "user_id": 8000,
            }).encode("utf-8"))
            self.events.append("ws_bumote_sent")
            # 3. Send real-world mixed-type post/add with int channel_id, string user_id & group_id, null post_id,
            #    and raw unescaped newline/tab inside the JSON message string (matching live Topluyo server quirks).
            raw_mixed = (
                '{"action":"post/add","channel_id":64631,"user_id":"9001",'
                '"group_id":"77","post_id":null,"message":"!durum ekstra\n\tsatir2"}'
            )
            ws_send(conn, 0x1, raw_mixed.encode("utf-8"))
            self.events.append("ws_mixed_sent")
            # 4. Send event with array message and null channel_id
            ws_send(conn, 0x1, json.dumps({
                "action": "custom/list",
                "channel_id": None,
                "message": ["a", 1],
            }).encode("utf-8"))
            self.events.append("ws_array_sent")
            # Expect clean Close 1000 after İptal Et + Kapat
            op, pl = ws_recv_masked(conn)
            assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000
            self.events.append("ws_close_1000")
            ws_send(conn, 0x8, pl[:2])
            return

        # Normal or rate_limit mode for yanki-bot.ns (send non-command message first so Komut Bekle filters it!):
        ws_send(conn, 0x1, json.dumps({
            "action": "post/add",
            "message": "selam normal sohbet",
            "channel_id": 64631,
            "user_id": 1001,
        }).encode("utf-8"))
        ws_send(conn, 0x1, json.dumps({
            "action": "post/add",
            "message": "!durum",
            "channel_id": 64631,
            "user_id": 1001,
        }).encode("utf-8"))
        self.events.append("ws_durum_sent")

        # Wait until bot finishes REST POST /!apis before sending !kapat
        assert self.rest_done.wait(timeout=8.0), "Bot did not issue REST /!apis in time"

        ws_send(conn, 0x1, json.dumps({
            "action": "post/add",
            "message": "!kapat",
            "channel_id": 64631,
            "user_id": 1001,
        }).encode("utf-8"))
        self.events.append("ws_kapat_sent")

        # Expect clean RFC 6455 Close(1000)
        op, pl = ws_recv_masked(conn)
        assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000, (op, pl)
        self.events.append("ws_close_1000")
        ws_send(conn, 0x8, pl[:2])


def generate_tls_certs(work: Path):
    ca_key, ca_crt = work / "ca.key", work / "ca.crt"
    srv_key, srv_csr, srv_crt = work / "srv.key", work / "srv.csr", work / "srv.crt"
    ext = work / "ext.cnf"
    ext.write_text("subjectAltName=IP:127.0.0.1,DNS:localhost\n", encoding="utf-8")
    run_cmd([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=TopluyoMockCA", "-keyout", str(ca_key), "-out", str(ca_crt),
    ])
    run_cmd([
        "openssl", "req", "-newkey", "rsa:2048", "-nodes",
        "-subj", "/CN=127.0.0.1", "-keyout", str(srv_key), "-out", str(srv_csr),
    ])
    run_cmd([
        "openssl", "x509", "-req", "-in", str(srv_csr), "-CA", str(ca_crt), "-CAkey", str(ca_key),
        "-CAcreateserial", "-out", str(srv_crt), "-days", "1", "-extfile", str(ext),
    ])
    return ca_crt, srv_crt, srv_key


def main():
    assert COMPILER.exists(), f"Missing compiler: {COMPILER}"
    assert SDK_DIR.exists(), f"Missing API 3.5 SDK: {SDK_DIR}"
    assert RUNTIME_NORMAL.exists(), f"Missing normal nopenruntime: {RUNTIME_NORMAL}"
    assert RUNTIME_ASAN.exists(), f"Missing ASan nopenruntime: {RUNTIME_ASAN}"

    aliases = load_catalog()
    pkg_meta = json.loads((REPO_ROOT / "nopen.package.json").read_text(encoding="utf-8"))
    export_names = [e["name"] for e in pkg_meta["exports"]]
    module_name = pkg_meta["module"]

    build_dir = REPO_ROOT / "build"
    build_dir.mkdir(exist_ok=True)
    nbl_path = build_dir / pkg_meta["artifact"]

    # 1. Compile src/topluyo.ns -> build/topluyo-bot.nbl + deterministic check
    compile_nbl_args = [
        DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "src/topluyo.ns"),
        "-o", str(nbl_path),
        "--module", module_name,
        *native_compile_args(aliases, SDK_NATIVE_VERBS),
        "--host-ref", "Ağ Yetkisi", "os", "ag", "3", "os:ag",
    ]
    for name in export_names:
        compile_nbl_args += ["--export", name]

    _, stderr = run_cmd(compile_nbl_args)
    assert stderr == "", f"Unexpected warnings compiling topluyo.ns:\n{stderr}"
    nbl_bytes = nbl_path.read_bytes()
    nbl_sha256 = hashlib.sha256(nbl_bytes).hexdigest()

    with tempfile.TemporaryDirectory(dir=build_dir, prefix="tmp-e2e-") as tmp:
        work = Path(tmp)
        twin_nbl = work / "twin.nbl"
        twin_args = list(compile_nbl_args)
        twin_args[twin_args.index("-o") + 1] = str(twin_nbl)
        run_cmd(twin_args)
        assert twin_nbl.read_bytes() == nbl_bytes, "Non-deterministic .nbl build!"

        # Verify inspect-library exports match nopen.package.json
        insp_out, _ = run_cmd([DOTNET, str(COMPILER), "inspect-library", str(nbl_path)])
        insp = json.loads(insp_out)
        assert insp["module"] == module_name
        expected_symbols = sorted(e["symbol"] for e in pkg_meta["exports"])
        actual_symbols = sorted(insp["exports"].keys())
        assert actual_symbols == expected_symbols, (actual_symbols, expected_symbols)
        print(f"PASS build/topluyo-bot.nbl deterministic size={len(nbl_bytes)} sha256={nbl_sha256} exports={len(actual_symbols)}")

        # 2. Negative syntax gate: parenthesized call forbidden
        bad_ns = work / "bad_paren.ns"
        bad_ns.write_text('Topluyo\'daki Oturum Aç("tok").\n', encoding="utf-8")
        run_cmd([
            DOTNET, str(COMPILER), "validate", str(bad_ns),
            "--reference", str(nbl_path),
            *native_compile_args(aliases, [], extra_manifests=("os.ag", "os.bayt", "os.json", "os.koleksiyon", "os.metin")),
            "--import", "Topluyo.Oturum Aç", module_name, "oturum aç",
        ], expected=1)
        print("PASS parenthesized-call syntax rejected")

        # 3. Compile examples/yanki-bot.ns -> yanki-bot.app
        yanki_app = work / "yanki-bot.app"
        ns_prefix = pkg_meta.get("namespace", "Topluyo")
        lib_imports = []
        for e in pkg_meta["exports"]:
            lib_imports += ["--import", f"{ns_prefix}.{e['name']}", module_name, e["symbol"]]

        run_cmd([
            DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "examples/yanki-bot.ns"),
            "-o", str(yanki_app),
            "--module", "yankibot",
            "--reference", str(nbl_path),
            *native_compile_args(
                aliases,
                ["Sistem.Argüman Sayısı", "Sistem.Argüman"],
                extra_manifests=("os.ag", "os.bayt", "os.json", "os.koleksiyon", "os.metin"),
            ),
            *lib_imports,
        ])
        print(f"PASS examples/yanki-bot.ns -> yanki-bot.app ({yanki_app.stat().st_size} bytes)")

        # 3b. Compile 10-line examples/hizli-bot.ns -> hizli-bot.app
        hizli_app = work / "hizli-bot.app"
        run_cmd([
            DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "examples/hizli-bot.ns"),
            "-o", str(hizli_app),
            "--module", "hizlibot",
            "--reference", str(nbl_path),
            *native_compile_args(
                aliases,
                [],
                extra_manifests=("os.ag", "os.bayt", "os.json", "os.koleksiyon", "os.metin"),
            ),
            *lib_imports,
        ])
        print(f"PASS examples/hizli-bot.ns -> hizli-bot.app ({hizli_app.stat().st_size} bytes)")

        # 4. Compile auxiliary SDK surface test (Topluyo'daki Token Adı, Topluyo'yu Temel Al, ping/pong, mixed JSON, bumote, cancel)
        features_ns = work / "sdk_features.ns"
        features_ns.write_text("""
Topluyo'yu Temel Al.

Token: 0 >> Sistem'deki Argüman.
Taban: 1 >> Sistem'deki Argüman.
Ws Adres: 2 >> Sistem'deki Argüman.

// Doğrudan nitelikli kullanım + Temel Al ile kısa kullanım
Anahtar1: Topluyo'daki Token Adı.
Anahtar2: Token Adı.
Anahtar1 tut.
Anahtar2 tut.

// Komut ayrıştırma (çok kelimeli argüman + büyük/küçük harf)
Kom: "  !YANKI merhaba dünya  ", "!" >> Komut Ayrıştır.
Kom Ad: Kom, "ad" >> Metin Al.
Kom Arg: Kom, "argüman" >> Metin Al.
Kom Ad tut.
Kom Arg tut.
Kom >> Kayıt Kapat.

// Düz metin olmayan HTTPS/WSS oturumu
Oturum: Token, Taban, Ws Adres, 0 >> Özel Oturum Aç.
Bağ: Oturum, 5000 >> Bağlan.
Bağ tut.

// 1. Tek başına Ping -> Pong (sonrasında metin gelmeden çökmeden "pong" dönmeli!)
Ping Sonuç: Oturum, "kalp" >> Ping Gönder.
Ping Sonuç tut.
Olay0: Oturum, 5000 >> Olay Al.
Tür0: Olay0, "tür" >> Metin Al.
Tür0 tut.
Olay0 >> Kayıt Kapat.

// İkinci Ping + Pong boşaltma
Ping Sonuç2: Oturum, "sonra" >> Ping Gönder.
Olay0b: Oturum, 5000 >> Olay Al.
Olay0b >> Kayıt Kapat.

// 2. post/bumote nesne ayrıştırma
Olay1: Oturum, 5000 >> Olay Al.
Tür1: Olay1, "tür" >> Metin Al.
Eylem1: Olay1, "eylem" >> Metin Al.
Gönderi Kimlik: Olay1, "gönderi" >> Sayı Al.
Tür1 tut.
Eylem1 tut.
Gönderi Kimlik tut.
Olay1 >> Kayıt Kapat.

// 3. Canlı karma tipli post/add (sayı channel_id, metin user_id/group_id, null post_id, kaçışsız newline/tab)
OlayM: Oturum, 5000 >> Olay Al.
KanalM: OlayM, "kanal" >> Metin Al.
KanalNum: OlayM, "kanal numarası" >> Sayı Al.
KulM: OlayM, "kullanıcı" >> Sayı Al.
GrupM: OlayM, "grup" >> Sayı Al.
PostM: OlayM, "gönderi" >> Sayı Al.
MesajM: OlayM, "mesaj" >> Metin Al.
KanalM tut.
KanalNum tut.
KulM tut.
GrupM tut.
PostM tut.
KomM: MesajM, "!" >> Komut Ayrıştır.
KomMAd: KomM, "ad" >> Metin Al.
KomMAd tut.
KomM >> Kayıt Kapat.
OlayM >> Kayıt Kapat.

// 4. Liste mesaj + null channel_id
OlayL: Oturum, 5000 >> Olay Al.
MesajL: OlayL, "mesaj" >> Metin Al.
MesajL tut.
OlayL >> Kayıt Kapat.

// cancel_flag / SDK iptal bayrağı ile temiz kapanış
Oturum >> İptal Et.
Olay2: Oturum, 5000 >> Olay Al.
Tür2: Olay2, "tür" >> Metin Al.
Tür2 tut.
Olay2 >> Kayıt Kapat.
Oturum >> Kapat.
""", encoding="utf-8")
        features_app = work / "sdk_features.app"
        run_cmd([
            DOTNET, str(COMPILER), "compile", str(features_ns),
            "-o", str(features_app),
            "--module", "sdkfeat",
            "--reference", str(nbl_path),
            *native_compile_args(
                aliases,
                ["Sistem.Argüman"],
                extra_manifests=("os.ag", "os.bayt", "os.json", "os.koleksiyon", "os.metin"),
            ),
            *lib_imports,
        ])

        ca_crt, srv_crt, srv_key = generate_tls_certs(work)

        runtimes = [
            ("normal", RUNTIME_NORMAL, None),
            ("asan+ubsan+lsan", RUNTIME_ASAN, {
                **os.environ,
                "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1",
                "UBSAN_OPTIONS": "halt_on_error=1",
            }),
        ]

        for label, rt_bin, env in runtimes:
            # Gate 1: os:ag default deny without --net-allow
            _, stderr = run_cmd([
                str(rt_bin), "run", "--lib", str(nbl_path), str(yanki_app), SECRET_TOKEN,
            ], expected=1, env=env)
            assert "POLICY_REQUEST denied" in stderr, stderr
            print(f"PASS [{label}] POLICY_REQUEST os:ag default deny")

            # Gate 2: Default plaintext http:// / ws:// rejected when YerelTest=0
            stdout, _ = run_cmd([
                str(rt_bin), "run",
                "--net-allow", "127.0.0.1:9",
                "--lib", str(nbl_path),
                str(yanki_app),
                SECRET_TOKEN, "http://127.0.0.1:9/", "ws://127.0.0.1:9/!bot",
            ], expected=0, env=env)
            assert "= GÜVENSİZ ADRES\n" in stdout, stdout
            print(f"PASS [{label}] plaintext http/ws rejected by default (GÜVENSİZ ADRES)")

            # Gate 3: AUTH_PROBLEM -> clean error, zero token leakage
            srv_auth = MockTopluyoServer(mode="auth_problem", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_auth.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run",
                    "--net-allow", f"127.0.0.1:{srv_auth.port}",
                    "--net-ca", str(ca_crt),
                    "--lib", str(nbl_path),
                    str(yanki_app),
                    SECRET_TOKEN,
                    f"https://127.0.0.1:{srv_auth.port}/",
                    f"wss://127.0.0.1:{srv_auth.port}/!bot",
                ], expected=0, env=env)
                assert "= YETKİ HATASI\n" in stdout, stdout
                assert srv_auth.events == ["ws_open", "ws_auth_recv", "ws_auth_problem", "ws_close_1000"], srv_auth.events
                print(f"PASS [{label}] AUTH_PROBLEM handled cleanly + zero token leakage")
            finally:
                srv_auth.stop()

            # Gate 4: 429 Retry-After handling + token redaction from server response body
            srv_429 = MockTopluyoServer(mode="rate_limit", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_429.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run",
                    "--net-allow", f"127.0.0.1:{srv_429.port}",
                    "--net-ca", str(ca_crt),
                    "--lib", str(nbl_path),
                    str(yanki_app),
                    SECRET_TOKEN,
                    f"https://127.0.0.1:{srv_429.port}/",
                    f"wss://127.0.0.1:{srv_429.port}/!bot",
                ], expected=0, env=env)
                for expected in ("= BAĞLANDI\n", "= 429\n", "= 429:7\n", "= KAPANDI\n"):
                    assert expected in stdout, (expected, stdout)
                assert srv_429.events == [
                    "ws_open", "ws_auth_recv", "ws_connected", "ws_durum_sent",
                    "rest_apis", "ws_kapat_sent", "ws_close_1000",
                ], srv_429.events
                print(f"PASS [{label}] 429 Retry-After=7 handled + response body token redacted")
            finally:
                srv_429.stop()

            # Gate 5: Full TLS HTTPS + WSS E2E (Komut Bekle -> !durum -> Yanıtla with numeric channel_id 64631 -> Durdur -> Close 1000)
            srv_tls = MockTopluyoServer(mode="normal", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_tls.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run",
                    "--net-allow", f"127.0.0.1:{srv_tls.port}",
                    "--net-ca", str(ca_crt),
                    "--lib", str(nbl_path),
                    str(yanki_app),
                    SECRET_TOKEN,
                    f"https://127.0.0.1:{srv_tls.port}/",
                    f"wss://127.0.0.1:{srv_tls.port}/!bot",
                ], expected=0, env=env)
                for expected in ("= BAĞLANDI\n", "= 200\n", "= KAPANDI\n"):
                    assert expected in stdout, (expected, stdout)
                assert len(srv_tls.rest_requests) == 1
                assert srv_tls.rest_requests[0] == [{
                    "api": "/!api/post/add",
                    "data": {
                        "channel_id": 64631,
                        "text": "Aktifim - NopenScript Topluyo Bot v0.3.0",
                    },
                }], srv_tls.rest_requests
                assert isinstance(srv_tls.rest_requests[0][0]["data"]["channel_id"], int)
                assert srv_tls.events == [
                    "ws_open", "ws_auth_recv", "ws_connected", "ws_durum_sent",
                    "rest_apis", "ws_kapat_sent", "ws_close_1000",
                ], srv_tls.events
                print(f"PASS [{label}] TLS E2E (Komut Bekle -> !durum -> Yanıtla numeric channel_id=64631 -> Durdur -> Close 1000)")
            finally:
                srv_tls.stop()

            # Gate 6: Explicit local loopback test mode (yerel)
            srv_loc = MockTopluyoServer(mode="normal", use_tls=False)
            srv_loc.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run",
                    "--net-allow", f"127.0.0.1:{srv_loc.port}",
                    "--lib", str(nbl_path),
                    str(yanki_app),
                    SECRET_TOKEN,
                    f"http://127.0.0.1:{srv_loc.port}/",
                    f"ws://127.0.0.1:{srv_loc.port}/!bot",
                    "yerel",
                ], expected=0, env=env)
                for expected in ("= BAĞLANDI\n", "= 200\n", "= KAPANDI\n"):
                    assert expected in stdout, (expected, stdout)
                assert srv_loc.events == [
                    "ws_open", "ws_auth_recv", "ws_connected", "ws_durum_sent",
                    "rest_apis", "ws_kapat_sent", "ws_close_1000",
                ], srv_loc.events
                print(f"PASS [{label}] Local loopback mode (yerel) E2E")
            finally:
                srv_loc.stop()

            # Gate 7: Token Adı, Ping, nested post/bumote JSON cleanup, command parsing, cancel flag clean close
            srv_feat = MockTopluyoServer(mode="sdk_features", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_feat.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run",
                    "--net-allow", f"127.0.0.1:{srv_feat.port}",
                    "--net-ca", str(ca_crt),
                    "--lib", str(nbl_path),
                    str(features_app),
                    SECRET_TOKEN,
                    f"https://127.0.0.1:{srv_feat.port}/",
                    f"wss://127.0.0.1:{srv_feat.port}/!bot",
                ], expected=0, env=env)
                assert stdout.count("= TOPLUYO_BOT_TOKEN\n") == 2, stdout
                for expected in (
                    "= yankı\n",
                    "= merhaba dünya\n",
                    "= 1\n",
                    "= pong\n",
                    "= olay\n",
                    "= post/bumote\n",
                    "= 61406\n",
                    "= 64631\n",
                    "= 9001\n",
                    "= 77\n",
                    "= 0\n",
                    "= durum\n",
                    '= ["a",1]\n',
                    "= iptal\n",
                ):
                    assert expected in stdout, (expected, stdout)
                assert srv_feat.events == [
                    "ws_open", "ws_auth_recv", "ws_connected",
                    "ws_ping", "ws_ping2", "ws_bumote_sent",
                    "ws_mixed_sent", "ws_array_sent", "ws_close_1000",
                ], srv_feat.events
                print(f"PASS [{label}] SDK features (standalone Pong, mixed JSON types, multiline, array, post/bumote, cancel -> Close 1000)")
            finally:
                srv_feat.stop()

    print(f"ALL_E2E_PASSED artifact={nbl_path} size={len(nbl_bytes)} sha256={nbl_sha256}")


if __name__ == "__main__":
    main()
