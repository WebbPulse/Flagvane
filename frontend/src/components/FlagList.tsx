/**
 * A project's flags, with a switch per environment.
 */

import { errorMessage } from '@webbpulse/api-client';
import { DEFAULT_POLL_INTERVAL_MS, usePagedList } from '@webbpulse/api-client/react';
import { Button, EmptyState, Spinner, Table, type TableColumn } from '@webbpulse/ui';
import { Link } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { pageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Environment, Flag } from '../api/schemas';
import { flagPath, flagTargetingPath, newFlagPath, useRouteParam } from '../routes';
import { ProductionPennant, RaisedFlag } from './Brand';
import { isProductionEnvironment } from './environments';
import { ErrorList } from './ErrorList';
import { formatFlagKind } from './flag-kind';
import { FlagToggle } from './FlagToggle';
import { PageHeader } from './PageHeader';

/** Props of {@link EnvironmentName}. */
interface EnvironmentNameProps {
  /** The environment. */
  environment: Environment;
}

/**
 * Renders an environment's name. Production gets a red pennant and a note that
 * its switches ask before changing.
 *
 * @param props - The environment.
 * @returns The name.
 */
function EnvironmentName({ environment }: EnvironmentNameProps) {
  if (!isProductionEnvironment(environment)) {
    return <span className="fv-env-header">{environment.name}</span>;
  }
  return (
    <span className="fv-env-header">
      <span className="fv-env-production">
        <ProductionPennant />
        {environment.name}
      </span>
      <span className="fv-env-note" aria-hidden="true">
        Confirms each change
      </span>
    </span>
  );
}

/**
 * Builds the table's columns: the flag with its key, its kind, then one
 * switch and a targeting link per environment. Each switch cell repeats the environment's name for
 * narrow screens, where the column headers are hidden.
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
      cell: (flag) => (
        <span className="fv-flag-name">
          <Link to={flagPath(org, project, flag.key)}>{flag.name}</Link>
          <code className="fv-flag-key">{flag.key}</code>
        </span>
      ),
    },
    { key: 'kind', header: 'Kind', cell: (flag) => formatFlagKind(flag.kind) },
    ...environments.map((environment): TableColumn<Flag> => {
      const production = isProductionEnvironment(environment);
      return {
        key: `environment:${environment.key}`,
        header: <EnvironmentName environment={environment} />,
        cell: (flag) => (
          <span className={production ? 'fv-env-cell fv-toggle--production' : 'fv-env-cell'}>
            <span className="fv-env-cell-label" aria-hidden="true">
              <EnvironmentName environment={environment} />
            </span>
            <FlagToggle
              org={org}
              project={project}
              flag={flag}
              environment={environment.key}
              environmentName={environment.name}
              production={production}
            />
            <Link
              to={flagTargetingPath(org, project, flag.key, environment.key)}
              aria-label={`Targeting of ${flag.name} in ${environment.name}`}
            >
              Targeting
            </Link>
          </span>
        ),
      };
    }),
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
    <section className="fv-flags">
      <PageHeader
        title="Flags"
        description={
          <>
            Project <code>{project}</code>
          </>
        }
        actions={
          <Button asChild>
            <Link to={newFlagPath(org, project)}>New flag</Link>
          </Button>
        }
      />
      <ErrorList messages={errors} />
      {environments.isLoading || flags.isLoading ? <Spinner label="Loading flags" /> : null}
      {flags.items?.length === 0 ? (
        <EmptyState
          size="lg"
          icon={<RaisedFlag />}
          title="This project has no flags yet."
          message="A flag turns a feature on or off in each environment, without a deploy."
          action={
            <Button asChild>
              <Link to={newFlagPath(org, project)}>Create your first flag</Link>
            </Button>
          }
        />
      ) : null}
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
