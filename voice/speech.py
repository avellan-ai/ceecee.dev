"""Local speech. No account, transcript files, or connection to the T3 provider."""

from pathlib import Path

import numpy as np
import sherpa_onnx as sherpa

ASR = "sherpa-onnx-nemo-streaming-fast-conformer-ctc-en-480ms-int8"
TTS = "vits-piper-en_US-lessac-medium-int8"


class Speech:
    def __init__(self, models: Path):
        rec, voice = models / ASR, models / TTS
        self.recognizer = sherpa.OnlineRecognizer.from_nemo_ctc(
            tokens=str(rec / "tokens.txt"),
            model=str(rec / "model.int8.onnx"),
            enable_endpoint_detection=True,
            rule2_min_trailing_silence=0.65,
        )
        vits = sherpa.OfflineTtsVitsModelConfig(
            model=str(voice / "en_US-lessac-medium.onnx"),
            tokens=str(voice / "tokens.txt"),
            data_dir=str(voice / "espeak-ng-data"),
        )
        self.voice = sherpa.OfflineTts(
            sherpa.OfflineTtsConfig(
                model=sherpa.OfflineTtsModelConfig(vits=vits, num_threads=2),
            )
        )

    def synthesize(self, text):
        audio = self.voice.generate(text)
        return audio.sample_rate, (np.clip(audio.samples, -1, 1) * 32767).astype(
            np.int16
        )

    def decode(self, stream, pcm):
        stream.accept_waveform(
            16000, np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        )
        while self.recognizer.is_ready(stream):
            self.recognizer.decode_stream(stream)
        if self.recognizer.is_endpoint(stream):
            text = self.recognizer.get_result(stream).strip()
            self.recognizer.reset(stream)
            return text
        return None
