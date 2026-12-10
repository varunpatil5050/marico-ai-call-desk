import { SpeechPlayback, preferredSpeechTransport, speechFrames } from "./speech.mjs?v=9";

const el = (id) => document.getElementById(id);
const launch = new URLSearchParams(location.search);
const device = { socket: null, source: null, stream: null, context: null, player: null, loading: null };
const ui = { data: null, current: null, token: "", pending: false, seenAudio: new Set(), voiceTiming: null, activity: null,
  queue: null, queueRequest: 0, ringTimer: null, historyBefore: null, historyRequest: 0 };
const fixtures = [
  ["R003", "First order"], ["R064", "Stock gaps"], ["R031", "Tamil"], ["R069", "Marathi"],
  ["R041", "Larger-pack offer"], ["R001", "Do not call"],
];
const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 0, maximumFractionDigits: 2,
});
const currency = (paise) => rupees.format(paise / 100);
const orderDate = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata",
});
const words = (value) => value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
const queueReasons = {
  callback_due: "Callback due", eligible: "In calling window", do_not_call: "Do not call",
  call_in_progress: "Call in progress", outside_window: "Outside calling window",
  unsupported_voice_language: "Language unavailable in voice mode", no_in_stock_replenishment: "No in-stock refill due",
};
const deliveryReasons = {
  ACK_PENDING: "Waiting for the distributor’s acknowledgement.",
  RESPONSE_LOST: "The acknowledgement was lost. Checking by order reference.",
  DISTRIBUTOR_UNAVAILABLE: "Distributor unavailable.",
  STOCK_REJECTED: "The distributor rejected the stock allocation.",
  SKU_REJECTED: "The distributor rejected a SKU.",
  RETRY_LIMIT: "Automatic attempts ended. A representative needs to reconcile this order.",
};

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function notice(message = "") {
  el("notice").textContent = message;
  el("notice").hidden = !message;
}

async function requestResponse(path, body, method = body === undefined ? "GET" : "POST", signal) {
  const headers = { "X-Call-Token": ui.token };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "The simulator could not complete this action.");
  }
  return response;
}

async function request(path, body, method, signal) {
  const response = await requestResponse(path, body, method, signal);
  return response.headers.get("content-type")?.includes("audio/") ? response.blob() : response.json();
}

function selectRetailer(retailerId) {
  el("retailer").value = retailerId;
  retailerChanged();
}

