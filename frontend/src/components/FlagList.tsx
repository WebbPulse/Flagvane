/**
 * A project's flags, with a switch per environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { listAll, type FlagvaneApi } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Environment, Flag } from '../api/schemas';
import { flagPath, newFlagPath, orgPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';
import { FlagToggle } from './FlagToggle';

/** What the flag list reads in one query. */
interface FlagListData {
  /** The project's live environments, the list's columns. */
  environments: Environment[];
  /** The project's live flags, the list's rows. */
  flags: Flag[];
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
  });

  return (
    <section>
      <nav aria-label="Breadcrumb">
        <Link to={orgPath(org)}>Projects</Link>
      </nav>
      <h2>Flags in {project}</h2>
      <Link to={newFlagPath(org, project)}>New flag</Link>
      <ErrorList
        messages={
          list.error === null ? [] : [errorMessage(list.error, 'The flags could not be loaded.')]
        }
      />
      {list.isLoading ? <p>Loading flags…</p> : null}
      {list.data !== null && list.data.flags.length === 0 ? (
        <p>This project has no flags yet.</p>
      ) : null}
      {list.data !== null && list.data.flags.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th scope="col">Flag</th>
              <th scope="col">Kind</th>
              {list.data.environments.map((environment) => (
                <th scope="col" key={environment.key}>
                  {environment.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {list.data.flags.map((flag) => (
              <tr key={flag.key}>
                <th scope="row">
                  <Link to={flagPath(org, project, flag.key)}>{flag.name}</Link>
                </th>
                <td>{flag.kind}</td>
                {list.data?.environments.map((environment) => (
                  <td key={environment.key}>
                    <FlagToggle
                      org={org}
                      project={project}
                      flag={flag.key}
                      flagName={flag.name}
                      environment={environment.key}
                      environmentName={environment.name}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  );
}
