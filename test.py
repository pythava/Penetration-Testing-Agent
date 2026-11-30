"""
pip install playwright beautifulsoup4 markdownify
playwright install chromium

사용:
    from web_inspector import inspect_url, to_markdown

    result = inspect_url("https://example.com")
    print(to_markdown(result))

    # 무한스크롤 페이지, 특정 요소 뜰 때까지 대기, 접근성 트리까지 필요하면
    result = inspect_url(
        "https://example.com",
        scroll=True,
        wait_selector="article",
        include_aria=True,
    )
"""

from urllib.parse import urljoin
from bs4 import BeautifulSoup
from markdownify import markdownify as _md
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

MAX_BODY_PREVIEW = 2000


# ---------------------------------------------------------------------------
# 내부 헬퍼
# ---------------------------------------------------------------------------

def _safe_text(body: bytes, limit: int = MAX_BODY_PREVIEW) -> str:
    try:
        text = body.decode("utf-8", errors="replace")
    except Exception:
        return "<binary>"
    return text if len(text) <= limit else text[:limit] + f"... <truncated, total {len(text)} chars>"


def _is_icon_element(tag) -> bool:
    """Material Icons 등 '아이콘 폰트' 요소 판별. 텍스트 콘텐츠가 아니라 아이콘 이름(ligature)이라
    실제 화면 텍스트로 취급하면 안 됨 (예: <mat-icon>account_circle</mat-icon>)."""
    if tag.name == "mat-icon":
        return True
    classes = " ".join(tag.get("class") or [])
    return any(k in classes for k in ("material-icons", "mat-icon", "icon-", "mdi-", "fa-"))


def _links_in(scope, base_url) -> list:
    abs_url = lambda u: urljoin(base_url, u) if u else None
    out, seen = [], set()
    for a in scope.find_all("a", href=True):
        href = abs_url(a["href"])
        text = a.get_text(strip=True)
        if href and href not in seen:
            seen.add(href)
            out.append({"text": text[:80], "href": href})
    return out


def _extract_dom(html: str, base_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    abs_url = lambda u: urljoin(base_url, u) if u else None

    title = soup.title.string.strip() if soup.title and soup.title.string else None

    # script/style/아이콘 폰트는 '텍스트'가 아니라 코드/장식이라 먼저 제거.
    # (nav/footer/form은 삭제하지 않고 따로 구조화해서 보존한다 — 통째로 날리면 메뉴나
    #  로그인 폼처럼 중요한 정보가 같이 사라지는 문제가 있었음)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    for tag in soup.find_all(_is_icon_element):
        tag.decompose()

    headings = [
        {"level": h.name, "text": h.get_text(strip=True)}
        for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
        if h.get_text(strip=True)
    ]

    # nav / footer 는 따로 뽑아서 보존 (메뉴 구조 파악용)
    nav_links = []
    for nav in soup.find_all("nav"):
        nav_links += _links_in(nav, base_url)

    footer_links = []
    for footer in soup.find_all("footer"):
        footer_links += _links_in(footer, base_url)

    links = _links_in(soup, base_url)

    forms = []
    for form in soup.find_all("form"):
        fields = [
            {"tag": inp.name, "name": inp.get("name"), "type": inp.get("type", inp.name)}
            for inp in form.find_all(["input", "select", "textarea"])
        ]
        forms.append({
            "action": abs_url(form.get("action")) or base_url,
            "method": (form.get("method") or "get").upper(),
            "fields": fields,
        })

    buttons, seen_btn_labels, seen_btn_keys = [], set(), set()
    button_like = soup.find_all("button") + soup.find_all(attrs={"role": "button"}) \
        + soup.find_all("input", attrs={"type": ["submit", "button"]})
    for b in button_like:
        label = (b.get_text(strip=True) or b.get("aria-label") or b.get("value") or "").strip()
        key = (label, b.get("type"))
        if label and key not in seen_btn_keys:
            seen_btn_keys.add(key)
            seen_btn_labels.add(label)
            buttons.append({
                "text": label,
                "type": b.get("type"),
                "aria_label": b.get("aria-label"),
            })

    # 본문 콘텐츠: nav/footer/form은 중복이라 뺴고, markdownify로 변환
    # (이미지 alt 텍스트까지 자연스럽게 살아남고, 사람이 읽기도 좋음)
    content_root = soup.find("main") or soup.find("article") or soup.body or soup
    content_soup = BeautifulSoup(str(content_root), "html.parser")
    for tag in content_soup.find_all(["nav", "footer", "form"]):
        tag.decompose()
    content_markdown = _md(str(content_soup), heading_style="ATX")
    content_markdown = "\n".join(
        ln.rstrip() for ln in content_markdown.splitlines() if ln.strip()
    ).strip()

    return {
        "title": title,
        "headings": headings,
        "links": links,
        "nav_links": nav_links,
        "footer_links": footer_links,
        "forms": forms,
        "buttons": buttons,
        "content_markdown": content_markdown,
    }


# ---------------------------------------------------------------------------
# 메인 함수
# ---------------------------------------------------------------------------

def inspect_url(
    url: str,
    headless: bool = True,
    timeout_ms: int = 15000,
    include_network: bool = True,
    scroll: bool = False,
    wait_selector: str | None = None,
    include_aria: bool = False,
) -> dict:
    """URL을 실제 브라우저로 렌더링해서 구조(DOM) + 동적 API 요청을 dict로 반환.

    - scroll=True: 무한스크롤/lazy-load 페이지에서 끝까지 스크롤하며 콘텐츠를 로드
    - wait_selector: 이 셀렉터가 나타날 때까지 추가로 대기 (예: "article", ".product-list")
    - include_aria=True: 접근성 트리(aria snapshot)도 같이 반환 (버튼/링크 구조를 토큰 적게 파악할 때 유용)
    """
    network_log = []
    pending = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_context().new_page()

        if include_network:
            page.on("request", lambda req: pending.__setitem__(req.url, {
                "method": req.method, "resource_type": req.resource_type,
                "url": req.url, "post_data": req.post_data,
            }))

            def on_response(response):
                req = response.request
                info = pending.get(req.url, {
                    "method": req.method, "resource_type": req.resource_type,
                    "url": req.url, "post_data": req.post_data,
                })
                if info["resource_type"] not in ("xhr", "fetch"):
                    return
                entry = {
                    "method": info["method"],
                    "url": info["url"],
                    "status": response.status,
                    "request_body": info.get("post_data"),
                }
                try:
                    entry["response_preview"] = _safe_text(response.body())
                except Exception as e:
                    entry["response_preview"] = f"<could not read body: {e}>"
                network_log.append(entry)

            page.on("response", on_response)

        error = None
        try:
            # 1) 먼저 domcontentloaded로 안전하게 이동, networkidle은 보너스로만 대기
            #    (계속 폴링/웹소켓 통신하는 사이트는 networkidle이 영영 안 와서 이렇게 분리)
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=min(10000, timeout_ms))
            except PWTimeout:
                pass

            if wait_selector:
                try:
                    page.wait_for_selector(wait_selector, timeout=10000)
                except PWTimeout:
                    pass

            if scroll:
                last_h = 0
                for _ in range(10):
                    h = page.evaluate("document.body.scrollHeight")
                    if h == last_h:
                        break
                    last_h = h
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(800)
                page.evaluate("window.scrollTo(0, 0)")

        except PWTimeout:
            error = "page load timeout - partial result"
        except Exception as e:
            error = str(e)

        aria_snapshot = None
        if include_aria:
            try:
                aria_snapshot = page.locator("body").aria_snapshot()
            except Exception as e:
                aria_snapshot = f"<could not read aria snapshot: {e}>"

        html = page.content()
        final_url = page.url
        browser.close()

    result = {
        "requested_url": url,
        "final_url": final_url,
        "error": error,
        "dom": _extract_dom(html, final_url),
        "api_calls": network_log,
    }
    if include_aria:
        result["aria_snapshot"] = aria_snapshot
    return result


