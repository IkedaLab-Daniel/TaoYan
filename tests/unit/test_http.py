import json
from datetime import timedelta

import pytest

from conftest import read_audit
from fakes import NOW
from taoyan.scope.left_alone import LeftAlone
from taoyan.scope.models import Reason
from taoyan.tools.run import open_core
from web_server import Page, closed_port, redirect

HOST = "a.example.com"
FILES = ["/robots.txt", "/sitemap.xml", "/.well-known/security.txt"]
HTML = [("Content-Type", "text/html; charset=utf-8")]
TEXT = [("Content-Type", "text/plain")]
SAFE = [("Strict-Transport-Security", "max-age=1"), ("Content-Security-Policy", "frame-ancestors 'none'"),
        ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("Permissions-Policy", "x=()")]


@pytest.fixture
def site(tmp_path, clock, resolver, web):
    web.root = tmp_path
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver, connector=web.connector,
                   ssl_context=web.client_context) as core:
        core.add_target(HOST, "I own it", (NOW + timedelta(days=1)).date())
        web.core, web.run = core, core.start_run(HOST, "none")
        web.recon = lambda **params: core.run_check(web.run, "url_recon", params)
        yield web


def paths(site):
    return [(scheme, path) for scheme, _, path, _ in site.seen]


def test_first_call_requests(site):
    site.default = Page(200, "<title>Hi</title>", HTML)
    r = site.recon()
    assert r.status == "ok"
    assert paths(site) == [("https", "/"), ("http", "/"), *(("https", f) for f in FILES)]
    assert [(p.url, p.status) for p in r.data.pages] == [(f"https://{HOST}/", 200), (f"http://{HOST}/", 200)]
    assert r.data.certificate.names == [HOST, "www.example.com"]
    assert r.data.certificate.not_after


def test_follow_up_requests_one_page(site):
    site.pages["/"] = Page(200, '<a href="/about">x</a>', HTML)
    site.pages["/about"] = Page(200, "<title>About</title>", HTML)
    site.recon()
    before = len(site.seen)
    r = site.recon(path="/about")
    assert paths(site)[before:] == [("https", "/about")]
    assert [p.title.value for p in r.data.pages] == ["About"]


def test_https_down_uses_http(site):
    site.pages["/"] = Page(200, '<a href="/about">x</a>', HTML)
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /admin", TEXT)
    site.ports[443] = 1
    r = site.recon()
    assert r.status == "ok" and (r.data.pages[0].status, r.data.pages[0].error) == (None, "could not connect")
    assert [d.value for d in r.data.robots_disallowed] == ["/admin"]
    assert site.recon(path="/about").data.pages[0].url == f"http://{HOST}/about"


def test_site_down(site):
    site.ports.update({80: 1, 443: 1})
    r = site.recon()
    assert r.status == "failed" and "could not connect" in r.detail
    assert [p.error for p in r.data.pages] == ["could not connect"] * 2
    assert len(site.connected) == 2


def test_bad_certificate_is_reported(site, web):
    import ssl
    site.core._site._ssl_context = ssl.create_default_context()
    r = site.recon()
    assert r.status == "ok" and "certificate not valid" in r.data.pages[0].error and r.data.certificate is None


def test_http_redirecting_to_https_is_not_two_pages_missing_headers(site):
    site.pages["http", "/"] = redirect(f"https://{HOST}/")
    site.pages["https", "/"] = Page(200, "x", HTML)
    r = site.recon()
    assert [(p.url, p.status, p.redirect_to and p.redirect_to.value) for p in r.data.pages] == [
        (f"https://{HOST}/", 200, None), (f"http://{HOST}/", 301, f"https://{HOST}/")]
    assert r.data.pages[1].missing_security_headers == []


def test_missing_security_headers(site):
    site.pages["https", "/"] = Page(200, "x", HTML)
    site.pages["http", "/"] = Page(200, "x", HTML + SAFE[1:])
    plain, safe = site.recon().data.pages
    assert plain.missing_security_headers == [
        "strict-transport-security", "content-security-policy", "x-content-type-options", "x-frame-options",
        "referrer-policy", "permissions-policy"]
    assert safe.missing_security_headers == []      # frame-ancestors replaces x-frame-options; no HSTS over http
    assert "content-security-policy" in safe.headers


