import copy
import json
import sys

import httpx
import pytest

from support.plugin_loader import ROOT


FIXTURES = ROOT / "tests" / "fixtures"


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_provider_defaults_and_base_normalization(api_module):
    default_api = api_module.TwitterAPI()
    assert default_api.provider == "nitter"
    assert not default_api.is_ready

    fx_api = api_module.TwitterAPI(
        provider="fxtwitter",
        fxtwitter_api_base="https://api.fxtwitter.com///",
    )
    assert fx_api.provider == "fxtwitter"
    assert fx_api.fxtwitter_api_base == "https://api.fxtwitter.com"


def test_adapts_plain_text_status(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    result = api._adapt_fxtwitter_status(_fixture("fxtwitter_text_status.json"))

    assert result["status"] is True
    assert result["tweet_id"] == "1005"
    assert result["username"] == "tester"
    assert result["screen_name"] == "Test User"
    assert result["verified"] is True
    assert result["text"] == "plain text"
    assert result["stats"] == {
        "comments": "1",
        "retweets": "2",
        "likes": "3",
        "views": "4",
    }
    assert result["date"].startswith("2026-07-")
    assert result["url"] == "https://x.com/tester/status/1005"


def test_adapts_images_and_selects_highest_bitrate_video(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter", image_quality="large")
    image = api._adapt_fxtwitter_status(_fixture("fxtwitter_image_status.json"))
    video = api._adapt_fxtwitter_status(_fixture("fxtwitter_video_status.json"))

    assert image["images"] == ["https://pbs.twimg.com/media/photo.jpg?name=large"]
    assert video["videos"] == ["https://video.twimg.com/video/high.mp4"]
    assert video["video_previews"] == [
        {
            "poster": "https://pbs.twimg.com/video_thumb/v1.jpg",
            "duration": "01:05",
        }
    ]


def test_adapts_retweet_quote_sensitive_and_missing_fields(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    retweet = api._adapt_fxtwitter_status(_fixture("fxtwitter_retweet_status.json"))
    quoted = api._adapt_fxtwitter_status(_fixture("fxtwitter_quote_status.json"))
    sensitive = api._adapt_fxtwitter_status(_fixture("fxtwitter_sensitive_status.json"))
    missing = api._adapt_fxtwitter_status(
        _fixture("fxtwitter_missing_fields_status.json")
    )

    assert retweet["username"] == "original"
    assert retweet["retweet"] == {
        "retweeter_username": "retweeter",
        "retweeter_screen_name": "Retweeter",
    }
    assert quoted["quote"]["username"] == "quoted"
    assert quoted["quote"]["text"] == "quoted text"
    assert quoted["quote"]["images"] == [
        "https://pbs.twimg.com/media/quoted.jpg?name=orig"
    ]
    assert sensitive["is_r18"] is True
    assert missing["status"] is True
    assert missing["screen_name"] == ""
    assert missing["images"] == []
    assert missing["quote"] is None


@pytest.mark.asyncio
async def test_timeline_cursor_since_id_order_dedup_and_cache(api_module):
    api = api_module.TwitterAPI(
        provider="fxtwitter", fxtwitter_max_pages=4, fxtwitter_max_items=100
    )
    page1 = _fixture("fxtwitter_timeline_page1.json")
    page2 = _fixture("fxtwitter_timeline_page2.json")
    # page1 已包含页内重复；这里同时覆盖跨页重复，不再单独构造同一流程。
    page2["results"].insert(0, copy.deepcopy(page1["results"][0]))
    calls = []

    async def request(_path, params=None, retries=2):
        calls.append(dict(params or {}))
        return page2 if params and params.get("cursor") == "page-2" else page1

    api._request_fxtwitter_json = request
    items = await api.get_user_timeline_items("tester", since_id="101")

    assert [item["tweet_id"] for item in items] == ["102", "103", "104", "105"]
    assert len(calls) == 2
    assert calls[1]["cursor"] == "page-2"
    assert items[2]["is_retweet"] is True
    assert items[2]["username"] == "original"
    assert items[2]["retweeter_username"] == "tester"
    assert "999" not in api._status_cache

    cached = await api.get_tweet("original", "104")
    assert cached["status"] is True
    assert cached["retweet"] is None
    assert "reposted_by" not in api._status_cache["104"]


@pytest.mark.asyncio
async def test_timeline_discards_results_when_first_page_fails(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")

    async def request(_path, params=None, retries=2):
        return None

    api._request_fxtwitter_json = request

    with pytest.raises(api_module.FxTwitterTimelineError, match="首页请求失败"):
        await api.get_user_timeline_items("tester", since_id="101")
    assert api._status_cache == {}


@pytest.mark.asyncio
async def test_repeated_cursor_logs_page_and_redacted_cursor_reference(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    api.detailed_diagnostics = True
    page = _fixture("fxtwitter_timeline_page1.json")
    page["cursor"]["bottom"] = "secret-opaque-cursor"

    async def request(*_args, **_kwargs):
        return page

    api._request_fxtwitter_json = request
    with pytest.raises(api_module.FxTwitterTimelineError, match="分页游标重复"):
        await api.get_user_timeline_items("tester")
    logs = [message for _level, message in api_module.logger.messages if "[twitter:" in message]
    assert any("timeline.cursor.repeated" in line and "page=2" in line for line in logs)
    assert "secret-opaque-cursor" not in "\n".join(logs)
    assert api._status_cache == {}


@pytest.mark.asyncio
async def test_timeline_discards_partial_results_when_later_page_fails(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    page1 = _fixture("fxtwitter_timeline_page1.json")

    async def request(_path, params=None, retries=2):
        return None if params and params.get("cursor") else page1

    api._request_fxtwitter_json = request

    with pytest.raises(api_module.FxTwitterTimelineError, match="第 2 页请求失败"):
        await api.get_user_timeline_items("tester", since_id="101")
    assert api._status_cache == {}


@pytest.mark.asyncio
async def test_timeline_page_limit_before_since_id_is_incomplete(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter", fxtwitter_max_pages=1)
    page1 = _fixture("fxtwitter_timeline_page1.json")

    async def request(_path, params=None, retries=2):
        return page1

    api._request_fxtwitter_json = request

    with pytest.raises(api_module.FxTwitterTimelineError, match="尚未找到上次游标"):
        await api.get_user_timeline_items("tester", since_id="101")
    assert api._status_cache == {}


@pytest.mark.asyncio
async def test_provider_clients_use_matching_request_headers(api_module):
    nitter_api = api_module.TwitterAPI(provider="nitter")
    fxtwitter_api = api_module.TwitterAPI(provider="fxtwitter")

    nitter_client = await nitter_api._get_client()
    fxtwitter_client = await fxtwitter_api._get_client()

    assert nitter_client.headers["user-agent"].startswith("Mozilla/5.0")
    assert "text/html" in nitter_client.headers["accept"]
    assert fxtwitter_client.headers["user-agent"].startswith(
        "AstrBot-Twitter-Plugin/"
    )
    assert fxtwitter_client.headers["accept"] == "application/json"

    await nitter_api.close()
    await fxtwitter_api.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type",
    [httpx.ConnectError, httpx.ReadTimeout],
)
async def test_transport_failure_rebuilds_client_during_retry(
    api_module,
    monkeypatch,
    error_type,
):
    def broken_handler(request):
        raise error_type(
            "proxy tunnel unavailable",
            request=request,
        )

    def recovered_handler(_request):
        return httpx.Response(
            200,
            json={"code": 200, "results": []},
        )

    broken_client = httpx.AsyncClient(
        transport=httpx.MockTransport(broken_handler)
    )
    recovered_client = httpx.AsyncClient(
        transport=httpx.MockTransport(recovered_handler)
    )

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(api_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(
        api_module.httpx,
        "AsyncClient",
        lambda **_kwargs: recovered_client,
    )

    api = api_module.TwitterAPI(provider="fxtwitter")
    api._client = broken_client
    payload = await api._request_fxtwitter_json(
        "2/profile/tester/statuses",
        retries=2,
    )

    assert payload == {"code": 200, "results": []}
    assert broken_client.is_closed
    assert api._client is recovered_client
    assert api.is_ready is True

    await api.close()
    assert recovered_client.is_closed


@pytest.mark.asyncio
async def test_stale_client_invalidation_does_not_close_replacement(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    stale_client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: None))
    api._client = stale_client

    assert await api._invalidate_client(stale_client) is True
    replacement = await api._get_client()
    assert await api._invalidate_client(stale_client) is False

    assert stale_client.is_closed
    assert api._client is replacement
    assert not replacement.is_closed
    await api.close()


@pytest.mark.asyncio
async def test_first_subscription_uses_maximum_id_from_first_page(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    page = _fixture("fxtwitter_timeline_page1.json")

    async def request(_path, params=None, retries=2):
        return page

    api._request_fxtwitter_json = request
    latest_ids = await api.get_user_newtimeline("tester")

    assert latest_ids == ["105"]


@pytest.mark.asyncio
async def test_initial_cursor_ignores_old_retweet_at_top_without_following_pagination(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    calls = []
    page = {"code": 200, "results": [
        {"type": "status", "id": "100", "author": {"screen_name": "original"},
         "reposted_by": {"screen_name": "tester"}},
        *[{"type": "status", "id": str(i), "author": {"screen_name": "tester"}}
          for i in (105, 104, 103)],
        {"type": "status", "id": "999", "is_pinned": True},
    ], "cursor": {"bottom": "next-page"}}

    async def request(_path, params=None, retries=2):
        calls.append(params)
        assert "cursor" not in params
        return page

    api._request_fxtwitter_json = request
    assert await api.get_user_newtimeline("tester") == ["105"]
    assert len(calls) == 1
    # 同一时间线里的既有内容不会在第一次轮询被当成新增。
    assert await api.get_user_timeline_items("tester", "105") == []


@pytest.mark.asyncio
async def test_initial_cursor_empty_page_is_valid(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")

    async def request(*_args, **_kwargs):
        return {"code": 200, "results": []}

    api._request_fxtwitter_json = request
    assert await api.get_user_newtimeline("tester") == []


@pytest.mark.asyncio
async def test_invalid_since_id_never_replays_history(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    called = False

    async def request(_path, params=None, retries=2):
        nonlocal called
        called = True
        return _fixture("fxtwitter_timeline_page1.json")

    api._request_fxtwitter_json = request
    items = await api.get_user_timeline_items("tester", since_id="corrupt")

    assert items == []
    assert called is False


@pytest.mark.asyncio
@pytest.mark.parametrize("followers", [{}, {"followers": 0}])
async def test_profile_health_check_and_client_close(api_module, followers):
    profile = _fixture("fxtwitter_profile.json")
    profile["user"].update(followers)
    timeline = _fixture("fxtwitter_timeline_page1.json")

    def handler(request):
        if request.url.path == "/2/profile/tester":
            return httpx.Response(200, json=profile)
        if request.url.path == "/2/profile/elonmusk/statuses":
            return httpx.Response(200, json=timeline)
        return httpx.Response(404, json={"code": 404})

    api = api_module.TwitterAPI(provider="fxtwitter")
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    )
    api._client = client

    user = await api.get_user_info("tester")
    available = await api.check_fxtwitter_available()

    assert user == {
        "status": True,
        "screen_name": "Test User",
        "bio": "profile bio",
        "user_name": "tester",
        **followers,
    }
    assert available is True
    assert api.is_ready is True
    assert await api._get_client() is client

    await api.close()
    assert client.is_closed
    assert api._client is None


@pytest.mark.asyncio
async def test_single_status_endpoint_supports_link_recognition(api_module):
    status = _fixture("fxtwitter_video_status.json")

    def handler(request):
        if request.url.path == "/2/status/1007":
            return httpx.Response(200, json={"code": 200, "status": status})
        return httpx.Response(
            404, json={"code": 404, "status": None, "message": "not found"}
        )

    api = api_module.TwitterAPI(provider="fxtwitter")
    api._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    found = await api.get_tweet("ignored-handle", "1007")
    missing = await api.get_tweet("tester", "9999")

    assert found["status"] is True
    assert found["username"] == "tester"
    assert found["videos"] == ["https://video.twimg.com/video/high.mp4"]
    assert missing["status"] is False
    assert missing["tweet_id"] == "9999"
    await api.close()


@pytest.mark.asyncio
async def test_rate_limit_api_error_and_invalid_json_are_safe(api_module):
    rate_limit = _fixture("fxtwitter_rate_limit.json")
    api_error = _fixture("fxtwitter_api_error.json")

    def handler(request):
        if request.url.path.endswith("/rate"):
            return httpx.Response(429, json=rate_limit, headers={"Retry-After": "60"})
        if request.url.path.endswith("/missing"):
            return httpx.Response(404, json=api_error)
        return httpx.Response(200, text="not-json")

    api = api_module.TwitterAPI(provider="fxtwitter")
    api._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    api.provider_ready = True
    assert await api._request_fxtwitter_json("rate") is None
    assert api.is_ready is False

    api.provider_ready = True
    assert await api._request_fxtwitter_json("missing") is None
    assert api.is_ready is True

    assert await api._request_fxtwitter_json("invalid") is None
    assert api.is_ready is False

    messages = [
        message for _level, message in sys.modules["astrbot.api"].logger.messages
    ]
    assert any("Retry-After=60" in message for message in messages)
    assert any("JSON 解码失败" in message for message in messages)
    await api.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [500, 502, 503, 504])
@pytest.mark.parametrize("ready", [False, True])
async def test_server_errors_preserve_provider_availability(api_module, status_code, ready):
    def handler(_request):
        return httpx.Response(status_code, json={"code": status_code})

    api = api_module.TwitterAPI(provider="fxtwitter")
    api.provider_ready = ready
    api._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    assert await api._request_fxtwitter_json("unavailable", retries=1) is None
    assert api.is_ready is ready
    await api.close()


@pytest.mark.asyncio
async def test_exhausted_transport_errors_leave_fresh_start_for_next_poll(
    api_module,
    monkeypatch,
):
    def handler(request):
        raise httpx.ProxyError("proxy unavailable", request=request)

    first_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    retry_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(api_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(
        api_module.httpx,
        "AsyncClient",
        lambda **_kwargs: retry_client,
    )

    api = api_module.TwitterAPI(provider="fxtwitter")
    api.provider_ready = True
    api._client = first_client

    assert await api._request_fxtwitter_json("failed", retries=2) is None
    assert api.is_ready is False
    assert api._client is None
    assert first_client.is_closed
    assert retry_client.is_closed

@pytest.mark.asyncio
async def test_native_translation_preserves_original_cache(api_module):
    api = api_module.TwitterAPI(provider="fxtwitter")
    original = _fixture("fxtwitter_text_status.json")
    api._cache_fxtwitter_status(original)
    before = copy.deepcopy(api._status_cache)

    def handler(request):
        assert request.url.path == "/2/status/1005"
        assert request.url.params["lang"] == "zh-cn"
        return httpx.Response(200, json={"code": 200, "status": {
            "type": "status", "text": "original",
            "translation": {"text": "主帖译文"},
            "quote": {"translation": {"text": "引用译文"}},
        }})

    api._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        assert await api.get_tweet_translation("tester", "1005", "zh-cn") == {
            "text": "主帖译文", "quote": {"text": "引用译文"},
        }
        assert api._status_cache == before
    finally:
        await api._client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [None, {"code": 404}, {"status": {
    "type": "status", "text": "原文", "translation": {"text": " "},
}}])
async def test_native_translation_missing_or_failed(api_module, payload):
    api = api_module.TwitterAPI(provider="fxtwitter")

    async def request(*_args, **_kwargs):
        return payload

    api._request_fxtwitter_json = request
    assert await api.get_tweet_translation("tester", "1005", "zh") is None


@pytest.mark.asyncio
async def test_nitter_translation_does_not_request(api_module):
    api = api_module.TwitterAPI(provider="nitter")

    async def request(*_args, **_kwargs):
        pytest.fail("Nitter must not request FxTwitter translation")

    api._request_fxtwitter_json = request
    assert await api.get_tweet_translation("tester", "1005", "zh") is None


def test_adapts_link_card_without_polluting_images(api_module):
    orig_api = api_module.TwitterAPI(provider="fxtwitter", image_quality="orig")
    large_api = api_module.TwitterAPI(provider="fxtwitter", image_quality="large")
    raw = _fixture("fxtwitter_card_status.json")

    orig_tweet = orig_api._adapt_fxtwitter_status(raw)
    large_tweet = large_api._adapt_fxtwitter_status(raw)

    assert orig_tweet["images"] == []
    assert orig_tweet["videos"] == []
    assert orig_tweet["card"] == {
        "url": "https://shito1825.fanbox.cc/posts/13034553",
        "title": "酔葵とまい｜紫藤唯",
        "description": "クリエイターの創作活動を支えるファンコミュニティ",
        "domain": "shito1825.fanbox.cc",
        "image": "https://pbs.twimg.com/card_img/13034553/preview?format=jpg&name=small",
        "has_image": True,
    }
    assert large_tweet["card"]["image"] == (
        "https://pbs.twimg.com/card_img/13034553/preview?format=jpg&name=large"
    )

    no_domain = copy.deepcopy(raw)
    no_domain["card"].pop("domain")
    no_domain["card"]["image"] = ""
    derived = orig_api._adapt_fxtwitter_status(no_domain)
    assert derived["card"]["domain"] == "shito1825.fanbox.cc"
    assert derived["card"]["has_image"] is False

    empty_card = copy.deepcopy(raw)
    empty_card["card"] = {"url": "", "title": "", "description": "", "domain": "ignored"}
    assert orig_api._adapt_fxtwitter_status(empty_card)["card"] is None

    quoted = orig_api._adapt_fxtwitter_status(
        {"type": "status", "id": "300", "author": {"screen_name": "q"}, "quote": raw}
    )
    assert quoted["quote"]["card"]["title"] == "酔葵とまい｜紫藤唯"
