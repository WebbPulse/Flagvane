/**
 * A synchronous SHA-1 over the UTF-8 encoding of a string, for bucketing in any JavaScript
 * runtime without an async crypto API.
 *
 * @packageDocumentation
 */

const REPLACEMENT_CHARACTER = 0xfffd;
const BLOCK_BYTES = 64;
const LENGTH_BYTES = 8;
const SCHEDULE_WORDS = 80;

/**
 * Encodes a string as UTF-8, replacing lone surrogates with U+FFFD as `TextEncoder` does.
 *
 * @param text - The string to encode.
 * @returns The UTF-8 bytes.
 */
export function utf8Encode(text: string): number[] {
  const bytes: number[] = [];
  for (const character of text) {
    let point = character.codePointAt(0) ?? REPLACEMENT_CHARACTER;
    if (point >= 0xd800 && point <= 0xdfff) {
      point = REPLACEMENT_CHARACTER;
    }
    if (point < 0x80) {
      bytes.push(point);
    } else if (point < 0x800) {
      bytes.push(0xc0 | (point >> 6), 0x80 | (point & 0x3f));
    } else if (point < 0x10000) {
      bytes.push(0xe0 | (point >> 12), 0x80 | ((point >> 6) & 0x3f), 0x80 | (point & 0x3f));
    } else {
      bytes.push(
        0xf0 | (point >> 18),
        0x80 | ((point >> 12) & 0x3f),
        0x80 | ((point >> 6) & 0x3f),
        0x80 | (point & 0x3f),
      );
    }
  }
  return bytes;
}

/**
 * Pads a message as SHA-1 requires: a one bit, zeros, then the 64-bit big-endian bit length.
 *
 * @param message - The message bytes.
 * @returns The padded bytes, a whole number of 64-byte blocks.
 */
function pad(message: readonly number[]): Uint8Array {
  const total = Math.ceil((message.length + 1 + LENGTH_BYTES) / BLOCK_BYTES) * BLOCK_BYTES;
  const padded = new Uint8Array(total);
  padded.set(message);
  padded[message.length] = 0x80;
  const view = new DataView(padded.buffer);
  const bitLength = message.length * 8;
  view.setUint32(total - LENGTH_BYTES, Math.floor(bitLength / 0x100000000));
  view.setUint32(total - 4, bitLength >>> 0);
  return padded;
}

/**
 * Rotates a 32-bit word left.
 *
 * @param word - The word.
 * @param count - The number of bits to rotate by.
 * @returns The rotated word.
 */
function rotl(word: number, count: number): number {
  return (word << count) | (word >>> (32 - count));
}

/**
 * Computes the SHA-1 digest of a string's UTF-8 encoding.
 *
 * @param text - The string to hash.
 * @returns The digest as 40 lowercase hexadecimal digits.
 */
export function sha1Hex(text: string): string {
  const padded = pad(utf8Encode(text));
  const view = new DataView(padded.buffer);
  const state: [number, number, number, number, number] = [
    0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0,
  ];
  const schedule = new Uint32Array(SCHEDULE_WORDS);
  for (let offset = 0; offset < padded.length; offset += BLOCK_BYTES) {
    for (let index = 0; index < 16; index += 1) {
      schedule[index] = view.getUint32(offset + index * 4);
    }
    for (let index = 16; index < SCHEDULE_WORDS; index += 1) {
      schedule[index] = rotl(
        schedule[index - 3]! ^ schedule[index - 8]! ^ schedule[index - 14]! ^ schedule[index - 16]!,
        1,
      );
    }
    let [a, b, c, d, e] = state;
    for (let index = 0; index < SCHEDULE_WORDS; index += 1) {
      let mixed: number;
      let constant: number;
      if (index < 20) {
        mixed = (b & c) | (~b & d);
        constant = 0x5a827999;
      } else if (index < 40) {
        mixed = b ^ c ^ d;
        constant = 0x6ed9eba1;
      } else if (index < 60) {
        mixed = (b & c) | (b & d) | (c & d);
        constant = 0x8f1bbcdc;
      } else {
        mixed = b ^ c ^ d;
        constant = 0xca62c1d6;
      }
      const next = (rotl(a, 5) + mixed + e + constant + schedule[index]!) | 0;
      e = d;
      d = c;
      c = rotl(b, 30);
      b = a;
      a = next;
    }
    state[0] = (state[0] + a) | 0;
    state[1] = (state[1] + b) | 0;
    state[2] = (state[2] + c) | 0;
    state[3] = (state[3] + d) | 0;
    state[4] = (state[4] + e) | 0;
  }
  return state.map((word) => (word >>> 0).toString(16).padStart(8, '0')).join('');
}
