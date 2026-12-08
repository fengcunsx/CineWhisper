# 慕语（CineWhisper） 推荐链路：从一次推荐请求到候选电影

本文沿一次“我想看轻松的喜剧电影”的请求，解释推荐 Agent 如何把用户上下文变成候选电影，再把候选电影交给上层生成推荐理由。读者只需要能读 Python、`async/await` 和基础 SQL；不需要先理解 LangGraph 或 MCP 的全部实现。

- **核对日期：** 2026-10-30。
- **分支：** `v1`。
- **HEAD：** `aa4b54ec82f0ec9981200d7b11e66780234dff4d`。
- **范围：** Python 推荐图、FAISS 召回、MCP/ALS 召回、过滤、重排、补召回，以及外置 ALS 服务的职责边界。
- **不展开：** 前端、Go 路由、聊天历史和用户画像的持久化；这些内容见 [总览索引](E:/movie/movieAGI/movieAGI/doc/movieagi-overview.md)、[Python Agent 阅读指南](E:/movie/movieAGI/movieAGI/doc/python-agent-reading-guide.md) 和 [画像与记忆阅读指南](E:/movie/movieAGI/movieAGI/doc/profile-and-memory-reading-guide.md)。

工作区在该 HEAD 之外还有恢复运行、DeepSeek 和空元数据处理的未提交修改；本文按当前文件静态核对，不能把 HEAD 当作工作区快照，也不把本轮文档阅读当作运行验证。

## 0. 先记住一条主线

推荐 Agent 的核心动作是“在图结构上分出三路输入，汇合后逐层收窄”。三路输入分别是：FAISS 语义召回、MCP 暴露的 ALS/冷启动结果、LLM 从对话中提取的过滤条件。三路在 `merge` 汇合，之后才做硬过滤和排序。

```text
RecommendState
  │ userProfile + emotion + summary_msg + messages
  ├─ START → rag ───────┐
  ├─ START → mcp ───────┼→ merge → filter → rerank
  └─ START → intent ────┘                         │
                                      数量 < 5 ──┴→ reRecall → outPipline → END
                                      数量足够 ─────────────→ outPipline → END
```

这张图是状态图的阅读地图，不是说每个节点内部只有一次函数调用。`rag` 和 `mcp` 都会读数据，`intent` 会调用结构化输出 Agent；`merge` 要等三路结果后才有候选。图的节点和边在 [recommandAgent.py:283-312](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:283) 定义，执行入口是 [recommandAgent.py:314-315](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:314)。这里的“并行”是图拓扑上的分支语义；节点内部的 FAISS `similarity_search`、HTTP `requests` 和结构化 `invoke` 都位于 async 节点的同步调用中，[recommandAgent.py:393-447](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:393)，[recommandAgent.py:523-539](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:523)。本轮没有运行或基准测试，不能据此宣称实际并行加速。

## 1. 一次请求从哪里进入

上层 `Manager` 在用户被判定为推荐意图后，会先构造持久画像和情绪两个 awaitable，再按当前源码的顺序取得结果：先 `await profile_task`，再 `await emotion_task`；源码注释称“并行”，但这里没有 `create_task`/`gather`，所以不能把它写成已验证的并发。随后才组装 `RecommendState`，[Manager.py:257-285](E:/movie/movieAGI/movieAGI/agent/subagent/Manager.py:257)。推荐 Agent 收到的不是一条孤立的用户句子，而是以下组合：

| 输入 | 用途 | 源码位置 |
|---|---|---|
| `messages` | 保留当前上下文，供提示词和补召回使用 | [recommandAgent.py:108](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:108) |
| `user_id` | 查用户评分、调用 ALS、排除看过的电影 | [recommandAgent.py:109](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:109) |
| `userProfile` | 语义召回和补召回的偏好描述 | [recommandAgent.py:110](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:110) |
| `emotion` | 把当前心情加入召回提示 | [recommandAgent.py:111](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:111) |
| `summary_msg` | 让意图识别只看轻量摘要和最近消息 | [recommandAgent.py:112](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:112) |

字段定义在 [recommandAgent.py:107-124](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:107)。`rag_movies`、`mcp_movies` 是两路召回分数，`movies` 是融合后的候选字典，`filteredMovies` 是条件筛选结果，`rerankMovies` 是排序后的有限列表，`conditionRecall` 是补召回结果，`recommend` 才是最终给上层的电影实体列表。