def to_markdown(result: dict, max_chars: int | None = None) -> str:
    """inspect_url()의 결과 dict를 LLM이 읽기 좋은 마크다운 텍스트로 변환."""
    dom = result["dom"]
    lines = []

    lines.append(f"# {dom.get('title') or '(no title)'}")
    lines.append(f"- Requested URL: {result['requested_url']}")
    lines.append(f"- Final URL: {result['final_url']}")
    if result.get("error"):
        lines.append(f"- Error: {result['error']}")
    lines.append("")

    if dom["headings"]:
        lines.append("## Headings")
        for h in dom["headings"]:
            indent = "  " * (int(h["level"][1]) - 1)
            lines.append(f"{indent}- ({h['level']}) {h['text']}")
        lines.append("")

    if dom.get("nav_links"):
        lines.append("## Navigation")
        for l in dom["nav_links"]:
            lines.append(f"- [{l['text']}]({l['href']})")
        lines.append("")

    if dom["links"]:
        lines.append("## Links")
        for l in dom["links"]:
            lines.append(f"- [{l['text']}]({l['href']})")
        lines.append("")

    if dom.get("buttons"):
        lines.append("## Buttons")
        for b in dom["buttons"]:
            lines.append(f"- {b['text']}")
        lines.append("")

    if dom["forms"]:
        lines.append("## Forms")
        for f in dom["forms"]:
            lines.append(f"- {f['method']} {f['action']}")
            for field in f["fields"]:
                lines.append(f"  - {field['tag']} name=`{field['name']}` type=`{field['type']}`")
        lines.append("")

    if dom.get("footer_links"):
        lines.append("## Footer")
        for l in dom["footer_links"]:
            lines.append(f"- [{l['text']}]({l['href']})")
        lines.append("")

    if dom.get("content_markdown"):
        lines.append("## Page content")
        lines.append(dom["content_markdown"])
        lines.append("")

    if result.get("aria_snapshot"):
        lines.append("## Accessibility tree")
        lines.append("```")
        lines.append(result["aria_snapshot"])
        lines.append("```")
        lines.append("")

    api_calls = result.get("api_calls") or []
    if api_calls:
        lines.append("## API calls")
        seen = set()
        for c in api_calls:
            key = (c["method"], c["url"])
            if key in seen:
                continue
            seen.add(key)
            lines.append(f"### {c['method']} {c['url']}")
            lines.append(f"- status: {c['status']}")
            if c.get("request_body"):
                lines.append(f"- request body: `{c['request_body']}`")
            if c.get("response_preview"):
                lines.append("```")
                lines.append(c["response_preview"])
                lines.append("```")
        lines.append("")

    text = "\n".join(lines)
    return text[:max_chars] if max_chars else text

result = to_markdown(inspect_url("http://192.168.0.77:3000"))

print(result)