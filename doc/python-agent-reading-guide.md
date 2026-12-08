# Python Agent：沿一次请求阅读 gRPC、Manager 图与推荐前置

> 2026-12-07 补充：[Python 后端完整讲解](python-backend-walkthrough.md) 按本轮对话重新串起缓存、状态图、两种摘要、画像、推荐与 RAG，并记录 AND 条件累计交集修复及尚未修复的边界。本文保留原核对日期与历史引用。

本文沿一条 Python Agent 请求说明：Go 或其他 gRPC 客户端提交什么，Python 端怎样取得一个 `Manager`，`Manager` 怎样装配 LangGraph，图中的每个节点怎样改变状态，最后怎样回到 gRPC 响应。它只介绍 Python Agent，不展开前端、Go 业务接口、推荐节点内部算法和画像缓存表的完整实现。

- **核对日期：** 2026-10-30。
- **分支：** `v1`。
- **HEAD：** `aa4b54ec82f0ec9981200d7b11e66780234dff4d`。
- **工作区说明：** 当前工作区已经有恢复运行和 DeepSeek 切换的未提交修改；HEAD 不是整个工作区的快照。本文按当前工作区源码核对。
- **读者前提：** 能看懂 Python 函数、Pydantic 模型和 `async/await`；不要求先理解 LangGraph 的全部 API。
- **证据边界：** 正文的源码链接表示静态阅读结果。本篇没有因为写文档而运行服务、调用数据库或重跑模型；已有的运行验证集中记录在总览文档，不能把它们当成本篇本轮测试。

推荐先按第 0 节读完整主线，再按场景进入 `Manager` 的分支。推荐图中的 FAISS、MCP、过滤、重排和补召回，另见 [推荐链路阅读指南](E:/movie/movieAGI/movieAGI/doc/recommendation-reading-guide.md)；画像和消息缓存，另见 [画像与记忆阅读指南](E:/movie/movieAGI/movieAGI/doc/profile-and-memory-reading-guide.md)。Go 侧的调用边界见 [Go 后端阅读指南](E:/movie/movieAGI/movieAGI/doc/go-backend-reading-guide.md)，数据和缓存位置见 [数据与缓存阅读指南](E:/movie/movieAGI/movieAGI/doc/data-and-cache-reading-guide.md)。

## 0. 先记住一条主线

```text
gRPC ChatRequest
  → ChatAgentService.Chat
  → ManagerPool.get(user_id, session_id)
  → ManagerState(inputMsg=message)
  → Manager.run
  → graph.ainvoke
      → init：读会话消息、压缩/摘要、追加本轮用户消息
      → intent：识别 profile 与 nextNode
      → 可能先走 reflect：更新会话画像，再按 nextNode 继续
          ├─ chat：生成普通回复，创建/保存主题和消息 → END
          └─ recommend：装配持久画像、会话画像和情绪，运行 RecommendAgent
                 → movieDescribe：为电影生成中文推荐理由，更新/创建主题并保存 → END
  → Manager.run flush 暂存画像
  → 返回 response、movies、theme_id
  → ChatResponse(message, should_recommend, recommend_movies, theme_id)
  → ManagerPool.put(manager)
```

这条图不是“每次请求都必然经过所有节点”。是否经过 `reflect` 由意图里的 `profile` 决定；是否到 `recommend` 由 `nextNode` 决定。普通聊天没有 `movieDescribe`，推荐也不会走 `ChatAgent.dialogue`。图的节点和边在 [Manager.py:121](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:121) 到 [Manager.py:141](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:141) 构造。

两个结束点要分开看：

1. LangGraph 的 `END` 表示图节点已经结束。
2. `ChatAgentService.Chat` 的 `finally` 仍会把 `Manager` 归还池中；它是 Python 服务边界上的资源回收，不是图中的节点。

## 1. 入口：gRPC 服务只负责翻译边界

Python 服务入口是 [server.py:13](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:13) 的 `ChatAgentService`。构造服务对象时，它调用 `createAgentPool(pool_size=pool_size, debug=debug)`，默认池大小为 10；服务进程在 [server.py:49](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:49) 创建 gRPC 线程池，注册一个服务实例并监听 `GRPC_PORT`，当前配置默认是 50051。

一次 RPC 只读取三个请求字段：`user_id`、`session_id`、`message`。[server.py:19](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:19) 到 [server.py:27](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:27) 把它们转成 `ManagerState(inputMsg=inputMsg)`，再交给 `manager.run`。`timestamp` 和 `metadata` 在这层没有继续传入 Manager。

