/**
 * A project's flags, with a switch per environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { DEFAULT_POLL_INTERVAL_MS, usePagedList } from '@webbpulse/api-client/react';
import { Button, Spinner, Table, type TableColumn } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { pageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Environment, Flag } from '../api/schemas';
import { flagPath, newFlagPath, orgPath, useRouteParam } from '../routes';
import { ErrorList } from './ErrorList';
import { FlagToggle } from './FlagToggle';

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
 * Renders the project's flags as a table, a page of rows at a time, with one
 * switch column per environment, also read a page at a time. Page one of each
 * is kept fresh.
 *
 * @returns The page.
 */
export function FlagList() {
  const api = useFlagvaneApi();
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const environments = usePagedList<Environment>({
    queryKey: queryKeys.environments(org, project),
    fetchPage: pageFetcher((options) => api.listEnvironments(org, project, options)),
    refetchInterval: DEFAULT_POLL_INTERVAL_MS,
    getKey: (environment) => environment.key,
  });
  const flags = usePagedList<Flag>({
    queryKey: queryKeys.flags(org, project),
    fetchPage: pageFetcher((options) => api.listFlags(org, project, options)),
    refetchInterval: DEFAULT_POLL_INTERVAL_MS,
    getKey: (flag) => flag.key,
  });
  const errors = [
    environments.error === null
      ? null
      : errorMessage(environments.error, 'The environments could not be loaded.'),
    flags.error === null ? null : errorMessage(flags.error, 'The flags could not be loaded.'),
  ].filter((message) => message !== null);

  return (
    <section>
      <nav aria-label="Breadcrumb">
        <Link to={orgPath(org)}>Projects</Link>
      </nav>
      <h2>Flags in {project}</h2>
      <Button asChild>
        <Link to={newFlagPath(org, project)}>New flag</Link>
      </Button>
      <ErrorList messages={errors} />
      {environments.isLoading || flags.isLoading ? <Spinner label="Loading flags" /> : null}
      {flags.items?.length === 0 ? <p>This project has no flags yet.</p> : null}
      {environments.items !== null && flags.items !== null && flags.items.length > 0 ? (
        <Table
          label={`Flags in ${project}`}
          rows={flags.items}
          rowKey={(flag) => flag.key}
          columns={flagColumns(org, project, environments.items)}
        />
      ) : null}
      {environments.hasMore ? (
        <Button
          type="button"
          loading={environments.isFetchingNext}
          onClick={environments.fetchNext}
        >
          Load more environments
        </Button>
      ) : null}
      {flags.hasMore ? (
        <Button type="button" loading={flags.isFetchingNext} onClick={flags.fetchNext}>
          Load more flags
        </Button>
      ) : null}
    </section>
  );
}
