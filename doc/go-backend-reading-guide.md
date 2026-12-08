# Go 后端：沿一次请求阅读业务边界

- **核对日期：** 2026-10-30。
- **分支：** `v1`。
- **commit：** `aa4b54ec82f0ec9981200d7b11e66780234dff4d`。
- **范围：** 只看 `go_backend/` 的启动、认证、电影业务、会话与 gRPC；不介绍前端实现。
- **工作区口径：** 当前工作区已有恢复与 DeepSeek 修改；上面的 HEAD 不是工作区快照，不能用它覆盖当前源码判断。
- **证据口径：** 本文是当前源码的静态阅读。引用表示已定位到对应代码；不把注释、README 或旧运行记录当成当前行为，也不声称本篇重新执行了接口测试。

本文的主线很短：Go 进程先把两个 PostgreSQL 连接、Redis 缓存和 Python gRPC 客户端装配好；HTTP 请求进入 Gin 后，公开认证路由直接处理登录注册，电影与聊天路由先经过 JWT；电影请求在 Go 内完成查询和返回，聊天请求则由 Go 分配会话、调用 Python，再把 Python 返回的电影 ID 补成电影详情。

## 0. 先记住一条请求主线

```text
进程启动
  → 读取环境配置
  → movies DB + agent DB + gRPC pool + Redis/cache
  → 预热 TopK/HotK 与 Bloom，启动评分聚合器
  → Gin 注册 /api 路由

HTTP 请求
  → CORS
  → /api/auth/* 直接进入认证处理
  → /api/movies/* 或 /api/chat/* 先 JWTAuth
  → handler 解析输入、选择 PostgreSQL/Redis/RPC
  → 成功返回 JSON；错误在当前边界转成 HTTP 错误
```

启动入口是 [start.go:26](E:/movie/movieAGI/movieAGI/go_backend/start.go:26)。它依次加载配置、初始化密钥和数据路径、连接两个数据库、建立 RPC 池、初始化缓存并预热，之后才注册 Gin 路由。[start.go:29](E:/movie/movieAGI/movieAGI/go_backend/start.go:29)–[start.go:81](E:/movie/movieAGI/movieAGI/go_backend/start.go:81)

这意味着“Go 后端启动成功”不等于“AI 推荐可用”：HTTP 进程可以在 RPC 初始化警告后继续启动；聊天请求真正调用 Python 时才暴露 RPC 故障。[start.go:53](E:/movie/movieAGI/movieAGI/go_backend/start.go:53)–[start.go:57](E:/movie/movieAGI/movieAGI/go_backend/start.go:57)

## 1. 启动时谁拥有哪些资源

`config.Load()` 只负责把环境变量和默认值装进 `Config`，包括两个 PostgreSQL DSN、JWT、gRPC 地址/超时、Redis 和数据文件路径。[config.go:55](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:55)–[config.go:90](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:90)

启动时有两个数据库连接：

| 连接 | 用途 | 代码入口 |
|---|---|---|
| `movies` | 用户、电影、评分、标签、类型、详情、推荐结果、评论 | [models/movies/InitDB.go:101](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:101)、[models/movies/InitDB.go:112](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:112) |
| `agent` | 主题、聊天历史、会话画像、用户画像 | [models/agent/InitDB.go:12](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:12)、[models/agent/InitDB.go:29](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:29) |

电影库的 `MigrateTables()` 声明 GORM 模型和额外索引，但启动入口当前没有调用 `InitData()` 或 `MigrateTables()`；`InitData()` 的删除表和 CSV 导入是显式函数，不是普通启动必经步骤。[InitDB.go:29](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:29)–[InitDB.go:66](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:66)、[InitDB.go:129](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:129)–[InitDB.go:153](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:153)

Redis 初始化失败不会让 `cache.Init()` 返回失败，代码选择记录 warning 并允许降级运行。[cache/client.go:163](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:163)–[cache/client.go:169](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:169) 这解释了为什么详情、榜单和会话分配都有 PostgreSQL 或直接查询的后路。

## 2. 一次认证请求：登录、注册和 JWT

### 2.1 路由边界

`/api/auth/login`、`/register`、`/refresh` 是公开路由；电影组和聊天组分别挂上 `JWTAuth()`，聊天组再挂五分钟超时中间件。[start.go:91](E:/movie/movieAGI/movieAGI/go_backend/start.go:91)–[start.go:124](E:/movie/movieAGI/movieAGI/go_backend/start.go:124)

