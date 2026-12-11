"""Compare Ollama models on the same scripted Turkish calls (real flows, demo APIs, text mode).

Each call has fixed caller lines and a check on what the flow did (booking, ticket, transfer),
so models are compared on facts, not on an LLM judge. Run it where Ollama and the API (with
DEMO_API) are reachable:

    LLM_MODEL=gemma4:e2b python scripts/model_compare.py [runs per call] [demo API base URL]

Prints one line per call, the transcripts of failed ones, and a JSON summary as the last line.
"""

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from loguru import logger  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.flows.templates import template_graph  # noqa: E402
from app.runtime.providers import AgentSettings, warm_up_llm  # noqa: E402
from app.runtime.session import CallSession  # noqa: E402
from app.trace.events import Tracer  # noqa: E402

RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
DEMO = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000/api/demo"
QUIET_SECS = 1.2  # nothing happened for this long after the agent spoke: the caller's turn
TURN_TIMEOUT_SECS = 30

# name, template, caller lines, expected outcome, text the agent must have said (all of them)
CALLS = [
    ("randevu: adım adım", "randevu",
     ["Merhaba, ismim Ekrem Yıldız.", "Cumartesi günü gelmek istiyorum.", "On bir buçuk olsun."],
     "appointment_booked", ["Cumartesi günü saat 11:30 için"]),
    ("randevu: tek cümle", "randevu",
     ["Adım Zehra Demir, perşembe günü gelmek istiyorum.", "Saat on dört uygun."],
     "appointment_booked", ["Perşembe günü saat 14:00 için"]),
    ("randevu: gün değiştirme", "randevu",
     ["Adım Ali Can, salı günü gelmek istiyorum.", "Yok, salı olmaz. Çarşamba gününe bakalım.",
      "Çarşamba günü.", "On altı otuz olsun."],
     "appointment_booked", ["Çarşamba günü saat 16:30 için"]),
    ("randevu: kapalı gün", "randevu",
     ["Ben Derya Ak, pazar günü gelebilir miyim?", "O zaman cuma olsun.", "Saat 11:00 olsun."],
     "appointment_booked", ["Cuma günü saat 11:00 için"]),
    ("kargo: soru sorma", "kargo",
     ["Takip numaram 123456.", "Hangi şubede şu an?", "Teşekkür ederim, başka sorum yok."],
     "resolved", ["Gönderiniz yolda", "Kadıköy"]),
    ("kargo: şikayet", "kargo",
     ["Takip numaram 654321.", "Ama paket bana ulaşmadı, bir yetkiliyle görüşmek istiyorum."],
     "transferred", ["şikayet birimimizdeki"]),
    ("kargo: numarayı sonra bulma", "kargo",
     ["Takip numarası nerede yazıyordu acaba?", "Tamam buldum, 111222.", "Anladım, sağ olun, iyi günler."],
     "resolved", ["Beşiktaş şubesinde bekliyor"]),
    ("arıza kaydı", "ariza_fatura",
     ["İnternetim iki gündür sürekli kopuyor.", "Müşteri numaram 552190."],
     "ticket_created", ["552190 numaralı kaydınız"]),
    ("fatura: numarasız", "ariza_fatura",
     ["Faturamda bilmediğim bir ücret var.", "Müşteri numaramı bilmiyorum, bulamam da."],
     "transferred", ["müşteri temsilcisine aktarıyorum"]),
]


async def call(template: str, lines: list[str], outcome: str, must_say: list[str]) -> dict:
    last, agent_spoke, ended = time.monotonic(), False, asyncio.Event()
    said, log, ttfb, turns, empty = [], [], [], [], 0
    asked_at, result = None, None

    async def sink(event) -> None:
        nonlocal last, agent_spoke, asked_at, result, empty
        data, last = event.data, time.monotonic()
        match event.type:
            case "llm_ttfb":
                ttfb.append(data["seconds"])
            case "empty_reply":
                empty += 1
            case "say" | "bot_message":
                if asked_at is not None:
                    turns.append(last - asked_at)
                    asked_at = None
                agent_spoke = True
                said.append(data["text"])
                log.append(f"  ajan : {data['text']}")
            case "user_message":
                log.append(f"  arayan: {data['text']}")
            case "function_call":
                log.append(f"         [{data['name']} {json.dumps(data['args'], ensure_ascii=False)}]")
            case "session_ended":
                result = data.get("outcome")
                ended.set()

    async def agents_turn() -> None:
        started = time.monotonic()
        while not ended.is_set() and time.monotonic() - started < TURN_TIMEOUT_SECS:
            if agent_spoke and time.monotonic() - last > QUIET_SECS:
                return
            await asyncio.sleep(0.05)

    session = CallSession(
        template_graph(template), AgentSettings(), Tracer([sink]), variables={"api_adresi": DEMO}
    )
    await session.start()
    await agents_turn()
    for line in lines:
        if ended.is_set():
            break
        agent_spoke, asked_at, last = False, time.monotonic(), time.monotonic()
        await session.send_user_text(line)
        await agents_turn()
    if not ended.is_set():
        # A flow that has said goodbye ends by itself a moment later.
        try:
            await asyncio.wait_for(ended.wait(), 2)
        except TimeoutError:
            await session.stop()
    text = " ".join(said)
    ok = result == outcome and all(m in text for m in must_say)
    return {"ok": ok, "outcome": result, "ttfb": ttfb, "turns": turns, "empty": empty, "log": log}


async def main() -> None:
    logger.remove()
    started = time.monotonic()
    await warm_up_llm()
    print(f"== {settings.llm_model} (ısınma {time.monotonic() - started:.0f} sn)", flush=True)
    summary = {"model": settings.llm_model, "calls": {}, "ttfb": [], "turns": [], "empty": 0}
    for name, template, lines, outcome, must_say in CALLS:
        passed = 0
        for _ in range(RUNS):
            r = await call(template, lines, outcome, must_say)
            passed += r["ok"]
            summary["ttfb"] += r["ttfb"]
            summary["turns"] += r["turns"]
            summary["empty"] += r["empty"]
            if not r["ok"]:
                print(f" -- başarısız: {name} (sonuç {r['outcome']}, beklenen {outcome})")
                print("\n".join(r["log"]), flush=True)
        summary["calls"][name] = passed
        print(f"{name:30} {passed}/{RUNS}", flush=True)
        print("  örnek:\n" + "\n".join(r["log"]), flush=True)
    turns, ttfb = sorted(summary.pop("turns")), summary.pop("ttfb")
    summary |= {
        "runs": RUNS,
        "passed": sum(summary["calls"].values()),
        "total": RUNS * len(CALLS),
        "ttfb_median": round(statistics.median(ttfb), 2),
        "turn_median": round(statistics.median(turns), 2),
        "turn_p90": round(turns[int(len(turns) * 0.9)], 2),
    }
    print(json.dumps(summary, ensure_ascii=False))


asyncio.run(main())
