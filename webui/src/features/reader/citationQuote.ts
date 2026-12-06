import type { Element, Root, Text } from "hast";

function marked(text: string, quote: string): (Element | Text)[] {
  const start = text.indexOf(quote);
  return [{type: "text", value: text.slice(0, start)},
    {type: "element", tagName: "mark", properties: {"data-testid": "reader-handoff-quote"},
      children: [{type: "text", value: quote}]},
    {type: "text", value: text.slice(start + quote.length)}];
}

// Runs after Reader sanitization. Only our marker, never source HTML, can mint the locator.
export function markCitation(body: string, quote: string) {
  return () => (tree: Root) => {
    function locate(parent: Root | Element): boolean {
      for (const [index, node] of parent.children.entries()) {
        if (node.type === "text" && node.value.includes(quote)) {
          parent.children.splice(index, 1, ...marked(node.value, quote));
          return true;
        }
        if (node.type === "element" && locate(node)) return true;
      }
      return false;
    }
    // A literal quote may contain Markdown syntax removed by the renderer.
    // In that case show the exact stored text, not a guessed rendered sentence.
    if (!locate(tree) && body.includes(quote)) tree.children = [{
      type: "element", tagName: "div", properties: {className: ["citation-verbatim"]}, children: marked(body, quote),
    }];
  };
}
