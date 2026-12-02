"""用同一条 QQ 群消息的表情回应协调不同账号的自动解析。"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from astrbot.api import logger

# QQ 系统表情；不与 parser 插件的 289 / 124 共用。
_CANDIDATE_EMOJI = "424"  # 续标识
_CLAIM_EMOJI = "282"
_REACTION_VISIBILITY_SECONDS = 1.0

_CallAction = Callable[..., Awaitable[Any]]


class _ArbitrationError(RuntimeError):
    """无法从 QQ 消息回应确认解析权。"""


class _ReactionUnavailable(_ArbitrationError):
    """当前 OneBot 实现不支持此表情回应动作。"""


def is_qq_group_event(event: Any) -> bool:
    get_name = getattr(event, "get_platform_name", None)
    return (
        callable(get_name) and get_name() == "aiocqhttp" and bool(event.get_group_id())
    )


async def _reaction_users(call: _CallAction, emoji: str) -> set[int]:
    # aiocqhttp 解包 OneBot 响应的 data；此扩展还要求 data.result 为 0。
    data = await call(
        "fetch_emoji_like", emojiId=emoji, emojiType="1", count=20, cookie=""
    )
    status = data.get("result") if isinstance(data, dict) else None
    if type(status) is not int or status != 0:
        raise _ArbitrationError("fetch_emoji_like 返回失败或响应格式不正确")
    users = data.get("emojiLikesList")
    if not isinstance(users, list) or data.get("isLastPage") is not True:
        raise _ArbitrationError("fetch_emoji_like 未返回完整的回应列表")

    accounts = set()
    for user in users:
        try:
            account_id = int(str(user["tinyId"]))
        except (KeyError, TypeError, ValueError):
            raise _ArbitrationError("fetch_emoji_like 返回无效的回应账号") from None
        if account_id <= 0:
            raise _ArbitrationError("fetch_emoji_like 返回无效的回应账号")
        accounts.add(account_id)
    return accounts


async def _set_reaction(call: _CallAction, emoji: str) -> None:
    data = await call("set_msg_emoji_like", emoji_id=emoji, set=True)
    # Some implementations return only the successful OneBot envelope.
    # aiocqhttp returns None in that case; readback still has to prove the write.
    if data is None:
        return
    status = data.get("result") if isinstance(data, dict) else None
    if status is not True and not (type(status) is int and status == 0):
        raise _ArbitrationError("set_msg_emoji_like 返回失败或响应格式不正确")


async def claim_link_preview(event: Any) -> bool:
    """允许仲裁获胜的账号解析；扩展未实现时沿用原有解析。"""
    try:
        # 使用当前 OneBot 实现随事件给出的消息 ID，不在账号之间传递。
        message_id = int(
            str(getattr(getattr(event, "message_obj", None), "message_id", ""))
        )
        self_id = int(str(event.get_self_id()))
        if self_id <= 0:
            raise ValueError
    except (AttributeError, ValueError):
        logger.warning(
            "QQ 群推文链接仲裁失败，跳过自动解析: 缺少有效的消息 ID 或机器人账号"
        )
        return False

    api = getattr(getattr(event, "bot", None), "api", None)
    if not callable(getattr(api, "call_action", None)):
        logger.warning("QQ 群推文链接仲裁不可用，按原逻辑自动解析: 适配器没有 OneBot API")
        return True

    async def call(action: str, **params: Any) -> Any:
        try:
            # 同一反向 WebSocket 适配器可连接多个账号，显式指定发起调用的账号。
            return await api.call_action(
                action, message_id=message_id, self_id=self_id, **params
            )
        except Exception as exc:
            # aiocqhttp 的 ActionFailed 保留 OneBot 原始失败信封。
            result = getattr(exc, "result", None)
            if isinstance(result, dict) and result.get("retcode") == 1404:
                raise _ReactionUnavailable(f"OneBot 未实现 {action}") from None
            raise _ArbitrationError(
                f"{action} 调用失败 ({type(exc).__name__})"
            ) from exc

    candidate_written = False
    try:
        # 保留已写入的标记，使晚收到这条消息的账号不会开启新一轮仲裁。
        if await _reaction_users(call, _CANDIDATE_EMOJI) or await _reaction_users(
            call, _CLAIM_EMOJI
        ):
            return False

        await _set_reaction(call, _CANDIDATE_EMOJI)
        candidate_written = True
        await asyncio.sleep(_REACTION_VISIBILITY_SECONDS)
        candidates = await _reaction_users(call, _CANDIDATE_EMOJI)
        if self_id not in candidates:
            raise _ArbitrationError("未确认本账号的候选表情回应")
        if self_id != min(candidates) or await _reaction_users(call, _CLAIM_EMOJI):
            return False

        await _set_reaction(call, _CLAIM_EMOJI)
        await asyncio.sleep(_REACTION_VISIBILITY_SECONDS)
        if self_id != min(await _reaction_users(call, _CANDIDATE_EMOJI), default=None):
            raise _ArbitrationError("确认解析权时无法确定本账号仍为首位候选")
        claims = await _reaction_users(call, _CLAIM_EMOJI)
        if len(claims) != 1 or self_id not in claims:
            raise _ArbitrationError("未确认本账号有唯一的获胜表情回应")
    except _ArbitrationError as exc:
        if isinstance(exc, _ReactionUnavailable) and not candidate_written:
            logger.warning(f"QQ 群推文链接仲裁不可用，按原逻辑自动解析: {exc}")
            return True
        logger.warning(f"QQ 群推文链接仲裁失败，跳过自动解析: {exc}")
        return False
    return True
