# 数据与缓存：从物理文件到 Redis/ PostgreSQL 的一致性边界

- **核对日期：** 2026-10-30。
- **分支：** `v1`。
- **commit：** `aa4b54ec82f0ec9981200d7b11e66780234dff4d`。
- **范围：** 只记录 Go 后端、两个 PostgreSQL 数据库、Go Redis 以及与 Python 缓存的交界；不介绍前端实现。
- **证据口径：** 本文是当前工作区源码的静态核对。工作区已有恢复和 DeepSeek 相关修改，HEAD 不是工作区快照；本文不把注释、README 或旧运行记录当成运行事实，也没有在本轮启动服务、连接数据库或写入数据。

这篇文档要回答的不是“有哪些缓存类”，而是：一次电影详情、评分或新会话请求，先触碰哪一层，哪一层是持久事实，哪些状态只是 Redis 中的加速或待聚合状态，以及发生故障时请求会在哪里停下。总体上，`movies` PostgreSQL 保存电影业务事实，`agent` PostgreSQL 保存主题和聊天历史；Go Redis 保存详情、榜单、存在性判断、评分增量和会话序号；Python 另有消息/画像缓存，详见 [画像与记忆阅读指南](profile-and-memory-reading-guide.md)。

建议按“物理位置 → 两库映射 → 启动迁移 → Redis key → 三条请求主线”的顺序阅读；每一节都保留触发、推进、状态变化和结束/失败边界。

## 0. 先看一张物理布局图

```text
E:/movie/movieAGI/movieAGI/
├─ go_backend/data/                  # 仓库内的 MovieLens CSV
│  ├─ movie.csv / rating.csv / tag.csv
│  └─ genome_tags.csv / genome_scores.csv / link.csv
├─ localData/FAISS/                  # 当前仓库的向量与 GTag 索引文件
├─ agent/localData/FAISS/            # Python 目录下另有 vectors/index.pkl
├─ migrations/                       # 手工 SQL，不是 Go main 的自动步骤
├─ go_backend/models/movies/         # movies DB 的 GORM 模型与导入器
├─ go_backend/models/agent/          # agent DB 的 GORM 模型
└─ go_backend/cache/                 # Go Redis 旁路缓存、预热、聚合器
```

仓库里确实有 CSV 和 FAISS 二进制文件，但 Go 启动不会根据“仓库里存在文件”自动导入。源码默认的 `DATA_PATH` 是 `E:/data/`，启动时把它拼成五个导入文件名；Python 配置默认的 FAISS 路径则仍是 `E:\agent\localData\FAISS\...`。[config.go:55](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:55)–[config.go:90](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:90)、[InitDB.go:103](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:103)–[InitDB.go:110](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:110)、[settings.py:47](E:/movie/movieAGI/movieAGI/agent/config/settings.py:47)–[settings.py:56](E:/movie/movieAGI/movieAGI/agent/config/settings.py:56)

但当前本地启动脚本明确覆盖了这些默认值：`E:/movie/start-local.ps1` 先把项目根设为 `E:\movie\movieAGI\movieAGI`，再把 FAISS vectors/GTag 指向项目 `localData/FAISS`，把 `DATA_PATH` 指向项目 `go_backend/data`。[start-local.ps1:9](E:/movie/start-local.ps1:9)–[start-local.ps1:10](E:/movie/start-local.ps1:10)、[start-local.ps1:43](E:/movie/start-local.ps1:43)–[start-local.ps1:48](E:/movie/start-local.ps1:48) 因此经该脚本启动时，运行值是当前项目内的索引和 CSV；只有绕过脚本、直接启动模块时才会落回各自源码默认值。向量构建和推荐调用继续读 [推荐阅读指南](recommendation-reading-guide.md)。

## 1. 两个 PostgreSQL 连接：先分清数据库边界