def test_cookie_values_never_kept(site):
    site.default = Page(200, "x", HTML + [("Set-Cookie", "sid=s3cret; Secure; HttpOnly; SameSite=Lax; Path=/"),
                                          ("Set-Cookie", "theme=s3cret2"), ("X-Other", "s3cret3")])
    r = site.recon()
    first, second = r.data.pages[0].cookies
    assert (first.name.value, first.secure, first.http_only, first.same_site) == ("sid", True, True, "lax")
    assert (second.name.value, second.secure, second.http_only, second.same_site) == ("theme", False, False, None)
    assert "s3cret" not in r.model_dump_json()
    for file in (site.root / "var").iterdir():
        assert b"s3cret" not in file.read_bytes()


def test_malformed_cookie(site):
    site.default = Page(200, "x", HTML + [("Set-Cookie", "s3cret"), ("Set-Cookie", "; Secure")])
    r = site.recon()
    assert r.status == "ok" and "s3cret" not in r.model_dump_json()


def test_only_listed_headers_are_kept(site):
    site.default = Page(200, "x", HTML + [("Server", "nginx/1.2"), ("X-Powered-By", "Next.js"), ("X-Request-Id", "7")])
    page = site.recon().data.pages[0]
    assert "x-request-id" not in page.headers and page.headers["x-powered-by"].value == "Next.js"
    assert "Next.js" in [t.value for t in page.technologies]


def test_generator_and_title(site):
    site.default = Page(200, '<head><meta name="Generator" content="WordPress 6"><title> My\n site </title></head>'
                             "<svg><title>icon</title></svg>", HTML)
    page = site.recon().data.pages[0]
    assert page.title.value == "My site" and "WordPress 6" in [t.value for t in page.technologies]


def test_title_is_cleaned(site):
    site.default = Page(200, "<title>a\x1b[31m&#27;[0m\u202e" + "x" * 999 + "</title>", HTML)
    title = site.recon().data.pages[0].title
    assert title.untrusted and "\x1b" not in title.value and "\u202e" not in title.value and len(title.value) == 256


def test_single_page_app(site):
    site.default = Page(200, "<html><title>App</title><p>Disallow: /x Contact: me <loc>/y</loc></html>", HTML)
    data = site.recon().data
    assert (data.robots_disallowed, data.sitemap_found, data.security_txt_found) == ([], False, False)


def test_single_page_app_without_content_type(site):
    site.default = Page(200, "<!DOCTYPE html><title>App</title>\nDisallow: /x\nContact: me")
    data = site.recon().data
    assert (data.robots_disallowed, data.sitemap_found, data.security_txt_found) == ([], False, False)


def test_the_three_files(site):
    site.pages.update({
        FILES[0]: Page(200, "User-agent: *\nDisallow: /admin # private\ndisallow:/tmp\nDisallow:\nAllow: /x", TEXT),
        FILES[1]: Page(200, f"<urlset><url><loc>https://{HOST}/from-map</loc></url></urlset>",
                       [("Content-Type", "application/xml")]),
        FILES[2]: Page(200, "Contact: mailto:me@example.com", TEXT)})
    data = site.recon().data
    assert [d.value for d in data.robots_disallowed] == ["/admin", "/tmp"]
    assert data.sitemap_found and data.security_txt_found
    assert "/from-map" in site.run.known_paths


def test_links_become_known_paths(site):
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /private", TEXT)
    site.pages["/"] = Page(200, f"""<a href="/a?x=1#y">1</a><a href='b/c'>2</a><a href="https://{HOST}/d">3</a>
        <a href="https://www.example.com/no">4</a><a href="mailto:x@y.z">5</a><a href="/private/x">6</a>
        <a href="javascript:void(0)">7</a><a href="//evil.example.net/e">8</a><a href="/">9</a><a href="#top">10</a>
        <a>11</a><a href="http://[bad">12</a><a href="/{'x' * 300}">13</a><a href="/sp ace">14</a>
        <a href="https://{HOST}:8443/port">15</a>""", HTML)
    site.recon()
    assert site.run.known_paths == {"/a", "/b/c", "/d"}


def test_at_most_fifty_known_paths(site):
    site.pages["/"] = Page(200, "".join(f'<a href="/p{i}">x</a>' for i in range(500)), HTML)
    site.recon()
    assert len(site.run.known_paths) == 50


def test_sitemap_is_not_parsed_as_xml(site):
    lol = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><urlset><loc>&b;</loc></urlset>'
    site.pages["/sitemap.xml"] = Page(200, lol, [("Content-Type", "application/xml")])
    assert site.recon().status == "ok" and site.run.known_paths == set()


def test_blocked_redirect_names_the_host(site):
    site.pages["/"] = redirect("https://www.example.com/")
    r = site.recon()
    assert r.status == "ok" and r.data.blocked_redirects == ["www.example.com"]
    assert not any(host == "www.example.com" for _, host, _, _ in site.seen)
    assert [p.redirect_to.value for p in r.data.pages] == ["https://www.example.com/"] * 2


