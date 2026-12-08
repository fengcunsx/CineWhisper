# 本地电影海报

慕语（CineWhisper） 优先显示保存在 E 盘项目目录中的电影海报。图片缺失时，API 返回 `/placeholder.svg`；图片请求失败或文件无法解码时，前端也会回退到同一张默认图。

## 数据来源与匹配

- 本地映射：`go_backend/data/link.csv`，含 MovieLens movieId、TMDB ID 和 IMDb ID。
- 首选元数据：[Full TMDB Movies Dataset](https://www.kaggle.com/datasets/asaniczka/tmdb-movies-dataset-2023-930k-movies)。
- 旧路径补充：[The Movies Dataset](https://www.kaggle.com/datasets/rounakbanik/the-movies-dataset)。若已下载到 `localData/posters/movies_metadata.csv`，工具自动作为第二候选来源。
- 图片来源：TMDB 官方图片服务 `image.tmdb.org`，默认宽度 500 像素。
- 缺失图片可选补漏：读取 TMDB 当前公开电影页面，只接受页面 IMDb ID 与本地 IMDb ID 一致的电影海报。页面不可访问、无海报或身份无法确认时保留默认图片。

优先按 TMDB ID 匹配，并以 IMDb ID 补充查找；如果双方已知 IMDb ID 不一致，拒绝采用该条海报。不按相似片名直接选取图片。

公开元数据无需 API Key。TMDB 的非商业使用免费，但需要按官方要求注明来源；图片版权仍属于相应权利人，数据集许可不等于海报本身属于公共领域。项目的“关于”页面展示官方标志与指定声明，见 [TMDB FAQ](https://developer.themoviedb.org/docs/faq)。

## 下载与续传

在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r tools/requirements-posters.txt
.\.venv\Scripts\python.exe -u tools/download_posters.py --workers 12
```

工具自动下载元数据 CSV；Kaggle 返回 ZIP 或 CSV 均可处理。再次执行会跳过已下载文件和之前记录的缺失项。对缺失项再尝试当前公开页面：

```powershell
.\.venv\Scripts\python.exe -u tools/download_posters.py --workers 4 --refresh-missing-pages
```

其他参数：`--limit 20` 只跑前 20 部；`--retry-unavailable` 重试此前失败项；`--metadata <path>` 使用指定 CSV。下载器使用有限并发、网络超时、服务端错误重试与 429 退避。页面补漏遇到非 200 响应直接保留缺失状态，不绕过访问限制。

每张图片先写入 `.jpg.part`，验证图片后再原子改名为 `.jpg`，防止网页读取未完成的文件。PNG 转成 JPEG 保存。目录与记录：

| 路径 | 内容 |
|---|---|
| `frontend/public/posters/<movieId>.jpg` | 已完成并验证的本地海报 |
| `localData/posters/TMDB_movie_dataset_v11.csv` | 下载的元数据 |
| `localData/posters/downloads.jsonl` | 每次处理结果、来源 URL、校验值及失败原因 |
| `localData/posters/summary.json` | 最近一次完成的下载统计 |
| `localData/posters/missing.csv` | 仍缺少海报的电影 ID 与失败原因 |

这些大文件均由 `.gitignore` 排除。迁移项目时应单独复制海报目录，或重新运行下载器；现有数据库备份工具不自动打包海报。后续需要刷新海报时，可先备份旧图片，再更新元数据并重新获取；本工具不会自动定期更新。

## 展示链路

1. 后端查询电影，或从 Redis 详情缓存转换响应时，按电影 ID 检查本地海报文件。
2. 存在已完成的文件则返回 `/posters/<movieId>.jpg`，否则返回 `/placeholder.svg`。缺失状态不缓存在 Redis 中，因此下载完成后下一次查询即可获得海报。
3. 浏览器向同源 Go 服务请求海报。`/posters/:filename` 只接受正整数电影 ID 对应的 JPEG 文件名，无需登录；不接受任意磁盘路径，也不开放目录列表。
4. 前端统一的 `MoviePoster` 组件处理文件丢失、网络失败和解码失败的回退，覆盖榜单卡片、搜索结果、聊天推荐卡片和电影详情。

默认海报目录为 Go 服务工作目录下的 `../frontend/public/posters`。`start-local.ps1` 会设置绝对路径 `MOVIE_POSTER_DIR`。自定义该变量时，Go 可以直接从指定目录提供图片；完整应用入口是 `http://localhost:9090`。Go 图片路由支持运行中新增的海报，不依赖 Next.js 启动时的静态文件清单。

## 验证

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_posters -v
Push-Location go_backend
& 'D:/GoLand 2025.3.3/go1.26.1/bin/go.exe' test ./...
Pop-Location
```

Python 定向测试验证 ID 冲突、IMDb 补充匹配、失效候选切换、PNG 转换及损坏图片不会发布；Go 测试验证缺失、未完成、空文件、新增和移除文件的海报选择。浏览器检查覆盖本地海报真实加载与图片失败回退，最终数量与本次验证结果见交付记录。

## 2026-12-07 下载与验证结果

- 完整处理本地映射的 27,278 条记录，两份公开元数据取图后，补查 620 个缺失项的当前 TMDB 页面；另对新解析出的 20 个 TMDB ID 补查，最终下载 26,880 张图片。
- 数据库实际有 27,268 部电影，其中 26,876 部有本地海报，392 部使用默认图片，覆盖率 98.56%。映射文件比数据库多 10 条，其中 4 条下载到图片；下载文件数与实际电影覆盖数因此不同。
- 图片共 2,312,537,700 字节，约 2.31 GB（2.15 GiB）。逐张实际解码全部通过，没有损坏图片和残留 `.part` 文件。
- 映射文件剩余 398 条缺失原因：当前页面无海报 135 条、无法取得 TMDB ID 85 条、无法确认 IMDb 身份 36 条、电影页面返回 404 共 142 条。其中 6 条不在当前电影数据库中。
- 真实 HTTP 验证：已有海报返回本地 JPEG；缺失海报的电影详情返回默认图，默认图请求成功。缓存详情路径与批量查询均已接入本地海报选择。
- 浏览器验证：首页、搜索页、详情页真实图片加载成功；模拟海报请求失败后默认图成功显示；聊天推荐卡片使用测试消息及真实本地电影图片验证成功，没有调用模型生成新推荐；关于页官方标志和来源说明正常，无页面脚本错误。
- Python 5 项定向测试、Go 全包测试、前端 TypeScript 检查及正式构建、Python 依赖一致性检查均通过。
- 本轮无付费 API 调用、无数据购买；网页与后端已重建并重启。

完整统计保存在本地 `localData/posters/summary.json`，逐张解码及数据库覆盖验证保存在 `localData/posters/verification.json`。本轮结果为当前来源与当前访问条件下的获取结果，不保证互联网上其他来源也没有相应海报。