function retailerChanged(resetClock = true) {
  const retailer = ui.data.retailers.find((item) => item.id === el("retailer").value);
  if (!retailer) return;
  if (resetClock) el("clock").value = retailer.window.split("-")[0];
  el("retailer-details").textContent = [
    retailer.city, retailer.distributor, retailer.language, retailer.window,
  ].join(" · ");
  for (const button of el("fixtures").children) {
    const selected = button.dataset.retailer === retailer.id;
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  if (ui.activity) renderActivity(ui.activity);
  if (resetClock) void refreshQueue();
}

function simulatedClock() {
  const day = el("call-day").value;
  const time = el("clock").value;
  return day && time ? `${day}T${time.length === 5 ? `${time}:00` : time}` : "";
}

function callbackDue(item) {
  const now = simulatedClock();
  return Boolean(now && item.status === "open" && item.callback_start_ist
    && item.callback_start_ist <= now && now < item.callback_end_ist);
}

function renderQueue() {
  const next = ui.queue?.next;
  const button = el("dial-next");
  button.disabled = !next || ui.pending || ["active", "ringing"].includes(ui.current?.status);
  button.textContent = next ? `${next.callback_id ? "Call back" : "Call next"} · ${next.id}` : "Call next";
  el("queue-count").textContent = ui.queue ? `${ui.queue.eligible_count} eligible at the selected time` : "";
  const selected = ui.queue?.retailers.find((item) => item.id === el("retailer").value);
  el("queue-reason").textContent = selected ? queueReasons[selected.reason] : "";
  const points = selected?.priority_points;
  el("queue-score").textContent = points && !selected.blocked
    ? `Priority ${selected.score} · Urgency ${points.urgency.toFixed(1)}/50 · Value ${points.value.toFixed(1)}/35 · Stock ${points.coverage.toFixed(1)}/15`
    : "";
}

async function refreshQueue() {
  const sequence = ++ui.queueRequest;
  ui.queue = null;
  renderQueue();
  const simulated_date = el("call-day").value;
  const simulated_time = el("clock").value;
  if (!simulated_date || !simulated_time) return;
  const params = new URLSearchParams({ simulated_date, simulated_time, mode: el("mode").value });
  try {
    const queue = await request(`/api/queue?${params}`);
    if (sequence === ui.queueRequest) ui.queue = queue;
  } catch {
    // The manual dial remains available when the queue could not be loaded.
  }
  if (sequence === ui.queueRequest) renderQueue();
}

function renderActivity(data) {
  const root = el("activity");
  const unanswered = data.unanswered ?? [];
  if (!data.followups.length && !unanswered.length) {
    root.replaceChildren(node("p", "Follow-ups and unanswered calls will appear here.", "empty"));
    return;
  }
  const followups = [...data.followups].sort((left, right) => Number(callbackDue(right)) - Number(callbackDue(left)));
  root.replaceChildren(...followups.map((item) => {
    const row = node("div", "", "line");
    const preference = item.callback_time_ist ? ` · ${item.callback_relation} ${item.callback_time_ist} IST` : "";
    const detail = node("span", `${item.retailer} · ${words(item.type)}${preference} · ${item.details}`);
    if (item.callback_start_ist) {
      detail.append(node("small", `${item.callback_start_ist.slice(0, 10)} · ${item.callback_start_ist.slice(11, 16)}–${item.callback_end_ist.slice(11, 16)} IST`));
    } else if (item.type === "callback" && item.status === "open") {
      detail.append(node("small", "Needs scheduling"));
    }
    row.append(detail);
    if (callbackDue(item)) {
      const dial = node("button", "Simulate callback", "secondary");
      dial.type = "button";
      dial.disabled = ["active", "ringing"].includes(ui.current?.status);
      dial.addEventListener("click", () => run(() => dialCall(item.id, item.retailer)));
      row.append(dial);
    } else {
      const missed = item.status === "open" && item.callback_end_ist && simulatedClock() >= item.callback_end_ist;
      row.append(node("strong", missed ? "Missed window" : words(item.callback_call_status ?? item.status)));
    }
    return row;
  }), ...unanswered.map((call) => {
    const row = node("div", "", "line");
    row.append(node("span", call.retailer), node("strong", "No answer"));
    return row;
  }));
}

async function refreshActivity() {
  ui.activity = await request("/api/activity");
  renderActivity(ui.activity);
  await refreshQueue();
}

function billPath(orderId) {
  return `/orders/${encodeURIComponent(orderId)}/bill`;
}

function historyRow(order) {
  const row = node("tr");
  const retailer = ui.data.retailers.find((entry) => entry.id === order.retailer);
  const name = node("td", retailer?.name ?? order.retailer);
  if (retailer) name.append(node("small", order.retailer, "muted"));
  const status = node("td", words(order.status));
  const reason = deliveryReasons[order.integration_reason];
  if (reason) status.append(node("small", reason, "muted"));
  const reference = order.id.slice(0, 8).toUpperCase();
  const link = node("a", "View bill", "text-link");
  link.href = billPath(order.id);
  link.target = "_blank";
  link.rel = "noopener";
  link.setAttribute("aria-label", `View bill for order ${reference}`);
  const bill = node("td");
  bill.append(link);
  row.append(node("th", reference), name, node("td", orderDate.format(new Date(order.confirmed_at))),
    status, node("td", currency(order.total), "number"), bill);
  row.firstElementChild.scope = "row";
  return row;
}

async function refreshOrderHistory(append = false) {
  const sequence = ++ui.historyRequest;
  const params = new URLSearchParams();
  const filter = el("history-retailer").value;
  if (filter) params.set("retailer", filter);
  if (append && ui.historyBefore) params.set("before", ui.historyBefore);
  const rows = el("history-rows");
  const message = el("history-message");
  const more = el("history-more");
  if (!append) {
    rows.replaceChildren();
    el("history-table").hidden = true;
    message.hidden = false;
    message.textContent = "Loading orders.";
    more.hidden = true;
  }
  more.disabled = true;
  try {
    const page = await request(`/api/orders?${params}`);
    if (sequence !== ui.historyRequest) return;
    rows.append(...page.orders.map(historyRow));
    ui.historyBefore = page.next_before;
    el("history-table").hidden = !rows.childElementCount;
    message.hidden = Boolean(rows.childElementCount);
    message.textContent = filter ? "No confirmed orders for this retailer." : "No confirmed orders yet.";
    more.hidden = !ui.historyBefore;
  } catch (error) {
    if (sequence !== ui.historyRequest) return;
    message.hidden = false;
    message.textContent = error.message;
  } finally {
    if (sequence === ui.historyRequest) more.disabled = false;
  }
}

function currentPath() {
  return `/api/calls/${ui.current.id}`;
}

function view(call) {
  ui.current = call;
  clearTimeout(ui.ringTimer);
  if (call.status === "ringing" && call.ring_seconds_remaining != null) {
    ui.ringTimer = setTimeout(async () => {
      if (ui.current?.id !== call.id || ui.current.status !== "ringing") return;
      try {
        const updated = await request(`/api/calls/${call.id}`);
        if (ui.current?.id !== call.id || ui.current.status !== "ringing") return;
        view(updated);
        if (updated.status !== "ringing") await refreshActivity();
      } catch (error) {
        notice(error.message);
      }
    }, Math.max(500, call.ring_seconds_remaining * 1000 + 100));
  }
  renderQueue();
  const status = el("state");
  status.textContent = words(call.status);
  status.className = `pill ${["blocked", "outside_window", "interrupted", "no_answer"].includes(call.status) ? "alert" : ""}`;
  const mode = { text: "Typed simulation", ai_text: "AI text rehearsal", voice: "Live microphone" }[call.mode];
  el("call-meta").textContent = `${call.retailer.name} · ${call.language} · ${mode}`;
  el("distributor").textContent = `${call.retailer.distributor} · ${call.retailer.id}`;
  el("revision").textContent = `Cart revision ${call.revision}`;
  el("answer-actions").hidden = call.status !== "ringing";
  el("typed").hidden = call.status !== "active" || call.mode === "voice";
  el("examples").hidden = el("typed").hidden;
  el("voice-actions").hidden = call.status !== "active" || call.mode !== "voice";
  el("dial").disabled = ui.pending || ["active", "ringing"].includes(call.status);
  if (call.messages.length) {
    const transcript = el("transcript");
    transcript.replaceChildren(...call.messages.map((message) => {
      const bubble = node("div", "", `bubble ${message.role}`);
      bubble.append(node("span", message.role === "agent" ? "Marico assistant" : "Retailer", "role"),
        node("p", message.text));
      bubble.lang = message.language ?? "en-IN";
      return bubble;
    }));
    transcript.scrollTop = transcript.scrollHeight;
  } else {
    el("transcript").replaceChildren(node("p", "Call transcript will appear here.", "empty"));
  }
  el("lines").replaceChildren(...call.lines.map((line) => {
    const row = node("div", "", "line");
    const detail = node("span", line.name);
    detail.append(node("small", `${line.sku_id} · ${line.pack} · ${line.quantity} × ${currency(line.billing_price_paise)}`));
    row.append(detail, node("strong", currency(line.quantity * line.billing_price_paise)));
    return row;
  }));
  if (!call.lines.length) el("lines").append(node("p", "The cart is empty.", "empty"));
  el("total").textContent = currency(call.lines.reduce((sum, line) => sum + line.quantity * line.billing_price_paise, 0));
  el("cart-state").textContent = call.order ? words(call.order.integration_status) : call.offer
    ? (call.mode === "voice" && !call.offer.played ? "Read-back in progress" : "Ready to confirm") : "Draft";
  const receipt = call.order?.receipt;
  el("receipt").textContent = receipt ? `Simulated receipt ${receipt}` :
    deliveryReasons[call.order?.integration_reason] ?? (call.order ? "Waiting for distributor acknowledgement." : "");
  el("confirmation-hint").hidden = call.mode !== "voice" || !call.offer || Boolean(call.order);
  if (!el("confirmation-hint").hidden) {
    el("confirmation-hint").textContent = call.offer.played ? "You can confirm now." : "Wait for the full read-back before confirming.";
  }
  el("export").hidden = !call.order;
  const bill = el("current-bill");
  bill.hidden = !call.order;
  if (call.order) bill.href = billPath(call.order.external_order_ref);
  el("demand").hidden = !call.gaps.length;
  el("gaps").replaceChildren(...call.gaps.map((gap) => {
    const row = node("p");
    row.append(node("strong", gap.product ?? gap.sku));
    const counts = `${gap.requested} requested · ${gap.available} in stock when requested`;
    const original = gap.selected_original === null ? "" : ` · ${gap.selected_original} selected`;
    row.append(node("small", `${counts}${original}`));
    if (gap.substitute_product) {
      const units = gap.substitute_units === null ? "" : `${gap.substitute_units} × `;
      row.append(node("small", `Substitute · ${units}${gap.substitute_product}`));
    }
    return row;
  }));
  el("trace").replaceChildren(...call.trace.map((event) => {
    const item = node("li");
    item.append(node("code", event.code), node("span", event.detail));
    return item;
  }));
  updateExamples(call);
}

function updateExamples(call) {
  let examples = ["yes", "call me back after 5"];
  if (call.phase === "shop") {
    examples = [
      ({ R064: "15 P001", R041: "5 P002" })[call.retailer.id] ?? "15 P001 and 10 P006",
      "I have 3 Parachute 500 ml left", "10 litres Saffola Gold", "read back", "call me back after 5",
    ];
  }
  if (call.phase === "review") examples = ["yes", "make it 15", "read back"];
  el("suggestions").replaceChildren(...examples.map((example) => {
    const button = node("button", example, "secondary");
    button.type = "button";
    button.addEventListener("click", () => {
      el("message").value = example;
      el("message").focus();
    });
    return button;
  }));
}

function stopAudio(generation) {
  if (device.loading && (!generation || device.loading.id === generation)) {
    device.loading.controller.abort();
    device.loading = null;
  }
  if (device.player && (!generation || device.player.id === generation)) {
    const player = device.player;
    device.player = null;
    return player.stop();
  }
  return false;
}

function median(values) {
  values.sort((left, right) => left - right);
  const middle = Math.floor(values.length / 2);
  return Math.round((values[Math.floor((values.length - 1) / 2)] + values[middle]) / 2);
}

function updateTiming() {
  el("voice-timing").hidden = !ui.voiceTiming;
  if (!ui.voiceTiming) return;
  const turns = [...ui.voiceTiming.turns.values()];
  const replies = turns.map((turn) => turn.reply_start_ms).filter(Number.isFinite);
  const audioFetches = turns.map((turn) => turn.audio_fetch_ms).filter(Number.isFinite);
  const stops = turns.filter((turn) => turn.interruption_ms != null);
  el("reply-timing").textContent = replies.length ? `${median(replies)} ms median (${replies.length} measured)` : "Waiting for spoken reply";
  el("audio-fetch-timing").textContent = audioFetches.length ? `${median(audioFetches)} ms (${audioFetches.length} measured)` : "Waiting for audio";
  el("interrupt-timing").textContent = stops.length ? `${stops.at(-1).interruption_ms} ms (${stops.length} measured)` : "Waiting for interruption";
  el("export-timing").disabled = !turns.length;
}

function stopCapture(closeContext = true) {
  device.source?.disconnect();
  device.source = null;
  device.stream?.getTracks().forEach((track) => track.stop());
  device.stream = null;
  if (closeContext) {
    if (device.context && device.context.state !== "closed") device.context.close().catch(() => {});
    device.context = null;
  }
  el("recognition-language").disabled = true;
}

function stopVoice() {
  stopAudio();
  device.socket?.close();
  device.socket = null;
  stopCapture();
  el("retry-audio").hidden = true;
}

async function speak(reply, useWav = false) {
  if (!reply || ui.seenAudio.has(reply.id)) return;
  const generation = reply.id;
  const session = ui.current.id;
  const context = device.context;
  ui.seenAudio.add(generation);
  stopAudio();
  el("retry-audio").hidden = true;
  const controller = new AbortController();
  device.loading = { id: generation, controller };
  const timing = ui.voiceTiming?.replies.get(generation);
  const fetchStarted = performance.now();
  const path = `${currentPath()}/audio/${generation}`;
  let playStarted;

  function marker(event) {
    if (device.socket?.readyState === WebSocket.OPEN) device.socket.send(JSON.stringify({ event, generation }));
  }

  function started() {
    if (device.player?.id !== generation || playStarted !== undefined) return;
    playStarted = performance.now();
    if (timing && timing.speech_end_ms != null) timing.reply_start_ms = Math.max(0, Math.round(playStarted - timing.speech_end_ms));
    updateTiming();
    marker("playing");
    el("listening").textContent = "Assistant speaking";
  }

  function completed() {
    if (device.player?.id !== generation) return;
    if (timing && playStarted !== undefined) timing.playback_completed_ms = Math.round(performance.now() - playStarted);
    device.player = null;
    marker("played");
    el("listening").textContent = "Listening";
    if (ui.current?.status !== "active") stopVoice();
  }

  function failed(error) {
    if (controller.signal.aborted || session !== ui.current?.id) return;
    stopAudio(generation);
    marker("playback_failed");
    ui.seenAudio.delete(generation);
    notice(error.message);
    el("listening").textContent = "Listening";
    if (ui.current?.status === "active") el("retry-audio").hidden = false;
    else stopVoice();
  }

  try {
    if (!context) throw new Error("The call’s audio session is unavailable.");
    if (!useWav && preferredSpeechTransport(launch.get("tts")) === "stream" && ui.data.providers.audio_streaming) {
      const playback = new SpeechPlayback(context, started);
      try {
        const response = await requestResponse(`${path}?stream=true`, undefined, "GET", controller.signal);
        if (!response.headers.get("content-type")?.startsWith("application/octet-stream")) {
          await response.body?.cancel();
          throw new Error("The server did not return streaming audio.");
        }
        for await (const frame of speechFrames(response.body)) {
          controller.signal.throwIfAborted();
          if (playback.end === null) {
            if (timing) Object.assign(timing, {
              audio_fetch_ms: Math.round(performance.now() - fetchStarted), tts_transport: "pcm_stream",
            });
            device.player = { id: generation, stop: () => playback.stop() };
          }
          playback.queue(frame);
        }
        if (timing) timing.audio_complete_ms = Math.round(performance.now() - fetchStarted);
        playback.finish(completed);
        return;
      } catch (error) {
        // A broken read-back must be heard again in full. Automatic fallback is safe before any audio is queued.
        if (controller.signal.aborted || playback.end !== null) throw error;
      }
    }
    const blob = await request(path, undefined, "GET", controller.signal);
    if (controller.signal.aborted || session !== ui.current?.id) return;
    if (timing) timing.audio_complete_ms = Math.round(performance.now() - fetchStarted);
    const samples = await blob.arrayBuffer();
    controller.signal.throwIfAborted();
    const decoded = await context.decodeAudioData(samples);
    controller.signal.throwIfAborted();
    if (timing) Object.assign(timing, {
      audio_fetch_ms: Math.round(performance.now() - fetchStarted), tts_transport: "wav",
    });
    const playback = new SpeechPlayback(context, started);
    device.player = { id: generation, stop: () => playback.stop() };
    playback.queueBuffer(decoded);
    playback.finish(completed);
  } catch (error) {
    failed(error);
  } finally {
    if (device.loading?.id === generation) device.loading = null;
  }
}

async function connectVoice() {
  stopVoice();
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access needs localhost or a secure page.");
  device.stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, autoGainControl: true, noiseSuppression: true },
  });
  device.context = new AudioContext();
  await device.context.resume();
  const moduleUrl = new URL("./pcm.js", import.meta.url);
  moduleUrl.search = new URL(import.meta.url).search;
  await device.context.audioWorklet.addModule(moduleUrl.href);
  const url = new URL(`${currentPath()}/voice`, location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  url.searchParams.set("token", ui.token);
  const socket = new WebSocket(url);
  device.socket = socket;
  const source = device.context.createMediaStreamSource(device.stream);
  const context = device.context;
  const worklet = new AudioWorkletNode(device.context, "mono-pcm", { numberOfOutputs: 0 });
  const trace = { started_at: new Date().toISOString(), context_sample_rate_hz: context.sampleRate,
    tts_mode: preferredSpeechTransport(launch.get("tts")),
    browser: navigator.userAgent, turns: new Map(), replies: new Map() };
  ui.voiceTiming = trace;
  updateTiming();
  const captureTimes = [];
  function audioTime(offset) {
    if (!Number.isFinite(offset) || offset < 0) return null;
    const frame = Math.max(0, Math.ceil(offset * 10 - 1e-8) - 1);
    const endpoint = captureTimes[frame];
    return endpoint === undefined ? null : endpoint + (offset - (frame + 1) / 10) * 1000;
  }
  device.source = source;
  let ready = false;
  let disconnectMessage = "The microphone session disconnected. Start another call to retry.";
  worklet.port.onmessage = ({ data }) => {
    if (!ready || socket.readyState !== WebSocket.OPEN) return;
    const pcm = data instanceof ArrayBuffer ? data : data?.pcm;
    if (!(pcm instanceof ArrayBuffer) || pcm.byteLength !== 3200) return;
    if (socket.bufferedAmount > 32000) {
      disconnectMessage = "The microphone audio connection fell behind. Start another call to retry.";
      socket.close();
      return;
    }
    const sentAt = performance.now();
    captureTimes.push(Number.isFinite(data.captureEnd) ? sentAt - (context.currentTime - data.captureEnd) * 1000 : undefined);
    socket.send(pcm);
  };
  source.connect(worklet);
  socket.onmessage = ({ data }) => {
    if (device.socket !== socket) return;
    const event = JSON.parse(data);
    if (event.event === "ready" || event.event === "state") {
      ready = true;
      if (event.event === "ready") {
        el("recognition-language").value = event.recognition_language;
        el("recognition-language").disabled = false;
      }
      el("interim").textContent = "";
      el("listening").textContent = "Listening";
      view(event.call);
      if (event.turn_timing) {
        const timing = event.turn_timing;
        const turn = trace.turns.get(timing.turn_id) ?? {};
        Object.assign(turn, timing, { speech_end_ms: audioTime(timing.speech_end_s) });
        trace.turns.set(timing.turn_id, turn);
        if (event.call.reply && !ui.seenAudio.has(event.call.reply.id)) {
          turn.reply_expected = true;
          trace.replies.set(event.call.reply.id, turn);
        }
        updateTiming();
      }
      if (event.call.status !== "active") {
        stopCapture(false);
        if (!event.call.reply) stopVoice();
      }
      speak(event.call.reply);
      if (event.call.order) waitForReceipt(event.call.id).catch((error) => notice(error.message));
      else if (["callback", "complaint", "human", "insight", "opted_out"].includes(event.call.status)) {
        refreshActivity().catch((error) => notice(error.message));
      }
    } else if (event.event === "interrupt") {
      if (stopAudio(event.generation)) {
        const onset = audioTime(event.estimated_onset_s);
        if (event.turn_id && onset !== null) {
          const turn = trace.turns.get(event.turn_id) ?? { turn_id: event.turn_id };
          turn.interruption_ms = Math.max(0, Math.round(performance.now() - onset));
          trace.turns.set(event.turn_id, turn);
          updateTiming();
        }
      }
      el("listening").textContent = "Listening";
    } else if (event.event === "partial") {
      el("interim").textContent = event.text;
    } else if (event.event === "transcript_final") {
      el("interim").textContent = event.text ? `Heard: ${event.text}` : "I didn’t catch that. Try a full sentence.";
      el("listening").textContent = event.text ? "Processing speech" : "Listening";
    } else if (event.event === "speech_ignored") {
      el("interim").textContent = "";
      el("listening").textContent = device.player ? "Assistant speaking" : "Listening";
    } else if (event.event === "recognition_language") {
      el("recognition-language").value = event.language;
      el("listening").textContent = "Listening";
    } else if (event.event === "voice_error") {
      disconnectMessage = event.message;
      notice(disconnectMessage);
    } else if (event.event === "error") {
      notice(event.message);
    }
  };
  socket.onclose = async () => {
    if (device.socket !== socket) return;
    stopVoice();
    if (ui.current?.status === "active") {
      notice(disconnectMessage);
      const id = ui.current.id;
      try {
        const call = await request(`/api/calls/${id}/hangup`, {});
        if (ui.current?.id === id) view(call);
      } catch {
        if (ui.current?.id === id) view({ ...ui.current, status: "interrupted", reply: null });
      }
    }
  };
}

