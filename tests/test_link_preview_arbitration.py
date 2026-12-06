"""Exercise QQ link preview arbitration through the plugin's event handlers."""

import asyncio
from collections import defaultdict
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from support.fakes import FakeContext, make_event


URL = "https://x.com/tester/status/123"
CANDIDATE = "424"
CLAIM = "282"
LOW, HIGH = 10001, 10002


class UnknownAction(RuntimeError):
    result = {"retcode": 1404}


class Reactions:
    """QQ reactions shared by clients with account-local message IDs."""

    def __init__(self, *, on_candidate=None, fault=None):
        self.users = defaultdict(set)
        self.calls = []
        self.on_candidate = on_candidate
        self.fault = fault

    def event(
        self, account=HIGH, *, message=1, platform="aiocqhttp", group="42", text=URL
    ):
        message_id = account * 1000 + message

        async def call_action(action, **params):
            self.calls.append(action)
            assert (int(params["self_id"]), int(params["message_id"])) == (
                account,
                message_id,
            )
            if action == "set_msg_emoji_like":
                emoji = str(params["emoji_id"])
                if self.fault == "unsupported_write":
                    raise UnknownAction
                if self.fault == "lost_write_ack":
                    self.users[message, emoji].add(account)
                    raise TimeoutError
                if self.fault != "invisible_claim" or emoji != CLAIM:
                    self.users[message, emoji].add(account)
                if emoji == CANDIDATE and self.on_candidate:
                    self.on_candidate(self.users)
                return (
                    None  # Some implementations only acknowledge the OneBot envelope.
                )

            assert action == "fetch_emoji_like"
            if self.fault == "unsupported_read" or (
                self.fault == "unsupported_after_write"
                and account in self.users[message, CANDIDATE]
            ):
                raise UnknownAction
            if self.fault == "malformed":
                return {}
            users = list(self.users[message, str(params["emojiId"])])
            # A pending reply can be delivered after another client's read of the same state.
            await asyncio.sleep(0)
            return {
                "result": 0,
                "isLastPage": True,
                "emojiLikesList": [{"tinyId": str(u)} for u in users],
            }

        event = make_event(
            f"{platform}:{'GroupMessage' if group else 'FriendMessage'}:{group}", text
        )
        event.get_platform_name = lambda: platform
        event.get_group_id = lambda: group
        event.get_self_id = lambda: str(account)
        event.message_obj = SimpleNamespace(message_id=str(message_id))
        event.bot = SimpleNamespace(api=SimpleNamespace(call_action=call_action))
        event.stop_event = Mock()
        return event


@pytest.fixture
def make_plugin(provider_plugin_module, monkeypatch):
    arbiter = import_module(
        f"{provider_plugin_module.__package__}.twitter_plugin.services.link_preview_arbiter"
    )
    monkeypatch.setattr(arbiter, "_REACTION_VISIBILITY_SECONDS", 0)

    def make():
        plugin = provider_plugin_module.TwitterPlugin(
            FakeContext([]), {"twitter_data_provider": "fxtwitter"}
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
async def test_simultaneous_paired_accounts_parse_once(make_plugin):
    reactions = Reactions()
    events = [reactions.event(account) for account in (HIGH, LOW)]
    results = await asyncio.gather(
        *(collect(make_plugin().on_message, event) for event in events)
    )

    assert reactions.users[1, CLAIM] & reactions.users[1, CANDIDATE] == {LOW, HIGH}
    assert results == [[], [(str(LOW), "123", False)]]
    for event in events:
        event.stop_event.assert_not_called()


@pytest.mark.asyncio
async def test_late_bot_skips_but_new_message_with_same_link_parses(make_plugin):
    reactions = Reactions()
    first, late = make_plugin(), make_plugin()
    assert await collect(first.on_message, reactions.event(HIGH)) == [
        (str(HIGH), "123", False)
    ]
    assert await collect(late.on_message, reactions.event(LOW)) == []
    assert await collect(late.on_message, reactions.event(LOW, message=2)) == [
        (str(LOW), "123", False)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "marks", [[(1, CANDIDATE)], [(1, CLAIM)], [(1, CANDIDATE), (2, CLAIM)]]
)
@pytest.mark.parametrize("during", [False, True], ids=["before", "during"])
async def test_unpaired_member_reactions_allow_preview(make_plugin, marks, during):
    def react(users):
        for member, emoji in marks:
            users[1, emoji].add(member)

    reactions = Reactions(on_candidate=react if during else None)
    if not during:
        react(reactions.users)
    assert await collect(make_plugin().on_message, reactions.event()) == [
        (str(HIGH), "123", False)
    ]


@pytest.mark.asyncio
async def test_another_account_pairs_while_candidate_registers(make_plugin):
    def finish_claim(users):
        users[1, CLAIM].add(HIGH)

    reactions = Reactions(on_candidate=finish_claim)
    reactions.users[1, CANDIDATE].add(HIGH)
    assert await collect(make_plugin().on_message, reactions.event(LOW)) == []
    assert LOW not in reactions.users[1, CLAIM]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform,group", [("aiocqhttp", ""), ("telegram", "42")])
async def test_private_and_other_platform_previews_bypass_reactions(
    make_plugin, platform, group
):
    reactions = Reactions()
    event = reactions.event(platform=platform, group=group)
    assert await collect(make_plugin().on_message, event) == [(str(HIGH), "123", False)]
    assert reactions.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command,wake", [("/推特解析", False), ("推特解析", True), ("twitter_parse", True)]
)
async def test_manual_command_never_reacts(make_plugin, command, wake):
    plugin, reactions = make_plugin(), Reactions()
    event = reactions.event(text=f"{command} {URL}")
    event.is_at_or_wake_command = wake
    assert await collect(plugin.on_message, event) == []
    event.stop_event.assert_not_called()
    assert await collect(plugin.parse_tweet_link, event) == [(str(HIGH), "123", True)]
    event.stop_event.assert_called_once()
    assert reactions.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", ["missing_api", "unsupported_read", "unsupported_write"]
)
async def test_unsupported_reactions_before_registration_allow_preview(
    make_plugin, fault
):
    event = Reactions(fault=fault).event()
    if fault == "missing_api":
        event.bot = None
    assert await collect(make_plugin().on_message, event) == [(str(HIGH), "123", False)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    ["malformed", "unsupported_after_write", "lost_write_ack", "invisible_claim"],
)
async def test_uncertain_result_skips_preview(make_plugin, fault):
    event = Reactions(fault=fault).event()
    assert await collect(make_plugin().on_message, event) == []
    event.stop_event.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,ready", [("https://example.com/tester/status/123", True), (URL, False)]
)
async def test_invalid_link_or_unready_provider_does_not_react(
    make_plugin, text, ready
):
    plugin, reactions = make_plugin(), Reactions()
    plugin._provider_ready = ready
    assert await collect(plugin.on_message, reactions.event(text=text)) == []
    assert reactions.calls == []
