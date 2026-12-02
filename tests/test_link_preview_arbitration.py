"""Exercise QQ link preview arbitration through the plugin's event handlers."""

import asyncio
from collections import defaultdict
from importlib import import_module
import sys
from types import SimpleNamespace

import pytest

from support.fakes import FakeContext


URL = "https://x.com/tester/status/123"
GROUP_ID = 876543
CANDIDATE_EMOJI = "424"
CLAIM_EMOJI = "282"
BOT_IDS = (10001, 10002)


class UnknownAction(RuntimeError):
    result = {"status": "failed", "retcode": 1404, "message": "raw response"}


class SharedReactions:
    """Independent Bot APIs backed by the same QQ message reactions."""

    def __init__(self, *, simultaneous=False, fault=None):
        self.reactions = defaultdict(set)
        self.calls = []
        self.fault = fault
        self.simultaneous = simultaneous
        self.initial_reads = asyncio.Barrier(len(BOT_IDS))
        self.registrations = set()
        self.registered = asyncio.Event()

    def client(self, bot_id, *, empty_write_ack=False):
        async def call_action(action, **params):
            self.calls.append(action)
            assert str(params["self_id"]) == str(bot_id)
            # Model a OneBot implementation that assigns message IDs per account.
            message = int(params["message_id"]) - bot_id * 1000
            if action == "set_msg_emoji_like":
                emoji = str(params["emoji_id"])
                users = self.reactions[message, emoji]
                if self.fault == "write_unsupported":
                    raise UnknownAction
                if self.fault == "write_failed":
                    raise RuntimeError("reaction write failed")
                if self.fault == "write_rejected":
                    return {"result": 1}
                if not params.get("set", True):
                    users.discard(bot_id)
                    return {"result": 0}
                if self.fault != "write_not_applied" and not (
                    self.fault == "claim_invisible" and emoji == CLAIM_EMOJI
                ):
                    users.add(bot_id)
                if self.simultaneous and emoji == CANDIDATE_EMOJI:
                    self.registrations.add(bot_id)
                    if len(self.registrations) == len(BOT_IDS):
                        self.registered.set()
                    await self.registered.wait()
                return None if empty_write_ack else {"result": 0}

            assert action == "fetch_emoji_like", action
            assert str(params["emojiType"]) == "1"
            users = self.reactions[message, str(params["emojiId"])]
            if self.fault == "read_unsupported" or (
                self.fault == "read_unavailable_after_write" and self.reactions[message, CANDIDATE_EMOJI]
            ):
                raise UnknownAction
            if self.fault == "read_failed":
                raise RuntimeError("reaction read failed")
            if self.fault == "read_malformed":
                return {}
            # Both clients must see an empty message before either writes a
            # reaction; otherwise this is a staggered arrival test.
            if (
                self.simultaneous
                and str(params["emojiId"]) == CLAIM_EMOJI
                and not self.registered.is_set()
            ):
                await self.initial_reads.wait()
            return {
                "result": 0,
                "emojiLikesList": [
                    {"tinyId": str(user), "nickName": "", "headUrl": ""}
                    for user in sorted(users)
                ],
                "isFirstPage": True,
                "isLastPage": True,
                "cookie": "",
                "errMsg": "",
            }

        api = (
            SimpleNamespace()
            if self.fault == "missing_api"
            else SimpleNamespace(call_action=call_action)
        )
        return SimpleNamespace(api=api)


class Event:
    def __init__(
        self, bot_id, bot, *, message=1, platform="aiocqhttp", group=GROUP_ID, text=URL
    ):
        self.bot = bot
        self.message_str = text
        self.stopped = False
        self.platform = platform
        self.group = group
        self.bot_id = bot_id
        self.message_id = bot_id * 1000 + message
        message_type = "GroupMessage" if group else "FriendMessage"
        self.unified_msg_origin = (
            f"{platform}-{bot_id}:{message_type}:{group or 'sender'}"
        )
        self.message_obj = SimpleNamespace(
            message_id=str(self.message_id),
            raw_message={
                "message_id": self.message_id,
                "self_id": bot_id,
                "group_id": group,
                "time": 1_700_000_000,
            },
        )

    def get_platform_name(self):
        return self.platform

    def get_group_id(self):
        return str(self.group) if self.group else ""

    def get_self_id(self):
        return str(self.bot_id)

    def is_private_chat(self):
        return not self.group

    def stop_event(self):
        self.stopped = True


@pytest.fixture
def make_plugin(provider_plugin_module, monkeypatch):
    arbiter = import_module(
        f"{provider_plugin_module.__package__}.services.link_preview_arbiter"
    )
    monkeypatch.setattr(arbiter, "_REACTION_VISIBILITY_SECONDS", 0)

    def make(**content_filter):
        plugin = provider_plugin_module.TwitterPlugin(
            FakeContext([]),
            {"twitter_data_provider": "fxtwitter", "content_filter": content_filter},
        )
        plugin._provider_ready = True

        async def parse(event, match, *, report_errors):
            yield (event.get_self_id(), match.group(3), report_errors)

        plugin._handle_tweet_link = parse
        return plugin

    return make