Go 配置分别生成 `movies` 和 `agent` 两个 DSN；`start.go` 先连接 movies DB，再连接 agent DB，连接失败会直接结束 `main` 的启动路径。[config.go:62](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:62)–[config.go:72](E:/movie/movieAGI/movieAGI/go_backend/config/config.go:72)、[start.go:42](E:/movie/movieAGI/movieAGI/go_backend/start.go:42)–[start.go:51](E:/movie/movieAGI/movieAGI/go_backend/start.go:51)

### 1.1 movies DB：电影和用户业务事实

`go_backend/models/movies/InitDB.go` 的 `MigrateTables()` 当前列出以下 GORM 模型；这是一份“Go 迁移意图”，不是说本次启动已经执行过迁移，因为 `start.go` 没有调用它。[InitDB.go:129](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:129)–[InitDB.go:153](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:153)

| 业务事实 | 模型/表名线索 | 读写主线 |
|---|---|---|
| 用户 | `User` → `users` | 登录、JWT 回查用户 ID、评分/评论/标签的归属；字段见 [User.go:13](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/User.go:13)–[User.go:17](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/User.go:17) |
| 基础电影 | `Movie` → `movies` | 电影标题、年份，以及 ratings/tags/genres 的关联；见 [Movie.go:9](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Movie.go:9)–[Movie.go:17](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Movie.go:17) |
| 电影详情 | `MovieDetails` → `moviedetails` | JSONB 类型、演员、导演、简介，以及预计算 `avg_rating`/`rating_count`/热度；见 [movieDetail.go:15](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:15)–[movieDetail.go:27](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:27) 和 [movieDetail.go:44](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:44)–[movieDetail.go:47](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/movieDetail.go:47) |
| 用户评分 | `Rating` → `ratings` | 用户-电影复合键，原始评分是事实；详情表中的平均分由聚合器刷新；见 [Rating.go:11](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Rating.go:11)–[Rating.go:18](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Rating.go:18) |
| 用户标签 | `Tag` → `tags` | 用户给电影增加的自由标签；见 [Tag.go:8](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Tag.go:8)–[Tag.go:16](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/Tag.go:16) |
| 类型关系 | `Genre`、`GenreMovie` → `genres`、`genre_movies` | 电影与类型的多对多关系；中间表显式指定为 `genre_movies`。[genreMovie.go:3](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/genreMovie.go:3)–[genreMovie.go:10](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/genreMovie.go:10) |
| Genome 标签 | `GTag`、`GTagScore` → `g_tags`、`g_tag_scores`（Python 模型显式如此） | CSV 导入与内容/标签推荐使用；Go 模型字段和复合唯一键见 [GTagScore.go:3](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/GTagScore.go:3)–[GTagScore.go:9](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/GTagScore.go:9) |
| 冷启动榜单 | `Top` → `top` | `ColdStart` 按 rank 取电影 ID；见 [recommendation.go:57](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:57)–[recommendation.go:87](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:87) |
| 偏好 | `Preference` → `preference` | 用户与类型的偏好分；表名显式指定，见 [preference.go:3](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/preference.go:3)–[preference.go:15](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/preference.go:15) |
| 评论 | `Comment` → `comments`（GORM 默认复数表名） | 用户对电影的自由文本和时间；见 [comment.go:9](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/comment.go:9)–[comment.go:18](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/comment.go:18) |

推荐结果有一个容易混淆的双模型：`Recommendation` 出现在 Go 的 `AutoMigrate` 列表中，而 `MovieRecommendation` 显式指定表 `movierecommendation`，首页 `MaybeInterested` 查询的是后者。[InitDB.go:131](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:131)–[InitDB.go:145](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:145)、[recommendation.go:10](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:10)–[recommendation.go:35](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/recommendation.go:35)

这意味着阅读或恢复数据库时，不能只看 `AutoMigrate` 列表就推断所有运行时查询表都在其中：`movierecommendation` 的存在、来源和填充方式应单独核对。Go 额外索引代码也直接引用了 `movierecommendation(user_id, rating DESC)`。[InitDB.go:164](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:164)–[InitDB.go:174](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:174)

### 1.2 agent DB：主题、聊天历史，以及 Go 侧声明的画像模型

