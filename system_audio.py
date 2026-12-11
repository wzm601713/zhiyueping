from queue import Empty, Full, Queue

class WasapiLoopback:
    """Capture the default Windows playback device through WASAPI loopback."""

    def __init__(self):
        self.frames = Queue(maxsize=6)

    def __enter__(self):
        import pyaudiowpatch as pyaudio

        self.continue_capture = pyaudio.paContinue
        self.engine = pyaudio.PyAudio()
        try:
            device = self.engine.get_default_wasapi_loopback()
            self.rate = int(device["defaultSampleRate"])
            self.channels = int(device["maxInputChannels"])
            if not device["isLoopbackDevice"] or not (8000 <= self.rate <= 192000 and 1 <= self.channels <= 8):
                raise OSError("Unsupported Windows loopback format")
            self.stream = self.engine.open(
                format=pyaudio.paInt16, rate=self.rate, channels=self.channels,
                input=True, input_device_index=device["index"],
                frames_per_buffer=self.rate // 50, stream_callback=self.on_audio,
            )
        except BaseException:
            self.engine.terminate()
            raise
        return self

    def __exit__(self, *_):
        try:
            self.stream.close()
        finally:
            self.engine.terminate()

    def on_audio(self, data, _frame_count, _time_info, _status):
        if data:
            try:
                self.frames.put_nowait(data)
            except Full:
                try:
                    self.frames.get_nowait()
                except Empty:
                    pass
                self.frames.put_nowait(data)
        return None, self.continue_capture

    def read(self):
        try:
            return self.frames.get(timeout=0.1)
        except Empty:
            if not self.stream.is_active():
                raise OSError("Windows loopback stopped")
            return None
