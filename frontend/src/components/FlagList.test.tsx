/**
 * Tests for the flag list and its per-environment switches.
 */

import { DEFAULT_POLL_INTERVAL_MS, clearPolledQueryCache } from '@webbpulse/api-client/react';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  FAKE_ORG_ID,
  DEFAULT_TARGETING,
  FakeFlagvaneApi,
  fakeEnvironment,
  fakeFlag,
  fakeProject,
} from '../testing/fake-api';
import { scrollToListEnd, stubIntersectionObserver } from '../testing/fake-intersection-observer';
import { renderConsole } from '../testing/render';
import type { Targeting } from '../api/schemas';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  cleanup();
  clearPolledQueryCache();
});

/**
 * Builds an API holding one project with two environments and one flag.
 *
 * @returns The API.
 */
function seeded(): FakeFlagvaneApi {
  return new FakeFlagvaneApi().seed(
    fakeProject('web', 'Web app'),
    [
      fakeEnvironment('web', 'staging', 'Staging'),
      fakeEnvironment('web', 'production', 'Production'),
    ],
    [fakeFlag('web', 'new-checkout', 'New checkout')],
  );
}

/**
 * Reads whether a switch is on.
 *
 * @param toggle - The switch.
 * @returns Whether it is checked.
 */
function isOn(toggle: HTMLElement): boolean {
  return toggle.getAttribute('aria-checked') === 'true';
}

/**
 * Finds a switch by its accessible name once it has loaded.
 *
 * @param name - The switch's label.
 * @returns The switch.
 */
async function loadedSwitch(name: string): Promise<HTMLButtonElement> {
  const toggle = await screen.findByRole<HTMLButtonElement>('switch', { name });
  await waitFor(() => {
    expect(toggle.disabled).toBe(false);
  });
  return toggle;
}

/** Targeting that turns a boolean flag on for a quarter of traffic. */
const QUARTER_ROLLOUT: Targeting = {
  ...DEFAULT_TARGETING,
  fallthrough: {
    variation: null,
    rollout: {
      variations: [
        { variation: 0, weight: 25_000 },
        { variation: 1, weight: 75_000 },
      ],
      bucket_by: null,
      context_kind: null,
    },
  },
};

/**
 * Turns the seeded flag on in an environment.
 *
 * @param api - The API holding it.
 * @param environment - The environment's key.
 * @param targeting - How it serves there.
 */
async function turnOn(
  api: FakeFlagvaneApi,
  environment: string,
  targeting: Targeting = DEFAULT_TARGETING,
): Promise<void> {
  await api.putFlagEnvironment(FAKE_ORG_ID, 'web', 'new-checkout', environment, {
    version: 0,
    on: true,
    targeting,
  });
}

/**
 * Describes what a switch and its signal flag look like without their colours:
 * the thumb's position and the tag and geometry of every shape in the flag.
 *
 * @param toggle - The switch.
 * @returns The thumb's state, the flag's state and its shapes.
 */
function shapeOf(toggle: HTMLElement) {
  const flag = toggle.parentElement?.querySelector('svg');
  return {
    thumb: toggle.querySelector('.wp-switch-thumb')?.getAttribute('data-state'),
    state: flag?.getAttribute('data-state'),
    shapes: [...(flag?.querySelectorAll('rect, path') ?? [])].map((shape) =>
      ['d', 'x', 'y', 'width', 'height'].reduce(
        (drawn, name) => `${drawn} ${shape.getAttribute(name) ?? '-'}`,
        shape.tagName,
      ),
    ),
  };
}