Go agent DB 的迁移列表包含 `ConversationHistory`、`Theme`、`SessionProfile` 和 `UserProfile`。[InitDB.go:14](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:14)–[InitDB.go:26](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:26)

| 事实 | Go 表名 | 关键状态 |
|---|---|---|
| 主题 | `theme` | `(user_id, session_id)` 关联一次会话；`session_id=-1` 是待激活占位，正式会话为非负数。[theme.go:12](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:12)–[theme.go:24](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:24) |
| 聊天历史 | `conversationhistory` | `theme_id`、消息正文、角色、`idx`、是否 summary 的 `tag`；表名显式指定。[conversationhistory.go:46](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/conversationhistory.go:46)–[conversationhistory.go:67](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/conversationhistory.go:67) |
| 会话画像 | `session_profile` | `session_id`、字符串 `user_id`、`profile_tags` JSONB、文本画像；见 [sessionProfile.go:9](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/sessionProfile.go:9)–[sessionProfile.go:22](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/sessionProfile.go:22) |
| 用户画像 | Go `UserProfile.TableName()` 返回 `user_profile` | `user_id`、画像文本和标签；见 [userProfile.go:7](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/userProfile.go:7)–[userProfile.go:16](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/userProfile.go:16) |

这里要区分“Go 声明了哪些模型”和“当前主调用链把数据写到哪里”：

1. Go `agent.InitDB.MigrateTables()` 的列表包含 `SessionProfile`、`UserProfile`，但 `start.go` 只调用 `agent.ConnectDB()`，没有调用 `agent.MigrateTables()`；这份列表只是迁移声明，不能推出 agent DB 启动时已经建有画像表。[InitDB.go:14](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:14)–[InitDB.go:26](E:/movie/movieAGI/movieAGI/go_backend/models/agent/InitDB.go:26)、[start.go:47](E:/movie/movieAGI/movieAGI/go_backend/start.go:47)–[start.go:51](E:/movie/movieAGI/movieAGI/go_backend/start.go:51)
2. 当前 Python 主调用链在 `movieAGI.py:createAgentPool` 中把 `msg_url=MSG_URL`、`db_url=DB_URL` 传给 `MsgCacheLayer`；`ProfileCache` 用 `db_url` 创建画像引擎，所以会话画像和用户画像的 PG 读写目标是 `DB_URL` 对应的 movies DB。[movieAGI.py:11](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:11)–[movieAGI.py:27](E:/movie/movieAGI/movieAGI/agent/movieAGI.py:27)、[ProfileCache.py:62](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:62)–[ProfileCache.py:85](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:85)
3. 同一主调用链里的 `PgMsgCache` 使用 `MSG_URL` 读取和写入 `theme`、`conversationhistory`，因此消息/主题仍落在 agent DB。[PgMsgCache.py:22](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:22)–[PgMsgCache.py:45](E:/movie/movieAGI/movieAGI/agent/cache/PgMsgCache.py:45)
4. `001_add_session_profile.sql` 也明确针对 movies DB，修改 `public.userprofile` 并创建 `public.session_profile`；Python `UserProfile` 没有显式 `__tablename__`，而 Go `UserProfile.TableName()` 返回 `user_profile`，这是表名层面的源码差异。[001_add_session_profile.sql:1](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:1)–[001_add_session_profile.sql:20](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:20)、[movies.py:67](E:/movie/movieAGI/movieAGI/agent/table/movies.py:67)–[movies.py:72](E:/movie/movieAGI/movieAGI/agent/table/movies.py:72)、[userProfile.go:7](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/userProfile.go:7)–[userProfile.go:16](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/userProfile.go:16)

所以按当前 Python 主调用链，画像数据归属于 movies DB 的 `userprofile`/`session_profile`，消息与主题归属于 agent DB；Go agent 侧的画像模型只是未被启动入口调用的迁移声明。画像读写细节留给 [画像与记忆阅读指南](profile-and-memory-reading-guide.md)。

## 2. 配置、启动与迁移：哪些会自动发生

