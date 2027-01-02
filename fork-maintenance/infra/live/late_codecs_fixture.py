#!/usr/bin/env python3
# Copyright (C) 2026 kogeler
"""Load the video codecs of a client only after its first window exists.

Only the scenario program-attach uses this launcher. A client with a decoder which
takes long to load, for example libva, has this order by itself. Everything else is the
production code, with the codecs of a default installation.
"""

import os
import sys
from threading import Event, current_thread, main_thread
from typing import Any, Callable


# below the limit of the client, which would then load the codecs in another thread:
TIMEOUT = 20


def inject(helper_type: Any, call_later: Callable, timeout: float = TIMEOUT) -> None:
    window = Event()
    get_inputs, get_decodings, init = helper_type.get_csc_inputs, helper_type.get_decodings, helper_type.init
    asked = []

    # a new window asks for the converters and then for the decoders, both in the main thread
    def csc_inputs(helper):
        if current_thread() is main_thread():
            asked.append(True)
        return get_inputs(helper)

    def decodings(helper):
        found = get_decodings(helper)
        if asked and current_thread() is main_thread():
            # the main loop calls this when the window is complete:
            call_later(window.set)
        return found

    def late_init(helper):
        # if there is no window, then the scenario reports the wrong order
        window.wait(timeout)
        init(helper)

    helper_type.get_csc_inputs = csc_inputs
    helper_type.get_decodings = decodings
    helper_type.init = late_init


def main() -> int:
    # the configuration of the client sets this, but only after the imports below:
    os.environ.setdefault("NO_AT_BRIDGE", "1")
    # Xpra finds its files from the path of its script: <tree>/python/bin/python3 -> <tree>/bin/xpra
    sys.argv[0] = os.path.join(os.path.dirname(sys.executable), "../../bin/xpra")
    from xpra.codecs.video import VideoHelper
    from xpra.os_util import gi_import
    from xpra.platform import init, set_default_name

    inject(VideoHelper, gi_import("GLib").idle_add)
    set_default_name("Xpra")
    init()
    from xpra.scripts.main import main as xpra_main

    return xpra_main(sys.argv[0], sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