def test_redirect_target_query_is_not_kept(site):
    site.pages["/"] = redirect("/login?token=s3cret")
    site.pages["/login"] = Page(200, "x", HTML)
    r = site.recon()
    assert "s3cret" not in r.model_dump_json() and "s3cret" not in json.dumps(read_audit(site.root))
    assert r.data.pages[0].redirect_to.value == f"https://{HOST}/login"


def test_certificate_names_become_candidates(site):
    site.recon()
    assert [(c.hostname, c.source) for c in site.core.store.candidates(site.run.id)] == [
        ("www.example.com", "certificate")]


def test_stop_file_during_the_check(site):
    site.default = Page(200, "x", HTML)
    send = site.connector

    def stop_after_first(address, port):
        (site.root / "var" / "STOP").touch()
        return send(address, port)
    site.core._site._connector = stop_after_first
    r = site.recon()
    assert (r.status, r.reason, len(site.seen)) == ("refused", Reason.stop_file, 1)


def test_binary_page(site):
    site.default = Page(200, bytes(range(256)) * 50, [("Content-Type", "image/png")])
    r = site.recon()
    assert r.status == "ok" and r.data.pages[0].title is None


def test_deeply_nested_html(site):
    site.default = Page(200, "<div>" * 100_000 + "<title>x</title>", HTML)
    assert site.recon().status == "ok"


def test_long_redirect_urls_are_cut(site):
    site.pages["/"] = redirect("/" + "y" * 5000)
    r = site.recon()
    assert r.status == "ok" and max(len(p.url) for p in r.data.pages) <= 256


LINKS = "".join(f'<a href="{p}">x</a>' for p in ("/a", "/doc.pdf", "/admin/x", "/admin/open"))
ALL = {"/a", "/doc.pdf", "/admin/x", "/admin/open"}


@pytest.mark.parametrize("robots, visitable, disallowed", [
    ("User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nUser-agent: CCBot\nDisallow: /", ALL, []),
    ("User-agent: *\nDisallow: /*?s=\nDisallow: /*.pdf$", ALL - {"/doc.pdf"}, ["/*?s=", "/*.pdf$"]),
    ("User-agent: *\nDisallow: /admin\nAllow: /admin/open", ALL - {"/admin/x"}, ["/admin"]),
    ("User-agent: *\nDisallow: /\n\nUser-agent: TaoYan\nDisallow: /admin", {"/a", "/doc.pdf"}, ["/admin"]),
    ("\ufeffUser-Agent: *\r\nCrawl-delay: 5\r\nDisallow: /admin # x\r\n", {"/a", "/doc.pdf"}, ["/admin"]),
    ("User-agent: *\nDisallow: /a\n\nUser-agent: *\nDisallow: /doc", set(), ["/a", "/doc"]),
    ("User-agent: *\nDisallow: /", set(), ["/"]),
    ("User-agent: *\nDisallow:", ALL, []),
])
def test_robots_rules_that_apply_to_us(site, robots, visitable, disallowed):
    site.pages["/"] = Page(200, LINKS, HTML)
    site.pages["/robots.txt"] = Page(200, robots, TEXT)
    data = site.recon().data
    assert site.run.known_paths == visitable
    assert [d.value for d in data.robots_disallowed] == disallowed


def test_robots_rules_hold_for_links_found_later(site):
    site.pages["/"] = Page(200, '<a href="/a">x</a>', HTML)
    site.pages["/a"] = Page(200, LINKS, HTML)
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /admin\nAllow: /admin/open", TEXT)
    site.recon()
    site.recon(path="/a")
    assert site.run.known_paths == ALL - {"/admin/x"}


def test_redirect_to_a_disallowed_page_is_not_followed(site):
    site.pages["/"] = Page(200, '<a href="/account">x</a>', HTML)
    site.pages["/account"] = redirect("/admin/login")
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /admin", TEXT)
    site.recon()
    r = site.recon(path="/account")
    assert r.status == "ok" and "/admin/login" not in [p for _, p in paths(site)]
    (page,) = r.data.pages
    assert page.redirect_disallowed and page.redirect_to.value == f"https://{HOST}/admin/login"


# --- pages that the owner wants left alone ---

def leave(site, *paths, but=()):
    site.run = site.core.start_run(HOST, "none", LeftAlone(paths, but))


