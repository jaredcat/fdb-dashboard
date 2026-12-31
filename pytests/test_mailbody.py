"""Checks of how email bodies are shaped for reading."""

import email
import email.policy
import json
import unittest
from email.message import EmailMessage
from typing import Any
from unittest import mock

from fdb_dashboard import actions, mailbody

SITE = "https://broker.example.com"


def para(*children: Any) -> dict[str, Any]:
    return {"tag": "p", "children": list(children)}


def link(label: Any, href: str = SITE) -> dict[str, Any]:
    return {"tag": "a", "href": href, "children": [label]}


def html(source: str) -> list[dict[str, Any]]:
    return mailbody.from_html(source)[0]


def tags(blocks: list[dict[str, Any]]) -> list[str]:
    return [block["tag"] for block in blocks]


BR = {"tag": "br"}


class Html(unittest.TestCase):
    def test_layout_whitespace_collapses(self) -> None:
        source = f"""
        <table><tbody>
          <tr><td height="15">&nbsp;</td></tr>
          <tr><td width="30"></td><td>
              <table><tr><td><a href="{SITE}">Broker
              </a></td></tr></table>
Hi,<br /><br />We are done.<br><br>
Regards, <br>Support
              <table><tr><td>
                  <a href="{SITE}/help">Help
 Center</a> &nbsp;|&nbsp; <a href="{SITE}/faq">
 FAQ</a>.
              </td></tr></table>
          </td></tr>
        </tbody></table>"""
        self.assertEqual(
            html(source),
            [
                para(link("Broker")),
                para("Hi,"),
                para("We are done."),
                para("Regards,", BR, "Support"),
                para(link("Help Center", SITE + "/help"), " | ", link("FAQ", SITE + "/faq"), "."),
            ],
        )

    def test_drops_active_and_hidden_content(self) -> None:
        source = """<html><head><title>T</title><style>p{}</style><meta charset=utf-8></head>
        <body><script>alert(1)</script><svg><svg></svg><text>x</text></svg><svg/>
        <div style="display:none">preview</div><span aria-hidden="true">id</span>
        <div style="mso-hide:all">m</div><div style="opacity:0">o</div>
        <div style="max-height:0;overflow:hidden">c</div><img src="https://t.example/p.gif">
        <p onclick="x()">Hello <a href="javascript:alert(1)">there</a></p>
        <a href="http://[bad">bad</a></body></html>"""
        self.assertEqual(html(source), [para("Hello there"), para("bad")])
        self.assertEqual(
            html("<p>Hello</p><script>alert(1)<p>World</p>"), [para("Hello"), para("World")]
        )
        self.assertEqual(html("<p>Hello</p><style>p{}<p>World</p>"), [para("Hello"), para("World")])
        self.assertEqual(
            html("<p>Hello</p><svg><text>x</text><p>World</p>"), [para("Hello"), para("World")]
        )

    def test_fully_hidden_email_still_shows(self) -> None:
        self.assertEqual(html('<div style="display:none">Only</div>'), [para("Only")])

    def test_unclosed_markup(self) -> None:
        self.assertEqual(html("<head><meta charset=x>Body"), [para("Body")])
        self.assertEqual(
            html("<p>One<p>Two</p>Three</p></br>Four"),
            [para("One"), para("Two"), para("Three", BR, "Four")],
        )
        self.assertEqual(tags(html("<ul><li>a<li>b</ul>")), ["ul"])
        self.assertEqual(len(html("<ul><li>a<li>b</ul>")[0]["children"]), 2)
        self.assertEqual(
            mailbody.plain(html("<table><tr><td>a<td>b<tr><td>c</table>")), "a · b\n\nc"
        )
        self.assertEqual(html("<div>Hello</div><div>World</div>"), [para("Hello"), para("World")])

    def test_deep_nesting(self) -> None:
        self.assertEqual(html("<div>" * 5000 + "deep"), [para("deep")])
        self.assertIn("deep", mailbody.plain(html("<blockquote>" * 50 + "deep")))

    def test_structure(self) -> None:
        blocks = html(
            "<hr><h1>Title</h1><p><b>Bold</b> <i>it</i> <b style='font-weight:normal'>plain</b>"
            " <span style='font-weight:700'>heavy</span> <span style='font-style:italic'>slant</span>"
            " <b> </b></p><hr><hr><ol><li>one<ul><li>two</li></ul><ul><li>three</li></ul>"
            "<li hidden>no</li>loose</ol><pre>a\r\n  b<br>c</pre><pre> </pre><hr>"
        )
        self.assertEqual(tags(blocks), ["h", "p", "hr", "ol", "pre"])
        self.assertEqual(
            blocks[1],
            para(
                {"tag": "strong", "children": ["Bold"]},
                " ",
                {"tag": "em", "children": ["it"]},
                " plain ",
                {"tag": "strong", "children": ["heavy"]},
                " ",
                {"tag": "em", "children": ["slant"]},
            ),
        )
        self.assertEqual(len(blocks[3]["children"]), 2)
        self.assertEqual(blocks[4]["children"], ["a\n  b\nc"])
        self.assertIn("1. one", mailbody.plain(blocks))

    def test_spacing(self) -> None:
        self.assertEqual(
            html(
                '<p class="MsoNormal">a</p><p class="MsoNormal"><o:p>&nbsp;</o:p></p><p class="MsoNormal">b</p><p class="MsoNormal">c</p>'
            ),
            [para("a"), para("b", BR, "c")],
        )
        self.assertEqual(
            html('<div style="margin:0 0 8pt">a</div><div>b</div>'), [para("a"), para("b")]
        )
        self.assertEqual(
            html("<html><body>a\nb\n\nc</body></html>"), [para("a", BR, "b"), para("c")]
        )
        self.assertEqual(html('<div style="white-space:pre-wrap">a\nb</div>'), [para("a", BR, "b")])

    def test_tables(self) -> None:
        data = html(
            "<table><tr><td>ID</td><td>1</td></tr><tr><td>Status</td><td>Done</td></tr></table>"
        )
        self.assertEqual(tags(data), ["table"])
        self.assertEqual(mailbody.plain(data), "ID | 1\nStatus | Done")
        headed = html(
            "<table><thead><tr><th colspan=2>All</th></tr><tr><th>a</th><th>b</th></tr></thead></table>"
        )
        self.assertEqual(headed[0]["children"][0]["children"][0]["span"], 2)
        mixed = html(
            "<table><tr><td colspan=2>All</td><td>x</td></tr><tr><td>a</td><td>b</td><td>c</td></tr></table>"
        )
        self.assertEqual(mixed[0]["children"][0]["children"][0]["span"], 2)
        menu = "".join(
            f'<tr><td><a href="{SITE}">a</a></td><td><a href="{SITE}">b</a></td></tr>' for _ in "12"
        )
        self.assertEqual(tags(html(f"<table>{menu}</table>")), ["p", "p"])
        row = html('<table role="presentation"><tr><td>Sent by:</td><td>me</td></tr></table>')
        self.assertEqual(row, [para("Sent by: me")])
        long = "word " * 40
        stacked = html(
            f'<table role="presentation"><tr><td>{long}</td><td>x</td></tr><tr><td>y</td></tr></table>'
        )
        self.assertEqual(len(stacked), 2)
        stray = html(
            "<table><caption>Cap</caption>stray<tr><td hidden>no</td></tr><tr hidden><td>no</td></tr><tr>odd</tr></table>"
        )
        self.assertNotIn("no", mailbody.plain(stray))

    def test_links(self) -> None:
        long = SITE + "/" + "a" * 100
        blocks = html(f'<p><a href="{long}"><u>{long}</u></a></p>')
        self.assertLess(len(mailbody.plain(blocks)), 80)
        self.assertEqual(mailbody.plain(blocks, urls=True), long)
        self.assertEqual(
            mailbody.plain(html(f'<a href="{SITE}">Go</a>'), urls=True), f"Go ({SITE})"
        )
        spoof = html(f'<a href="{SITE}">https://bank.example.org/login</a>')[0]["children"][0]
        self.assertEqual(spoof["host"], "broker.example.com")
        same = html(f'<a href="{SITE}/x">www.example.com</a>')[0]["children"][0]
        self.assertEqual(same["host"], "broker.example.com")
        self.assertNotIn(
            "host", html(f'<a href="{SITE}">www.broker.example.com</a>')[0]["children"][0]
        )
        self.assertNotIn("host", html(f'<a href="{SITE}">Other.org</a>')[0]["children"][0])
        self.assertEqual(
            html('<a href="//broker.example.com"><img alt="Logo"></a>'), [para(link("Logo"))]
        )
        self.assertEqual(html('<p><img alt="Company logo"></p>'), [para("Company logo")])
        self.assertEqual(
            html(
                f'<p>Click <a href="{SITE}"><img src="https://broker.example.com/btn.png"></a></p>'
            ),
            [para("Click ", link(SITE))],
        )
        self.assertEqual(html(f'<p>a<a href="{SITE}"> </a>b</p>'), [para("a b")])

    def test_quotes(self) -> None:
        gmail = '<div>Thanks</div><div class="gmail_quote"><div>On Mon, Jan 5, 2026 at 9:00 AM A wrote:</div><blockquote>Old</blockquote></div>'
        self.assertEqual(tags(html(gmail)), ["p", "folded"])
        self.assertEqual(
            html("<p>New</p><blockquote>Old</blockquote>")[1],
            {"tag": "folded", "children": [para("Old")]},
        )
        outlook = '<div>New</div><hr><div id="divRplyFwdMsg"><b>From:</b> A</div><div>Old</div>'
        self.assertEqual(tags(html(outlook)), ["p", "folded"])
        desktop = '<p>New</p><div style="border-top:solid #E1E1E1 1.0pt"><p><b>From:</b> A<br><b>Sent:</b> B<br><b>Subject:</b> C</p></div><p>Old</p>'
        self.assertEqual(tags(html(desktop)), ["p", "folded"])
        self.assertEqual(tags(html("<blockquote>Only</blockquote>")), ["quote"])
        inline = html("New<br>On Mon, Jan 5, 2026 A wrote:<br>Old")
        self.assertEqual(inline[0], para("New"))
        self.assertEqual(tags(inline), ["p", "folded"])

    def test_limits(self) -> None:
        with mock.patch.object(mailbody, "LIMIT", 10):
            blocks, _, cut = mailbody.from_html("<p>" + "x" * 20 + "</p><p>more</p>")
            self.assertTrue(cut)
            self.assertEqual(mailbody.plain(blocks), "x" * 10)
        with mock.patch("html.parser.HTMLParser.feed", side_effect=AssertionError):
            self.assertEqual(mailbody.from_html("<p>x</p>"), ([], [], False))


