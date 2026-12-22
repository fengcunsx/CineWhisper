<p align="center">
  <img src="doc/assets/banner.svg" alt="慕语（CineWhisper） — 把想看的电影，聊出来" width="100%">
</p>

<h1 align="center">慕语 · CineWhisper</h1>

<p align="center">
  <strong>基于多 Agent 协作与用户记忆的对话式电影推荐系统</strong><br>
  用自然语言表达观影偏好，连接电影检索、个性化候选与推荐解释。
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Go-1.25%2B-00ADD8?style=flat-square&amp;logo=go&amp;logoColor=white" alt="Go 1.25+">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/LangGraph-1.0-1C3C3C?style=flat-square" alt="LangGraph">
  <img src="https://img.shields.io/badge/Next.js-16-111827?style=flat-square&amp;logo=nextdotjs&amp;logoColor=white" alt="Next.js 16">
  <img src="https://img.shields.io/badge/PostgreSQL-17-4169E1?style=flat-square&amp;logo=postgresql&amp;logoColor=white" alt="PostgreSQL 17">
  <img src="https://img.shields.io/badge/Redis-cache-DC382D?style=flat-square&amp;logo=redis&amp;logoColor=white" alt="Redis">
  <img src="https://img.shields.io/badge/status-learning%20prototype-E9A54E?style=flat-square" alt="Learning prototype">
</p>

<p align="center">
  <a href="#preview">界面预览</a> · <a href="#features">功能与实现</a> ·
  <a href="#architecture">系统架构</a> · <a href="#quick-start">快速开始</a> ·
  <a href="#reading">源码导读</a>
</p>

> 项目原名 **MovieAGI**，现更名为 **慕语 · CineWhisper**。

> **项目定位**：早期个人学习与实践项目，覆盖网页、业务后端和 AI 推荐的主要流程，适合本地演示与源码复盘。推荐效果、并发一致性和长期运行可靠性尚未完成系统验证。

<a id="preview"></a>
## 界面预览

<p align="center"><strong>在对话里表达偏好，获得电影推荐与理由</strong></p>
<p align="center">
  <img src="doc/assets/chat.png" alt="实际运行截图：科幻电影推荐、回答与电影卡片" width="100%">
</p>

<table>
  <tr><td width="50%" align="center"><strong>电影浏览与推荐首页</strong></td><td width="50%" align="center"><strong>电影详情与用户反馈</strong></td></tr>
  <tr><td><img src="doc/assets/home.png" alt="慕语（CineWhisper） 电影首页"></td><td><img src="doc/assets/movie.png" alt="慕语（CineWhisper） 电影详情"></td></tr>
</table>

截图来自本地真实运行，推荐内容由模型生成。项目现已支持本地电影海报，缺失或加载失败时显示默认图片；海报获取与续传见[本地电影海报](doc/movie-posters.md)。本页截图已更新为新品牌与本地海报的实际运行效果。

<a id="features"></a>
## 功能与实现

| 能力 | 用户能做什么 | 当前实现 |
| --- | --- | --- |
| **对话选片** | 描述类型、年份、演员或当前心情 | LangGraph 固定状态图，LLM 解析条件与生成回答 |
| **多路推荐** | 获取不同来源的电影候选 | FAISS 语义召回 + MCP 预计算 ALS 结果 + 条件查询补召回 |
| **过滤与排序** | 组合类型、时间、演员、导演、评分条件 | AND 组内累计取交集，OR 组间合并，再规则打分与补召回 |
| **连续对话** | 继续话题、回看历史会话 | PG 持久化、Redis 缓存、主上下文与轻量上下文 |
| **偏好与情绪** | 表达观影喜好、按当前情绪辅助推荐 | 会话偏好提取、会话/长期画像读取、情绪识别 |
| **电影业务** | 浏览榜单、搜索、评分、评论与打标签 | Next.js + Go / Gin REST API + JWT |
| **缓存与聚合** | 复用详情与榜单结果 | Redis Hash / ZSet / Bitmap，评分变化延迟聚合 |
| **电影海报** | 查看电影卡片与详情海报 | 本地图片服务、免费来源批量获取、默认图回退 |
| **本地恢复** | 启停服务、备份和恢复演示数据 | Windows 脚本、依赖锁定、预检、PG 快照与 FAISS 数据包 |

<details>
<summary><strong>看一次实际请求经过哪些步骤</strong></summary>

用户输入：**“想看轻松一点的科幻电影，推荐五部，每部简单说明理由。”**

1. Go 验证身份，确定用户与会话，通过一元 gRPC 发送当前消息。
2. Python 加载历史对话与摘要，识别意图，按需提取偏好。
3. 推荐节点加载两层画像并识别情绪，组织推荐上下文。
4. RAG 召回电影；MCP 读取预计算候选；LLM 生成结构化过滤条件。
5. 合并候选、补齐详情、过滤与排序，数量不足时补召回。
6. 生成推荐介绍，保存对话，返回文本、电影 ID 和会话标识。
7. Go 查询电影卡片信息，返回网页。

当前聊天使用完整结果响应，没有逐 token 流式输出。首页“为你推荐”直接读取推荐表，不执行整套对话流程。

