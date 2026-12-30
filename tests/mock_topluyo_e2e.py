#!/usr/bin/env python3
"""End-to-end NopenScript v2 (--katı) compiler + mock Topluyo REST/WebSocket test suite.

Rebuilds and verifies build/topluyo-bot.nbl, examples/yanki-bot.ns (<15 lines),
and examples/topluluk-bot.ns (<30 lines), then proves all security, 429 Retry-After,
forced-disconnect bot resurrection (auto-reconnect), timer/announcement, and Close 1000
+ fd hygiene gates on both normal and ASan/UBSan/LSan C11 nopenruntime binaries.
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
import tempfile
import threading

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
SECRET_TOKEN = "TOPLUYO_GIZLI_TOKEN_987654321"

REPO_ROOT = Path(__file__).resolve().parents[1]
NOPENOS_DIR = Path(os.environ.get("NOPENOS_DIR", REPO_ROOT.parent / "nopenos")).resolve()
NOPENSCRIPT_DIR = Path(os.environ.get("NOPENSCRIPT_DIR", REPO_ROOT.parent / "NopenScript")).resolve()
DOTNET = os.environ.get("DOTNET", "dotnet")
COMPILER = NOPENSCRIPT_DIR / "Compiler/bin/Release/net10.0/Nopen.Compiler.dll"
NOPENOS_BUILD = NOPENOS_DIR / "build"
SDK_DIR = NOPENOS_BUILD / "api4-sdk"
RUNTIME_NORMAL = NOPENOS_BUILD / "nopenruntime"
RUNTIME_ASAN = NOPENOS_BUILD / "asan/nopenruntime"

SDK_NATIVE_VERBS = [
    "Ağ.aç", "Ağ.kapat",
    "Bayt.kapat",
    "HTTP.istek", "HTTP.başlık yaz", "HTTP.gövde yaz", "HTTP.gönder",
    "HTTP.durum", "HTTP.başlık", "HTTP.başlıklar", "HTTP.gövde", "HTTP.kapat",
    "WebSocket.bağlan", "WebSocket.gönder", "WebSocket.yokla",
    "WebSocket.bekle", "WebSocket.al", "WebSocket.bayt al", "WebSocket.kapat",
    "JSON.ayrıştır", "JSON.üret", "JSON.listele", "JSON.yazı", "JSON.değer", "JSON.alan",
    "JSON.tür", "JSON.kapat",
    "Koleksiyon.Sözlük.kur", "Koleksiyon.Sözlük.koy", "Koleksiyon.Sözlük.tam koy",
    "Koleksiyon.Sözlük.al", "Koleksiyon.Sözlük.var mı", "Koleksiyon.Sözlük.kaldır",
    "Koleksiyon.kapat",
    "Metin.uzunluk", "Metin.parçala", "Metin.böl", "Metin.kırp",
    "Metin.değiştir", "Metin.içerir", "Metin.başlar mı", "Metin.biter mi", "Metin.küçült",
    "Metin.sayıya çevir", "Metin.tamı yaz", "Metin.ondalığı yaz",
    "Saat.milisaniye", "Saat.bekle",
]


def count_open_fds():
    return len(os.listdir("/proc/self/fd"))


def load_catalog():
    catalog = json.loads((SDK_DIR / "api4.editor.json").read_text(encoding="utf-8"))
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
        self.lock = threading.Lock()
        self.events = []
        self.rest_requests = []
        self.ws_conn_count = 0
        self.rest_429_sent = False
        self.stop_flag = False
        self.rest_count_event = threading.Event()
        self.rest_target = 1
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

    def wait_rest(self, target, timeout=10.0):
        with self.lock:
            self.rest_target = target
            if len(self.rest_requests) >= target:
                return True
            self.rest_count_event.clear()
        return self.rest_count_event.wait(timeout=timeout)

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
            conn.settimeout(12.0)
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
            with self.lock:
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
                    return

        with self.lock:
            self.rest_requests.append(body)
            do_429 = (self.mode == "rate_limit_recover" and not self.rest_429_sent)
            if do_429:
                self.rest_429_sent = True
                self.events.append("rest_429")
            else:
                self.events.append("rest_200")

        if do_429:
            resp_body = json.dumps({
                "error": "rate_limited",
                "debug_echo": f"leak-check:{SECRET_TOKEN}",
            }).encode("utf-8")
            resp = (
                "HTTP/1.1 429 Too Many Requests\r\n"
                "Content-Type: application/json\r\n"
                "Retry-After: 1\r\n"
                f"Content-Length: {len(resp_body)}\r\n\r\n"
            ).encode("utf-8") + resp_body
            conn.sendall(resp)
            with self.lock:
                if len(self.rest_requests) >= self.rest_target:
                    self.rest_count_event.set()
            return

        resp_body = json.dumps({"data": {"0": {"ok": True, "id": 501}}}).encode("utf-8")
        resp = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(resp_body)}\r\n\r\n"
        ).encode("utf-8") + resp_body
        conn.sendall(resp)
        with self.lock:
            if len(self.rest_requests) >= self.rest_target:
                self.rest_count_event.set()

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
        with self.lock:
            self.ws_conn_count += 1
            conn_num = self.ws_conn_count
            self.events.append(f"ws_open_{conn_num}")

        op, pl = ws_recv_masked(conn)
        assert op == 0x1, f"Expected text auth frame, got opcode {op}"
        assert pl.decode("utf-8") == SECRET_TOKEN, "Auth token mismatch"
        with self.lock:
            self.events.append(f"ws_auth_{conn_num}")

        if self.mode == "auth_problem":
            ws_send(conn, 0x1, json.dumps("AUTH_PROBLEM").encode("utf-8"))
            with self.lock:
                self.events.append("ws_auth_problem")
            op, pl = ws_recv_masked(conn)
            assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000
            with self.lock:
                self.events.append("ws_close_1000")
            ws_send(conn, 0x8, pl[:2])
            return

        ws_send(conn, 0x1, json.dumps("CONNECTED").encode("utf-8"))
        with self.lock:
            self.events.append(f"ws_connected_{conn_num}")

        if self.mode == "resurrect" and conn_num == 1:
            # Forcefully sever WebSocket #1 (no WS Close frame; send TLS close_notify so F1 TLS truncation guard distinguishes EOF from MitM truncation)
            with self.lock:
                self.events.append("ws_forced_drop_1")
            if self.ssl_ctx:
                try:
                    raw_sock = conn.unwrap()
                    raw_sock.close()
                except OSError:
                    conn.close()
            else:
                conn.close()
            return

        if self.mode == "sdk_features":
            op, pl = ws_recv_masked(conn)
            assert op == 0x9 and pl == b"kalp"
            ws_send(conn, 0xA, pl)
            op2, pl2 = ws_recv_masked(conn)
            assert op2 == 0x9 and pl2 == b"sonra"
            ws_send(conn, 0xA, pl2)
            ws_send(conn, 0x1, json.dumps({
                "action": "post/bumote",
                "message": {"form": {"ad": "Nopen"}, "submit": "Gonder"},
                "post_id": 61406,
                "user_id": 8000,
            }).encode("utf-8"))
            raw_mixed = (
                '{"action":"post/add","channel_id":64631,"user_id":"9001",'
                '"group_id":"77","post_id":null,"message":"!durum ekstra\n\tsatir2"}'
            )
            ws_send(conn, 0x1, raw_mixed.encode("utf-8"))
            ws_send(conn, 0x1, json.dumps({
                "action": "custom/list",
                "channel_id": None,
                "message": ["a", 1],
            }).encode("utf-8"))
            op, pl = ws_recv_masked(conn)
            assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000
            with self.lock:
                self.events.append("ws_close_1000")
            ws_send(conn, 0x8, pl[:2])
            return

        if self.mode == "topluluk":
            # Wait for Timer + Duyuru announcement (REST #1), then send !ekip (REST #2) and !kurallar (REST #3)
            assert self.wait_rest(1, timeout=8.0), "Topluluk Zamanlayıcı + Duyuru did not fire in time"
            ws_send(conn, 0x1, json.dumps({
                "action": "post/add", "message": "!ekip", "channel_id": 64631, "user_id": 1002,
            }).encode("utf-8"))
            assert self.wait_rest(2, timeout=8.0), "Topluluk !ekip did not reply in time"
            ws_send(conn, 0x1, json.dumps({
                "action": "post/add", "message": "!kurallar", "channel_id": 64631, "user_id": 1002,
            }).encode("utf-8"))
            assert self.wait_rest(3, timeout=8.0), "Topluluk !kurallar did not reply in time"
            ws_send(conn, 0x1, json.dumps({
                "action": "post/add", "message": "!kapat", "channel_id": 64631, "user_id": 1002,
            }).encode("utf-8"))
            op, pl = ws_recv_masked(conn)
            assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000
            with self.lock:
                self.events.append("ws_close_1000")
            ws_send(conn, 0x8, pl[:2])
            return

        # Normal / rate_limit_recover / resurrect (conn #2) flow for yanki-bot.ns
        ws_send(conn, 0x1, json.dumps({
            "action": "post/add", "message": "selam normal sohbet", "channel_id": 64631, "user_id": 1001,
        }).encode("utf-8"))
        ws_send(conn, 0x1, json.dumps({
            "action": "post/add", "message": "!durum", "channel_id": 64631, "user_id": 1001,
        }).encode("utf-8"))
        expected_after_durum = 2 if self.mode == "rate_limit_recover" else 1
        assert self.wait_rest(expected_after_durum, timeout=10.0), "Bot did not finish !durum REST call"

        ws_send(conn, 0x1, json.dumps({
            "action": "post/add", "message": "!yardım", "channel_id": 64631, "user_id": 1001,
        }).encode("utf-8"))
        assert self.wait_rest(expected_after_durum + 1, timeout=10.0), "Bot did not finish !yardım REST call"

        ws_send(conn, 0x1, json.dumps({
            "action": "post/add", "message": "!kapat", "channel_id": 64631, "user_id": 1001,
        }).encode("utf-8"))
        op, pl = ws_recv_masked(conn)
        assert op == 0x8 and struct.unpack("!H", pl[:2])[0] == 1000, (op, pl)
        with self.lock:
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
    fds_before = count_open_fds()
    assert COMPILER.exists(), f"Missing compiler: {COMPILER}"
    assert SDK_DIR.exists(), f"Missing API 4 SDK: {SDK_DIR}"
    assert RUNTIME_NORMAL.exists(), f"Missing normal nopenruntime: {RUNTIME_NORMAL}"
    assert RUNTIME_ASAN.exists(), f"Missing ASan nopenruntime: {RUNTIME_ASAN}"

    yanki_lines = len((REPO_ROOT / "examples/yanki-bot.ns").read_text(encoding="utf-8").splitlines())
    topluluk_lines = len((REPO_ROOT / "examples/topluluk-bot.ns").read_text(encoding="utf-8").splitlines())
    assert yanki_lines < 15, f"examples/yanki-bot.ns must be <15 lines, got {yanki_lines}"
    assert topluluk_lines < 30, f"examples/topluluk-bot.ns must be <30 lines, got {topluluk_lines}"
    print(f"PASS line counts yanki-bot.ns={yanki_lines} (<15), topluluk-bot.ns={topluluk_lines} (<30)")

    aliases = load_catalog()
    pkg_meta = json.loads((REPO_ROOT / "nopen.package.json").read_text(encoding="utf-8"))
    export_names = [e["name"] for e in pkg_meta["exports"]]
    template_names = [t["name"] for t in pkg_meta["templates"]]
    module_name = pkg_meta["module"]

    build_dir = REPO_ROOT / "build"
    build_dir.mkdir(exist_ok=True)
    published_artifact = build_dir / pkg_meta["artifact"]

    with tempfile.TemporaryDirectory(dir=build_dir, prefix="tmp-e2e-") as tmp:
        work = Path(tmp)
        nbl_path = work / pkg_meta["artifact"]
        compile_nbl_args = [
            DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "src/topluyo.ns"),
            "-o", str(nbl_path),
            "--module", module_name, "--katı",
            *native_compile_args(aliases, SDK_NATIVE_VERBS),
            "--host-ref", "Ağ Yetkisi", "os", "ag", "3", "os:ag",
        ]
        for name in export_names:
            compile_nbl_args += ["--export", name]

        _, stderr = run_cmd(compile_nbl_args)
        assert stderr == "", f"Unexpected warnings compiling topluyo.ns:\n{stderr}"
        nbl_bytes = nbl_path.read_bytes()
        nbl_sha256 = hashlib.sha256(nbl_bytes).hexdigest()
        assert nbl_bytes == published_artifact.read_bytes(), (
            f"Release artifact differs from the strict rebuild: {published_artifact}, rebuilt SHA-256={nbl_sha256}"
        )

        twin_nbl = work / "twin.nbl"
        twin_args = list(compile_nbl_args)
        twin_args[twin_args.index("-o") + 1] = str(twin_nbl)
        run_cmd(twin_args)
        assert twin_nbl.read_bytes() == nbl_bytes, "Non-deterministic .nbl build!"

        insp_out, _ = run_cmd([DOTNET, str(COMPILER), "inspect-library", str(nbl_path)])
        insp = json.loads(insp_out)
        assert insp["module"] == module_name
        assert insp["templates"] == template_names, (insp["templates"], template_names)
        assert sorted(insp["exports"].keys()) == sorted(e["symbol"] for e in pkg_meta["exports"])
        print(f"PASS build/topluyo-bot.nbl deterministic size={len(nbl_bytes)} sha256={nbl_sha256} templates={insp['templates']} exports={len(insp['exports'])}")

        # 2. Negative syntax gate: parenthesized call forbidden
        nbl_manifests = ("os.ag", "os.bayt", "os.json", "os.koleksiyon", "os.metin", "os.zaman")
        bad_ns = work / "bad_paren.ns"
        bad_ns.write_text('kat "topluyo".\noturum("tok").\n', encoding="utf-8")
        run_cmd([
            DOTNET, str(COMPILER), "validate", str(bad_ns), "--katı",
            "--reference", str(nbl_path),
            *native_compile_args(aliases, [], extra_manifests=nbl_manifests),
        ], expected=1)
        print("PASS parenthesized-call syntax rejected (--katı)")

        # 3. Compile examples/yanki-bot.ns and examples/topluluk-bot.ns (--katı)
        yanki_app = work / "yanki-bot.app"
        run_cmd([
            DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "examples/yanki-bot.ns"),
            "-o", str(yanki_app), "--module", "yankibot", "--katı",
            "--reference", str(nbl_path),
            *native_compile_args(aliases, ["Sistem.argüman adedi", "Sistem.argüman"], extra_manifests=nbl_manifests),
        ])
        print(f"PASS examples/yanki-bot.ns --katı -> yanki-bot.app ({yanki_app.stat().st_size} bytes)")

        topluluk_app = work / "topluluk-bot.app"
        run_cmd([
            DOTNET, str(COMPILER), "compile", str(REPO_ROOT / "examples/topluluk-bot.ns"),
            "-o", str(topluluk_app), "--module", "toplulukbot", "--katı",
            "--reference", str(nbl_path),
            *native_compile_args(aliases, ["Sistem.argüman adedi", "Sistem.argüman"], extra_manifests=nbl_manifests),
        ])
        print(f"PASS examples/topluluk-bot.ns --katı -> topluluk-bot.app ({topluluk_app.stat().st_size} bytes)")

        # 4. Low-level Topluyo v2 verbs test
        features_ns = work / "sdk_features.ns"
        features_ns.write_text("""
