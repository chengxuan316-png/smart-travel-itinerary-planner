# Third-party materials and release boundaries

This source snapshot is intended for local evaluation. The [dependency inventory](DEPENDENCIES.md) records the installed Python packages and npm lockfile metadata. The [knowledge service](knowledge/Dockerfile) installs its own dependencies. Keep all required notices when distributing software. No blanket license for third-party materials or the project's own code is granted here.

## Data and media

- The [Tokyo catalog](backend/app/tokyo.json) and [day routes](data/curated_routes.json) identify reference sites. Review dates and links support verification. They do not establish redistribution rights. The [local place list](data/tokyo_pois.json) lacks a complete per-field source history. Review provenance and permissions before public distribution or replace uncertain records. No Google photos, map tiles, personal trips or downloaded guide pages are shipped.
- Leave `GOOGLE_PLACES_API_KEY` empty for the local demo. Under the [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies) and [Routes policies](https://developers.google.com/maps/documentation/routes/policies), displaying these results on a map generally requires a Google map. The optional integration can put Google-derived locations on Mapbox. Keep it disabled pending a compliant display and storage design or an applicable agreement. Preserve required credits and check [photo attribution rules](https://developers.google.com/maps/documentation/places/web-service/place-photos) before enabling it. Place IDs have a storage exception that does not extend to photos or other content.
- Mapbox GL JS is subject to the [Mapbox terms](https://www.mapbox.com/legal/tos/) and the package's `LICENSE.txt`. Use your own account, a restricted [public browser token](https://docs.mapbox.com/help/dive-deeper/access-tokens/) and visible [attribution](https://docs.mapbox.com/help/dive-deeper/attribution/). Keep secret tokens out of browser builds.
- [Open-Meteo](https://open-meteo.com/en/terms) supplies forecasts. Keep attribution and review the access plan before commercial use. The free endpoint is for noncommercial use. Figtree and Overpass load from [Google Fonts](https://developers.google.com/fonts/faq). These requests contact third parties. The favicon is an original SVG.
- Only import guides that you have permission to process. Model-assisted guide extraction can send content to a provider.

## Retrieval models

[Model setup](deploy/models.sh) downloads pinned, checksum-verified files separately. [BGE-M3](https://huggingface.co/BAAI/bge-m3) and its [Xenova conversion](https://huggingface.co/Xenova/bge-m3) declare MIT. [BGE-Reranker v2 M3](https://huggingface.co/BAAI/bge-reranker-v2-m3) declares Apache-2.0. The [specific quantized conversion](https://huggingface.co/arnauld-a/bge-reranker-v2-m3-onnx-quant-v2) lacks a model card. Obtain confirmation or use a verified conversion before redistributing that artifact. No model weights, container images, dependency caches or compiled assets are included.

The source archive omits private run outputs. Historical digests refer to the original runs, including files that remain private. They cannot be verified against the edited summaries.
