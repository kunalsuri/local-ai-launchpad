// Copy the microphone's first channel before the browser reuses the input buffer.
class LPCapture extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length) this.port.postMessage(channel.slice());
    return true;
  }
}
registerProcessor("lp-capture", LPCapture);