kat "topluyo".

Anahtar: 0 >> Sistem'deki argüman.
Taban: 1 >> Sistem'deki argüman.
Geçit: 2 >> Sistem'deki argüman.

(>> token adı) tut.

Kom: "  !YANKI merhaba dünya  ", "!" >> ayrıştır.
(Kom, "ad" >> metin al) tut.
(Kom, "argüman" >> metin al) tut.
Kom >> kayıt kapat.

Kayıt: Anahtar, Taban, Geçit, 0 >> özel oturum.
(Kayıt, 5000 >> bağlan) tut.

(Kayıt, "kalp" >> ping) tut.
Olay0: Kayıt, 5000 >> al.
(Olay0, "tür" >> metin al) tut.
Olay0 >> kayıt kapat.

Kayıt, "sonra" >> ping.
Olay0b: Kayıt, 5000 >> al.
Olay0b >> kayıt kapat.

Olay1: Kayıt, 5000 >> al.
(Olay1, "tür" >> metin al) tut.
(Olay1, "eylem" >> metin al) tut.
(Olay1, "gönderi" >> sayı al) tut.
Olay1 >> kayıt kapat.

Karma Olay: Kayıt, 5000 >> al.
(Karma Olay, "kanal" >> metin al) tut.
(Karma Olay, "kanal numarası" >> sayı al) tut.
(Karma Olay, "kullanıcı" >> sayı al) tut.
(Karma Olay, "grup" >> sayı al) tut.
(Karma Olay, "gönderi" >> sayı al) tut.
Karma Mesaj: Karma Olay, "mesaj" >> metin al.
Karma Kom: Karma Mesaj, "!" >> ayrıştır.
(Karma Kom, "ad" >> metin al) tut.
Karma Kom >> kayıt kapat.
Karma Olay >> kayıt kapat.