async def collect(handler, event):
    return [result async for result in handler(event)]


@pytest.mark.asyncio
@pytest.mark.parametrize("accounts", [BOT_IDS, BOT_IDS[::-1]])
@pytest.mark.parametrize("empty_write_ack", [False, True])
async def test_simultaneous_bots_parse_once_independent_of_arrival_order(
    make_plugin, accounts, empty_write_ack
):
    reactions = SharedReactions(simultaneous=True)
    events = [
        Event(account, reactions.client(account, empty_write_ack=empty_write_ack))
        for account in accounts
    ]
    plugins = [make_plugin() for _ in accounts]

    results = await asyncio.wait_for(
        asyncio.gather(
            *(
                collect(plugin.on_message, event)
                for plugin, event in zip(plugins, events)
            )
        ),
        timeout=2,
    )

    assert reactions.registered.is_set()
    assert [reply for result in results for reply in result] == [
        (str(min(BOT_IDS)), "123", False)
    ]
    assert not any(event.stopped for event in events)


@pytest.mark.asyncio
async def test_single_bot_parses_late_bot_skips_but_new_message_with_same_link_parses(
    make_plugin,
):
    reactions = SharedReactions()
    # Start with the higher ID: a late lower-ID account cannot replace a confirmed winner.
    first, late = reversed(BOT_IDS)
    first_client, late_client = reactions.client(first), reactions.client(late)
    first_plugin, late_plugin = make_plugin(), make_plugin()
    first_event = Event(first, first_client)
    late_event = Event(late, late_client)
    new_message = Event(first, first_client, message=2)

    assert await collect(first_plugin.on_message, first_event) == [
        (str(first), "123", False)
    ]
    assert await collect(late_plugin.on_message, late_event) == []
    assert await collect(first_plugin.on_message, new_message) == [
        (str(first), "123", False)
    ]
    assert not any(event.stopped for event in (first_event, late_event, new_message))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["private", "telegram", "opt_out"])
async def test_only_enabled_qq_group_passive_previews_use_reactions(make_plugin, mode):
    reactions = SharedReactions()
    account = BOT_IDS[0]
    config = (
        {"twitter_link_preview_arbiter_enabled": False} if mode == "opt_out" else {}
    )
    plugin = make_plugin(**config)
    event = Event(
        account,
        reactions.client(account),
        group=None if mode == "private" else GROUP_ID,
        platform="telegram" if mode == "telegram" else "aiocqhttp",
    )

    assert await collect(plugin.on_message, event) == [(str(account), "123", False)]
    assert not event.stopped
    assert reactions.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command,wake_command",
    [("/推特解析", False), ("推特解析", True), ("twitter_parse", True)],
)
async def test_manual_command_never_reacts(make_plugin, command, wake_command):
    reactions = SharedReactions()
    account = BOT_IDS[0]
    plugin = make_plugin()
    event = Event(account, reactions.client(account), text=f"{command} {URL}")
    event.is_at_or_wake_command = wake_command

    assert await collect(plugin.on_message, event) == []
    assert not event.stopped
    assert await collect(plugin.parse_tweet_link, event) == [
        (str(account), "123", True)
    ]
    assert event.stopped
    assert reactions.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["missing_api", "read_unsupported", "write_unsupported"])
async def test_missing_reaction_extension_warns_and_preserves_passive_parsing(make_plugin, fault, monkeypatch):
    account = BOT_IDS[0]
    reactions = SharedReactions(fault=fault)
    plugin = make_plugin()
    event = Event(account, reactions.client(account))
    warnings = []
    monkeypatch.setattr(sys.modules["astrbot.api"].logger, "warning", warnings.append)

    assert await collect(plugin.on_message, event) == [(str(account), "123", False)]
    assert not event.stopped
    assert not any(reactions.reactions.values())
    assert any("按原逻辑自动解析" in message for message in warnings)
    assert not any("raw response" in message for message in warnings)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "read_unavailable_after_write",
        "read_failed",
        "read_malformed",
        "write_failed",
        "write_rejected",
        "write_not_applied",
        "claim_invisible",
    ],
)
async def test_unavailable_or_unconfirmed_reactions_skip_passive_parse(
    make_plugin, fault
):
    reactions = SharedReactions(fault=fault)
    account = BOT_IDS[0]
    plugin = make_plugin()
    event = Event(account, reactions.client(account, empty_write_ack=fault == "write_not_applied"))

    assert await collect(plugin.on_message, event) == []
    assert not event.stopped
    assert reactions.calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,ready", [("https://example.com/tester/status/123", True), (URL, False)]
)
async def test_invalid_link_or_unready_provider_does_not_react(
    make_plugin, text, ready
):
    reactions = SharedReactions()
    account = BOT_IDS[0]
    plugin = make_plugin()
    plugin._provider_ready = ready
    event = Event(account, reactions.client(account), text=text)

    assert await collect(plugin.on_message, event) == []
    assert reactions.calls == []
    assert not event.stopped