class Text(unittest.TestCase):
    def test_reflow(self) -> None:
        wrapped = (
            "Hello there.\n"
            "We currently do not hold any information associated with the\n"
            "applicable identifiers you have provided. For reference, we do\n"
            "have our own dedicated portal for opt-out requests."
        )
        text = mailbody.plain(mailbody.from_text(wrapped))
        self.assertEqual(text.count("\n"), 1)
        self.assertEqual(mailbody.plain(mailbody.from_text("Regards,\nTeam")), "Regards,\nTeam")
        long = "This sentence goes on for a while. " * 5
        self.assertEqual(len(mailbody.from_text(f"Hi\n{long}\nBye")), 3)

    def test_links(self) -> None:
        self.assertEqual(mailbody.from_text(f"See <{SITE}>."), [para("See ", link(SITE), ".")])
        self.assertEqual(mailbody.from_text(f"here<{SITE}>"), [para("here (", link(SITE), ")")])
        self.assertEqual(mailbody.from_text(f"[Form]({SITE})"), [para(link("Form"))])
        self.assertEqual(mailbody.from_text(f"[Form]\n{SITE}"), [para(link("Form"))])
        self.assertEqual(mailbody.from_text(f"{SITE} ({SITE}/)"), [para(link(SITE))])
        self.assertEqual(
            len(mailbody.find_urls(mailbody.plain(mailbody.from_text(f"{SITE} ({SITE}/b)"), True))),
            2,
        )
        self.assertEqual(
            mailbody.from_text("www.example.com"),
            [para(link("www.example.com", "https://www.example.com"))],
        )
        self.assertEqual(
            mailbody.from_text("a@example.com (mailto:a@example.com)"), [para("a@example.com")]
        )
        self.assertEqual(mailbody.find_urls(f"({SITE}/a_(b))."), [f"{SITE}/a_(b)"])
        self.assertEqual(mailbody.find_urls("http://[x"), [])

    def test_blocks(self) -> None:
        self.assertEqual(
            tags(mailbody.from_text("a\n-----\n-----\n- b\n- c\n\n1. d\n2. e")),
            ["p", "hr", "ul", "ol"],
        )
        self.assertEqual(tags(mailbody.from_text("3. d\n4. e")), ["p"])
        quoted = mailbody.from_text("New\n\n> old\n\n> older")
        self.assertEqual(tags(quoted), ["p", "folded"])
        self.assertEqual(len(quoted[1]["children"]), 2)
        self.assertEqual(
            tags(mailbody.from_text("New\n\nOn Mon, Jan 5, 2026 Someone\nwrote:\n\nOld")),
            ["p", "folded"],
        )
        self.assertEqual(
            tags(mailbody.from_text("New\n\n-----Original Message-----\nOld")), ["p", "folded"]
        )
        self.assertEqual(
            tags(mailbody.from_text("New\n\nFrom: A\nSent: B\nSubject: C")), ["p", "folded"]
        )
        marked = mailbody.from_text("New\n\nOn Mon, Jan 5, 2026 Someone wrote:\n> Please delete")
        self.assertEqual(tags(marked), ["p", "folded"])
        self.assertEqual(
            mailbody.plain(marked[1]["children"]),
            "On Mon, Jan 5, 2026 Someone wrote:\nPlease delete",
        )


