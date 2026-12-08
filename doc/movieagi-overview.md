# 慕语（CineWhisper） 后端与推荐系统：沿一次请求恢复项目全貌

这个项目把电影业务接口与智能推荐分开：**Go 管账号、电影和 HTTP 请求，Python 管对话与推荐流程；PostgreSQL 保存业务数据，Redis 缓存热点和会话，FAISS 提供语义候选，外置 MCP 服务提供已有的协同过滤推荐。**

本文是阅读索引。先看系统怎样完成一次请求，再按问题进入各模块，不必从所有类和数据库表开始读。

**2026-12-07 Python 复盘补充：** [从一轮对话理解缓存、状态图与推荐](python-backend-walkthrough.md) 保存了最新一轮讲解、流程图、AND/OR 示例与交集修复验证，并列出摘要、画像合并和排序的当前边界。下文保留原核对日期；本轮变更应结合新文档与当前源码阅读。

- **核对日期：** 2026-10-30。
- **读者前提：** 能看懂简单 Go/Python 函数调用；不要求预先掌握 LangGraph、ALS 或 Redis。
- **范围：** Go 业务后端、Python Agent、推荐、画像与对话记忆、数据和缓存。只把 HTTP 请求看作输入边界，不介绍前端实现。
- **叙述参考：** [agent 内核阅读指南](E:/agent/novelWorkspace/doc/agent-kernel-reading-guide.md)。参考的是沿执行位置讲解的方法；慕语（CineWhisper） 的实现仍以这里的源码为准。

**依据怎样读：** 源码链接表示本轮静态核对；带“静态推演”的例子解释分支如何连接，不表示本轮实际发过请求。此前同一聊天中恢复运行时的实测集中在第 7 节，明确与本轮文档检查区分。未覆盖的分支不补写为已有保证。

## 快速使用

安装、配置数据和启停服务见[本地运行指南](local-run.md)。服务就绪后打开 http://localhost:9090，在注册页建立自己的账号。

## 0. 先知道这五篇分别回答什么

| 阅读文档 | 核心问题 | 适合从哪里开始 |
| --- | --- | --- |
| [Go 业务后端](go-backend-reading-guide.md) | 登录后的电影请求和聊天请求，怎样经过路由、认证、数据库或 gRPC，最后返回？ | 想恢复对业务 API 的认识 |
| [Python Agent](python-agent-reading-guide.md) | 一句话怎样被识别为闲聊、表达偏好或推荐请求，谁负责推进图？ | 想重新读 AI 主流程 |
| [推荐引擎](recommendation-reading-guide.md) | 语义检索、ALS、过滤、重排和补召回怎样共同给出电影？ | 想理解推荐结果从哪里来 |
| [画像与对话记忆](profile-and-memory-reading-guide.md) | 聊天记录、摘要、会话画像和长期画像各存在哪里、何时更新？ | 想弄清系统为什么“记得用户” |
| [数据与缓存](data-and-cache-reading-guide.md) | 两个数据库、Redis、向量文件和离线数据怎样分工，评分怎样落库？ | 想维护数据与恢复环境 |

建议先读本篇第 1–3 节，再读 Python Agent 的两个场景。需要深入时再进入推荐或画像篇；Go 与缓存篇可以沿接口问题单独阅读。

## 1. 一张地图：先区分两种推荐入口

### 1.1 首页推荐：读取已有推荐数据

```text
GET /api/movies/recommendations
  → Go 验证 JWT，取得当前用户
  → Home → MaybeInterested：读 movierecommendation
  → 没有推荐 ID 时，尝试 ColdStart：读 top
  → 批量查询电影详情 → 返回电影列表
```

这个入口的主线是读表，不经过 Python 的对话图，也不在请求中重新训练 ALS。入口与查询见 [movieHome.go:17](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieHome.go:17)、[recommendation.go:40](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:40)、[recommendation.go:74](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:74)。

### 1.2 聊天推荐：先理解消息，再组织推荐

