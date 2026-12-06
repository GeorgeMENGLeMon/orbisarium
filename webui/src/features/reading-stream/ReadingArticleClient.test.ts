import { beforeEach, expect, it, vi } from "vitest";
import { workbenchCommand } from "../../api/workbench";
import { askReadingArticle } from "./readingToolHarness";

vi.mock("../../api/workbench", () => ({workbenchCommand:vi.fn()}));
const post = vi.mocked(workbenchCommand);
const active = {itemId:"doc",versionId:"old"};
const outline = {status:"outline",active,title:"Synthetic edition",sections:[{sectionId:"s1",heading:"Introduction"}]};
beforeEach(() => vi.resetAllMocks());

it("sends only the user's question and the exact active identity", async () => {
  const richer = {...active,title:"private",body:"never sent"};
  const signal = new AbortController().signal;
  post.mockResolvedValue(outline);
  await expect(askReadingArticle("这篇文章有哪些章节？",richer,signal)).resolves.toEqual(outline);
  expect(post).toHaveBeenCalledExactlyOnceWith("/reading-stream/tools/article","POST",
    {query:"这篇文章有哪些章节？",active},signal);
});

it.each([
  {...outline,active:{...active,versionId:"new"}},
  {...outline,sections:[{sectionId:"",heading:"stale"}]},
  {...outline,sections:[...outline.sections,...outline.sections]},
  {status:"unknown"},
])("does not treat a mismatched or malformed outline as unhandled", async reply => {
  post.mockResolvedValue(reply);
  await expect(askReadingArticle("目录",active)).rejects.toThrow("不符");
  expect(post).toHaveBeenCalledTimes(1);
});