### 2.1 Go 启动顺序

触发：运行 Go `main`。

谁推进：`start.go` 按顺序加载环境配置、初始化 JWT 密钥和数据路径、连接两库、初始化 gRPC、初始化 Redis/cache。[start.go:26](E:/movie/movieAGI/movieAGI/go_backend/start.go:26)–[start.go:62](E:/movie/movieAGI/movieAGI/go_backend/start.go:62)

缓存成功建立后，启动入口用五分钟 context 做一次 TopK/HotK 与 Bloom 预热，然后用独立 background context 启动评分聚合器。[start.go:64](E:/movie/movieAGI/movieAGI/go_backend/start.go:64)–[start.go:73](E:/movie/movieAGI/movieAGI/go_backend/start.go:73)、[warmup.go:31](E:/movie/movieAGI/movieAGI/go_backend/cache/warmup.go:31)–[warmup.go:60](E:/movie/movieAGI/movieAGI/go_backend/cache/warmup.go:60)

状态变化：预热把 PostgreSQL 中的榜单 ID 写入 Redis ZSET，把 `moviedetails.id` 重建为 Bloom 位图；聚合器随后每 30 秒扫描评分 pending。[warmup.go:49](E:/movie/movieAGI/movieAGI/go_backend/cache/warmup.go:49)–[warmup.go:85](E:/movie/movieAGI/movieAGI/go_backend/cache/warmup.go:85)、[aggregator.go:27](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:27)–[aggregator.go:37](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:37)

失败边界：Redis 连接失败时 `cache.Init` 记录 warning 但不返回错误，允许 Go 继续降级运行；预热错误也只记录 warning。[client.go:163](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:163)–[client.go:169](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:169)、[start.go:59](E:/movie/movieAGI/movieAGI/go_backend/start.go:59)–[start.go:70](E:/movie/movieAGI/movieAGI/go_backend/start.go:70)

### 2.2 CSV 导入不是普通启动步骤

`InitData()` 的顺序是删除当前数据库全部表、重新迁移、再导入 movie/rating/tag/genome tag/genome score；其中 `DropAllTables()` 会枚举并删除表。[InitDB.go:29](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:29)–[InitDB.go:66](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:66)、[InitDB.go:69](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:69)–[InitDB.go:98](E:/movie/movieAGI/movieAGI/go_backend/models/movies/InitDB.go:98)

当前 `start.go` 中调用 `InitData()` 的代码是注释状态，因此不能把它当成每次启动都会执行的初始化。这个函数具有破坏性，本文没有调用，也没有连接或修改数据库。[start.go:75](E:/movie/movieAGI/movieAGI/go_backend/start.go:75)–[start.go:79](E:/movie/movieAGI/movieAGI/go_backend/start.go:79)

两个迁移 SQL 也应视为人工运维步骤：

- `001_add_session_profile.sql` 增加画像 JSONB 列、创建 `session_profile`、索引和更新时间触发器。[001_add_session_profile.sql:11](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:11)–[001_add_session_profile.sql:44](E:/movie/movieAGI/movieAGI/migrations/001_add_session_profile.sql:44)
- `002_restore_movie_database.sql` 开启 `pg_trgm`，并在锁住 `users` 后推进 `users_id_seq`，避免恢复数据后新用户序列回退。[002_restore_movie_database.sql:1](E:/movie/movieAGI/movieAGI/migrations/002_restore_movie_database.sql:1)–[002_restore_movie_database.sql:16](E:/movie/movieAGI/movieAGI/migrations/002_restore_movie_database.sql:16)

## 3. Go Redis：六类状态，六种一致性含义

`cache.Init()` 把详情、榜单、Bloom、评分 pending、会话分配器、统计、聚合器和预热器组合成一个 `CacheInstance`。[client.go:17](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:17)–[client.go:33](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:33)、[client.go:174](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:174)–[client.go:201](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:201)

