import assert from "node:assert/strict";
import test from "node:test";
import { SpeechPlayback, playbackFrameOffset, preferredSpeechTransport, speechFrames } from "../web/speech.mjs";

function bytes(...values) {
  return new Uint8Array(values);
}

function response(...pieces) {
  return new ReadableStream({ start(controller) {
    for (const piece of pieces) controller.enqueue(piece);
    controller.close();
  } });
}

test("PCM frames can span read boundaries and require the completion marker", async () => {
  const parts = response(bytes(2), bytes(0, 5), bytes(7, 4, 0, 2), bytes(9, 3, 1, 0), bytes(0));
  assert.deepEqual(await Array.fromAsync(speechFrames(parts)), [bytes(5, 7), bytes(2, 9, 3, 1)]);
});

test("Voice replies default to a complete WAV and the benchmark can select streaming explicitly", () => {
  assert.equal(preferredSpeechTransport(null), "wav");
  assert.equal(preferredSpeechTransport("stream"), "stream");
  assert.equal(preferredSpeechTransport("wav"), "wav");
});

test("read-back completion is aligned to the microphone frame that contains it", () => {
  assert.equal(playbackFrameOffset(5.24, 5.2), null);
  assert.ok(Math.abs(playbackFrameOffset(5.24, 5.3) - 0.04) < 1e-8);
  assert.equal(playbackFrameOffset(5.24, 5.4), 0);
  assert.equal(playbackFrameOffset(5.24, undefined), 0.1);
});

test("an interrupted or malformed stream never reports successful EOF", async () => {
  const early = speechFrames(response(bytes(2, 0, 5, 7)));
  assert.deepEqual(await early.next(), { value: bytes(5, 7), done: false });
  await assert.rejects(early.next(), /ended early/);
  await assert.rejects(Array.fromAsync(speechFrames(response(bytes(3, 0)))), /Invalid audio frame/);
  await assert.rejects(Array.fromAsync(speechFrames(response(bytes(0, 0, 2)))), /Unexpected data/);
});

test("PCM completion waits for scheduled output and interruption cancels it", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const events = [];
  const gain = { gain: { value: 1 }, connect() {}, disconnect() {} };
  const context = {
    currentTime: 0,
    destination: {},
    createBuffer: (_, length, rate) => ({ duration: length / rate, getChannelData: () => new Float32Array(length) }),
    createGain: () => gain,
    createBufferSource: () => ({
      connect(output) { assert.equal(output, gain); },
      disconnect() {}, start() {}, stop() { events.push("stop"); },
    }),
  };
  const speech = new SpeechPlayback(context, () => events.push("playing"));
  speech.queue(new Uint8Array(3200));
  speech.finish(() => events.push("played"));
  assert.deepEqual(events, []);
  assert.equal(gain.gain.value, 0.63);
  context.currentTime = 0.06;
  t.mock.timers.tick(60);
  assert.deepEqual(events, ["playing"]);
  context.currentTime = 0.2;
  t.mock.timers.tick(150);
  assert.deepEqual(events, ["playing", "played"]);

  const cancelled = new SpeechPlayback(context, () => events.push("playing"));
  cancelled.queue(new Uint8Array(3200));
  cancelled.finish(() => events.push("played"));
  cancelled.stop();
  context.currentTime = 1;
  t.mock.timers.tick(600);
  assert.deepEqual(events, ["playing", "played", "stop"]);
});

test("A decoded WAV uses one scheduled source with headroom", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sources = [];
  const gain = { gain: { value: 1 }, connect() {}, disconnect() {} };
  const context = {
    currentTime: 0, destination: {}, createGain: () => gain,
    createBufferSource() {
      const source = { connect(output) { assert.equal(output, gain); }, start() {}, disconnect() {} };
      sources.push(source);
      return source;
    },
  };
  const speech = new SpeechPlayback(context, () => {});
  const buffer = { duration: 3 };
  speech.queueBuffer(buffer);
  speech.finish(() => {});
  assert.equal(sources.length, 1);
  assert.equal(sources[0].buffer, buffer);
  assert.equal(gain.gain.value, 0.63);
});