```text
POST /api/chat/send
  → Go 验证 JWT，解析或分配会话
  → gRPC：user_id + session_id + message
  → Python 借出 Manager，绑定本次会话
  → init：加载历史并构造上下文
  → intent：识别是否表达偏好、接下来聊天还是推荐
      ├─ 表达偏好：先 reflect，再回到聊天/推荐分支
      ├─ 聊天：生成回答，保存消息
      └─ 推荐：准备画像与情绪
           → FAISS + MCP + 条件提取
           → 合并、过滤、重排，需要时补召回
           → 生成推荐理由，保存消息
  → Python 返回正文、电影 ID、主题 ID，并归还 Manager
  → Go 补查电影详情 → 返回聊天响应
```

外层入口见 [agentMain.go:68](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:68)；Python 入口见 [server.py:19](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:19)；业务图边和分支见 [Manager.py:121](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:121)、[Manager.py:234](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:234)。

两条入口都可能读到推荐表或冷启动榜单，但调用位置不同。只查看首页列表，不能证明聊天推荐中的模型、检索和画像流程都已运行。

### 1.3 每块实际住在哪里

| 位置 | 谁在这里执行 | 交给下一层的东西 |
| --- | --- | --- |
| `go_backend/webControl`、`models` | HTTP 处理器和业务查询 | JSON 结果；聊天时交出 gRPC 请求 |
| `go_backend/rpc` | gRPC 客户端池 | 用户 ID、用户内会话 ID、消息正文 |
| `agent/rpc`、`movieAGI.py`、`cache/ManagerPool.py` | Python 服务入口与对象复用 | 绑定了 `ManagerSession` 的 `Manager` |
| `agent/subagent/Manager.py` | 外层 LangGraph 业务图 | 回答，或需要推荐的状态 |
| `agent/subagent/recommandAgent.py` | 推荐子图 | `MovieDetails` 对象列表 |
| `agent/cache` | 消息缓存、画像存储与合并 | 上下文消息、画像文本和状态计数 |
| `E:\agent\recommendMCP\exp` | 外置 MCP 服务与离线生成脚本 | 在线读表得到的候选 ID/评分 |

`ManagerPool` 的共享数据库 engine、延迟加载 FAISS 和 MCP client 见 [ManagerPool.py:41](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:41)、[ManagerPool.py:61](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:61)、[ManagerPool.py:68](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:68)。外置在线服务入口见 [recommendServer.py:15](E:/agent/recommendMCP/exp/recommendServer.py:15)。

## 2. 场景：用户说“我喜欢科幻，推荐几部电影”

下面是根据当前分支作的静态推演。`profile` 和 `nextNode` 由模型输出决定，具体一句话的分类仍需实际调用才能知道。

### 2.1 Go 先解决身份与会话

JWT 中保存账号身份，认证中间件再查询数据库取得用户 ID，放进 Gin context。[auth.go:15](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:15)。

聊天处理器收到 `theme` 与 `message`。如果 `theme` 以 `temp-` 开头，它按当前用户分配新的 `session_id`；否则查主题记录取回关联的用户、会话和主题 ID。新会话优先用 Redis 分配器；其中 Redis 故障时会尝试查询 PG 已有最大值，分配器自身出错或全局缓存未建立时，handler 才调用另一条 PG 分配路径。具体编号与降级差异见 Go 篇。[agentMain.go:68](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:68)。

这一步只解决“消息属于哪次会话”。具体主题标题由后续 Python 的摘要模型创建；`temp-` 字符串不会直接成为持久化的主题主键。

### 2.2 Python 绑定可复用对象，再加载历史

gRPC `Chat()` 调用池的 `get(user_id, session_id)`，获得 `Manager` 和 `ManagerSession`。`Manager` 是执行对象，`ManagerSession` 保存本次会话身份和读写接口。返回时 `finally` 尝试 `put()`；空闲池尚未满时才解绑并收回对象，池满时不再入池。这不等于删除会话记录。[server.py:24](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:24)、[ManagerPool.py:82](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:82)、[ManagerPool.py:111](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:111)。

`init` 通过 session 加载消息、计数和主题 ID，给本轮用户消息分配 ID，必要时做历史摘要，再把这些材料交给意图识别。[Manager.py:202](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:202)、[ManagerSession.py:56](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:56)。

### 2.3 先提取偏好，再决定是否推荐

