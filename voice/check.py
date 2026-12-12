"""Offline microphone substitute. Needs no credentials, provider, or audio device."""

from pathlib import Path

import numpy as np
from speech import Speech


def check():
    speech = Speech(Path(__file__).parent / "models")
    rate, pcm = speech.synthesize("Show me the code.")
    samples = np.interp(np.arange(0, len(pcm), rate / 16000), np.arange(len(pcm)), pcm)
    padded = np.pad(samples.astype(np.int16), (16000, 96000))
    stream = speech.recognizer.create_stream()
    for i in range(0, len(padded), 1280):
        phrase = speech.decode(stream, padded[i : i + 1280].tobytes())
        if phrase and "show me the code" in phrase.lower():
            print("Passed local speech recognition and playback synthesis")
            return
    raise RuntimeError("Speech check did not recognize the test phrase")


if __name__ == "__main__":
    check()
