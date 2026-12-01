"""The HTML packet: the page a human reviewer actually reads.

`review_html.render(review)` is the only place the markup lives. Everything it
needs is on the Review — no files, no subprocesses, no network.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from review_formats import Review


def _unified(old_text: str, new_text: str, context: int = 3) -> list[tuple[str, int, int, str]]:
    from review_formats import unified

    return unified(old_text, new_text, "")


def _diff_row(kind: str, old_no: int, new_no: int, text: str, anchored: dict[int, str]) -> str:
    cls = {"+": "add", "-": "del", " ": "ctx"}[kind]
    row = (
        f"<tr class='{cls}'><td class='no'>{old_no or ''}</td><td class='no'>{new_no or ''}</td>"
        f"<td class='sign'>{kind if kind != ' ' else ''}</td><td class='code'>{html.escape(text) or '&nbsp;'}</td></tr>"
    )
    note = anchored.pop(new_no, "") if new_no else ""
    return row + (f"<tr class='cmt'><td colspan='4'>{note}</td></tr>" if note else "")


_TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
 :root{{--ink:#14140f;--paper:#f6f5f1;--dim:#6c6c63;--line:#d9d7cf;--add:#e6f4ea;--del:#fbe9e7;--warm:#b4552b;--ok:#1a7f37;--bad:#c0392b}}
 *{{box-sizing:border-box;margin:0;padding:0}}
 body{{background:var(--paper);color:var(--ink);font:14px/1.5 -apple-system,Inter,sans-serif}}
 .wrap{{max-width:1120px;margin:0 auto;padding:28px 24px 80px}}
 .head{{display:flex;justify-content:space-between;align-items:baseline;gap:16px;border-bottom:1px solid var(--line);padding-bottom:14px}}
 .head h1{{font-size:19px;font-weight:500;letter-spacing:-.01em}}
 .head .b{{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:12px;color:var(--dim)}}
 .pill{{display:inline-block;padding:2px 9px;border-radius:100px;font-size:11px;letter-spacing:.06em;text-transform:uppercase}}
 .pill.bad{{background:#fdecea;color:var(--bad);border:1px solid #f5c6c0}}
 .pill.ok{{background:#e7f4ea;color:var(--ok);border:1px solid #bfe2c9}}
 .panel{{border:1px solid var(--line);background:#fff;margin-top:18px}}
 .panel h2{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);padding:11px 14px;border-bottom:1px solid var(--line);font-weight:500;display:flex;justify-content:space-between}}
 .panel ul{{list-style:none}}
 .panel li{{padding:9px 14px;border-bottom:1px solid #efeee8;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}}
 .panel li:last-child{{border-bottom:0}}
 .panel li.ok{{color:var(--ok)}}
 code{{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:11.5px;color:#4a4a42}}
 .panel li .l{{color:var(--dim);font-size:11.5px}}
 .panel li .m{{color:#3a3a33}}
 .ck{{font-size:10px;letter-spacing:.08em;text-transform:uppercase;padding:1px 6px;border:1px solid var(--line);color:#55554c}}
 .ck.added{{border-color:#bfe2c9;color:var(--ok)}}
 .ck.removed{{border-color:#f5c6c0;color:var(--bad)}}
 .diff{{border:1px solid var(--line);background:#fff;margin-top:18px;overflow:auto}}
 table.d{{border-collapse:collapse;width:100%;font-family:"JetBrains Mono",monospace;font-size:12px}}
 table.d td{{padding:1px 8px;vertical-align:top;white-space:pre}}
 td.no{{color:#a5a49a;text-align:right;width:36px;user-select:none;border-right:1px solid #efeee8}}
 td.sign{{width:14px;color:#8a8a80}}
 tr.add td{{background:var(--add)}}
 tr.del td{{background:var(--del)}}
 td.code{{white-space:pre-wrap}}
 tr.cmt td{{background:#fbfbf9;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:0}}
 tr.cmt .inline{{padding:11px 14px}}
 .cwrap{{border:1px solid var(--line);background:#fbfbf9;margin-top:18px;padding:0}}
 .inline{{padding:12px 14px;border-bottom:1px solid var(--line)}}
 .inline:last-child{{border-bottom:0}}
 .who{{display:flex;gap:8px;align-items:center;font-size:12px;color:var(--dim);margin-bottom:6px}}
 .av{{width:16px;height:16px;background:var(--ink);border-radius:3px;display:inline-block}}
 .bot{{border:1px solid var(--line);border-radius:3px;padding:0 5px;font-size:10px;text-transform:uppercase;letter-spacing:.08em}}
 .ln{{margin-left:auto;font-family:"JetBrains Mono",monospace;font-size:11px}}
 .fmsg{{font-size:13px;color:#3a3a33;padding:3px 0}}
 .boards{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:18px}}
 .boards figure{{border:1px solid var(--line);background:#fff}}
 .boards figcaption{{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);padding:8px 10px;border-bottom:1px solid var(--line)}}
 .boards .frame{{position:relative;overflow:hidden;height:520px;background:#f4f3ee}}
 .boards iframe{{width:100%;height:520px;border:0;display:block}}
 .review{{border:1px solid var(--line);background:#fff;margin-top:18px}}
 .review .who{{padding:11px 14px;border-bottom:1px solid var(--line);margin:0}}
 .review p{{padding:12px 14px;font-size:13px;color:#3a3a33;max-width:74ch}}
 .foot{{margin-top:18px;font-size:11.5px;color:var(--dim)}}
 .rules{{list-style:none;margin-top:8px}}
 .rules li{{display:flex;gap:10px;padding:3px 0}}
 .rules code{{flex:0 0 auto;color:var(--ink)}}
 @media(max-width:860px){{.boards{{grid-template-columns:1fr}}}}
</style></head><body><div class="wrap">
 <div class="head">
  <h1>{title} <span class="pill {state_cls}">{state}</span></h1>
  <span class="b">{branch} · {file} · {profile}</span>
 </div>

 <div class="panel">
  <h2><span>Checks · moodreview check --profile</span><span>{n_findings} findings</span></h2>
  <ul>{findings}</ul>
 </div>

 <div class="panel">
  <h2><span>What changed, in design terms</span><span>{summary}</span></h2>
  <ul>{changes}</ul>
 </div>

 <div class="diff"><table class="d">{diff}</table></div>

 {body_section}

 <div class="boards">
  <figure><figcaption>Before · main</figcaption><div class="frame"><iframe srcdoc="{old_board}"></iframe></div></figure>
  <figure><figcaption>After · {branch}</figcaption><div class="frame"><iframe srcdoc="{new_board}"></iframe></div></figure>
 </div>

 <div class="review">
 <div class="who"><span class="av"></span> moodreview <span class="bot">bot</span>
  <span class="ln"><span class="pill {state_cls}">{review_state}</span></span></div>
 <p>{review_text}</p>
 </div>

 <div class="foot">Profile rules applied:<ul class="rules">{rules_html}</ul></div>
</div></body></html>
"""

