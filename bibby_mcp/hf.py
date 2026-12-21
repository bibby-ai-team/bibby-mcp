"""Hugging Face datasets-server client for the BibbyResearch corpus.

The public datasets-server API serves rows and full-text search for datasets the
calling token can read. BibbyResearch publishes its research-writing corpus as
gated datasets, so a token is needed for all but the public ones. No token is
ever bundled or logged.
"""

from __future__ import annotations

from .core import HttpError, ToolError, cache_get, cache_put, env, get_json, q

BASE = "https://datasets-server.huggingface.co"
PUBLIC_DATASETS = {"BibbyResearch/arxiv-latex-anatomy", "BibbyResearch/jainism-corpus"}

# Which config to read when a dataset exposes several.
CONFIG_PREFERENCE = {
    "BibbyResearch/arxiv-latex-anatomy": ["papers", "attempts"],
    "BibbyResearch/crossref-citation-formatting": ["references", "field_deltas", "citing_works"],
    "BibbyResearch/plos-peer-review": ["documents", "articles"],
    "BibbyResearch/refpairs-1m": ["pairs"],
    "BibbyResearch/venue-figure-specs": ["venues"],
    "BibbyResearch/arxiv-metadata-100k": ["papers"],
    "BibbyResearch/arxiv-latex-compile": ["results"],
}


def token() -> str | None:
    return env("HF_TOKEN") or env("HUGGING_FACE_HUB_TOKEN") or env("HF_HUB_TOKEN")


def _headers() -> dict:
    h = {}
    tok = token()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def _gated_message(dataset: str) -> str:
    return (
        f"{dataset} is gated on Hugging Face. Set HF_TOKEN to a read token whose account has "
        f"accepted the dataset terms at https://huggingface.co/datasets/{dataset} and this tool "
        "works. Nothing is downloaded to disk; the tool reads through the datasets-server API."
    )


def _call(path: str, params: dict, dataset: str, ttl: float = 300.0):
    url = f"{BASE}{path}?" + "&".join(f"{k}={v}" for k, v in params.items())
    cached = cache_get(url)
    if cached is not None:
        return cached
    try:
        data = get_json(url, headers=_headers())
    except HttpError as exc:
        if exc.status in (401, 403):
            if token():
                raise ToolError(
                    f"Hugging Face refused {dataset} with the configured HF_TOKEN. The token's "
                    f"account probably has not accepted this dataset's terms yet: "
                    f"https://huggingface.co/datasets/{dataset}"
                ) from None
            raise ToolError(_gated_message(dataset)) from None
        if exc.status == 404:
            raise ToolError(f"datasets-server has no rows for {dataset} ({path}).") from None
        raise
    cache_put(url, data, ttl)
    return data


def splits(dataset: str) -> list[dict]:
    data = _call("/splits", {"dataset": q(dataset)}, dataset, ttl=3600)
    return data.get("splits", [])


def choose_config_split(dataset: str) -> tuple[str, str]:
    available = splits(dataset)
    if not available:
        raise ToolError(f"{dataset} exposes no configs or splits through datasets-server.")
    configs = []
    for item in available:
        pair = (item.get("config"), item.get("split"))
        if pair not in configs:
            configs.append(pair)
    preferred = CONFIG_PREFERENCE.get(dataset, [])
    for want in preferred:
        for config, split in configs:
            if config == want:
                return config, split
    return configs[0]


def search(dataset: str, query: str, limit: int = 8) -> dict:
    config, split = choose_config_split(dataset)
    length = max(1, min(int(limit), 50))
    data = _call(
        "/search",
        {
            "dataset": q(dataset),
            "config": q(config),
            "split": q(split),
            "query": q(query),
            "offset": 0,
            "length": length,
        },
        dataset,
        ttl=120,
    )
    rows = [r.get("row", {}) for r in data.get("rows", [])]
    return {
        "dataset": dataset,
        "config": config,
        "split": split,
        "num_rows_total": data.get("num_rows_total"),
        "rows": rows,
        "features": [f.get("name") for f in data.get("features", [])],
    }


def rows(dataset: str, offset: int = 0, length: int = 100, config: str | None = None, split: str | None = None) -> dict:
    if config is None or split is None:
        config, split = choose_config_split(dataset)
    data = _call(
        "/rows",
        {
            "dataset": q(dataset),
            "config": q(config),
            "split": q(split),
            "offset": int(offset),
            "length": max(1, min(int(length), 100)),
        },
        dataset,
        ttl=600,
    )
    return data


def sample(dataset: str, n: int = 300, config: str | None = None, split: str | None = None) -> list[dict]:
    """Read up to n rows from the start of the split. Labelled as a sample, not the whole set."""
    out: list[dict] = []
    offset = 0
    while len(out) < n:
        want = min(100, n - len(out))
        data = rows(dataset, offset=offset, length=want, config=config, split=split)
        got = [r.get("row", {}) for r in data.get("rows", [])]
        if not got:
            break
        out.extend(got)
        offset += len(got)
        if len(got) < want:
            break
    return out
