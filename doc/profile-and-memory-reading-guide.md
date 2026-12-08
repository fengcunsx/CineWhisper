# 慕语（CineWhisper） 画像与记忆链路：从消息缓存到用户画像

本文沿一次“用户在同一会话里连续聊电影，随后触发推荐和画像侧写”的场景，解释 慕语（CineWhisper） 怎样恢复会话、压缩历史、读取画像、暂存画像，以及在有外部结束/失活事件登记合并任务后，`ProfileMerger` 如何尝试把会话画像合并到用户画像。空闲 checker 只扫描已登记任务，不会自动发现所有会话。重点是 Python Agent 里的状态与执行位置，不展开前端，也不深入 Go 的缓存封装。

- **核对日期：** 2026-10-30。
- **分支：** `v1`。
- **HEAD：** `aa4b54ec82f0ec9981200d7b11e66780234dff4d`。
- **范围：** `ManagerSession`、`MsgCacheLayer`、Redis/PG 消息缓存、历史与 summary、`ProfileCache`、`ReflectAgentBuilder`、`ProfileGenerator`、`ProfileMerger` 和两套 PostgreSQL 数据归属。
- **不展开：** 前端、Go 端缓存协议和完整 RPC 生命周期；总览与相邻入口见 [总览索引](E:/movie/movieAGI/movieAGI/doc/movieagi-overview.md)、[Go 后端阅读指南](E:/movie/movieAGI/movieAGI/doc/go-backend-reading-guide.md)、[Python Agent 阅读指南](E:/movie/movieAGI/movieAGI/doc/python-agent-reading-guide.md) 和 [推荐链路阅读指南](E:/movie/movieAGI/movieAGI/doc/recommendation-reading-guide.md)。

工作区在该 HEAD 之外还有恢复运行、DeepSeek 和空元数据处理的未提交修改；本文按当前文件静态核对，不能把 HEAD 当作工作区快照，也不把本轮阅读当作运行、Redis 或数据库验证。源码中的连接配置和密钥不在本文复制。

## 0. 先记住一条主线

画像与记忆不是一次请求里直接“写进用户表”的副作用，而是两条相互关联的链路：

1. **消息记忆链路**：先从 Redis 恢复热数据；命中不足时从消息 PostgreSQL 加载，再回填 Redis；一次请求结束时，PG 记录必要的新消息，Redis 覆盖当前上下文。
2. **画像链路**：推荐读取持久用户画像和已经缓存/持久化的当前会话画像；反思 Agent 根据对话生成新标签，先放进 `ManagerSession` 的 pending 区域。`read_session_profile()` 只委托缓存层，不读取 pending，因此同一轮 `reflect → recommend` 不能立即看到刚生成的标签；只有 Manager 图返回后才 flush 到 session profile。之后还要有显式的会话结束/失活事件登记合并任务，`ProfileMerger` 才可能把 session profile 合并到 user profile。

```mermaid
flowchart TD
    A[请求进入 Manager] --> B[ManagerSession.load]
    B --> C{Redis 消息缓存有完整 session?}
    C -- 是 --> D[恢复 messages/theme/counters]
    C -- 否 --> E[消息 PG 查询 Theme + ConversationHistory]
    E --> F[回填 Redis]
    F --> D
    D --> G[上下文压缩/摘要/意图路由]
    G --> H{推荐或反思?}
    H -- 推荐 --> I[读取 user profile + 已缓存 session profile]
    H -- 反思 --> J[ReflectAgent 生成 tags]
    J --> K[ManagerSession pending profile]
    K -. 同轮读取不包含 pending .-> I
    I --> L[RecommendAgent]
    L --> M[Manager 图返回]
    M --> N[flush pending → SessionProfile PG + Redis]
    N --> O{有结束/失活事件登记任务?}
    O -- 否 --> P[保持 session profile，不自动扫描所有会话]
    O -- 是 --> Q[ProfileMerger 合并到 UserProfile]
    Q --> R[UserProfile: PG + Redis]
```

这张图只画“用户表达偏好并请求推荐”的路径；`reflect` 实际还可能路由到 `chat`，[Manager.py:120-142](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:120)。图要和“谁推进、状态改在哪里、什么条件算完成”一起读：`Manager` 推进一次请求，`ManagerSession` 持有会话计数和 pending profile，`MsgCacheLayer` 负责消息读写路由，`ProfileCache` 负责两个画像对象的读写，`ProfileMerger` 只在有登记任务时负责跨会话合并。中间任何一步失败，都不应被文档描述成“必然最终一致”；下面会单独列出可见的失败边界。

