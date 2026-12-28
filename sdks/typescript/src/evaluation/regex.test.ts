/**
 * Tests for the portable regular expression dialect accepted by the `matches` operator.
 */

import { describe, expect, it } from 'vitest';

import { evaluate } from './index.js';
import { MAX_PATTERN_LENGTH, portableSource } from './regex.js';

const ACCEPTED: readonly string[] = [
  '',
  '^user-[0-9]+$',
  'a.b',
  '\\d+\\D\\w\\W\\b\\B',
  '\\n\\r\\t\\f\\v',
  '\\x41\u00e9',
  '\\^\\$\\\\\\.\\*\\+\\?\\(\\)\\[\\]\\{\\}\\|\\/',
  '[a-z-]',
  '[-a]',
  '[a\\-z]',
  '[^\\]]',
  '[\\d_]',
  '[\\x41-\\x5a]',
  '[$^{}()|.*+?]',
  'a{2}',
  'a{2,}',
  'a{2,3}?',
  'a*?b+?c??',
  '(?:a|b)?',
  '(a+)?',
  '(a+){0,1}',
  '(a*){1}',
  '(ab){3}',
  '(?:ab)+',
  '(a)(b)',
  '(?=a)a',
  '(?!b)a',
  'a||b',
  'x$|y',
  'caf\u00e9',
  '\ud83d\ude00+',
  'x'.repeat(MAX_PATTERN_LENGTH),
];

const CATASTROPHIC: readonly string[] = [
  '^(a+)+$',
  '(a|a)*$',
  '(a*)*$',
  '(a{1000}){1000}',
  '(?:a|b)*',
  '(a+)*',
  '(a+){2}',
  '(a+){1,}',
  '(a?){2,3}',
  '((a+)?)+',
  '((a)+)+',
  '(?:(?:a|b)c)+',
  '(?=a)(a+)+',
  '(?:a[a-z]+)*',
  '(?:-+a)*',
  '(?:-+a+)*',
  '(?:-?a+)*',
  '(?:-a+b)*',
  '(?:-a+|b)*',
  '(?:-a+(?=b))*',
  '(?:-a*a*)*',
  '(?:(?:-a+)*)*',
  '(?:-(?:a|b)+)*',
  'x(?:-a*)*(?:-a*)*b',
];

const ADJACENT: readonly string[] = [
  'ba*a*c',
  'x?a*a*a*b',
  'x\\w*\\w*\\w*[^\\w!]',
  'ba*b?a*c',
  '(a*|b)a*c',
  'a{1,}a{2,}',
  'ba*aa*aa*aa*c',
  'a{0,99}a{0,99}a{0,99}$',
  'foo.*bar.*baz',
  '.*x.*x.*y',
  '^.*a.*b.*c.*d$',
  `${'a?'.repeat(12)}b`,
  `${'(?:a|a)'.repeat(12)}b`,
  `ba*${'a'.repeat(17)}b`,
  '(?=.*b)'.repeat(9),
  `b.*ab${'a{0,2}'.repeat(6)}b`,
  `${'a?'.repeat(11)}b\\w+c`,
  '(?:a(?=a))*',
  'xa*b*c*d*e*f*g*h*i*x',
  '^[a-z-]+(?:-[a-z]+)*$',
  '(?:a|a)(?:-a*)*b',
  'x?(?:-[a-z]*)+[a-z](?:-[a-z]*)*b',
  '[ab][a-z]*[a-z-]{15}(?:-a*)*c',
];

