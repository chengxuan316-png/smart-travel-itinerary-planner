# 第三方材料与许可说明

本源码包用于本地评估。[依赖清单](DEPENDENCIES.md)记录了本地安装的 Python 软件包和 npm 锁文件中的许可信息。[知识检索服务](knowledge/Dockerfile)会单独安装自己的依赖。分发软件时请保留所需的许可声明。本说明不授予项目代码或第三方材料的统一再分发许可。

## 数据、图片与外部服务

- **东京资料与路线**。[东京知识库](backend/app/tokyo.json)和[一日路线](data/curated_routes.json)列出了参考网站。审核日期和链接可用于核实事实，不能据此认定已获得再分发授权。[本地地点数据](data/tokyo_pois.json)尚未逐字段记录完整来源。公开分发前，请核查来源和权限，或替换权属不明确的记录。源码包不包含 Google 照片、地图瓦片、个人行程或下载的攻略页面。
- **Google 地点与路线数据**。本地演示请将 `GOOGLE_PLACES_API_KEY` 留空。根据 [Places 使用政策](https://developers.google.com/maps/documentation/places/web-service/policies)和 [Routes 使用政策](https://developers.google.com/maps/documentation/routes/policies)，将相关结果显示在地图上通常需要使用 Google 地图。当前可选集成可能在 Mapbox 上显示来自 Google 的地点。在完成符合要求的展示和存储方案，或确认有适用协议前，请保持关闭。启用前还需保留必要的署名，并核对[照片署名规则](https://developers.google.com/maps/documentation/places/web-service/place-photos)。地点 ID 的存储例外不适用于照片或其他内容。
- **Mapbox**。Mapbox GL JS 受 [Mapbox 服务条款](https://www.mapbox.com/legal/tos/)和软件包内 `LICENSE.txt` 约束。请使用自己的账号，为[浏览器公开令牌](https://docs.mapbox.com/help/dive-deeper/access-tokens/)设置来源限制，并保留可见的[地图署名](https://docs.mapbox.com/help/dive-deeper/attribution/)。前端构建不得包含私密令牌。
- **天气与字体**。天气预报由 [Open-Meteo](https://open-meteo.com/en/terms) 提供。请保留署名，免费接口仅供非商业用途，商业使用前需核对服务方案。Figtree 和 Overpass 字体从 [Google Fonts](https://developers.google.com/fonts/faq) 加载，这些请求会访问第三方服务。网站图标为原创 SVG。
- **攻略导入**。请只导入有权处理的攻略。使用模型提取地点时，攻略内容可能发送给模型服务商。

## 检索模型

[模型下载脚本](deploy/models.sh)单独下载指定版本的文件，并校验摘要。[BGE-M3](https://huggingface.co/BAAI/bge-m3) 及其 [Xenova 转换版](https://huggingface.co/Xenova/bge-m3)声明采用 MIT 许可。[BGE-Reranker v2 M3](https://huggingface.co/BAAI/bge-reranker-v2-m3) 声明采用 Apache-2.0 许可。项目所用的[量化转换版](https://huggingface.co/arnauld-a/bge-reranker-v2-m3-onnx-quant-v2)缺少模型说明卡，再分发前应确认授权或换用许可明确的转换版。

源码包不包含模型权重、容器镜像、依赖缓存或编译产物。

## 历史评测资料

源码包省略了私有运行输出。历史摘要对应原始评测文件，其中部分文件仅在本地保留。经过清理的汇总报告不能用于复核原始文件摘要。
