import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { App } from './App';
import { fixtureClient } from '../test/fixtureClient';

describe('teaching environment', () => {
  it('renders the project and labels the offline dataset', async () => {
    render(<App client={fixtureClient()} />);
    await screen.findByText('3 items');
    expect(screen.getByLabelText('GetInformation')).toBeVisible();
    expect(screen.getAllByText('Demo data').length).toBeGreaterThan(0);
    expect(screen.getByText('3 items')).toBeVisible();
  });

  it('does not invent real-time or verified status', () => {
    const { container } = render(<App client={fixtureClient()} />);
    expect(container.textContent).not.toMatch(/Verified|今日发布|实时采集|2h ago/i);
  });

  it('accepts an empty fixture without failing', () => {
    render(<App client={fixtureClient([])} />);
    expect(screen.getByText('0 items')).toBeVisible();
  });
});
