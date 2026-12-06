import {fireEvent, render, screen, within} from "@testing-library/react";
import {expect, it, vi} from "vitest";
import EntityGraphCanvas from "./EntityGraphCanvas";
import type {EntityGraphPayload, StreamCitation} from "./client";

const getEntityGraph = vi.hoisted(() => vi.fn());
vi.mock("./client", () => ({getEntityGraph}));

const passage: StreamCitation = {itemId:"doc", versionId:"v7", sectionId:"intro", quote:"This passage is versioned.", label:"Example report"};
const fixture: EntityGraphPayload = {
  contractVersion:"test", defaultCenterId:"org", perspectives:[{id:"all", label:"All"}],
  nodes:[
    {id:"org", label:"Source organization", kind:"organization"},
    {id:"doc", label:"Example report", kind:"original", versionId:"v7"},
    {id:"topic", label:"Source concept", kind:"concept", citations:[passage], url:"https://example.org/paper"},
    {id:"alone", label:"Unlinked profile", kind:"person"},
  ],
  edges:[
    {id:"publish", source:"org", target:"doc", kind:"published", label:"Published", epistemic:"supported", perspectives:["evidence"], citation:null},
    {id:"candidate", source:"org", target:"topic", kind:"related", label:"Possible connection", epistemic:"candidate", perspectives:["attention"], citation:passage},
  ],
  kernelScores:{referenceDay:"2026-01-01", thresholds:{hot:1,cold:0},counts:{hot:0,warm:0,cold:0},items:[]},
};
async function mount() {
  getEntityGraph.mockResolvedValue(structuredClone(fixture));
  const onOpenArticle = vi.fn(), onOpenProfile = vi.fn();
  const result = render(<EntityGraphCanvas profileIds={new Set(["org"])} items={[]} onOpenProfile={onOpenProfile} onOpenArticle={onOpenArticle}/>);
  const graph = within(await screen.findByRole("group", {name:"Entity graph"}));
  const details = within(screen.getByRole("complementary", {name:"Graph details"}));
  return {...result, graph, details, onOpenArticle, onOpenProfile};
}

it("keeps the canvas in place while its detail page follows the exact selected entity or link", async () => {
  const {graph,details,container,onOpenArticle,onOpenProfile} = await mount();
  fireEvent.click(details.getByRole("button", {name:"Open profile"}));
  expect(onOpenProfile).toHaveBeenCalledWith("org");
  const world = container.querySelector(".eg-world")!;
  const before = world.getAttribute("transform");
  fireEvent.keyDown(graph.getByRole("button",{name:"Source concept"}),{key:"Enter"});
  expect(details.getByRole("heading",{name:"Source concept"})).toBeInTheDocument();
  expect(details.getByRole("link",{name:"Original source"})).toHaveAttribute("href","https://example.org/paper");
  fireEvent.click(details.getByRole("button",{name:"Example report"}));
  expect(onOpenArticle).toHaveBeenCalledWith("doc","intro","v7",passage.quote);
  expect(world.getAttribute("transform")).toBe(before);
  fireEvent.keyDown(graph.getByRole("button",{name:/^Possible connection ·/}),{key:" "});
  expect(details.getByRole("heading",{name:"Possible connection"})).toBeInTheDocument();
  fireEvent.click(details.getByRole("button",{name:"Open cited passage"}));
  expect(onOpenArticle).toHaveBeenCalledTimes(2);
  expect(container.querySelector("[marker-end]")).toBeNull();
});

it("moves a node independently of the camera, suppresses selection after dragging and retains the layout on click", async () => {
  const {graph, details,container} = await mount();
  const topic = graph.getByRole("button",{name:"Source concept"});
  const world = container.querySelector(".eg-world")!;
  const original = topic.getAttribute("transform"), camera = world.getAttribute("transform");
  fireEvent.pointerDown(topic, {pointerId:1, button:0, clientX:10, clientY:12});
  fireEvent.pointerMove(topic, {pointerId:1, clientX:80, clientY:68});
  fireEvent.pointerUp(topic, {pointerId:1, clientX:80, clientY:68}); fireEvent.click(topic);
  const moved = topic.getAttribute("transform");
  expect(moved).not.toBe(original); expect(world.getAttribute("transform")).toBe(camera);
  expect(details.getByRole("heading",{name:"Source organization"})).toBeInTheDocument();
  fireEvent.click(topic);
  expect(details.getByRole("heading",{name:"Source concept"})).toBeInTheDocument();
  expect(topic.getAttribute("transform")).toBe(moved);
  fireEvent.click(screen.getByRole("button",{name:"Zoom in"}));
  expect(world.getAttribute("transform")).not.toBe(camera);
  fireEvent.click(screen.getByRole("button",{name:"Fit graph"}));
  expect(topic.getAttribute("transform")).toBe(moved);
});

it("honors exploratory filters, shows isolated profiles in the full graph, and resets a hidden selection", async () => {
  const {graph, details} = await mount();
  fireEvent.click(graph.getByRole("button",{name:"Source concept"}));
  fireEvent.click(screen.getByRole("checkbox",{name:"Include exploratory links"}));
  expect(graph.queryByRole("button",{name:"Source concept"})).not.toBeInTheDocument();
  expect(details.getByRole("heading",{name:"Source organization"})).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox",{name:"Full graph"}));
  expect(screen.getByRole("group",{name:"Entity graph"})).toContainElement(screen.getByRole("button",{name:"Unlinked profile"}));
});

it("two-finger zoom changes the camera without moving a node or selecting it", async () => {
  const {container, graph, details} = await mount();
  const svg = screen.getByRole("group", {name:"Entity graph"});
  const topic = graph.getByRole("button", {name:"Source concept"});
  const world = container.querySelector(".eg-world")!;
  const before = world.getAttribute("transform"), nodeBefore = topic.getAttribute("transform");
  fireEvent.pointerDown(topic, {pointerType:"touch", pointerId:2, button:0, clientX:70, clientY:110});
  fireEvent.pointerDown(svg, {pointerType:"touch", pointerId:3, button:0, clientX:180, clientY:110});
  fireEvent.pointerMove(svg, {pointerType:"touch", pointerId:3, clientX:215, clientY:110});
  fireEvent.pointerUp(topic, {pointerType:"touch", pointerId:2});
  fireEvent.pointerUp(svg, {pointerType:"touch", pointerId:3});
  fireEvent.click(topic);
  expect(world.getAttribute("transform")).not.toBe(before);
  expect(topic.getAttribute("transform")).toBe(nodeBefore);
  expect(details.getByRole("heading",{name:"Source organization"})).toBeInTheDocument();
});
