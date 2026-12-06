import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { LibraryProfile, StreamData, StreamItem } from "./client";
import StreamLibrary from "./StreamLibrary";

const library = vi.hoisted(() => ({
  getLibrary: vi.fn(), addLibraryProfile: vi.fn(), addLibraryChannel: vi.fn(), removeLibraryChannel: vi.fn(),
  refreshLibraryProfile: vi.fn(),
  resetLibraryReplay: vi.fn(),
}));
vi.mock("./client", () => library);

beforeEach(() => {
  vi.resetAllMocks();
  library.getLibrary.mockResolvedValue({profiles: [], candidates: []});
});

// Synthetic fixtures: identities and relationships are deliberately independent of labels.
const article = (id: string, overrides: Partial<StreamItem> = {}): StreamItem => ({
  id, versionId: `${id}-v1`, kind: "original", publisher: "Example Press", title: `Article ${id}`,
  author: "Not a person entity", avatarUrl: "/api/v1/workbench/reading-stream/logos/example",
  publishedAt: null, url: `https://example.org/${id}`,
  sections: [{id: "intro", heading: "Introduction", body: "Recorded evidence."}], citations: [], ...overrides,
});

function fixture(): StreamData {
  return {
    items: [article("a"), article("b", {sourceOrganizationId: "org"}), article("unlinked")],
    state: {hand: "right", revealedIds: [], readIds: [], savedIds: [], notes: [], bookmarks: []},
    graph: {
      nodes: [
        {id: "press", label: "Example Press", kind: "publisher"},
        {id: "org", label: "Example Institute", kind: "publisher", entityType: "organization",
          avatarUrl: "/api/v1/workbench/reading-stream/logos/institute"},
        {id: "person", label: "Recorded Person", kind: "person"},
        {id: "channel", label: "Recorded Channel", kind: "channel", url: "https://example.org/channel"},
        {id: "topic", label: "Not an entity category", kind: "concept"},
        {id: "a", label: "Article a", kind: "original"},
      ],
      edges: [
        {source: "press", target: "a", kind: "published", label: "Published", citation: null},
        {source: "person", target: "press", kind: "hypothesis", label: "Possible affiliation", citation: {
          itemId: "a", versionId: "a-v1", sectionId: "intro", label: "Recorded passage", quote: "Recorded evidence.",
        }},
      ],
    },
  };
}

const entities = () => within(screen.getByRole("navigation", {name: "Library entities"}));
const details = () => within(screen.getByRole("region", {name: "Entity details"}));
const select = (name: string) => fireEvent.click(entities().getByRole("button", {name}));

// Test payload: the real catalog and its evidence are supplied by the client.
const lilian: LibraryProfile = {
  id: "person_lilian_weng", name: "Lilian Weng", kind: "person", origin: "observatory", checkedOn: "2026-12-05",
  channels: [
    {id: "blog", kind: "blog", url: "https://lilianweng.github.io/", evidenceUrl: "https://lilianweng.github.io/"},
    {id: "x", kind: "x", url: "https://x.com/lilianweng", evidenceUrl: "https://lilianweng.github.io/"},
    {id: "scholar", kind: "scholar", url: "https://scholar.google.com/citations?user=dCa-pW8AAAAJ", evidenceUrl: "https://lilianweng.github.io/"},
  ],
  activity: [{title: "LLM Powered Autonomous Agents", url: "https://lilianweng.github.io/posts/2023-06-23-agent/",
    channelId: "blog", publishedAt: "2023-06-23", sourceUrl: "https://lilianweng.github.io/index.xml"}],
};

