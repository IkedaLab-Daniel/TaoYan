"""The browser, in a process of its own. It has no network access and shows only what it is given.

`browser.py` starts this file and talks to it in lines of JSON. It is the only file that imports Playwright.
"""
from __future__ import annotations

import base64
import json
import os
import signal
import sys
import threading
import time
from typing import NoReturn

from playwright.sync_api import Browser, Error, Page, Playwright, Request, Route, sync_playwright

from taoyan.tools import browser_folder

# Interception alone lets some things out, such as speculative page loads and WebRTC. So there is also no way
# to any network: a proxy that does not exist, for local addresses too, and no name lookups.
# The list turns off features. The last one looks up names of WebRTC by asking every machine in the local network.
# The rest is Playwright's own list, because Chrome uses only one list (a test compares them).
_OFF = ("AvoidUnnecessaryBeforeUnloadCheckSync,DestroyProfileOnBrowserClose,HttpsUpgrades,"
        "HttpsFirstBalancedModeAutoEnable,LensOverlay,MediaRouter,PaintHolding,SuppressFullscreenFromUnfocusedView,"
        "ThirdPartyStoragePartitioning,AvoidCorsURLLoaderRestartOnRedirect,TcpPortRandomizationWin,OptimizationHints,"
        "NetworkTimeServiceQuerying,AimEnabled,PreconnectToSearch,msForceBrowserSignIn,"
        "msEdgeUpdateLaunchServicesPreferredVersion,WebRtcHideLocalIpsWithMdns")
_SEALED = ["--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
           "--host-resolver-rules=MAP * ~NOTFOUND", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
           "--webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-quic",
           f"--disable-features={_OFF}"]
# A `mailto:` address would start the mail program, and no request is made that could be refused. The policy
# stops frames and new windows, the script stops the page itself. It keeps its own copies of what it calls,
# because the page can replace the originals.
_NO_PROGRAMS = "sandbox allow-scripts allow-same-origin allow-forms"
_STAY = """(() => {
    const call = Function.prototype.call.bind(Function.prototype.call), stop = Event.prototype.preventDefault;
    const get = (of, name) => Object.getOwnPropertyDescriptor(of.prototype, name).get;
    const destination = get(NavigateEvent, "destination"), url = get(NavigationDestination, "url");
    const starts = String.prototype.startsWith;         // a RegExp calls more that the page can replace
    navigation.addEventListener("navigate", e => {
        const to = call(url, call(destination, e));
        if (!call(starts, to, "http:") && !call(starts, to, "https:")) call(stop, e);
    });
})()"""
_MISSING = ("is not found at", "Executable doesn't exist")
_MAX_HTML = 2_000_000


class _Talk:
    """The two pipes to `browser.py`. Nothing else may write to the first one."""

    def __init__(self) -> None:
        self._out = os.fdopen(os.dup(1), "w")
        os.dup2(2, 1)
        self.waited = 0.0
        self.browser: int | None = None
        self._main = os.getppid()
        threading.Thread(target=self._watch, daemon=True).start()

    def say(self, **message: object) -> None:
        try:
            print(json.dumps(message), file=self._out, flush=True)
        except OSError:
            self._stop()

    def hear(self) -> dict | None:
        since = time.monotonic()
        line = sys.stdin.readline()
        if not line:
            self._stop()
        self.waited += time.monotonic() - since
        return json.loads(line)

    def _watch(self) -> None:
        """Notice that TaoYan has ended, also while a page that never stops keeps everything else waiting."""
        while self.browser is None or os.getppid() == self._main:
            time.sleep(0.5)
        self._stop()

    def _stop(self) -> NoReturn:
        """TaoYan has ended, so end the browser and delete its folder."""
        if self.browser is not None:
            try:
                os.kill(self.browser, signal.SIGKILL)
            except OSError:         # it has ended
                pass
        browser_folder.remove(os.environ["TMPDIR"])
        os._exit(1)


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


def _kind(request: Request) -> str:
    """Chrome says "other" for data that a page loads early and for scripts that a worker loads, which a page
    needs, but also for icons and for what the next page may need."""
    headers = request.headers
    needed = headers.get("accept") == "*/*" and "sec-purpose" not in headers
    return "fetch" if request.resource_type == "other" and needed else request.resource_type


def _show(browser: Browser, talk: _Talk, url: str, least: float, quiet: float, most: float) -> str:
    context = browser.new_context(service_workers="block", accept_downloads=False)
    context.add_init_script(_STAY)
    page = context.new_page()
    context.on("page", lambda window: window.close())
    given = [0.0]

    def clock() -> float:
        return time.monotonic() - talk.waited

    def answer(route: Route, request: Request) -> None:
        talk.say(ask={"url": request.url, "method": request.method, "kind": _kind(request),
                      "moves": _moves(page, request)})
        file = talk.hear()
        try:
            if file is not None:
                given[0] = clock()
                policies = [file["policy"], _NO_PROGRAMS if request.is_navigation_request() else None]
                route.fulfill(status=file["status"], body=base64.b64decode(file["body"]), headers={
                    "content-type": file["content_type"], "content-security-policy": ", ".join(filter(None, policies))})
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
        talk.browser = next(x["id"] for x in processes if x["type"] == "browser")
        talk.say(browser=talk.browser)
        try:
            talk.say(html=_show(browser, talk, **start))
        except Error:
            talk.say(problem="stopped")
        browser.close()


if __name__ == "__main__":
    main()
