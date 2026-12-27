/**
 * The config snapshot: every flag and segment of one project environment, as the SDK receives it.
 *
 * The wire format is specified by `spec/snapshot/schema.json`. Parsing narrows the envelope from
 * `unknown`; each flag and segment is validated by the evaluation engine when it is first
 * evaluated, so one malformed flag yields an `ERROR` result for that flag without discarding the
 * rest of the snapshot.
 *
 * @packageDocumentation
 */

/**
 * The newest snapshot wire format version this SDK reads.
 */
export const SCHEMA_VERSION = 2;

/**
 * The first version this SDK reads; version 2 adds the client snapshot's hashed values.
 */
const OLDEST_SCHEMA_VERSION = 1;

/**
 * A decoded JSON object.
 */
export type ConfigObject = Readonly<Record<string, unknown>>;

/**
 * A parsed config snapshot.
 */
export interface Snapshot {
  /** The environment's config version; it increases with every published change. */
  readonly version: number;
  /** The project key. */
  readonly project: string;
  /** The environment key. */
  readonly environment: string;
  /** Flag configs keyed by flag key, in the shape the engine consumes. */
  readonly flags: Readonly<Record<string, ConfigObject>>;
  /** Segment configs keyed by segment key, in the shape the engine consumes. */
  readonly segments: Readonly<Record<string, ConfigObject>>;
  /** The salt hashed targets and clauses are digested under; `null` before schema version 2. */
  readonly hashSalt: string | null;
}

/**
 * Thrown when a snapshot document is not valid JSON or its envelope is malformed.
 */
export class SnapshotError extends Error {
  /**
   * Creates the error.
   *
   * @param message - What is wrong with the document.
   */
  constructor(message: string) {
    super(message);
    this.name = 'SnapshotError';
  }
}

/**
 * Reports whether a decoded value is a JSON object rather than an array, null or a primitive.
 *
 * @param value - The decoded value.
 * @returns Whether the value is an object.
 */
function isConfigObject(value: unknown): value is ConfigObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Requires a JSON object.
 *
 * @param value - The decoded value.
 * @param where - Where the value sits in the document, for the error message.
 * @returns The object.
 * @throws {@link SnapshotError} When the value is not an object.
 */
function object(value: unknown, where: string): ConfigObject {
  if (!isConfigObject(value)) {
    throw new SnapshotError(`${where} must be a JSON object`);
  }
  return value;
}

/**
 * Reads an object's own member, so inherited names such as `toString` read as absent.
 *
 * @param document - The object.
 * @param name - The member name.
 * @returns The member's value, or `undefined` when absent.
 */
function member(document: ConfigObject, name: string): unknown {
  return Object.hasOwn(document, name) ? document[name] : undefined;
}

/**
 * Requires an object whose members are objects whose `key`, when present, equals their name.
 *
 * @param value - The decoded `flags` or `segments` member.
 * @param where - The member's name, for the error message.
 * @returns The member objects keyed by name.
 * @throws {@link SnapshotError} When the value or one of its members is not an object, or a
 *   `key` disagrees with its member name.
 */
function keyedObjects(value: unknown, where: string): Readonly<Record<string, ConfigObject>> {
  return Object.fromEntries(
    Object.entries(object(value, where)).map(([name, item]): [string, ConfigObject] => {
      const config = object(item, `${where}.${name}`);
      const key = member(config, 'key');
      if (key !== undefined && key !== name) {
        throw new SnapshotError(`${where}.${name}.key must equal its member name`);
      }
      return [name, config];
    }),
  );
}

/**
 * Reads a required non-empty string member.
 *
 * @param document - The snapshot object.
 * @param name - The member name.
 * @returns The string.
 * @throws {@link SnapshotError} When the member is missing, empty or not a string.
 */
function text(document: ConfigObject, name: string): string {
  const value = member(document, name);
  if (typeof value !== 'string' || value === '') {
    throw new SnapshotError(`${name} must be a non-empty string`);
  }
  return value;
}

/**
 * Reads a required non-negative integer member.
 *
 * @param document - The snapshot object.
 * @param name - The member name.
 * @returns The integer.
 * @throws {@link SnapshotError} When the member is missing, negative or not an integer.
 */
function count(document: ConfigObject, name: string): number {
  const value = member(document, name);
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new SnapshotError(`${name} must be a non-negative integer`);
  }
  return value;
}

/**
 * Parses a snapshot document.
 *
 * @param body - The document as served.
 * @returns The snapshot.
 * @throws {@link SnapshotError} When the document is not JSON, its envelope is malformed, or its
 *   `schema_version` is one this SDK does not understand.
 */
export function parseSnapshot(body: string): Snapshot {
  let decoded: unknown;
  try {
    decoded = JSON.parse(body);
  } catch {
    throw new SnapshotError('snapshot is not valid JSON');
  }
  const document = object(decoded, 'snapshot');
  const schemaVersion = count(document, 'schema_version');
  if (schemaVersion < OLDEST_SCHEMA_VERSION || schemaVersion > SCHEMA_VERSION) {
    throw new SnapshotError(
      `unsupported schema_version ${schemaVersion}; this SDK reads ${OLDEST_SCHEMA_VERSION} to ${SCHEMA_VERSION}`,
    );
  }
  return {
    version: count(document, 'version'),
    project: text(document, 'project'),
    environment: text(document, 'environment'),
    flags: keyedObjects(member(document, 'flags'), 'flags'),
    segments: keyedObjects(member(document, 'segments'), 'segments'),
    hashSalt: schemaVersion >= SCHEMA_VERSION ? text(document, 'hash_salt') : null,
  };
}
