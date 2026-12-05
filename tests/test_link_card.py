"""链接卡片提取、消息构建、截图渲染与配置兼容回归测试。"""

import copy
import json
import sys

import httpx
import pytest

from support.fakes import FakeContext, MediaImage as Image, Plain, _message_settings
from support.plugin_loader import ROOT


def _card_fixture():
    return json.loads(
        (ROOT / "tests" / "fixtures" / "fxtwitter_card_status.json").read_text(
            encoding="utf-8"
        )
    )


def _make_service(media_plugin_module, **overrides):
    class API:
        async def download_media(self, url):
            if "fail" in url:
                raise RuntimeError("download failed")
            return b"img-bytes:" + url.encode("utf-8")

        async def download_media_to_data_uri(self, url):
            if "fail" in url:
                raise RuntimeError("download failed")
            return "data:image/png;base64,ZmFrZQ=="

    async def render(*_args, **_kwargs):
        return "https://example.com/rendered.png"

    return media_plugin_module.TweetMessageService(
        object(),
        API(),
        render,
        _message_settings(media_plugin_module, **overrides),
    )


def _sample_card(**overrides):
    card = {
        "url": "https://shito1825.fanbox.cc/posts/13034553",
        "title": "酔葵とまい｜紫藤唯",
        "description": "クリエイターの創作活動を支えるファンコミュニティ",
        "domain": "shito1825.fanbox.cc",
        "image": "https://pbs.twimg.com/card_img/13034553/preview?format=jpg&name=small",
        "has_image": True,
    }
    card.update(overrides)
    return card


@pytest.mark.asyncio
async def test_text_chain_order_and_single_node_grouping(media_plugin_module):
    service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        include_tweet_link=True,
        pre_download_media=False,
    )
    tweet = {
        "tweet_id": "200",
        "username": "author",
        "screen_name": "Author",
        "text": "主帖正文",
        "images": ["https://example.com/main.jpg"],
        "videos": [],
        "quote": {
            "username": "quoted",
            "author": "Quoted",
            "text": "引用正文",
            "images": ["https://example.com/quote.jpg"],
            "videos": [],
            "card": _sample_card(title="引用卡片不应展示"),
        },
        "card": _sample_card(),
    }

    chain = await service.build_message_chain("author", tweet)

    assert chain.group_as_single_node is True
    assert [type(part) for part in chain] == [
        Plain,
        Image,
        Plain,
        Image,
        Plain,
        Image,
        Plain,
    ]
    assert "主帖正文" in chain[0].text
    assert chain[1].file == "https://example.com/main.jpg"
    assert "引用正文" in chain[2].text
    assert chain[3].file == "https://example.com/quote.jpg"
    assert "酔葵とまい｜紫藤唯" in chain[4].text
    assert "shito1825.fanbox.cc" in chain[4].text
    assert "https://shito1825.fanbox.cc/posts/13034553" in chain[4].text
    assert "引用卡片不应展示" not in chain[4].text
    assert chain[5].file == _sample_card()["image"]
    assert chain[6].text.strip() == "https://x.com/author/status/200"
    assert service.tweet_has_media({"card": _sample_card(), "images": [], "videos": []}) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["text", "screenshot"])
async def test_include_link_card_false_suppresses_card_in_both_modes(
    media_plugin_module, mode
):
    captured = []
    service = _make_service(
        media_plugin_module,
        text_render_mode=mode,
        include_link_card=False,
        pre_download_media=False,
    )

    async def render(_template, context, options=None):
        captured.append(context)
        return "https://example.com/rendered.png"

    service.html_render = render
    tweet = {
        "tweet_id": "201",
        "username": "author",
        "text": "正文",
        "images": [],
        "videos": [],
        "card": _sample_card(),
    }
    chain = await service.build_message_chain("author", tweet)

    if mode == "text":
        assert len(chain) == 1
        assert "酔葵とまい" not in chain[0].text
        assert "shito1825.fanbox.cc" not in chain[0].text
    else:
        assert len(captured) == 1
        assert captured[0]["tweet"]["card"] is None


