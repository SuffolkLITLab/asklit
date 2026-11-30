/* Mono PCM collector. No microphone audio is routed to the speakers. */
class AskLitRecorder extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.timestamps = options?.processorOptions?.timestamps;
    this.samples = new Float32Array(2048);
    this.offset = 0;
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        this.samples[this.offset++] = channel[i];
        if (this.offset === this.samples.length) {
          const data = this.timestamps
            ? { samples: this.samples, endTime: (currentFrame + i + 1) / sampleRate }
            : this.samples;
          this.port.postMessage(data, [this.samples.buffer]);
          this.samples = new Float32Array(2048);
          this.offset = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("asklit-recorder", AskLitRecorder);