async function waitForReceipt(id) {
  await refreshOrderHistory();
  for (let attempt = 0; attempt < 10 && ui.current?.id === id; attempt++) {
    if (["acknowledged", "needs_review"].includes(ui.current.order?.integration_status)) break;
    await new Promise((resolve) => setTimeout(resolve, attempt < 4 ? 450 : 1200));
    if (ui.current?.id !== id) return;
    const order = await request(`/api/orders/${ui.current.order.external_order_ref}`);
    if (ui.current?.id === id) view({ ...ui.current, order });
  }
  await Promise.all([refreshActivity(), refreshOrderHistory()]);
}

async function run(action) {
  if (ui.pending) return;
  ui.pending = true;
  notice();
  try {
    await action();
  } catch (error) {
    notice(error.message);
  } finally {
    ui.pending = false;
    el("dial").disabled = !ui.data || ["active", "ringing"].includes(ui.current?.status);
    renderQueue();
  }
}

el("retailer").addEventListener("change", () => retailerChanged());
el("history-retailer").addEventListener("change", () => void refreshOrderHistory());
el("history-more").addEventListener("click", () => void refreshOrderHistory(true));
for (const control of ["clock", "call-day", "mode"]) {
  el(control).addEventListener("change", () => {
    if (ui.activity) renderActivity(ui.activity);
    void refreshQueue();
  });
}
el("recognition-language").addEventListener("change", (event) => {
  if (device.socket?.readyState === WebSocket.OPEN) {
    device.socket.send(JSON.stringify({ event: "recognition_language", language: event.target.value }));
  }
});
async function dialCall(callbackId = null, retailerId = el("retailer").value) {
  stopVoice();
  ui.seenAudio.clear();
  const call = await request("/api/calls", {
    retailer_id: retailerId, mode: el("mode").value, simulated_time: el("clock").value,
    simulated_date: el("call-day").value, callback_id: callbackId,
  });
  ui.voiceTiming = null;
  updateTiming();
  ui.token = call.token;
  view(call);
  el("retailer").value = retailerId;
  retailerChanged(false);
  await refreshActivity();
}
el("dial").addEventListener("click", () => run(() => dialCall()));
el("dial-next").addEventListener("click", () => run(async () => {
  if (ui.queue?.next) await dialCall(ui.queue.next.callback_id, ui.queue.next.id);
}));
el("answer").addEventListener("click", () => run(async () => {
  const call = await request(`${currentPath()}/answer`, {});
  view(call);
  if (call.mode === "voice" && call.status === "active") {
    try {
      await connectVoice();
    } catch (error) {
      stopVoice();
      view(await request(`${currentPath()}/hangup`, {}));
      throw error;
    }
  }
}));
for (const button of ["decline", "hangup"]) {
  el(button).addEventListener("click", () => run(async () => {
    view(await request(`${currentPath()}/hangup`, {}));
    stopVoice();
    await refreshActivity();
  }));
}
el("typed").addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    const input = el("message");
    const call = await request(`${currentPath()}/turn`, { text: input.value, turn_id: crypto.randomUUID() });
    input.value = "";
    view(call);
    if (call.offer?.generation && !call.offer.played) {
      await request(`${currentPath()}/readback-shown`, { generation: call.offer.generation });
    }
    if (call.order) await waitForReceipt(call.id);
    else {
      await refreshActivity();
      if (call.status === "active") input.focus();
    }
  });
});
el("retry-audio").addEventListener("click", () => speak(ui.current?.reply, true));
el("refresh").addEventListener("click", () => run(async () => {
  const call = ui.current;
  if (call?.order) {
    const order = await request(`/api/orders/${call.order.external_order_ref}`);
    if (ui.current?.id === call.id) view({ ...ui.current, order });
  }
  await Promise.all([refreshActivity(), refreshOrderHistory()]);
}));
function downloadJson(data, filename) {
  const file = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = node("a");
  link.href = file;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(file), 1500);
}

