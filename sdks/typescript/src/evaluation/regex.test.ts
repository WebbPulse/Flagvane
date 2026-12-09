/**
 * Tests for the portable regular expression dialect accepted by the `matches` operator.
 */

import { describe, expect, it } from 'vitest';

import { portableSource } from './regex.js';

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
  '(?:a|b)*',
  '(a)(b)',
  '(?=a)a',
  '(?!b)a',
  'a||b',
  'x$|y',
  'caf\u00e9',
  '\ud83d\ude00+',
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
];

describe('portableSource', () => {
  it.each(ACCEPTED)('accepts the portable pattern %j and compiles it', (pattern) => {
    const source = portableSource(pattern);
    expect(source).toBe(pattern);
    expect(() => new RegExp(pattern, 'su')).not.toThrow();
  });

  it.each(REJECTED)('rejects %j, which is outside the dialect', (pattern) => {
    expect(portableSource(pattern)).toBeNull();
  });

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
