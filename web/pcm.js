class MonoPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.fraction = 0;
    this.sum = 0;
    this.weight = 0;
    this.index = 0;
    this.frame = new Int16Array(1600);
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    const ratio = 16000 / sampleRate;
    for (let i = 0; i < channel.length; i++) {
      const sample = channel[i];
      const weight = Math.min(ratio, 1 - this.fraction);
      this.sum += sample * weight;
      this.weight += weight;
      this.fraction += weight;
      if (this.fraction >= 1 - 1e-9) {
        const value = Math.max(-1, Math.min(1, this.sum / this.weight));
        this.frame[this.index++] = value < 0 ? Math.round(value * 32768) : Math.round(value * 32767);
        this.fraction = ratio - weight;
        this.weight = this.fraction;
        this.sum = sample * this.fraction;
      }
      if (this.index === this.frame.length) {
        const pcm = this.frame.buffer;
        this.port.postMessage({ pcm, captureEnd: (currentFrame + i + 1) / sampleRate }, [pcm]);
        this.frame = new Int16Array(1600);
        this.index = 0;
      }
    }
    return true;
  }
}

registerProcessor("mono-pcm", MonoPCM);