el("export").addEventListener("click", () => {
  const order = ui.current?.order;
  if (order) downloadJson(order, `order-${order.external_order_ref.slice(0, 8)}.json`);
});
el("export-timing").addEventListener("click", async () => {
  const trace = ui.voiceTiming;
  const call = ui.current;
  if (!trace || !call || !trace.turns.size) return;
  const turns = [...trace.turns.values()].map(({ speech_end_ms, ...turn }) => turn);
  let evidence;
  try {
    evidence = await request(`/api/calls/${call.id}/evidence`);
  } catch {
    notice("Saved outcome evidence was unavailable. The download contains timing data only.");
  }
  if (ui.current?.id !== call.id) return;
  const candidate = launch.get("case");
  const benchmarkCase = /^[AB](0[1-9]|1[0-2])$/.test(candidate) ? candidate : null;
  downloadJson({ schema_version: 2, case_id: benchmarkCase,
    tts_mode: trace.tts_mode, evidence,
    call_id: call.id, retailer_id: call.retailer.id, status: evidence?.status ?? call.status,
    started_at: trace.started_at, browser: trace.browser, context_sample_rate_hz: trace.context_sample_rate_hz,
    network: navigator.connection?.effectiveType ?? null, microphone_frame_ms: 100,
    measurement: "Browser estimates for speech end to first output and microphone onset to playback cancellation. Audio fetch is measured to the first playable PCM frame or the complete WAV.",
    turns, checkout_events: call.trace.map(({ code }) => code).filter((code) => /^(READBACK|CONFIRMATION|ORDER_CAPTURED)/.test(code)),
    order_ref: evidence ? evidence.order?.external_order_ref ?? null : call.order?.external_order_ref ?? null,
  }, `voice-timing-${benchmarkCase ? `${benchmarkCase}-` : ""}${call.id.slice(0, 8)}.json`);
});
window.addEventListener("pagehide", () => {
  if (["active", "ringing"].includes(ui.current?.status)) {
    fetch(`${currentPath()}/hangup`, {
      method: "POST", headers: { "X-Call-Token": ui.token }, keepalive: true,
    }).catch(() => {});
  }
});

