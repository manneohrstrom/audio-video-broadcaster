"""What a helper program wrote to its error output, read while it runs.

A pipe holds 64 kB. A program that writes more than that into one nobody reads stops and waits for
ever, and with it the whole queue. So a thread reads it all and keeps the end, for the error line.
"""
import threading

KEPT_BYTES = 4000


class LastWords:
    """Reads a process's stream to its end in a thread, and keeps the last few kB."""

    def __init__(self, stream):
        self.stream, self.kept = stream, b""
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        try:
            for piece in iter(lambda: self.stream.read1(1 << 16), b""):
                self.kept = (self.kept + piece)[-KEPT_BYTES:]
        except (OSError, ValueError):
            pass                                  # closed under us: what we have is enough

    def text(self, length=300):
        """The end of it, once the program has ended."""
        self.thread.join(5)
        return self.kept.decode(errors="replace")[-length:].strip()

    def close(self):
        """Close the stream, once the program has ended."""
        self.thread.join(5)
        if not self.thread.is_alive():            # else a child of it still has the pipe: closing would wait
            self.stream.close()
