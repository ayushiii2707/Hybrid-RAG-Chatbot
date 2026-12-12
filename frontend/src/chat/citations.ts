import type { Element, ElementContent, Root, Text } from "hast";

// The backend turns the model's [S1] into [1] once the answer is complete; both appear while streaming.
const MARKER = /\[S?(\d{1,2}(?:\s*,\s*S?\d{1,2})*)\]/gi;

function split(text: Text): ElementContent[] {
  const parts: ElementContent[] = [];
  let end = 0;
  for (const match of text.value.matchAll(MARKER)) {
    if (match.index > end) parts.push({ type: "text", value: text.value.slice(end, match.index) });
    for (const number of match[1]?.match(/\d+/g) ?? []) {
      parts.push({
        type: "element",
        tagName: "cite",
        properties: { dataSource: Number(number) },
        children: [],
      });
    }
    end = match.index + match[0].length;
  }
  if (end < text.value.length) parts.push({ type: "text", value: text.value.slice(end) });
  return parts;
}

/** Turns [1] in text into a <cite data-source="1"> element, leaving code alone. */
export function rehypeCitations() {
  const visit = (node: Root | Element) => {
    if (node.type === "element" && (node.tagName === "code" || node.tagName === "pre")) return;
    node.children = (node.children as ElementContent[]).flatMap((child) => {
      if (child.type === "text") return split(child);
      if (child.type === "element") visit(child);
      return [child];
    });
  };
  return visit;
}
