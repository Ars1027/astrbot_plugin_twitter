# AGENTS.md

## 项目说明

这是一个 AstrBot Twitter/X 推文订阅与转发插件，支持 Nitter 和
FxTwitter 两种数据源，以及自动轮询、链接解析、翻译、截图渲染、
媒体发送和订阅管理 WebUI。

修改代码前先阅读相关模块和现有测试，优先复用已有服务，不要重复实现
推文解析、消息构建或发送逻辑。

## 代码结构

- `main.py`：配置读取、服务组装、插件生命周期、AstrBot 指令与事件入口。
- `twitter_plugin/twitter_api.py`：两个数据源的统一 API 入口，共用 HTTP 客户端和媒体下载逻辑。
- `twitter_plugin/providers/nitter.py` 和 `twitter_plugin/providers/fxtwitter.py`：分别处理对应数据源的请求、分页和推文解析。
- `twitter_plugin/twitter_renderer.py`：截图模板数据整理。
- `twitter_plugin/twitter_webui.py`：Plugin Pages 后端接口。
- `twitter_plugin/services/subscription_service.py`：订阅 KV、并发写入、游标及转帖去重。
- `twitter_plugin/services/tweet_message_service.py`：翻译、文本排版、截图和媒体组件构建。
- `twitter_plugin/services/tweet_delivery_service.py`：普通消息、合并转发、视频发送及集体转发。
- `twitter_plugin/services/polling_service.py`：轮询、推文处理顺序及游标提交。
- `pages/` 与 `asset/`：WebUI 和截图模板资源。
- `tests/`：回归测试，不参与插件运行。

不要把已有 Service 的业务逻辑重新堆回 `main.py`。事件参数解析、
`AstrMessageEvent` 结果生成和服务编排可以保留在主类中。

## 兼容要求

- 保持现有配置键、默认值和分组结构，除非任务明确要求破坏性调整。
- 配置读取必须兼容旧版顶层扁平配置。
- 修改公开配置时同步更新 `_conf_schema.json` 和 README。
- AstrBot Schema 优先使用官方字段，例如 `options`、`labels` 和 `_special`。
- 保持现有 KV 键和数据结构，除非提供明确迁移方案。
- 缺少新版 Plugin Pages API 时，插件主体仍应能够加载。
- Nitter 与 FxTwitter 应尽量保持相同的推送和消息语义。
- 不新增依赖，除非现有标准库、AstrBot API 和项目依赖无法满足需求。

## 轮询与游标

- 新推文必须按旧到新处理。
- 成功发送或被配置明确跳过后，才能推进对应游标。
- 详情获取失败或主要消息发送失败时，不得越过失败推文。
- 集体转发必须在实际发送成功后才能提交候选游标。
- 切换 Nitter/FxTwitter 数据源后不得重复推送已处理推文。
- 已接纳的推文不得因分页失败、插件重载或部分发送失败丢失重试入口；
  尚未接纳且数据源已删除或不再返回的内容，不承诺补齐完整历史。
- 外部发送成功与本地 KV 保存无法原子化，修改时应尽量缩小可能重复发送的范围。

### 部分推送重试

- 按推主、会话 UMO 和推文 ID 保存处理确认，普通消息、单条合并转发和
  集体转发仅补发未完成的会话；WebUI 展示历史不作为重试依据。
- `twitter_subs` 中，`pending_delivery_ids` 是真实发送回执，
  `pending_skip_ids` 是配置跳过确认，`pending_tweet_items` 是作者重试窗口；
  三者均为可选字段，旧数据缺失时按空处理。
- 异常或取消时，在同一次 KV 写入中保存已确认结果与完整接纳窗口，
  包括没有任何成功回执的较旧条目，不能只从成功结果反推窗口。
- 每位推主每次最多接纳 500 条；窗口未完成前不接纳新批次。
  旧版已积累的超量回执保留并按批恢复，不通过截断回执限制容量。
- 恢复时合并窗口和孤立回执，按原帖 ID 从旧到新处理；旧 ID 已滑出
  时间线时仍可按 ID 获取详情，不能永久等待它重新出现在首页。
- 配置跳过不生成成功发送历史或转帖已发送记录。已发送、已确认跳过
  或当前明确暂停的会话，可以在缺少详情时完成处理；仍需发送的会话
  缺少详情时不得视为送达。
- 更新订阅时保留两类确认，提交游标时同步清理对应确认与窗口；
  取关时随订阅清理。正常成功路径保持发送历史与游标一次 KV 写入。

## 消息与媒体

