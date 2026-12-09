<p align="center">
  <img src="./asset/readme/hero.svg" width="100%" alt="Twitter / X 推文转发：支持 Nitter 与 FxTwitter 的 AstrBot 插件，按会话独立投递至 QQ 与 Telegram">
</p>

<p align="center">
  <a href="https://github.com/AstrBotDevs/AstrBot"><img src="https://img.shields.io/badge/AstrBot-Plugin-2865db?style=flat-square" alt="AstrBot Plugin"></a>
  <a href="./metadata.yaml"><img src="https://img.shields.io/badge/Version-v1.17.0-1b50b9?style=flat-square" alt="Version v1.17.0"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+"></a>
  <a href="#平台差异"><img src="https://img.shields.io/badge/Platforms-QQ%20%7C%20Telegram-16815c?style=flat-square" alt="Platforms QQ and Telegram"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-238636?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <strong>
    <a href="#效果展示">效果展示</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#工作机制与核心特性">工作机制</a> ·
    <a href="#webui-订阅工作台">WebUI 工作台</a> ·
    <a href="#平台差异">平台差异</a> ·
    <a href="#聊天指令">聊天指令</a> ·
    <a href="#配置参考">配置参考</a>
  </strong>
</p>

---

将关注的 **X / Twitter** 推主更新按会话独立送到 **QQ** 或 **Telegram**：支持 `Nitter` 与 `FxTwitter` 双数据源增量轮询、聊天内链接解析、自动翻译、仿 X 时间线截图渲染，以及可视化 **Plugin Pages WebUI** 订阅管理。

## 效果展示

QQ 支持普通消息与合并转发，Telegram 按帖子发送文字、照片或分批相册；双平台均可开启**截图模式**，将推文与嵌套引用帖渲染为仿 X 官方风格的时间线卡片。

<table>
  <tr>
    <th width="44%">截图模式 · 仿 X 时间线卡片</th>
    <th width="56%">聊天推送 · 合并转发与自动译文</th>
  </tr>
  <tr>
    <td align="center" valign="middle">
      <a href="./asset/readme/tweet-screenshot-render.png">
        <img src="./asset/readme/tweet-screenshot-render.png" width="290" alt="截图模式将推文、多图网格与引用内容渲染为仿 X 深色时间线卡片（点击查看原图）">
      </a>
      <br>
      <sub>支持深浅色主题、引用帖嵌套与多图排版（点击查看原图）</sub>
    </td>
    <td align="center" valign="middle">
      <img src="./asset/readme/forward-delivery.png" width="430" alt="QQ 群聊中收到的推文合并转发推送消息">
      <br>
      <sub><strong>QQ 合并转发推送</strong> · 支持单条转发或轮询集体汇总</sub>
      <br><br>
      <img src="./asset/readme/translated-tweet.png" width="430" alt="自动翻译后的推文聊天消息">
      <br>
      <sub><strong>推文自动翻译</strong> · 可选 LLM 翻译或 FxTwitter 原生 X 翻译</sub>
    </td>
  </tr>
</table>

<details>
<summary><strong>展开查看聊天链接识别与指令批量关注效果</strong></summary>

<br>

<table>
  <tr>
    <th width="50%">聊天内自动链接识别</th>
    <th width="50%">指令批量关注推主</th>
  </tr>
  <tr>
    <td align="center" valign="top">
      <img src="./asset/readme/link-recognition.png" width="420" alt="在聊天中自动识别并解析 x.com 或 twitter.com 推文链接">
    </td>
    <td align="center" valign="top">
      <img src="./asset/readme/batch-follow.png" width="420" alt="在聊天中一次批量关注多个推主的输入与结果反馈">
    </td>
  </tr>
</table>

</details>

## 快速开始

1. **安装插件与依赖**

   将本仓库放入 AstrBot 的插件目录（`data/plugins/`），进入插件目录并在 AstrBot 运行所用的 Python 环境中安装依赖：

   ```bash
   pip install -r requirements.txt
   ```