意图结果包含两个独立决定：`profile` 表示是否更新偏好，`nextNode` 表示接下来聊天还是推荐。因此“我喜欢科幻”可能先进入画像侧写，但侧写结束后仍需要选择聊天或推荐。[Manager.py:30](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:30)、[Manager.py:234](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:234)。

`reflect` 通过当前 session 暂存画像变化。图执行成功返回后，`run()` 才调用 `flush_profile()`，把暂存画像交给存储层。这与“模型已经提取出标签”是两个时点；同轮推荐读取 session profile 时也不会自动读取 pending 字段。[Manager.py:288](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:288)、[Manager.py:191](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:191)、[ManagerSession.py:28](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:28)。画像的具体双写顺序与后续合并见[画像与对话记忆](profile-and-memory-reading-guide.md)。

### 2.4 推荐子图给电影，聊天模型写理由

推荐分支装配 `RecommendState`，包含当前消息、摘要、用户 ID、长期与会话画像、情绪，再调用推荐子图。子图的工作产物是电影对象列表。[Manager.py:257](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257)。

`movieDescribe` 把电影对象与对话材料交给 `ChatAgent.movieDescription()`，由聊天模型生成文字；随后创建或更新主题，保存用户消息与回答。[Manager.py:295](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:295)、[ChatAgent.py:53](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:53)。

因此，候选选择、排序和推荐理由分属不同阶段。文字里解释了某部电影，不表示 LLM 自己从全库直接挑出了该电影。

### 2.5 返回不是所有操作的一个大事务

`Manager.run()` 成功时返回最后一条消息、电影对象和主题 ID；Python gRPC 层转成正文、电影 ID 列表、主题 ID。Go 再批量查电影详情。详情补查失败的分支仍可能返回文字和空电影详情列表。[Manager.py:200](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:200)、[server.py:40](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:40)、[agentMain.go:144](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:144)。

反过来，gRPC 返回错误时，也不能据此认定此前没有创建主题、保存消息或调用模型。这里没有横跨 Go、Python、Redis、两个 PostgreSQL 数据库与外部模型的共同事务。各写入边界分别见对应模块篇。

## 3. 先分清这些容易混在一起的东西

| 名称 | 在这里是什么意思 | 阅读位置 |
| --- | --- | --- |
| `user_id` | 用户记录的 ID；Go 将当前用户数值 ID 格式化为字符串，再放入 gRPC 请求 | [agentMain.go:83](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:83)、[pool.go:117](E:/movie/movieAGI/movieAGI/go_backend/rpc/pool.go:117) |
| `session_id` | 同一个用户下的一次对话编号；Python 缓存按用户与会话共同定位 | [ManagerSession.py:14](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:14) |
| `theme_id` | `theme` 表的一条主题记录的主键，与 `session_id` 分开 | [agent.py:18](E:/movie/movieAGI/movieAGI/agent/table/agent.py:18) |
| `Manager` | 跑一轮业务图的执行对象，可借出、归还和重新绑定会话 | [ManagerPool.py:82](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:82) |
| `ManagerState` | 当前一轮图执行中的消息、意图、电影与新会话标记 | [Manager.py:35](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:35) |
| 消息历史 / 摘要 | 发生过的对话，以及供模型阅读的压缩文本 | [Manager.py:144](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:144) |
| 会话画像 / 长期画像 | 当前会话里提取的喜好，以及跨会话使用的用户偏好 | [ProfileCache.py:95](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:95)、[ProfileCache.py:239](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:239) |

标题叫“画像”不意味着它就是消息摘要；Manager 对象被复用也不意味着用户历史只存在该对象里。沿这些身份与存储接口读，才能理解下一次请求为何能接着聊。

## 4. 推荐里的几个词各负责哪一步

| 机制 | 输入与作用 | 不是在这里做的事情 |
| --- | --- | --- |
| embedding + FAISS | 把查询转为向量，检索语义相关的电影文档 | 不直接生成对话正文 |
| ALS / MCP | 在线 MCP 服务按用户读取预先生成的推荐表；没有数据时读榜单冷启动 | 在线读表请求不等于当场训练模型 |
| 条件识别与过滤 | 从自然语言提取类型、演员、导演、日期等条件，再处理候选 | 提取成功不代表所有候选都严格满足每项偏好 |
| rerank 与最终排序 | 给候选计算相关性或综合分，再选择、补足输出 | 不负责保存用户聊天记录 |
| 推荐理由 | 将已经选出的电影交给聊天模型解释 | 不替代前面的召回和筛选 |