## 1. 从入口看：一次请求到底经过谁

外部入口创建或复用 `ManagerPool`，并把同一个 `MsgCacheLayer`、数据库 engine、FAISS 和 ALS 客户端交给 Manager。`createAgentPool` 明确把 `msg_url=MSG_URL` 和 `db_url=DB_URL` 分别传入缓存层，[movieAGI.py:11-30](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:11)。Manager 绑定一个 `ManagerSession` 后运行图；请求 finally 只把 Manager 放回池里，[movieAGI.py:42-55](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:42)。

`Manager` 自己不直接拼 Redis key，也不直接解析 `ConversationHistory`。它通过 session 的三个阶段协作：

| 阶段 | 推进者 | 改变的状态 | 完成条件 |
|---|---|---|---|
| 进入请求 | `Manager._initBuilder` → `ManagerSession.load` | 装载 `messages`、`theme_id`、`human_n`、`message_n` | 得到历史或标记 `newSession` |
| 图内处理 | `Manager` 的 intent/chat/recommend/reflect 节点 | 产生临时 summary、推荐上下文或 pending profile | 图分支返回结果 |
| 请求收尾 | 各业务节点调用 `save`；图返回后 `Manager.run` → `flush_profile` | 消息先按节点写入 PG/Redis；pending profile 之后才写 session profile | `run()` 返回最后一条消息、电影和 theme ID；两者不是同一事务 |
| 跨请求合并 | 只有外部结束/失活事件调用 `end_session`/`on_session_inactive` 并登记任务，checker 才会扫描 | session tags 尝试合并进 user tags | merge 成功并移除 pending task；没有登记任务就不发生 |

`Manager.run` 在 LangGraph 调用返回后才 flush pending profile，[Manager.py:181-200](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:181)。因此 “LLM 生成了画像” 和 “画像已经持久化” 是两个时刻；如果图调用抛错、进程在返回前退出，静态源码看不到 flush 被保证执行，这属于需要运行时策略补强的边界，而不是已验证的可靠语义。

## 2. `ManagerSession`：把一次会话的可变状态集中起来

`ManagerSession` 绑定 `user_id`、`session_id` 和一个抽象 `MsgCache`，同时维护 `theme_id`、`human_n`、`message_n`，[ManagerSession.py:7-24](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:7)。它还保存两个尚未落库的字段：`_pending_profile_tags` 和 `_pending_profile_text`。

### 2.1 读取：把 cache data 投影到 session

`load()` 调用统一缓存层的 `read()`，然后把返回的 counters 和 theme 放进 session，最后返回 `(messages, new_session)`，[ManagerSession.py:56-62](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:56)。这里的 `new_session=True` 只表示这套消息缓存没有找到既有会话；它不等于已经创建了 `Theme`。新主题要等 chat 或电影描述分支决定写入。

### 2.2 保存：summary 与最近两条消息分别处理

`save(response)` 接收完整上下文，但持久化时有两个动作：[ManagerSession.py:64-96](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:64)。

- 如果第一条消息的 ID 不是 `human`、`recommend` 或 `chat` 开头，它被当作 summary，改成 `summary_<idx>` 并以 `tag=True` 写入 PG。
- 随后只把 `response[-2:]` 作为本轮新增用户/助手消息写入 PG，并更新 `human_n`、`message_n`。
- 最后把完整 `response` 覆盖写到 Redis，供下一次请求快速恢复。

所以 Redis 是当前窗口的快照，PG 是消息增量与 summary 标记的持久记录；二者不是简单的“同一批写入”。`MsgCache` 抽象接口也把 `write_batch`（PG）和 `write`（覆盖热缓存）拆成两个操作，[MsgCache.py:24-80](E:/movie/movieAGI/movieAGI/agent/cache/MsgCache.py:24)。

### 2.3 pending profile：为什么反思结果不在节点内立即写库