2. **选择可用数据源并重载插件**

   在 AstrBot 中连接 QQ（`aiocqhttp`）或 Telegram（`telegram`）适配器，打开插件配置选择数据源后保存重载：
   - **FxTwitter 模式**：将 `twitter_data_provider` 设为 `fxtwitter`（默认接口 `https://api.fxtwitter.com`，无需额外部署即可拉取公开推文，也可指向自建实例）。
   - **Nitter 模式**（默认配置项）：需在 `twitter_nitter_url` 填写可用的自建或私有 Nitter 实例地址。

   > [!IMPORTANT]
   > 公共 Nitter 镜像站自 2026/08 起已普遍失效。若你没有自建 Nitter 实例，首次使用时建议直接将 `twitter_data_provider` 切换为 `fxtwitter`，避免因默认空镜像地址导致拉取失败。

3. **订阅推主并验收推送**

   在需要接收更新的群聊、私聊或 Telegram 话题中依次发送：

   ```text
   /推特关注 <用户名>
   /推特测试 <用户名>
   /推特列表
   ```

   新推主首次加入插件时，会以当前最新推文建立增量游标（`since_id`），不会刷屏补推旧帖；后续定时轮询将自动推送新发布的内容，想立即预览效果请使用 `/推特测试`。

## 工作机制与核心特性

<p align="center">
  <img src="./asset/readme/workflow.svg" width="100%" alt="推文处理流水线：双源增量拉取、会话过滤去重、翻译与截图渲染、按会话投递与游标提交">
</p>

- **严格会话隔离**：QQ 与 Telegram 的群聊、私聊及 Telegram 超级群话题各自维护独立订阅名单、总推送开关以及每位推主的 `R18` / `仅媒体` 筛选条件；单处取关或暂停不影响其他会话。
- **双源游标兼容与单轮限流**：`Nitter` 与 `FxTwitter` 共用增量游标，严格按**旧 → 新**顺序处理，切换数据源不会重复推送已送达推文；支持限制每位推主单轮最大推送条数，防止停机恢复后集中刷屏。
- **会话级失败补发**：按推主、会话 UMO 与推文 ID 记录处理回执。部分群发送失败或中途异常中断时，不会越过失败推文，下轮仅向尚未完成的会话精准补发。
- **多形态排版与降级保护**：支持文字、合并转发、深浅色 HTML 时间线截图、原图与视频直发，以及按会话转帖去重；截图渲染异常自动回退文本模式，代理预下载失败自动回退原始媒体 URL，视频超限或上传失败自动降级为链接。
- **按需链接解析与双通道翻译**：支持自动识别聊天中的 `twitter.com` / `x.com` 链接或仅指令触发解析；翻译可选 **LLM 翻译**（支持自定义提示词与 X Article 长文）或 **X 自带翻译**（仅 FxTwitter 数据源）。
- **Agent 推送历史检索**：可选开启 `twitter_recent_pushes` 工具，供对话大模型按需检索本会话最近成功推送的推文摘要，让机器人“知道”自己刚刚在群里发过什么动态。

## WebUI 订阅工作台

在支持 **Plugin Pages API** 的 AstrBot 版本中，可从 Dashboard 直接打开 **「Twitter 订阅管理」**，统一管理多平台会话订阅。

<p align="center">
  <img src="./asset/readme/webui-preview.png" width="100%" alt="使用模拟数据展示的 Twitter 订阅管理 WebUI 工作台">
  <br>
  <sub>上图使用本地模拟数据展示 WebUI 订阅管理界面</sub>
</p>

- **会话与全局控制**：支持搜索群聊与其他会话、调整全局轮询间隔、切换群级总推送开关、清空指定群订阅，或一键复制当前会话的完整推主名单。
- **单条与大批量导入**：选中会话后可单个或批量添加推主；批量输入支持换行、空格、逗号与分号分隔，单批最多 **100 个**不重复有效账号。执行途中可随时停止后续请求，已成功添加的订阅不会回滚。
- **每位推主独立筛选与推送记录**：支持随时切换单推主的 `推送`、`R18`、`仅媒体` 开关；点击推主可查看该会话最近 **5 条成功推送**的文字摘要、时间与原帖链接（持久化保存在订阅数据中，重载不丢失，不存储媒体文件；功能上线前的历史记录不补录）。
- **向后兼容**：旧版 AstrBot 若缺少 Plugin Pages API，插件主体仍可正常加载运行，所有订阅均可通过聊天指令完成管理。