def test_links_to_a_page_that_is_left_alone(site):
    site.pages.update({"/": Page(200, "".join(f'<a href="{x}">x</a>' for x in (
        "/reset-db", "/Reset%2DDB/?now=1", "/shop/reset-db", "/x/%2e%2e/reset-db", "/about", "/resets")), HTML), "/about": Page(200, "x", HTML),
        "/sitemap.xml": Page(200, f"<loc>https://{HOST}/reset-db/confirm</loc><loc>https://{HOST}/post</loc>", [("Content-Type", "application/xml")])})
    leave(site, "/reset-db")
    data = site.recon().data
    assert site.run.known_paths == {"/about", "/resets", "/post"}
    assert [x.value for x in data.links][:3] == ["/reset-db", "/Reset%2DDB/", "/shop/reset-db"]       # the owner can see that they exist
    r = site.recon(path="/reset-db")
    assert (r.status, r.reason) == ("refused", Reason.params_invalid) and not any("reset-db" in p.lower() for _, p in paths(site))


def test_links_that_are_left_alone_take_no_room(site):
    site.pages["/"] = Page(200, "".join(f"<a href=/admin/{i}>x</a>" for i in range(60)) + "<a href=/about>x</a>", HTML)
    leave(site, "/admin")
    site.recon()
    assert site.run.known_paths == {"/about"}


def test_a_redirect_to_a_page_that_is_left_alone(site):
    site.pages.update({"/": Page(200, '<a href="/go">x</a>', HTML), "/go": redirect("/reset-db?now=1")})
    leave(site, "/reset-db")
    site.recon()
    r = site.recon(path="/go")
    (page,) = r.data.pages
    assert r.status == "ok" and (page.redirect_refused, page.redirect_disallowed) == (Reason.left_alone, False)
    assert page.redirect_to.value == f"https://{HOST}/reset-db" and r.data.blocked_redirects == []
    assert ("https", "/reset-db?now=1") not in paths(site)
    denied = [e for e in read_audit(site.root) if e["event"] == "request_denied"]
    assert [(e["reason"], e["url"]) for e in denied] == [("left_alone", f"https://{HOST}/reset-db")]


def test_a_home_page_that_leads_to_a_page_that_is_left_alone(site):
    site.pages.update({"/": redirect("/setup"), "/setup": Page(200, "x", HTML)})
    leave(site, "/setup")
    r = site.recon()
    assert r.status == "ok" and {p.redirect_refused for p in r.data.pages} == {Reason.left_alone}
    assert not any(p == "/setup" for _, p in paths(site)) and r.data.absent_files == ["robots.txt", "sitemap.xml", "security.txt"]


def test_a_page_that_was_asked_for_in_an_area_that_is_left_alone(site):
    site.pages.update({"/": Page(200, "<a href=/admin/login>x</a><a href=/admin/users>x</a>", HTML),
                       "/admin/login": redirect("/admin/login/"), "/admin/login/": Page(200, "<a href=/admin/x>x</a>", HTML)})
    leave(site, "/admin", but=("/admin/login",))
    site.recon()
    assert site.run.known_paths == {"/admin/login"}
    assert [p.status for p in site.recon(path="/admin/login").data.pages] == [301, 200] and site.run.known_paths == {"/admin/login"}


@pytest.mark.parametrize("file, unread", [("/robots.txt", "robots.txt"), ("/.well-known", "security.txt")])
def test_a_well_known_file_that_is_left_alone(site, file, unread):
    """Without the rules of a public site, none of its linked pages is opened."""
    site.pages.update({"/": Page(200, LINKS, HTML), "/robots.txt": Page(200, "User-agent: *\nDisallow: /a", TEXT)})
    leave(site, file)
    r = site.recon()
    assert r.status == "ok" and r.data.unread_files == [unread] and not any(p.startswith(file) for _, p in paths(site))
    assert (site.run.known_paths == set()) == (file == "/robots.txt")


def test_well_known_files_that_redirect(site):
    site.pages.update({
        "/": Page(200, LINKS, HTML),
        FILES[0]: redirect("/r.txt"), "/r.txt": Page(200, "User-agent: *\nDisallow: /admin", TEXT),
        FILES[1]: redirect("/wp-sitemap.xml"),
        "/wp-sitemap.xml": Page(200, f"<loc>https://{HOST}/post</loc>", [("Content-Type", "application/xml")]),
        FILES[2]: redirect("/s.txt"), "/s.txt": Page(200, "Contact: mailto:me@example.com", TEXT)})
    data = site.recon().data
    assert [d.value for d in data.robots_disallowed] == ["/admin"]
    assert data.sitemap_found and data.security_txt_found and (data.absent_files, data.unread_files) == ([], [])
    assert site.run.known_paths == {"/a", "/doc.pdf", "/post"}
    assert len(data.pages) == 2         # the files are not pages