成功返回时，Python 端从电影对象中取 `m.id` 转成字符串，正文取 `response.content`，并根据电影列表是否为空生成 `should_recommend`。[server.py:39](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:39) 到 [server.py:46](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:46) 构造 `ChatResponse`。因此 gRPC 返回的是电影 ID，不是完整电影详情；详情由上游 Go 端再查。

`finally` 位于图调用外层：[server.py:24](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:24) 到 [server.py:31](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:31)。静态上可以确认：无论 `manager.run` 正常返回还是抛出异常，都会尝试 `put(manager)`；本文不进一步声称异常后的 Manager 是否一定适合复用，因为 `put` 本身只做解绑和入池。

## 2. Pool：共享重资源，绑定轻会话

`createAgentPool` 在 [movieAGI.py:11](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:11) 创建 `MsgCacheLayer`，把消息数据库、电影数据库和 Redis 配置注入缓存层，然后创建 `ManagerPool`。池复用电影数据库 engine、FAISS 对象和 MCP client；这些共享对象的懒加载位置是 [ManagerPool.py:41](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:41) 到 [ManagerPool.py:80](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:80)。创建池后还会启动 idle checker，但画像合并的细节留给画像文档。

`ManagerPool.get` 的输入是 `user_id` 和 `session_id`，返回 `(manager, session)`。池里有空闲 Manager 就弹出并重新绑定一个 `ManagerSession`；池为空时创建新的 Manager，并注入共享 engine、FAISS 和 ALS client。[ManagerPool.py:82](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:82) 到 [ManagerPool.py:109](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:109) 是这条路径。

这里有一个阅读时容易误判的分支：`len(self._pool) < self._max_size` 检查的是“当前空闲列表”长度，而不是一个单独的“已创建总数”计数；只有池空时才进入这个分支。因此不要仅凭这段代码推导出严格的并发上限。源码明确写出的事实是：池空、创建路径和 `ManagerPool exhausted` 异常都在 `get` 内；并发语义需要结合调用环境另行验证。

`put` 并不代表会话结束。空闲列表未满时，它解绑 Manager 的 session 并把对象放回列表；已满时直接放弃入池，不执行该解绑分支。两条路径都不触发画像合并。[ManagerPool.py:111](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:111) 到 [ManagerPool.py:119](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:119)。会话画像的 flush 是 `Manager.run` 中另一件事，主题和消息保存则在图节点里完成。

## 3. Manager 的状态：这六个字段决定一轮图怎么走

`ManagerState` 定义在 [Manager.py:30](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:30) 到 [Manager.py:41](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:41)：

| 字段 | 本轮用途 |
|---|---|
| `inputMsg` | 最新一条用户输入，初始由 RPC 传入 |
| `messages` | 从缓存恢复、再追加本轮用户消息和最终 AI 消息的 LangChain 消息列表 |
| `messages_summary` | 从较旧消息生成的摘要，供意图、画像、推荐和描述使用 |
| `intention` | 结构化的 `Intent(profile, nextNode)` |
| `movies` | 推荐分支产生的电影对象，供 `movieDescribe` 使用 |
| `newSession` | 本次 session 是否首次出现，用于决定创建还是更新主题 |

`Intent.profile` 表示本轮是否包含需要画像侧写的偏好；`Intent.nextNode` 只有 `chat` 或 `recommend` 两个值。[Manager.py:30](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:30) 到 [Manager.py:41](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:41) 是当前状态契约。

`Manager.__init__` 在 [Manager.py:45](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:45) 到 [Manager.py:118](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:118) 完成装配：模型、摘要 Agent、主题摘要 Agent、画像生成器、聊天 Agent、推荐 Agent、情绪识别器和意图识别器都在这里准备；`ReflectAgentBuilder` 则在 `bind_session` 时按具体用户和 session 延迟创建。[Manager.py:163](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:163) 到 [Manager.py:172](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:172)

## 4. 场景一：第一次说“你好”

假设缓存返回 `newSession=True`，用户输入是“你好”。`init` 先构造一条 `HumanMessage`，调用 `session.load()` 取历史和计数，然后给用户消息设置 `human_<user>-<session>--<human_n>` 形式的 ID。[Manager.py:202](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:202) 到 [Manager.py:219](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:219)

因为是新 session，旧消息压缩分支不会执行。若消息达到 `lightWindow`，旧消息还会被摘要 Agent 压缩成 `messages_summary`；否则摘要为空。这里的摘要只是输入状态字段，不等于数据库中的主题名。