</details>

<a id="architecture"></a>
## 系统架构

```mermaid
flowchart TB
    Browser["浏览器 · 电影网站与聊天页"] --> Go["Go / Gin · :9090<br/>鉴权、业务 API、页面代理"]
    Go -->|页面与资源| Next["Next.js · :3000"]
    Go -->|一元 gRPC Chat| Python["Python / LangGraph · :50051"]
    Go --> DB[("PostgreSQL<br/>电影库 + 会话库")]
    Go --> Redis[("Redis<br/>电影、消息、画像与计数")]
    Python --> DB
    Python --> Redis
    Python --> FAISS["FAISS · 电影文本向量"]
    Python --> MCP["MCP · :8000<br/>预计算推荐查表"]
    MCP --> DB
    Python --> LLM["模型 API · DeepSeek + 智谱"]
```

| 部分 | 负责什么 | 代码 |
| --- | --- | --- |
| **Go 后端** | 路由、JWT、电影与会话 API、缓存、评分聚合、gRPC 客户端 | [`go_backend/`](go_backend/) |
| **Python Agent** | 上下文、摘要、意图、偏好提取、推荐与回答 | [`agent/`](agent/) |
| **Next.js 网页** | 电影卡片、详情、搜索、登录与聊天交互 | [`frontend/`](frontend/) |
| **在线 MCP** | 读取 ALS 结果，新用户读取冷启动榜单 | [`recommendServer.py`](agent/mcpTool/recommendServer.py) |
| **运行工具** | 预检、安装、启停、备份与空库恢复 | [`tools/`](tools/) |

### 推荐子流程

```mermaid
flowchart LR
    Start["对话与画像上下文"] --> RAG["RAG · FAISS 召回"]
    Start --> ALS["MCP · ALS 候选"]
    Start --> Intent["Intent · 结构化条件"]
    RAG --> Merge["合并与补齐详情"]
    ALS --> Merge
    Intent --> Merge
    Merge --> Filter["AND / OR 过滤"]
    Filter --> Rank["规则打分"]
    Rank --> Check{"数量足够？"}
    Check -->|是| Out["输出电影列表"]
    Check -->|否| Recall["补召回<br/>条件查询 / 全文检索 / RAG"]
    Recall --> Out
```

电影描述较短，采用**一部电影一份文档**，向量存储于本地 FAISS；PG 保存原始字段和 JSONB 数据。ALS 在线服务查询既有结果，训练属于离线流程。

<a id="quick-start"></a>
## 快速开始

### 已配置好的本机

```powershell
.\start-local.cmd
# 首页检查通过后自动打开 http://localhost:9090
.\stop-local.cmd
# 停止四个应用服务，保留 PostgreSQL / Redis
```

也可以双击仓库根目录的这两个文件。启停有进程归属检查，日志保存在 `.runtime/`。如需仅启动服务，可直接运行 `.\start-local.ps1`。

### 新机器

准备 **Python 3.12、Go 1.25+、Node.js 22+、PostgreSQL 17、Redis**，以及 DeepSeek / 智谱密钥。

```powershell
git clone https://github.com/fengcunsx/CineWhisper.git
cd CineWhisper
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup-local.ps1 -PythonExe C:\path\to\python.exe
# 编辑 .env.local，填写自己的密钥与数据库配置。
# 准备电影数据库、推荐结果和可信 FAISS 索引后：
.\start-local.cmd
```

**公开仓库提供源码与运行脚本。** 完整演示需要电影数据、预计算推荐结果和可信 FAISS 索引。配置说明和恢复步骤见 **[本地运行与打包指南](doc/local-run.md)**。

<a id="reading"></a>
## 源码导读

文档沿“输入 → 调用 → 状态变化 → 返回结果”解释代码，使用流程图和例子区分当前行为、历史验证与已知边界。

| 想了解什么 | 从这里开始 |
| --- | --- |
| 整个系统怎样接起来 | [后端与推荐系统总览](doc/movieagi-overview.md) |
| 一轮 Python 对话的完整过程 | [Python 后端复盘：缓存、状态图与推荐](doc/python-backend-walkthrough.md) |
| 网页请求如何进入 Go | [Go 业务端阅读指南](doc/go-backend-reading-guide.md) |
| LangGraph 节点和上下文怎样流转 | [Python Agent 阅读指南](doc/python-agent-reading-guide.md) |
| 候选、条件、打分和补召回 | [推荐流程阅读指南](doc/recommendation-reading-guide.md) |
| 消息、摘要、画像在哪里保存 | [画像与记忆阅读指南](doc/profile-and-memory-reading-guide.md) |
| Redis 与 PG 如何读写 | [数据与缓存阅读指南](doc/data-and-cache-reading-guide.md) |
| 安装、启停和恢复环境 | [本地运行与打包指南](doc/local-run.md) |

## 许可证

项目源码采用 [MIT 许可证](LICENSE)。截图中的电影海报和第三方标识归各权利人所有。

---

<p align="center"><sub>慕语（CineWhisper） · A personal learning project, from the first request to the final recommendation.</sub></p>