`read_session_profile`、`set_pending_profile`、`flush_profile` 和 user profile 委托都集中在 session，[ManagerSession.py:26-54](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:26)。但 `read_session_profile()` 只调用缓存层读取已经存在的 session profile，[ManagerSession.py:28-30](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:28)；它不查看 `_pending_profile_tags`。Reflect Agent 只设置 pending 字段，`flush_profile` 才调用 `MsgCacheLayer.write_session_profile`，成功后清空 pending 字段，[ManagerSession.py:32-46](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:32)。另外，消息在 chat/movieDescribe 节点内调用 `save`，pending profile 则在 LangGraph 返回后由 `Manager.run` flush，[ManagerSession.py:64-96](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:64) 和 [Manager.py:181-200](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:181)；两者不是同一个事务。进程中断时 pending 字段也没有独立持久化。

## 3. `MsgCacheLayer`：消息 Redis 与消息 PG 的 cache-aside

`MsgCacheLayer` 是 Manager 看到的统一入口。构造时它分别创建 `RedisMsgCache`、`PgMsgCache` 和 `ProfileCache`，[MsgCacheLayer.py:43-69](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:43)。这里的 `ProfileCache` 虽然由同一层托管，但它不是消息缓存的另一种实现；画像有独立的 key 和表，后文单独说明。

### 3.1 触发与命中分支

一次 `session.load()` 的消息读流程是：

1. `MsgCacheLayer.read` 先调用 Redis。
2. 只有 `theme_id > 0` 且 `messages` 非空，才视为完整命中并直接返回。
3. 否则调用 PG；PG 有完整 theme 和消息时，把结果回写 Redis 后返回。
4. 两边都没有时，返回 `theme_id=-1`、空消息和 `new_session=True`。[MsgCacheLayer.py:91-129](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:91)

这个判断有一个重要细节：Redis 哈希存在不等于 session 可恢复。只有有正 theme ID 且有消息才会短路；空哈希、临时 theme 或空消息都会继续走 PG。

### 3.2 Redis 消息缓存保存什么

`RedisMsgCache` 使用 `msg_cache:{user_id}:{session_id}` 哈希，字段是 `theme_id`、`human_n`、`message_n` 和序列化后的 `messages`，[RedisMsgCache.py:27-37](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:27)。读取时刷新 TTL 并反序列化消息；Redis 异常或未命中只返回 `new_session=True` 的 `CacheData`，真正决定是否回退到 PG 的是上一层，[RedisMsgCache.py:75-100](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:75)。

写入是覆盖模式，不是逐条 append；单条和批量接口在 Redis 实现里直接 no-op，因为增量消息由 PG 实现处理，[RedisMsgCache.py:102-135](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:102)。创建 theme 时 Redis 先可以放临时 ID，`MsgCacheLayer.create_theme` 得到 PG 的真实 ID 后再调用 `set_theme_id`，[MsgCacheLayer.py:163-178](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:163)。

### 3.3 PG 消息记录、summary 与 theme

`PgMsgCache` 的职责是持久化 messages/themes、cache miss 加载和判断 session 是否存在，[PgMsgCache.py:22-30](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:22)。读取时先按用户和 session 找 `Theme`，再加载该 theme 上“最近一次 `tag=True` summary 之后”的 `ConversationHistory`，[PgMsgCache.py:39-90](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:39)。

消息被还原成 `HumanMessage`、`AIMessage` 或 `SystemMessage`，并根据 ID/idx 重新计算下一次的 counters，[PgMsgCache.py:92-129](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:92)。`write_batch` 将 summary 标记和最近消息写入 `ConversationHistory`，[PgMsgCache.py:149-167](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:149)；`create_theme` 只在 PG 创建真正的 `Theme` 行并返回其 ID，[PgMsgCache.py:169-187](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:169)。

### 3.4 三种“摘要”不要混为一谈

当前代码里至少有三种相关但不同的东西：

1. **`messages_summary`**：`Manager._initBuilder` 为意图识别和推荐提示临时生成的字符串；它服务于本次图执行。
2. **`summary` 消息**：`Manager._compressMessages` 在上下文超过 `contextWindow` 时，将前半窗口交给 summary Agent，返回一个 `AIMessage(id='summary')` 加上剩余消息，[Manager.py:144-161](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:144)。
3. **PG 中 `tag=True` 的 summary 记录**：`ManagerSession.save` 识别首条 summary 并写入，下一次 PG 恢复从它开始加载；它是持久化边界，不是每次都重新生成的摘要文本。