describe('FlagList', () => {
  it('tells production on from production off by shape alone', async () => {
    const off = seeded();
    renderConsole(off, `/orgs/${FAKE_ORG_ID}/projects/web`);
    const offShape = shapeOf(await loadedSwitch('New checkout in Production'));
    cleanup();
    clearPolledQueryCache();

    const on = seeded();
    await turnOn(on, 'production');
    renderConsole(on, `/orgs/${FAKE_ORG_ID}/projects/web`);
    const onShape = shapeOf(await loadedSwitch('New checkout in Production'));

    const strike = 'path M2 18 L28 2 - - - -';
    const solid = 'rect - 1 1 28 18';
    expect(offShape.thumb).toBe('unchecked');
    expect(offShape.state).toBe('off');
    expect(offShape.shapes).toContain(strike);
    expect(onShape.thumb).toBe('checked');
    expect(onShape.state).toBe('on');
    expect(onShape.shapes).not.toContain(strike);
    expect(onShape.shapes.filter((shape) => shape === solid)).toHaveLength(
      offShape.shapes.filter((shape) => shape === solid).length + 1,
    );
  });

  it('names and draws the share of a partial rollout', async () => {
    const api = seeded();
    await turnOn(api, 'production', QUARTER_ROLLOUT);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const toggle = await loadedSwitch('New checkout in Production, on for 25%');
    expect(isOn(toggle)).toBe(true);
    expect(toggle.parentElement?.textContent).toBe('25%');
    expect(shapeOf(toggle).state).toBe('partial');
  });

  it('marks only the production column and switches as production', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    const production = await loadedSwitch('New checkout in Production');
    const staging = await loadedSwitch('New checkout in Staging');
    expect(production.closest('.fv-toggle--production')).not.toBeNull();
    expect(staging.closest('.fv-toggle--production')).toBeNull();
    const pennant = '[data-mark="production"]';
    expect(
      screen.getByRole('columnheader', { name: 'Production' }).querySelector(pennant),
    ).not.toBeNull();
    expect(screen.getByRole('columnheader', { name: 'Staging' }).querySelector(pennant)).toBeNull();
  });

  it.each([
    { from: 'off', on: false, action: 'Turn on' },
    { from: 'on', on: true, action: 'Turn off' },
  ])('styles the production confirmation as production when $from', async ({ on, action }) => {
    const api = seeded();
    if (on) {
      await turnOn(api, 'production');
    }
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));

    const dialog = await screen.findByRole('dialog', {
      name: `${action} New checkout in Production?`,
    });
    expect(within(dialog).getByRole('button', { name: action })).toBeTruthy();
    expect(dialog.closest('.fv-confirm--production')).not.toBeNull();
    expect(dialog.textContent).toContain('in project web');
    const [before, after] = on ? ['on', 'off'] : ['off', 'on'];
    const states = [...dialog.querySelectorAll('svg')].map((flag) =>
      flag.getAttribute('data-state'),
    );
    expect(states).toEqual([before, after]);
    const words = within(dialog)
      .getAllByRole('definition')
      .map((state) => state.textContent.toLowerCase());
    expect(words).toEqual([before, after]);
  });

  it('shows a refused production change in words, never as a signal flag', async () => {
    const api = seeded();
    vi.spyOn(api, 'putFlagEnvironment').mockRejectedValue(new Error('boom'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));
    fireEvent.click(await screen.findByRole('button', { name: 'Turn on' }));

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe('New checkout could not be changed in Production.');
    expect(alert.querySelector('svg')).toBeNull();
    expect(alert.closest('.fv-switch')).toBeNull();
  });

  it('lists the flags with a switch per environment', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('columnheader', { name: 'Staging' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Production' })).toBeTruthy();
    expect(isOn(await loadedSwitch('New checkout in Staging'))).toBe(false);
    expect(isOn(await loadedSwitch('New checkout in Production'))).toBe(false);
  });

  it('turns a flag on in production only once the change is confirmed', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));

    const dialog = await screen.findByRole('dialog', {
      name: 'Turn on New checkout in Production?',
    });
    expect(put).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Turn on' }));

    await waitFor(() => {
      expect(isOn(screen.getByRole('switch', { name: 'New checkout in Production' }))).toBe(true);
    });
    expect(put).toHaveBeenCalledWith(FAKE_ORG_ID, 'web', 'new-checkout', 'production', {
      version: 0,
      on: true,
      targeting: DEFAULT_TARGETING,
    });
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Staging' }))).toBe(false);
  });

  it('leaves a production flag alone when the change is cancelled', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Production'));
    const dialog = await screen.findByRole('dialog', {
      name: 'Turn on New checkout in Production?',
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(put).not.toHaveBeenCalled();
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Production' }))).toBe(false);
  });

  it('turns a staging flag on without asking', async () => {
    const api = seeded();
    const put = vi.spyOn(api, 'putFlagEnvironment');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Staging'));

    await waitFor(() => {
      expect(put).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('labels each switch On or Off in text as well as by its state', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    const toggle = await loadedSwitch('New checkout in Staging');
    const label = toggle.parentElement;
    expect(label?.textContent).toBe('Off');
    expect(toggle.getAttribute('aria-checked')).toBe('false');

    fireEvent.click(toggle);

    await waitFor(() => {
      expect(label?.textContent).toBe('On');
    });
    expect(
      screen.getByRole('switch', { name: 'New checkout in Staging' }).getAttribute('aria-checked'),
    ).toBe('true');
  });

  it('shows the flag kind by its display name', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('cell', { name: 'Boolean' })).toBeTruthy();
  });

  it('shows each flag key under its name', async () => {
    renderConsole(seeded(), `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByText('new-checkout')).toBeTruthy();
  });

  it('turns an on flag off', async () => {
    const api = seeded();
    await api.putFlagEnvironment(FAKE_ORG_ID, 'web', 'new-checkout', 'staging', {
      version: 0,
      on: true,
      targeting: DEFAULT_TARGETING,
    });
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const toggle = await loadedSwitch('New checkout in Staging');
    expect(isOn(toggle)).toBe(true);
    fireEvent.click(toggle);

    await waitFor(() => {
      expect(api.configs.get('web/new-checkout/staging')?.on).toBe(false);
    });
  });

  it('shows the error and leaves the switch alone when the change is refused', async () => {
    const api = seeded();
    vi.spyOn(api, 'putFlagEnvironment').mockRejectedValue(new Error('boom'));
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    fireEvent.click(await loadedSwitch('New checkout in Staging'));

    expect((await screen.findByRole('alert')).textContent).toBe(
      'New checkout could not be changed in Staging.',
    );
    expect(isOn(screen.getByRole('switch', { name: 'New checkout in Staging' }))).toBe(false);
  });

  it('draws page one of the flags and of the environment columns, and reads more of each on scrolling', async () => {
    stubIntersectionObserver();
    const api = new FakeFlagvaneApi().seed(
      fakeProject('web', 'Web app'),
      [
        fakeEnvironment('web', 'staging', 'Staging'),
        fakeEnvironment('web', 'production', 'Production'),
        fakeEnvironment('web', 'qa', 'QA'),
      ],
      [
        fakeFlag('web', 'new-checkout', 'New checkout'),
        fakeFlag('web', 'dark-mode', 'Dark mode'),
        fakeFlag('web', 'beta-banner', 'Beta banner'),
      ],
    );
    api.pageSize = 2;
    const listFlags = vi.spyOn(api, 'listFlags');
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    expect(await screen.findByRole('link', { name: 'New checkout' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Staging' })).toBeTruthy();
    expect(screen.getByRole('columnheader', { name: 'Production' })).toBeTruthy();
    expect(screen.queryByRole('columnheader', { name: 'QA' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Dark mode' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Beta banner' })).toBeNull();
    expect(listFlags).toHaveBeenCalledTimes(1);

    expect(screen.getByText('Flags: 2+')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull();

    await scrollToListEnd();

    expect(await screen.findByRole('columnheader', { name: 'QA' })).toBeTruthy();
    expect(await screen.findByRole('link', { name: 'Beta banner' })).toBeTruthy();
    expect(await loadedSwitch('Beta banner in QA')).toBeTruthy();
    expect(screen.getByText('Flags: 3')).toBeTruthy();
    expect(listFlags).toHaveBeenCalledTimes(2);
  });

  it('re-reads page one of the flags and environments on the poll interval and keeps later pages', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = new FakeFlagvaneApi().seed(
      fakeProject('web', 'Web app'),
      [fakeEnvironment('web', 'staging', 'Staging')],
      [fakeFlag('web', 'new-checkout', 'New checkout'), fakeFlag('web', 'dark-mode', 'Dark mode')],
    );
    api.pageSize = 1;
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);
    expect(await screen.findByRole('link', { name: 'Dark mode' })).toBeTruthy();

    api.flags.set('web/new-checkout', fakeFlag('web', 'new-checkout', 'Checkout v2'));
    api.environments.set('web/staging', fakeEnvironment('web', 'staging', 'Pre-production'));
    await vi.advanceTimersByTimeAsync(DEFAULT_POLL_INTERVAL_MS);

    expect(await screen.findByRole('columnheader', { name: 'Pre-production' })).toBeTruthy();

    expect(await screen.findByRole('link', { name: 'Checkout v2' })).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'New checkout' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Dark mode' })).toBeTruthy();
  });

  it('does not say the project has no flags while pages remain', async () => {
    stubIntersectionObserver();
    const api = seeded();
    vi.spyOn(api, 'listFlags').mockResolvedValueOnce({ items: [], cursor: '0' });
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);
    await waitFor(() => {
      expect(screen.queryByRole('status', { name: 'Loading flags' })).toBeNull();
    });
    expect(screen.queryByText('This project has no flags yet.')).toBeNull();

    await scrollToListEnd();

    expect(await screen.findByRole('link', { name: 'New checkout' })).toBeTruthy();
  });

  it('says when the project has no flags', async () => {
    const api = new FakeFlagvaneApi().seed(fakeProject('web', 'Web app'), [], []);
    renderConsole(api, `/orgs/${FAKE_ORG_ID}/projects/web`);

    const empty = (await screen.findByText('This project has no flags yet.')).closest(
      '.wp-empty-state',
    );
    expect(empty?.textContent).toContain('A flag turns a feature on or off');
    expect(empty?.querySelector('svg')?.getAttribute('data-state')).toBe('on');
    expect(
      screen.getByRole('link', { name: 'Create your first flag' }).getAttribute('href'),
    ).toMatch(/\/projects\/web\/flags\/new$/);
  });
});