it("checks only on demand, marks new posts, and distinguishes no changes from failure", async () => {
  const user = userEvent.setup();
  const profile = {...lilian, refreshFeedUrl: "https://lilianweng.github.io/index.xml"};
  const post = {...profile.activity[0], title: "New example", url: "https://lilianweng.github.io/posts/new/",
    publishedAt: "2026-12-06", discoveredAt: "2026-12-06T08:00:00Z"};
  const saved = {...profile, activity: [post, ...profile.activity]};
  library.getLibrary.mockResolvedValue({profiles: [profile], candidates: []});
  library.refreshLibraryProfile
    .mockResolvedValueOnce({status: "updated", newUrls: [post.url], profile: saved})
    .mockResolvedValueOnce({status: "unchanged", newUrls: [], profile: saved})
    .mockRejectedValueOnce(new Error("Unavailable"));
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={vi.fn()}/>);
  const refresh = await screen.findByRole("button", {name: "Refresh Lil'Log RSS"});
  expect(screen.queryByRole("button", {name: "Reset replay"})).not.toBeInTheDocument();
  expect(library.refreshLibraryProfile).not.toHaveBeenCalled();
  await user.click(refresh);
  expect(library.refreshLibraryProfile).toHaveBeenCalledExactlyOnceWith(profile.id);
  const activity = within(details().getByRole("region", {name: "Indexed activity"}));
  expect(await activity.findByRole("status")).toHaveTextContent("1 new post.");
  const row = within(activity.getByRole("link", {name: post.title}).closest("li")!);
  expect(row.getByText("New", {exact: true})).toBeVisible();
  expect(row.getByRole("link", {name: post.title})).toHaveAttribute("href", post.url);
  expect(row.getByRole("link", {name: "Source for New example"})).toHaveAttribute("href", post.sourceUrl);
  await user.click(refresh);
  expect(activity.getByRole("status")).toHaveTextContent("No new posts.");
  await user.click(refresh);
  expect(await activity.findByRole("alert")).toHaveTextContent("Saved activity is unchanged.");
  expect(row.getByRole("link", {name: post.title})).toBeVisible();
});

it("labels replay data and resets only the replay profile on request", async () => {
  const user = userEvent.setup();
  const profile = {...lilian, refreshFeedUrl: "https://lilianweng.github.io/index.xml"};
  const replayPost = {...profile.activity[0], title: "Replay-only post", url: "https://lilianweng.github.io/posts/replay/"};
  library.getLibrary.mockResolvedValue({profiles: [profile], candidates: [], replay: true});
  library.refreshLibraryProfile.mockResolvedValue({status: "updated", newUrls: [replayPost.url],
    profile: {...profile, activity: [replayPost, ...profile.activity]}});
  library.resetLibraryReplay.mockResolvedValue(profile);
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={vi.fn()}/>);
  await user.click(await screen.findByRole("button", {name: "Refresh Lil'Log RSS"}));
  expect(await screen.findByRole("link", {name: /^Replay-only post$/})).toBeVisible();
  expect(screen.getByText("RSS replay", {exact: true})).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Reset replay"}));
  expect(library.resetLibraryReplay).toHaveBeenCalledExactlyOnceWith();
  expect(screen.queryByRole("link", {name: /^Replay-only post$/})).not.toBeInTheDocument();
  expect(screen.queryByText("New", {exact: true})).not.toBeInTheDocument();
});

it("loads on open, adds the Observatory candidate by keyboard, and connects its channel and indexed activity", async () => {
  const user = userEvent.setup(), onOpen = vi.fn();
  const data = fixture(), before = structuredClone(data);
  data.graph.nodes[0] = {...data.graph.nodes[0], label: "DeepSeek"};
  before.graph.nodes[0] = {...before.graph.nodes[0], label: "DeepSeek"};
  library.getLibrary.mockResolvedValue({profiles: [], candidates: [lilian]});
  library.addLibraryProfile.mockResolvedValue(lilian);
  render(<StreamLibrary data={data} onOpen={onOpen} onClose={vi.fn()}/>);
  expect(library.getLibrary).toHaveBeenCalledOnce();
  await user.tab({shift: true});
  expect(screen.getByRole("button", {name: /^Add$/})).toHaveFocus();
  await user.keyboard("{Enter}");
  const add = within(screen.getByRole("region", {name: "Add profile"}));
  const candidate = await add.findByRole("button", {name: /^Lilian Weng$/});
  await user.tab();
  expect(candidate).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(library.addLibraryProfile).toHaveBeenCalledExactlyOnceWith({candidateId: lilian.id});
  expect(await details().findByRole("heading", {name: "Lilian Weng"})).toHaveFocus();
  const channels = within(details().getByRole("region", {name: "Channels"}));
  expect(channels.getByRole("link", {name: /^X$/})).toHaveAttribute("href", lilian.channels[1].url);
  expect(channels.getByRole("link", {name: "Google Scholar"})).toHaveAttribute("href", lilian.channels[2].url);
  expect(channels.getByRole("link", {name: "Evidence for Blog"})).toHaveAttribute("href", lilian.channels[0].evidenceUrl);
  expect(channels.queryByRole("button", {name: /^Unlink/})).not.toBeInTheDocument();
  const activity = within(details().getByRole("region", {name: "Indexed activity"}));
  expect(activity.getByText("2023-06-23")).toHaveAttribute("datetime", "2023-06-23");
  expect(activity.getByRole("link", {name: `Source for ${lilian.activity[0].title}`})).toHaveAttribute("href", lilian.activity[0].sourceUrl);
  const graph = within(details().getByRole("region", {name: "Relationship graph"}));
  const blogBranch = within(graph.getByRole("button", {name: "View channel: Blog"}).closest("li")!);
  await user.click(blogBranch.getByRole("button", {name: `View activity: ${lilian.activity[0].title}`}));
  expect(activity.getByRole("listitem")).toHaveFocus();
  await user.click(entities().getByRole("button", {name: /^DeepSeek$/}));
  await user.click(details().getByRole("button", {name: "Open article: Article a"}));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("a", undefined, "a-v1");
  expect(data).toEqual(before);
});

