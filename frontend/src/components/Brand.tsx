/**
 * The product's wordmark, its mark and the signal flags that draw a flag's
 * state, kept in one place so a rebrand touches only this file and the theme.
 */

import { useId } from 'react';
import { Link } from 'react-router-dom';

/** The product's name as the console shows it. */
export const PRODUCT_NAME = 'Flagvane';

/** The width of the flag's face inside its outline, in viewBox units. */
const FLAG_FACE_WIDTH = 28;

/** Props of {@link SignalFlag}. */
export interface SignalFlagProps {
  /** The share of traffic the flag is on for, from 0 (off) to 100 (on). */
  rollout: number;
}

/**
 * Draws a flag's state as a signal flag: solid when on, struck through when
 * off, and filled to its share over a hatched face when partly rolled out. It
 * is hidden from assistive technology, so show the state in words beside it.
 *
 * @param props - The rollout; a share outside 0 to 100 is clamped.
 * @returns The signal flag.
 */
export function SignalFlag({ rollout }: SignalFlagProps) {
  const hatch = useId();
  const share = Math.min(100, Math.max(0, rollout));
  const state = share === 0 ? 'off' : share === 100 ? 'on' : 'partial';
  const filled = (FLAG_FACE_WIDTH * share) / 100;
  return (
    <svg width="26" height="17" viewBox="0 0 30 20" aria-hidden="true" data-state={state}>
      <rect x="1" y="1" width={FLAG_FACE_WIDTH} height="18" fill="var(--fv-color-flag-off)" />
      {state === 'partial' ? (
        <>
          <defs>
            <pattern
              id={hatch}
              width="4"
              height="4"
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect
                width="1.4"
                height="4"
                fill="var(--fv-color-flag-outline)"
                opacity="var(--fv-flag-hatch-opacity)"
              />
            </pattern>
          </defs>
          <rect x="1" y="1" width={FLAG_FACE_WIDTH} height="18" fill={`url(#${hatch})`} />
        </>
      ) : null}
      {state === 'off' ? (
        <path d="M2 18 L28 2" stroke="var(--fv-color-flag-outline)" strokeWidth="2" />
      ) : (
        <rect
          data-part="fill"
          x="1"
          y="1"
          width={filled}
          height="18"
          fill={state === 'on' ? 'var(--fv-color-flag-on)' : 'var(--fv-color-flag-partial)'}
        />
      )}
      {state === 'partial' ? (
        <path
          d={`M${String(1 + filled)} 1 V19`}
          stroke="var(--fv-color-flag-outline)"
          strokeWidth="2"
        />
      ) : null}
      <rect
        x="1"
        y="1"
        width={FLAG_FACE_WIDTH}
        height="18"
        fill="none"
        stroke="var(--fv-color-flag-outline)"
        strokeWidth="2"
      />
    </svg>
  );
}

/**
 * Draws the product's mark: a two-colour signal flag on its pole.
 *
 * @returns The mark.
 */
function BrandMark() {
  return (
    <svg className="fv-brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect x="3" y="2" width="3" height="28" fill="var(--fv-color-flag-outline)" />
      <rect
        x="7"
        y="4"
        width="22"
        height="16"
        fill="var(--fv-color-flag-on)"
        stroke="var(--fv-color-flag-outline)"
        strokeWidth="2"
      />
      <path d="M7 20 L29 4 L29 20 Z" fill="var(--fv-color-flag-outline)" />
    </svg>
  );
}

/**
 * Renders the product's mark and wordmark as a link to the console's home.
 *
 * @returns The brand link.
 */
export function Brand() {
  return (
    <Link to="/" className="fv-brand-link">
      <BrandMark />
      {PRODUCT_NAME}
    </Link>
  );
}