### 1.1 “推荐两部”为什么可能得到五部

Builder 默认 `outMovie=5`，而不是从用户句子解析数量；[recommandAgent.py:127-131](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:127) 直接把目标数量设为五。最终 `rerank` 也按 `self.outMovie` 截断，[recommandAgent.py:1000-1007](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:1000)。因此用户说“两部”时，当前代码仍可能返回五部，这是实现边界，不是模型回答失控。

### 1.2 三路分支各自负责什么

图的 fan-out 是并行语义的核心：`START` 同时把同一个状态投递给 `rag`、`mcp` 和 `intent`，三路都写入各自的 state 字段；`merge` 只有在三路到达后才继续。源码把节点和边一次性注册在 Builder 中，[recommandAgent.py:283-312](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:283)。可以用下面的表来定位每一路的“输入—输出”：

| 分支 | 读取什么 | 写入什么 | 解决的问题 |
|---|---|---|---|
| `rag` | `userProfile`、`emotion`、摘要/历史、FAISS | `rag_movies` | 语义相似的候选 |
| `mcp` | `user_id`、外置推荐表 | `mcp_movies` | 协同过滤和冷启动候选 |
| `intent` | 摘要与最近消息 | `filter` | 把自然语言条件结构化 |
| `merge` | 两路候选和电影详情表 | `movies` | 统一候选对象与来源分数 |

`RecommendState` 是图内的“共享白板”，不是每个节点都重建一份完整上下文。初始输入字段、两路临时候选、过滤结果和最终结果都声明在同一 state 中，[recommandAgent.py:107-124](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:107)。因此读代码时先问“这个节点写哪个字段”，再问“下一个节点读哪个字段”，比只看函数名更不容易把召回和排序混在一起。

`merge` 是第一个真正的 fan-in：它需要 `rag_movies` 和 `mcp_movies` 都已填充，建立候选字典并清空两路临时结果。`filter`、`rerank`、`reRecall` 则是单链上的后续状态变换；补召回不会重新启动 `rag/mcp/intent` 三路，而是针对缺口查询数据库或 FAISS。

### 1.3 共享资源与请求级资源

`RecommendAgentBuilder` 初始化时设置 FAISS/RAG、ALS MCP URL、目标数量和 rerank 配置，[recommandAgent.py:127-165](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:127)。ManagerPool 又把 FAISS 对象和 ALS client 做池级复用，[ManagerPool.py:41-80](E:/movie/movieAGI/movieAGI/agent/cache/ManagerPool.py:41)，所以一次请求通常不会重新构建向量索引或重新创建 MCP client。

请求级变化主要发生在 `RecommendState`：用户 ID、画像、情绪、历史、候选字典和过滤结果都属于本轮状态。不要把 `rag_movies` 或 `mcp_movies` 当作全局缓存；`merge` 完成后它们会被清空，最终要看的字段是 `movies`、`rerankMovies`、`conditionRecall` 和 `recommend`。

如果看到 ALS client 初始化代码，不要把它理解成训练入口。推荐节点只获取 MCP tools 后按用户调用工具，[recommandAgent.py:317-330](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:317)；训练和全量生成在外置工程的离线脚本里，见本文第 3 节。

## 2. RAG：先按语义找到相似电影

`rag` 节点先把画像、情绪和历史拼成一个查询文本，[recommandAgent.py:372-391](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:372)。它使用池中共享的 FAISS 对象调用 `similarity_search`，[recommandAgent.py:429-447](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:429)。这一步回答的是“哪些电影描述和用户当前上下文相似”，不是“哪些电影满足明确的年份或演员条件”。

FAISS 索引的加载与构建在 [RAG.py:19-29](E:/movie/movieAGI/movieAGI/agent/reptile/RAG.py:19)，默认 embedding 是智谱 `embedding-3`；`run()` 先尝试从本地路径加载，失败才从电影表读取、构造文本并保存索引，[RAG.py:300-314](E:/movie/movieAGI/movieAGI/agent/reptile/RAG.py:300)。因此这里的“RAG”不是每次请求重新嵌入全部电影，而是复用已经保存的向量索引。