it("adds a manual organization, links a channel, and unlinks only the user-linked channel", async () => {
  const user = userEvent.setup();
  const profile: LibraryProfile = {
    id: "manual-lab", name: "Example Lab", kind: "organization", origin: "manual", checkedOn: null, channels: [], activity: [],
  };
  const url = "https://example.org/blog";
  const linked = {...profile, channels: [{id: "manual-blog", kind: "blog" as const, url, evidenceUrl: null}]};
  library.addLibraryProfile.mockResolvedValue(profile);
  library.addLibraryChannel.mockResolvedValue(linked);
  library.removeLibraryChannel.mockResolvedValue(profile);
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={vi.fn()}/>);
  await user.click(screen.getByRole("button", {name: /^Add$/}));
  await user.click(screen.getByRole("button", {name: "Add manually"}));
  const name = screen.getByRole("textbox", {name: "Name"});
  expect(name).toHaveFocus();
  await user.type(name, profile.name);
  await user.selectOptions(screen.getByRole("combobox", {name: "Profile type"}), "organization");
  await user.click(screen.getByRole("button", {name: "Save profile"}));
  expect(library.addLibraryProfile).toHaveBeenCalledExactlyOnceWith({name: profile.name, kind: "organization"});
  expect(await entities().findByRole("button", {name: profile.name})).toHaveAttribute("aria-pressed", "true");
  expect(details().getByText("No indexed activity.")).toBeVisible();
  await user.click(details().getByRole("button", {name: "Add channel"}));
  await user.selectOptions(details().getByRole("combobox", {name: "Channel type"}), "blog");
  await user.type(details().getByRole("textbox", {name: "Channel URL"}), url);
  await user.click(details().getByRole("button", {name: "Link channel"}));
  expect(library.addLibraryChannel).toHaveBeenCalledExactlyOnceWith(profile.id, {kind: "blog", url});
  expect(await details().findByRole("link", {name: /^Blog$/})).toHaveAttribute("href", url);
  expect(details().getByText("User-linked")).toBeVisible();
  expect(details().getByRole("button", {name: "View channel: Blog"})).toBeVisible();
  await user.click(details().getByRole("button", {name: "Unlink Blog"}));
  expect(library.removeLibraryChannel).toHaveBeenCalledExactlyOnceWith(profile.id, "manual-blog");
  expect(await details().findByText("No linked channels.")).toBeVisible();
  expect(details().queryByRole("button", {name: "View channel: Blog"})).not.toBeInTheDocument();
});

it("keeps Stream entities usable during catalog failure and retries from Add", async () => {
  const user = userEvent.setup();
  library.getLibrary.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({profiles: [lilian], candidates: []});
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={vi.fn()}/>);
  expect(details().getByRole("heading", {name: "Example Press"})).toBeVisible();
  await user.click(screen.getByRole("button", {name: /^Add$/}));
  await user.click(screen.getByRole("button", {name: "Retry loading profiles"}));
  expect(await entities().findByRole("button", {name: "Lilian Weng"})).toBeVisible();
  await user.click(screen.getByRole("button", {name: /^Cancel$/}));
  expect(screen.getByRole("button", {name: /^Add$/})).toHaveFocus();
  expect(details().getByRole("heading", {name: "Example Press"})).toBeVisible();
  expect(library.getLibrary).toHaveBeenCalledTimes(2);
});