const SAFE: readonly string[] = [
  '.*foo.*',
  '^.*foo.*$',
  '^.*foo',
  'foo.*$',
  '^.*@.*$',
  '^.+@.+$',
  '.+foo.+',
  '.*foo.*|.*bar.*',
  '^.*(foo|bar).*$',
  '^.*foo.*bar$',
  '^(.*foo.*)$',
  '^[^@]+@[^@]+\\.[^@]+$',
  '[^@]+@[^@]+\\.[^@]+',
  '^[a-z0-9]+[a-z0-9-]*$',
  '^\\d+\\.?\\d*$',
  '\\w*foo\\w*',
  '^(?=.*[a-z])(?=.*\\d).*$',
  'a*a*$',
  'a|.*b.*$',
  '^.*?foo.*?$',
  '.*^foo',
  '^[a-z0-9]+(?:-[a-z0-9]+)*$',
  '^[a-z0-9]+(-[a-z0-9]+)*$',
  '[a-z0-9]+(?:-[a-z0-9]+)*',
  '^\\d+(?:\\.\\d+){1,3}$',
  '(?:-a*)*b',
  '^[a-z]+(?:\\.[a-z]+)*@[a-z]+(?:\\.[a-z]+)+$',
];

const UNITS: readonly string[] = ['a', '1', '@', '.', 'fo', 'foo', 'a@', 'a@a.', 'foo\n'];

const SUBJECTS: readonly string[] = [
  '',
  'foo',
  'a foo b',
  'foo\nbar',
  'xfoo bar',
  '@',
  'a@b',
  'a@b.c',
  'a.b@c',
  'a.b@c.d.e',
  'a@@b.c',
  '12.5',
  '12.5.1',
  'ab-1',
  '-ab',
  'aaa',
  'ab-1-c',
  'ab--c',
  'ab-',
  '1.2.3.4.5',
];

const BOUNDED: readonly string[] = [
  'a*b',
  `a*${'a'.repeat(8)}b`,
  'a*a{1,3}b',
  'a{0,10}a{0,10}b',
  `${'a?'.repeat(8)}b`,
  `${'(?:a|aa)'.repeat(8)}b`,
  `^${'(?=.*b)'.repeat(8)}`,
  '(?=.*b)'.repeat(2),
  `${'a{0,10}'.repeat(3)}b`,
  'a\\w*\\w{3}-',
  'a.*..b',
  `a${'(?=.)'.repeat(4)}.*[^b]c`,
];

const OVER_BUDGET: readonly string[] = [
  '(?=.*b)'.repeat(3),
  '\\d\\w*\\d{4}-',
  'a.*[^b]{2}c',
  `a${'(?=.)'.repeat(5)}.*[^b]c`,
  '[ab].*....c',
];

const REJECTED: readonly string[] = [
  '(?P<tier>pro)',
  '(?<tier>pro)',
  '(?i)pro',
  '(?<=p)ro',
  '(?<!p)ro',
  '(?#note)',
  '(?>a)',
  '(?(1)a)',
  '(p)\\1',
  '\\k<tier>',
  '\\-',
  '\\a',
  '\\A',
  '\\Z',
  '\\z',
  '\\s',
  '\\S',
  '\\0',
  '\\c1',
  '\\p{L}',
  '\\u{70}',
  '\\ud800',
  '\\x4',
  '\\u12',
  '\\',
  'a{,2}',
  'a{3,2}',
  'a{1001}',
  'a{2,1001}',
  'a{',
  'a{x}',
  '{2}',
  '*',
  'a**',
  'a*+',
  '^*',
  '\\b+',
  '(?=a)*',
  '(',
  'a)',
  ']',
  '}',
  '[]',
  '[^]',
  '[a',
  '[a-c-e]',
  '[a-]b-c]',
  '[\\d-z]',
  '[z-a]',
  '[[a]',
  '[a&&b]',
  '[a||b]',
  '[a~~b]',
  '[a--b]',
  '[\\s]',
  '[\\b]',
  '[\\q]',
  'x\ud800',
  'x'.repeat(MAX_PATTERN_LENGTH + 1),
];