`intent` 从摘要（若有）和最近 `lightWindow` 条消息组装输入，调用结构化意图 Agent，并读取 `structured_response` 为 `Intent`。[Manager.py:222](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:222) 到 [Manager.py:231](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:231)

若模型给出 `profile=False,nextNode=chat`，路由直接进入 `chat`。`ChatAgent.dialogue` 调用普通对话 Agent，返回最后一条 AI 消息；新 session 还会调用 `_abstractAgent` 为本次会话生成主题摘要，然后 `session.save` 保存用户和 AI 消息。[Manager.py:246](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:246) 到 [Manager.py:255](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:255)

这条路径没有电影对象，也不会运行 `movieDescribe`。图结束后，`Manager.run` 仍会 flush 可能暂存的 profile，最后取 `result['messages'][-1]`、`result['movies']` 和 `self._session.theme_id` 作为返回三元组。[Manager.py:181](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:181) 到 [Manager.py:200](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:200)

## 5. 场景二：用户明确要推荐，但同时表达喜好

假设输入是“我喜欢科幻和赛博朋克，推荐几部电影”。`intent` 的结构化结果可能是 `profile=True,nextNode=recommend`。`_routeBuilder` 会先返回 `reflect`，因为 `profile` 优先级高于 `nextNode`。[Manager.py:234](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:234) 到 [Manager.py:239](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:239)

`reflect` 将摘要和最近消息交给 `ReflectAgentBuilder.profile`。它生成结构化 Profile，读取旧 session profile，合并 tags，生成文本，然后暂存在 `ManagerSession`，而不是在该节点直接写库；具体画像缓存读写另见画像文档。[Manager.py:288](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:288) 到 [Manager.py:293](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:293)

反射节点返回后，`_IntentRouteBuilder` 再读取原来的 `state.intention.nextNode`。因此“先记录偏好，再推荐”不是重新调用意图识别，而是沿同一个 `Intent` 继续到 `recommend`。[Manager.py:241](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:241) 到 [Manager.py:244](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:244)

`recommend` 先拿摘要和最近的人类消息，创建持久画像读取协程和情绪识别协程，再读取 session profile 文本，随后等待持久画像和情绪结果，组装 `RecommendState`。[Manager.py:257](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257) 到 [Manager.py:285](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:285)

源码注释把这段叫作“并行执行 profile 和 emotion 识别”，但当前代码只是先创建两个 coroutine，再分别 `await profile_task`、`await emotion_task`；静态上不能把它描述成已经由 `create_task` 或 `gather` 并行调度。推荐 Agent 的内部图和候选排序另见推荐文档。

## 6. 场景三：推荐结果如何变成用户可读回复

推荐节点把推荐图返回的 `recommend` 列表写入 `state.movies`，接着图边无条件进入 `movieDescribe`。[Manager.py:257](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257) 到 [Manager.py:285](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:285)

`movieDescribe` 只把摘要、最近消息和电影对象交给 `ChatAgent.movieDescription`。ChatAgent 将每个电影序列化为 JSON，拼进“请为这些电影生成推荐理由”的用户消息，再调用电影描述 Agent。[ChatAgent.py:17](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:17) 到 [ChatAgent.py:60](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:60)

之后分两条主题分支：新 session 调用 `create_theme`；已有 session 调用 `update_theme`。描述消息被标记为 `recommend_<user>-<session>--<human_n>` 并保存，最后返回新的消息列表。[Manager.py:295](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:295) 到 [Manager.py:306](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:306)

这里的“推荐回答”由两个产物组成：`state.movies` 保存给上游取详情的电影对象，最后一条 `description` 保存给用户看的自然语言。gRPC 服务只把电影 ID 和正文交出去，不会把 `MovieDetails` 直接序列化成响应。

## 7. LLM 入口：DeepSeek 是统一聊天模型，检索模型另算

当前配置在 [settings.py:30](E:/movie/movieAGI/movieAGI/agent/config/settings.py:30) 到 [settings.py:40](E:/movie/movieAGI/movieAGI/agent/config/settings.py:40)：默认聊天模型名是 `deepseek-v4-flash`，地址是 `https://api.deepseek.com`，意图模型和结构化重试模型默认跟随主模型。密钥由环境变量读取；本文不复制配置文件里的任何密钥值。

所有聊天 Agent 通过 [llm.py:12](E:/movie/movieAGI/movieAGI/agent/llm.py:12) 的 `create_chat_model` 创建。它设置 API key、base URL、温度、120 秒超时、最多两次底层重试，并传入 `thinking=disabled`。[llm.py:12](E:/movie/movieAGI/movieAGI/agent/llm.py:12) 到 [llm.py:25](E:/movie/movieAGI/movieAGI/agent/llm.py:25)