`_initBuilder` 还会在消息足够长时针对 light window 前的消息生成 `messages_summary`，[Manager.py:202-220](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:202)。因此阅读日志或 prompt 时看到“摘要”，要先确认它属于临时 prompt 字符串、内存消息，还是 PG 的 summary 标记。

## 4. 两个 PostgreSQL 数据库的实际归属

代码里容易因模型模块名误判。实际边界要看构造参数和 engine，而不是只看 `table.agent` 这个 Python 模块名：

| 数据归属 | 连接入口 | 主要表/模型 | 使用者 |
|---|---|---|---|
| 消息库（`MSG_URL`） | `PgMsgCache(msg_url=...)` | `Theme`、`ConversationHistory` | `PgMsgCache` 读写消息与主题 |
| 电影/画像库（`DB_URL`） | `ProfileCache(db_url=...)`、`ManagerPool(movieUrl=...)` | `MovieDetails`、`Ratings`、`UserProfile`、`SessionProfile` | 推荐、画像缓存和用户资料 |

`MsgCacheLayer` 同时把 `msg_url` 交给 `PgMsgCache`，把 `db_url` 交给 `ProfileCache`，[MsgCacheLayer.py:43-69](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:43)。`ProfileCache` 用 `DB_URL` engine 绑定 `SessionProfile` 和 `UserProfile`，[ProfileCache.py:62-85](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:62)，而 `PgMsgCache` 用 `MSG_URL` engine 操作 `Theme` 和 `ConversationHistory`，[PgMsgCache.py:14-39](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:14)。

因此 `table.agent.SessionProfile` 的名字不表示它自动属于消息库；在当前实现中，ProfileCache 用电影/画像库的 engine 读写它。这也是迁移文件注释特别写“对 movies database 执行”的原因。[001_add_session_profile.sql:1-9](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:1)

## 5. `ProfileCache`：session profile 与 user profile 的双层画像

`ProfileCache` 的抽象是“Redis 热缓存 + PG 持久层”，并为 session 和 user 分别设计 key：`session_profile:{user_id}:{session_id}` 与 `user_profile:{user_id}`，[ProfileCache.py:45-60](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:45)。两个画像都包含 `profile_tags`、`profile_text` 和更新时间，返回统一的 `ProfileData`，[ProfileCache.py:37-43](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:37)。

### 5.1 读取：Redis 优先，PG 回填

session 画像读取先查 Redis；命中后刷新 TTL 并返回。未命中时查 `SessionProfile`，找到后回填 Redis，再返回；两边都没有返回 `None`，[ProfileCache.py:95-136](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:95)。user 画像完全对应：先查 `user_profile`，未命中查 `UserProfile`，再把 `profile_tags` 和 `userProfile` 字段回填 Redis，[ProfileCache.py:239-279](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:239)。

### 5.2 写入：先 PG，后 Redis

session 写入先对 `SessionProfile` 做 upsert，PG commit 成功后再写 Redis；PG 失败会抛出，Redis 失败则保留 PG 数据等待下次回填，[ProfileCache.py:138-196](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:138)。user 写入也遵循同一顺序，区别是文本列叫模型字段 `userProfile`，而 Redis 统一叫 `profile_text`，[ProfileCache.py:281-336](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:281)。

这意味着“写入成功”的最小持久保证是 PG commit；但缓存一致性仍依赖下一次读取的回填，不能把 Redis 双写理解成事务。删除 session profile 也分 Redis 和 PG 两步，[ProfileCache.py:213-235](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:213)。

### 5.3 标签合并与文本投影

`merge_tags` 以 tag 的 SHA-256 作为去重 key；旧标签保留到 map，新标签若同 hash 则递增 `merge_count`，否则生成 `source=reflect`、`confidence=0.8` 等字段，[ProfileCache.py:368-404](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:368)。这不是自然语言语义相似合并，而是相同字符串的哈希去重；注释写的“语义去重”与实现不完全一致，阅读时应以实现为准。

`generate_profile_text` 先按 confidence 降序取前 20 个 tag，再拼成“用户特征: …”；没有 tag 时返回“未知用户”，[ProfileCache.py:406-415](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:406)。因此 `profile_tags` 是结构化事实累积，`profile_text` 是给 Agent/推荐提示消费的文本投影。

## 6. `ReflectAgentBuilder`：从当前对话生成 session profile

