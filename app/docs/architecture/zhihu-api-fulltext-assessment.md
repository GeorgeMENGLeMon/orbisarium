# Zhihu API Full-Text Assessment

Date: 2026-05-25

## Conclusion

The current Zhihu developer API should be treated as a discovery, search, hot-list, and answer-generation channel, not as a reliable full-text collection channel.

For GetInformation:

- Use `zhihu_search`, `global_search`, `hot_list`, and their Skills/MCP wrappers for discovery, metadata, and ranking signals.
- Store their returned text as `api_text_snapshot` or `api_summary`, not as browser-verified original full text.
- Use logged-in browser collection for private full-text capture of the user's own saved items and reading workflow.
- Do not implement `x-zse-96` reverse-engineering as a production collector. Keep that class of techniques out of the stable system because it is brittle, high-maintenance, and likely to trigger anti-abuse controls.

## Official API Surface

Official docs:

- Zhihu Search API: <https://developer.zhihu.com/docs?key=zhihu_search>
- Global Search API: <https://developer.zhihu.com/docs?key=global_search>
- Hot List API: <https://developer.zhihu.com/docs?key=hot_list>
- Zhida API: <https://developer.zhihu.com/docs?key=zhida>
- Zhihu Search Skill: <https://developer.zhihu.com/docs?key=zhihu_search_skill>
- Global Search Skill: <https://developer.zhihu.com/docs?key=global_search_skill>
- Zhihu Search MCP: <https://developer.zhihu.com/docs?key=zhihu_search_mcp>

Observed official behavior:

| Capability | Endpoint / Wrapper | Useful For | Full Original Text? |
| --- | --- | --- | --- |
| Zhihu Search API | `/api/v1/content/zhihu_search` | Zhihu-site search, title, author, URL, vote/comment counts, content summary | No. The documented field is a content summary. |
| Global Search API | `/api/v1/content/global_search` | Web search across public sites, host/time filters, public discovery | No. It returns highlighted summaries/snippets. |
| Hot List API | `/api/v1/content/hot_list` | Trending questions/articles, thumbnail, summary | No. It returns summary and link metadata. |
| Zhida API | `/v1/chat/completions` | Zhihu's answer model, synthesis and direct answer workflow | No. This is a model endpoint, not a content-detail endpoint. |
| Skills / MCP | Downloaded Skill scripts and MCP wrappers | Agent integration around the APIs above | No hidden full-text endpoint found. |

The downloaded Skill packages are thin stdlib Python wrappers around the official endpoints. They read `ZHIHU_ACCESS_SECRET`, call `developer.zhihu.com`, and normalize output for agents. They do not include a URL detail/full-text collector.

## Empirical Check

Sample local item:

- Title: `斯坦福大学 CS336 课程已经全面公开，这门课程如何帮助学生从零开始开发自己的语言模型？`
- Browser-captured text length: `48125`
- Official `zhihu_search` result lengths for top matches: approximately `1052`, `1057`, `1098`

Interpretation:

The official API can find the correct result and provide a useful text snapshot, but the returned `ContentText` is far shorter than the browser-captured page text. For our system, this is strong evidence that the current API should not be classified as full-text ingestion.

## External Ecosystem Signals

Relevant public projects and discussions:

- `lzjun567/zhihu-api`: <https://github.com/lzjun567/zhihu-api>
- `syaning/zhihuapi-py`: <https://github.com/syaning/zhihuapi-py>
- `littlepai/Unofficial-Zhihu-API`: <https://github.com/littlepai/Unofficial-Zhihu-API>
- `SakuraPuare/ZhiHu_Spider`: <https://github.com/SakuraPuare/ZhiHu_Spider>
- Example `x-zse-96` reverse-engineering discussion: <https://blog.csdn.net/weixin_46874932/article/details/134580026>
- Example Zhihu anti-crawl parameter discussion: <https://juejin.cn/post/7471620402487672871>

Pattern:

Older or unofficial projects generally rely on web-page scraping, cookies, session management, HTML parsing, or reverse-engineering anti-crawl signatures. Some projects explicitly note crawler breakage or captcha/verification problems. This matches the current practical behavior: logged-in browser collection is more stable for personal use than trying to recreate Zhihu's private web API.

## Storage Semantics

Use separate statuses so the downstream report system does not confuse summary text with original text:

| Status | Meaning | Can Feed Personal Report? | Can Be Quoted As Full Text? |
| --- | --- | --- | --- |
| `fetched` | Browser-verified page text captured from logged-in session | Yes | Only with copyright-safe excerpts/summaries |
| `api_text_snapshot` | Official API summary/snippet was returned | Yes, as metadata/summary fallback | No |
| `api_metadata_only` | Official API result exists but no useful text | Metadata only | No |
| `needs_browser_text` | URL known, but active browser capture did not expose useful text | No, except as watchlist | No |
| `blocked_verification` | Login/captcha/unhuman page reached | No | No |
| `failed` | Collector failure | No | No |

## Recommended Collector Chain

For personal Zhihu collection ingestion:

```text
local DB cache
-> browser-captured collection list
-> logged-in Chrome/Safari Accessibility detail collector
-> official zhihu_search API as summary fallback
-> manual review queue for verification/captcha/hidden-text pages
```

For public topic discovery:

```text
zhihu_search / global_search / hot_list
-> candidate queue
-> browser/manual validation for important full-text items
-> signal ranking
-> private report
```

## Implementation Notes

- Keep `.env` and browser profiles ignored by git.
- Do not store `ZHIHU_ACCESS_SECRET` in normal artifacts.
- Preserve `fetched` records if a later retry returns only `needs_browser_text`, `failed`, or API summary text.
- Treat Zhihu content as private/personalized by default. Public reposting requires separate copyright and source review.