@pytest.mark.asyncio
async def test_card_without_image_and_url_dedup(media_plugin_module):
    service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        include_tweet_link=False,
        pre_download_media=False,
    )
    card_url = "https://shito1825.fanbox.cc/posts/13034553"
    tweet = {
        "tweet_id": "202",
        "username": "author",
        "text": f"新刊发布 {card_url}",
        "images": [],
        "videos": [],
        "card": _sample_card(image="", has_image=False),
    }
    chain = await service.build_message_chain("author", tweet)

    assert [type(part) for part in chain] == [Plain]
    text = chain[0].text
    assert "酔葵とまい｜紫藤唯" in text
    assert "shito1825.fanbox.cc" in text
    assert text.count(card_url) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("article_key", ["article", "translated_article"])
async def test_article_takes_precedence_over_card(media_plugin_module, article_key):
    captured = []
    article_data = {
        "title": "长文标题",
        "preview_text": "摘要",
        "cover": "",
        "blocks": [{"type": "paragraph", "text": "长文内容", "spans": [{"text": "长文内容"}]}],
        "url": "https://x.com/i/article/999",
    }
    tweet = {
        "tweet_id": "203",
        "username": "author",
        "text": "正文",
        "images": [],
        "videos": [],
        "card": _sample_card(),
        "article": article_data,
    }
    if article_key == "translated_article":
        tweet["translated_article"] = copy.deepcopy(article_data)

    text_service = _make_service(
        media_plugin_module, text_render_mode="text", pre_download_media=False
    )
    text_chain = await text_service.build_message_chain(
        "author",
        tweet,
        translated_text="译文" if article_key == "translated_article" else None,
    )
    assert [type(part) for part in text_chain] == [Plain]
    assert "酔葵とまい" not in text_chain[0].text

    shot_service = _make_service(
        media_plugin_module, text_render_mode="screenshot", pre_download_media=False
    )

    async def render(_template, context, options=None):
        captured.append(context)
        return "https://example.com/rendered.png"

    shot_service.html_render = render
    await shot_service.build_message_chain(
        "author",
        tweet,
        translated_text="译文" if article_key == "translated_article" else None,
    )
    assert captured[0]["tweet"]["card"] is None


@pytest.mark.asyncio
async def test_send_media_separately_false_hides_thumbnail_only_in_text_mode(
    media_plugin_module,
):
    captured = []
    tweet = {
        "tweet_id": "204",
        "username": "author",
        "text": "正文",
        "images": [],
        "videos": [],
        "card": _sample_card(),
    }

    text_service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        send_media_separately=False,
        pre_download_media=False,
    )
    text_chain = await text_service.build_message_chain("author", tweet)
    assert [type(part) for part in text_chain] == [Plain]
    assert "酔葵とまい｜紫藤唯" in text_chain[0].text
    assert "https://shito1825.fanbox.cc/posts/13034553" in text_chain[0].text

    shot_service = _make_service(
        media_plugin_module,
        text_render_mode="screenshot",
        send_media_separately=False,
        pre_download_media=False,
    )

    async def render(_template, context, options=None):
        captured.append(context)
        return "https://example.com/rendered.png"

    shot_service.html_render = render
    shot_chain = await shot_service.build_message_chain("author", tweet)
    assert len(shot_chain) == 1
    assert captured[0]["tweet"]["card"]["has_image"] is True
    assert captured[0]["tweet"]["card"]["image"] == _sample_card()["image"]


@pytest.mark.asyncio
@pytest.mark.parametrize("should_fail", [False, True])
async def test_proxy_pre_download_for_card_thumbnail_in_both_modes(
    media_plugin_module, should_fail
):
    img_url = (
        "https://pbs.twimg.com/card_img/fail.jpg"
        if should_fail
        else "https://pbs.twimg.com/card_img/ok.jpg"
    )
    tweet = {
        "tweet_id": "205",
        "username": "author",
        "text": "正文",
        "images": [],
        "videos": [],
        "card": _sample_card(image=img_url),
    }
    original = copy.deepcopy(tweet)

    text_service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        pre_download_media=True,
        proxy="http://127.0.0.1:7890",
    )
    text_chain = await text_service.build_message_chain("author", tweet)
    img_parts = [part for part in text_chain if isinstance(part, Image)]
    assert len(img_parts) == 1
    if should_fail:
        assert img_parts[0].file == img_url
    else:
        assert getattr(img_parts[0], "data", None) == b"img-bytes:" + img_url.encode("utf-8")

    shot_service = _make_service(
        media_plugin_module,
        text_render_mode="screenshot",
        pre_download_media=True,
        proxy="http://127.0.0.1:7890",
    )
    prepared = await shot_service.prepare_screenshot_media(tweet)
    assert tweet == original
    if should_fail:
        assert prepared["card"]["image"] == img_url
    else:
        assert prepared["card"]["image"].startswith("data:image/png;base64,")


