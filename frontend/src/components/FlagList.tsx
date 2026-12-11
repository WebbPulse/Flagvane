/**
 * A project's flags, with a switch per environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Button, Spinner, Table, type TableColumn } from '@webbpulse/ui';
import { Link } from 'react-router-dom';
import { z } from 'zod';

import { useFlagvaneApi } from '../api/context';
import { listAll, type FlagvaneApi } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import { environmentSchema, flagSchema, type Environment, type Flag } from '../api/schemas';
import { flagPath, newFlagPath, orgPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';
import { FlagToggle } from './FlagToggle';

/**
 * What the flag list reads in one query: the project's live environments, the
 * list's columns, and its live flags, the list's rows.
 */
const flagListSchema = z.object({
  environments: z.array(environmentSchema),
  flags: z.array(flagSchema),
});

/** What the flag list reads in one query. */
type FlagListData = z.infer<typeof flagListSchema>;

/**
 * Builds the table's columns: the flag, its kind, then one switch per
 * environment.
 *
 * @param org - The org id.
 * @param project - The project key.
 * @param environments - The project's live environments.
 * @returns The columns.
 */
function flagColumns(
  org: string,
  project: string,
  environments: readonly Environment[],
): TableColumn<Flag>[] {
  return [
    {
      key: 'flag',
      header: 'Flag',
      cell: (flag) => <Link to={flagPath(org, project, flag.key)}>{flag.name}</Link>,
    },
    { key: 'kind', header: 'Kind', cell: (flag) => flag.kind },
    ...environments.map((environment): TableColumn<Flag> => ({
      key: `environment:${environment.key}`,
      header: environment.name,
      cell: (flag) => (
        <FlagToggle
          org={org}
          project={project}
          flag={flag.key}
          flagName={flag.name}
          environment={environment.key}
          environmentName={environment.name}
        />
      ),
    })),
  ];
}

/**
 * Reads every live environment and flag of a project.
 *
 * @param api - The management API.
 * @param org - The org id.
 * @param project - The project key.
 * @param signal - Aborts the reads.
 * @returns The environments and flags.
 */
async function loadFlagList(
  api: FlagvaneApi,
  org: string,
  project: string,
  signal: AbortSignal,
): Promise<FlagListData> {
  const [environments, flags] = await Promise.all([
    listAll((cursor) =>
      api.listEnvironments(org, project, cursor === undefined ? { signal } : { cursor, signal }),
    ),
    listAll((cursor) =>
      api.listFlags(org, project, cursor === undefined ? { signal } : { cursor, signal }),
    ),
  ]);
  return { environments, flags };
}

/**
 * Renders the project's flags as a table, one switch column per environment.
 *
 * @returns The page.
 */
export function FlagList() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const list = usePolledQuery(({ signal }) => loadFlagList(api, org, project, signal), {
    queryKey: queryKeys.flags(org, project),
    parse: flagListSchema,
  });

  return (
    <section>
      <nav aria-label="Breadcrumb">
        <Link to={orgPath(org)}>Projects</Link>
      </nav>
      <h2>Flags in {project}</h2>
      <Button asChild>
        <Link to={newFlagPath(org, project)}>New flag</Link>
      </Button>
      <ErrorList
        messages={
          list.error === null ? [] : [errorMessage(list.error, 'The flags could not be loaded.')]
        }
      />
      {list.isLoading ? <Spinner label="Loading flags" /> : null}
      {list.data !== null && list.data.flags.length === 0 ? (
        <p>This project has no flags yet.</p>
      ) : null}
      {list.data !== null && list.data.flags.length > 0 ? (
        <Table
          label={`Flags in ${project}`}
          rows={list.data.flags}
          rowKey={(flag) => flag.key}
          columns={flagColumns(org, project, list.data.environments)}
        />
      ) : null}
    </section>
  );
}