`ReflectAgentBuilder` 在 Manager 绑定 session 时创建，并持有 `session_cache`、user/session ID；它用结构化输出模型要求只生成用户观影画像，不做推荐，[ReflectAgent.py:15-63](E:/movie/movieAGI/movieAGI/agent/subagent/ReflectAgent.py:15)。

一次反思的执行顺序是：

1. 把摘要和最近消息交给 profile Agent，取 `structured_response` 的 `Profile.profile` 字符串列表。
2. 读取当前 session profile，拿到已有 `tags`。
3. 用 `ProfileCache.merge_tags` 合并新标签。
4. 用 `generate_profile_text` 生成文本投影。
5. 调用 `session_cache.set_pending_profile`，不在反思节点内直接写 PG/Redis。[ReflectAgent.py:65-94](E:/movie/movieAGI/movieAGI/agent/subagent/ReflectAgent.py:65)

```text
对话消息 + summary
        │
        ▼
ReflectAgent structured_response
        │  list[str]
        ▼
当前 SessionProfile tags ── merge_tags ──> 新 tags + profile_text
                                      │
                                      ▼
                         ManagerSession.pending（尚未落库）
```

这里的终点是 pending，不是 user profile。只有 Manager 图返回后，`Manager.run` 才调用 `flush_profile`；跨会话的 user profile 合并还要等待 ProfileMerger。

## 7. `ProfileGenerator`：推荐时读取持久画像

推荐分支需要一个可直接拼进 `RecommendState.userProfile` 的文本。`ProfileGenerator.load_persistence_profile` 先通过 `ProfileCache.read_user` 读取；没有 cache 或 cache 没有结果时，才直接查询 `UserProfile.userProfile`，[userProfile.py:12-42](E:/movie/movieAGI/movieAGI/agent/subagent/userProfile.py:12)。

`Manager.__recommendBuilder` 另外读取当前 session profile 的 `profile_text`，再把“持久 user profile + 当前 session profile”拼接到 `RecommendState`，[Manager.py:257-285](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257)。这里的 session profile 是通过 `ManagerSession.read_session_profile()` 读到的已缓存/持久化数据；它不会读取本轮 `ReflectAgent` 刚写入的 pending 字段，[ManagerSession.py:28-46](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:28)。因此，历史已保存的 session profile 可以影响当前推荐，但同一轮 `reflect → recommend` 新生成的标签要等 `Manager.run` 返回后 flush，不能声称立即拼进本轮推荐。

Manager 图确实允许 `intent → reflect → recommend`，但这是路由顺序，不等于 pending 已经持久化；`reflect` 也可能路由到 `chat`，[Manager.py:128-141](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:128)。这一区分是阅读“画像更新后推荐是否立刻生效”时的关键边界。

源码注释写“并行执行 profile 和 emotion 识别”，但当前实现只是创建两个 coroutine 对象，然后先 `await profile_task`、再 `await emotion_task`，没有 `create_task` 或 `gather`，[Manager.py:265-275](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:265)。这是静态阅读必须保留的差异：不能把注释中的并行当作已成立的时延保证。

推荐候选、FAISS/embedding、MCP/ALS、过滤和补召回的完整链路请回到 [推荐链路阅读指南](E:/movie/movieAGI/movieAGI/doc/recommendation-reading-guide.md)。

## 8. `ProfileMerger`：什么时候 session profile 进入 user profile

`ProfileMerger` 用 `(user_id, session_id)` 维护 pending task，并以 Redis `merge_lock:{user_id}:{session_id}` 防止同一会话同时合并；类本身默认 idle timeout 是 30 分钟、检查间隔 60 秒，[ProfileMerger.py:25-56](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:25)。但当前 `ManagerPool` 构造器默认把 `idle_timeout=300`（5 分钟）和 `merge_check_interval=60` 传进去，[ManagerPool.py:18-29](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:18)，所以按顶层装配应记录为“5 分钟空闲阈值、每 60 秒检查”。计时从 `add_merge_task` 创建 `MergeTask` 的 `created_at` 开始，[ProfileMerger.py:60-71](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:60)，不是从最后一条消息或最后一次活动自动计算。它有两个**设计上的**触发入口，但当前源码未证明外部事件已接线：

### 8.1 主动触发：会话结束