@pytest.mark.parametrize("answer", [
    Page(503, "busy", TEXT), Page(429, "slow down", TEXT), redirect("https://www.example.com/robots.txt"),
    redirect("/robots.txt"), Page(200, b"\x0b\x02\x80abc", TEXT + [("Content-Encoding", "br")])])
def test_unreadable_robots_offers_no_pages(site, answer):
    site.pages["/"] = Page(200, LINKS, HTML)
    site.pages["/robots.txt"] = answer
    r = site.recon()
    assert r.status == "ok" and r.data.unread_files == ["robots.txt"] and "robots.txt" not in r.data.absent_files
    assert site.run.known_paths == set() and r.data.closed
    assert not any(host == "www.example.com" for _, host, _, _ in site.seen)


@pytest.mark.parametrize("answer", [Page(404, "no", TEXT), Page(403, "<Error/>", [("Content-Type", "application/xml")]),
                                    Page(200, "<!DOCTYPE html><title>App</title>", HTML), Page(200, "", TEXT)])
def test_absent_files_are_named(site, answer):
    site.default = answer
    site.pages["/"] = Page(200, LINKS, HTML)
    data = site.recon().data
    assert data.absent_files == ["robots.txt", "sitemap.xml", "security.txt"] and data.unread_files == []
    assert site.run.known_paths == ALL


def test_files_with_unexpected_content_are_not_called_absent(site):
    site.pages.update({FILES[1]: Page(200, '{"error": "x"}', TEXT), FILES[2]: Page(200, "hello", TEXT)})
    data = site.recon().data
    assert data.unread_files == ["sitemap.xml", "security.txt"] and data.absent_files == ["robots.txt"]


def test_sitemap_with_cdata(site):
    site.pages["/sitemap.xml"] = Page(200, f"<urlset><loc>\n<![CDATA[https://{HOST}/c]]>\n</loc></urlset>",
                                      [("Content-Type", "application/xml")])
    assert site.recon().data.sitemap_found and site.run.known_paths == {"/c"}


def test_password_in_a_redirect_is_not_kept(site):
    site.pages["/"] = redirect(f"https://admin:s3cret@{HOST}/in")
    r = site.recon()
    assert r.data.pages[0].redirect_to.value == f"https://{HOST}/in"
    assert "s3cret" not in r.model_dump_json() and "s3cret" not in json.dumps(read_audit(site.root))


# --- machines of the owner's own ---

VM = "192.168.64.5"


@pytest.fixture
def lab(tmp_path, clock, resolver):
    """Maps an app that really runs on this computer: lab(app) opens a run, lab.recon() checks it."""
    with open_core(tmp_path, create=True, clock=clock, resolver=resolver) as core:
        core.add_local_target("localhost")

        def start(port, name="localhost"):
            lab.run = core.start_run(f"{name}:{port}", "none")
            lab.recon = lambda **params: core.run_check(lab.run, "url_recon", params)
            return lab.recon()
        lab = start
        lab.core = core
        yield lab


def test_a_broken_robots_file_does_not_close_an_app_of_ones_own(lab, lab_server):
    """Some apps answer every path that they do not know with an error, such as a Django project in development."""
    app = lab_server()
    app.default = Page(500, "<title>ValueError</title>", HTML)
    app.pages["/"] = Page(200, '<a href="/login">x</a>', HTML)
    app.pages["/login"] = Page(200, "<form method=post><input type=hidden name=csrfmiddlewaretoken value=s3cret><input name=username></form>", HTML)
    r = lab(app.port)
    assert r.data.unread_files[0] == "robots.txt" and lab.run.known_paths == {"/login"} and not r.data.closed
    [form] = lab.recon(path="/login").data.pages[0].forms
    assert form.line() == "POST to /login: csrfmiddlewaretoken (hidden), username (text)"


def test_lab_app_on_a_port(lab, lab_server):
    app = lab_server()
    base = f"http://localhost:{app.port}"
    app.pages["/"] = Page(200, f'''<title>Shop</title><a href="/login?x=a b">x</a><a href="{base}/abs">x</a>
        <a href="http://127.0.0.1:{app.port}/alias">x</a><a href="http://localhost/other-port">x</a>
        <a href="http://localhost:1/x">x</a><a href="https://a.example.com/y">x</a>''', HTML)
    app.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /abs", TEXT)
    app.pages["/login"] = Page(200, "<title>Log in</title>", HTML)
    r = lab(app.port)
    assert (r.status, r.data.base) == ("ok", base)
    assert [(p.url, p.status, p.title.value) for p in r.data.pages] == [(f"{base}/", 200, "Shop")]
    assert [path for _, _, path, _ in app.seen] == ["/", *FILES]
    assert lab.run.known_paths == {"/login", "/alias"}
    page = lab.recon(path="/login").data.pages[0]
    assert (page.url, page.title.value) == (f"{base}/login", "Log in")
    assert lab.core.store.candidates(lab.run.id) == []


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_lab_app_over_https(lab, lab_server, host):
    app = lab_server(host, secure=True)
    app.pages["/"] = Page(200, '<a href="/login">x</a>', HTML)
    app.pages["/login"] = Page(200, "<title>Log in</title>", HTML)
    r = lab(app.port)
    assert (r.status, r.data.base) == ("ok", f"https://localhost:{app.port}")
    assert [(p.url, p.status) for p in r.data.pages] == [(f"https://localhost:{app.port}/", 200)]
    assert lab.recon(path="/login").data.pages[0].status == 200


