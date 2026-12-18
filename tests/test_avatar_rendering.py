"""截图和 WebUI 浏览器回归测试。"""

import base64
import io
import os
import sys
from pathlib import Path
from threading import Thread

import pytest

from support.plugin_loader import ROOT
from webui_preview import PreviewHandler, ThreadingHTTPServer


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        try:
            instance = driver.chromium.launch(
                channel=os.getenv("TWITTER_TEST_BROWSER_CHANNEL") or None,
                headless=True,
            )
        except playwright.Error as exc:
            if os.getenv("GITHUB_ACTIONS") == "true":
                raise
            pytest.skip(f"未安装可用的测试浏览器: {exc}")
        yield instance
        instance.close()


def test_webui_dom(browser):
    with ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with browser.new_page() as page:
                page.goto(f"http://127.0.0.1:{server.server_port}/?review-tests=1")
                result = page.locator("#review-test-results[data-result]")
                assert result.get_attribute("data-result") == "passed", result.inner_text()
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("avatar_state", ["cached", "missing", "decode-error"])
def test_avatar_rendering_has_no_broken_images_or_layout_changes(
    media_plugin_module, browser, tmp_path, theme, avatar_state
):
    jinja = pytest.importorskip("jinja2")
    pil = pytest.importorskip("PIL.Image")
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_plugin.twitter_renderer"]
    uri = (
        "data:image/png;base64,"
        + base64.b64encode((ROOT / "logo.png").read_bytes()).decode()
    )
    avatar = (
        uri
        if avatar_state == "cached"
        else (
            "data:image/png;base64,iVBORw0KGgo="
            if avatar_state == "decode-error"
            else None
        )
    )
    tweet = {
        "username": "author",
        "screen_name": "推文作者",
        "text": "正文第一行\n正文第二行",
        "avatar": avatar,
        "verified": True,
        "quote": {
            "username": "quoted",
            "author": "引用作者",
            "text": "引用正文",
            "avatar": avatar,
        },
    }
    context = renderer.build_tweet_card_context("author", tweet, theme=theme)
    template = jinja.Template(renderer.load_tweet_card_template())
    page = browser.new_page(
        viewport={"width": 1280, "height": 720}, device_scale_factor=1
    )
    try:
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.set_content(template.render(**context))
        page.evaluate("""async () => {
          await document.fonts.ready;
          await Promise.all([...document.images].map(img => img.decode().catch(() => {})));
        }""")
        frames = page.locator(".avatar-frame")
        assert frames.count() == 2
        assert frames.nth(0).bounding_box()["width"] == 72
        assert frames.nth(1).bounding_box()["width"] == 36
        assert page.locator(".shot").bounding_box()["width"] == 1140
        assert page.locator(".tools svg").bounding_box()["width"] == 36
        assert page.locator(".tools").evaluate("e => getComputedStyle(e).color") == (
            "rgb(231, 233, 234)" if theme == "dark" else "rgb(15, 20, 25)"
        )
        visible_images = page.locator(".avatar-frame img:visible")
        assert visible_images.count() == (2 if avatar_state == "cached" else 0)
        assert all(
            visible_images.nth(i).evaluate("img => img.naturalWidth > 0")
            for i in range(visible_images.count())
        )
        assert not requests
        assert page.evaluate("""() => {
          const card = document.querySelector('.shot').getBoundingClientRect();
          return [...document.querySelectorAll('.avatar-frame, .tweet-text, .quote-text')]
            .every(el => { const r = el.getBoundingClientRect();
              return r.left >= card.left && r.right <= card.right && r.bottom <= card.bottom; });
        }""")
        image_bytes = page.locator(".shot").screenshot()
        with pil.open(io.BytesIO(image_bytes)) as image:
            assert image.width == 1140
            assert len(image.convert("RGB").getcolors(image.width * image.height)) > 10
            assert image.convert("RGB").getpixel((114, 110)) == (
                (0, 0, 0) if theme == "dark" else (255, 255, 255)
            )
        output = Path(os.getenv("TWITTER_VISUAL_OUTPUT_DIR", str(tmp_path)))
        output.mkdir(parents=True, exist_ok=True)
        (output / f"{theme}-{avatar_state}.png").write_bytes(image_bytes)
        height = page.locator(".shot").bounding_box()["height"]
        options = renderer.tweet_card_render_options(context)
        assert options["clip"]["height"] >= height
        # 用同一模板、同一文本对比缓存头像和占位，尺寸不能因加载结果变化。
        context["tweet"]["avatar"] = uri if avatar_state != "cached" else None
        context["tweet"]["quote"]["avatar"] = context["tweet"]["avatar"]
        page.set_content(template.render(**context))
        assert page.locator(".shot").bounding_box()["height"] == height
    finally:
        page.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_article_layout_retains_lists_escapes_html_and_fits_image(media_plugin_module, browser, theme):
    jinja = pytest.importorskip("jinja2")
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_plugin.twitter_renderer"]
    article = {
        "title": "标题 <script>bad()</script>", "cover": "", "preview_text": "", "url": "",
        "blocks": [
            {"type": "paragraph", "text": "正文", "spans": [{"text": "正文", "bold": True}]},
            {"type": "ordered-list-item", "text": "一", "spans": [{"text": "一"}]},
            {"type": "ordered-list-item", "text": "二", "spans": [{"text": "二"}]},
        ],
    }
    uri = "data:image/png;base64," + base64.b64encode((ROOT / "logo.png").read_bytes()).decode()
    context = renderer.build_tweet_card_context("author", {
        "article": article, "article_lead": "附言", "images": [uri],
        "quote": {"username": "quoted", "text": "引用正文", "images": [uri]},
    }, theme=theme)
    page = browser.new_page(viewport={"width": 1140, "height": 400})
    try:
        page.set_content(jinja.Template(renderer.load_tweet_card_template()).render(**context))
        assert page.locator("script").count() == 0
        assert page.locator(".article-title").inner_text() == article["title"]
        assert page.locator(".article-list-marker").all_inner_texts() == ["1.", "2."]
        assert page.locator(".tweet-text").inner_text() == "附言"
        assert page.locator(".tweet-main > .media-grid, .quote-card").evaluate_all(
            "els => els.map(e => e.classList.contains('quote-card') ? 'quote' : 'main-media')"
        ) == ["main-media", "quote"]
        assert page.evaluate("""() => {
          const rect = selector => document.querySelector(selector).getBoundingClientRect();
          return rect('.tweet-main > .media-grid').bottom <= rect('.quote-card').top
            && rect('.quote-text').bottom <= rect('.quote-card .media-grid').top;
        }""")
        assert page.locator(".article-block span span").first.evaluate("e=>getComputedStyle(e).fontWeight") == "750"
        assert page.evaluate("""() => {
          const outer=document.querySelector('.shot').getBoundingClientRect();
          return [...document.querySelectorAll('.article-title,.article-block')].every(e=>{
            const r=e.getBoundingClientRect(); return r.right<=outer.right && r.bottom<=outer.bottom;
          });
        }""")
    finally:
        page.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("quoted", [False, True])