每个向量文档包含标题、导演、演员、简介和元数据；构建文本的字段形状见 [RAG.py:54-73](E:/movie/movieAGI/movieAGI/agent/reptile/RAG.py:54)。当前工作区在推荐节点中对空或缺失的演员、导演元数据使用空列表兜底，[recommandAgent.py:434-440](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:434)，因此这两个字段为空/缺失时不会直接触发 `join` 的空值问题；不能把它推广成所有坏元数据都安全。

### 2.1 RAG 后面还有一次 rerank

FAISS 只负责初步相似度召回；推荐代码随后将候选的演员、导演、简介送到外部 rerank HTTP 接口，[recommandAgent.py:393-427](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:393)。返回的 relevance score 被归一化后存成以电影 ID 为索引的 DataFrame，再过滤掉用户已经评分的电影，[recommandAgent.py:440-447](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:440)。

这里有三个容易混淆的“分数”：

1. FAISS 的相似度决定初步召回顺序。
2. rerank HTTP 返回的分数形成 `rag_movies`。
3. 后面的 `merge_score` 和 `rerank_score` 再把 RAG、ALS、过滤命中、平均评分和热门度合起来。

不要把 embedding、rerank 和最终排序当成同一个模型；它们在不同执行位置、不同数据结构中发生。

## 3. MCP/ALS：读取协同过滤结果，而不是请求时训练

`mcp` 节点通过 `MultiServerMCPClient` 打开名为 `recommend` 的 MCP session，然后调用 `recommend` 工具，[recommandAgent.py:450-461](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:450)。它只把工具返回的 `structuredContent.result` 转为 `{movie_id: score}` 字典；没有在推荐请求内启动 Spark，也没有在这里重新训练 ALS。

MCP 服务端在 [recommendServer.py:15-27](E:/agent/recommendMCP/exp/recommendServer.py:15) 创建 `recommend` 工具。它先按用户 ID 查 `movieRecommendation` 表，[recommendServer.py:33-37](E:/agent/recommendMCP/exp/recommendServer.py:33)。如果没有记录，则转向 `topK` 冷启动；有记录则原样返回表中的 `(movie_id, rating)`，[recommendServer.py:38-49](E:/agent/recommendMCP/exp/recommendServer.py:38)。冷启动从 `top` 表按 rank 取结果，并把 rank 换算为简单分数，[recommendServer.py:53-62](E:/agent/recommendMCP/exp/recommendServer.py:53)。

离线生成职责在另一个文件：`ALSTrainGenerate` 从 `ratings` 表读评分、用 Spark ALS 训练并保存模型，[ALSModel.py:62-86](E:/agent/recommendMCP/exp/ALSModel.py:62)；随后为所有用户生成推荐、按用户内评分排序、写入 `movieRecommendation`，[ALSModel.py:125-141](E:/agent/recommendMCP/exp/ALSModel.py:125)。`TOPKGenerate` 则按电影类别和平均评分更新 `top` 表，[TopKModel.py:22-57](E:/agent/recommendMCP/exp/TopKModel.py:22)。定时编排器并行刷新 ALS 推荐和榜单，[MovieRecommendationGenerater.py:29-42](E:/agent/recommendMCP/exp/MovieRecommendationGenerater.py:29)。

所以职责边界是：

```text
离线生成器：ratings → Spark ALS / genre top-k → movieRecommendation、top
在线 MCP：用户 ID → 查询这两张结果表 → 返回电影 ID 和分数
在线 RecommendAgent：MCP 分数 + RAG 分数 → 候选融合、过滤、排序
```

当前源码并未在 `recommendServer.py` 中加载 ALS 模型对象；它是结果表读取服务。不要把 MCP 服务描述成“在线训练模型”。

## 4. `merge`：把两路候选变成统一候选

`merge` 为每个电影创建一个 `CandidateMovie`，[recommandAgent.py:471-491](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:471)。`sources` 记录来自 `als`、`rag` 哪一路，`raw_scores` 保存原始分数；然后按每个来源分数累加 `w_score * score`，如果同一电影同时命中多路，再加 `w_bound * (来源数 - 1)`，[recommandAgent.py:492-496](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:492)。默认 `w_score=0.5`、`w_bound=0.05` 来自 [recommandAgent.py:463-471](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:463)。

随后它从 `MovieDetails` 查完整电影对象及 `avg_rating`、`rating_count`、`popularity_score`，[recommandAgent.py:498-518](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:498)。结果写入 `movies`，同时清空两路临时字典，[recommandAgent.py:519](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:519)。这一步完成了“来源分数 → 统一候选”的转换，但还没有应用用户明确的类型、演员或年份条件。