仓库里能确认的是 `ManagerPool.end_session` 的定义和注释，以及它把事件交给 `ProfileMerger.on_session_end`，[ManagerPool.py:121-126](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:121)；`movieAGI.py` 里只有一处被注释掉的调用示例，[movieAGI.py:121](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:121)。`on_session_end` 会开 daemon thread 和新的 asyncio event loop，调用 `trigger_merge`，[ProfileMerger.py:199-222](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:199)。但本轮 `rg` 未找到 gRPC/HTTP handler 调用 `end_session`；因此不能把“Go 端会在会话结束时调用”写成当前线上路径，只能写成预留接口/设计意图。即使被调用，daemon thread 的完成仍受进程生命周期影响。

### 8.2 空闲触发：先入队，之后扫描

`on_session_inactive` 只把任务加入 `_pending_tasks`，[ProfileMerger.py:199-205](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:199)。`start_idle_checker` 只周期性扫描已有 `pending` 任务中 `created_at` 超过阈值的项，再逐个调用 `trigger_merge`，[ProfileMerger.py:160-195](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:160)。`ManagerPool` 在创建池时配置 merger，并在 `createAgentPool` 启动空闲检查线程，[ManagerPool.py:41-49](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:41) 和 [movieAGI.py:23-30](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:23)，但启动 checker 不会替所有 session 自动登记任务，也不会扫描“全体会话最后消息时间”。本轮 `rg` 只看到 `on_session_inactive` 定义/内部相关引用，未找到 gRPC/HTTP 失活事件接线；没有 `add_merge_task`，checker 就没有该 session 可扫描。

### 8.3 合并内部：读取、累积、写回、移除任务

`_do_merge` 体现了预期的读取—合并—写回顺序，但当前非空标签路径有一个静态可见的类型边界，不能把它描述成已验证成功：

1. 读 session profile；不存在或没有 tags 时移除任务并返回 `True`，视为无需合并。
2. 读 user profile，取旧 tags 和本 session 新 tags。
3. 调用 `ProfileCache.merge_tags`，再生成 `profile_text`。
4. 调用 `write_user`，以 PG → Redis 的顺序写回持久用户画像。
5. 删除 pending task 并返回成功。[ProfileMerger.py:104-134](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:104)

但第 3 步当前不能按“成功合并”理解：`ReflectAgent` 写入 session 的 `profile_tags["tags"]` 是 `merge_tags` 产出的 `list[dict]`，[ReflectAgent.py:80-94](E:/movie/movieAGI/movieAGI/agent/subagent/ReflectAgent.py:80)，而 `ProfileMerger` 将它作为 `new_profile` 传入 `ProfileCache.merge_tags`，[ProfileMerger.py:118-124](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:118)。该函数声明/实现按 `List[str]` 处理并对每个 `p` 调用 `p.encode()`，[ProfileCache.py:368-404](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:368)；非空 dict 标签因此静态上会在这里触发 `AttributeError`。本轮没有运行故障注入，本文不修代码，也不声称非空合并已验证成功。

```mermaid
sequenceDiagram
    participant E as 已登记任务的结束/空闲触发
    participant M as ProfileMerger
    participant C as ProfileCache
    participant P as UserProfile
    E->>M: trigger_merge(user, session)
    M->>M: SETNX merge_lock
    M->>C: read_session
    alt session 无 tags
        M-->>E: remove task, success
    else 有 session tags
        M->>C: read_user
        M->>M: merge_tags
        alt 当前 list[dict] 标签
            M-->>E: AttributeError（静态推演，未运行）
        else 兼容的 list[str]
            M->>M: generate_profile_text
            M->>C: write_user
            C->>P: PG upsert
            C->>C: Redis refresh
            M-->>E: remove task, success
        end
    end
    M->>M: release lock
```

## 9. 失败边界：哪些情况只是“跳过”，哪些会丢延迟写入

从当前源码可以确认的边界如下：