describe('portableSource', () => {
  it.each(ACCEPTED)('accepts the portable pattern %j and compiles it', (pattern) => {
    const source = portableSource(pattern);
    expect(source).not.toBeNull();
    expect(() => new RegExp(source ?? '', 'su')).not.toThrow();
  });

  it.each(REJECTED)('rejects %j, which is outside the dialect', (pattern) => {
    expect(portableSource(pattern)).toBeNull();
  });

  it.each(CATASTROPHIC)('rejects %j, which can backtrack catastrophically', (pattern) => {
    expect(portableSource(pattern)).toBeNull();
  });

  it.each(ADJACENT)('rejects %j, which gives a search too many overlapping paths', (pattern) => {
    expect(portableSource(pattern)).toBeNull();
  });

  it.each(OVER_BUDGET)('rejects %j, which is over the work budget', (pattern) => {
    expect(portableSource(pattern)).toBeNull();
  });

  it('does not charge a part repeated zero times as an atom', () => {
    expect(portableSource('a.*..\\d\\db')).toBeNull();
    expect(portableSource('a.*.{0}.\\d\\db')).not.toBeNull();
  });

  it.each(BOUNDED)('accepts %j and fails to find it in 1 KiB in under 100 ms', (pattern) => {
    const source = portableSource(pattern);
    expect(source).not.toBeNull();
    const compiled = new RegExp(source ?? '', 'su');
    const started = performance.now();
    expect(compiled.test('a'.repeat(1024))).toBe(false);
    expect(performance.now() - started).toBeLessThan(100);
  });

  it.each(SAFE)('accepts the common shape %j, found exactly where it always was', (pattern) => {
    const source = portableSource(pattern);
    expect(source).not.toBeNull();
    const compiled = new RegExp(source ?? '', 'su');
    const written = new RegExp(pattern, 'su');
    for (const subject of SUBJECTS) {
      expect(compiled.test(subject), subject).toBe(written.test(subject));
    }
  });

  it.each(SAFE)('searches 1 KiB for the common shape %j in under 100 ms', (pattern) => {
    const source = portableSource(pattern);
    expect(source).not.toBeNull();
    const compiled = new RegExp(source ?? '', 'su');
    for (const unit of [...UNITS, '-', '-a', 'a-', '-aaaaaaa', '1.']) {
      const subject = `${unit.repeat(1024).slice(0, 1023)}!`;
      const started = performance.now();
      compiled.test(subject);
      expect(performance.now() - started, unit).toBeLessThan(100);
    }
  });

  it('refuses ba*a*a*c against 1 KiB in under 100 ms', () => {
    const flag = {
      key: 'flag',
      on: true,
      salt: 'salt',
      variations: [false, true],
      off_variation: 0,
      fallthrough: { variation: 0 },
      rules: [
        {
          id: 'rule',
          clauses: [{ attribute: 'attr', op: 'matches', values: ['ba*a*a*c'] }],
          variation: 1,
        },
      ],
    };
    const attributes = { attr: 'a'.repeat(1024) };
    const started = performance.now();
    const result = evaluate(flag, { kind: 'user', targetingKey: 'user-1', attributes }, {}, {});
    expect(performance.now() - started).toBeLessThan(100);
    expect(result).toMatchObject({
      reason: 'ERROR',
      error_code: 'MALFORMED_FLAG',
      error_message:
        'matches pattern "ba*a*a*c" is outside the portable dialect or too slow to search',
    });
  });

  it.each(['^(a+)+$', '(a|a)*$', '(a*)*$', '^(a+)?(a+)?$', '^(?:ab)+$'])(
    'refuses %j or searches a long adversarial input with it in under 100 ms',
    (pattern) => {
      const source = portableSource(pattern);
      if (source === null) {
        return;
      }
      const compiled = new RegExp(source, 'su');
      const started = performance.now();
      compiled.test(`${'a'.repeat(1024)}b`);
      expect(performance.now() - started).toBeLessThan(100);
    },
  );

  it.each([
    ['^user-[0-9]+$', 'user-42\n', false],
    ['^\\d+$', '\u0663', false],
    ['^\\w+$', '\u00e9', false],
    ['caf\\b', 'caf\u00e9', true],
    ['^a.b$', 'a\nb', true],
  ])('searches %j in %j with portable semantics', (pattern, subject, found) => {
    const source = portableSource(pattern);
    expect(source).not.toBeNull();
    expect(new RegExp(source ?? '', 'su').test(subject)).toBe(found);
  });
});