## 平台差异

QQ 与 Telegram 共用相同的关注、测试与解析指令，投递与管理上的主要差异如下：

| 维度 | QQ（`aiocqhttp`） | Telegram（`telegram`） |
| --- | --- | --- |
| **订阅粒度** | 群聊、私聊 | 群聊、私聊、超级群话题（Topic） |
| **单帖消息形态** | 普通消息或合并转发 | 文字、单张照片或分批图片相册 |
| **集体转发模式** | 轮询结束后打包为合并转发消息 | 轮询结束后按帖依次发送 |
| **WebUI 群列表** | 自动读取机器人已加入的群聊 | 显示已有订阅的群及手动登记的群 |
| **视频直发默认上限** | `256 MB` | `50 MB`（可独立配置） |

- **Telegram 群组与话题登记**：受 Telegram Bot API 限制，WebUI 无法自动枚举机器人所在全部群聊。可在 WebUI 点击 **「添加 Telegram 群组」**，选择机器人并填写完整负数群 ID（如 `-1001234567890`，机器人须在群内且有发言权限）；手动登记的群组在暂无订阅时也会保留，清空订阅后可点击「删除群组」移除。超级群**话题订阅**需先在对应话题内通过聊天指令建立一次，随后即可在 WebUI 中管理；两平台的私聊订阅统一归入「其他会话」。
- **Telegram 多图与长文排版**：单条推文超过 10 张图片时自动分批发送相册；短正文与帖子链接直接附于首图说明（Caption），超长正文与视频单独发送。
- **Telegram 视频体积限制**：公共 Telegram Bot API 的视频上传上限为 [50 MB](https://core.telegram.org/bots/api#sendvideo)，对应 `twitter_telegram_video_max_size_mb` 默认值 `50`。超限时自动改发视频链接，上传失败尝试降级为链接，触发限流时自动等待冷却；若关闭 `twitter_send_media_separately`，则不再发送附加视频或降级链接。如需直发超过 50 MB 的视频，须自建启用 `--local` 参数的 Bot API 服务（[最高 2000 MB](https://core.telegram.org/bots/api#using-a-local-bot-api-server)）后再调高配置值，仅修改插件上限无法突破官方服务端限制。

## 聊天指令

除 `/推特清空订阅` 外，所有指令仅作用于**当前聊天会话**。`<用户名>` 填写推主账号 ID，关注时可带 `@`。

| 中文指令 | 英文别名 | 功能说明 |
| --- | --- | --- |
| `/推特关注 <用户名> [r18] [媒体]` | `/twitter_follow` | 关注推主；可选允许 `r18`、仅推送含`媒体`的推文 |
| `/推特批量关注 <用户1> <用户2> ... [r18] [媒体]` | `/twitter_batch_follow` | 批量关注多个推主，末尾选项应用于本次全部推主 |
| `/推特取关 <用户名>` | `/twitter_unfollow` | 取消当前会话对该推主的订阅 |
| `/推特批量取关 <用户1> <用户2> ...` | `/twitter_batch_unfollow` | 批量取消当前会话中的多个订阅 |
| `/推特列表` | `/twitter_list` | 查看当前会话订阅（QQ 合并转发，Telegram 分段文字） |
| `/推特推送 <开启\|关闭>` | `/twitter_push` | 开启或暂停当前会话的全部自动推送 |
| `/推特测试 <用户名>` | `/twitter_test` | 立即拉取并发送该推主的最新一条推文 |
| `/推特解析 <推文链接>` | `/twitter_parse` | 手动解析并发送指定 `x.com` / `twitter.com` 链接内容 |
| `/推特清空订阅` | `/twitter_clear_all` | 清空**所有会话**的订阅数据（需 AstrBot 管理员权限） |

> [!NOTE]
> `/推特列表` 每段最多包含 50 条订阅且正文不超过 1000 个字符（昵称较长时单段条数相应减少）；QQ 会将各段汇总为一条合并转发消息，Telegram 则逐段发送文字。

## 配置参考

在 AstrBot 插件配置页即可可视化修改以下选项。所有默认值均与 [`_conf_schema.json`](./_conf_schema.json) 保持一致，同时兼容旧版顶层扁平配置结构。

| 常用配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `twitter_data_provider` | `nitter` | 数据源选择：`nitter` 或 `fxtwitter` |
| `twitter_nitter_url` | 空 | 自定义 Nitter 镜像站地址（仅 `nitter` 模式使用） |
| `twitter_fxtwitter_api_base` | `https://api.fxtwitter.com` | FxTwitter API 地址（仅 `fxtwitter` 模式使用） |
| `twitter_poll_interval` | `5` | 自动轮询间隔（分钟），建议不低于 `3` |
| `twitter_poll_max_tweets_per_user` | `5` | 每位推主每轮最多推送条数（有效范围 `1–500`） |
| `twitter_text_render_mode` | `text` | 正文呈现方式：`text` 文字，或 `screenshot` 仿 X 截图 |
| `twitter_translate_enabled` | `false` | 是否自动翻译推文正文 |

<details>
<summary><strong>展开查看完整配置项清单（共 4 组 30 项）</strong></summary>

### 1. 基础设置（数据源与网络）

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `twitter_data_provider` | `nitter` | `nitter` 抓取 HTML；`fxtwitter` 读取 JSON API（切至 `fxtwitter` 后不访问 Nitter） |
| `twitter_fxtwitter_api_base` | `https://api.fxtwitter.com` | FxTwitter API 基础地址，末尾斜杠自动清理 |
| `twitter_nitter_url` | 空 | 自定义 Nitter 镜像站地址，如 `https://nitter.net` |
| `twitter_proxy` | 空 | 可选 HTTP / SOCKS5 代理，如 `http://127.0.0.1:7890` |
| `twitter_pre_download_media` | `false` | 配置代理后预下载推文图片与视频封面；失败时自动回退原始 URL |
| `twitter_poll_interval` | `5` | 轮询间隔（分钟），建议不低于 `3` |
| `twitter_poll_max_tweets_per_user` | `5` | 每位推主每轮最多按序推送条数（范围 `1–500`），剩余积压留待下轮 |

### 2. 消息格式

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `twitter_use_node` | `true` | QQ 单条推文使用合并转发；Telegram 按帖发送图片相册与文字 |
| `twitter_no_text` | `false` | 推文含媒体时不输出文字正文 |
| `twitter_text_render_mode` | `text` | `text` 文字推送，或 `screenshot` 仿 X 时间线截图 |
| `twitter_screenshot_theme` | `dark` | 截图主题：`dark` 暗色或 `light` 亮色（仅截图模式生效） |
| `twitter_send_media_separately` | `true` | 在正文或截图之外继续发送原图、视频及降级链接；关闭后仅保留正文或截图内预览 |
| `twitter_image_quality` | `orig` | 图片清晰度：`orig` 原图，或 `large` 缩略图 |
| `twitter_video_max_size_mb` | `256` | QQ 等非 Telegram 平台视频直发上限（MB），超限改发链接 |
| `twitter_telegram_video_max_size_mb` | `50` | Telegram 视频直发上限（MB），详见上方平台差异说明 |
| `twitter_collective_forward` | `false` | 轮询结束后统一发送；QQ 打包为合并转发，Telegram 逐帖发送（需同时开启 `twitter_use_node`） |
| `twitter_collective_max_authors` | `5` | QQ 集体转发单条消息最多包含的推主数，超出自动分组 |
| `twitter_include_tweet_link` | `true` | 在轮询推送、测试和解析消息末尾附带原帖链接 |

### 3. 内容过滤与工具

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `twitter_include_retweets` | `true` | 轮询与 `/推特测试` 时包含转帖；关闭后跳过转帖，测试时寻找最新非转帖 |
| `twitter_deduplicate_retweets` | `false` | 同一原帖被多位订阅推主转发时，每个会话仅推送首次 |
| `twitter_link_recognition_enabled` | `auto` | 链接解析模式：`auto` 自动识别、`command` 仅指令触发、`off` 关闭 |
| `twitter_agent_query_enabled` | `false` | 允许 Agent 调用 `twitter_recent_pushes` 读取本会话最近推送摘要 |

### 4. 翻译设置

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `twitter_translate_enabled` | `false` | 开启后自动将推文正文翻译为目标语言 |
| `twitter_translate_method` | `llm` | `llm` 使用大模型翻译，`x` 使用 X 自带翻译（旧配置默认使用 `llm`） |
| `twitter_translate_native_lang` | `zh` | X 翻译目标语言代码（如 `zh`、`ja`、`en`；仅选择 `x` 时显示） |
| `twitter_translate_target_lang` | `简体中文` | LLM 翻译目标语言（仅选择 `llm` 时显示） |
| `twitter_translate_provider_id` | 空 | 指定 LLM Provider；留空时按「当前会话 Provider → 第一个可用 Provider」自动选择 |
| `twitter_translate_timeout_seconds` | `60` | 单条推文翻译总时限（秒），超时未完成部分回退原文 |
| `twitter_translate_custom_prompt_enabled` | `false` | 启用自定义翻译 System Prompt（仅选择 `llm` 时显示） |
| `twitter_translate_custom_prompt` | 内置提示词 | 自定义翻译提示词，支持 `{target_lang}` 变量替换 |

**翻译机制补充**：X 自带翻译仅支持 `fxtwitter` 数据源，在 `nitter` 模式下不会执行翻译；当上游未返回译文或请求失败时保留原文，不会自动切换到 LLM。此外，上游接口不支持 **X Article 长文章正文翻译**，如需翻译长文章请选择 `llm` 方式并配置可用 Provider。

</details>

## 运行边界与使用须知

- **数据源部署与可用性**：
  - **Nitter**：公共镜像目前已不可用（2026/08/27）；自建实例可参考 [zedeus/nitter](https://github.com/zedeus/nitter) 及[本地部署教程](https://mib7kzqsrf5.feishu.cn/wiki/O1ztwWl3GiBc4AknKvIcyaKsnFb?from=from_copylink)。
  - **FxTwitter**：属于第三方公开 JSON API 而非 X 官方接口，其限流与可用性取决于上游服务；如需自主可控，可参考 [FxEmbed](https://github.com/FxEmbed/FxEmbed) 本地部署并将 `twitter_fxtwitter_api_base` 指向自建地址。
- **截图渲染服务**：启用 `screenshot` 模式时，推荐搭配 AstrBot 官方 `astrbot-t2i-service`（可使用官方公共服务或参考[文转图服务自部署文档](https://docs.astrbot.app/others/self-host-t2i.html)）。截图模式会在插件数据目录 `avatar_cache` 下维护最多 200 项、总计 `16 MiB` 的有界头像缓存，不包含推文原图或视频，也不受独立媒体发送开关影响。
- **历史补发与幂等边界**：
  - 已接纳进重试窗口的推文会按持久化回执持续尝试补发；但在停机期间尚未被接纳、且已被推主删除或滑出数据源分页范围的内容，不承诺补齐完整历史。
  - 外部消息发送与本地 KV 持久化无法跨系统原子化提交；若消息发出瞬间进程被强制终止或磁盘持续写入失败，下次恢复轮询时可能产生重复发送。

## 参考与反馈

- 本项目参考了 [nonebot-plugin-twitter](https://github.com/nek0us/nonebot-plugin-twitter) 的 Nitter 抓取思路，以及 [astrbot_plugin_rsshub](https://github.com/FlanChanXwO/astrbot_plugin_rsshub) 的订阅管理与 KV 存储模式。
- 项目代码由 Codex 辅助生成与持续迭代。使用中遇到问题欢迎提交 [Issue](https://github.com/Ars1027/astrbot_plugin_twitter/issues) 或 Pull Request，源码基于 [MIT License](./LICENSE) 开源。