def test_lab_app_that_answers_400_itself(lab, lab_server):
    app = lab_server()
    app.default = Page(400, "bad")
    r = lab(app.port)
    assert (r.status, r.data.base, r.data.pages[0].status) == ("ok", f"http://localhost:{app.port}", 400)


def test_nothing_listens(lab):
    r = lab(closed_port())
    assert (r.status, r.detail) == ("failed", "the site did not answer: could not connect")
    assert len(r.data.pages) == 1 and lab.run.known_paths == set()
    assert lab.core.finish_run(lab.run) is None


def test_lab_redirect_to_a_disallowed_page(lab, lab_server):
    app = lab_server()
    app.pages["/"] = Page(200, '<a href="/go">x</a>', HTML)
    app.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /admin", TEXT)
    app.pages["/go"] = redirect(f"http://127.0.0.1:{app.port}/admin")
    lab(app.port)
    assert lab.recon(path="/go").data.pages[0].redirect_disallowed
    assert app.seen[-1][2] == "/go"


def test_lab_redirect_to_another_port_is_reported_not_visited(lab, lab_server):
    app, other = lab_server(), lab_server()
    app.pages["/"] = redirect(f"http://localhost:{other.port}/admin")
    r = lab(app.port)
    [page] = r.data.pages
    assert (page.redirect_refused, page.redirect_to.value) == (Reason.outside_run, f"http://localhost:{other.port}/admin")
    assert r.status == "ok" and other.seen == [] and r.data.blocked_redirects == []


def test_public_site_that_leads_to_a_lab_machine(site):
    site.core.add_local_target("localhost")
    site.core.add_local_target(VM)
    site.pages["https", "/"] = redirect("http://localhost:9200/")
    site.pages["http", "/"] = redirect(f"http://{VM}/")
    r = site.recon()
    assert [p.redirect_refused for p in r.data.pages] == [Reason.outside_run] * 2
    assert r.data.blocked_redirects == [] and {a for a, _ in site.connected} == {"93.184.215.14"}


@pytest.mark.parametrize("port, asked", [(None, ["https", "http"]), (80, ["http"]), (443, ["https"]), (8443, ["https"])])
def test_which_scheme_is_asked_first(site, port, asked):
    site.ports[8443] = site.ports[443]
    site.core.add_local_target(VM)
    site.run = site.core.start_run(VM if port is None else f"{VM}:{port}", "none")
    r = site.recon()
    assert r.status == "ok" and [scheme for scheme, _, path, _ in site.seen if path == "/"] == asked
    assert len(site.connected) == len(asked) + len(FILES)       # none was wasted on the wrong scheme
    assert {a for a, _ in site.connected} == {VM}


def test_ipv6_lab_machine(site):
    site.core.add_local_target("fd00::5")
    site.pages["/"] = Page(200, '<a href="/x">x</a>', HTML)
    site.run = site.core.start_run("[fd00::5]:80", "none")
    assert site.recon().data.base == "http://[fd00::5]:80" and site.run.known_paths == {"/x"}
    assert site.seen[0][1] == "[fd00::5]" and site.recon(path="/x").status == "ok"


@pytest.mark.parametrize("name", ["127.0.0.1", "[::1]"])
def test_lab_app_is_asked_by_the_name_that_was_typed(lab, lab_server, name):
    app = lab_server(name.strip("[]"))
    app.pages["/"] = Page(200, '<a href="/x">x</a>', HTML)
    r = lab(app.port, name)
    lab.recon(path="/x")
    assert {host for _, host, _, _ in app.seen} == {f"{name}:{app.port}"} and len(app.seen) == 5
    assert r.data.base == f"http://{name}:{app.port}" and str(lab.run.site) == f"localhost:{app.port}"


