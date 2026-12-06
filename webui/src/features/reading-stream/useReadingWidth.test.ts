import {expect, it} from "vitest";
import {readingWidth} from "./useReadingWidth";

it("absorbs resizing in margins instead of reflowing for every pixel", () => {
  let width = readingWidth(700,704);
  expect(width).toBe(640);
  for (const available of [705,720,699,690,680]) width=readingWidth(available,width);
  expect(width).toBe(640);
  expect(readingWidth(679,width)).toBe(576);
  expect(readingWidth(680,576)).toBe(576);
  expect(readingWidth(712,576)).toBe(640);
});
it("fits narrow readers without overflow and caps wide lines", () => {
  expect(readingWidth(240,704)).toBe(200);
  expect(readingWidth(1600,640)).toBe(704);
});