- **Redis 读失败**：消息层会把 Redis 读当作 miss，继续查询 PG；ProfileCache 也会记录 warning 并转到 PG。只要 PG 可用，仍可能恢复。
- **PG 读失败**：当前 `MsgCacheLayer.read` 没有包裹 PG 调用；异常会向上冒泡，不会自动创建一个安全的新 session。不要把所有失败都描述成“降级为空会话”。
- **画像 PG 写失败**：`ProfileCache.write_session/write_user` rollback 后抛出异常，Redis 不会被当作成功写入；这是保护持久层优先级的边界，[ProfileCache.py:174-179](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:174)。
- **画像 Redis 写失败**：PG 已 commit，代码记录 warning 并继续；只有下次 Redis miss/空画像、进入 PG 分支时才会回填，[ProfileCache.py:181-196](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:181) 和 [ProfileCache.py:239-279](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:239)。如果旧 Redis key 仍存在且含旧 `profile_tags`，读取会继续命中旧值，不会自动因为 PG 更新而回源。
- **合并锁获取异常**：`_acquire_lock` 捕获异常后返回 `True`，属于 fail-open，多个进程可能同时进入合并；不能把锁异常说成严格互斥，[ProfileMerger.py:138-148](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:138)。
- **session profile 为空**：`_do_merge` 返回成功并移除任务，但不会创建 user profile，[ProfileMerger.py:111-116](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:111)。
- **非空 session profile 的类型不匹配**：当前 `ProfileMerger` 取出的 `new_tags` 是 `list[dict]`，而 `ProfileCache.merge_tags` 按 `list[str]` 调用 `p.encode()`；静态推演会在非空路径触发 `AttributeError`，本轮未运行验证，也没有在文档任务中修复，[ProfileMerger.py:118-124](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:118) 和 [ProfileCache.py:368-404](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:368)。
- **没有结束/失活事件接线**：checker 只扫描已登记的 `_pending_tasks`；启动 checker 本身不会自动为所有 session 建任务，因此当前源码不能证明存在自动闲置合并，[ProfileMerger.py:160-205](E:/movie/movieAGI/movieAGI/agent/cache/ProfileMerger.py:160)。
- **Manager 图异常或进程退出**：pending profile 只在 `Manager.run` 返回后 flush；当前代码没有 `finally` flush。这个结论来自调用位置的静态推演，尚未通过故障注入验证。

## 10. 迁移与表名：`userprofile` 不是 `user_profile`

迁移 `001_add_session_profile.sql` 明确在 `public.userprofile` 上添加 `profile_tags JSONB`，并创建 `public.session_profile`，[001_add_session_profile.sql:4-25](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:4)。`UserProfile` SQLModel 的字段是 `user_id`、`userProfile` 和 `profile_tags`，映射到现有的 `userprofile` 表，[movies.py:67-72](E:/movie/movieAGI/movieAGI/agent/table/movies.py:67)。`SessionProfile` 模型则对应 session 维度的 profile tags/text，[agent.py:35-60](E:/movie/movieAGI/movieAGI/agent/table/agent.py:35)。

迁移还给 `session_profile` 建了 session/user/updated_at 索引，并设置 `updated_at` trigger，[001_add_session_profile.sql:11-44](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:11)。文档和运维脚本不要擅自把已有 `public.userprofile` 改名为 `user_profile`；Redis key 使用下划线是缓存命名，不等于 PostgreSQL 表名。

## 11. 阅读顺序与未验证范围

建议按下面顺序回到源码：

1. 先看 [Python Agent 阅读指南](E:/movie/movieAGI/movieAGI/doc/python-agent-reading-guide.md)，确认 `Manager` 的 intent → chat/recommend/reflect 路由。
2. 再看本文第 2～3 节，理解 `ManagerSession` 和消息 cache-aside；不要先把 Redis 快照当成事实源。
3. 再看第 5～8 节，区分 session profile、user profile、pending profile 和 merger。
4. 最后回到 [推荐链路阅读指南](E:/movie/movieAGI/movieAGI/doc/recommendation-reading-guide.md)，核对 `RecommendState.userProfile` 的拼接和当前会话画像如何影响召回。
5. 数据层总览交给 [data-and-cache-reading-guide.md](E:/movie/movieAGI/movieAGI/doc/data-and-cache-reading-guide.md)，Go 侧生命周期交给 [go-backend-reading-guide.md](E:/movie/movieAGI/movieAGI/doc/go-backend-reading-guide.md)。

本文只做当前工作区的源码静态推演：没有启动 Go/Python 服务，没有调用 LLM，没有连接 Redis/PostgreSQL，也没有验证迁移是否已执行。README、注释和历史日志不能替代当前实现；若实现继续修改，应重新核对本文所有关键行号和“双库归属”边界。
