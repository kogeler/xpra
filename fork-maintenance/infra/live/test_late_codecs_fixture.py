# Copyright (C) 2026 kogeler
"""The codecs wait for the first window, and for nothing else."""

from threading import Event, Thread
import unittest

import late_codecs_fixture as fixture


def make_helper() -> type:
    class Helper:
        def __init__(self) -> None:
            self.loaded = Event()

        def init(self) -> None:
            self.loaded.set()

        def get_csc_inputs(self) -> tuple[str, ...]:
            return ("YUV420P", ) if self.loaded.is_set() else ()

        def get_decodings(self) -> tuple[str, ...]:
            return ("h264", ) if self.loaded.is_set() else ()

    return Helper


class LateCodecsFixtureTest(unittest.TestCase):
    def test_the_codecs_wait_for_the_first_window(self) -> None:
        helper_type, later = make_helper(), []
        fixture.inject(helper_type, later.append, 10)
        helper = helper_type()
        decode = Thread(target=helper.init, name="decode")
        decode.start()
        # the client asks for the decoders alone when it describes itself to the server:
        self.assertEqual(helper.get_decodings(), ())
        self.assertEqual(later, [])
        # a window finds nothing yet, and it is complete before the codecs are loaded:
        self.assertEqual((helper.get_csc_inputs(), helper.get_decodings()), ((), ()))
        self.assertFalse(helper.loaded.is_set())
        self.assertEqual(len(later), 1)
        later[0]()
        decode.join(5)
        self.assertEqual((helper.get_csc_inputs(), helper.get_decodings()), (("YUV420P", ), ("h264", )))

    def test_a_client_without_a_window_still_loads_them(self) -> None:
        helper_type = make_helper()
        fixture.inject(helper_type, self.fail, 0.01)
        helper = helper_type()
        helper.init()
        self.assertTrue(helper.loaded.is_set())


if __name__ == "__main__":
    unittest.main()
