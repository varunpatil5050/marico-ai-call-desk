import asyncio
import base64
import json
import logging
import math
import os
import sqlite3
from collections import deque
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256
from pathlib import Path
from socket import gaierror
from struct import Struct
from time import monotonic
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from .bill import bill_markup
from .data import Dataset
from .delivery import SimulatedDistributor
from .engine import IST, RING_TIMEOUT_SECONDS, Engine
from .locales import SUPPORTED_LOCALES
from .interpret import Turn, acknowledgement, local_turn
from .providers import STT_PREFIX_PADDING_MS, ProviderError, Providers
from .store import RuleViolation, Store, identifier


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
LOGGER = logging.getLogger(__name__)
PCM_FRAME = Struct("<1600h")
PCM_FRAME_SECONDS = 0.1
MIC_LEVEL_SECONDS = 0.01
MIC_LEVEL_SAMPLES = 160
MIN_MIC_RMS = 64
MIN_BARGE_IN_RMS = 180


class SpeechStreamError(ProviderError):
    def __init__(self, message, *, retryable=True):
        super().__init__(message)
        self.retryable = retryable


def speech_stream_error(code=None, status=None):
    if code == "invalid_subscription_key" or status in (401, 403):
        return SpeechStreamError("Sarvam rejected the speech API key or account access.", retryable=False)
    if code in ("rate_limit_exceeded", "quota_exceeded") or status == 429:
        return SpeechStreamError("Sarvam's speech rate limit or quota was reached.", retryable=False)
    if code in ("invalid_request", "invalid_model") or status == 400:
        return SpeechStreamError("Sarvam rejected the speech recognition configuration.", retryable=False)
    if code == "inactivity_timeout" or status == 408:
        return SpeechStreamError("Sarvam timed out waiting for microphone audio.")
    return SpeechStreamError("The speech recognition stream closed during the call.")


async def pause_microphone(browser):
    await browser.send_json({"event": "speech_reconnecting"})
    # Drain frames already in flight before resetting the provider's audio clock.
    try:
        async with asyncio.timeout(3):
            while True:
                packet = await browser.receive()
                if packet["type"] == "websocket.disconnect":
                    return False
                if packet.get("text") == "audio_paused":
                    return True
    except TimeoutError:
        raise SpeechStreamError("The browser did not pause the microphone for reconnection. Reload the call desk and try again.",
                                retryable=False) from None


def build_revision():
    digest = sha256()
    paths = [*ROOT.joinpath("marico").glob("*.py"), *ROOT.joinpath("web").glob("*"), ROOT / "requirements.txt"]
    for path in sorted(path for path in paths if path.is_file()):
        digest.update(str(path.relative_to(ROOT)).encode() + b"\x00" + sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16]


@dataclass
class SpeakerPlayback:
    generation: str
    words: str
    start: float
    end: float | None = None

    def playing_at(self, position):
        return position >= self.start and (self.end is None or position < self.end + 0.2)

    def matches(self, text, start, end):
        # Compare only with speech that overlaps playback or its short acoustic tail.
        overlaps = end > self.start and (self.end is None or start < self.end + 0.2)
        return overlaps and f" {text} " in f" {self.words} "


class Dial(BaseModel):
    retailer_id: str = Field(pattern=r"^R\d{3}$")
    mode: Literal["text", "ai_text", "voice"] = "voice"
    simulated_time: time
    simulated_date: date | None = None
    callback_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class TypedTurn(BaseModel):
    text: str = Field(min_length=1, max_length=700)
    turn_id: str = Field(min_length=8, max_length=100)


class Marker(BaseModel):
    generation: str = Field(pattern=r"^[a-f0-9]{32}$")


async def deliver_orders(store, distributor):
    while True:
        try:
            await asyncio.to_thread(store.deliver_pending, distributor)
        except Exception:
            # Orders are durable. The simulator will retry the same records on the next tick.
            LOGGER.exception("Local distributor delivery failed")
            await asyncio.sleep(2)
        await asyncio.sleep(0.6)


async def expire_calls(engine):
    while True:
        try:
            await asyncio.to_thread(engine.expire_ringing)
        except sqlite3.Error:
            LOGGER.exception("Failed to close timed-out calls")
        await asyncio.sleep(0.5)