it("does not show a channel that failed to save and reloads the saved catalog on reopen", async () => {
  const user = userEvent.setup(), onClose = vi.fn();
  library.getLibrary.mockResolvedValue({profiles: [lilian], candidates: []});
  library.addLibraryChannel.mockRejectedValue(new Error("Unavailable"));
  const props = {data: fixture(), onOpen: vi.fn(), onClose};
  const first = render(<StreamLibrary {...props}/>);
  await user.click(await entities().findByRole("button", {name: "Lilian Weng"}));
  await user.click(details().getByRole("button", {name: "Add channel"}));
  const url = details().getByRole("textbox", {name: "Channel URL"});
  await user.type(url, "https://user:secret@example.org/");
  await user.click(details().getByRole("button", {name: "Link channel"}));
  expect(details().getByRole("alert")).toHaveTextContent("without credentials");
  expect(library.addLibraryChannel).not.toHaveBeenCalled();
  await user.clear(url);
  await user.type(url, "https://example.org/");
  await user.click(details().getByRole("button", {name: "Link channel"}));
  expect(await details().findByRole("alert")).toHaveTextContent("Could not link this channel");
  expect(url).toHaveValue("https://example.org/");
  expect(details().queryByRole("button", {name: "View channel: Website"})).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", {name: "Close Library"}));
  expect(onClose).toHaveBeenCalledOnce();
  first.unmount();
  render(<StreamLibrary {...props}/>);
  expect(await entities().findByRole("button", {name: "Lilian Weng"})).toBeVisible();
  expect(library.getLibrary).toHaveBeenCalledTimes(2);
});

it("lists only recorded entity nodes, with exact labels, kinds, counts and captured publisher avatars", () => {
  const data = fixture(), before = structuredClone(data);
  render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  expect(entities().getAllByRole("button")).toHaveLength(4);
  expect(screen.getByText("4 entities")).toBeVisible();
  const press = entities().getByRole("button", {name: "Example Press"});
  expect(press).toHaveAttribute("aria-pressed", "true");
  expect(within(press).getByText("Publisher")).toBeVisible();
  expect(within(press).getByText("1 article")).toBeVisible();
  expect(press.querySelector("img")).toHaveAttribute("src", "/api/v1/workbench/reading-stream/logos/example");
  expect(entities().getByText("Organization")).toBeVisible();
  expect(entities().getByText("Person")).toBeVisible();
  expect(entities().getByText("Channel")).toBeVisible();
  expect(screen.queryByText("Not a person entity")).not.toBeInTheDocument();
  expect(screen.queryByText("Not an entity category")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", {name: /follow|subscribe/i})).not.toBeInTheDocument();
  expect(data).toEqual(before);
});

it("opens only explicitly linked articles at the supplied version, without closing or inferring same-publisher links", () => {
  const onOpen = vi.fn(), onClose = vi.fn();
  render(<StreamLibrary data={fixture()} onOpen={onOpen} onClose={onClose}/>);
  const articles = within(details().getByRole("list", {name: "Linked articles"}));
  expect(articles.getAllByRole("listitem")).toHaveLength(1);
  expect(articles.queryByText("Article unlinked")).not.toBeInTheDocument();
  fireEvent.click(articles.getByRole("button", {name: "Open article: Article a"}));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("a", undefined, "a-v1");
  expect(onClose).not.toHaveBeenCalled();
  select("Example Institute");
  expect(details().getByRole("button", {name: "Open article: Article b"})).toBeVisible();
  expect(details().getByText("No recorded relationships.")).toBeVisible();
});

it("preserves relationship direction, kind and citation identity, and navigates to another recorded entity", () => {
  const onOpen = vi.fn();
  render(<StreamLibrary data={fixture()} onOpen={onOpen} onClose={vi.fn()}/>);
  const relations = within(details().getByRole("list", {name: "Recorded relationships"}));
  expect(relations.getAllByRole("listitem")).toHaveLength(2);
  const relation = within(relations.getAllByRole("listitem")[1]);
  expect(relation.getByText("Recorded Person → Example Press")).toBeVisible();
  expect(relation.getByText("Possible affiliation")).toBeVisible();
  expect(relation.getByText("hypothesis")).toBeVisible();
  expect(relation.getByText("Recorded evidence.")).toBeVisible();
  fireEvent.click(relation.getByRole("button", {name: "Open citation: Recorded passage"}));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("a", "intro", "a-v1");
  fireEvent.click(relation.getByRole("button", {name: "View entity: Recorded Person"}));
  expect(details().getByRole("heading", {name: "Recorded Person"})).toBeVisible();
  expect(details().getByText("No linked articles.")).toBeVisible();
});

it("filters actual entity labels and kinds, handles no matches, and restores the selection when cleared", async () => {
  const user = userEvent.setup();
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={vi.fn()}/>);
  select("Example Institute");
  const search = screen.getByRole("searchbox", {name: "Search entities"});
  await user.type(search, "  PERSON  ");
  expect(entities().getAllByRole("button")).toHaveLength(1);
  expect(details().getByRole("heading", {name: "Recorded Person"})).toBeVisible();
  expect(screen.getByText("1 of 4 entities")).toBeVisible();
  await user.clear(search);
  expect(details().getByRole("heading", {name: "Example Institute"})).toBeVisible();
  await user.type(search, "missing");
  expect(screen.getByText("No matching entities.")).toBeVisible();
  expect(screen.queryByRole("region", {name: "Entity details"})).not.toBeInTheDocument();
});