实际入口见 [RAG.py:19](E:/movie/movieAGI/movieAGI/agent/reptile/RAG.py:19)、[recommendServer.py:23](E:/agent/recommendMCP/exp/recommendServer.py:23)、[recommandAgent.py:286](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:286)、[ChatAgent.py:53](E:/movie/movieAGI/movieAGI/agent/subagent/ChatAgent.py:53)。详细候选字段、计算顺序和补召回分支见[推荐引擎](recommendation-reading-guide.md)。

当前聊天模型统一经 [llm.py:12](E:/movie/movieAGI/movieAGI/agent/llm.py:12) 创建，默认配置名为 `deepseek-v4-flash`，请求非思考模式。已有索引的 embedding 和远程 rerank 仍走原智谱服务。切换聊天模型不会自动重建向量索引。

结构化输出也不是所有调用都原生返回 Pydantic 对象：`StructOutMiddleware` 在初次输出之后切换到 JSON 提取阶段，再按 schema 验证、有限重试。耗尽次数会结束提取，但不保证一定有有效的 `structured_response`。具体控制流见 [StructOutputMiddleware.py:102](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:102)、[StructOutputMiddleware.py:156](E:/movie/movieAGI/movieAGI/agent/middleware/StructOutputMiddleware.py:156) 和 [Python Agent 篇](python-agent-reading-guide.md)。

## 5. 数据怎样留下来，下一轮又怎样读到

可以先按三条更新链理解：

1. **电影业务链：** 查询电影与榜单 → 命中缓存或访问数据库；评分提交 → 缓冲、聚合或降级写入 → 更新电影统计与缓存。具体条件见[数据与缓存](data-and-cache-reading-guide.md)。
2. **对话链：** 读取会话消息 → 组装上下文与摘要 → 得到回答 → 保存最近一轮及缓存状态。入口见 [ManagerSession.py:64](E:/movie/movieAGI/movieAGI/agent/cache/ManagerSession.py:64)。
3. **偏好链：** 侧写当前偏好 → 暂存在 session → 成功收尾时写会话画像。代码另有长期画像合并器，但当前在线入口没有接入会话结束/失活事件，合并过程本身也有标签类型不匹配的静态问题，不能理解为已经自动完成跨会话学习。写入、合并与触发接线见[画像与对话记忆](profile-and-memory-reading-guide.md)。

两套 PostgreSQL 连接有不同用途：电影和画像使用 `DB_URL` / Go 的 Movies 配置，主题和对话消息使用 `MSG_URL` / Go 的 Agent 配置。Python 类放在 `table/agent.py`，不代表该类的表一定写入名为 `agent` 的数据库；实际要看创建它的 engine。[movieAGI.py:15](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:15)、[ProfileCache.py:62](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:62)、[MsgCacheLayer.py:43](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:43)。

当前缓存同时服务两种目的：减少电影查询，以及保存会话读写状态。不要只凭“Redis 可以删了重建”判断所有 key 都具有同样的可丢弃性；应先查该 key 的持久化和回填路径。

## 6. 维护时从哪里进，读到哪里就可以停

| 你现在的问题 | 先打开 | 第一轮读完的停止点 |
| --- | --- | --- |
| “我忘了系统怎样启动” | [数据与缓存](data-and-cache-reading-guide.md)；[本地恢复说明](E:/movie/恢复运行说明.md) | 能指出 Go、Python、MCP 各自入口，以及数据库和索引位置 |
| “一条聊天消息怎么走” | [Python Agent](python-agent-reading-guide.md) | 能根据 `profile`、`nextNode` 画出三种分支，指出消息在哪保存 |
| “为什么推荐了这些电影” | [推荐引擎](recommendation-reading-guide.md) | 能从候选 ID 追到召回来源、过滤结果、综合分和输出分支 |
| “系统为什么记住/忘记了用户喜好” | [画像与对话记忆](profile-and-memory-reading-guide.md) | 能区分消息、摘要、会话画像、长期画像，找到具体读写与合并触发 |
| “评分为什么没有马上体现在榜单” | [数据与缓存](data-and-cache-reading-guide.md) | 能指出 Redis 缓冲、PG 写入、统计更新和榜单刷新的不同阶段 |
| “API 为什么返回错误或没有电影详情” | [Go 业务后端](go-backend-reading-guide.md) | 能区分认证、参数、数据库、gRPC、电影详情补查的失败位置 |

