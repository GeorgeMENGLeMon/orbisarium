"""Pinned Chinese originals for the isolated Reader; offline serving only."""
from collections import defaultdict
from hashlib import sha256
import json
from markdown_it import MarkdownIt

from .focused_media import standalone_images
from .focused_png_cache import read_bounded
from .reading_public_sources import CHINESE_URLS

SOURCES = {
    "deepseek-v32-zh": dict(
        title="DeepSeek V3.2 正式版：强化 Agent 能力，融入思考推理", publisher="DeepSeek",
        date="2025-12-01", selector=".theme-doc-markdown",
        raw_hash="fc6a8e7b99d363b0505a23a6e46b18d36eaf141dee7cde923ccf75ef796215f3",
        body_hash="6e94106e4a81285beddbb23a26e50b8a0b7dd195969edddd71f43192c11ca205",
        images=(
            ("https://api-docs.deepseek.com/zh-cn/img/v3.2_251201_benchmark.webp", "image/webp", "8ed4c04255cbd56ac06257411ec0e500341eff3ae3ed621d58aa9f65004f8c12"),
            ("https://api-docs.deepseek.com/zh-cn/img/v3.2_251201_benchmark_table_cn.webp", "image/webp", "62f13a6e05fac86c08cf703ab34eefe9d8135c4fcfa4359a50d3f6ffb68cbd11"),
            ("https://api-docs.deepseek.com/zh-cn/img/v3.2_251201_agent_benchmark.webp", "image/webp", "b271db8ec88f1910b620786b8559dbd4f271a840580177178b89229ef0283723"),
            ("https://api-docs.deepseek.com/zh-cn/img/v3.2_251201_thinking_with_tools_demo.gif", "image/gif", "3e1b9279c5194afbaa8c7416c4c07bfda0ba1da1a407f740a43ae4484571bdaf"),
            ("https://api-docs.deepseek.com/zh-cn/img/v3.2_thinking_with_tools.jpeg", "image/jpeg", "7fd7d50b8a2935ca62e3bc39edf1919542c18b076c7ef4feb2d6b6efc0d41961"),
        )),
    "shlab-intern-s1-mini-zh": dict(
        title="轻量级易开发，8B参数释放大实力！科学多模态模型Intern-S1-mini开源", publisher="上海人工智能实验室",
        date="2025-08-21", selector=".m-detail .m-txt",
        raw_hash="7164e5a47023845b02a55d8e6c41c0c83345e955f93f53c38f93c60e43b618b6",
        body_hash="443f10ae46a2e907ca0d68115dd3f483e702fbcf2eab1d7207e35bab97dc2465",
        images=(("https://img.shlab.org.cn/pjlab/images/2025/08/638917185138410000.png", "image/png", "40db8f77afdd9ba61c2146fb4810921923f69cba8b51eab6f6879cafedcf6bb1"),)),
}
BUNDLE_DIR = "chinese-source-captures-v1"

# Identity is bound to the reviewed publisher original, never a display-name match.
ORGANIZATIONS = {
    "deepseek-v32-zh": dict(id="publisher-deepseek", url="https://api-docs.deepseek.com/",
        logoUrl="https://api-docs.deepseek.com/zh-cn/img/favicon.svg", mime="image/svg+xml",
        sha256="0bf5e13ce954f13423a692f083f5cb0f4bcfde35c8b812f64efe89dabfdaed20"),
    "shlab-intern-s1-mini-zh": dict(id="publisher-shanghai-ai-laboratory", url="https://www.shlab.org.cn/",
        logoUrl="https://www.shlab.org.cn/static/asset/img/favicon.ico", mime="image/x-icon",
        sha256="409c95cc5f4bf46ca7dd44ee3c792565e0e22e4e7c65da16fa1feaaf86c0ac83"),
}


def logo_receipt(key):
    org = ORGANIZATIONS[key]
    return dict(schema=1, organizationId=org["id"], sourceUrl=org["logoUrl"], mime=org["mime"],
                sha256=org["sha256"], evidenceUrl=CHINESE_URLS[key],
                evidenceSha256=SOURCES[key]["raw_hash"], declaration="link[rel~=icon]")


def organization_logo(bundle, key):
    org = ORGANIZATIONS[key]
    slot = bundle / "organization-logos" / org["id"]
    if not slot.exists() and not slot.is_symlink():
        return None
    meta = json.loads(read_bounded(slot / "receipt.json", 4096))
    if meta != logo_receipt(key):
        raise ValueError("Organization logo provenance changed")
    return org["mime"], checked_bytes(slot / "image", org["sha256"], 262144)


def organization_node(key, avatar_url):
    org = ORGANIZATIONS[key]
    return dict(id=org["id"], label=SOURCES[key]["publisher"], kind="publisher",
                entityType="organization", url=org["url"], avatarUrl=avatar_url,
                provenance=logo_receipt(key))


def checked_bytes(path, digest, limit=2_000_000):
    data = read_bounded(path, limit)
    if sha256(data).hexdigest() != digest:
        raise ValueError("Capture differs from the pinned version: " + str(path))
    return data


def validate_original(store, row):
    source = SOURCES[row["key"]]
    if (row["url"] != CHINESE_URLS[row["key"]] or row["title"] != source["title"]
            or row["publishedAt"] != source["date"] or row["publisher"] != source["publisher"]
            or row["bodyHash"] != source["body_hash"]
            or row["author"] is not None or row["kind"] != "original"):
        raise ValueError("Chinese source metadata differs from the pinned original")
    with store.connection() as conn:
        raw = store.repository(conn).read_original_bytes(row["versionId"])
    if sha256(raw).hexdigest() != source["raw_hash"]:
        raise ValueError("Chinese source bytes differ from the pinned original")


def focused_media(root, item):
    key = next((k for k, url in CHINESE_URLS.items() if item["url"] == url.rstrip("/")), None)
    if key is None:
        return {}, {}
    # Publisher <br> can join a picture and caption into one Markdown paragraph.
    # Project only its first image line; the stored caption and line offsets stay intact.
    hits = defaultdict(list)
    for section in item["sections"]:
        lines = section["body"].splitlines()
        tokens = MarkdownIt().parse(section["body"])
        for index, token in enumerate(tokens):
            if token.type != "inline" or token.level != 1 or tokens[index - 1].type != "paragraph_open":
                continue
            start = token.map[0]
            one_line = dict(section, body=lines[start].removesuffix("\\"))
            for url, matches in standalone_images([one_line]).items():
                hits[url].append((section, start, start + 1, matches[0][3]))
    sections, assets = defaultdict(list), {}
    for url, mime, digest in SOURCES[key]["images"]:
        data = checked_bytes(root / BUNDLE_DIR / "media" / digest, digest, 12_000_000)
        if len(hits[url]) != 1:
            raise ValueError("Pinned source image is missing or duplicated in the Reader")
        section, start, end, alt = hits[url][0]
        assets[digest] = (mime, data)
        sections[section["id"]].append(dict(start=start, end=end, kind="images",
            images=[dict(sourceUrl=url, alt=alt, assetId=digest)]))
    return dict(sections), assets