it("keeps identical names as distinct graph identities with different articles", () => {
  const data = fixture();
  data.graph.nodes.push({id: "press-other", label: "Example Press", kind: "publisher"});
  data.graph.edges.push({source: "press-other", target: "unlinked", kind: "published", label: "Published", citation: null});
  render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  const presses = entities().getAllByRole("button", {name: "Example Press"});
  expect(presses).toHaveLength(2);
  fireEvent.click(presses[1]);
  const articles = within(details().getByRole("list", {name: "Linked articles"}));
  expect(articles.getByText("Article unlinked")).toBeVisible();
  expect(articles.queryByText("Article a")).not.toBeInTheDocument();
});

it("counts an article once despite multiple edges and explicit organization attribution", () => {
  const data = fixture();
  data.graph.edges.push(
    {source: "org", target: "b", kind: "published", label: "Published", citation: null},
    {source: "b", target: "org", kind: "mentions", label: "Mentions", citation: null},
  );
  render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  select("Example Institute");
  expect(within(details().getByRole("list", {name: "Linked articles"})).getAllByRole("listitem")).toHaveLength(1);
  expect(within(details().getByRole("list", {name: "Recorded relationships"})).getAllByRole("listitem")).toHaveLength(2);
});

it("shows disconnected entities and empty data truthfully without creating objects from author or publisher text", () => {
  const data = fixture();
  const ui = render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  select("Recorded Channel");
  expect(details().getByText("No linked articles.")).toBeVisible();
  expect(details().getByText("No recorded relationships.")).toBeVisible();
  ui.rerender(<StreamLibrary data={{...data, graph: {nodes: [], edges: []}}} onOpen={vi.fn()} onClose={vi.fn()}/>);
  expect(screen.getByText("0 entities")).toBeVisible();
  expect(screen.getByText("No recorded entities.")).toBeVisible();
  expect(screen.queryByRole("region", {name: "Entity details"})).not.toBeInTheDocument();
});

it("reconciles selection and article versions when the parent supplies new data", () => {
  const data = fixture(), onOpen = vi.fn();
  const ui = render(<StreamLibrary data={data} onOpen={onOpen} onClose={vi.fn()}/>);
  select("Example Institute");
  const next = {...data, items: [article("a", {versionId: "a-v2"})],
    graph: {...data.graph, nodes: data.graph.nodes.filter(n => n.id !== "org")}};
  ui.rerender(<StreamLibrary data={next} onOpen={onOpen} onClose={vi.fn()}/>);
  expect(details().getByRole("heading", {name: "Example Press"})).toBeVisible();
  fireEvent.click(details().getByRole("button", {name: "Open article: Article a"}));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("a", undefined, "a-v2");
  expect(screen.queryByRole("button", {name: "Open citation: Recorded passage"})).not.toBeInTheDocument();
  expect(screen.getByText("Citation version unavailable.")).toBeVisible();
});

