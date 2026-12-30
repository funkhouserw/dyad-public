#!/usr/bin/env python3
"""Builds the hosted legal pages (legal/*.html) from PRIVACY.md and TERMS.md.

Also builds the support page from SUPPORT.md. Hosted at https://corporateshill.com/dyadkeyboard/privacy,
/terms and /support. Run after editing any of the Markdown files, then upload the HTML files.
"""
import html
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = """body{margin:0;background:#0b0d14;color:#e2e8f0;font:17px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:720px;margin:0 auto;padding:48px 22px 80px}
h1{font-size:32px;line-height:1.2;margin:0 0 6px;color:#f8fafc}
h2{font-size:21px;margin:40px 0 10px;color:#f8fafc}
p,li{color:#cbd5e1}ul{padding-left:22px}li{margin:8px 0}
.date{color:#94a3b8;margin:0 0 28px}strong{color:#f8fafc}a{color:#22d3ee}
.brand{display:flex;align-items:center;gap:8px;font-weight:700;color:#f8fafc;margin-bottom:36px}
.dot{width:12px;height:12px;border-radius:50%;display:inline-block}
@media(prefers-color-scheme:light){body{background:#f8fafc;color:#1e293b}h1,h2,strong,.brand{color:#0f172a}p,li{color:#334155}.date{color:#64748b}a{color:#0e7490}}"""


def inline(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(text, quote=False))


def convert(md: str, description: str, other_href: str, other_label: str) -> str:
    out, title = [], ""
    for block in md.strip().split("\n\n"):
        lines = block.split("\n")
        if lines[0].startswith("# "):
            title = lines[0][2:]
            out.append(f"<h1>{inline(title)}</h1>")
        elif lines[0].startswith("## "):
            out.append(f"<h2>{inline(lines[0][3:])}</h2>")
        elif lines[0].startswith("- "):
            out.append("<ul>\n" + "\n".join(f"  <li>{inline(l[2:])}</li>" for l in lines) + "\n</ul>")
        elif lines[0].startswith("Last updated"):
            out.append(f'<p class="date">{inline(block)}</p>')
        else:
            out.append(f"<p>{inline(' '.join(lines))}</p>")
    body = "\n".join(out)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
<style>
{CSS}
</style>
</head>
<body>
<main>
<div class="brand"><span class="dot" style="background:#22d3ee"></span><span class="dot" style="background:#f59e0b"></span><span>DyadKeyboard</span></div>
{body}
<p style="margin-top:48px"><a href="{other_href}">{other_label}</a></p>
</main>
</body>
</html>
"""


def main() -> None:
    base = "https://corporateshill.com/dyadkeyboard"
    privacy = convert(
        (ROOT / "PRIVACY.md").read_text(),
        "DyadKeyboard collects no data, has no network access, and keeps everything on your device.",
        f"{base}/terms",
        "Terms of Use",
    )
    terms = convert(
        (ROOT / "TERMS.md").read_text(),
        "Terms of use for the DyadKeyboard app and keyboard.",
        f"{base}/privacy",
        "Privacy Policy",
    ).replace(
        "DyadKeyboard Privacy Policy.</p>",
        f'<a href="{base}/privacy">DyadKeyboard Privacy Policy</a>.</p>',
    )
    support = convert(
        (ROOT / "SUPPORT.md").read_text(),
        "Help and contact details for the DyadKeyboard app and keyboard.",
        f"{base}/privacy",
        "Privacy Policy",
    ).replace(
        "<strong>help@corporateshill.com</strong>",
        '<a href="mailto:help@corporateshill.com"><strong>help@corporateshill.com</strong></a>',
    ).replace(
        "See the Privacy Policy and Terms of Use.",
        f'See the <a href="{base}/privacy">Privacy Policy</a> and <a href="{base}/terms">Terms of Use</a>.',
    )
    (ROOT / "legal").mkdir(exist_ok=True)
    (ROOT / "legal/dyad-support.html").write_text(support)
    (ROOT / "legal/dyad-privacy.html").write_text(privacy)
    (ROOT / "legal/dyad-terms.html").write_text(terms)


if __name__ == "__main__":
    main()