### 4.1 合并后的字段如何被后续节点消费

合并阶段形成的是“可过滤、可排序”的候选，而不是最终响应。阅读时可以把字段分成三类：

- `movieDetails`：电影表中的实体字段，供输出和上层描述使用。
- `merge_score`、`raw_scores`、`sources`：召回来源的证据，供最终排序和解释来源使用。
- `filter_score`、`prediction_score`、`popularity_score`：过滤命中和电影统计信号，供 `rerank` 计算最终分。

其中 `prediction_score` 这个名字容易误导：当前 merge 阶段把 `avg_rating` 放进去，并不是又调用了一个在线预测模型，[recommandAgent.py:505-518](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:505)。同理，`popularity_score` 来自电影详情，而不是 MCP 的 rank 分数。只有把这些字段的写入位置对上，才能正确解释最终公式。

`filter` 通过候选电影的 `genres`、`actors`、`directors`、`release_date` 和 `avg_rating` 改写 `filter_score` 或候选集合；它不重新计算 `merge_score`。`rerank` 才把四类信号放进统一公式并截断，[recommandAgent.py:992-1007](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:992)。

## 5. `intent` 和 `filter`：把自然语言条件落到候选上

`intent` 只把摘要和最近窗口消息交给结构化输出 Agent，[recommandAgent.py:523-539](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:523)。输出结构可以包含上映日期、类型、演员、导演、评分五类过滤器；`MovieFilters.filters` 是“条件组之间或”，一个 `MovieFilter` 内部的字段是“且”，字段定义见 [recommandAgent.py:52-99](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:52)。

没有条件时，`filter` 直接保留 `state.movies`，[recommandAgent.py:567-570](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:567)。有条件时，代码先把每个条件组展平为 `(字段名, 过滤器)`，按置信度排序意图是优先强条件，但当前实现没有接住 `sorted(...)` 的返回值，[recommandAgent.py:571-591](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:571)。这是一个静态可见的实现细节：文档不能把“按置信度排序”写成已生效的运行保证。

类型过滤使用集合交并逻辑，演员和导演使用 `rapidfuzz.token_sort_ratio` 做模糊匹配，[recommandAgent.py:593-665](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:593)。日期和评分使用 `Less`、`Greater`、`Among` 做比较，[recommandAgent.py:667-701](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:667)。一个条件组过滤后少于 `conditionRecallMoviesLen`（默认 5），该组会被标记为失败、清空本组结果，并保留到 `unsuccessful_filter`，[recommandAgent.py:703-736](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:703)。

### 5.1 过滤分如何影响排序

成功条件组中的候选会累加 `filter_score`；每成功应用一个组内条件，激励倍数乘以 `and_filter_weight`，默认值是 4，[recommandAgent.py:541-549](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:541) 和 [recommandAgent.py:710-730](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:710)。这个分数不是最终电影评分，而是“命中过滤条件的强度”信号。

## 6. `rerank`：最后的候选排序

`rerank` 先处理没有任何过滤结果的分支：返回空的 `rerankMovies`，让图转入补召回，[recommandAgent.py:992-1007](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:992)。有候选时，最终公式是：

```text
rerank_score
  = 0.4 * filter_score
  + 0.3 * merge_score
  + 0.2 * prediction_score
  + 0.1 * popularity_score
```

其中 `prediction_score` 实际来自电影的 `avg_rating`，`popularity_score` 来自电影详情表；实现见 [recommandAgent.py:505-518](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:505) 和 [recommandAgent.py:999-1007](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:999)。排序后只取 `outMovie` 个，默认五个。

## 7. `reRecall`：候选不够时如何补齐

图在 `rerank` 后检查结果数量；小于 `outMovie` 才进入 `reRecall`，[recommandAgent.py:303-310](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:303)。补召回先排除已经推荐和用户已评分的电影，[recommandAgent.py:930-952](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:930)，再分三层尝试：

1. 没有失败过滤条件时，直接用 FAISS 补充相似电影。
2. 有失败条件时，先用 PostgreSQL JSONB 的精确类型/演员/导演条件查找，再用 `search_vector` 做演员/导演模糊搜索。
3. 仍不足时，再用 FAISS 补齐剩余数量。

