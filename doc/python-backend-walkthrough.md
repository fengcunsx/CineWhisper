# 慕语（CineWhisper） Python 后端：从一轮对话理解缓存、状态图与推荐

本文把项目复盘中的讨论整理为一条可以重新阅读的执行主线：Go 发来什么，Python 怎样取得上下文，状态图怎样推进，电影从哪里来，结果怎样保存和返回。先解释实际对象和触发条件，再说明源码位置。

- 核对日期：2026-12-07。
- 项目位置：`E:\movie\movieAGI\movieAGI`；外置推荐服务位于 `E:\agent\recommendMCP`。
- 依据：当前工作区源码，包括本轮完成的 AND 条件累计交集修复。工作区还有此前未提交改动，不能只用某个历史 commit 代表本文依据。
- 证据边界：除第 10 节列明的离线回归测试外，本文主要记录静态代码核对。示例中的用户、电影、模型结果和分数均用于说明分支，不表示本轮实际请求过模型、查询过数据库或测量过推荐质量。
- 范围：Python 请求入口、上下文与缓存、外层状态图、画像更新、推荐子图、RAG 和检索存储。Go 只介绍与 Python 相接的边界，不展开前端。

已有的[项目总览](movieagi-overview.md)与模块指南可以继续查细节；那些文档保留各自的核对日期。本文集中保存本轮讲解，以及此前讨论中逐步澄清的实现边界。

## 1. 从 Go 到 Python：只有一个一元 gRPC 方法

Go 既处理业务 HTTP 接口，也把页面请求代理给 Next.js。用户发送聊天消息时，浏览器请求 `POST /api/chat/send`；Go 解决身份和会话，再调用 Python。

双方的 gRPC 服务只有一个方法：

```protobuf
service Agent {
  rpc Chat(ChatRequest) returns (ChatResponse) {}
}
```

这是 Unary RPC，即一次请求、一次完整响应。Go 主动发起；Python 完成本轮处理后返回。接口没有定义逐字流式返回，也没有在这条接口上让 Python 主动发起另一条消息。

```mermaid
sequenceDiagram
    participant B as 浏览器
    participant G as Go 客户端
    participant P as Python gRPC 服务
    participant M as Manager
    B->>G: POST /api/chat/send
    G->>P: Chat(user_id, session_id, message)
    P->>M: 绑定会话并执行本轮流程
    M-->>P: 回答、电影对象、主题 ID
    P-->>G: 一个完整 ChatResponse
    Note over G: 根据电影 ID 补查详情
    G-->>B: 回答文字与电影详情
```

当前实际传递的主要内容：

| 方向 | 字段 | 在这里的含义 |
| --- | --- | --- |
| Go → Python | `user_id` | 哪个用户 |
| Go → Python | `session_id` | 该用户的哪次会话 |
| Go → Python | `message` | 本轮输入 |
| Python → Go | `message` | 回答正文 |
| Python → Go | `recommend_movies` | 推荐电影 ID 列表，可以为空 |
| Python → Go | `should_recommend` | 根据电影列表是否非空设置 |
| Python → Go | `theme_id` | 关联的主题记录 ID |

用户与会话信息在含义上属于上下文标识，但在协议中是独立字段；另有 `timestamp`、`metadata` 预留字段，当前 Go 路径没有填入。Go 也没有把整段历史一起发来，Python 自行从存储层加载。

普通聊天返回回答和空电影列表；推荐通常同时返回回答与电影 ID。完整电影详情由 Go 补查。一次 gRPC 调用内部可以发生多次模型调用或并发任务，不改变外层的一元调用性质。

