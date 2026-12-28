/**
 * The SDK keys of a project's environments: create, list and revoke them.
 */

import { errorMessage } from '@webbpulse/api-client';
import { EmptyState, Field, LoadError, Select, SkeletonRows } from '@webbpulse/ui';
import { Link, useSearchParams } from 'react-router-dom';

import { useOrgPermission } from '../../api/org-permission';
import { PageHeader } from '../../components/PageHeader';
import { environmentsPath, useRouteParam } from '../../routes';
import { SdkKeyList } from './SdkKeyList';
import { SdkKeyMintDialog } from './SdkKeyMintDialog';
import { useLiveEnvironments } from './use-live-environments';

/** The query parameter naming the environment whose keys are listed. */
const ENVIRONMENT_PARAM = 'environment';

/**
 * Renders the keys of one environment, picked from the project's live ones and
 * kept in the URL. Without a pick it is the first environment.
 *
 * @returns The page.
 */
export function SdkKeysPage() {
  const org = useRouteParam('org');
  const project = useRouteParam('project');
  const canWrite = useOrgPermission(org, 'data:write');
  const [params, setParams] = useSearchParams();
  const { environments, error, retry } = useLiveEnvironments(org, project);
  const picked = params.get(ENVIRONMENT_PARAM);
  const environment = environments?.find(({ key }) => key === picked) ?? environments?.[0];

  /**
   * Lists another environment's keys.
   *
   * @param key - The environment's key.
   */
  const pick = (key: string) => {
    setParams({ [ENVIRONMENT_PARAM]: key }, { replace: true });
  };

  return (
    <section className="fv-sdk-keys">
      <PageHeader
        title="SDK keys"
        description={
          <>
            Project <code>{project}</code>
          </>
        }
        actions={
          <SdkKeyMintDialog
            key={`${org}/${project}`}
            org={org}
            project={project}
            offered={canWrite === true && environment !== undefined}
            environments={environments ?? []}
            environment={environment?.key ?? ''}
            onCreated={pick}
          />
        }
        toolbar={
          environments !== null && environment !== undefined ? (
            <Field label="Environment" className="fv-environment-picker">
              {(control) => (
                <Select
                  {...control}
                  value={environment.key}
                  onValueChange={pick}
                  options={environments.map(({ key, name }) => ({ value: key, label: name }))}
                />
              )}
            </Field>
          ) : undefined
        }
      />
      {canWrite === false ? (
        <p className="fv-meta">Your role can view SDK keys but not change them.</p>
      ) : null}
      {environments === null && error === null ? (
        <SkeletonRows label="Loading environments" />
      ) : null}
      {environments === null && error !== null ? (
        <LoadError
          message={errorMessage(error, 'The environments could not be loaded.')}
          onRetry={retry}
        />
      ) : null}
      {environments?.length === 0 ? (
        <EmptyState
          title="This project has no live environments."
          message="An SDK key belongs to an environment, so the project needs one first."
          action={<Link to={environmentsPath(org, project)}>Go to environments</Link>}
        />
      ) : null}
      {environment === undefined ? null : (
        <SdkKeyList
          key={environment.key}
          org={org}
          project={project}
          environment={environment}
          canWrite={canWrite === true}
        />
      )}
    </section>
  );
}