def test_port_that_answers_400_to_http_and_speaks_https(lab, lab_server):
    app = lab_server(both=True)
    app.pages["http", "/"] = Page(400, "The plain HTTP request was sent to HTTPS port")
    app.pages["/"] = Page(200, "<title>Hi</title>", HTML)
    r = lab(app.port)
    assert r.data.base.startswith("https:") and [p.status for p in r.data.pages] == [200]


def test_port_that_sends_http_to_https(lab, lab_server):
    app = lab_server(both=True)
    app.pages["http", "/"] = redirect(f"https://localhost:{app.port}/")
    app.pages["/"] = Page(200, '<a href="/x">x</a>', HTML)
    r = lab(app.port)
    assert [p.status for p in r.data.pages] == [301, 200] and r.data.base == f"https://localhost:{app.port}"
    lab.recon(path="/x")
    assert [scheme for scheme, *_ in app.seen] == ["http"] + ["https"] * 5


def test_robots_rules_are_only_for_the_site_that_wrote_them(site):
    site.core.add_target("www.example.com", "I own it", NOW.date())
    site.pages["/"] = Page(200, '<a href="/go">x</a>', HTML)
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /home", TEXT)
    site.pages["/go"] = redirect("https://www.example.com/home")
    site.recon()
    assert [p.status for p in site.recon(path="/go").data.pages] == [301, 404]


def test_certificate_of_another_site_is_not_taken_as_this_one(site):
    site.core.add_target("www.example.com", "I own it", NOW.date())
    site.pages["http", "/"] = redirect("https://www.example.com/")
    closed = [("127.0.0.1", 1)]             # only the first connection, to this site over https, fails
    site.core._site._connector = lambda ip, port: closed.pop() if closed else site.connector(ip, port)
    r = site.recon()
    assert [p.status for p in r.data.pages] == [None, 301, 404] and r.data.certificate is None


# --- forms and links ---

def forms_of(site, html, path="/"):
    site.pages[path] = Page(200, html, HTML)
    return [(f.action.value, f.method, f.elsewhere, [(x.name.value, x.type) for x in f.fields])
            for f in site.recon().data.pages[0].forms]


def test_form_and_its_fields(site):
    html = '''<form action="/save.php?token=s3cret" method="POST"><input name=msg value="s3cret">
        <input type=hidden name=csrf value=s3cret><input type=FILE name=doc><input type=password name=pw>
        <select name=kind><option value=s3cret>a</select><textarea name=note>s3cret</textarea>
        <input type=submit value=Send><button>Go</button><button name=act value=s3cret>x</button></form>'''
    assert forms_of(site, html) == [(f"https://{HOST}/save.php", "post", False, [
        ("msg", "text"), ("csrf", "hidden"), ("doc", "file"), ("pw", "password"), ("kind", "select"),
        ("note", "textarea"), ("act", "button")])]
    saved = site.core.store.results(site.run.id)[0].data_json
    assert "s3cret" not in saved and "s3cret" not in str(read_audit(site.root))


@pytest.mark.parametrize("attributes, action, method, elsewhere", [
    ("", f"https://{HOST}/", "get", False), ("action=''", f"https://{HOST}/", "get", False),
    ("action=sub/x method=post", f"https://{HOST}/sub/x", "post", False), ("method=PUT", f"https://{HOST}/", "get", False),
    ("method=dialog", f"https://{HOST}/", "dialog", False), ("action=//b.example.com/x", "https://b.example.com/x", "get", True),
    ("action=https://u:pw@b.example.com/x", "https://b.example.com/x", "get", True),
    (f"action=http://{HOST}/x", f"http://{HOST}/x", "get", False), (f"action=https://{HOST}:8443/x", f"https://{HOST}:8443/x", "get", True),
    ("action=http://[bad", "not a valid address", "get", False), ("action=javascript:void(0)", "a script", "get", False),
    ("action=mailto:me@x.example", "mailto:me@x.example", "get", False),
])
def test_where_a_form_sends_to(site, attributes, action, method, elsewhere):
    assert forms_of(site, f"<form {attributes}><input name=a></form>") == [(action, method, elsewhere, [("a", "text")])]


def test_broken_forms(site):
    # A browser ignores a form that starts inside another one, so the fields belong to the first.
    a, c = forms_of(site, "<input name=outside><form action=/a><input name=x><form action=/b/><input name=y type=nonsense></form>"
                             "<input name=after><form action=/c /><input id=z><input><textarea>")
    assert a[0].endswith("/a") and a[3] == [("x", "text"), ("y", "text")]
    assert c[3] == [("z", "text"), ("", "text"), ("", "textarea")]


