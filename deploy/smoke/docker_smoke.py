"""Smoke test of a running Docker deployment, through nginx like a browser.

Checks: login, a typed call (LLM via Ollama), a knowledge base upload and search (bge-m3), and
a voice call over WebRTC that has to go through the TURN relay (Whisper transcribes the
caller, Piper speaks the greeting, the call is recorded).

Runs inside the API image (aiortc, Piper and httpx are there) on a Docker network that can't
reach the API container directly, the way a browser on Docker Desktop or another machine
can't; see .github/workflows/docker.yml. Exits non-zero on the first failed check.

Environment: DIALOGAI_URL (e.g. http://host.docker.internal:8080), ADMIN_EMAIL, ADMIN_PASSWORD.
"""

import asyncio
import fractions
import json
import os
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import websockets
from aiortc import (
    MediaStreamTrack,
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
)
from av import AudioFrame

URL = os.environ.get("DIALOGAI_URL", "http://127.0.0.1:8080").rstrip("/")
WS_URL = URL.replace("http", "ws", 1) + "/api/sessions/ws"
RATE = 16000
FRAME = 320  # 20 ms
PIPER_VOICE = Path.home() / ".cache" / "pipecat" / "piper" / "tr_TR-dfki-medium.onnx"
KB_TEXT = (
    "Müşteri hizmetleri hafta içi her gün 08:00 ile 22:00 arasında hizmet verir.\n\n"
    "Fatura itirazları son ödeme tarihinden önce yapılmalıdır."
)


def check(ok: bool, message: str) -> None:
    print(("OK   " if ok else "FAIL ") + message, flush=True)
    if not ok:
        sys.exit(1)


def show(event: dict) -> None:
    print(f"     {event['ts']:6.2f}s {event['type']:<18} {event['node_id'] or '':<14} {str(event['data'])[:120]}")


async def login(http: httpx.AsyncClient) -> dict:
    r = await http.post(
        "/api/auth/login", data={"username": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]}
    )
    check(r.status_code == 200, f"giriş ({r.status_code})")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def new_agent(http, h, name: str) -> dict:
    r = await http.post("/api/agents", json={"name": name, "template": "ariza_fatura"}, headers=h)
    check(r.status_code == 201, f"şablondan ajan: {name}")
    return r.json()


async def typed_call(http, h) -> None:
    agent = await new_agent(http, h, "Docker yazılı")
    token = h["Authorization"].split()[1]
    replies = 0
    async with websockets.connect(WS_URL) as ws:
        await ws.send(json.dumps({"type": "start", "token": token, "agent_id": agent["id"]}))
        async with asyncio.timeout(240):
            async for raw in ws:
                msg = json.loads(raw)
                check(msg["type"] != "error", f"çağrı hatası yok {msg.get('message', '')}")
                if msg["type"] != "event":
                    continue
                e = msg["event"]
                show(e)
                if e["type"] in ("say", "bot_message"):
                    replies += 1
                    if replies == 1:
                        await ws.send(json.dumps({"type": "user_text", "text": "Faturamda anlamadığım bir ücret var."}))
                if e["type"] == "bot_message" or (replies > 1 and e["type"] == "function_call"):
                    break  # the LLM answered the caller
        await ws.send(json.dumps({"type": "hangup"}))
    check(replies >= 1, "yazılı çağrı: ajan karşıladı ve LLM cevap verdi")


async def knowledge_base(http, h) -> None:
    kb = (await http.post("/api/knowledge-bases", json={"name": "Docker deneme"}, headers=h)).json()
    files = {"files": ("saatler.txt", KB_TEXT.encode(), "text/plain")}
    r = await http.post(f"/api/knowledge-bases/{kb['id']}/documents", files=files, headers=h)
    check(r.status_code == 201, f"bilgi tabanına doküman yüklendi ({r.status_code})")
    doc_id = r.json()[0]["id"]
    deadline = time.monotonic() + 300
    while True:
        docs = (await http.get(f"/api/knowledge-bases/{kb['id']}", headers=h)).json()["documents"]
        doc = next(d for d in docs if d["id"] == doc_id)
        if doc["status"] in ("ready", "failed") or time.monotonic() > deadline:
            break
        await asyncio.sleep(2)
    check(doc["status"] == "ready", f"doküman indekslendi ({doc['status']} {doc['error'] or ''})")
    r = await http.post(f"/api/knowledge-bases/{kb['id']}/search", json={"query": "Çağrı merkezi kaçta açılıyor?"}, headers=h)
    hits = r.json()["hits"]
    check(bool(hits) and "08:00" in hits[0]["text"], f"bilgi tabanı araması (skor {hits[0]['score']:.2f})" if hits else "bilgi tabanı araması")


def synthesize(text: str) -> np.ndarray:
    """The caller's line in Piper's voice, which the API downloaded into the shared cache."""
    from piper import PiperVoice

    voice = PiperVoice.load(PIPER_VOICE)
    pcm = np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in voice.synthesize(text)])
    src = voice.config.sample_rate
    idx = np.linspace(0, len(pcm) - 1, int(len(pcm) * RATE / src))
    return np.interp(idx, np.arange(len(pcm)), pcm).astype(np.int16)


