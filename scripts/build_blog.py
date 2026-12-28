#!/usr/bin/env python3
"""
Static Blog Generator for fariddanang.my.id
Reads Markdown posts in posts/*.md (managed via Pages CMS or GitHub) and automatically:
  1. Generates blog/<slug>.html using the exact dark glassy theme + full SEO metadata
  2. Updates the blog card grid in blog.html (newest first)
  3. Updates sitemap.xml with all published blog post URLs
Zero third-party dependencies — uses Python 3 standard library only.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
POSTS_DIR = ROOT / "posts"
BLOG_DIR = ROOT / "blog"
BLOG_INDEX_PATH = ROOT / "blog.html"
SITEMAP_PATH = ROOT / "sitemap.xml"
SITEMAP_ALT_PATH = ROOT / "sitemap-pages.xml"
SITEMAP_TXT_PATH = ROOT / "sitemap.txt"
SITE_URL = "https://fariddanang.my.id"
DEFAULT_OG_IMAGE = f"{SITE_URL}/assets/img/hero-bg.webp"


def slugify(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9\s-]", "", value)
    value = re.sub(r"[\s_-]+", "-", value).strip("-")
    return value or "untitled-post"


def parse_frontmatter(raw: str) -> tuple[dict[str, Any], str]:
    """Parse standard YAML front matter (including quoted strings, booleans, dates, and block scalars)."""
    raw = raw.lstrip("\ufeff")
    if not raw.startswith("---"):
        return {}, raw.strip()

    lines = raw.splitlines()
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return {}, raw.strip()

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()

    meta: dict[str, Any] = {}
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not m:
            i += 1
            continue
        key, val = m.group(1).strip(), m.group(2).strip()

        # Handle YAML multiline scalars (> / >-, | / |-)
        if val in (">", ">-", "|", "|-"):
            fold = val.startswith(">")
            block: list[str] = []
            i += 1
            while i < len(fm_lines) and (fm_lines[i].startswith(" ") or fm_lines[i].startswith("\t") or fm_lines[i].strip() == ""):
                block.append(fm_lines[i].strip())
                i += 1
            meta[key] = (" ".join(b for b in block if b) if fold else "\n".join(block)).strip()
            continue

        # Strip matching quotes
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            quote = val[0]
            val = val[1:-1]
            if quote == '"':
                val = val.replace('\\"', '"').replace("\\n", "\n")
            else:
                val = val.replace("''", "'")
            meta[key] = val
        elif val.lower() in ("true", "false"):
            meta[key] = val.lower() == "true"
        elif val.lower() in ("null", "~", ""):
            meta[key] = ""
        else:
            meta[key] = val
        i += 1

    return meta, body


def parse_date(value: Any) -> dt.date:
    s = str(value or "").strip()
    # Handle ISO dates with optional time (e.g., 2025-10-28 or 2025-10-28T10:00:00Z)
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return dt.date.today()


def format_display_date(d: dt.date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def normalize_image_paths(img: str) -> tuple[str, str, str]:
    """Return (root_rel_src, blog_rel_src, absolute_og_url) for a cover image."""
    img = (img or "").strip()
    if not img:
        return "", "", DEFAULT_OG_IMAGE
    if img.startswith(("http://", "https://")):
        return img, img, img
    clean = img.lstrip("/")
    if clean.startswith("../"):
        clean = clean[3:]
    return clean, f"../{clean}", f"{SITE_URL}/{clean}"


def strip_markdown(md: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " ", md)
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[#*_`>~]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def make_excerpt(md: str, custom_excerpt: str, max_len: int = 155) -> str:
    if custom_excerpt and custom_excerpt.strip():
        return custom_excerpt.strip()
    plain = strip_markdown(md)
    if len(plain) <= max_len:
        return plain
    cut = plain[:max_len].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{cut}..."


def render_inline(text: str) -> str:
    """Convert inline Markdown formatting (links, images, bold, italic, strikethrough, inline code) to HTML."""
    placeholders: dict[str, str] = {}

    def stash(html_snippet: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders[key] = html_snippet
        return key

    # Inline code first so contents aren't formatted
    def repl_code(m: re.Match[str]) -> str:
        code = html.escape(m.group(1))
        return stash(f'<code class="bg-white/10 text-[#34b7a7] px-1.5 py-0.5 rounded text-sm">{code}</code>')

    text = re.sub(r"`([^`]+)`", repl_code, text)

    # Inline images ![alt](url)
    def repl_img(m: re.Match[str]) -> str:
        alt = html.escape(m.group(1).strip(), quote=True)
        src = m.group(2).strip()
        if not src.startswith(("http://", "https://", "../")):
            src = f"../{src.lstrip('/')}"
        return stash(
            f'<img src="{html.escape(src, quote=True)}" alt="{alt}" class="w-full rounded-lg my-4 object-cover" loading="lazy">'
        )

    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl_img, text)

    # Inline links [label](url)
    def repl_link(m: re.Match[str]) -> str:
        label = html.escape(m.group(1))
        href = m.group(2).strip()
        external = href.startswith(("http://", "https://"))
        extra = ' target="_blank" rel="noopener noreferrer"' if external else ""
        return stash(
            f'<a href="{html.escape(href, quote=True)}"{extra} class="text-[#34b7a7] underline underline-offset-4 hover:text-[#2aa69a] transition duration-200">{label}</a>'
        )

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", repl_link, text)

    # Escape remaining HTML characters
    text = html.escape(text)

    # Bold+Italic, Bold, Italic, Strikethrough (only match ~~text~~ with non-space edges)
    text = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__(.+?)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"<em>\1</em>", text)
    text = re.sub(r"~~(?!\s)(.+?)(?<!\s)~~", r"<del>\1</del>", text)

    for key, snippet in placeholders.items():
        text = text.replace(key, snippet)
    return text


def markdown_to_html(md: str) -> str:
    """Convert Markdown body into cleanly styled HTML blocks matching the site's dark glassy design."""
    lines = md.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing ```
            code_html = html.escape("\n".join(code_lines))
            out.append(
                f'<pre class="bg-black/40 border border-white/10 rounded-lg p-4 overflow-x-auto text-sm text-white/90"><code>{code_html}</code></pre>'
            )
            continue

        # Horizontal rule
        if re.match(r"^(?:---+|\*\*\*+|___+)$", stripped):
            out.append('<hr class="border-white/10 my-6">')
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            level = min(max(len(hm.group(1)), 2), 4)
            content = render_inline(hm.group(2).strip())
            if level == 2:
                out.append(f'<h2 class="font-poppins text-xl sm:text-2xl font-bold text-white pt-2">{content}</h2>')
            elif level == 3:
                out.append(f'<h3 class="font-poppins text-lg sm:text-xl font-semibold text-white pt-1">{content}</h3>')
            else:
                out.append(f'<h4 class="font-poppins text-base sm:text-lg font-semibold text-[#34b7a7]">{content}</h4>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            quote_html = "<br>".join(render_inline(q) for q in quote_lines)
            out.append(
                f'<blockquote class="border-l-2 border-[#34b7a7] pl-4 italic text-white/75">{quote_html}</blockquote>'
            )
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^[-*+]\s+", lines[i].strip()):
                items.append(render_inline(re.sub(r"^[-*+]\s+", "", lines[i].strip())))
                i += 1
            li_html = "\n".join(f"                            <li>{item}</li>" for item in items)
            out.append(f'<ul class="list-disc pl-6 space-y-2">\n{li_html}\n                        </ul>')
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                items.append(render_inline(re.sub(r"^\d+\.\s+", "", lines[i].strip())))
                i += 1
            li_html = "\n".join(f"                            <li>{item}</li>" for item in items)
            out.append(f'<ol class="list-decimal pl-6 space-y-2">\n{li_html}\n                        </ol>')
            continue

        # Paragraph (collect consecutive non-blank, non-block lines)
        para_lines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith("```")
                or cur.startswith(">")
                or re.match(r"^#{1,4}\s+", cur)
                or re.match(r"^[-*+]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
                or re.match(r"^(?:---+|\*\*\*+|___+)$", cur)
            ):
                break
            para_lines.append(cur)
            i += 1
        para_text = " ".join(para_lines)
        out.append(f"<p>{render_inline(para_text)}</p>")

    return "\n                        ".join(out)