`ChatAgent` 用这个工厂创建闲聊和电影描述模型；`Manager` 用它创建摘要、主题摘要和意图识别模型；`EmotionRecognizer` 和 `ReflectAgentBuilder` 也走同一工厂。也就是说，模型切换点集中在配置和工厂，而不是每个 Agent 各自持有一个旧厂商客户端。

但不要把“全部模型”理解成“所有外部模型调用都已经换成 DeepSeek”：FAISS 索引的 embedding 和推荐阶段的 rerank 仍是另一条配置/服务路径，推荐文档会单独说明。这篇只记录聊天、意图、画像、情绪、摘要和描述入口。

## 8. 结构化输出：先正常回答，再进入解析阶段

意图、情绪和画像都需要 Pydantic 结构，而 `StructOutMiddleware` 没有直接依赖模型的原生结构化输出。它的状态字段包括 `pending`、`tries_left`、`errors` 和 `structured_response`。[StructOutputMiddleware.py:28](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:28) 到 [StructOutputMiddleware.py:49](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:49)

第一阶段是正常 Agent 调用。`after_agent` 发现还没有进入解析状态时，将 `pending=True`、初始化错误列表、记录原消息长度、设置 `tries_left=default_max_try`，然后跳回 `model`。[StructOutputMiddleware.py:156](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:156) 到 [StructOutputMiddleware.py:175](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:175)

进入第二阶段后，wrapper 换成严格 JSON 提示词，只保留需要重新解析的消息，并用同一个 DeepSeek 工厂创建模型。[StructOutputMiddleware.py:51](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:51) 到 [StructOutputMiddleware.py:84](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:84)

`after_model` 先去掉代码围栏，再用正则寻找第一个对象，最后调用 `format_model.model_validate_json`。成功就写入 `structured_response` 并跳到 `end`；失败就记录错误并扣减 `tries_left`，有额度则跳回 `model`，额度耗尽则结束。[StructOutputMiddleware.py:102](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:102) 到 [StructOutputMiddleware.py:147](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:147)

因此“结构化输出失败”有一个有限重试状态机：

```text
普通 Agent 完成
  → pending=True，tries_left=4
  → 严格 JSON 请求
      ├─ Pydantic 校验成功 → structured_response → end
      └─ 校验失败 → 记录错误、tries_left - 1
           ├─ 仍有额度 → 再次 model
           └─ 无额度 → end（调用方再决定是否能继续）
```

`default_max_try` 当前构造默认值是 4，但“结束”不等于一定得到有效结构；调用方直接读取 `structured_response` 时仍依赖模型在额度内产出有效 JSON。这是当前实现的边界，不把它描述成强保证。

## 9. 三类子 Agent 的输入与返回

`ChatAgent.dialogue` 输入完整 `state.messages`，返回最后一条 `AIMessage`；`movieDescription` 输入轻量摘要、最近消息和电影 JSON，返回最后一条描述消息。[ChatAgent.py:47](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:47) 到 [ChatAgent.py:60](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:60)

`EmotionRecognizer.arun` 输入消息列表，期望返回 `Emotions`；如果响应里没有 `structured_response`，它会返回一个未知情绪、置信度 1 的兜底对象。[emotionRecognition.py:61](E:/movie/movieAGI/movieAGI/agent/subagent/emotionRecognition.py:61) 到 [emotionRecognition.py:88](E:/movie/movieAGI/movieAGI/agent/subagent/emotionRecognition.py:88)

`ReflectAgentBuilder.profile` 输入摘要和最近消息，生成 `Profile`，合并 session tags 并把结果暂存在 `ManagerSession`；最终写入发生在 `Manager.run` 的 `flush_profile`。[ReflectAgent.py:16](E:/movie/movieAGI/movieAGI/agent/subagent/ReflectAgent.py:16) 到 [ReflectAgent.py:94](E:/movie/movieAGI/movieAGI/agent/subagent/ReflectAgent.py:94)、[Manager.py:189](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:189) 到 [Manager.py:191](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:191)

`ProfileGenerator.load_persistence_profile` 是推荐前置读取器：优先从注入的 ProfileCache 取用户画像，取不到才从电影数据库的 `UserProfile` 查询并返回文本。[userProfile.py:22](E:/movie/movieAGI/movieAGI/agent/subagent/userProfile.py:22) 到 [userProfile.py:41](E:/movie/movieAGI/movieAGI/agent/subagent/userProfile.py:41)

## 10. 读源码时要特别留意的边界