源码：[协议](../go_backend/rpc/agent.proto#L7)、[Go 请求构造](../go_backend/rpc/pool.go#L106)、[Python Chat 入口](../agent/rpc/server.py#L19)。Python 的 `agent/rpc/proto/agent.proto` 仍有缺少 `theme_id` 的旧副本；当前服务使用的生成代码包含该字段，阅读时要和实际入口、生成代码核对。

## 2. 服务启动与每轮请求：执行对象和会话数据分开

先区分两个时刻：服务启动时装配公共资源；一条消息到来时绑定当前身份、创建本轮状态并执行。

| 对象 | 职责 | 生命周期上的关键点 |
| --- | --- | --- |
| `ChatAgentService` | 接收 RPC、包装响应 | 服务启动时注册 |
| `ManagerPool` | 提供可复用的 Manager，组织共享资源 | 池级复用数据库 engine、FAISS 等；不等于会话历史缓存 |
| `ManagerSession` | 绑定用户和会话，提供消息与画像读写接口 | 每次借用执行对象时为本次身份创建、绑定 |
| `Manager` | 组织外层业务状态图 | 可在不同请求间复用 |
| `ManagerState` | 携带本轮输入、上下文、意图、电影等数据 | 每条消息创建一份本轮状态 |

服务入口创建 `MsgCacheLayer` 和 `ManagerPool`。FAISS 在池中延迟加载，首次需要时准备，后续复用。不要仅凭 `max_size` 或类注释，把空闲对象池容量理解成已经严格实现的全局并发上限。

一次请求的核心代码可以理解为：

```python
manager, session = pool.get(user_id, session_id)
try:
    state = ManagerState(inputMsg=message)
    response, movies, theme_id = manager.run(state)
finally:
    pool.put(manager)
```

Manager 知道流程怎么执行，ManagerSession 知道本次属于谁以及应该读写哪次会话。对象正常回池时解除身份绑定，用户历史仍在存储层；下一条消息不要求借到同一个 Manager。

归还对象是一次请求的资源回收，不是会话结束，也不自动触发长期画像合并。外层状态图目前也没有装配跨进程 checkpoint 恢复能力；缓存与对象复用本身不提供执行位置恢复。

源码：[服务启动](../agent/rpc/server.py#L49)、[池装配](../agent/movieAGI.py#L11)、[借出](../agent/cache/ManagerPool.py#L82)、[归还](../agent/cache/ManagerPool.py#L111)。

## 3. 消息与两层画像：Redis 加速，PG 持久保存

“会话画像、长期画像”描述数据的使用范围；“Redis、PG”描述存储位置。两层画像都有持久记录，也都有可过期的热缓存。

| 数据 | Redis key 示例 | 保存的主要内容 |
| --- | --- | --- |
| 对话上下文 | `msg_cache:42:3` | 消息列表、主题 ID、用户轮次与消息计数 |
| 会话画像 | `session_profile:42:3` | 本会话偏好标签、描述、更新时间 |
| 长期画像 | `user_profile:42` | 跨会话使用的偏好标签、描述、更新时间 |

这些 key 使用 Hash，消息或标签列表序列化为 JSON 放入字段。缓存的上下文可以是原始短历史，也可以是“较早历史摘要 + 后续消息”。当前 Python 装配中，消息存储使用 `MSG_URL`，画像存储使用 `DB_URL`；不能从 Python 文件所在包名推断实际数据库。

### 3.1 读：Cache Aside，由 Python 决定回源与回填

```mermaid
flowchart TD
    A[需要会话消息或画像] --> B{Redis 有可用数据吗}
    B -->|有| C[刷新 TTL 并返回]
    B -->|没有或 Redis 读取失败| D[查询 PG]
    D --> E{PG 有对应数据吗}
    E -->|有| F[回填 Redis 后返回]
    E -->|没有| G[按无对应历史或画像处理]
```

Redis 不会自动替应用查询 PG。消息层要求缓存里存在有效主题 ID 和消息，才按可用历史返回；画像层检查是否有画像标签字段。PG 查不到画像时返回 `None`，当前没有把这个空结果再缓存起来，因此无画像用户的重复读取可能重复查 PG。

消息回源时加载最近摘要及其后面的消息，重建本次可用上下文，不要求每次把所有原始历史都加载进模型输入。

源码：[消息统一读取层](../agent/cache/MsgCacheLayer.py#L91)、[PG 消息恢复](../agent/cache/PgMsgCache.py#L39)、[会话画像读取](../agent/cache/ProfileCache.py#L95)、[长期画像读取](../agent/cache/ProfileCache.py#L239)。

### 3.2 写：先提交 PG，再更新 Redis

两类画像的存储顺序相同：

```text
接收本次待保存的画像标签与描述
  → PG 中已有记录就更新，没有就插入
  → 提交 PG 事务
  → 覆盖更新 Redis 的画像字段
  → 设置 TTL
```

消息写入则有粒度差别：

| 位置 | 一轮完成后写什么 |
| --- | --- |
| PG | 本轮用户消息、AI 回答，以及需要保存的摘要记录 |
| Redis | 当前整份上下文快照和更新后的计数 |

例如，第二轮完成后，Redis 的 `messages` 字段从 `[用户1, 回答1]` 被覆盖为 `[用户1, 回答1, 用户2, 回答2]`；经过压缩后也可能是 `[摘要, 用户8, 回答8, 用户9, 回答9]`。

会话画像在到达持久层前还有一段请求内存暂存：`set_pending_profile()` 只设置当前 ManagerSession 字段；图成功执行完后，`flush_profile()` 才进入“先 PG、后 Redis”的写入路径。

源码：[消息保存](../agent/cache/ManagerSession.py#L64)、[会话画像暂存与提交](../agent/cache/ManagerSession.py#L32)、[会话画像双写](../agent/cache/ProfileCache.py#L138)、[长期画像双写](../agent/cache/ProfileCache.py#L281)。

### 3.3 TTL 与失败边界

三类缓存都使用 `REDIS_SESSION_TTL`，源码默认 1800 秒，可由环境变量覆盖。写入、回填和命中读取都会刷新 TTL，因此是随访问续期。长期画像能跨会话保留，依靠 PG 持久记录，Redis key 本身同样会过期。

PG 提交和 Redis 更新是两个独立操作，没有覆盖两者的共同事务：

| 故障情况 | 当前行为 |
| --- | --- |
| PG 提交失败 | 回滚、抛错，后续 Redis 更新不执行 |
| PG 成功，Redis 更新失败，缓存无旧值 | 后续未命中时可回源新值 |
| PG 成功，Redis 更新失败，缓存还有旧值 | 后续可能继续命中旧值，并不会自动查询 PG 校正 |

写 Redis 失败主要记录日志，没有额外保证清除旧值；命中读取还会续期。因此不能把“失败后下一次一定能回填”或“旧值一定在最初写入后的 30 分钟消失”当作保证。并发写入也需要另行分析，不能将这套双写称为强一致。

## 4. 外层状态图：先判断意图，再选择处理路径

状态图有三个概念：State 是本轮携带的数据，Node 是处理步骤，Edge 规定步骤之间允许怎样跳转。代码预先定义节点与边，模型输出影响条件分支。

```mermaid
flowchart TD
    S([START]) --> A[init：准备上下文]
    A --> B[intent：识别意图]
    B -->|profile 为 true| C[reflect：提取并暂存偏好]
    B -->|无需侧写，nextNode 为 chat| D[chat：生成聊天回答]
    B -->|无需侧写，nextNode 为 recommend| E[recommend：执行推荐子图]
    C -->|nextNode 为 chat| D
    C -->|nextNode 为 recommend| E
    E --> F[movieDescribe：生成推荐介绍]
    D --> T([END])
    F --> T
```

| 节点 | 解决的问题 | 主要结果或副作用 |
| --- | --- | --- |
| `init` | 这句话处于怎样的对话背景 | 加载历史、压缩与摘要、加入本轮消息，判断新会话 |
| `intent` | 本轮想做什么 | 输出是否提取偏好，以及聊天还是推荐 |
| `reflect` | 本轮表达了哪些偏好 | 结构化提取、合并会话标签、暂存待写画像 |
| `chat` | 怎样回复普通聊天 | 生成回答、处理新主题、保存消息 |
| `recommend` | 哪些电影适合本次需求 | 准备画像与情绪，调用推荐子图，写入电影列表 |
| `movieDescribe` | 怎样介绍选出的电影 | 用对话与电影详情生成文字，处理主题和保存消息 |

`Intent` 的两个字段是独立决定：

```python
profile: bool
nextNode: Literal['chat', 'recommend']
```

例如“我喜欢科幻，推荐几部电影”可能被识别为 `profile=true, nextNode=recommend`，于是先 reflect 再 recommend。reflect 不重新决定下一节点，路由沿用之前的 `nextNode`。

外层图没有回边，一条消息沿选定路径走到 END。本轮图返回后，`Manager.run()` 再 flush 暂存画像，取最后一条回答、电影对象和主题 ID 返回。图 END、画像收尾、RPC 返回、归还执行对象属于不同位置。

源码：[状态数据](../agent/subagent/Manager.py#L45)、[图定义](../agent/subagent/Manager.py#L135)、[路由](../agent/subagent/Manager.py#L249)、[run 收尾](../agent/subagent/Manager.py#L196)。

## 5. 主上下文、轻量输入与两种摘要

当前维护一份主消息列表 `state.messages`，以及本轮轻量摘要字符串 `state.messages_summary`。轻量消息列表由节点临时切片组装，没有独立维护第二套会话历史。

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `contextWindow` | 20 条消息 | 主上下文压缩触发阈值 |
| `lightWindow` | 3 条消息 | 轻量节点截取的近期消息范围 |

这里计数的是消息，不是对话轮次或 token。`用户1、AI1、用户2` 已是三条。

### 5.1 两种摘要的生成顺序

```mermaid
flowchart TD
    A[加载已有历史] --> B{历史超过 contextWindow 吗}
    B -->|是| C[最早半个窗口生成摘要并替换]
    B -->|否| D[保留主列表]
    C --> E{处理后的历史至少有 lightWindow 条吗}
    D --> E
    E -->|是| F[去掉末尾 lightWindow 条，生成轻量摘要]
    E -->|否| G[轻量摘要为空字符串]
    F --> H[追加本轮用户消息]
    G --> H
    H --> I[进入后续节点]
```

两条路径共用 `_summaryAgent`。提示词要求压缩对话、保留用户相关描述；调用取得最后一条文本，不要求 JSON 输出。

| 比较项 | 主上下文摘要 | 轻量摘要 |
| --- | --- | --- |
| 位置 | `_compressMessages()`，由 init 调用 | init 内直接调用摘要 Agent |
| 条件 | 已有历史超过 20 条 | 处理后的历史至少 3 条 |
| 输入 | 最前 `contextWindow // 2` 条，默认 10 条 | 处理后的主历史去掉末尾 3 条 |
| 输出位置 | 包装成一条 AIMessage，放回主列表开头 | 保存为 `messages_summary` 字符串 |
| 是否替换历史 | 是 | 否 |
| 是否每轮重算 | 超阈值才算 | 满足条件后每轮重算 |
| 持久化 | 后续消息保存路径处理该摘要记录 | 没有单独保存此字符串，下轮重算 |

例如 22 条历史超过阈值，前 10 条总结为 S，主列表变成 `[S, m11, …, m22]`，共 13 条。已有旧摘要时，旧摘要也可能参与下一次压缩。函数每次只压缩一次，20 不是永不超过的硬上限。

两种摘要都在追加本轮输入之前生成。若两个条件同时满足，一轮 init 会依次调用两次摘要 Agent。

源码：[摘要 Agent 创建](../agent/subagent/Manager.py#L89)、[主压缩](../agent/subagent/Manager.py#L159)、[轻量摘要与追加顺序](../agent/subagent/Manager.py#L217)。

### 5.2 每个节点实际拿到什么

| 节点 | 对话输入 | 额外材料 |
| --- | --- | --- |
| 外层 intent | 轻量摘要，有内容时加入；最近最多 3 条 | 意图提示词、结构化约束 |
| reflect | 轻量摘要 + 最近最多 3 条 | 模型提取后，代码读取旧会话画像合并 |
| chat | 主消息列表 | 聊天提示词，没有显式传画像 |
| recommend | 主列表与轻量摘要均传入子图 | 两层画像、情绪、用户 ID；各内部步骤按需使用 |
| movieDescribe | 轻量摘要 + 最近最多 3 条 | 已选电影的完整详情 JSON，没有显式传画像 |

轻量只描述对话范围，不能据此保证整体 token 很少，例如 movieDescribe 还会追加电影详情。

### 5.3 当前尚未修复的摘要边界

当前先根据旧历史去掉末尾 3 条生成摘要，再追加本轮消息，后续节点又截追加后的末尾 3 条。例如：

```text
旧历史：m1…m8
轻量摘要覆盖：m1…m5
追加本轮 m9 后，近期切片：m7、m8、m9
结果：m6 既没进入该摘要，也没进入近期切片
```

旧历史恰好 3 条时，`>= 3` 成立，摘要输入切片却为空列表，仍会调用摘要 Agent。这两点是当前代码边界，本轮没有修复。

## 6. 画像、聊天与推荐介绍怎样生成

### 6.1 reflect 只更新当前会话画像

reflect 的模型输入是轻量摘要与近期消息，结构化输出：

```json
{"profile": ["用户喜欢科幻电影", "用户不喜欢恐怖电影"]}
```

随后执行：

```text
模型提取本次标签
  → 读取旧会话画像
  → Python 合并旧标签与本次标签
  → 根据标签整理描述
  → 暂存到 ManagerSession
  → 图成功结束后 flush，先 PG 后 Redis
```

旧会话画像在模型提取之后读取，当前提取调用没有把旧画像一起交给模型重写。`merge_tags()` 实际以标签文字的哈希去重；注释中的“语义去重”不能理解成又做了语义相似度判断。

reflect 的结构化输出只有偏好列表，不是新的路由决定。同轮推荐读取 session profile 时也不自动读取 pending 字段；因此刚提取的画像未必通过画像读取接口进入同轮推荐，但本轮原始用户消息仍在上下文中。

源码：[ReflectAgent.profile](../agent/subagent/ReflectAgent.py#L65)、[标签合并](../agent/cache/ProfileCache.py#L368)。

### 6.2 长期画像有合并器，但在线触发尚未接通

`ProfileMerger._do_merge()` 的目标是读取会话画像与长期画像，合并标签、整理描述，调用 `write_user()` 写长期画像。

当前在线聊天路径没有接上会话结束或失活事件：

- `ManagerPool.end_session()` 可以转发结束事件，但 Go RPC 只有 Chat，没有接到这个入口。
- 后台检查线程会启动，但检查的是内部待合并任务表；在线请求没有调用失活回调把会话加入该表。
- 对象归还池中不触发合并。

此外，合并器把会话标签字典列表传给按字符串处理新标签的 `merge_tags()`，存在数据形态不匹配。因此当前不能把“有两层画像读写接口”理解成“长期画像已经随在线会话自动学习”。

源码：[长期合并](../agent/cache/ProfileMerger.py#L104)、[结束入口](../agent/cache/ManagerPool.py#L121)、[任务检查](../agent/cache/ProfileMerger.py#L182)。

### 6.3 chat 与 movieDescribe 各生成什么

chat 的生成部分很直接：

```python
response = dialogue_agent.invoke({"messages": state.messages})
answer = response["messages"][-1]
```

系统提示词要求闲聊、引导话题、发掘观影偏好；这个 Agent 没有配置工具或结构化输出中间件，也没有显式加入两层画像。外层节点另处理主题和消息保存。新会话标题生成可能额外调用模型，因此“一次回答 invoke”不表示整轮请求只调用一次模型。

movieDescribe 使用摘要和近期消息，追加一条包含电影详情 JSON 的 HumanMessage，再调用介绍 Agent。电影对象里包含标题、简介、演员、导演、日期等。它不重新从电影库挑选电影，也没有显式收到画像文本；画像主要在前面的推荐选择中发挥作用。

结构化节点的 `.invoke()` 也不能直接当作一次网络请求：当前 `StructOutMiddleware` 在初次生成后进入 JSON 提取与验证阶段，并可能重试；次数耗尽也不保证有有效的 `structured_response`。

源码：[聊天生成](../agent/subagent/ChatAgent.py#L47)、[推荐介绍](../agent/subagent/ChatAgent.py#L53)、[结构化输出处理](../agent/middleware/StructOutputMiddleware.py#L102)。

## 7. 推荐子图：两路初始候选，一路条件提取

进入外层 recommend 时，并发准备长期画像、会话画像与情绪。两路画像是同步 I/O，放入 `asyncio.to_thread()`；情绪用 `Agent.ainvoke()`。情绪输入是摘要加主列表末尾 3 条中的用户发言，不是固定最近 3 条用户发言。各路有超时和降级。

```mermaid
flowchart TD
    S([开始推荐]) --> A[rag：语义候选]
    S --> B[mcp：用户推荐候选]
    S --> C[intent：提取电影条件]
    A --> D[merge：去重、融合分、补查详情]
    B --> D
    C --> D
    D --> E[filter：条件处理与计分]
    E --> F[rerank：综合分排序]
    F --> G{达到目标数量吗}
    G -->|是| I[outPipline：整理电影对象]
    G -->|否| H[reRecall：条件查询或语义补充]
    H --> I
    I --> T([返回外层])
```

默认目标 `outMovie=5`，不是从自然语言里的“推荐两部”动态解析出来的。前三条路径属于图结构上的并列分支；RAG 内部还有同步 FAISS、HTTP 请求，条件识别也有同步 invoke，不能仅根据图的分叉宣称已经实现实际并行加速。

| 路径 | 输入 | 输出 |
| --- | --- | --- |
| rag | 画像、情绪、主对话上下文 | `rag_movies`：电影 ID → 分数 |
| mcp | 用户 ID | `mcp_movies`：电影 ID → 推荐分 |
| 子图 intent | 轻量摘要、近期消息 | `MovieFilters` 条件结构 |

子图 intent 已经知道要推荐，提取的是类型、演员、导演、日期、评分要求。它配置的工具是取日期、算日期偏移，不是 SQL 查询工具。随后 Python 使用结构化结果处理候选；SQL 全库查询主要在补召回阶段发生。因此初始电影来源是两路，条件 SQL 召回是后续可能增加的来源。

源码：[输入准备](../agent/subagent/Manager.py#L272)、[情绪异步调用](../agent/subagent/emotionRecognition.py#L84)、[子图定义](../agent/subagent/recommandAgent.py#L283)、[条件提取](../agent/subagent/recommandAgent.py#L523)。

### 7.1 MCP、ALS 与在线读表

MCP 是调用工具的协议。Python 直接调用 `recommend(userID)`，没有在这里让 LLM 选择工具。ALS 是外置服务背后的推荐数据来源。

ALS 用交替最小二乘学习用户、电影的低维因子，用两者点积预测评分。它属于矩阵分解方法，不能直接称为对评分矩阵做 SVD；它的因子空间也不是文本 embedding 的语义空间。

```text
推荐数据生成脚本：
评分记录 → 训练/加载 Spark ALS → 生成各用户 Top K → 写推荐表

在线 MCP：
接收 userID → 查该用户推荐表 → 返回 ID 与分数
无该用户记录时 → 返回分类榜单冷启动候选
```

在线请求不重新训练 ALS，也不在这次 MCP 调用里重新计算所有用户和电影的点积。

源码：[MCP 客户端调用](../agent/subagent/recommandAgent.py#L450)、[外置在线服务](E:/agent/recommendMCP/exp/recommendServer.py:23)、[ALS 训练](E:/agent/recommendMCP/exp/ALSModel.py:77)、[生成并保存推荐](E:/agent/recommendMCP/exp/ALSModel.py:125)。原理补充：[Spark 协同过滤说明](https://spark.apache.org/docs/latest/ml-collaborative-filtering.html)。

## 8. RAG：电影索引准备与在线语义召回

### 8.1 一部电影作为一份文档

当前电影文本由标题、导演、演员、简介组成，一部电影整体 embedding，没有文档分块和块间重叠。类型、ID、演员、导演等另存元数据，帮助从检索结果关联回业务记录。

```text
文本：movie name / director / actor / movie overview
元数据：id / genre / actor / director / gTags
```

当前使用智谱 `embedding-3`。准备好的向量通过 FAISS 保存到本地；启动脚本把路径指向 `localData/FAISS/vectors`，本轮确认目录存在 `index.faiss`、`index.pkl`。PG 保存原始电影资料，这条路径没有把 embedding 向量写入 PG。

```mermaid
flowchart TD
    A[PG 电影资料] --> B[每部电影整理成文本和元数据]
    B --> C[embedding 模型编码电影文本]
    C --> D[FAISS 索引与文档存储]
    D --> E[保存本地，服务按需加载复用]
    F[画像、情绪、对话] --> G[构造本次查询文本]
    G --> H[查询 embedding]
    H --> I[检索已有电影索引]
    E --> I
    I --> J[候选文档与电影 ID]
    J --> K[外部 rerank 计算相关分]
    K --> L[排除用户已评分电影]
    L --> M[rag_movies，交给 merge]
```

正常加载成功后不会每次重建全部电影向量。`run()` 加载失败时会尝试从 PG 读取、构建和保存，这个回退路径会调用 embedding，不能把失败回退理解成仍然只读本地文件。

源码：[电影文档构造](../agent/reptile/RAG.py#L54)、[embedding](../agent/reptile/RAG.py#L75)、[加载与回退构建](../agent/reptile/RAG.py#L300)。

### 8.2 查询文本、取候选与相关分

查询模板拼接画像、情绪和主消息列表的内容，跳过 ID 以 `recommend` 开头的旧推荐回答。`similarity_search(content, rag_movie_count)` 默认取 10 部电影文档；接口使用配置的 embedding 对查询编码后检索。

取回文档后，整理电影 ID、演员、导演、电影文本，和原查询一起发送给外部 rerank 服务，得到文档相关分。随后查询用户评分表，排除已评分电影，再输出 ID → 分数。这里“看过”的实际依据是有评分记录；检索先取 10 部，排除后可能少于 10 部。

RAG 分支的 rerank 与图中的最终 rerank 不同：前者是外部模型评估查询和文档，后者是代码综合多个信号排序。

当前分数处理存在方向问题：代码使用 `(max_score - score) / (max_score - min_score + epsilon)`，让原始相关分越高，转换值越低，但后续融合又正向使用该值。因此不能把当前处理后的 RAG 分数直接说成越大越相关。本轮尚未修复。

源码：[查询构造](../agent/subagent/recommandAgent.py#L372)、[外部相关性评分与归一化](../agent/subagent/recommandAgent.py#L393)、[检索与排除已评分](../agent/subagent/recommandAgent.py#L429)。

## 9. 电影资料、JSONB、GIN、全文检索分别是什么

这些概念处于不同层次：

| 表示或机制 | 存放或执行位置 | 用途 |
| --- | --- | --- |
| 标题、简介、日期、评分 | PG 字段 | 原始资料、展示与条件查询 |
| JSONB 类型、演员、导演数组 | PG 字段 | 保存多值属性，使用包含或排除操作 |
| embedding 与 FAISS | 外部编码模型、本地索引 | 语义相似检索 |
| `tsvector` 类型的 `search_vector` | PG 字段 | 保存词项检索表示，与查询匹配 |
| GIN | PG 索引机制 | 可加速相应 JSONB 或全文检索操作 |
| `ts_rank_cd` | PG 排名函数 | 当前全文查询路径使用的相关性分数 |

例如 `genres ?| ARRAY['Sci-Fi', 'Adventure']` 表示至少命中数组中的一个类型；JSONB 是数据类型，不会自动建立 GIN。源码没有看到为类型、演员、导演 JSONB 字段声明的相应 GIN 创建代码，不能仅凭字段类型宣称已有倒排加速。

项目提供了 `GIN(search_vector)` 的创建代码，但本轮没有查询数据库确认其实际存在；也没有验证 search_vector 的内容生成、填充与维护状态。创建入口属于初始化/迁移代码，普通启动不会因此自动保证所有索引和数据已准备好。

`search_vector` 虽然带 vector，实际是词项表示，不是浮点 embedding。当前全文路径用 `websearch_to_tsquery`、`@@`、`ts_rank_cd`，没有看到 BM25 实现。BM25 是相关性打分算法，GIN 是索引机制，JSONB 是字段类型。`ts_rank_cd` 使用 cover density 排名，与 BM25 不同。

源码：[字段模型](../agent/table/movies.py#L134)、[全文索引创建](../go_backend/models/movies/InitDB.go#L156)、[条件补召回](../agent/subagent/recommandAgent.py#L745)。术语补充：[PG JSONB 索引](https://www.postgresql.org/docs/current/datatype-json.html#JSON-INDEXING)、[PG 全文检索排名](https://www.postgresql.org/docs/current/textsearch-controls.html#TEXTSEARCH-RANKING)。

## 10. merge、AND/OR 过滤与综合排序

### 10.1 merge 去重、计算融合分并补查详情

RAG 返回 A、B、C，MCP 返回 B、D、E，合并后是 A、B、C、D、E。B 只保留一个 CandidateMovie，但记录两个来源和各自分数。

```text
merge_score = 0.5 × 各来源分数之和 + 0.05 ×（来源数量 − 1）
```

之后查询 PG 补齐电影详情、平均评分和热度。merge 返回候选字典，没有执行最终排序或按分数截断。不同来源分数未在这里统一尺度，权重相同不表示实际贡献相同。

源码：[merge](../agent/subagent/recommandAgent.py#L463)。

### 10.2 AND/OR 的目标语义

```text
组 1：科幻 AND 年份 ≥ 2010
OR
组 2：纪录片 AND 年份 ≤ 2000
```

组内要求累计满足所有条件，组间只需完整满足任意一个组。类型 Include 列表内部又可以包含 OR，例如“科幻或冒险”。

用 20 部资料完整的候选说明，每类各 5 部：

| 类别 | 电影 | 类型 | 年份 | 应当满足 |
| --- | --- | --- | --- | --- |
| A | A1～A5 | 科幻 | 2005 | 两组都不满足 |
| B | B1～B5 | 喜剧 | 2020 | 两组都不满足 |
| C | C1～C5 | 科幻 | 2020 | 组 1 |
| D | D1～D5 | 纪录片 | 1995 | 组 2 |

正确结果：组 1 得到 C，组 2 得到 D，OR 合并得到 C + D。

### 10.3 本轮已修复：组内每一步累计取交集

修复前，类型和年份函数都从完整候选池计算结果，条件循环用后者覆盖前者：类型得到 A + C，年份得到 B + C，组 1 最终错误保留 B + C。组间再做 OR，就会把不符合任何一组的 B 类电影一起留下。

修复后，每个组独立从完整候选池开始，单项筛选函数返回匹配集合，再与前一步候选取交集：

```mermaid
flowchart LR
    A[完整候选 A+B+C+D] --> B[与科幻匹配 A+C 取交集]
    B --> C[剩下 A+C]
    C --> D[与年份匹配 B+C 取交集]
    D --> E[组 1 只剩 C]
    F[完整候选 A+B+C+D] --> G[组 2 累计筛选，得到 D]
    E --> H[组间取并集，得到 C+D]
    G --> H
```

```python
new_movies = dict(state.movies)
for i, f in enumerate(filters):
    matched_movies = filter_map[f[0]](f[1])
    new_movies = {
        movie_id: movie
        for movie_id, movie in new_movies.items()
        if movie_id in matched_movies
    }
    # 后续保持现有阈值检查与计分
```

单项函数仍可扫描完整候选，但组合结果不会重新引入前面已经排除的 ID。这次修复的是组合逻辑；单项字段匹配自身的正确性仍需分别验证。

### 10.4 条件分和数量策略保持原行为

每组从 1 开始，每通过一个条件检查乘以默认权重 4，完整通过 1、2、3 个条件时分别得到 4、16、64。一个电影进入多个组的结果时，组分相加。

累计交集少于 `conditionRecallMoviesLen`（默认 5）时，本组结果清空，标为失败并留给补召回。因此“找到 4 部完全符合条件的电影”目前仍会触发本组失败；保留这 4 部再补 1 部属于另一项策略调整。

当前置信度排序调用 `sorted()` 没有接收结果，排序没有实际生效；这不属于本次交集修复，尚未修改。置信度也没有直接乘入条件分。

### 10.5 最终综合分

```text
final_score = 0.4 × filter_score
            + 0.3 × merge_score
            + 0.2 × avg_rating
            + 0.1 × popularity_score
```

代码按此降序排序，取 `outMovie` 部。字段 `prediction_score` 当前装入的是电影平均评分，并非此处重新计算的个性化预测。

这些分数没有统一尺度：三个条件的 64 分乘 0.4 是 25.6，平均评分 5 乘 0.2 只有 1。系数不能直接解释成贡献百分比。RAG 分数方向问题也会影响融合，不能把已有公式当作已验证的推荐质量保证。

源码：[修复后的条件组](../agent/subagent/recommandAgent.py#L703)、[综合排序](../agent/subagent/recommandAgent.py#L997)。

### 10.6 本次修复的验证证据

新增 [test_recommend_filters.py](../tests/test_recommend_filters.py)，直接执行筛选节点，不调用模型或数据库：

1. AND 只保留满足全部条件的候选。
2. OR 合并各独立条件组。
3. 重叠组候选去重并累计组分。
4. 条件各自有结果但交集为空时标记失败。
5. 交集少于阈值时保留补召回标记，其他有效组仍可保留。
6. 缺少条件或条件组为空时保留候选。

修改前 6 项中有 5 项失败；修复后 6 项全部通过。连同已有 [RAG 元数据边界测试](../tests/test_recommend_metadata.py)，合计 7 项通过。

```powershell
& 'D:\anaconda\envs\movieAGI\python.exe' -B -m unittest tests.test_recommend_filters tests.test_recommend_metadata -v
```

这证明所列离线行为通过，不表示实际模型输出、数据库查询、推荐质量、延迟或整条在线链路都已重新验证。

## 11. 数量不足时：复用条件 SQL、全文检索，再尝试语义补充

排序后不足目标数量，就进入 reRecall。不会重新调用 intent 识别需求，继续使用此前记录的未成功条件组。

```mermaid
flowchart TD
    A[数量不足] --> B{有未成功条件组吗}
    B -->|有| C[按已有条件组构造精确 SQL]
    C --> D{候选数量小于或等于所需数量吗}
    D -->|是| E[演员导演改为全文检索]
    D -->|否| H[整理补充候选]
    E --> F{仍少于所需数量吗}
    F -->|是| G[RAG 语义补充，不再硬套结构化条件]
    F -->|否| H
    B -->|没有| G
    G --> H
    H --> I[补查电影详情并调用相关分辅助函数]
    I --> J[与原先选出的电影拼接输出]
```

### 11.1 精确 SQL

一个条件组中的类型、演员、导演、日期、评分都追加到同一条 SQL 的 WHERE 中，组内是 AND；多组各查一次，再合并 ID。JSONB Include 列表内部可表示至少命中一种值，Exclude 表示排除相应值。查询避开已选与用户已评分电影，按平均评分降序并限制数量。

这是从全库查新候选，和前面的 filter 处理已有候选不同。函数叫 `filterTool`，但这里是普通 Python 函数，由代码调用，没有注册给 intent Agent 当 SQL 工具。

### 11.2 “模糊”在这里具体指全文检索

类型、日期和评分条件继续保留，演员/导演改用 `search_vector` 的全文查询。它不是自动降低评分要求、放宽年份，也不能等同于通用拼写纠错。前面内存 filter 另使用 RapidFuzz 匹配名字，两种机制要分开看。

### 11.3 RAG 兜底与输出

仍不足就继续按画像、情绪、对话检索，但不再把原结构化条件作为硬约束，只保留排除已选和已评分 ID 等规则。因此补充结果可能放宽原始条件，数量也不保证一定补足。

补充路径虽调用外部相关分辅助函数，当前取回结果没有按其分数字段重新排序；最后把补充电影与前面选出的电影直接拼接，没有对全部结果再做一次统一综合排序。之后外层 movieDescribe 才生成文字，RPC 转成电影 ID，Go 补查详情展示。

源码：[精确 SQL 与全文查询](../agent/subagent/recommandAgent.py#L745)、[补召回入口](../agent/subagent/recommandAgent.py#L924)、[输出拼接](../agent/subagent/recommandAgent.py#L1016)。

## 12. 当前状态与下一步阅读入口

| 事项 | 本轮结论 |
| --- | --- |
| RPC 调用形式 | 一个 Chat，一元、非流式 |
| 消息与画像存储 | Redis 优先，未命中回源 PG；写入先 PG 后 Redis |
| 主/轻量上下文 | 一份主列表和本轮轻量摘要，节点按需切片 |
| AND 条件组合 | 已修复为每步累计交集，有离线回归证据 |
| 组间 OR 与原阈值/评分 | 沿用原策略 |
| 轻量摘要边界与空输入 | 已识别，未修复 |
| 长期画像自动合并接线与标签类型 | 已识别缺口，未修复 |
| RAG 分数方向、融合尺度 | 已识别，未修复或校准 |
| 条件置信度排序遗漏 | 已识别，未修复 |
| JSONB GIN、全文索引实际状态与 search_vector 内容 | 仅核对源码，本轮未查数据库确认 |
| 补充电影的统一排序 | 当前没有全局再排序，未修改 |
| 真实推荐效果与性能 | 本轮未重新测量 |

继续深入时，可按问题进入：

- 想看每一轮如何装配上下文：`Manager._initBuilder()` 与两种摘要。
- 想看偏好如何被保留：`ReflectAgent.profile()`、`ManagerSession.flush_profile()`、`ProfileMerger`。
- 想看候选来源：RAG 查询与索引、MCP 在线读表和外部 ALS 生成脚本。
- 想看排序是否合理：来源分数方向与尺度、条件分规则、最终综合分和补召回排序。
- 想核对旧模块文档：[Python Agent](python-agent-reading-guide.md)、[画像与记忆](profile-and-memory-reading-guide.md)、[推荐链路](recommendation-reading-guide.md)、[数据与缓存](data-and-cache-reading-guide.md)。旧文档的日期与行号是历史核对记录，涉及本轮已变更逻辑时应以当前源码和本文证据为准。
