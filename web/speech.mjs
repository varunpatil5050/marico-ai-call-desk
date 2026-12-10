const SAMPLE_RATE = 16000;
const MAX_FRAME_BYTES = 3200;
const SPEECH_GAIN = 0.63;
const INCOMPLETE = "The assistant’s audio stream ended early.";

export function preferredSpeechTransport(requested) {
  return requested === "stream" ? "stream" : "wav";
}

export function playbackFrameOffset(completedAt, captureEnd) {
  const frameSeconds = MAX_FRAME_BYTES / (2 * SAMPLE_RATE);
  if (!Number.isFinite(captureEnd)) return frameSeconds;
  if (captureEnd < completedAt) return null;
  return Math.max(0, frameSeconds - (captureEnd - completedAt));
}

export async function* speechFrames(body) {
  if (!body) throw new Error(INCOMPLETE);
  const reader = body.getReader();
  let pending = new Uint8Array(0);
  let complete = false;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (complete) throw new Error("Unexpected data after the audio end marker.");
      const bytes = new Uint8Array(pending.length + value.length);
      bytes.set(pending);
      bytes.set(value, pending.length);
      let cursor = 0;
      while (cursor + 2 <= bytes.length) {
        const length = bytes[cursor] + bytes[cursor + 1] * 256;
        if (!length) {
          if (cursor + 2 !== bytes.length) throw new Error("Unexpected data after the audio end marker.");
          complete = true;
          cursor += 2;
          break;
        }
        if (length > MAX_FRAME_BYTES || length % 2) throw new Error("Invalid audio frame.");
        const end = cursor + 2 + length;
        if (end > bytes.length) break;
        yield bytes.subarray(cursor + 2, end);
        cursor = end;
      }
      pending = bytes.slice(cursor);
    }
    if (!complete) throw new Error(INCOMPLETE);
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export class SpeechPlayback {
  constructor(context, onStart) {
    this.context = context;
    this.onStart = onStart;
    this.sources = new Set();
    this.started = false;
    this.stopped = false;
    this.end = null;
    this.output = null;
  }

  outputTime() {
    const timestamp = this.context.getOutputTimestamp?.();
    if (timestamp?.performanceTime > 0) {
      return Math.min(this.context.currentTime, timestamp.contextTime + (performance.now() - timestamp.performanceTime) / 1000);
    }
    return this.context.currentTime - (this.context.baseLatency ?? 0) - (this.context.outputLatency ?? 0);
  }

  atOutput(time, callback) {
    const check = () => {
      if (this.stopped) return;
      const remaining = (time - this.outputTime()) * 1000;
      if (remaining > 0) this.timer = setTimeout(check, Math.max(4, Math.min(remaining, 200)));
      else callback();
    };
    check();
  }

  queue(frame) {
    const input = new DataView(frame.buffer, frame.byteOffset, frame.byteLength);
    const buffer = this.context.createBuffer(1, frame.byteLength / 2, SAMPLE_RATE);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < channel.length; i++) channel[i] = input.getInt16(i * 2, true) / 32768;
    this.queueBuffer(buffer);
  }

  queueBuffer(buffer) {
    if (!this.output) {
      this.output = this.context.createGain();
      this.output.gain.value = SPEECH_GAIN;
      this.output.connect(this.context.destination);
    }
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.output);
    source.onended = () => {
      this.sources.delete(source);
      source.disconnect();
    };
    this.sources.add(source);
    const first = this.end === null;
    const now = this.context.currentTime;
    const start = this.end !== null && this.end >= now ? this.end : now + 0.045;
    this.end = start + buffer.duration;
    source.start(start);
    if (first) {
      this.start = start;
      this.atOutput(start, () => {
        this.started = true;
        this.onStart();
      });
    }
  }

  finish(onEnd) {
    if (this.end === null) throw new Error(INCOMPLETE);
    const complete = () => {
      this.output.disconnect();
      onEnd();
    };
    clearTimeout(this.timer);
    if (this.started) this.atOutput(this.end, complete);
    else this.atOutput(this.start, () => {
      this.started = true;
      this.onStart();
      this.atOutput(this.end, complete);
    });
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    for (const source of this.sources) {
      source.onended = null;
      source.stop();
      source.disconnect();
    }
    this.sources.clear();
    this.output?.disconnect();
    return this.started;
  }
}