it("retains dangling relationship evidence without exposing an unavailable article or citation action", () => {
  const data = fixture();
  data.graph.edges.push({source: "press", target: "missing-item", kind: "mentions", label: "Mentions", citation: {
    itemId: "a", versionId: "a-v1", sectionId: "missing-section", label: "Missing passage", quote: "An existing claim.",
  }});
  render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  expect(details().getByText("Example Press → missing-item")).toBeVisible();
  expect(screen.queryByRole("button", {name: "Open article: missing-item"})).not.toBeInTheDocument();
  expect(screen.queryByRole("button", {name: "Open citation: Missing passage"})).not.toBeInTheDocument();
  expect(details().getByText("Citation section unavailable.")).toBeVisible();
});

it("does not request remote avatars or borrow a publisher logo for a person, and handles image failures", () => {
  const data = fixture();
  data.graph.nodes.find(n => n.id === "person")!.avatarUrl = "https://example.org/tracker.png";
  data.graph.edges.push({source: "person", target: "a", kind: "authored", label: "Authored", citation: null});
  render(<StreamLibrary data={data} onOpen={vi.fn()} onClose={vi.fn()}/>);
  const person = entities().getByRole("button", {name: "Recorded Person"});
  expect(person.querySelector("img")).toBeNull();
  const press = entities().getByRole("button", {name: "Example Press"});
  fireEvent.error(press.querySelector("img")!);
  expect(press.querySelector("img")).toBeNull();
  expect(within(press).getByText("Example Press")).toBeVisible();
});

it("supports keyboard selection and delegates close without mutating data", async () => {
  const user = userEvent.setup(), onClose = vi.fn();
  render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={onClose}/>);
  entities().getByRole("button", {name: "Recorded Channel"}).focus();
  await user.keyboard("{Enter}");
  expect(details().getByRole("heading", {name: "Recorded Channel"})).toBeVisible();
  await user.click(screen.getByRole("button", {name: "Close Library"}));
  expect(onClose).toHaveBeenCalledOnce();
});

it("shows a publication day or version label instead of raw version IDs while retaining exact open targets", () => {
  const data = fixture(), onOpen = vi.fn();
  data.items[0] = article("a", {versionId: "source_document_version_exact_a", publishedAt: "2026-12-05T08:30:00Z"});
  const ui = render(<StreamLibrary data={data} onOpen={onOpen} onClose={vi.fn()}/>);
  const articles = within(details().getByRole("list", {name: "Linked articles"}));
  expect(articles.getByText("2026-12-05")).toBeVisible();
  expect(articles.queryByText("source_document_version_exact_a")).not.toBeInTheDocument();
  const open = articles.getByRole("button", {name: "Open article: Article a"});
  expect(open).toHaveAttribute("title", "Article a (source_document_version_exact_a)");
  fireEvent.click(open);
  expect(onOpen).toHaveBeenCalledExactlyOnceWith("a", undefined, "source_document_version_exact_a");
  data.items[0] = {...data.items[0], versionLabel: "Revised edition"};
  ui.rerender(<StreamLibrary data={data} onOpen={onOpen} onClose={vi.fn()}/>);
  expect(articles.getByText("Revised edition")).toBeVisible();
  data.items[0] = {...data.items[0], versionLabel: undefined, publishedAt: null};
  ui.rerender(<StreamLibrary data={data} onOpen={onOpen} onClose={vi.fn()}/>);
  expect(articles.queryByText("Revised edition")).not.toBeInTheDocument();
  expect(articles.queryByText("source_document_version_exact_a")).not.toBeInTheDocument();
});

it("focuses close on mount only, closes from search with Escape and leaves IME cancellation alone", async () => {
  const user = userEvent.setup(), onClose = vi.fn();
  const ui = render(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={onClose}/>);
  expect(screen.getByRole("button", {name: "Close Library"})).toHaveFocus();
  const search = screen.getByRole("searchbox", {name: "Search entities"});
  await user.click(search);
  ui.rerender(<StreamLibrary data={fixture()} onOpen={vi.fn()} onClose={onClose}/>);
  expect(search).toHaveFocus();
  fireEvent.keyDown(search, {key: "Escape", isComposing: true});
  expect(onClose).not.toHaveBeenCalled();
  await user.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledOnce();
});