class ScriptedMic(MediaStreamTrack):
    """Silence, except when a line has been queued; paced in real time."""

    kind = "audio"

    def __init__(self):
        super().__init__()
        self._pending = np.zeros(0, np.int16)
        self._pts = 0
        self._start = None

    def speak(self, pcm: np.ndarray) -> None:
        self._pending = np.concatenate([self._pending, pcm, np.zeros(RATE, np.int16)])

    async def recv(self) -> AudioFrame:
        if self._start is None:
            self._start = time.time()
        wait = self._start + self._pts / RATE - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        chunk, self._pending = self._pending[:FRAME], self._pending[FRAME:]
        if len(chunk) < FRAME:
            chunk = np.concatenate([chunk, np.zeros(FRAME - len(chunk), np.int16)])
        frame = AudioFrame.from_ndarray(chunk.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = RATE
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, RATE)
        self._pts += FRAME
        return frame


def selected_candidate_type(pc: RTCPeerConnection) -> str:
    """Type of our side of the connected ICE pair: "relay" means the audio goes through TURN."""
    try:
        ice = pc.getTransceivers()[0].receiver.transport.transport._connection
        return ice._nominated[1].local_candidate.type
    except Exception as e:  # aiortc internals; report rather than crash
        return f"bilinmiyor ({e!r})"


async def voice_call(http, h) -> None:
    servers = (await http.get("/api/sessions/ice-servers", headers=h)).json()["ice_servers"]
    check(bool(servers), f"TURN sunucusu veriliyor {servers[0]['urls'] if servers else ''}")
    agent = await new_agent(http, h, "Docker sesli")
    token = h["Authorization"].split()[1]

    mic = ScriptedMic()
    config = RTCConfiguration(iceServers=[RTCIceServer(**s) for s in servers])
    pc = RTCPeerConnection(configuration=config)
    pc.addTransceiver(mic, direction="sendrecv")
    pc.createDataChannel("chat")
    audio = {"frames": 0}

    @pc.on("track")
    def on_track(track):
        async def drain():
            while True:
                try:
                    await track.recv()
                    audio["frames"] += 1
                except Exception:
                    return

        asyncio.ensure_future(drain())

    await pc.setLocalDescription(await pc.createOffer())
    candidates = [line for line in pc.localDescription.sdp.splitlines() if line.startswith("a=candidate")]
    check(any(" typ relay" in c for c in candidates), "TURN'den relay adayı alındı")

    session_id, spoke, heard, candidate = None, False, None, ""
    async with websockets.connect(WS_URL, max_size=None) as ws:
        await ws.send(json.dumps({"type": "start", "token": token, "agent_id": agent["id"], "mode": "voice"}))
        try:
            async with asyncio.timeout(420):
                async for raw in ws:
                    msg = json.loads(raw)
                    check(msg["type"] != "error", f"çağrı hatası yok {msg.get('message', '')}")
                    if msg["type"] == "session":
                        session_id = msg["session"]["id"]
                        await ws.send(json.dumps({"type": "webrtc_offer", "sdp": pc.localDescription.sdp, "sdp_type": "offer"}))
                    elif msg["type"] == "webrtc_answer":
                        await pc.setRemoteDescription(RTCSessionDescription(sdp=msg["sdp"], type=msg["sdp_type"]))
                    elif msg["type"] == "event":
                        e = msg["event"]
                        show(e)
                        if e["type"] in ("say", "bot_message") and not spoke:
                            spoke = True
                            candidate = selected_candidate_type(pc)
                            # Let the greeting play out, then answer it.
                            await asyncio.sleep(2 + len(e["data"].get("text", "").split()) * 0.45)
                            mic.speak(await asyncio.to_thread(synthesize, "Merhaba, modemim sürekli kopuyor."))
                        if e["type"] == "user_message" and e["data"].get("source") == "voice":
                            heard = e["data"].get("text", "")
                            break
        except TimeoutError:
            pass
        await ws.send(json.dumps({"type": "hangup"}))
        await asyncio.sleep(2)
    await pc.close()

    print(f"     seçilen ICE adayı: {candidate}, ajandan gelen ses çerçevesi: {audio['frames']}")
    check(candidate == "relay", "ses TURN üzerinden aktı")
    check(audio["frames"] > 50, "ajanın sesi (Piper) tarayıcıya ulaştı")
    check(bool(heard), f"arayanın sesi yazıya döküldü (Whisper): {heard!r}")
    detail = (await http.get(f"/api/sessions/{session_id}", headers=h)).json()
    check(detail["has_recording"], "çağrı kaydı yazıldı")


async def main() -> None:
    async with httpx.AsyncClient(base_url=URL, timeout=60) as http:
        r = await http.get("/")
        check(r.status_code == 200 and "<div id=\"root\">" in r.text, "arayüz nginx'ten geliyor")
        check(r.headers.get("content-security-policy", "") != "", "güvenlik başlıkları")
        h = await login(http)
        print("-- yazılı çağrı")
        await typed_call(http, h)
        print("-- bilgi tabanı")
        await knowledge_base(http, h)
        print("-- sesli çağrı (TURN)")
        await voice_call(http, h)
    print("Tüm kontroller geçti.")


asyncio.run(main())