class Build(unittest.TestCase):
    def test_prefers_html(self) -> None:
        body = mailbody.build(
            f"Please confirm <{SITE}> [https://img.example.com/a.png] {SITE}/only",
            f'<p>Please confirm <a href="{SITE}">here</a> and read this <a href="{SITE}/img"><img></a></p>',
        )
        self.assertEqual(body.body_links, [f"{SITE}/only"])
        self.assertEqual(body.text_links, [f"{SITE}/img"])
        self.assertIn(f"{SITE}/img", mailbody.plain(body.blocks))

    def test_falls_back_to_text(self) -> None:
        body = mailbody.build("A long and useful message " * 5, "<p>View online</p>")
        self.assertIn("useful", mailbody.plain(body.blocks))
        self.assertEqual(mailbody.build("", "").blocks, [])

    def test_content(self) -> None:
        message = EmailMessage()
        self.assertEqual(actions._email_content(message, False)["email_body"], [])  # pyright: ignore[reportPrivateUsage]
        message.set_content("x" * 50)
        with mock.patch.object(mailbody, "LIMIT", 10):
            content = actions._email_content(message, True)  # pyright: ignore[reportPrivateUsage]
        self.assertIn("Gmail", content["email_text"])
        self.assertIn("Gmail", json.dumps(content["email_body"]))

    def test_sent_at(self) -> None:
        for value, expected in (("Thu, 01 Jan 1970 01:00:00 +0000", 3600), ("nonsense", 0)):
            raw = f"Date: {value}\r\n\r\nx".encode()
            message = email.message_from_bytes(raw, policy=email.policy.default)
            self.assertEqual(actions._sent_at(message), expected)  # pyright: ignore[reportPrivateUsage]

    def test_html_only(self) -> None:
        body = mailbody.build("", f'<p><a href="{SITE}">Go</a></p>')
        self.assertEqual(body.text, f"Go ({SITE})")
        self.assertEqual(body.text_links, [])