对应分支在 [recommandAgent.py:953-975](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:953)。精确查询的 JSONB `?|` 和日期/评分比较见 [recommandAgent.py:743-770](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:743)，模糊查询使用 PostgreSQL `websearch_to_tsquery` 和 `ts_rank_cd`，[recommandAgent.py:791-819](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:791)。补回来的电影还会经过同一个 rerank HTTP 接口，[recommandAgent.py:976-988](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:976)。

补召回的“失败条件”不是某一个条件完全没有命中，而是某个条件组过滤后少于 `ConditionRecallMoviesLen`（默认 5）。因此它可能出现这样的路径：候选本来有电影，但满足强条件的数量不足；该条件组被清空并记录到 `unsuccessful_filter`，随后 `reRecall` 才用数据库精确/模糊搜索把它重新找回来。这个设计把“推荐排序”和“条件满足度不足”分成两种状态，不应只看最终列表判断中间是否曾经命中过滤。

补回候选会建立排除集合：当前已经排序的候选和用户历史评分中的电影都不再召回，[recommandAgent.py:930-952](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:930)。这也是为什么补召回数量用 `outMovie - len(filteredMovies)` 计算，而不是总是重新取五部；它试图填补当前缺口，而不是重置整条结果。

### 7.1 终止条件：图什么时候算结束

推荐图的终止不是“模型说完理由”，而是 `outPipline` 返回结构化电影列表。可以按下面的终止矩阵阅读：

| 状态 | 下一步 | 终止含义 |
|---|---|---|
| `rerankMovies` 数量达到 `outMovie` | `outPipline` | 已有足够排序候选 |
| `rerankMovies` 数量不足 | `reRecall` | 先补缺口，再输出 |
| 无任何 `filteredMovies` | `reRecall` | 没有可排序候选，走补召回 |
| 补召回也为空 | `outPipline` | 仍可正常结束，但结果可能为空或只有排序候选 |
| `outPipline` 完成 | `END` | 将 `movieDetails` 和 `conditionRecall` 合并到 `recommend` |

条件边在 Builder 中按 `len(state.rerankMovies) < self.outMovie` 判断，[recommandAgent.py:299-312](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:299)。输出节点只拼接列表，不再生成解释文本，[recommandAgent.py:1011-1021](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:1011)。所以“结束”表示推荐数据已经交给 Manager；上层 `movieDescribe`/聊天 Agent 是否生成自然语言，是另一条链路。

当前实现有一个需要保留在脑中的边界：`rerank` 会把主候选截到 `outMovie`，但 `outPipline` 随后追加 `conditionRecall`，没有再次截断。因此补召回路径的输出长度不一定等于五，具体要看补回了多少以及上层如何消费。

## 8. 终点：输出给上层，而不是直接输出文本

`outPipline` 把排序候选的 `movieDetails` 和 `conditionRecall` 拼成 `recommend`，[recommandAgent.py:1011-1019](E:/movie/movieAGI/movieAGI/agent/subagent/recommandAgent.py:1011)。它本身不生成中文推荐理由；上层 `Manager.movieDescribe` 再把电影实体交给聊天 Agent，最后由 RPC 返回回答和电影 ID。推荐图的终点是结构化电影列表，不是最终 UI 文案。

## 9. 阅读时保留的边界和未查范围

- 本文确认的是当前静态源码分支和数据结构；没有在本篇内运行服务、调用外部模型或验证数据库结果。
- `recommendServer.py` 的当前在线职责是查询预计算表；ALS 训练和全量生成在 `ALSModel.py`、`MovieRecommendationGenerater.py`，不是同一个请求路径。
- embedding 使用 FAISS 索引构建时的智谱 `embedding-3`；DeepSeek 负责聊天/结构化 LLM，不等于替换了已有向量空间。
- 过滤器的置信度排序调用没有接回结果，是源码可见的待核对点；不要把注释中的“优先强条件”当作已验证行为。
- 外置 MCP 的 PostgreSQL 连接和模型训练配置属于部署配置，本文只描述读写关系，不复制密钥或连接串。

继续阅读：先看 [Python Agent 阅读指南](E:/movie/movieAGI/movieAGI/doc/python-agent-reading-guide.md) 了解 `Manager` 如何组装 `RecommendState`，再看 [画像与记忆阅读指南](E:/movie/movieAGI/movieAGI/doc/profile-and-memory-reading-guide.md) 理解 `userProfile` 和 `summary_msg` 的来源。