| Redis 状态 | Key / 结构 | 它代表什么 | 回源或清理 |
|---|---|---|---|
| 详情 | `movie:detail:{movie_id}` Hash，默认一小时 TTL | `moviedetails` 的临时镜像，含 title、简介、JSON 字段、评分和热度 | 缺失时读 PG 并回填；评分聚合成功后删受影响详情 |
| 评分榜 | `movie:topk:rating` ZSET | 按 `avg_rating` 排序的电影 ID | 空或刷新时查 PG `TopK`；默认前 100 条 |
| 热度榜 | `movie:topk:hot` ZSET | 按 `rating_count` 排序的电影 ID | 空或刷新时查 PG `HotK`；默认前 100 条 |
| 存在性 | `movie:bloom` String 位图 + `movie:bloom:size` | 详情 ID 的“可能存在”判断 | handler 收到 false 时直接返回 404；true 只表示继续查 Hash/PG，启动时从 `moviedetails.id` 重建 |
| 评分 pending | `movie:pending:{movie_id}` Hash `{sum,count}` | 尚未写回详情表的评分增量 | 仅在聚合成功路径删除；PG 更新与 Redis 删除非同一事务，故障边界见 3.3 |
| 会话序号 | `user:session:next:{user_id}` 整数 | 每个用户下一个可分配的 session 序号 | `Alloc` 对缺失 key 直接 `INCR`；Redis client 不可用或 INCR 出错时才从 agent DB 的 `theme` 恢复 |

详情 key、字段和 TTL 定义在 [detail.go:14](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:14)–[detail.go:32](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:32)，榜单 key 与默认 K 在 [topk.go:16](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:16)–[topk.go:20](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:20)，pending 的 key 和字段在 [pending.go:10](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:10)–[pending.go:19](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:19)，会话序号 key 在 [allocator.go:13](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:13)–[allocator.go:15](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:15)。

### 3.1 详情：Bloom → Hash → PG

触发：详情 handler 或其他 Go 组件请求一个 movie ID。

谁推进：外层先调用 `MayExist`，通过后再 `GetDetail`；`CacheInstance.GetDetail` 未命中时调用 `LoadFromPG`，从 `moviedetails` 构造缓存结构并回填。[client.go:35](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:35)–[client.go:56](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:56)、[detail.go:152](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:152)–[detail.go:186](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:186)

状态变化：命中只读 Redis；未命中会增加 miss 统计、读 PostgreSQL，并写入一小时 Hash。Redis 不可用时详情缓存本身返回空，业务层仍可以走 PG。[detail.go:51](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:51)–[detail.go:65](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/detail.go:65)、[client.go:45](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:45)–[client.go:55](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:55)

Bloom 只表达“可能存在”：Redis 不可用、Bloom 尚未初始化或读取出错时，代码返回 true 让查询继续；所有 hash 位都存在才是可能存在，任一位为 0 才能判定不存在。当前详情 handler 对 false 直接返回 HTTP 404，对 true 才继续查详情 Hash/PG。[bloom.go:71](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/bloom.go:71)–[bloom.go:98](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/bloom.go:98)、[movieDetail.go:27](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:27)–[movieDetail.go:33](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/movieDetail.go:33)

### 3.2 榜单：Redis 只存有序 ID

`TopkCache` 从 ZSET 取 ID；缓存为空或 Redis 不可用时，外层先刷新，再重新读取。[client.go:66](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:66)–[client.go:86](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:86)、[topk.go:39](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:39)–[topk.go:65](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:65)

刷新时从 movies DB 的 `TopK`/`HotK` 查询 ID 和评分，删除旧 ZSET，再按分数写入；因此榜单缓存不是完整电影对象，最终详情仍需要 PostgreSQL 或详情缓存。[topk.go:97](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:97)–[topk.go:147](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/topk.go:147)、[rank.go:9](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/rank.go:9)–[rank.go:42](E:/movie/movieAGI/movieAGI/go_backend/models/movies/src/rank.go:42)

### 3.3 评分：原始评分先落 PG，汇总字段延迟更新

触发：用户提交新评分或修改已有评分。