def create_app(db_path=None, workbook_path=None, providers=None, distributor_profile=None, *,
               ring_seconds=RING_TIMEOUT_SECONDS, allow_text_calls=False):
    @asynccontextmanager
    async def lifespan(api):
        data = Dataset(Path(workbook_path or os.getenv("MARICO_WORKBOOK", ROOT / "Marico_Synthetic_Data.xlsx")))
        store = Store(Path(db_path or os.getenv("MARICO_DB", ROOT / ".runtime" / "marico.sqlite3")), data)
        api.state.build = build_revision()
        api.state.engine = Engine(data, store, ring_seconds=ring_seconds)
        distributor = SimulatedDistributor(store, distributor_profile or os.getenv("MARICO_DISTRIBUTOR_PROFILE", "normal"))
        api.state.distributor = distributor
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=8, keepalive_expiry=30)
        async with httpx.AsyncClient(trust_env=False, limits=limits) as client:
            api.state.providers = providers if providers is not None else Providers(client)
            tasks = [asyncio.create_task(deliver_orders(store, distributor)),
                     asyncio.create_task(expire_calls(api.state.engine))]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    api = FastAPI(title="Marico Call Desk", lifespan=lifespan)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver", "[::1]"])
    api.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")

    @api.middleware("http")
    async def validate_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return JSONResponse({"detail": "Origin does not match the local simulator."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @api.exception_handler(RuleViolation)
    async def domain_error(_, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @api.exception_handler(ProviderError)
    async def provider_error(_, error):
        return JSONResponse({"detail": str(error)}, status_code=502)

    @api.get("/")
    def index():
        return FileResponse(ROOT / "web" / "index.html", headers={"Cache-Control": "no-store"})

    @api.get("/health/live")
    def live():
        return {"status": "alive"}

    @api.get("/health/ready")
    def ready():
        engine = api.state.engine
        try:
            with engine.store.connection() as db:
                db.execute("SELECT digest FROM dataset").fetchone()
        except (OSError, sqlite3.Error):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready", "workbook_revision": engine.data.digest[:12],
                "voice_configured": api.state.providers.voice_ready, "distributor_profile": api.state.distributor.profile}

    @api.get("/api/bootstrap")
    def bootstrap():
        engine = api.state.engine
        return {
            "snapshot": engine.data.as_of, "revision": engine.data.digest[:12],
            "simulated_date": datetime.now(IST).date().isoformat(),
            "distributor_profile": api.state.distributor.profile,
            "counts": engine.data.counts, "retailers": engine.retailers(),
            "providers": {
                "voice_configured": api.state.providers.voice_ready,
                "audio_streaming": hasattr(api.state.providers, "stream_speech"),
                "sarvam_configured": bool(api.state.providers.sarvam),
                "gemini_configured": bool(api.state.providers.gemini),
                "openai_configured": api.state.providers.openai_configured,
                "conversation_configured": api.state.providers.conversation_configured,
            },
        }

    @api.get("/api/activity")
    def activity():
        return api.state.engine.store.activity()

    @api.get("/api/queue")
    def queue(simulated_date: date, simulated_time: time, mode: Literal["text", "ai_text", "voice"] = "voice"):
        if mode != "voice" and not allow_text_calls:
            raise RuleViolation("The call desk uses live microphone calls.")
        if simulated_time.tzinfo is not None:
            raise RuleViolation("Enter a local calling time in IST.")
        ranked = api.state.engine.retailers(datetime.combine(simulated_date, simulated_time), mode)
        eligible = [retailer for retailer in ranked if retailer["callable"]]
        return {"retailers": ranked, "eligible_count": len(eligible), "next": eligible[0] if eligible else None}

    @api.post("/api/calls")
    def dial(body: Dial):
        engine = api.state.engine
        if body.mode != "voice" and not allow_text_calls:
            raise RuleViolation("The call desk uses live microphone calls.")
        if body.mode == "voice" and not api.state.providers.voice_ready:
            raise RuleViolation("Configure Sarvam and a conversation model to start a live voice call.")
        if body.mode == "ai_text" and not api.state.providers.conversation_configured:
            raise RuleViolation("Configure a conversation model on the backend to use AI text rehearsal.")
        if body.simulated_time.tzinfo is not None:
            raise RuleViolation("Enter a local calling time in IST.")
        call = engine.dial(body.retailer_id, body.mode, body.simulated_time.isoformat(), body.simulated_date, body.callback_id)
        return {**engine.snapshot(call), "token": call.token}

    @api.get("/api/calls/{call_id}")
    def get_call(call_id: str, x_call_token: str = Header(default="")):
        engine = api.state.engine
        return engine.snapshot(engine.get(call_id, x_call_token))

    @api.get("/api/calls/{call_id}/evidence")
    def call_evidence(call_id: str, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        with call.lock:
            evidence = engine.store.call_evidence(call.id, call.retailer["id"])
            return {**evidence, "call_id": call.id, "retailer_id": call.retailer["id"], "mode": call.mode,
                    "language": call.language, "build": api.state.build, "workbook_sha256": engine.data.digest,
                    "events": [event["code"] for event in call.trace], "reported_shelf_units": dict(call.shelf_units)}

    @api.post("/api/calls/{call_id}/answer")
    def answer(call_id: str, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        engine.answer(call)
        return engine.snapshot(call)

    @api.post("/api/calls/{call_id}/hangup")
    def hangup(call_id: str, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        engine.hangup(call)
        return engine.snapshot(call)

    async def typed_turn(call_id: str, body: TypedTurn, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        if call.mode == "voice" or not body.text.strip():
            raise RuleViolation("This input is only available in typed modes.")
        async with call.typed_turn_lock:
            with call.lock:
                if engine.replayed_turn(call, body.turn_id, body.text) or call.status != "active":
                    return engine.snapshot(call)
                completed_offer_id = call.offer["id"] if call.offer and call.offer["played"] else None
            if call.mode == "ai_text":
                decision = await api.state.providers.interpret(body.text, call, engine.data.products)
            else:
                decision = local_turn(body.text, call.phase, engine.data.products, call.focus, call.pending,
                                      retailer_name=call.retailer["name"], cart=call.cart, stock_browsing=call.stock_browsing,
                                      stock_scope=call.stock_scope)
            engine.turn(call, body.text, decision, body.turn_id, completed_offer_id)
            return engine.snapshot(call)

    def text_marker(call_id: str, body: Marker, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        if call.mode == "voice":
            raise RuleViolation("Voice read-back completion uses the active media stream.")
        return {"accepted": engine.playback(call, body.generation)}

    if allow_text_calls:
        api.post("/api/calls/{call_id}/turn")(typed_turn)
        api.post("/api/calls/{call_id}/readback-shown")(text_marker)

    @api.get("/api/calls/{call_id}/audio/{generation}")
    async def audio(call_id: str, generation: str, stream: bool = False, x_call_token: str = Header(default="")):
        engine = api.state.engine
        call = engine.get(call_id, x_call_token)
        with call.lock:
            reply = call.active_reply
            if call.mode != "voice" or not call.voice_connected or not reply or reply["id"] != generation:
                raise HTTPException(status_code=404, detail="This reply is no longer active.")
        if stream:
            return StreamingResponse(stream_reply(call, reply, api.state.providers),
                                     media_type="application/octet-stream", headers={"Cache-Control": "no-store"})
        data = await api.state.providers.synthesize(reply)
        with call.lock:
            if not call.voice_connected or call.active_reply != reply:
                raise HTTPException(status_code=409, detail="Playback was interrupted.")
            call.provided_audio.add(generation)
        return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @api.get("/api/orders")
    def order_history(retailer: str | None = Query(None, pattern=r"^R\d{3}$"),
                      before: int | None = Query(None, ge=1), limit: int = Query(20, ge=1, le=50)):
        return api.state.engine.store.order_history(retailer, before, limit)

    @api.get("/api/orders/{order_id}")
    def order(order_id: str):
        record = api.state.engine.store.order(order_id)
        if not record:
            raise HTTPException(status_code=404, detail="Order not found.")
        return record

    @api.get("/orders/{order_id}/bill", response_class=HTMLResponse)
    def order_bill(order_id: str):
        record = order(order_id)
        retailer = api.state.engine.data.retailers[record["retailer_id"]]
        return HTMLResponse(bill_markup(record, retailer["name"]), headers={"Cache-Control": "no-store"})

    @api.websocket("/api/calls/{call_id}/voice")
    async def voice(browser: WebSocket, call_id: str, token: str = ""):
        engine = api.state.engine
        providers = api.state.providers
        origin = browser.headers.get("origin")
        host = browser.headers.get("host")
        if origin and origin not in {f"http://{host}", f"https://{host}"}:
            await browser.close(code=1008)
            return
        try:
            call = engine.get(call_id, token)
        except RuleViolation:
            await browser.close(code=1008)
            return
        with call.lock:
            permitted = call.mode == "voice" and call.status == "active" and not call.voice_connected
            if permitted:
                call.voice_connected = True
        if not permitted or not providers.voice_ready:
            await browser.close(code=1008)
            return
        await browser.accept()
        connecting = True
        try:
            async with asyncio.timeout(12 * 60):
                for attempt in range(2):
                    try:
                        connecting = True
                        async with providers.connect_stt(call.language, call.retailer["name"]) as stt:
                            connecting = False
                            if attempt:
                                engine.resume_voice(call)
                            await bridge_voice(browser, stt, engine, call, providers)
                        break
                    except (SpeechStreamError, ConnectionClosed, OSError) as error:
                        if connecting or attempt or call.status != "active":
                            raise
                        if isinstance(error, SpeechStreamError) and not error.retryable:
                            raise
                        if isinstance(error, ConnectionClosed) and error.rcvd and error.rcvd.code in (1003, 4000):
                            raise
                        reason = str(error) if isinstance(error, SpeechStreamError) else type(error).__name__
                        LOGGER.warning("Voice session %s reconnecting after %s", call.id[:8], reason)
                        engine.record_voice_failure(call, reason)
                        if not await pause_microphone(browser):
                            return
                        await asyncio.sleep(0.4)
        except (ProviderError, WebSocketException, TimeoutError, OSError, ValueError) as error:
            if isinstance(error, InvalidStatus):
                status = error.response.status_code
                message = f"Speech recognition rejected the connection (HTTP {status})."
            elif isinstance(error, SpeechStreamError):
                message = str(error)
            elif isinstance(error, ConnectionClosed) and error.rcvd and error.rcvd.code in (1003, 4000):
                message = f"Sarvam rejected the speech session (close code {error.rcvd.code})."
            elif connecting and isinstance(error, gaierror):
                message = "The server cannot resolve the Sarvam speech service. Start the voice trial from Terminal on your Mac."
            elif connecting:
                message = "The server could not connect to speech recognition."
            else:
                message = "The speech recognition stream closed during the call."
            stage = f"{type(error).__name__} while {'connecting' if connecting else 'streaming'}"
            LOGGER.warning("Voice session %s ended at %s. %s", call.id[:8], stage, message)
            engine.record_voice_failure(call, message)
            try:
                await browser.send_json({"event": "voice_error", "message": message})
                await browser.close(code=1011)
            except (RuntimeError, OSError):
                pass
        finally:
            with call.lock:
                call.voice_connected = False
                engine.hangup(call, "interrupted")

    return api


async def stream_reply(call, reply, providers):
    """Send length-prefixed PCM frames and a zero-length marker only on success."""
    generation = reply["id"]
    try:
        async with aclosing(providers.stream_speech(reply)) as frames:
            async for frame in frames:
                with call.lock:
                    if not call.voice_connected or call.active_reply != reply:
                        return
                    call.started_audio.add(generation)
                yield len(frame).to_bytes(2, "little") + frame
    except ProviderError:
        LOGGER.info("Audio stream failed for call %s", call.id[:8])
        return
    with call.lock:
        if not call.voice_connected or call.active_reply != reply or generation not in call.started_audio:
            return
        call.provided_audio.add(generation)
    yield b"\x00\x00"


async def bridge_voice(browser, stt, engine, call, providers):
    pcm_seconds = 0.0
    mic_levels = deque(maxlen=3000)
    speaker_playbacks = deque(maxlen=12)
    playback_at = None
    playback_generation = None
    recognition_language = call.language
    pending_language = None
    await browser.send_json({"event": "ready", "call": engine.snapshot(call), "recognition_language": recognition_language})

    def microphone_seconds(start, end, minimum=MIN_MIC_RMS):
        return sum(
            max(0.0, min(end, frame_end) - max(start, frame_end - MIC_LEVEL_SECONDS))
            for frame_end, mean_square in mic_levels if mean_square >= minimum ** 2
        )

    def recent_speech_onset(minimum):
        onset = None
        for frame_end, mean_square in reversed(mic_levels):
            if pcm_seconds - frame_end > 0.4 or (onset is not None and mean_square < minimum ** 2):
                break
            if mean_square >= minimum ** 2:
                onset = max(0.0, frame_end - MIC_LEVEL_SECONDS)
        return onset

    def end_speaker_playback(generation, end=None):
        if (speaker_playbacks and speaker_playbacks[-1].generation == generation
                and speaker_playbacks[-1].end is None):
            speaker_playbacks[-1].end = pcm_seconds if end is None else end

    async def interrupt_reply(turn_id, onset):
        _, cancelled = engine.speech_start(call)
        if cancelled:
            end_speaker_playback(cancelled)
            await browser.send_json({"event": "interrupt", "generation": cancelled,
                                     "turn_id": turn_id, "estimated_onset_s": onset})

    async def set_recognition_language(language):
        nonlocal pending_language
        if language == (pending_language or recognition_language) or (language != "auto" and language not in SUPPORTED_LOCALES):
            return
        await stt.send(json.dumps({"event": "config.update", "language_code": language}))
        pending_language = language

    async def upload():
        nonlocal pcm_seconds, playback_at, playback_generation
        frame_count = 0
        while True:
            packet = await browser.receive()
            if packet["type"] == "websocket.disconnect":
                engine.hangup(call, "interrupted")
                return
            payload = packet.get("bytes")
            if payload is not None:
                if len(payload) != PCM_FRAME.size:
                    raise ProviderError("Unexpected PCM audio frame.")
                frame_count += 1
                pcm_seconds = frame_count / 10
                samples = PCM_FRAME.unpack(payload)
                for start in range(0, len(samples), MIC_LEVEL_SAMPLES):
                    block = samples[start:start + MIC_LEVEL_SAMPLES]
                    block_end = (frame_count - 1) / 10 + (start + len(block)) / 16000
                    mic_levels.append((block_end, sum(sample * sample for sample in block) / len(block)))
                await stt.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(payload).decode("ascii")}))
            elif packet.get("text"):
                try:
                    control = json.loads(packet["text"])
                except json.JSONDecodeError:
                    continue
                if not isinstance(control, dict):
                    continue
                if control.get("event") == "recognition_language":
                    await set_recognition_language(control.get("language"))
                elif control.get("event") == "playing" and isinstance(control.get("generation"), str):
                    generation = control["generation"]
                    with call.lock:
                        reply = call.active_reply
                        if (reply and reply["id"] == generation
                                and (generation in call.started_audio or generation in call.provided_audio)):
                            if (not speaker_playbacks or speaker_playbacks[-1].generation != generation
                                    or speaker_playbacks[-1].end is not None):
                                if speaker_playbacks and speaker_playbacks[-1].end is None:
                                    end_speaker_playback(speaker_playbacks[-1].generation)
                                speaker_playbacks.append(SpeakerPlayback(generation, acknowledgement(reply["text"]), pcm_seconds))
                elif control.get("event") == "playback_failed" and isinstance(control.get("generation"), str):
                    end_speaker_playback(control["generation"])
                elif control.get("event") == "played" and isinstance(control.get("generation"), str):
                    generation = control["generation"]
                    if (not speaker_playbacks or speaker_playbacks[-1].generation != generation
                            or speaker_playbacks[-1].end is not None):
                        continue
                    frame_offset = control.get("next_frame_offset_s")
                    if type(frame_offset) not in (int, float) or not 0 <= frame_offset <= PCM_FRAME_SECONDS:
                        frame_offset = PCM_FRAME_SECONDS
                    completed_at = pcm_seconds + frame_offset
                    end_speaker_playback(generation, completed_at)
                    if engine.playback(call, generation):
                        playback_at = completed_at
                        playback_generation = generation
                        await browser.send_json({"event": "state", "call": engine.snapshot(call)})

    async def receive():
        nonlocal recognition_language, pending_language
        speech_turn = None
        seen_offsets = set()
        async for payload in stt:
            event = json.loads(payload)
            kind = event.get("event")
            if kind == "vad.speech_start":
                speech_turn = identifier()
                playing = speaker_playbacks and speaker_playbacks[-1].end is None
                minimum = MIN_BARGE_IN_RMS if playing else MIN_MIC_RMS
                near_speech = microphone_seconds(pcm_seconds - 0.4, pcm_seconds, minimum)
                with call.lock:
                    reading_back = call.offer and not call.offer["played"]
                # The read-back itself can trigger VAD. Wait for the recognised words before cutting it off.
                if near_speech >= 0.05 and not reading_back:
                    await interrupt_reply(speech_turn, recent_speech_onset(minimum))
            elif kind == "transcript.partial" and speech_turn and event.get("text"):
                await browser.send_json({"event": "partial", "text": event["text"][:700]})
            elif kind == "transcript.final":
                text = (event.get("text") or "").strip()[:700]
                offset = event.get("start_s")
                endpoint = event.get("end_s")
                span = (offset, endpoint)
                if not text:
                    speech_turn = None
                    await browser.send_json({"event": "transcript_final", "text": ""})
                    continue
                if span in seen_offsets and offset is not None:
                    continue
                valid_span = (all(isinstance(point, (int, float)) and math.isfinite(point) for point in span)
                              and 0 <= offset < endpoint <= pcm_seconds + PCM_FRAME_SECONDS)
                words = acknowledgement(text)
                echoed = valid_span and len(words.split()) >= 4 and any(
                    playback.matches(words, offset, endpoint) for playback in speaker_playbacks
                )
                during_playback = valid_span and any(playback.playing_at(offset) for playback in speaker_playbacks)
                minimum = MIN_BARGE_IN_RMS if during_playback else MIN_MIC_RMS
                if not speech_turn or not valid_span or echoed or microphone_seconds(offset, endpoint, minimum) < 0.05:
                    speech_turn = None
                    await browser.send_json({"event": "speech_ignored"})
                    continue
                seen_offsets.add(span)
                turn_id, speech_turn = speech_turn, None
                if call.status != "active":
                    continue
                await browser.send_json({"event": "transcript_final", "text": text})
                started = monotonic()
                try:
                    decision = await providers.interpret(text, call, engine.data.products, event.get("language"))
                except ProviderError as error:
                    await browser.send_json({"event": "error", "message": str(error)})
                    decision = Turn()
                with call.lock:
                    offer = call.offer
                    playing_offer_id = completed_offer_id = None
                    if offer and not offer["played"] and speaker_playbacks and speaker_playbacks[-1].end is None:
                        if speaker_playbacks[-1].generation == offer["generation"]:
                            playing_offer_id = offer["id"]
                    if offer and offer["played"] and offer["generation"] == playback_generation:
                        # The provider can include quiet audio before the actual speech onset.
                        if offset >= playback_at or (
                                playback_at - offset <= STT_PREFIX_PADDING_MS / 1000
                                and not microphone_seconds(offset, playback_at)
                                and microphone_seconds(playback_at, endpoint) >= 0.05):
                            completed_offer_id = offer["id"]
                if playing_offer_id is not None and decision.intent != "confirm":
                    await interrupt_reply(turn_id, offset)
                engine.turn(call, text, decision, turn_id, completed_offer_id, playing_offer_id=playing_offer_id)
                processing_ms = round((monotonic() - started) * 1000)
                if decision.intent == "switch" and decision.language and recognition_language != "auto":
                    await set_recognition_language(decision.language)
                await browser.send_json({"event": "state", "call": engine.snapshot(call), "turn_timing": {
                    "turn_id": turn_id, "speech_end_s": endpoint, "processing_ms": processing_ms,
                    "intent": decision.intent, "words": len(words.split()),
                }})
            elif kind == "config.updated" and pending_language is not None:
                config = event.get("config")
                effective = config.get("language_code") if isinstance(config, dict) else None
                if effective is None or effective == pending_language:
                    recognition_language = pending_language
                    pending_language = None
                    await browser.send_json({"event": "recognition_language", "language": recognition_language})
            elif kind == "error" and event.get("is_fatal"):
                raise speech_stream_error(event.get("code"), event.get("status_code"))

    tasks = [asyncio.create_task(upload()), asyncio.create_task(receive())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in reversed(tasks):
            if task in done:
                task.result()
        if tasks[1] in done and tasks[0] not in done:
            raise speech_stream_error()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await stt.send('{"event":"end"}')
        except (WebSocketException, OSError):
            pass


app = create_app()