def render_article_html(post: dict[str, Any]) -> str:
    title_esc = html.escape(post["title"])
    desc_esc = html.escape(post["description"], quote=True)
    og_image_esc = html.escape(post["og_image"], quote=True)
    canonical_esc = html.escape(post["canonical"], quote=True)
    alt_esc = html.escape(post["image_alt"], quote=True)

    schema = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": post["title"],
        "description": post["description"],
        "image": post["og_image"],
        "datePublished": post["date_iso"],
        "dateModified": post["date_modified"],
        "author": {"@type": "Person", "name": "Farid Danang", "url": f"{SITE_URL}/"},
        "mainEntityOfPage": post["canonical"],
    }
    schema_json = json.dumps(schema, indent=2, ensure_ascii=False)

    cover_block = ""
    if post["blog_img_src"]:
        cover_block = f"""
                    <div class="mb-6 rounded-lg overflow-hidden aspect-video">
                        <img src="{html.escape(post['blog_img_src'], quote=True)}" alt="{alt_esc}"
                            class="w-full h-full object-cover">
                    </div>"""

    return f"""<!doctype html>
<html lang="en">

<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title_esc} — Farid Danang</title>
  <link rel="icon" type="image/svg+xml" href="../assets/img/favicon.svg">
  <meta name="description" content="{desc_esc}">
  <meta name="robots" content="index, follow">
  <link rel="canonical" href="{canonical_esc}">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="Farid Danang">
  <meta property="og:title" content="{title_esc} — Farid Danang">
  <meta property="og:description" content="{desc_esc}">
  <meta property="og:url" content="{canonical_esc}">
  <meta property="og:image" content="{og_image_esc}">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{title_esc} — Farid Danang">
  <meta name="twitter:description" content="{desc_esc}">
  <meta name="twitter:image" content="{og_image_esc}">
  <script type="application/ld+json">
{schema_json}
  </script>

    <!-- Google tag (gtag.js) -->
    <script async src="https://www.googletagmanager.com/gtag/js?id=G-NL3YNNN485"></script>
    <script>
        window.dataLayer = window.dataLayer || [];
        function gtag() {{ dataLayer.push(arguments); }}
        gtag('js', new Date());

        gtag('config', 'G-NL3YNNN485');
    </script>

    <!-- Tailwind CSS -->
    <script src="https://cdn.tailwindcss.com"></script>

    <!-- Custom Stylesheet -->
    <link rel="stylesheet" href="../main.css">

    <!-- Google Fonts & Inline Styles -->
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Poppins:wght@700&display=swap');
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700;800&display=swap');

        .font-poppins {{
            font-family: 'Poppins', sans-serif;
        }}

        body {{
            background-color: #07070a;
            color: #eee;
            font-family: Inter, system-ui, sans-serif;
            position: relative;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
        }}
    </style>
</head>

<body class="antialiased">

    <!-- Background image layer (Consistent) -->
    <div class="global-bg" aria-hidden="true" style="background-image: url('../assets/img/hero-bg.webp');"></div>

    <!-- Header (Consistent with other pages, Blog link ACTIVE) -->
    <header class="fixed inset-x-0 top-4 z-50 flex justify-center px-3 sm:px-4 md:px-6">
        <div class="w-full max-w-5xl min-h-[44px] flex items-center justify-center p-2 relative pointer-events-none">
            <div class="absolute left-0 lg:left-4 font-poppins text-sm sm:text-lg font-bold text-white pointer-events-auto whitespace-nowrap backdrop-blur-md bg-white/5 border border-white/10 rounded-full px-2.5 py-1 sm:px-3.5 sm:py-1.5">
                <a href="../" class="text-white hover:text-[#34b7a7] transition duration-300">Farid Danang</a>
            </div>

            <nav
                class="flex flex-wrap gap-2 bg-white/5 backdrop-blur-md border border-white/10 rounded-full p-2 justify-center pointer-events-auto max-md:hidden">
                <a href="../"
                    class="text-white font-semibold px-3 py-2 rounded-lg text-sm hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Home</a>
                <a href="../about.html"
                    class="text-white font-semibold px-3 py-2 rounded-lg text-sm hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">About</a>
                <a href="../resume.html"
                    class="text-white font-semibold px-3 py-2 rounded-lg text-sm hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Resume</a>
                <a href="../portfolio.html"
                    class="text-white font-semibold px-3 py-2 rounded-lg text-sm hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Portfolio</a>
                <a href="../blog.html"
                    class="text-white font-semibold px-3 py-2 rounded-lg text-sm bg-white/10 text-[#34b7a7] transition duration-300">Blog</a>
            </nav>

            <!-- Wrapper for mobile controls (social + hamburger) -->
            <div
                class="md:hidden absolute right-0 flex items-center gap-0.5 sm:gap-1 pointer-events-auto z-50 backdrop-blur-md bg-white/5 border border-white/10 rounded-full px-1">
                <!-- Mobile Social Icons -->
                <a href="https://www.instagram.com/fariddanangar/" target="_blank" rel="noopener noreferrer"
                    class="p-1.5 sm:p-2 text-white/70 hover:text-white transition duration-300" aria-label="Instagram">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.07 1.646.07 4.85s-.012 3.584-.07 4.85c-.148 3.225-1.664 4.771-4.919 4.919-1.266.058-1.646.07-4.85.07s-3.584-.012-4.85-.07c-3.252-.148-4.771-1.691-4.919-4.919-.058-1.265-.07-1.646-.07-4.85s.012-3.584.07-4.85c.148-3.225 1.664-4.771 4.919-4.919 1.266-.058 1.646-.07 4.85-.07zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948s.014 3.667.072 4.947c.2 4.358 2.618 6.78 6.98 6.98 1.281.059 1.689.073 4.948.073s3.667-.014 4.947-.072c4.358-.2 6.78-2.618 6.98-6.98.059-1.281.073-1.689.073-4.948s-.014-3.667-.072-4.947c-.2-4.358-2.618-6.78-6.98-6.98-1.281-.059-1.689-.073-4.948-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.162 6.162 6.162 6.162-2.759 6.162-6.162-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.791-4-4s1.791-4 4-4 4 1.791 4 4-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44 1.441-.645 1.441-1.44-.645-1.44-1.441-1.44z">
                        </path>
                    </svg>
                </a>
                <a href="https://www.linkedin.com/in/fariddanang/" target="_blank" rel="noopener noreferrer"
                    class="p-1.5 sm:p-2 text-white/70 hover:text-white transition duration-300" aria-label="LinkedIn">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M19 0h-14c-2.761 0-5 2.239-5 5v14c0 2.761 2.239 5 5 5h14c2.762 0 5-2.239 5-5v-14c0-2.761-2.238-5-5-5zm-11 19h-3v-11h3v11zm-1.5-12.268c-.966 0-1.75-.79-1.75-1.764s.784-1.764 1.75-1.764 1.75.79 1.75 1.764-.783 1.764-1.75 1.764zm13.5 12.268h-3v-5.604c0-3.368-4-3.113-4 0v5.604h-3v-11h3v1.765c1.396-2.586 7-2.777 7 2.476v6.759z">
                        </path>
                    </svg>
                </a>
                <a href="mailto:fariddanang@gmail.com"
                    class="p-1.5 sm:p-2 text-white/70 hover:text-white transition duration-300" aria-label="Email">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M12 12.713l-11.985-9.713h23.97l-11.985 9.713zm0 2.287l-12-9.713v12.713c0 1.104.896 2 2 2h20c1.104 0 2-.896 2-2v-12.713l-12 9.713z" />
                    </svg>
                </a>
                <!-- Mobile Menu Button (Hamburger) -->
                <button id="mobile-menu-button" type="button" aria-label="Open menu" aria-expanded="false" aria-controls="popup-menu"
                    class="p-2.5 min-w-[44px] min-h-[44px] flex items-center justify-center text-white rounded-full hover:bg-white/20 transition duration-300">
                    <svg xmlns="http://www.w3.org/2000/svg" class="h-6 w-6" fill="none" viewBox="0 0 24 24"
                        stroke="currentColor">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2"
                            d="M4 6h16M4 12h16m-7 6h7" />
                    </svg>
                </button>
            </div>

            <!-- Desktop Social Icons -->
            <div
                class="absolute right-0 lg:right-4 flex items-center gap-1 pointer-events-auto max-md:hidden z-50 backdrop-blur-md bg-white/5 border border-white/10 rounded-full px-1">
                <a href="https://www.instagram.com/fariddanangar/" target="_blank" rel="noopener noreferrer"
                    class="p-2 text-white/70 hover:text-white transition duration-300" aria-label="Instagram">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.07 1.646.07 4.85s-.012 3.584-.07 4.85c-.148 3.225-1.664 4.771-4.919 4.919-1.266.058-1.646.07-4.85.07s-3.584-.012-4.85-.07c-3.252-.148-4.771-1.691-4.919-4.919-.058-1.265-.07-1.646-.07-4.85s.012-3.584.07-4.85c.148-3.225 1.664-4.771 4.919-4.919 1.266-.058 1.646-.07 4.85-.07zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948s.014 3.667.072 4.947c.2 4.358 2.618 6.78 6.98 6.98 1.281.059 1.689.073 4.948.073s3.667-.014 4.947-.072c4.358-.2 6.78-2.618 6.98-6.98.059-1.281.073-1.689.073-4.948s-.014-3.667-.072-4.947c-.2-4.358-2.618-6.78-6.98-6.98-1.281-.059-1.689-.073-4.948-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.162 6.162 6.162 6.162-2.759 6.162-6.162-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.791-4-4s1.791-4 4-4 4 1.791 4 4-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44 1.441-.645 1.441-1.44-.645-1.44-1.441-1.44z">
                        </path>
                    </svg>
                </a>
                <a href="https://www.linkedin.com/in/fariddanang/" target="_blank" rel="noopener noreferrer"
                    class="p-2 text-white/70 hover:text-white transition duration-300" aria-label="LinkedIn">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M19 0h-14c-2.761 0-5 2.239-5 5v14c0 2.761 2.239 5 5 5h14c2.762 0 5-2.239 5-5v-14c0-2.761-2.238-5-5-5zm-11 19h-3v-11h3v11zm-1.5-12.268c-.966 0-1.75-.79-1.75-1.764s.784-1.764 1.75-1.764 1.75.79 1.75 1.764-.783 1.764-1.75 1.764zm13.5 12.268h-3v-5.604c0-3.368-4-3.113-4 0v5.604h-3v-11h3v1.765c1.396-2.586 7-2.777 7 2.476v6.759z">
                        </path>
                    </svg>
                </a>
                <a href="mailto:fariddanang@gmail.com"
                    class="p-2 text-white/70 hover:text-white transition duration-300" aria-label="Email">
                    <svg class="w-5 h-5" fill="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
                        <path
                            d="M12 12.713l-11.985-9.713h23.97l-11.985 9.713zm0 2.287l-12-9.713v12.713c0 1.104.896 2 2 2h20c1.104 0 2-.896 2-2v-12.713l-12 9.713z" />
                    </svg>
                </a>
            </div>
        </div>
    </header>

    <main class="flex-1 pt-24 pb-12">
        <section class="section">
            <div class="container max-w-3xl mx-auto px-4 md:px-6">
                <!-- Full Blog Post Article -->
                <article class="bg-white/5 border border-white/10 rounded-xl p-6 sm:p-8 lg:p-12 shadow-lg text-left">

                    <h1 class="font-poppins text-2xl sm:text-3xl md:text-4xl font-bold leading-tight mb-3 text-[#34b7a7]">
                        {title_esc}
                    </h1>

                    <p class="text-sm text-white/60 mb-6">{html.escape(post['date_display'])}</p>
{cover_block}
                    <div class="text-white/85 text-[15px] sm:text-[17px] leading-relaxed sm:leading-8 space-y-6 max-w-[65ch]">
                        {post['body_html']}
                    </div>

                    <!-- Back to Blog Link -->
                    <div class="mt-8 pt-6 border-t border-white/10">
                        <a href="../blog.html" class="read-more-link">&larr; Back to Blog</a>
                    </div>

                </article>
                <!-- End Full Blog Post Article -->
            </div>
        </section>
    </main>

    <!-- Footer (Consistent with other pages) -->
    <footer class="py-8 text-center text-white/70 border-t border-white/5 mt-auto flex-shrink-0">
        <div class="container max-w-6xl mx-auto px-4">
            &copy; Farid Danang — All rights reserved.
        </div>
    </footer>

    <!-- Mobile Menu Popup Modal (Unified Glass Theme) -->
    <div id="popup-menu-overlay"
        class="fixed inset-0 z-[90] transition-opacity duration-300 ease-in-out opacity-0 invisible"
        aria-hidden="true"></div>

    <div id="popup-menu"
        class="fixed top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[90%] max-w-xs rounded-2xl shadow-2xl z-[100] p-5 transition-all duration-300 ease-in-out opacity-0 invisible scale-95"
        role="dialog" aria-modal="true" aria-labelledby="menu-title" aria-hidden="true">
        <div class="flex justify-between items-center mb-4 pl-2">
            <h2 id="menu-title" class="font-poppins text-base font-bold text-white tracking-wide">Navigation</h2>
            <button id="close-popup-button" type="button"
                class="min-w-[44px] min-h-[44px] flex items-center justify-center rounded-full text-white/70 hover:text-white hover:bg-white/10 transition duration-300"
                aria-label="Close menu">
                <svg xmlns="http://www.w3.org/2000/svg" class="h-6 w-6" fill="none" viewBox="0 0 24 24"
                    stroke="currentColor">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
            </button>
        </div>
        <nav class="flex flex-col gap-1.5" aria-label="Mobile navigation">
            <a href="../" class="flex items-center min-h-[44px] px-4 py-2.5 rounded-xl text-base font-semibold text-white/90 hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Home</a>
            <a href="../about.html" class="flex items-center min-h-[44px] px-4 py-2.5 rounded-xl text-base font-semibold text-white/90 hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">About</a>
            <a href="../resume.html" class="flex items-center min-h-[44px] px-4 py-2.5 rounded-xl text-base font-semibold text-white/90 hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Resume</a>
            <a href="../portfolio.html" class="flex items-center min-h-[44px] px-4 py-2.5 rounded-xl text-base font-semibold text-white/90 hover:text-[#2aa69a] hover:bg-white/10 transition duration-300">Portfolio</a>
            <a href="../blog.html" class="flex items-center min-h-[44px] px-4 py-2.5 rounded-xl text-base font-semibold bg-white/10 text-[#34b7a7] transition duration-300" aria-current="page">Blog</a>
        </nav>
    </div>

    <!-- Script for Mobile Menu (Consistent with other pages) -->
    <script>
        // --- MOBILE MENU POPUP SCRIPT (Unified) ---
        document.addEventListener('DOMContentLoaded', () => {{
            const menuButton = document.getElementById('mobile-menu-button');
            const closeButton = document.getElementById('close-popup-button');
            const modalOverlay = document.getElementById('popup-menu-overlay');
            const modalMenu = document.getElementById('popup-menu');
            const body = document.body;

            const openMenu = () => {{
                if (!modalMenu || !modalOverlay) return;
                modalOverlay.classList.remove('invisible');
                modalMenu.classList.remove('invisible');
                requestAnimationFrame(() => {{
                    modalOverlay.classList.remove('opacity-0');
                    modalMenu.classList.remove('opacity-0', 'scale-95');
                }});
                body.style.overflow = 'hidden';
                modalMenu.setAttribute('aria-hidden', 'false');
                if (menuButton) menuButton.setAttribute('aria-expanded', 'true');
                if (closeButton) closeButton.focus();
            }};

            const closeMenu = () => {{
                if (!modalMenu || !modalOverlay) return;
                modalOverlay.classList.add('opacity-0');
                modalMenu.classList.add('opacity-0', 'scale-95');
                setTimeout(() => {{
                    modalOverlay.classList.add('invisible');
                    modalMenu.classList.add('invisible');
                    body.style.overflow = '';
                }}, 250);
                modalMenu.setAttribute('aria-hidden', 'true');
                if (menuButton) {{
                    menuButton.setAttribute('aria-expanded', 'false');
                    menuButton.focus();
                }}
            }};

            if (menuButton) menuButton.addEventListener('click', openMenu);
            if (closeButton) closeButton.addEventListener('click', closeMenu);
            if (modalOverlay) modalOverlay.addEventListener('click', closeMenu);
            if (modalMenu) {{
                modalMenu.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu));
            }}
            document.addEventListener('keydown', (e) => {{
                if (e.key === 'Escape' && modalMenu && !modalMenu.classList.contains('invisible')) {{
                    closeMenu();
                }}
            }});
            window.addEventListener('resize', () => {{
                if (window.innerWidth >= 768 && modalMenu && !modalMenu.classList.contains('invisible')) {{
                    closeMenu();
                }}
            }});
        }});
    </script>
</body>

</html>
"""