def test_article_pages_keep_numbers_and_visible_link_targets(media_plugin_module, browser, theme, quoted):
    jinja = pytest.importorskip("jinja2")
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_plugin.twitter_renderer"]
    url = "https://example.com/report.pdf?from=article&lang=zh"
    article = {"title": "列表", "cover": "", "url": "", "blocks": [
        {"type": "ordered-list-item", "text": "正文" * 180, "spans": [{"text": "正文" * 180}], "links": [url] if i == 6 else []}
        for i in range(8)
    ]}
    tweet = {"article": article} if not quoted else {"quote": {"article": article, "username": "quoted"}}
    context = renderer.build_tweet_card_context("author", tweet, theme=theme)
    template = jinja.Template(renderer.load_tweet_card_template())
    page = browser.new_page(viewport={"width": 1140, "height": 600})
    numbers, links = [], []
    try:
        contexts = renderer.tweet_card_page_contexts(context)
        assert len(contexts) > 1
        for item in contexts:
            page.set_content(template.render(**item))
            numbers.extend(page.locator(".article-list-marker").all_inner_texts())
            links.extend(page.locator(".article-block-links a").all_inner_texts())
            if page.locator(".article-block-links a").count():
                assert page.locator(".article-block-links a").get_attribute("href") == url
        assert numbers == [f"{i}." for i in range(1, 9)]
        assert links == [url]
    finally:
        page.close()