当前源码中的业务路由是：

| 路由组 | 实际路径后缀 | handler / 用途 |
|---|---|---|
| 认证 | `POST /api/auth/login`、`POST /api/auth/register`、`POST /api/auth/refresh` | 登录、注册、刷新令牌 |
| 电影 | `GET /api/movies/:id`、`top-rated`、`popular`、`recommendations`、`search`、`history`、`my-rating` | 详情、榜单、首页、搜索、历史评分 |
| 电影写入 | `POST /api/movies/rate`、`tag`、`comment`；`GET /api/movies/comments` | 评分、标签、评论读写 |
| 聊天 | `GET /api/chat/conversations`、`/conversations/:theme/messages`；`POST /api/chat/conversations`、`/send`；`PUT /api/chat/conversations/:theme` | 会话列表、历史、创建、发送和改名 |

路由定义集中在 [start.go:94](E:/movie/movieAGI/movieAGI/go_backend/start.go:94)–[start.go:124](E:/movie/movieAGI/movieAGI/go_backend/start.go:124)；表中没有把反向代理的非 `/api` 请求列入业务 API。

### 2.2 登录发生什么

触发：客户端提交 `username` 和 `password`。

谁推进：`Login` 解析 JSON，开启 GORM 事务，调用 `src.LogIN` 查询用户并用 bcrypt 比较密码；成功后用用户名生成 access token 和 refresh token。[login.go:31](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:31)–[login.go:83](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:83)

状态变化：认证本身主要读 `users`，不会创建会话；返回 JSON 包含 `token`、`refresh_token` 和用户摘要。[login.go:72](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:72)–[login.go:80](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:80)

失败边界：请求绑定失败或用户不存在返回 400；令牌生成失败返回 500。JWT 的签名算法、issuer、过期时间和 secret 校验集中在 [jwt.go:23](E:/movie/movieAGI/movieAGI/go_backend/utils/jwt.go:23)–[jwt.go:80](E:/movie/movieAGI/movieAGI/go_backend/utils/jwt.go:80)。

注册走另一条写入路径：先查询用户名是否存在，再用 bcrypt 哈希密码并插入 `users`，成功后也返回两种令牌；刷新接口则验证 refresh token，重新签发令牌，不创建聊天会话。[login.go:84](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:84)、[User.go:36](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/User.go:36)、[login.go:141](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/login.go:141)。

### 2.3 JWT 中间件如何把 token 变成用户 ID

`JWTAuth()` 先要求 `Authorization: Bearer <token>`，再验证 token，取出 claims 中的用户名，并回查 `movies.DefaultDB` 的用户 ID；只有这一步成功，才把 `uint` 用户 ID 放进 Gin context 的 `user` 键。[auth.go:15](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:15)–[auth.go:46](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:46)

所以后续 handler 不应把 token 当成用户主键：它们读取的是 `c.Get("user")` 得到的数据库 ID。缺 header、格式不对和 token 无效的分支都会调用 `Abort()`。用户名回查失败则写 401、尝试重定向后返回，没有同样调用 `Abort()`；不能把两类分支都概括为已经显式中止 Gin 后续处理。[auth.go:18](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:18)–[auth.go:45](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:45)

## 3. 一次电影查询：详情、榜单、首页和搜索

### 3.1 电影详情的三段式读取

触发：`GET /api/movies/:id`。

1. 解析 ID；格式错误直接 400。
2. 如果缓存已启用，先问 Bloom；Bloom 明确判断不存在时直接 404。
3. 再查详情 Hash；命中则转换为 `MovieInfoStruct` 返回，未命中则从 `moviedetails` 查询并回填缓存。[movieDetail.go:20](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:20)–[movieDetail.go:47](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:47)

缓存的详情字段是 title、overview、评分、类型、演员、导演、日期和热度，默认 TTL 一小时。[detail.go:15](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:15)–[detail.go:42](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:42)、[detail.go:100](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:100)–[detail.go:143](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:143)

这里要区分两个“详情转换”：缓存命中时由 handler 自己解析 JSON 字段，[movieDetail.go:56](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:56)–[movieDetail.go:98](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:98)；数据库路径由 `src.MovieInfo` 使用 `moviedetails` 的预计算平均分和评分数。[movieDetail.go:84](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:84)–[movieDetail.go:97](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:97)