def test_renderer_context_template_and_height_estimation(
    media_plugin_module, api_module
):
    jinja = pytest.importorskip("jinja2")
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_renderer"]
    tweet = api_module.TwitterAPI(provider="fxtwitter")._adapt_fxtwitter_status(
        _card_fixture()
    )

    no_card_tweet = copy.deepcopy(tweet)
    no_card_tweet["card"] = None
    no_image_tweet = copy.deepcopy(tweet)
    no_image_tweet["card"]["image"] = ""
    no_image_tweet["card"]["has_image"] = False

    ctx_none = renderer.build_tweet_card_context("shitoon189", no_card_tweet)
    ctx_text_only = renderer.build_tweet_card_context("shitoon189", no_image_tweet)
    ctx_full = renderer.build_tweet_card_context("shitoon189", tweet)

    assert ctx_full["tweet"]["card"] == tweet["card"]
    assert renderer.build_tweet_card_context(
        "shitoon189", tweet, include_link_card=False
    )["tweet"]["card"] is None

    h_none = renderer.estimate_tweet_card_height(ctx_none)
    h_text_only = renderer.estimate_tweet_card_height(ctx_text_only)
    h_full = renderer.estimate_tweet_card_height(ctx_full)
    assert h_full > h_text_only > h_none

    options = renderer.tweet_card_render_options(ctx_full)
    assert "clip" in options
    assert options["clip"]["height"] == h_full

    html = jinja.Template(renderer.load_tweet_card_template()).render(**ctx_full)
    assert 'class="link-card"' in html
    assert 'class="link-card-media"' in html
    assert "shito1825.fanbox.cc" in html
    assert "酔葵とまい｜紫藤唯" in html
    assert "クリエイターの創作活動を支えるファンコミュニティ" in html


@pytest.mark.asyncio
async def test_screenshot_failure_falls_back_to_text_with_card(media_plugin_module):
    service = _make_service(
        media_plugin_module,
        text_render_mode="screenshot",
        send_media_separately=True,
        pre_download_media=False,
    )

    async def broken_render(*_args, **_kwargs):
        raise RuntimeError("t2i unavailable")

    service.html_render = broken_render
    tweet = {
        "tweet_id": "206",
        "username": "shitoon189",
        "screen_name": "紫藤唯",
        "text": "FANBOX更新しました！",
        "images": [],
        "videos": [],
        "card": _sample_card(),
    }

    chain = await service.build_message_chain("shitoon189", tweet)
    assert [type(part) for part in chain] == [Plain, Image]
    assert "酔葵とまい｜紫藤唯" in chain[0].text
    assert "https://shito1825.fanbox.cc/posts/13034553" in chain[0].text
    assert chain[1].file == _sample_card()["image"]