谁推进：handler 先同步写 `ratings`；随后在独立 goroutine 中，新评分调用 `Pending().Incr`，把 `sum` 和 `count` 放入对应 Hash；修改评分调用 `UpdatePending`，只增加分差、不增加 count。pending 写失败时只记录日志，不向已返回成功的请求补偿。[rating.go:85](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:85)–[rating.go:112](E:/movie/movieAGI/movieAGI/go_backend/webControl/movies/rating.go:112)、[pending.go:28](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:28)–[pending.go:57](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/pending.go:57)

随后聚合器每 30 秒扫描 `movie:pending:*`，把 `count>=50` 的项优先处理，但仍会继续处理普通项；它读取 `moviedetails.avg_rating/rating_count`，计算新平均分和数量，成功后清理 pending，刷新两个榜单并删除受影响详情。[aggregator.go:79](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:79)–[aggregator.go:95](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:95)、[aggregator.go:97](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:97)–[aggregator.go:162](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:162)

结束条件：`aggregateSingle` 更新 PG 成功后才单独删除 Redis pending；当前两步不是跨系统事务，PG 更新后进程故障可能导致下一轮重复应用，pending 写入失败又可能让增量丢失，不能保证故障后的下一轮一定不丢不重。[aggregator.go:129](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:129)–[aggregator.go:148](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:148)、[aggregator.go:215](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:215)–[aggregator.go:224](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/aggregator.go:224)

因此读取层要区分两种“评分”：`ratings` 是用户提交后的原始事实，`moviedetails` 和榜单中的平均分/数量在聚合周期内可能暂时落后；详情缓存删除发生在聚合之后，下一次详情读取才重新装入最新汇总值。

### 3.4 会话序号：Redis 原子递增，agent DB 负责恢复依据

触发：Go 聊天入口收到 `temp-` 会话，或者需要为用户创建新的会话 ID。

谁推进：`Allocator.Alloc` 对 `user:session:next:{user}` 直接做 Redis `INCR`；key 不存在时 Redis 会创建它并返回 1，不会因为缺 key 自动查 PG。只有 Redis client 不可用或 `INCR` 出错时，`Alloc` 才调用 `restoreFromPG`，返回已有最大非负 session（无记录时为 0）。`GetNext` 和 `Restore` 另有缺 key 回源/写回逻辑，但当前聊天 handler 调用的是 `Alloc`。[allocator.go:30](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:30)–[allocator.go:54](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:54)、[allocator.go:57](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:57)–[allocator.go:109](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:109)、[agentMain.go:101](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:101)–[agentMain.go:118](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:118)

`backupToPG` 目前是空实现；Redis 分配值并不会单独写入一张“序号表”，而 `Alloc` 的 PG 降级返回的是当前最大值，不是自动加一。只有 handler 在 `Alloc` 仍返回错误时才走 `src.AllocateSessionID` 的 `max+1` 分支。[allocator.go:112](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:112)–[allocator.go:132](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:132)、[theme.go:46](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:46)–[theme.go:62](E:/movie/movieAGI/movieAGI/go_backend/models/agent/src/theme.go:62)、[agentMain.go:111](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:111)–[agentMain.go:118](E:/movie/movieAGI/movieAGI/go_backend/webControl/agent/agentMain.go:118)

这条边界与 Go 聊天流程相连：`temp-`、占位主题、正式主题和返回的电影详情由 [Go 后端阅读指南](go-backend-reading-guide.md) 统一叙述；本篇只保留序号和持久层的关系。

## 4. Python 消息/画像缓存：这里只记交界

Python `MsgCacheLayer` 把 Redis 消息缓存、agent DB 消息持久化和画像缓存组合起来：读时 Redis miss 回到 PG，再回填 Redis；PG 也不存在时返回 `new_session=True`，而不是在读路径立刻创建主题。[MsgCacheLayer.py:28](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:28)–[MsgCacheLayer.py:41](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:41)、[MsgCacheLayer.py:91](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:91)–[MsgCacheLayer.py:129](E:/movie/movieAGI/movieAGI/agent/cache/MsgCacheLayer.py:129)