def render(review: "Review") -> str:
    """Fill the template from a Review. Pure string work, no I/O."""
    findings = review.findings
    check_rows = "".join(
        f"<li><code>{html.escape(f.rule)}</code><span class='l'>{html.escape(review.file)}:{f.line}</span>"
        f"<span class='m'>{html.escape(f.message)}</span></li>"
        for f in findings
    ) or "<li class='ok'>No findings. Every rule in the profile holds.</li>"

    change_rows = "".join(
        f"<li><span class='ck {c.kind}'>{c.kind}</span><code>{html.escape(c.ref_id)}</code>"
        f"<span class='m'>{html.escape(c.detail)}</span></li>"
        for c in review.diff.changes + review.diff.brief
    ) or "<li class='ok'>No structural change.</li>"

    body_html = ""
    body = [f for f in findings if f.line == 0]
    if body:
        body_html = (
            "<div class='inline'><div class='who'><span class='av'></span> moodreview <span class='bot'>bot</span>"
            "<span class='ln'>review</span></div>"
            + "".join(f"<div class='fmsg'><code>{html.escape(f.rule)}</code> {html.escape(f.message)}</div>" for f in body)
            + "</div>"
        )

    anchored: dict[int, str] = {}
    for f in findings:
        if not f.line:
            continue
        anchored.setdefault(f.line, "")
        anchored[f.line] += f"<div class='fmsg'><code>{html.escape(f.rule)}</code> · {html.escape(f.message)}</div>"
    for line_no, text in list(anchored.items()):
        anchored[line_no] = (
            "<div class='inline'><div class='who'><span class='av'></span> moodreview <span class='bot'>bot</span>"
            f"<span class='ln'>{html.escape(review.file)}:{line_no}</span></div>{text}</div>"
        )

    rows = _unified(review.old_text, review.new_text)
    review_state = "Approved" if review.clean else "Changes requested"
    return _TEMPLATE.format(
        review_state=html.escape(review_state),
        review_text=html.escape(review.review_text),
        title=html.escape(review.title),
        branch=html.escape(review.branch),
        file=html.escape(review.file),
        profile=html.escape(Path(review.profile).name),
        state=review.check_state,
        state_cls="ok" if review.clean else "bad",
        n_findings=len(findings),
        findings=check_rows,
        changes=change_rows,
        summary=html.escape(review.summary),
        diff="".join(_diff_row(k, o, n, t, anchored) for k, o, n, t in rows),
        body_section=f"<div class='cwrap'>{body_html}</div>" if body_html else "",
        old_board=html.escape(review.old_html, quote=True),
        new_board=html.escape(review.new_html, quote=True),
        rules_html="".join(
            f"<li><code>{html.escape(r.describe())}</code><span class='m'>{html.escape(r.reason)}</span></li>"
            for r in review.rules
        ),
    )