def render_blog_card(post: dict[str, Any]) -> str:
    title_esc = html.escape(post["title"])
    excerpt_esc = html.escape(post["excerpt"])
    alt_esc = html.escape(post["image_alt"], quote=True)
    img_block = ""
    if post["root_img_src"]:
        img_block = f"""                            <div class="overflow-hidden">
                                <img src="{html.escape(post['root_img_src'], quote=True)}" alt="{alt_esc}"
                                    class="blog-card-image w-full h-auto object-cover transition duration-300 group-hover:scale-105 group-hover:brightness-110" loading="lazy">
                            </div>
"""
    return f"""                    <article
                        class="blog-post-card bg-white/5 border border-white/10 rounded-xl overflow-hidden shadow-lg flex flex-col group transition duration-300 hover:shadow-2xl hover:border-white/20">
                        <a href="blog/{post['slug']}.html" class="flex flex-col flex-grow h-full">
{img_block}                            <div class="p-5 sm:p-6 flex flex-col flex-grow text-left">
                                <p class="text-xs text-white/60 mb-2">{html.escape(post['date_display'])}</p>
                                <h2
                                    class="font-poppins text-xl font-bold leading-snug mb-2.5 text-white group-hover:text-[#34b7a7] transition duration-300">
                                    {title_esc}
                                </h2>
                                <p class="text-sm text-white/80 leading-relaxed mb-4 flex-grow">
                                    {excerpt_esc}
                                </p>
                                <span class="read-more-link self-start">Read More &rarr;</span>
                            </div>
                        </a>
                    </article>"""


