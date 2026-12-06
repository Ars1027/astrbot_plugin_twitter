"""链接卡片提取、消息构建、截图渲染回归测试。"""

import copy
import json
import sys
from unittest.mock import AsyncMock

import httpx
import pytest

from support.fakes import MediaImage as Image, Plain, _message_settings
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
        "card": _sample_card(image=""),
    }
    chain = await service.build_message_chain("author", tweet)

    assert [type(part) for part in chain] == [Plain]
    text = chain[0].text
    assert "酔葵とまい｜紫藤唯" in text
    assert "shito1825.fanbox.cc" in text
    assert text.count(card_url) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["text", "screenshot"])
@pytest.mark.parametrize("with_article", [False, True])
async def test_card_display_without_separate_media(media_plugin_module, mode, with_article):
    service = _make_service(
        media_plugin_module, text_render_mode=mode, send_media_separately=False, pre_download_media=False,
    )
    tweet = {"text": "正文", "card": _sample_card()}
    if with_article:
        tweet["article"] = {"title": "长文标题", "blocks": []}
    else:
        tweet["text"] += " " + tweet["card"]["url"]
    service.html_render = AsyncMock(return_value="https://example.com/rendered.png")

    chain = await service.build_message_chain("author", tweet)

    if mode == "text":
        assert [type(part) for part in chain] == [Plain]
        assert chain[0].text.count(tweet["card"]["url"]) == (0 if with_article else 1)
        assert (tweet["card"]["title"] in chain[0].text) == (not with_article)
    else:
        assert [type(part) for part in chain] == [Image]
        context = service.html_render.call_args.args[1]
        assert context["tweet"]["card"] == (None if with_article else tweet["card"])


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

    prepared = await text_service.prepare_screenshot_media(tweet)
    assert tweet == original
    if should_fail:
        assert prepared["card"]["image"] == img_url
    else:
        assert prepared["card"]["image"].startswith("data:image/png;base64,")


def test_renderer_context_template_and_height_estimation(
    media_plugin_module, api_module
):
    jinja = pytest.importorskip("jinja2")
    renderer = sys.modules[f"{media_plugin_module.__package__}.twitter_plugin.twitter_renderer"]
    tweet = api_module.TwitterAPI(provider="fxtwitter")._adapt_fxtwitter_status(
        _card_fixture()
    )

    no_card_tweet = copy.deepcopy(tweet)
    no_card_tweet["card"] = None
    no_image_tweet = copy.deepcopy(tweet)
    no_image_tweet["card"]["image"] = ""

    ctx_none = renderer.build_tweet_card_context("shitoon189", no_card_tweet)
    ctx_text_only = renderer.build_tweet_card_context("shitoon189", no_image_tweet)
    ctx_full = renderer.build_tweet_card_context("shitoon189", tweet)

    assert ctx_full["tweet"]["card"] == tweet["card"]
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
    }
    assert tweet["quote"]["card"] == {
        "url": "https://quote.example.org/p",
        "title": "引用卡片标题",
        "description": "",
        "domain": "quote.example.org",
        "image": "",
    }

    assert article_tweet["status"] is True
    assert article_tweet["card"] is None
    assert article_tweet["quote"]["card"]["title"] == "嵌套引用卡片"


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
@pytest.mark.parametrize("external_card", [False, True])
async def test_nitter_video_download_is_not_a_card_target(
    api_module, media_plugin_module, external_card,
):
    video_url = "https://video.twimg.com/example.mp4"
    page_url = "https://example.org/launch"
    video = f"""
        <div class="attachments card"><div class="attachment">
          <video><source src="{video_url}"></video>
          <a class="video-download" href="{video_url}">Download</a>
        </div></div>"""
    if external_card:
        video = f"""
            <div class="card"><div class="card-container">{video}
              <a class="card-content-container" href="{page_url}">
                <h2 class="card-title">Launch report</h2>
              </a>
            </div></div>"""
    html = f'<div class="main-tweet"><div class="tweet-content media-body">Liftoff!</div>{video}</div>'
    api = api_module.TwitterAPI(nitter_url="https://nitter.test")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=html))
    ) as client:
        api._client = client
        tweet = await api.get_tweet("author", "100")

    assert tweet["videos"] == [video_url]
    if external_card:
        assert tweet["card"]["url"] == page_url
    else:
        assert tweet["card"] is None
    service = _make_service(media_plugin_module, text_render_mode="text", send_media_separately=False)
    chain = await service.build_message_chain("author", tweet)
    assert [type(part) for part in chain] == [Plain]
    assert "Liftoff!" in chain[0].text
    assert video_url not in chain[0].text
    assert (page_url in chain[0].text) == external_card
