import json
from datetime import timedelta

import pytest

from conftest import read_audit
from fakes import NOW
from taoyan.scope.models import Reason
from taoyan.tools.run import open_core
from web_server import Page, redirect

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
    assert site.run.known_paths == set()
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