- 普通消息和合并转发应尽量保持相同的正文排版。
- 图片可以保留在普通消息链中；视频继续按现有逻辑独立发送或降级为链接。
- 主要正文或截图发送失败时，不应把该推文视为成功送达。
- 附加媒体保持最佳努力策略，不要让单个媒体失败吞掉已构建的正文。
- 关闭独立媒体发送时，不发送原图、视频或媒体降级链接；截图中的媒体预览不受影响。
- 截图渲染失败必须回退到文本模式。
- 代理预下载失败时应回退到原始媒体 URL。
- 转帖去重只处理转帖，不处理引用帖，并按会话 UMO 记录。
- 转帖去重状态只能在对应会话成功发送后写入。
- 恢复真实发送回执所证明的转帖状态，先于当前转帖推送、去重及会话
  筛选开关；恢复失败时不得清除回执或推进对应游标。
- 同轮已排队的转帖尚未确认发送，不能成为永久去重跳过的依据；
  依赖该结果的作者须等待实际发送结果后再判定。

## 修改原则

- 保持改动范围紧凑，不顺便进行无关重构。
- 优先修复行为问题，再考虑抽象或代码风格。
- 复用现有数据模型、消息服务和发送结果契约。
- 不覆盖或回退工作区中与当前任务无关的修改。
- 新增用户功能时补充正常路径、失败路径和兼容路径的测试。
- 版本号和 CHANGELOG 仅在任务明确要求发布或更新版本时修改。

## 输出语言

- 所有 PR 审查结论、问题说明、行内评论、风险分析和修改建议必须使用简体中文。
- 文件路径、代码标识符、API 名称、配置键、命令和日志内容保持原文，不强制翻译。
- 严重级别标记（如 `P0`、`P1`、`P2`）可以保留，但其后的标题和说明必须使用中文。
- 即使 PR、提交信息或代码注释使用英文，审查回复仍应使用简体中文。

## Code Review

审查 PR 时优先检查：

1. 是否可能重复推送、漏推或错误推进 `since_id`。
2. 普通消息、合并转发、集体转发和媒体发送是否出现行为差异。
3. Nitter 与 FxTwitter 是否产生不一致的数据结构。
4. 旧配置、旧 KV 数据和旧版 AstrBot 是否仍可兼容。
5. 网络失败、限流、分页中断和适配器超时是否被误判为成功。
6. 缓存、临时文件或媒体下载是否可能无限增长或泄漏。
7. 新增测试是否真正覆盖问题，而不只是验证实现细节。
8. 订阅筛选或全局转帖开关变更后，真实发送回执是否仍可恢复，
   配置跳过和未发送条目是否被误记为已发送。
9. 中断写入、部分窗口缺失或较旧条目零成功时，是否丢失重试入口
   或让较新的游标越过失败项。

只报告能够说明实际影响的问题。不要仅因个人风格偏好提出大范围重构。

## 关键规则与执行机制

| 规则 | 执行机制 | 回归用例（可用 pytest -k 定位） |
| --- | --- | --- |
| 分组配置与旧扁平配置保持兼容 | `TwitterPlugin._load_settings` 统一读取 | `test_flat_and_grouped_provider_config_are_compatible` |
| 游标不能回退，达到推送上限时须与未处理尾部一起保存 | `SubscriptionService.commit_processed_tweets` 在同一锁内提交 | `test_cursor_updates_are_monotonic`、`test_poll_limit_retains_unseen_tail_after_reload` |
| 发送返回 False 时保留重试入口，跳过不能产生送达历史 | 发送层检查返回值，`DeliveredTweet` 和 `SkippedTweet` 分开保存 | `test_false_send_retains_cursor_and_recovers`、`test_config_skip_completes_acknowledged_window_without_tweet_details` |
| 时间线滑动或中断时保留已接纳窗口 | 部分保存和游标提交共用 `_merge_pending_items` | `test_failed_window_survives_sliding_timeline_and_provider_failure`、`test_interrupted_receipt_is_recoverable_when_later_window_write_fails` |
| FxTwitter 的零粉丝数须保留 | 解析时按字段是否存在判断 | `test_profile_health_check_and_client_close` |
| 相册发送后只清理本次创建的临时文件 | `_cleanup_materialized_files` 清理已登记路径 | `test_album_cleans_materialized_temp_files_but_keeps_local` |
| 浏览器从往返缓存恢复时刷新订阅页 | `pageshow` 处理和 CI 浏览器测试 | `test_webui_dom` |

## 验证

本地开发环境用 `python -m pip install -r requirements-dev.txt` 安装测试依赖，
用 `python -m playwright install chromium` 安装截图测试所需的浏览器。
修改 WebUI 时运行 `node --test tests/test_webui_batch.mjs`。

Python、配置或业务逻辑发生变化时运行：

```bash
python -m pytest -q -rs
ruff check .
python -m compileall -q main.py twitter_plugin
python -m json.tool _conf_schema.json
git diff --check
```

仅修改文档时至少运行：

```bash
git diff --check
```

测试失败时不要宣称修改已完成；说明失败项以及是否与当前改动有关。
