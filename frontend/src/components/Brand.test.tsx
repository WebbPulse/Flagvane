/**
 * Tests for the brand link and the signal flags.
 */

import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';

import { Brand, ProductionPennant, RaisedFlag, SignalFlag, SignalHoist } from './Brand';

afterEach(cleanup);

describe('Brand', () => {
  it('links home under the product name alone, with the mark hidden', () => {
    render(
      <MemoryRouter>
        <Brand />
      </MemoryRouter>,
    );

    const link = screen.getByRole('link', { name: 'Flagvane' });
    expect(link.getAttribute('href')).toBe('/');
    expect(link.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true');
  });
});

describe('SignalFlag', () => {
  it.each([
    { rollout: 100, state: 'on', width: '28' },
    { rollout: 25, state: 'partial', width: '7' },
    { rollout: 0, state: 'off', width: null },
    { rollout: 140, state: 'on', width: '28' },
    { rollout: -5, state: 'off', width: null },
  ])('draws a rollout of $rollout as $state', ({ rollout, state, width }) => {
    const { container } = render(<SignalFlag rollout={rollout} />);

    expect(container.querySelector('svg')?.getAttribute('data-state')).toBe(state);
    expect(container.querySelector('[data-part="fill"]')?.getAttribute('width') ?? null).toBe(
      width,
    );
  });

  it('hatches, and never strikes through, a flag that is on for nobody by default', () => {
    const { container } = render(<SignalFlag rollout={0} on />);

    expect(container.querySelector('svg')?.getAttribute('data-state')).toBe('partial');
    expect(container.querySelector('pattern')).not.toBeNull();
    expect(container.querySelector('path[d="M2 18 L28 2"]')).toBeNull();
  });

  it('strikes through only a flag that is off', () => {
    const strike = 'path[d="M2 18 L28 2"]';
    const off = render(<SignalFlag rollout={0} />);
    const on = render(<SignalFlag rollout={100} />);

    expect(off.container.querySelector(strike)).not.toBeNull();
    expect(on.container.querySelector(strike)).toBeNull();
  });
});

describe('decorative marks', () => {
  it('draws one flag of each state, hidden from assistive technology', () => {
    const { container } = render(<SignalHoist />);

    const states = [...container.querySelectorAll('svg')].map((flag) =>
      flag.getAttribute('data-state'),
    );
    expect(states).toEqual(['on', 'partial', 'off']);
    expect(container.firstElementChild?.getAttribute('aria-hidden')).toBe('true');
  });

  it('raises a solid flag, never a struck-through one, hidden from assistive technology', () => {
    const { container } = render(<RaisedFlag />);

    expect(container.querySelector('svg')?.getAttribute('data-state')).toBe('on');
    expect(container.firstElementChild?.getAttribute('aria-hidden')).toBe('true');
  });

  it('hides the production pennant from assistive technology', () => {
    const { container } = render(<ProductionPennant />);

    expect(container.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true');
  });
});