run(async () => {
  ui.data = await request("/api/bootstrap");
  el("call-day").value = ui.data.simulated_date ?? new Date().toISOString().slice(0, 10);
  el("snapshot").textContent = `Stock snapshot · ${ui.data.snapshot}`;
  const voice = ui.data.providers.voice_configured;
  const profile = ui.data.distributor_profile;
  if (profile && profile !== "normal") {
    el("delivery-profile").textContent = `Distributor simulation · ${profile.replaceAll("_", " ")}`;
    el("delivery-profile").hidden = false;
  }
  el("provider").textContent = ui.data.providers.openai_configured
    ? (voice ? "OpenAI configured · Sarvam voice" : "OpenAI text configured")
    : (voice ? "Voice keys configured" : "Typed simulator available");
  el("mode").querySelector('[value="voice"]').disabled = !voice;
  el("mode").querySelector('[value="ai_text"]').disabled = !ui.data.providers.conversation_configured;
  if (voice && launch.get("mode") === "voice") {
    el("mode").value = "voice";
  }
  el("mode").disabled = false;
  el("retailer").replaceChildren(...ui.data.retailers.map((retailer) => {
    const option = node("option", `${retailer.id} · ${retailer.name}`);
    option.value = retailer.id;
    return option;
  }));
  el("fixtures").replaceChildren(...fixtures.map(([retailer, description]) => {
    const button = node("button", retailer);
    button.type = "button";
    button.dataset.retailer = retailer;
    button.title = description;
    button.addEventListener("click", () => selectRetailer(retailer));
    return button;
  }));
  const retailer = launch.get("retailer");
  selectRetailer(ui.data.retailers.some((item) => item.id === retailer) ? retailer : "R003");
  const historyRetailer = el("history-retailer");
  for (const retailer of [...ui.data.retailers].sort((left, right) => left.id.localeCompare(right.id))) {
    const option = node("option", `${retailer.id} · ${retailer.name}`);
    option.value = retailer.id;
    historyRetailer.append(option);
  }
  historyRetailer.disabled = false;
  await Promise.all([refreshActivity(), refreshOrderHistory()]);
});
