#!/usr/bin/env python3
"""小兔在线官网的版本渲染与门禁（纯标准库，无第三方依赖）。

读取 dl.xiaotu.online 上的三份 Schema v2 更新清单：
  1. 把下载行/产品页的版本、大小、SHA256、下载地址写回 HTML；
  2. 生成 docs/index.html 里的 Mote 当前版本条目；
  3. --check 额外执行站内链接、禁用 JS 静态冒烟和 CSS 变量对比度检查。

用法：
    python3 tools/render_site.py
    python3 tools/render_site.py --check
    python3 tools/render_site.py --manifest-dir dist   # 离线：dist/{product}.json
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = ("mote", "xiaotu", "devcard")
DEFAULT_BASE_URL = os.environ.get("SITE_MANIFEST_BASE", "https://dl.xiaotu.online")

# 与 assets/js/site.js 的 SOURCES、mote 仓库 tools/render_download.py 保持一致。
SOURCES = {
    "mote-mac": ("mote", "macos", "dmg"),
    "mote-win-setup": ("mote", "windows", "setup"),
    "mote-win-zip": ("mote", "windows", "portable"),
    "xiaotu-mac": ("xiaotu", "macos", "dmg"),
    "xiaotu-win-setup": ("xiaotu", "windows", "setup"),
    "xiaotu-win-zip": ("xiaotu", "windows", "portable"),
    "devcard-mac": ("devcard", "macos", "dmg"),
    "devcard-win-setup": ("devcard", "windows", "setup"),
    "devcard-win-zip": ("devcard", "windows", "portable"),
}

PLATFORM_LABEL = {"macos": "macOS", "windows": "Windows"}
DOCS_PAGE = ROOT / "docs" / "index.html"
DOCS_BEGIN = "<!-- BEGIN:generated:docs-mote-current -->"
DOCS_END = "<!-- END:generated:docs-mote-current -->"

ROW_FIELDS = ("version", "size", "size-human", "sha", "href")
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
NAV_TARGETS = {"/xiaotu/", "/devcard/", "/mote/", "/docs/", "/about/", "/download/"}

CONTRAST_PAIRS = [
    ("正文 / 背景", "--text", "--bg", None),
    ("正文 / 卡片", "--text", "--surface", None),
    ("次要 / 背景", "--text-muted", "--bg", None),
    ("次要 / 卡片", "--text-muted", "--surface", None),
    ("弱化 / 背景", "--text-faint", "--bg", None),
    ("弱化 / 卡片", "--text-faint", "--surface", None),
    ("强调链接 / 背景", "--accent", "--bg", None),
    ("强调链接 / 卡片", "--accent", "--surface", None),
    ("强调链接 / 浅色底", "--accent", "--accent-soft", "--surface"),
    ("正文 / 浅色底", "--text", "--accent-soft", "--surface"),
    ("按钮文字 / 按钮", "--btn-text", "--btn-bg", None),
    ("按钮文字 / 按钮悬停", "--btn-text", "--btn-bg-hover", None),
]


class GateError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# manifest
# --------------------------------------------------------------------------- #

def fetch_json(url: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={"Cache-Control": "no-cache", "User-Agent": "xiaotu-site-render/1"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def load_manifests(base_url: str, manifest_dir: str | None) -> dict[str, dict]:
    manifests: dict[str, dict] = {}
    for product in PRODUCTS:
        if manifest_dir:
            path = Path(manifest_dir) / f"{product}.json"
            if not path.is_file():
                raise GateError(f"缺少清单文件：{path}")
            manifest = json.loads(path.read_text(encoding="utf-8"))
        else:
            url = (
                f"{base_url.rstrip('/')}/{product}/updates/stable/manifest.json"
                f"?t={int(time.time())}"
            )
            try:
                manifest = fetch_json(url)
            except Exception as exc:  # 网络、JSON、HTTP 错误统一报出来
                raise GateError(f"拉取清单失败：{url}\n  {exc}") from exc
        if manifest.get("manifest_version") != 2:
            raise GateError(
                f"{product} 清单 manifest_version={manifest.get('manifest_version')}，只支持 v2"
            )
        manifests[product] = manifest
    return manifests


def validate_manifests(manifests: dict[str, dict]) -> None:
    for key, (product, platform, artifact) in SOURCES.items():
        artifact_of(manifests[product], product, platform, artifact, key)


def human_size(size: int) -> str:
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def artifact_of(manifest: dict, product: str, platform: str, artifact: str, key: str) -> dict:
    platform_data = (manifest.get("platforms") or {}).get(platform) or {}
    info = (platform_data.get("artifacts") or {}).get(artifact)
    if not info:
        raise GateError(f"{product} 清单缺少 platforms.{platform}.artifacts.{artifact}（{key}）")
    version = str(platform_data.get("version", "")).strip()
    sha = str(info.get("sha256", "")).strip()
    size = info.get("size")
    url = str(info.get("url", "")).strip()
    if not version:
        raise GateError(f"{product} 清单缺少 platforms.{platform}.version（{key}）")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise GateError(f"{product} platforms.{platform}.artifacts.{artifact}.sha256 不合法：{sha!r}")
    if not isinstance(size, int) or size <= 0:
        raise GateError(f"{product} platforms.{platform}.artifacts.{artifact}.size 不合法：{size!r}")
    if not re.match(r"https?://", url):
        raise GateError(f"{product} platforms.{platform}.artifacts.{artifact}.url 不合法：{url!r}")
    return {
        "version": version,
        "sha": sha,
        "size": size,
        "url": url,
        "platform": platform,
        "notes_url": str(platform_data.get("notes_url", "")).strip(),
        "min_os": str(platform_data.get("min_os", "")).strip(),
        "updated_at": str(manifest.get("updated_at", "")).strip(),
    }


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


# --------------------------------------------------------------------------- #
# HTML 定位与字段渲染
# --------------------------------------------------------------------------- #

START_TAG_RE = re.compile(r"<([a-zA-Z][\w:-]*)([^>]*)>")
TAG_SCAN_RE = re.compile(
    r"<script\b[^>]*>.*?</script>"
    r"|<style\b[^>]*>.*?</style>"
    r"|<!--.*?-->"
    r"|<!\[CDATA\[.*?\]\]>"
    r"|<(/?)([a-zA-Z][\w:-]*)([^>]*)>",
    re.S | re.I,
)


def find_element_range(text: str, start: int) -> int:
    """返回从 start 处的开始标签到其匹配结束标签之后的偏移。"""
    match = START_TAG_RE.match(text, start)
    if not match:
        raise GateError(f"无法解析标签：{text[start:start + 80]!r}")
    name = match.group(1).lower()
    attrs = match.group(2)
    if name in VOID_TAGS or attrs.rstrip().endswith("/"):
        return match.end()

    depth = 0
    for token in TAG_SCAN_RE.finditer(text, match.end()):
        raw = token.group(0)
        if raw.startswith("<script") or raw.startswith("<style") or raw.startswith("<!--"):
            continue
        tag_name = (token.group(2) or "").lower()
        if tag_name != name:
            continue
        if token.group(1) == "/":
            if depth == 0:
                return token.end()
            depth -= 1
        else:
            if (token.group(3) or "").rstrip().endswith("/"):
                continue
            depth += 1
    raise GateError(f"标签 <{name}> 没有匹配的结束标签")


def find_anchors(text: str) -> list[dict]:
    anchors: list[dict] = []
    for match in re.finditer(r'data-manifest="([^"]+)"', text):
        start = text.rfind("<", 0, match.start())
        if start < 0:
            raise GateError(f"data-manifest 前没有开始标签：{match.group(1)}")
        tag_end = text.find(">", start)
        if tag_end < 0:
            raise GateError(f"data-manifest 所在标签未闭合：{match.group(1)}")
        anchors.append(
            {
                "key": match.group(1),
                "start": start,
                "end": find_element_range(text, start),
                "start_tag": text[start:tag_end + 1],
            }
        )
    for previous, current in zip(anchors, anchors[1:]):
        if previous["end"] > current["start"]:
            raise GateError(f"data-manifest 锚点嵌套：{previous['key']} / {current['key']}")
    return anchors


def sub_text(block: str, field: str, value: str) -> tuple[str, int]:
    pattern = re.compile(r'(data-field="%s"[^>]*>)[^<]*(?=<)' % re.escape(field))
    return pattern.subn(lambda match: match.group(1) + value, block, count=1)


def sub_attr(block: str, field: str, attr: str, value: str) -> tuple[str, int]:
    pattern = re.compile(
        r'(data-field="%s"[^>]*?%s=")[^"]*(")' % (re.escape(field), re.escape(attr))
    )
    return pattern.subn(lambda match: match.group(1) + value + match.group(2), block, count=1)


def render_fields(text: str, manifests: dict[str, dict]) -> tuple[str, list[tuple]]:
    anchors = find_anchors(text)
    if not anchors:
        return text, []

    output: list[str] = []
    cursor = 0
    changes: list[tuple] = []
    for anchor in anchors:
        key = anchor["key"]
        if key not in SOURCES:
            raise GateError(f"未知的 data-manifest 锚点：{key}")
        product, platform, artifact = SOURCES[key]
        info = artifact_of(manifests[product], product, platform, artifact, key)
        block = text[anchor["start"]:anchor["end"]]
        touched: list[str] = []

        replacements = [
            ("version", f"v{info['version']}"),
            ("version-plain", info["version"]),
            ("size", f"{info['size']:,}"),
            ("size-human", f"约 {human_size(info['size'])}"),
        ]
        for field, value in replacements:
            block, count = sub_text(block, field, value)
            if count:
                touched.append(field)

        block, count = sub_text(block, "sha", info["sha"])
        if count:
            touched.append("sha")
        block, count = sub_attr(block, "sha", "title", info["sha"])
        if count and "sha" not in touched:
            touched.append("sha")

        block, count = sub_attr(block, "href", "href", info["url"])
        if count:
            touched.append("href")

        if touched:
            line = text.count("\n", 0, anchor["start"]) + 1
            changes.append((key, sorted(set(touched)), line))
        output.append(text[cursor:anchor["start"]])
        output.append(block)
        cursor = anchor["end"]

    output.append(text[cursor:])
    return "".join(output), changes


# --------------------------------------------------------------------------- #
# 文档页当前版本
# --------------------------------------------------------------------------- #

def docs_platform_rows(manifests: dict[str, dict], indent: str) -> str:
    mote = manifests["mote"]
    entries = []
    for platform in ("macos", "windows"):
        data = (mote.get("platforms") or {}).get(platform) or {}
        version = str(data.get("version", "")).strip()
        notes_url = str(data.get("notes_url", "")).strip()
        if not version or not notes_url:
            raise GateError(f"mote {platform} 清单缺少 version 或 notes_url，无法生成文档页")
        entries.append(
            {
                "platform": platform,
                "version": version,
                "notes_url": notes_url,
                "min_os": str(data.get("min_os", "")).strip(),
                "updated_at": str(mote.get("updated_at", "")).strip(),
            }
        )
    entries.sort(key=lambda entry: version_key(entry["version"]), reverse=True)

    rows = []
    for entry in entries:
        platform = entry["platform"]
        label = PLATFORM_LABEL[platform]
        date = entry["updated_at"][:10] if re.match(r"\d{4}-\d{2}-\d{2}", entry["updated_at"]) else ""
        min_os = ""
        if entry["min_os"]:
            major = entry["min_os"].split(".")[0]
            min_os = f"{'Windows' if platform == 'windows' else 'macOS'} {major}"
        sub = " · ".join(part for part in (
            f"发布于 {date}" if date else "",
            f"最低系统 {min_os}" if min_os else "",
        ) if part)
        sub = f"{sub}；" if sub else ""
        sub += "更新说明由下载子域提供。"

        rows.append(
            f'''{indent}<div class="dl-row">
{indent}  <div class="dl-main">
{indent}    <div class="dl-head">
{indent}      <span class="dl-name">Mote {html_lib.escape(entry["version"])}</span>
{indent}      <span class="tag tag-live">当前版本（{label}）</span>
{indent}    </div>
{indent}    <p class="dl-sub">{html_lib.escape(sub)}</p>
{indent}  </div>
{indent}  <div class="dl-action">
{indent}    <a class="btn btn-sm" href="{html_lib.escape(entry["notes_url"], quote=True)}" target="_blank" rel="noopener">查看更新说明</a>
{indent}  </div>
{indent}</div>'''
        )
    return "\n".join(rows)


def render_docs(text: str, manifests: dict[str, dict]) -> tuple[str, bool]:
    begin = text.find(DOCS_BEGIN)
    end = text.find(DOCS_END)
    if begin < 0 or end < 0 or end < begin:
        raise GateError(f"docs/index.html 缺少生成标记：{DOCS_BEGIN} / {DOCS_END}")
    line_start = text.rfind("\n", 0, begin) + 1
    indent = text[line_start:begin]
    if indent.strip():
        indent = ""
    rows = docs_platform_rows(manifests, indent)
    inner_start = begin + len(DOCS_BEGIN)
    replacement = "\n" + rows + "\n" + indent
    new_text = text[:inner_start] + replacement + text[end:]
    return new_text, new_text != text


# --------------------------------------------------------------------------- #
# 页面收集与渲染
# --------------------------------------------------------------------------- #

def discover_pages() -> list[Path]:
    pages = []
    for path in ROOT.rglob("*.html"):
        if ".git" in path.parts:
            continue
        pages.append(path)
    return sorted(pages)


def collect_renders(manifests: dict[str, dict]) -> list[dict]:
    renders = []
    for path in discover_pages():
        original = path.read_text(encoding="utf-8")
        rendered = original
        changes: list[tuple] = []
        if 'data-manifest="' in rendered:
            rendered, changes = render_fields(rendered, manifests)
        if path.resolve() == DOCS_PAGE.resolve():
            rendered, docs_changed = render_docs(rendered, manifests)
            if docs_changed:
                changes.append(("docs-current", ["current-versions"], 0))
        if rendered != original:
            renders.append(
                {"path": path, "original": original, "rendered": rendered, "changes": changes}
            )
    return renders


def apply_renders(renders: list[dict]) -> None:
    for item in renders:
        item["path"].write_text(item["rendered"], encoding="utf-8")
        for key, fields, line in item["changes"]:
            location = f":{line}" if line else ""
            print(f"更新  {item['path'].relative_to(ROOT)}{location}  {key}  {', '.join(fields)}")


# --------------------------------------------------------------------------- #
# 检查：manifest 字段
# --------------------------------------------------------------------------- #

def first_text(block: str, field: str) -> str | None:
    match = re.search(r'data-field="%s"[^>]*>([^<]*)<' % re.escape(field), block)
    return match.group(1) if match else None


def first_attr(block: str, field: str, attr: str) -> str | None:
    match = re.search(
        r'data-field="%s"[^>]*?%s="([^"]*)"' % (re.escape(field), re.escape(attr)), block
    )
    return match.group(1) if match else None


def check_manifest_fields(manifests: dict[str, dict]) -> tuple[list[str], str]:
    errors: list[str] = []
    seen: set[str] = set()
    rows = 0

    for path in discover_pages():
        text = path.read_text(encoding="utf-8")
        if 'data-manifest="' not in text:
            continue
        for anchor in find_anchors(text):
            key = anchor["key"]
            if key not in SOURCES:
                errors.append(f"{path.relative_to(ROOT)} 未知锚点 {key}")
                continue
            seen.add(key)
            product, platform, artifact = SOURCES[key]
            info = artifact_of(manifests[product], product, platform, artifact, key)
            block = text[anchor["start"]:anchor["end"]]
            is_row = 'class="dl-row"' in anchor["start_tag"]
            if is_row:
                rows += 1

            checks = [
                ("version", f"v{info['version']}", is_row),
                ("version-plain", info["version"], False),
                ("size", f"{info['size']:,}", is_row),
                ("size-human", f"约 {human_size(info['size'])}", is_row),
            ]
            for field, expected, required in checks:
                actual = first_text(block, field)
                if actual is None:
                    if required:
                        errors.append(f"{path.relative_to(ROOT)} {key} 缺少字段 {field}")
                    continue
                if actual.strip() != expected:
                    errors.append(
                        f"{path.relative_to(ROOT)} {key} {field}={actual.strip()!r}，应为 {expected!r}"
                    )

            sha_text = first_text(block, "sha")
            sha_title = first_attr(block, "sha", "title")
            if is_row:
                if sha_text is None:
                    errors.append(f"{path.relative_to(ROOT)} {key} 缺少字段 sha")
                if sha_title is None:
                    errors.append(f"{path.relative_to(ROOT)} {key} 缺少 sha title")
            if sha_text is not None and sha_text.strip() != info["sha"]:
                errors.append(f"{path.relative_to(ROOT)} {key} sha 文本与 manifest 不一致")
            if sha_title is not None and sha_title != info["sha"]:
                errors.append(f"{path.relative_to(ROOT)} {key} sha title 与 manifest 不一致")

            href = first_attr(block, "href", "href")
            if is_row and href is None:
                errors.append(f"{path.relative_to(ROOT)} {key} 缺少字段 href")
            if href is not None and href != info["url"]:
                errors.append(f"{path.relative_to(ROOT)} {key} href 与 manifest 不一致")

            if not is_row and first_text(block, "version") is None and first_text(block, "version-plain") is None:
                errors.append(f"{path.relative_to(ROOT)} {key} 缺少 version 字段")

    missing = set(SOURCES) - seen
    if missing:
        errors.append(f"页面缺少锚点：{', '.join(sorted(missing))}")

    return errors, f"{len(seen)} 个锚点、{rows} 个下载行"


def check_docs_current(manifests: dict[str, dict]) -> list[str]:
    errors: list[str] = []
    text = DOCS_PAGE.read_text(encoding="utf-8")
    if DOCS_BEGIN not in text or DOCS_END not in text:
        return [f"docs/index.html 缺少生成标记"]
    for platform in ("macos", "windows"):
        data = (manifests["mote"].get("platforms") or {}).get(platform) or {}
        version = str(data.get("version", ""))
        notes_url = str(data.get("notes_url", ""))
        if not version or not notes_url:
            errors.append(f"mote {platform} 清单缺少 version/notes_url")
            continue
        if f"Mote {version}" not in text:
            errors.append(f"docs/index.html 缺少 Mote {version}")
        if notes_url not in text:
            errors.append(f"docs/index.html 缺少 {platform} 更新说明链接")
    return errors


# --------------------------------------------------------------------------- #
# 检查：站内链接
# --------------------------------------------------------------------------- #

class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.links: list[tuple[str, str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        line = self.getpos()[0]
        if data.get("id"):
            self.ids.add(data["id"])
        for name in ("href", "src"):
            value = data.get(name)
            if value:
                self.links.append((name, value, line))


def parse_page(path: Path) -> LinkParser:
    parser = LinkParser()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def resolve_link(path: Path, raw: str) -> tuple[Path, str] | None:
    parsed = urlparse(raw)
    if parsed.scheme in ("mailto", "tel", "javascript", "data"):
        return None
    if parsed.scheme in ("http", "https"):
        if parsed.hostname not in ("xiaotu.online", "www.xiaotu.online"):
            return None
    elif parsed.scheme:
        return None

    path_part = unquote(parsed.path)
    fragment = unquote(parsed.fragment)
    if path_part.startswith("/"):
        target = ROOT / path_part.lstrip("/")
    elif path_part:
        target = path.parent / path_part
    else:
        target = path

    target = target.resolve()
    if target.is_dir():
        target = target / "index.html"
    elif not target.exists() and (target.parent / target.name / "index.html").is_file():
        target = target.parent / target.name / "index.html"
    return target, fragment


def check_links() -> tuple[list[str], str]:
    errors: list[str] = []
    pages = discover_pages()
    parsed = {path.resolve(): parse_page(path) for path in pages}
    checked = 0

    for path in pages:
        parser = parsed[path.resolve()]
        for attr, raw, line in parser.links:
            resolved = resolve_link(path, raw)
            if resolved is None:
                continue
            target, fragment = resolved
            checked += 1
            if not target.is_file():
                errors.append(
                    f"{path.relative_to(ROOT)}:{line} {attr}={raw!r} 指向不存在的文件"
                )
                continue
            if fragment:
                target_parser = parsed.get(target)
                if target_parser is not None and fragment not in target_parser.ids:
                    errors.append(
                        f"{path.relative_to(ROOT)}:{line} {raw!r} 锚点 #{fragment} 不存在"
                    )

    return errors, f"{len(pages)} 个页面、{checked} 个站内引用"


# --------------------------------------------------------------------------- #
# 检查：禁用 JS 静态冒烟
# --------------------------------------------------------------------------- #

def strip_scripts(text: str) -> str:
    text = re.sub(r"<script\b[^>]*>.*?</script>", "", text, flags=re.S | re.I)
    return re.sub(r"<script\b[^>]*/>", "", text, flags=re.S | re.I)


def check_no_js() -> tuple[list[str], str]:
    errors: list[str] = []
    pages = discover_pages()
    rows = 0

    css = (ROOT / "assets/css/site.css").read_text(encoding="utf-8")
    js = (ROOT / "assets/js/site.js").read_text(encoding="utf-8")
    if not re.search(r"html\.js \.site-nav \{[^}]*display:\s*none;", css):
        errors.append("CSS 缺少 html.js .site-nav 折叠规则")
    if not re.search(r"\.site-nav \{[^}]*display:\s*flex;[^}]*flex-direction:\s*column;", css):
        errors.append("CSS 缺少移动端 .site-nav 默认 flex 规则")
    if not re.search(r"html\.js \.nav-toggle \{\s*display:\s*inline-flex;", css):
        errors.append("CSS 缺少 html.js .nav-toggle 显示规则")
    if not re.search(r"html:not\(\.js\) \.header-inner \{[^}]*flex-wrap:\s*wrap;", css):
        errors.append("CSS 缺少无 JS 时 header 换行规则")
    if "classList.add('js')" not in js:
        errors.append("site.js 没有为 html 添加 js 标记")

    for path in pages:
        text = strip_scripts(path.read_text(encoding="utf-8"))
        relative = path.relative_to(ROOT)
        if not re.search(r"<title>\s*\S", text):
            errors.append(f"{relative} 缺少 title")
        if "<main" not in text:
            errors.append(f"{relative} 缺少 main")
        parser = LinkParser()
        parser.feed(text)
        hrefs = {value for attr, value, _ in parser.links if attr == "href"}
        missing = NAV_TARGETS - hrefs
        if missing:
            errors.append(f"{relative} 无 JS 时缺少导航：{', '.join(sorted(missing))}")

        for anchor in find_anchors(text):
            block = text[anchor["start"]:anchor["end"]]
            if 'class="dl-row"' in anchor["start_tag"]:
                rows += 1
                for field in ROW_FIELDS:
                    if field == "href":
                        value = first_attr(block, "href", "href")
                    else:
                        value = first_text(block, field)
                    if not value or not value.strip():
                        errors.append(f"{relative} {anchor['key']} 无 JS 时字段 {field} 为空")
            elif first_text(block, "version") is None and first_text(block, "version-plain") is None:
                errors.append(f"{relative} {anchor['key']} 无 JS 时缺少版本")

        if path.resolve() == DOCS_PAGE.resolve():
            for needle in ("当前版本（Windows）", "当前版本（macOS）"):
                if needle not in text:
                    errors.append(f"docs/index.html 无 JS 时缺少 {needle}")

    return errors, f"{len(pages)} 个页面、{rows} 个静态下载行"


# --------------------------------------------------------------------------- #
# 检查：CSS 变量对比度
# --------------------------------------------------------------------------- #

def find_brace_block(text: str, open_brace: int) -> tuple[str, int]:
    depth = 0
    for index in range(open_brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace + 1:index], index + 1
    raise GateError("CSS 大括号不平衡")


def parse_root_vars(text: str) -> dict[str, str]:
    variables: dict[str, str] = {}
    for match in re.finditer(r"(?<![-\w]):root\s*\{", text):
        block, _ = find_brace_block(text, match.end() - 1)
        block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
        for var in re.finditer(r"--([\w-]+)\s*:\s*([^;]+);", block):
            variables[var.group(1)] = var.group(2).strip()
    return variables


def load_css_variables() -> tuple[dict[str, str], dict[str, str]]:
    css = (ROOT / "assets/css/site.css").read_text(encoding="utf-8")
    dark_ranges = []
    for match in re.finditer(r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{", css, re.I):
        block, end = find_brace_block(css, match.end() - 1)
        dark_ranges.append((match.start(), end, block))

    base: dict[str, str] = {}
    for match in re.finditer(r"(?<![-\w]):root\s*\{", css):
        if any(start <= match.start() < end for start, end, _ in dark_ranges):
            continue
        block, _ = find_brace_block(css, match.end() - 1)
        block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
        for var in re.finditer(r"--([\w-]+)\s*:\s*([^;]+);", block):
            base[var.group(1)] = var.group(2).strip()

    dark = dict(base)
    for _, _, block in dark_ranges:
        dark.update(parse_root_vars(block))
    return base, dark


def resolve_value(value: str, variables: dict[str, str]) -> str:
    for _ in range(20):
        match = re.search(r"var\(\s*--([\w-]+)\s*(?:,\s*([^)]*))?\)", value)
        if not match:
            return value.strip()
        name = match.group(1)
        fallback = match.group(2)
        if name in variables:
            replacement = variables[name]
        elif fallback is not None:
            replacement = fallback
        else:
            raise GateError(f"CSS 变量 --{name} 未定义")
        value = value[:match.start()] + replacement + value[match.end():]
    raise GateError(f"CSS 变量解析层数过多：{value!r}")


def parse_color(value: str) -> tuple[int, int, int, float]:
    value = value.strip().lower()
    if value.startswith("#"):
        hex_value = value[1:]
        if len(hex_value) == 3:
            hex_value = "".join(char * 2 for char in hex_value)
        if len(hex_value) != 6:
            raise GateError(f"不支持的颜色：{value!r}")
        return (
            int(hex_value[0:2], 16),
            int(hex_value[2:4], 16),
            int(hex_value[4:6], 16),
            1.0,
        )
    match = re.fullmatch(r"rgba?\(([^)]+)\)", value)
    if match:
        parts = [part.strip() for part in match.group(1).split(",")]
        if len(parts) < 3:
            raise GateError(f"不支持的颜色：{value!r}")
        channels = []
        for part in parts[:3]:
            if part.endswith("%"):
                channels.append(round(float(part[:-1]) * 2.55))
            else:
                channels.append(round(float(part)))
        alpha = float(parts[3]) if len(parts) > 3 else 1.0
        return channels[0], channels[1], channels[2], alpha
    raise GateError(f"不支持的颜色：{value!r}")


def relative_luminance(color: tuple[int, int, int]) -> float:
    def channel(value: int) -> float:
        normalized = value / 255
        return normalized / 12.92 if normalized <= 0.04045 else ((normalized + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(foreground: tuple[int, int, int], background: tuple[int, int, int]) -> float:
    light = max(relative_luminance(foreground), relative_luminance(background))
    dark = min(relative_luminance(foreground), relative_luminance(background))
    return (light + 0.05) / (dark + 0.05)


def blend(foreground: tuple[int, int, int, float], background: tuple[int, int, int]) -> tuple[int, int, int]:
    alpha = foreground[3]
    return tuple(
        round(foreground[index] * alpha + background[index] * (1 - alpha))
        for index in range(3)
    )


def check_contrast() -> tuple[list[str], str]:
    base, dark = load_css_variables()
    errors: list[str] = []
    checked = 0

    for mode, variables in (("浅色", base), ("暗色", dark)):
        for label, foreground_name, background_name, base_name in CONTRAST_PAIRS:
            try:
                foreground = parse_color(resolve_value(variables[foreground_name.lstrip("-")], variables))
                background = parse_color(resolve_value(variables[background_name.lstrip("-")], variables))
                if base_name:
                    background = (*blend(background, parse_color(resolve_value(variables[base_name.lstrip("-")], variables))), 1.0)
                if foreground[3] < 1:
                    foreground = (*blend(foreground, background), 1.0)
            except KeyError as exc:
                errors.append(f"{mode} {label} 缺少 CSS 变量 {exc}")
                continue
            except GateError as exc:
                errors.append(f"{mode} {label}：{exc}")
                continue
            checked += 1
            ratio = contrast_ratio(foreground[:3], background[:3])
            status = "PASS" if ratio >= 4.5 else "FAIL"
            print(f"  {status}  {mode} {label}  {ratio:.2f}:1")
            if ratio < 4.5:
                errors.append(f"{mode} {label} 对比度 {ratio:.2f}:1 < 4.5:1")

    return errors, f"{checked} 组 CSS 变量配色"


# --------------------------------------------------------------------------- #
# 入口
# --------------------------------------------------------------------------- #

def print_errors(title: str, errors: list[str]) -> None:
    if not errors:
        return
    print(f"{title}：{len(errors)} 个问题")
    for error in errors[:50]:
        print(f"  - {error}")
    if len(errors) > 50:
        print(f"  ... 其余 {len(errors) - 50} 个省略")


def main() -> int:
    parser = argparse.ArgumentParser(description="渲染官网版本信息并执行站点门禁")
    parser.add_argument("--check", action="store_true", help="只检查，不写回文件；失败退出 1")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="更新清单根地址")
    parser.add_argument("--manifest-dir", help="离线模式：读取 {product}.json")
    args = parser.parse_args()

    try:
        manifests = load_manifests(args.base_url, args.manifest_dir)
        validate_manifests(manifests)
    except GateError as exc:
        print(f"清单错误：{exc}", file=sys.stderr)
        return 2

    if not args.check:
        renders = collect_renders(manifests)
        apply_renders(renders)
        errors, summary = check_manifest_fields(manifests)
        errors += check_docs_current(manifests)
        if errors:
            print_errors("渲染结果校验失败", errors)
            return 1
        print(f"渲染完成：{summary}；文档页当前版本已对齐 manifest")
        return 0

    print("站点门禁 --check")
    failures = 0

    print("\n[1/4] 生成结果与 manifest 字段")
    renders = collect_renders(manifests)
    if renders:
        failures += len(renders)
        for item in renders:
            relative = item["path"].relative_to(ROOT)
            print(f"  FAIL  {relative} 与 manifest 生成结果不一致")
            old_lines = item["original"].splitlines()
            new_lines = item["rendered"].splitlines()
            for index, (old, new) in enumerate(zip(old_lines, new_lines), 1):
                if old != new:
                    print(f"        {relative}:{index}")
                    break
    errors, summary = check_manifest_fields(manifests)
    errors += check_docs_current(manifests)
    if errors:
        failures += len(errors)
        print_errors("  字段校验", errors)
    if not renders and not errors:
        print(f"  PASS  {summary}；文档页当前版本与 manifest 一致")

    print("\n[2/4] 站内链接")
    errors, summary = check_links()
    if errors:
        failures += len(errors)
        print_errors("  链接检查", errors)
    else:
        print(f"  PASS  {summary}")

    print("\n[3/4] 禁用 JS 静态冒烟")
    errors, summary = check_no_js()
    if errors:
        failures += len(errors)
        print_errors("  无 JS 冒烟", errors)
    else:
        print(f"  PASS  {summary}；移动导航回退规则存在")

    print("\n[4/4] CSS 变量对比度（阈值 4.5:1）")
    errors, summary = check_contrast()
    if errors:
        failures += len(errors)
        print_errors("  对比度", errors)
    else:
        print(f"  PASS  {summary} 均 ≥ 4.5:1")

    if failures:
        print(f"\n站点门禁失败：{failures} 项")
        return 1
    print("\n站点门禁通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
