import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { App } from '../src/app/App';
import { exampleEvents } from '../src/data/exampleEvents';
import { TimelineItem } from '../src/features/timeline/TimelineItem';
import { fixtureClient } from '../src/test/fixtureClient';

describe('Lesson 2: TimelineItem', () => {
  it('names the event button, displays its entity, and announces selection', async () => {
    const item = await fixtureClient().reader(exampleEvents[0].id);
    render(<TimelineItem item={item} selected={true} onSelect={() => {}} />);
    expect(screen.getByRole('button', { name: item.title })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(item.entities[0].name)).toBeVisible();
  });

  it('calls onSelect with the event ID, including keyboard activation', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    const item = await fixtureClient().reader(exampleEvents[1].id);
    render(<TimelineItem item={item} selected={false} onSelect={onSelect} />);
    const button = screen.getByRole('button', { name: item.title });
    expect(button).toHaveAttribute('aria-pressed', 'false');
    await user.click(button);
    await user.keyboard('{Enter}');
    await user.keyboard(' ');
    expect(onSelect.mock.calls).toEqual([[item.id], [item.id], [item.id]]);
  });
});

describe('Lesson 3: selectedEventId', () => {
  it('renders all events and initially reads the first one', async () => {
    render(<App client={fixtureClient()} />);
    await screen.findByRole('heading', { name: exampleEvents[0].title });
    for (const event of exampleEvents) {
      expect(screen.getByRole('button', { name: event.title })).toBeVisible();
    }
    const reader = screen.getByRole('main', { name: 'Reader' });
    expect(within(reader).getByRole('heading', { name: exampleEvents[0].title })).toBeVisible();
    for (const block of exampleEvents[0].blocks) {
      expect(within(reader).getByText(block.text)).toBeVisible();
    }
  });

  it('switches every event without replacing the shell or changing data', async () => {
    const user = userEvent.setup();
    const initialData = JSON.stringify(exampleEvents);
    render(<App client={fixtureClient()} />);
    await screen.findByRole('heading', {name:exampleEvents[0].title});
    const timeline = screen.getByRole('region', { name: 'Research stream' });
    const reader = screen.getByRole('main', { name: 'Reader' });
    const nav = screen.getByRole('navigation', { name: 'Workspace' });
    for (const event of [...exampleEvents, exampleEvents[0]]) {
      await user.click(screen.getByRole('button', { name: event.title }));
      expect(screen.getByRole('main', { name: 'Reader' })).toBe(reader);
      expect(screen.getByRole('region', { name: 'Research stream' })).toBe(timeline);
      expect(screen.getByRole('navigation', { name: 'Workspace' })).toBe(nav);
      expect(await within(reader).findByRole('heading', { name: event.title })).toBeVisible();
      expect(screen.getAllByRole('button', { pressed: true })).toHaveLength(1);
      expect(screen.getByRole('button', { name: event.title })).toHaveAttribute('aria-pressed', 'true');
      for (const block of event.blocks) expect(within(reader).getByText(block.text)).toBeVisible();
    }
    expect(JSON.stringify(exampleEvents)).toBe(initialData);
  });

  it('has no active event for an empty dataset', () => {
    render(<App client={fixtureClient([])} />);
    expect(within(screen.getByRole('main', { name: 'Reader' })).getByText('No event selected')).toBeVisible();
    expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
  });
});
