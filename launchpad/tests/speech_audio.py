"""Audio made in code for the speech tests, so no binary file is committed. PCM16 is signed 16-bit, little-endian,
mono, whatever the host's byte order. Standard library only.
"""
import array
import math
import random
import struct
import sys


def _pack(samples) -> bytes:
    pcm = array.array("h", samples)
    if sys.byteorder == "big":
        pcm.byteswap()
    return pcm.tobytes()


def _count(seconds, rate) -> int:
    return int(round(seconds * rate))


def silence(seconds, rate=16000) -> bytes:
    return bytes(_count(seconds, rate) * 2)


def tone(seconds, hz=440, rate=16000, amplitude=0.3) -> bytes:
    peak = amplitude * 32767
    return _pack(int(peak * math.sin(2 * math.pi * hz * i / rate)) for i in range(_count(seconds, rate)))


def speech_like(seconds, rate=16000, seed=0) -> bytes:
    """Bursts of noise-modulated tones with short gaps, the same for the same seed."""
    rng = random.Random(seed)
    total = _count(seconds, rate)
    out = []
    while len(out) < total:
        burst = int(rng.uniform(0.15, 0.4) * rate)
        gap = int(rng.uniform(0.03, 0.1) * rate)
        hz = rng.uniform(120, 900)
        for i in range(burst):
            envelope = math.sin(math.pi * i / burst)
            noise = rng.uniform(0.6, 1.0)
            out.append(int(9000 * envelope * noise * math.sin(2 * math.pi * hz * i / rate)))
        out.extend([0] * gap)
    return _pack(out[:total])


def wav(pcm16: bytes, rate=16000) -> bytes:
    """A 44-byte RIFF/WAVE header (PCM, mono, 16 bit) and then the samples."""
    header = (b"RIFF" + struct.pack("<I", 36 + len(pcm16)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
              + b"data" + struct.pack("<I", len(pcm16)))
    return header + pcm16


def chunks(pcm16: bytes, seconds=0.5, rate=16000) -> list:
    size = max(2, _count(seconds, rate) * 2)
    return [pcm16[i:i + size] for i in range(0, len(pcm16), size)]


def pcm16_to_float32(pcm16: bytes) -> array.array:
    """PCM16 little-endian bytes to float32 samples in [-1, 1).

    The browser sends PCM16 and transcribe.cpp wants float32 at 16 kHz, so the real engine will need the same
    conversion (and the same byte-order care).
    """
    pcm = array.array("h")
    pcm.frombytes(pcm16[:len(pcm16) - len(pcm16) % 2])
    if sys.byteorder == "big":
        pcm.byteswap()
    return array.array("f", (x / 32768.0 for x in pcm))


def duration(pcm16: bytes, rate=16000) -> float:
    return len(pcm16) / 2 / rate