def get_static_urls() -> list[str]:
    return [
        f"{SITE_URL}/",
        f"{SITE_URL}/about.html",
        f"{SITE_URL}/resume.html",
        f"{SITE_URL}/portfolio.html",
        f"{SITE_URL}/blog.html",
    ]


def build_sitemap(posts: list[dict[str, Any]], today_iso: str) -> str:
    entries: list[str] = []
    for url in get_static_urls():
        entries.append(f"  <url>\n    <loc>{url}</loc>\n    <lastmod>{today_iso}</lastmod>\n  </url>")
    for post in posts:
        entries.append(
            f"  <url>\n    <loc>{post['canonical']}</loc>\n    <lastmod>{post['date_modified']}</lastmod>\n  </url>"
        )
    body = "\n".join(entries)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</urlset>\n'


def build_sitemap_txt(posts: list[dict[str, Any]]) -> str:
    urls = get_static_urls() + [post["canonical"] for post in posts]
    return "\n".join(urls) + "\n"


def main() -> None:
    POSTS_DIR.mkdir(exist_ok=True)
    BLOG_DIR.mkdir(exist_ok=True)

    today_iso = dt.date.today().isoformat()
    posts: list[dict[str, Any]] = []

    for md_path in sorted(POSTS_DIR.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        meta, body_md = parse_frontmatter(raw)
        if meta.get("draft") is True:
            continue

        title = str(meta.get("title") or md_path.stem.replace("-", " ").title()).strip()
        slug = slugify(str(meta.get("slug") or md_path.stem))
        pub_date = parse_date(meta.get("date"))
        root_img, blog_img, og_image = normalize_image_paths(str(meta.get("image") or ""))
        image_alt = str(meta.get("image_alt") or title).strip()
        excerpt = make_excerpt(body_md, str(meta.get("excerpt") or ""))
        description = make_excerpt(body_md, str(meta.get("description") or meta.get("excerpt") or ""), max_len=155)
        canonical = f"{SITE_URL}/blog/{slug}.html"

        posts.append(
            {
                "slug": slug,
                "title": title,
                "date": pub_date,
                "date_iso": pub_date.isoformat(),
                "date_modified": max(pub_date.isoformat(), today_iso),
                "date_display": format_display_date(pub_date),
                "root_img_src": root_img,
                "blog_img_src": blog_img,
                "og_image": og_image,
                "image_alt": image_alt,
                "excerpt": excerpt,
                "description": description,
                "canonical": canonical,
                "body_html": markdown_to_html(body_md),
            }
        )

    # Sort newest first (tie-break by slug)
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)

    # Generate blog/<slug>.html and remove stale files for deleted/draft posts
    active_files = {f"{p['slug']}.html" for p in posts}
    for existing in BLOG_DIR.glob("*.html"):
        if existing.name not in active_files:
            existing.unlink()
            print(f"Removed stale article: blog/{existing.name}")

    for post in posts:
        out_path = BLOG_DIR / f"{post['slug']}.html"
        out_path.write_text(render_article_html(post), encoding="utf-8")
        print(f"Generated: blog/{post['slug']}.html")

    # Update blog.html card grid between markers
    blog_html = BLOG_INDEX_PATH.read_text(encoding="utf-8")
    cards_html = "\n\n".join(render_blog_card(p) for p in posts)
    pattern = re.compile(r"(<!-- BLOG_CARDS_START -->)[\s\S]*?(<!-- BLOG_CARDS_END -->)")
    assert pattern.search(blog_html), "Missing BLOG_CARDS_START / BLOG_CARDS_END markers in blog.html"
    updated_blog_html = pattern.sub(
        lambda m: f"{m.group(1)}\n{cards_html}\n                    {m.group(2)}",
        blog_html,
        count=1,
    )
    BLOG_INDEX_PATH.write_text(updated_blog_html, encoding="utf-8")
    print(f"Updated blog.html with {len(posts)} post cards.")

    # Update sitemap.xml, sitemap-pages.xml (GSC GitHub Pages workaround), and sitemap.txt
    sitemap_xml = build_sitemap(posts, today_iso)
    SITEMAP_PATH.write_text(sitemap_xml, encoding="utf-8")
    SITEMAP_ALT_PATH.write_text(sitemap_xml, encoding="utf-8")
    SITEMAP_TXT_PATH.write_text(build_sitemap_txt(posts), encoding="utf-8")
    print(f"Updated sitemap.xml, sitemap-pages.xml, and sitemap.txt with {5 + len(posts)} total URLs.")


if __name__ == "__main__":
    main()