### 3.2 TopK/HotK 的缓存边界

第一页且缓存可用时，`GetTopK`/`GetHotK` 先读 Redis ZSET；缓存空、出错、不可用或请求了后续页时，回到 PostgreSQL 查询。[rank.go:25](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rank.go:25)–[rank.go:54](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rank.go:54)、[rank.go:76](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rank.go:76)–[rank.go:105](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rank.go:105)

缓存使用 `movie:topk:rating` 与 `movie:topk:hot` 两个 ZSET，启动预热默认写入前 100 条；handler 最终仍用数据库批量查详情，因此 ZSET 主要保存有序 ID，不保存完整电影对象。[topk.go:16](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:16)–[topk.go:20](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:20)、[topk.go:97](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:97)–[topk.go:147](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:147)

首页推荐 `/recommendations` 的 handler 先调用 `MaybeInterested`；没有个性化结果才走 `ColdStart`，然后批量取详情。[movieHome.go:17](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieHome.go:17)–[movieHome.go:57](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieHome.go:57)

### 3.3 搜索为什么依赖数据库扩展

`/search` 建立十秒 context，解析 `q/page/limit`，调用 `FuzzySearch`，再批量查详情。[search.go:16](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/search.go:16)–[search.go:56](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/search.go:56)

`FuzzySearch` 依赖 PostgreSQL `pg_trgm` 的 `similarity()` 和 `%` 运算符，并在 title、actors、directors 上做模糊匹配。[movieDetail.go:130](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:130)–[movieDetail.go:169](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:169) 因此扩展缺失时，路由结构仍在，但搜索会在数据库函数处失败。

## 4. 一次评分、标签或评论请求：谁写入什么

评分读取 `GET /my-rating` 直接查 `ratings`，无记录返回 `rating: null`。[rating.go:18](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:18)–[rating.go:48](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:48)

提交评分时先解析 movie ID 和 0–5 分，查是否已有评分，然后同步写入 `ratings`。新评分在 Redis `movie:pending:{id}` 增加 `sum/count`；修改评分只写分差并保持 count 不变。[rating.go:51](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:51)–[rating.go:114](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:114)、[pending.go:28](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:28)–[pending.go:57](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:57)

pending 写入放在独立 goroutine 中；`Incr`/`UpdatePending` 失败时只记录日志，不向已经返回成功的 HTTP 请求补偿。因此“原始评分已落 PG”不等于“评分增量一定已经进入 Redis”。[rating.go:91](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:91)–[rating.go:112](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:112)

标签请求要求非空字符串，并先查重复再写 `tags`。[addTag.go:16](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/addTag.go:16)–[addTag.go:56](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/addTag.go:56)

评论请求要求非空内容，写入 `comments`；读取评论支持分页，并额外查询总数以生成 `hasMore`。[comment.go:12](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/comment.go:12)–[comment.go:84](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/comment.go:84)

评分聚合器每 30 秒扫描 pending，先读 `moviedetails` 当前平均分/数量，再按新评分或修改分差计算新值，写回 PostgreSQL；处理成功后清理 pending、刷新榜单并删除受影响详情缓存。[aggregator.go:27](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:27)–[aggregator.go:37](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:37)、[aggregator.go:97](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:97)–[aggregator.go:162](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:162)

这里的“成功”不是跨系统事务：聚合先更新 PG，再单独删除 Redis pending；两步之间进程故障可能重复应用，pending 写入失败又没有补偿，不能承诺故障后的下一轮一定不丢不重。[aggregator.go:138](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:138)–[aggregator.go:147](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:147)、[aggregator.go:215](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:215)–[aggregator.go:224](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:224)

## 5. 一次聊天请求：Go 只负责边界和汇总

聊天路由额外使用五分钟 context；`Timeout(300)` 只是给请求 context 加 deadline，实际 RPC 还会套自己的 timeout。[timeout.go:10](E:/movie/movieAGI/movieAGI/go_backend/middleware/timeout.go:10)–[timeout.go:17](E:/movie/movieAGI/movieAGI/go_backend/middleware/timeout.go:17)、[start.go:115](E:/movie/movieAGI/movieAGI/go_backend/start.go:115)–[start.go:123](E:/movie/movieAGI/movieAGI/go_backend/start.go:123)

