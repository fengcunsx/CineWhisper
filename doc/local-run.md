# 慕语（CineWhisper） 本地运行、恢复与打包

日常启动入口和运行脚本位于仓库根目录。

## 1. 本机日常使用

Go module 继续使用 movieAGI/go_backend，Python 入口继续使用 agent.movieAGI。

1. 确保 PostgreSQL、Redis 已运行。
2. 双击与 `setup-local.ps1` 同目录的 `start-local.cmd`。如果保留了旧版本，请确认选中的是当前仓库中的脚本。
3. 启动脚本先检查 `JWT_SECRET` 和 `JWT_REFRESH_SECRET` 等配置，首页返回 HTTP 200 后自动打开 <http://localhost:9090>。直接运行 `start-local.ps1` 可跳过自动打开浏览器。
4. 在注册页建立自己的账号，然后登录。
5. 双击 `stop-local.cmd` 结束本项目启动的服务。

停止脚本核对 PID、可执行文件路径和进程启动时间，避免杀掉 PID 被复用后的其他进程。它不会停止 PostgreSQL / Redis。日志在 `.runtime/*.out.log` 和 `.runtime/*.err.log`。

| 端口 | 服务 | 职责 |
| --- | --- | --- |
| 9090 | Go | 浏览器入口、API、页面反向代理 |
| 3000 | Next.js | 页面和静态资源，日常通过 Go 访问 |
| 50051 | Python gRPC | 一轮对话与推荐 |
| 8000 | MCP | 查询 PG 里的预计算 ALS 推荐，或冷启动榜单 |
| 5432 | PostgreSQL | `movies`、`agent` 两个数据库 |
| 6379 | Redis | 电影缓存、消息画像缓存、计数和待聚合数据 |

启动器不会自动接管未知的占用端口。重复运行时只复用进程记录匹配的本项目服务。源码修改后先停止，再重新启动；前端修改后使用 `start-local.ps1 -RebuildFrontend`。

## 2. 新机器第一次准备

适用环境：Windows、Python 3.12、Go 1.25 或更新版本、Node.js 22 或更新版本、PostgreSQL 17 客户端与服务端、Redis。当前一键脚本针对 Windows；没有验证 Linux/macOS 启动脚本。

```powershell
git clone https://github.com/fengcunsx/CineWhisper.git
cd CineWhisper
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-local.ps1 -PythonExe C:\path\to\python.exe
```

安装脚本创建 `.venv`，用 `requirements-runtime.lock.txt` 安装本次验证环境的 Python 依赖，并执行 `npm ci --legacy-peer-deps`。后一个参数用于兼容现有 React 19 与部分组件库的 peer dependency 声明。

`requirements-runtime.txt` 保存直接依赖和必要的兼容性约束；lock 文件固定本次 Windows/Python 3.12 的传递依赖版本。

把 `.env.example` 复制/配置为 `.env.local`（安装脚本在文件不存在时自动复制）：

- 填入 `DEEPSEEK_API_KEY` 与 `ZHIPU_API_KEY`。
- 通过 MOVIES_DB_* 和 AGENT_DB_* 配置电影库与会话库。Python 默认读取相同字段，也可显式设置 DB_URL / MSG_URL 覆盖。覆盖时请保证两端指向相同的库，并对 URL 中的密码做 URL 编码。
- `PYTHON_EXE` 可以指定已有 Python 3.12 环境；不填写时启动器优先使用根目录 `.venv/Scripts/python.exe`。
- Go 不在 PATH 时配置 `GO_EXE`；PostgreSQL 命令不在 PATH 时配置 `PG_BIN`。
- 安装脚本为空的 JWT 配置生成随机值；已有值保持不变。
- 环境变量优先于 `.env.local`。修改配置后停止并重启服务。

将实际凭据放在 .env.local，把 TLS 私钥、数据库快照和 FAISS 索引放在本地。

## 3. 数据依赖与恢复

运行依赖已有电影元数据、预计算推荐表和 FAISS 索引。迁移目录只提供针对既有数据库的修补，不能从零生成完整电影数据。不要调用历史 `InitData()` 代替恢复；其中包含删除表的逻辑。

恢复工具读取由备份脚本生成的数据包，包内包含：

- `databases/movies.dump`：电影、用户、评分、预计算推荐与画像等电影库数据。
- `databases/agent.dump`：会话和消息数据。
- `localData/FAISS/vectors/`：电影向量索引与文档元数据。
- `localData/FAISS/GTag/`：本地已有的标签索引。
- `manifest.json`：文件大小和 SHA-256。

**数据包包含用户记录和会话历史，应当作为私有备份保存。** 请使用自己的数据备份和可信索引。公开仓库没有提供演示数据包。

先准备 PostgreSQL / Redis。已有本地服务时直接复用；没有时可以选用：

```powershell
docker compose --env-file .env.local up -d
```

Compose 读取 .env.local 中的 MOVIES_DB_PASSWORD 和 REDIS_PASSWORD，只绑定本机端口。初始化会为 PostgreSQL 的同一角色创建 movies 和 agent 两个空库，请在本地配置中为这两个库使用相同的角色和密码。Docker volumes 已存在时，初始化 SQL 不会重复执行。

恢复到配置中的**空数据库**：

```powershell
.\.venv\Scripts\python.exe -B tools/restore_local.py artifacts/CineWhisper-data.zip
```

恢复工具验证 SHA-256，拒绝覆盖已有业务表，拒绝替换内容不同的索引；它会创建不存在的目标库，不执行 DROP 或 TRUNCATE。导入失败可能留下部分表，重新恢复应选择另一个空库，不能反复覆盖失败的目标。

在同一台机器上验证恢复、保留原数据库时，显式指定新库：