def test_form_limits(site):
    got = forms_of(site, "<form>" + "<input name=a>" * 500 + "</form>" + f"<form><input name={'n' * 999}></form>" * 500)
    assert len(got) == 10 and len(got[0][3]) == 30 and len(got[1][3][0][0]) == 256


def test_links_are_kept_with_the_result(site):
    site.pages["/"] = Page(200, '<a href="/b">x</a><a href="/a?t=1">x</a><a href="/admin">x</a><a href="https://b.example.com/x">x</a>', HTML)
    site.pages["/robots.txt"] = Page(200, "User-agent: *\nDisallow: /admin", TEXT)
    assert [x.value for x in site.recon().data.links] == ["/b", "/a", "/admin"]
    assert site.run.known_paths == {"/a", "/b"}
    site.pages["/a"] = Page(200, "".join(f"<a href=/n{i}>x</a>" for i in range(200)), HTML)
    assert len(site.recon(path="/a").data.links) == 50


@pytest.mark.parametrize("html", [
    "<title>Shop<form method=post><input type=hidden name=csrf value=s3cret></form>",
    "<title>Shop <!-- s3cret --></title>", "<title>Shop</titel><textarea>s3cret</textarea>",
    "<title>Shop<input value=s3cret><svg><title>Icon</title></svg>"])
def test_unclosed_title_keeps_no_field_value(site, html):
    site.default = Page(200, html, HTML)
    data = site.recon().data
    assert data.pages[0].title.value == "Shop" and "s3cret" not in data.model_dump_json()


def test_title_with_a_less_than_sign(site):
    site.default = Page(200, "<title>Prices < 5 & more</title>", HTML)
    assert site.recon().data.pages[0].title.value == "Prices < 5 & more"


@pytest.mark.parametrize("action, shown", [
    ("HTTP://evil.example.org/collect", "HTTP://evil.example.org/collect, another site"),
    ("hTTps://evil.example.org/collect", "https://evil.example.org/collect, another site"),
    ("JavaScript:send('s3cret')", "a script"), ("data:text/html,s3cret", "a data: address"),
    ("mailto:me@example.org?body=s3cret", "mailto:me@example.org")])
def test_form_line_names_where_it_goes(site, action, shown):
    site.default = Page(200, f'<form action="{action}" method=post><input name=pw type=password></form>', HTML)
    data = site.recon().data
    assert data.pages[0].forms[0].line() == f"POST to {shown}: pw (password)" and "s3cret" not in data.model_dump_json()


@pytest.mark.parametrize("html", [
    '<form action="/save><input name=csrf value=s3cret><p class="x"><input name=msg></form>',
    '<a href="/save><input name=csrf value=s3cret><p class="x">x</a>',
    '<form action=/save><input name="msg><input name=csrf value=s3cret><p class="></form>',
    '<meta name=generator content="msg><input name=csrf value=s3cret><p class=">'])
def test_unclosed_quote_keeps_no_field_value(site, html):
    site.default = Page(200, html, HTML)
    data = site.recon().data.model_dump_json()
    assert "s3cret" not in data and ("/save" in data or "msg" in data)


# --- Django's error page ---

DEBUG_500 = """<!DOCTYPE html><html><head><meta name="robots" content="NONE,NOARCHIVE"><title>TypeError at /1</title></head>
<body><table><tr><th scope="row">Django Version:</th><td>5.2</td></tr></table>
<form action="https://dpaste.com/" name="pasteform" method="post"><input type="hidden" name="content" value="s3cret">
<input type="submit" value="Share this traceback on a public website"></form></body></html>"""
DEBUG_404 = """<title>Page not found at /x</title><p>You're seeing this error because you have <code>DEBUG = True</code> in
your Django settings file.</p>"""


@pytest.mark.parametrize("status, body, debug", [
    (500, DEBUG_500, "Django"), (404, DEBUG_404.replace("\n", " "), "Django"), (404, DEBUG_404, "Django"),
    (500, "<title>Server Error (500)</title>", None), (200, "<p>Django Version: 5, in your Django settings file</p>", None)])
def test_djangos_error_page_is_recognised(site, status, body, debug):
    """Its form shares the error. It is not a form of the site."""
    site.pages["/"] = Page(status, body + "<form action=/own><input name=q></form>", HTML)
    r = site.recon()
    assert r.data.pages[0].debug == debug and [f.path for f in r.data.pages[0].forms] == ["/own"]
    assert "s3cret" not in r.model_dump_json()


def test_only_the_form_of_that_page_is_left_out(site):
    site.pages["/"] = Page(200, '<form action="https://dpaste.com/" method=post></form>', HTML)
    assert [f.action.value for f in site.recon().data.pages[0].forms] == ["https://dpaste.com/"]
