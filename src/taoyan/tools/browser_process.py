"""The browser, in a process of its own. It has no network access and shows only what it is given.

`browser.py` starts this file and talks to it in lines of JSON. It is the only file that imports Playwright.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time

from playwright.sync_api import Browser, Error, Page, Playwright, Request, Route, sync_playwright

# Interception alone lets some things out, such as speculative page loads and WebRTC. So there is also no way
# to any network: a proxy that does not exist, for local addresses too, and no name lookups.
_SEALED = ["--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND",
           "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
           "--webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic"]
_MISSING = ("is not found at", "Executable doesn't exist")
_MAX_HTML = 2_000_000


class _Talk:
    """The two pipes to `browser.py`. Nothing else may write to the first one."""

    def __init__(self) -> None:
        self._out = os.fdopen(os.dup(1), "w")
        os.dup2(2, 1)
        self.waited = 0.0

    def say(self, **message: object) -> None:
        print(json.dumps(message), file=self._out, flush=True)

    def hear(self) -> dict | None:
        since = time.monotonic()
        line = sys.stdin.readline()
        if not line:                # the main process is gone
            os._exit(1)
        self.waited += time.monotonic() - since
        return json.loads(line)


def _launch(p: Playwright) -> tuple[Browser | None, str]:
    """The installed Chrome, or else the Chromium that Playwright can download."""
    missing = True
    for channel in ("chrome", None):
        try:
            return p.chromium.launch(channel=channel, chromium_sandbox=True, args=_SEALED, timeout=15_000), ""
        except Error as e:
            missing = missing and any(text in str(e) for text in _MISSING)
    return None, "missing" if missing else "start"


def _moves(page: Page, request: Request) -> bool:
    """True if the page itself would be replaced, not a frame in it or another window."""
    try:
        return request.is_navigation_request() and request.frame == page.main_frame
    except Error:                   # a new window has no frame yet
        return False


def _show(browser: Browser, talk: _Talk, url: str, least: float, quiet: float, most: float) -> str:
    context = browser.new_context(service_workers="block", accept_downloads=False)
    page = context.new_page()
    context.on("page", lambda window: window.close())
    given = [0.0]

    def clock() -> float:
        return time.monotonic() - talk.waited

    def answer(route: Route, request: Request) -> None:
        talk.say(ask={"url": request.url, "method": request.method, "kind": request.resource_type,
                      "moves": _moves(page, request)})
        file = talk.hear()
        try:
            if file is not None:
                given[0] = clock()
                policy = {"content-security-policy": file["policy"]} if file["policy"] else {}
                route.fulfill(status=file["status"], headers={"content-type": file["content_type"], **policy},
                              body=base64.b64decode(file["body"]))
            elif request.is_navigation_request():
                route.fulfill(status=204)       # keeps the page; after an abort there would be an error page
            else:
                route.abort()
        except Error:               # the page or window that asked is gone
            pass

    context.route("**/*", answer)
    context.route_web_socket("**/*", lambda socket: socket.close())
    page.goto(url, wait_until="commit", timeout=10_000)
    begin, loaded = clock(), None
    while clock() - begin < most:
        page.wait_for_timeout(50)
        if loaded is None:
            loaded = clock() if page.evaluate("document.readyState") != "loading" else None
        elif clock() - loaded >= least and clock() - given[0] >= quiet:
            break
    return page.content()[:_MAX_HTML]


def main() -> None:
    talk = _Talk()
    start = talk.hear()
    with sync_playwright() as p:
        browser, problem = _launch(p)
        if browser is None:
            talk.say(problem=problem)
            return
        processes = browser.new_browser_cdp_session().send("SystemInfo.getProcessInfo")["processInfo"]
        talk.say(browser=next(x["id"] for x in processes if x["type"] == "browser"))
        try:
            talk.say(html=_show(browser, talk, **start))
        except Error:
            talk.say(problem="stopped")
        browser.close()


if __name__ == "__main__":
    main()
