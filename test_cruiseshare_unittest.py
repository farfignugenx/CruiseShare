#!/usr/bin/env python3
"""Unit tests for CruiseShare core control-flow behavior."""

import logging
import sys
import threading
import time
import types
import unittest

import cruiseshare


class RunNormalizerTests(unittest.TestCase):
    def setUp(self):
        self._orig_pydivert = sys.modules.get("pydivert")

    def tearDown(self):
        if self._orig_pydivert is None:
            sys.modules.pop("pydivert", None)
        else:
            sys.modules["pydivert"] = self._orig_pydivert

    def _install_fake_pydivert(self, win_divert_cls):
        fake = types.SimpleNamespace(
            WinDivert=win_divert_cls,
            Layer=types.SimpleNamespace(NETWORK_FORWARD="NETWORK_FORWARD"),
        )
        sys.modules["pydivert"] = fake

    def test_run_normalizer_propagates_startup_errors(self):
        class ExplodingWinDivert:
            def __init__(self, *_args, **_kwargs):
                pass

            def __enter__(self):
                raise RuntimeError("driver init failed")

            def __exit__(self, _exc_type, _exc, _tb):
                return False

        self._install_fake_pydivert(ExplodingWinDivert)

        start = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "driver init failed"):
            cruiseshare.run_normalizer(logger=logging.getLogger("test.normalizer"))
        elapsed = time.monotonic() - start

        self.assertLess(elapsed, 2.0, "run_normalizer should fail fast on startup errors")

    def test_run_normalizer_stops_cleanly_when_stop_event_is_set(self):
        class BlockingWinDivert:
            def __init__(self, *_args, **_kwargs):
                self.closed = False

            def __enter__(self):
                return self

            def __exit__(self, _exc_type, _exc, _tb):
                return False

            def recv(self):
                while not self.closed:
                    time.sleep(0.01)
                raise RuntimeError("closed")

            def send(self, _packet):
                return None

            def close(self):
                self.closed = True

        self._install_fake_pydivert(BlockingWinDivert)

        stop_event = threading.Event()
        timer = threading.Timer(0.2, stop_event.set)
        timer.start()
        try:
            start = time.monotonic()
            cruiseshare.run_normalizer(
                stop_event=stop_event,
                logger=logging.getLogger("test.normalizer"),
            )
            elapsed = time.monotonic() - start
        finally:
            timer.cancel()

        self.assertLess(elapsed, 3.0, "run_normalizer should stop promptly on stop_event")


if __name__ == "__main__":
    unittest.main()