触发：`POST /api/chat/send`，body 至少含 `theme`，可含 `message`。[agentMain.go:20](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:20)–[agentMain.go:25](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:25)

推进顺序：

1. `temp-` theme 走新会话分支；否则用 theme ID 查出 user/session/theme 三元组。[agentMain.go:74](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:74)–[agentMain.go:91](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:91)
2. 新会话优先对 Redis key 做 `INCR`；key 不存在时 Redis 会直接从 0 建立并返回 1，不会因为“缺 key”自动查 PG。只有 Redis client 不可用或 `INCR` 出错时，`Alloc` 才调用 `restoreFromPG`；该恢复函数返回数据库已有的最大非负 session 值（无记录时为 0）。只有 `Alloc` 自身仍返回错误时，handler 才调用 `src.AllocateSessionID` 的 PG `max+1` 路径。[agentMain.go:96](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:96)–[agentMain.go:125](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:125)、[allocator.go:30](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:30)–[allocator.go:54](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:54)、[allocator.go:112](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:112)–[allocator.go:124](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:124)、[theme.go:56](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:56)–[theme.go:62](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:62)
3. `rpc.MovieAgent` 从连接池取一个 client，发送 user/session/message。[InitRpc.go:36](E:/movie/movieAGI/movieAGI/go_backend/rpc/InitRpc.go:36)–[InitRpc.go:43](E:/movie/movieAGI/movieAGI/go_backend/rpc/InitRpc.go:43)、[pool.go:104](E:/movie/movieAGI/movieAGI/go_backend/rpc/pool.go:104)–[pool.go:137](E:/movie/movieAGI/movieAGI/go_backend/rpc/pool.go:137)
4. Python 返回 response、movie IDs、theme ID；Go 把 Python 的正 theme ID 覆盖到最终 theme。[agentMain.go:130](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:130)–[agentMain.go:135](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:135)
5. 如果有电影 ID，Go 在 `movies` DB 批量查询详情；失败只记录 warning 并返回空 movies，不丢弃 AI 文本。[agentMain.go:137](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:137)–[agentMain.go:145](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:145)

最终 JSON 是 `ChatMessage`：id、role、content、timestamp、themeId，以及可选的电影详情数组。[conversationhistory.go:56](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/conversationhistory.go:56)–[conversationhistory.go:67](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/conversationhistory.go:67)

RPC 合约只有一个 `Agent.Chat`：请求有 user_id、session_id、message、timestamp、metadata；响应有 message、metadata、should_recommend、recommend_movies、theme_id。[agent.proto:1](E:/movie/movieAGI/movieAGI/go_backend/rpc/agent.proto:1)–[agent.proto:25](E:/movie/movieAGI/movieAGI/go_backend/rpc/agent.proto:25)

## 6. 读代码时最容易混淆的边界

- `theme_id` 是 agent DB 的主题记录 ID；`session_id` 是用户在会话序列中的编号；新会话在 Go 里先用 `temp-` 占位，再等待 Python 返回正式主题。
- Redis 里保存的是加速用的 ID、Hash 和计数，不是业务事实的唯一来源；电影详情和评分最终以 PostgreSQL 为准。
- Go 只知道 Python 的 gRPC 输入输出，不参与 Manager、FAISS、MCP 或画像推理；这些属于 [Python Agent 阅读指南](python-agent-reading-guide.md) 和 [推荐阅读指南](recommendation-reading-guide.md)。
- 对话消息和画像的双层缓存属于 Python 侧，见 [画像与记忆阅读指南](profile-and-memory-reading-guide.md)；Go 侧只负责会话 ID、主题和 HTTP 返回边界。
- 总体组件关系见 [慕语（CineWhisper） 总览](movieagi-overview.md)。

## 7. 静态核对的停止点

读完本文后，可以顺着四条线继续：

1. 从 [start.go:26](E:/movie/movieAGI/movieAGI/go_backend/start.go:26) 进入启动和资源装配。
2. 从 [auth.go:15](E:/movie/movieAGI/movieAGI/go_backend/middleware/auth.go:15) 进入认证上下文。
3. 从 [movieDetail.go:20](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:20) 进入缓存旁路读取。
4. 从 [agentMain.go:67](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:67) 进入会话分配和 Python RPC。

本文没有展开管理员导入、TLS 配置、GORM 全部模型关系和前端消费方式；这些内容留在对应源码或总览中，避免把一次请求的主线拆散。
