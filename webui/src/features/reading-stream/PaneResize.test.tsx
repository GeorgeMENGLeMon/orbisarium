import {fireEvent,render,screen} from "@testing-library/react";
import {describe,expect,it,vi} from "vitest";
import PaneResize from "./PaneResize";

describe("pane splitter",()=>{
  it.each(["left","right"] as const)("exposes bounds and respects keyboard direction on the %s edge",edge=>{
    const onChange=vi.fn();
    render(<PaneResize label="面板宽度" controls="pane" value={340} min={300} max={420} edge={edge} onChange={onChange}/>);
    const bar=screen.getByRole("separator",{name:"面板宽度"});
    expect(bar).toHaveAttribute("aria-controls","pane");
    expect(bar).toHaveAttribute("aria-valuenow","340");
    fireEvent.keyDown(bar,{key:"ArrowRight"});
    expect(onChange).toHaveBeenLastCalledWith(edge==="left" ? 332 : 348);
    fireEvent.keyDown(bar,{key:"Home"});expect(onChange).toHaveBeenLastCalledWith(300);
    fireEvent.keyDown(bar,{key:"End"});expect(onChange).toHaveBeenLastCalledWith(420);
  });
  it("does not shrink beyond its minimum",()=>{
    const onChange=vi.fn();
    render(<PaneResize label="面板宽度" controls="pane" value={300} min={300} max={420} edge="left" onChange={onChange}/>);
    fireEvent.keyDown(screen.getByRole("separator"),{key:"ArrowRight",shiftKey:true});
    expect(onChange).toHaveBeenLastCalledWith(300);
  });
});