1. **`ManagerState.messages` 与数据库历史不是同一个对象。** `init` 先从 session/cache 恢复消息，再把本轮消息放进状态；图节点返回的新列表直到 `session.save` 才写回持久层。
2. **`summary`、`theme`、`profile_text` 是三种东西。** 摘要服务于当前模型输入；theme 是会话标题；profile_text 是画像结果。它们由不同调用点生成。
3. **`reflect` 的主要效果是副作用。** 它不返回新的 `ManagerState` 字段，但把待写画像放进 session；下一条图边继续读取原始 `Intent`。
4. **`put` 不等于“结束会话”。** Manager 被解绑后可复用；画像合并 checker 和显式 `end_session` 是另一层机制。
5. **`async` 不自动表示并行。** 推荐前置当前保存两个 coroutine 后按顺序 await；不要把注释中的“并行”当作调度证明。
6. **gRPC 的电影列表是 ID。** Python 侧的 `MovieDetails` 对象在 Go 边界前被压缩成字符串 ID。
7. **模型重试和业务重试是两层。** DeepSeek 客户端的 `max_retries=2` 是底层请求重试；`StructOutMiddleware` 的 `tries_left` 是结构化解析重试。

## 11. 当前范围与未展开事项

本篇没有展开 `MsgCacheLayer`、`ProfileCache`、`ProfileMerger` 的 Redis/PG 双写细节；这些机制决定画像何时落库，但不改变本篇的图路由主线。详见 [画像与记忆阅读指南](E:/movie/movieAGI/movieAGI/doc/profile-and-memory-reading-guide.md)。

本篇没有逐字段解释 `RecommendState` 和推荐图每个过滤器，也没有验证 FAISS 索引与 MCP 服务的可用性；详见 [推荐链路阅读指南](E:/movie/movieAGI/movieAGI/doc/recommendation-reading-guide.md)。

本篇没有把 gRPC 线程池推导为业务并发保证，也没有把 ManagerPool 的 `max_size` 当作严格的全局上限；这些结论需要额外运行实验或改变池实现后才能确认。

本文只做当前源码的静态说明。若源码继续修改，优先重新核对入口、`Manager` 图边、结构化 middleware 状态和 gRPC 响应字段，再更新本篇的行号链接。

## 12. 推荐的源码阅读顺序

如果你只是想恢复“这个 Agent 一次请求怎么走”，按下面顺序即可：

1. 先看 [server.py:13](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:13) 到 [server.py:46](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:46)，确认 RPC 输入和输出边界。
2. 再看 [movieAGI.py:11](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:11) 到 [movieAGI.py:55](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:55)，确认 Pool 和 `finally` 归还关系。
3. 进入 [Manager.py:45](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:45) 到 [Manager.py:141](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:141)，先看依赖装配，再看图的节点和边。
4. 沿 [Manager.py:202](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:202) 到 [Manager.py:255](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:255)，理解 init、intent 和 chat 的最短路径。
5. 再看 [Manager.py:257](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257) 到 [Manager.py:306](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:306)，理解 reflect、recommend 和 movieDescribe 的副作用。
6. 最后读 [llm.py:12](E:/movie/movieAGI/movieAGI/agent/llm.py:12) 和 [StructOutputMiddleware.py:102](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:102)，把“模型调用”和“结构化解析重试”分开。

读到这里，先不要跳进所有缓存类。只有当你需要回答“消息到底保存到哪里”“画像什么时候落库”“为什么下一轮能看到上一轮内容”时，再进入画像与记忆文档。

## 13. 最小术语表

| 术语 | 在本项目中的具体含义 |
|---|---|
| `ChatRequest` | gRPC 请求，包含用户、session 和文本消息 |
| `ManagerState` | LangGraph 业务图在当前请求中传递的状态 |
| `ManagerSession` | 绑定 `user_id/session_id` 的一次会话适配层 |
| `ManagerPool` | 复用 Manager 及共享 engine、FAISS、MCP client 的对象池 |
| `Intent` | 意图识别结果，决定是否侧写以及后续 chat/recommend |
| `Reflect` | 从对话中提取偏好，暂存 session profile 的节点 |
| `RecommendState` | 推荐子图使用的画像、情绪、消息和候选状态 |
| `movieDescribe` | 把电影对象变成给用户看的自然语言推荐理由 |
| `structured_response` | middleware 解析并通过 Pydantic 校验后的结构化值 |
| `flush_profile` | 将本轮暂存的 session profile 写入缓存层的时点 |

这张表只统一本文的阅读词汇，不替代代码里的类型定义。实际字段和分支以当前源码为准。