Dizi Olay: Kayıt, 5000 >> al.
(Dizi Olay, "mesaj" >> metin al) tut.
Dizi Olay >> kayıt kapat.

Kayıt >> iptal.
Olay2: Kayıt, 5000 >> al.
(Olay2, "tür" >> metin al) tut.
Olay2 >> kayıt kapat.
Kayıt >> kapat.
""", encoding="utf-8")
        features_app = work / "sdk_features.app"
        run_cmd([
            DOTNET, str(COMPILER), "compile", str(features_ns),
            "-o", str(features_app), "--module", "sdkfeat", "--katı",
            "--reference", str(nbl_path),
            *native_compile_args(aliases, ["Sistem.argüman"], extra_manifests=nbl_manifests),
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

            # Gate 2: Plaintext http/ws rejected by default
            stdout, _ = run_cmd([
                str(rt_bin), "run", "--net-allow", "127.0.0.1:9",
                "--lib", str(nbl_path), str(yanki_app),
                SECRET_TOKEN, "http://127.0.0.1:9/", "ws://127.0.0.1:9/!bot",
            ], expected=0, env=env)
            assert "GÜVENSİZ ADRES" in stdout, stdout
            print(f"PASS [{label}] plaintext http/ws rejected by default (GÜVENSİZ ADRES)")

            # Gate 3: AUTH_PROBLEM -> clean error, zero token leakage
            srv_auth = MockTopluyoServer(mode="auth_problem", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_auth.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run", "--net-allow", f"127.0.0.1:{srv_auth.port}",
                    "--net-ca", str(ca_crt), "--lib", str(nbl_path), str(yanki_app),
                    SECRET_TOKEN, f"https://127.0.0.1:{srv_auth.port}/", f"wss://127.0.0.1:{srv_auth.port}/!bot",
                ], expected=0, env=env)
                assert "YETKİ HATASI" in stdout, stdout
                assert srv_auth.events == ["ws_open_1", "ws_auth_1", "ws_auth_problem", "ws_close_1000"], srv_auth.events
                print(f"PASS [{label}] AUTH_PROBLEM handled cleanly + zero token leakage")
            finally:
                srv_auth.stop()

            # Gate 4: 429 Retry-After automatic wait + retry recovery + token redaction
            srv_429 = MockTopluyoServer(mode="rate_limit_recover", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_429.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run", "--net-allow", f"127.0.0.1:{srv_429.port}",
                    "--net-ca", str(ca_crt), "--lib", str(nbl_path), str(yanki_app),
                    SECRET_TOKEN, f"https://127.0.0.1:{srv_429.port}/", f"wss://127.0.0.1:{srv_429.port}/!bot",
                ], expected=0, env=env)
                assert "BAĞLANDI" in stdout, stdout
                assert srv_429.events == [
                    "ws_open_1", "ws_auth_1", "ws_connected_1",
                    "rest_429", "rest_200", "rest_200", "ws_close_1000",
                ], srv_429.events
                assert len(srv_429.rest_requests) == 3
                assert srv_429.rest_requests[1][0]["data"]["text"] == "Aktifim - NopenScript Topluyo Bot v2"
                assert srv_429.rest_requests[2][0]["data"]["text"] == "Komutlar: !durum, !yardım"
                print(f"PASS [{label}] 429 Retry-After=1 auto-recovery + token redaction + !durum & !yardım")
            finally:
                srv_429.stop()

            # Gate 5: BOT RESURRECTION (forced WS drop -> auto-reconnect -> answers !durum & !yardım -> Close 1000)
            srv_res = MockTopluyoServer(mode="resurrect", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_res.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run", "--net-allow", f"127.0.0.1:{srv_res.port}",
                    "--net-ca", str(ca_crt), "--lib", str(nbl_path), str(yanki_app),
                    SECRET_TOKEN, f"https://127.0.0.1:{srv_res.port}/", f"wss://127.0.0.1:{srv_res.port}/!bot",
                ], expected=0, env=env)
                assert stdout.count("BAĞLANDI") == 2, stdout
                assert stdout.count("KOPMA") == 1, stdout
                assert srv_res.events == [
                    "ws_open_1", "ws_auth_1", "ws_connected_1", "ws_forced_drop_1",
                    "ws_open_2", "ws_auth_2", "ws_connected_2",
                    "rest_200", "rest_200", "ws_close_1000",
                ], srv_res.events
                assert srv_res.rest_requests[0] == [{
                    "api": "/!api/post/add",
                    "data": {"channel_id": 64631, "text": "Aktifim - NopenScript Topluyo Bot v2"},
                }]
                assert srv_res.rest_requests[1] == [{
                    "api": "/!api/post/add",
                    "data": {"channel_id": 64631, "text": "Komutlar: !durum, !yardım"},
                }]
                print(f"PASS [{label}] BOT DIRILTME (forced WS drop -> KOPMA -> auto-reconnect -> BAĞLANDI -> !durum & !yardım -> Close 1000)")
            finally:
                srv_res.stop()

            # Gate 6: examples/topluluk-bot.ns (<30 lines): Zamanlayıcı + Duyuru + !ekip + !kurallar -> Close 1000
            srv_top = MockTopluyoServer(mode="topluluk", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_top.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run", "--net-allow", f"127.0.0.1:{srv_top.port}",
                    "--net-ca", str(ca_crt), "--lib", str(nbl_path), str(topluluk_app),
                    SECRET_TOKEN, f"https://127.0.0.1:{srv_top.port}/", f"wss://127.0.0.1:{srv_top.port}/!bot",
                ], expected=0, env=env)
                assert "BAĞLANDI" in stdout and "HATIRLATMA" in stdout, stdout
                assert srv_top.events[-1] == "ws_close_1000", srv_top.events
                texts = [r[0]["data"]["text"] for r in srv_top.rest_requests]
                assert texts[0] == "[Nopen Community] Topluluğa hoş geldiniz! Komutlar için !ekip veya !kurallar yazın.", texts
                assert "Nopen Community: NopenScript, NopenEngine, NopenOS ve NopenEditor." in texts, texts
                assert "Kurallar: Saygılı iletişim, açık kaynak paylaşımı ve saf Türkçe kod." in texts, texts
                print(f"PASS [{label}] examples/topluluk-bot.ns (Zamanlayıcı + Duyuru + !ekip + !kurallar -> Close 1000)")
            finally:
                srv_top.stop()

            # Gate 7: Low-level v2 verbs + standalone Pong + mixed JSON + cancel -> Close 1000
            srv_feat = MockTopluyoServer(mode="sdk_features", use_tls=True, certfile=str(srv_crt), keyfile=str(srv_key))
            srv_feat.start()
            try:
                stdout, _ = run_cmd([
                    str(rt_bin), "run", "--net-allow", f"127.0.0.1:{srv_feat.port}",
                    "--net-ca", str(ca_crt), "--lib", str(nbl_path), str(features_app),
                    SECRET_TOKEN, f"https://127.0.0.1:{srv_feat.port}/", f"wss://127.0.0.1:{srv_feat.port}/!bot",
                ], expected=0, env=env)
                for expected in (
                    "= TOPLUYO_BOT_TOKEN\n", "= yankı\n", "= merhaba dünya\n", "= 1\n",
                    "= pong\n", "= olay\n", "= post/bumote\n", "= 61406\n", "= 64631\n",
                    "= 9001\n", "= 77\n", "= 0\n", "= durum\n", '= ["a",1]\n', "= iptal\n",
                ):
                    assert expected in stdout, (expected, stdout)
                assert srv_feat.events[-1] == "ws_close_1000", srv_feat.events
                print(f"PASS [{label}] Low-level v2 verbs (Pong, mixed JSON, multiline, array, post/bumote, cancel -> Close 1000)")
            finally:
                srv_feat.stop()

    fds_after = count_open_fds()
    assert fds_before == fds_after, f"FD leak detected: before={fds_before} after={fds_after}"
    print(f"PASS fds_before == fds_after ({fds_before} == {fds_after})")
    print(f"ALL_E2E_PASSED artifact={published_artifact} size={len(nbl_bytes)} sha256={nbl_sha256}")


if __name__ == "__main__":
    main()