其消息 key 是 `msg_cache:{user_id}:{session_id}` Hash，包含 `theme_id`、两个计数器和序列化 messages，TTL 来自 `REDIS_SESSION_TTL`（默认配置为 1800 秒）。[RedisMsgCache.py:27](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:27)–[RedisMsgCache.py:37](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:37)、[RedisMsgCache.py:42](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:42)–[RedisMsgCache.py:63](E:/movie/movieAGI/movieAGI/agent/cache/RedisMsgCache.py:63)

画像缓存的 key 是 `session_profile:{user_id}:{session_id}` 和 `user_profile:{user_id}`，写入顺序是 PG 成功后再写 Redis，Redis 失败时下次可以从 PG 回填。[ProfileCache.py:45](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:45)–[ProfileCache.py:60](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:60)、[ProfileCache.py:138](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:138)–[ProfileCache.py:196](E:/movie/movieAGI/movieAGI/agent/cache/ProfileCache.py:196)

这里不展开 Manager、summary、画像合并和推荐调用；请沿 [画像与记忆阅读指南](profile-and-memory-reading-guide.md) 阅读。数据归属的 movies/agent 差异见本文第 1.2 节，不要把 Python 包名自动当成数据库名。

## 5. 读完后的关键判断

- **事实源：** 用户、原始评分、电影详情、主题和聊天历史应以 PostgreSQL 表为准；Redis 详情、榜单和 Bloom 是可重建镜像，pending 是尚未完成的增量。
- **延迟窗口：** 评分写入 `ratings` 后，`moviedetails` 的平均分/数量要等聚合器下一轮；榜单和详情缓存随后才刷新/失效。
- **故障降级：** Redis 连接失败不会阻止 Go 进程初始化；详情和榜单可回源 PG，会话分配的 `Alloc` 也有 PG 降级，但缺失 key 本身不会触发回源，且降级会影响并发唯一性。[client.go:163](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:163)–[client.go:204](E:/movie/movieAGI/movieAGI/go_backend/cache/client.go:204)、[allocator.go:30](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:30)–[allocator.go:54](E:/movie/movieAGI/movieAGI/go_backend/cache/session/allocator.go:54)
- **Bloom 语义：** false 是“一定不存在”，true 只是“可能存在”；Redis 不可用时故意返回 true，不能把 Bloom 当作唯一数据源。[bloom.go:71](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/bloom.go:71)–[bloom.go:98](E:/movie/movieAGI/movieAGI/go_backend/cache/movie/bloom.go:98)
- **迁移边界：** `AutoMigrate` 和 `migrations/*.sql` 都不是当前 `main` 的自动步骤；`MovieRecommendation` 未出现在 Go `AutoMigrate` 列表。画像主调用链使用 movies DB 的 `userprofile`/`session_profile`，Go agent 侧只是未被启动入口调用的画像迁移声明；源码默认目录与 `start-local.ps1` 覆盖后的运行目录也应区分。

## 6. 关联阅读

- [慕语（CineWhisper） 总览](movieagi-overview.md)：全局模块地图、当前恢复状态和已实测链路由总览统一记录。
- [Go 后端阅读指南](go-backend-reading-guide.md)：HTTP 路由、JWT、电影请求、会话分配与 gRPC 返回边界。
- [Python Agent 阅读指南](python-agent-reading-guide.md)：gRPC 之后的 Manager、图调度和模型调用。
- [推荐阅读指南](recommendation-reading-guide.md)：FAISS、推荐子流程和电影 ID 生成。
- [画像与记忆阅读指南](profile-and-memory-reading-guide.md)：Python 消息缓存、session/user profile 和画像合并。

本文的停止点是“知道数据在哪里、谁是事实源、缓存何时失效/回源、哪些迁移不能误认为自动发生”。本轮没有声称运行验证；若要继续恢复，应先只读核对实际数据库 schema 和环境配置，再决定是否执行任何迁移。