```powershell
.\.venv\Scripts\python.exe -B tools/restore_local.py artifacts/CineWhisper-data.zip `
  --movies-db movieagi_check_movies --agent-db movieagi_check_agent `
  --index-dir .runtime/check/FAISS
```

要实际运行这些新库，随后同时调整 Python URL、Go 数据库名和 `FAISS_INDEX_PATH`。FAISS 的 `index.pkl` 使用 pickle，必须来自自己生成或已确认可信的数据包。

## 4. 启动检查与打包

```powershell
.\.venv\Scripts\python.exe -B tools/check_local.py
.\start-local.cmd
```

预检验证 Python 版本、必需的 API 密钥是否存在、两个数据库所需表、Redis 连接和电影 FAISS 文件。它不调用模型、不自动重建向量、不自动修改数据库结构。画像表 `userprofile` 和 `session_profile` 都在电影库；会话与消息在 agent 库。

生成新的私有数据备份：

```powershell
.\.venv\Scripts\python.exe -B tools/backup_local.py --output artifacts/CineWhisper-data-new.zip
```

备份使用 `pg_dump -Fc`，分别取得两个库的快照；两库快照之间不是跨库原子事务。需要严格一致的归档时先停止四个应用服务，再备份。Redis 不包含在包中，详情、榜单、消息、画像的读取缓存可以按需恢复；运行中的待聚合评分增量不会被该备份捕获。

生成对应 Git 提交的源码归档：

```powershell
git archive --format=zip --output=artifacts/CineWhisper-source.zip HEAD
```

源码包不包含 `.git`、真实配置、数据包、已安装依赖或 Go 可执行文件。迁移时携带源码包、私有数据包，另外安全保存自己的 API 密钥，再按首次配置步骤安装。

## 5. 本次验证记录

2026-12-07 已完成：

- Go 全包 `go test ./...` 与构建通过；该轮海报接入前的检查尚无 Go 单元测试，因此当时主要证明编译和包加载正常。后续海报功能已补充定向测试，见[本地电影海报](movie-posters.md)。
- Next.js 正式构建通过，恢复 TypeScript 检查，修正消息角色类型与实际 API 值不一致的问题。
- 新建 Python 3.12 虚拟环境并从运行依赖安装；推荐过滤、元数据与 HTTP embedding 适配器共 11 项回归测试通过，`pip check` 通过。
- 登录、网页入口、榜单、搜索、电影详情、会话列表实际返回成功。
- 实际普通聊天返回文本，实际推荐返回 5 部电影。
- 私有数据包完整恢复到独立验证库，电影 27,268 条、评分 20,000,263 条、预计算推荐 27,698,600 条与原快照一致；FAISS 文件哈希验证通过。
- 新虚拟环境配合恢复出来的数据库、FAISS 索引实际启动四个服务，登录和推荐成功，返回 5 部电影。验证库随后清理，日常启动指向原本的两套数据库。

旧智谱 SDK 与 MCP 对 PyJWT 的要求冲突，打包运行环境改用小型 HTTP embedding 适配器，保持 `embedding-3` 和已有 FAISS 索引。在线 MCP 查表逻辑来自原 recommendMCP 服务，ALS 离线训练代码仍在原项目。其余已知推荐、画像与缓存一致性边界见各篇阅读指南；本次整理没有将它们全部修复。

## 6. GitHub 首页与依赖整理

首页增加原创 SVG 品牌图、技术栈徽章、真实运行截图、架构图、功能与文档导航。2026-12-07 的截图通过本地 Chrome 实际加载网页、发送推荐消息获取，当时电影海报仍为占位图；2026-12-08 已重新截图，展示慕语品牌与本地真实海报。排版参考 [cute-agent](https://github.com/OWWZO/cute-agent) 的居中标题、预览与分层介绍方式，没有复用其图片或项目能力描述。

前端此前统一为 MovieAGI，2026-12-08 更名为慕语（CineWhisper）；API 与刷新令牌请求默认同源，避免固定回落到 8080。修复新会话获得真实 theme ID 后自动重载历史、覆盖刚返回电影卡片的问题，并避免已经切走的会话历史请求更新当前消息。重新打开历史会话时，旧的持久化数据仍只有文本，不恢复电影卡片。

Next.js 更新到 16.5.0，并更新兼容范围内的依赖；删除源码没有使用的 zod 与 @hookform/resolvers。当前安装输出为 `npm audit` 0 项漏洞；这仅表示当时依赖审计结果，不代表完整安全验收。早期 Next.js 更新依据见 [官方安全公告](https://nextjs.org/blog/security-update-2025-12-11)，最终版本与传递依赖由本次 npm registry / audit 检查确定。

## 7. 慕语品牌与本地海报（2026-12-08）

项目中文名统一为“慕语”，英文标识为 CineWhisper。网页导航、登录注册、聊天欢迎语、页脚、浏览器标题与图标、README 横幅、图标与三张真实页面截图均已更新。源码导读使用当前品牌名，涉及实际模块、目录、历史数据包的兼容标识继续保留。

GitHub 仓库同步使用 `fengcunsx/CineWhisper`，新机器按本页的新地址克隆；本机原目录可直接继续使用。上一轮本地海报下载工具、图片服务、默认图回退和来源说明一并纳入源码；海报文件、元数据、配置和数据库继续保存在本地，不纳入 Git。图片迁移与续传见[本地电影海报](movie-posters.md)。

本轮验证：Python 16 项定向回归与依赖一致性检查通过，Go 全包测试通过，Next.js 正式构建和 TypeScript 检查通过；浏览器验证登录、注册、关于页、图标和移动宽度布局。实际推荐返回 5 部电影并显示本地海报，首页、聊天和详情截图来自当前实际运行。更名与海报展示验证没有扩大为推荐质量或性能评测。