@pytest.mark.asyncio
async def test_nitter_extracts_link_card_and_ignores_article_and_nested_quote(
    api_module,
):
    api = api_module.TwitterAPI(nitter_url="https://nitter.test", image_quality="orig")
    html = """
    <div class="main-tweet">
      <a class="fullname">Author</a>
      <a class="username">@author</a>
      <div class="tweet-content media-body">主帖正文</div>
      <div class="card large">
        <a class="card-container" href="https://example.com/post/1">
          <div class="card-image"><img src="/pic/card_img%2Fmain.jpg"></div>
          <div class="card-content">
            <h2 class="card-title">主帖卡片标题</h2>
            <p class="card-description">主帖卡片摘要</p>
            <span class="card-destination">example.com</span>
          </div>
        </a>
      </div>
      <div class="quote">
        <a class="quote-link" href="/quoted/status/99"></a>
        <a class="fullname">Quoted</a>
        <a class="username">@quoted</a>
        <div class="quote-text">引用正文</div>
        <div class="card">
          <a class="card-container" href="https://quote.example.org/p">
            <h2 class="card-title">引用卡片标题</h2>
          </a>
        </div>
      </div>
    </div>
    """
    article_only_html = """
    <div class="main-tweet">
      <a class="fullname">Author</a>
      <a class="username">@author</a>
      <div class="tweet-content media-body">长文推文</div>
      <div class="article-card">
        <a class="card-container" href="/i/article/100">
          <img src="/pic/cover.jpg">
          <h2 class="card-title">文章标题</h2>
          <p class="card-description">文章摘要</p>
        </a>
      </div>
      <div class="quote">
        <a class="quote-link" href="/quoted/status/99"></a>
        <div class="quote-text">引用正文</div>
        <div class="card">
          <a class="card-container" href="https://nested.example.net/item">
            <h2 class="card-title">嵌套引用卡片</h2>
          </a>
        </div>
      </div>
    </div>
    """

    def handler(request):
        if request.url.path == "/author/status/100":
            return httpx.Response(200, text=html)
        if request.url.path == "/author/status/101":
            return httpx.Response(200, text=article_only_html)
        return httpx.Response(200, text="<article class='article-body'><p>正文</p></article>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        api._client = client
        tweet = await api.get_tweet("author", "100")
        article_tweet = await api.get_tweet("author", "101")

    assert tweet["status"] is True
    assert tweet["images"] == []
    assert tweet["card"] == {
        "url": "https://example.com/post/1",
        "title": "主帖卡片标题",
        "description": "主帖卡片摘要",
        "domain": "example.com",
        "image": "https://nitter.test/pic/card_img%2Fmain.jpg",
        "has_image": True,
    }
    assert tweet["quote"]["card"] == {
        "url": "https://quote.example.org/p",
        "title": "引用卡片标题",
        "description": "",
        "domain": "quote.example.org",
        "image": "",
        "has_image": False,
    }

    assert article_tweet["status"] is True
    assert article_tweet["card"] is None
    assert article_tweet["quote"]["card"]["title"] == "嵌套引用卡片"


@pytest.mark.parametrize(
    "config, expected",
    [
        ({}, True),
        ({"message_format": {"twitter_include_link_card": False}}, False),
        ({"twitter_include_link_card": False}, False),
        ({"message_format": {"twitter_include_link_card": False}, "twitter_include_link_card": True}, False),
    ],
)
def test_config_supports_grouped_and_legacy_flat_include_link_card(
    provider_plugin_module, config, expected
):
    plugin = provider_plugin_module.TwitterPlugin(FakeContext(), config)
    assert plugin.include_link_card is expected
    assert plugin.message_service.settings.include_link_card is expected


@pytest.mark.asyncio
async def test_shared_card_normalization_domain_fallback_and_has_image_gate(
    media_plugin_module,
):
    downloads = []

    class TrackingAPI:
        async def download_media_to_data_uri(self, url):
            downloads.append(url)
            return "data:image/png;base64,ZmFrZQ=="

    async def render(*_args, **_kwargs):
        return "https://example.com/rendered.png"

    text_service = media_plugin_module.TweetMessageService(
        object(),
        TrackingAPI(),
        render,
        _message_settings(
            media_plugin_module,
            text_render_mode="text",
            include_tweet_link=False,
            pre_download_media=False,
        ),
    )
    tweet = {
        "tweet_id": "207",
        "username": "author",
        "text": "正文",
        "images": [],
        "videos": [],
        "card": {
            "url": "https://example.org/item/1",
            "title": "无域名卡片",
            "description": "",
            "domain": "",
            "image": "https://pbs.twimg.com/card_img/ignored.jpg",
            "has_image": False,
        },
    }
    chain = await text_service.build_message_chain("author", tweet)
    assert [type(part) for part in chain] == [Plain]
    assert "example.org" in chain[0].text

    shot_service = media_plugin_module.TweetMessageService(
        object(),
        TrackingAPI(),
        render,
        _message_settings(
            media_plugin_module,
            text_render_mode="screenshot",
            pre_download_media=True,
            proxy="http://127.0.0.1:7890",
        ),
    )
    prepared = await shot_service.prepare_screenshot_media(tweet)
    assert downloads == []
    assert prepared["card"]["image"] == "https://pbs.twimg.com/card_img/ignored.jpg"


def test_height_estimation_aligns_url_only_and_image_only_cards(media_plugin_module):
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_renderer"]
    url_only = {
        "url": "custom://card-only",
        "title": "",
        "description": "",
        "domain": "",
        "image": "",
        "has_image": False,
    }
    image_only = {
        "url": "",
        "title": "",
        "description": "",
        "domain": "",
        "image": "https://pbs.twimg.com/card_img/only.jpg",
        "has_image": True,
    }
    image_with_domain = {**image_only, "domain": "example.com"}

    assert renderer._estimate_card_logical_height(url_only) == 14 + 2 + 24 + 20
    assert renderer._estimate_card_logical_height(image_only) == 14 + 2 + 288 + 1
    assert (
        renderer._estimate_card_logical_height(image_with_domain)
        > renderer._estimate_card_logical_height(image_only)
    )


@pytest.mark.asyncio
async def test_nitter_quote_preserves_card_none_when_card_extraction_fails(api_module):
    api = api_module.TwitterAPI(nitter_url="https://nitter.test")
    html = """
    <div class="main-tweet">
      <a class="fullname">Author</a>
      <a class="username">@author</a>
      <div class="tweet-content media-body">主帖</div>
      <div class="quote">
        <a class="quote-link" href="/quoted/status/99"></a>
        <div class="quote-text">引用</div>
      </div>
    </div>
    """

    def boom(*_args, **_kwargs):
        raise RuntimeError("card parse failure")

    api._extract_nitter_card = boom
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text=html))
    ) as client:
        api._client = client
        tweet = await api.get_tweet("author", "102")

    assert tweet["status"] is True
    assert tweet["card"] is None
    assert tweet["quote"]["card"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tweet_text",
    [
        "更新\nhttps://shito1825.fanbox.cc/posts/13034553",
        "更新\nshito1825.fanbox.cc/posts/13034553",
    ],
)
async def test_text_mode_omits_card_text_when_url_in_body_and_thumbnail_sent(
    media_plugin_module, tweet_text
):
    service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        include_tweet_link=False,
        send_media_separately=True,
        pre_download_media=False,
    )
    tweet = {
        "tweet_id": "208",
        "username": "shitoon189",
        "screen_name": "ﾄｼ",
        "text": tweet_text,
        "images": [],
        "videos": [],
        "card": _sample_card(title="酔葵とまい｜紫藤唯/ꜱʜɪᴛö｜pixivFANBOX"),
    }

    chain = await service.build_message_chain("shitoon189", tweet)
    assert [type(part) for part in chain] == [Plain, Image]
    assert "pixivFANBOX" not in chain[0].text
    assert "酔葵とまい" not in chain[0].text
    assert chain[1].file == _sample_card()["image"]


@pytest.mark.asyncio
async def test_text_mode_keeps_card_text_when_url_in_body_but_thumbnail_disabled(
    media_plugin_module,
):
    service = _make_service(
        media_plugin_module,
        text_render_mode="text",
        include_tweet_link=False,
        send_media_separately=False,
        pre_download_media=False,
    )
    tweet = {
        "tweet_id": "209",
        "username": "shitoon189",
        "text": "更新\nhttps://shito1825.fanbox.cc/posts/13034553",
        "images": [],
        "videos": [],
        "card": _sample_card(title="酔葵とまい｜紫藤唯/ꜱʜɪᴛö｜pixivFANBOX"),
    }

    chain = await service.build_message_chain("shitoon189", tweet)
    assert [type(part) for part in chain] == [Plain]
    assert "酔葵とまい｜紫藤唯/ꜱʜɪᴛö｜pixivFANBOX" in chain[0].text
    assert chain[0].text.count("https://shito1825.fanbox.cc/posts/13034553") == 1
