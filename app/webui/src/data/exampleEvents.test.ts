import { describe, expect, it } from 'vitest';
import { exampleEvents } from './exampleEvents';

describe('offline teaching fixtures', () => {
  it('contains three distinct events and readable blocks', () => {
    expect(exampleEvents).toHaveLength(3);
    expect(new Set(exampleEvents.map((event) => event.id)).size).toBe(3);
    for (const event of exampleEvents) {
      expect(event.title.length).toBeGreaterThan(0);
      expect(event.blocks.length).toBeGreaterThan(0);
      expect(new Set(event.blocks.map((block) => block.id)).size).toBe(event.blocks.length);
      expect(event.blocks.every((block) => block.text.length > 0)).toBe(true);
    }
  });

  it('never presents demonstration content as verified or freshly collected', () => {
    for (const event of exampleEvents) {
      expect(event.dataKind).toBe('demo');
      expect(event.sourceLabel).toBe('示例材料');
      expect(event.publishedAt).toBeNull();
      expect(event.sourceUrl).toBeNull();
      expect(event.entity.id).toMatch(/^demo-/);
    }
  });
});