后端本地入口为 [start-local.ps1:114](E:/movie/start-local.ps1:114)，Go 主程序为 [start.go:26](E:/movie/movieAGI/movieAGI/go_backend/start.go:26)，Python 服务为 [server.py:49](E:/movie/movieAGI/movieAGI/agent/rpc/server.py:49)。根目录 [main.py:1](E:/movie/movieAGI/movieAGI/main.py:1) 保留的是索引相关旧脚本，不是当前 gRPC 服务启动入口。

这里的复用池、缓存和 LangGraph 图也不自动提供 durable 恢复。沿本文核对的服务路径，没有把图执行位置持久化后跨进程恢复的装配；参考指南中的 journal、审批暂停与重放语义不能移植为 慕语（CineWhisper） 已有能力。[Manager.py:142](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:142)、[Manager.py:181](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:181)。

## 7. 当前证据：哪些是源码核对，哪些实际运行过

### 7.1 本轮文档工作

本轮按当前工作区核对调用链、分支、字段、源码引用和文档互链；不修改业务源码，也不重新启动服务或再次请求模型。为交付上面的可用账号，另通过注册/登录 API 建立了独立演示账号，并实际验证登录返回 HTTP 200；这一步会新增该账号记录。模块篇中的场景仍默认是静态推演。

文档检查通过：六篇 UTF-8 文档的代码围栏、空白格式和 609 处本地链接均有效，其中 552 处源码行号引用没有越界或指向空行。对照本轮开始保存的 104 个源码/配置文件摘要，没有业务源码变化。这些检查证明文档的路径和格式有效，不等于重新运行了每个业务分支。

### 7.2 此前同一聊天中的恢复实测

以下均发生于 2026-10-30 的前序恢复与模型迁移步骤，本轮未重跑。详细环境修复记录见 [恢复运行说明](E:/movie/恢复运行说明.md)。

| 已运行的检查 | 当时观察到的结果 | 能说明什么 / 不代表什么 |
| --- | --- | --- |
| Go 编译及本地停止、启动、重复启动 | Go、Python gRPC、ALS MCP 服务可启动 | 不代表所有错误和并发分支均覆盖 |
| DeepSeek 模型工厂请求 | 指定 `deepseek-v4-flash` 的调用得到有效正文 | 不代表 embedding、rerank 也换成了 DeepSeek |
| HTTP 聊天推荐请求 | 约 11 秒返回正文与 5 部电影详情 | 是单次成功样例，不是性能基准；请求“两部”仍返回五部，不能据此声称数量严格遵循意图 |
| 同一会话的普通聊天与历史查询 | 约 2.4 秒得到回答；历史接口返回 4 条消息 | 证明当时该会话主线可用，不覆盖空闲合并与进程崩溃恢复 |
| `python -m unittest tests.test_recommend_metadata -v` | 通过演员为空、导演为空、字段缺失三种子场景 | 只验证已修复的 RAG 文档拼接边界，不是推荐全量质量测试 |

验收脚本与样例产物位于本地 [smoke.py](E:/movie/.runtime/smoke.py) 和 [chat-result.json](E:/movie/.runtime/chat-result.json)，这些是可变化的运行产物，不能替代源码说明或永久测试报告。测试源码见 [test_recommend_metadata.py:16](E:/movie/movieAGI/movieAGI/tests/test_recommend_metadata.py:16)。

仍需保留的边界：当前环境中智谱 SDK 与 MCP 对 PyJWT 的依赖声明有冲突，不能把成功样例写成依赖检查全绿；没有验证全新环境的一次性安装，没有运行原有全量测试，也没有重新训练 ALS 或重建全部向量索引。
