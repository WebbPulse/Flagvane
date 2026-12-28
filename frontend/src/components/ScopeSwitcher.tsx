/**
 * The header's organization and project switchers.
 */

import { errorMessage } from '@webbpulse/api-client';
import { Count, useInfiniteList, usePolledQuery } from '@webbpulse/api-client/react';
import { MY_ORGS_PATH, parseOrgSummaries } from '@webbpulse/tenancy';
import { Button, Menu, MenuItem, MenuLabel, MenuSeparator, Skeleton } from '@webbpulse/ui';
import { useLocation, useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { infinitePageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import { orgPath } from '../routes';
import { consoleNavEntries } from './nav/console-nav';
import { orgSwitchPath, projectSwitchPath } from './nav/nav-links';

/** Props of {@link LoadingItem}. */
interface LoadingItemProps {
  /** Names the wait for a screen reader. */
  label: string;
}

/**
 * Renders a menu item that stands in for items still loading.
 *
 * @param props - What is loading.
 * @returns The item, which cannot be chosen.
 */
function LoadingItem({ label }: LoadingItemProps) {
  return (
    <MenuItem disabled>
      <Skeleton className="fv-switcher-skeleton" />
      <span className="wp-sr-only">{label}</span>
    </MenuItem>
  );
}

/** Props of {@link OrgSwitcher}. */
export interface OrgSwitcherProps {
  /** The current org id. */
  org: string;
}

/**
 * Renders a menu button named after the current org that opens any of the
 * signed-in user's orgs at the same org section, or the org list. While the
 * orgs load, a skeleton stands in for the name.
 *
 * @param props - The current org.
 * @returns The switcher.
 */
export function OrgSwitcher({ org }: OrgSwitcherProps) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const orgs = usePolledQuery(
    async ({ signal }) => (await api.http.get(MY_ORGS_PATH, { signal })).data,
    { queryKey: queryKeys.myOrgs(), parse: parseOrgSummaries },
  );
  const orgName = orgs.data?.find((summary) => summary.orgId === org)?.name;
  const { isLoading } = orgs;

  return (
    <Menu
      label="Organizations"
      className="fv-scroll-menu"
      trigger={
        <Button
          variant="ghost"
          size="sm"
          aria-busy={isLoading}
          aria-label={orgName === undefined ? 'Organization' : `Organization: ${orgName}`}
        >
          {isLoading ? <Skeleton className="fv-switcher-skeleton" /> : (orgName ?? 'Organization')}
        </Button>
      }
    >
      <MenuLabel>Organizations</MenuLabel>
      {isLoading ? <LoadingItem label="Loading organizations" /> : null}
      {orgs.data?.map((summary) => (
        <MenuItem
          key={summary.orgId}
          onSelect={() => {
            void navigate(orgSwitchPath(consoleNavEntries(), pathname, summary.orgId));
          }}
        >
          {summary.name}
        </MenuItem>
      ))}
      <MenuSeparator />
      <MenuItem
        onSelect={() => {
          void navigate('/');
        }}
      >
        All organizations
      </MenuItem>
    </Menu>
  );
}

/** Props of {@link ProjectSwitcher}. */
export interface ProjectSwitcherProps {
  /** The current org id. */
  org: string;
  /** The current project key, or undefined outside a project. */
  project: string | undefined;
}

/**
 * Lists the org's projects as menu items under their count, reading further
 * pages as the last one comes into view. Each opens the project at the section
 * open now. It mounts only while the menu is open, so the projects are read on
 * demand, and opening the menu again retries a failed read.
 *
 * @param props - The org.
 * @returns The items.
 */
function ProjectMenuItems({ org }: Pick<ProjectSwitcherProps, 'org'>) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { sentinelRef, ...projects } = useInfiniteList({
    queryKey: queryKeys.projects(org),
    fetchPage: infinitePageFetcher((options) => api.listProjects(org, options)),
  });
  return (
    <>
      <MenuLabel>
        Projects
        {projects.items === null ? null : (
          <>
            : <Count {...projects} />
          </>
        )}
      </MenuLabel>
      {projects.items?.map((project) => (
        <MenuItem
          key={project.key}
          onSelect={() => {
            void navigate(projectSwitchPath(consoleNavEntries(), pathname, org, project.key));
          }}
        >
          {project.name}
        </MenuItem>
      ))}
      {projects.isLoading || projects.isFetchingNext ? (
        <LoadingItem label="Loading projects" />
      ) : null}
      {projects.error === null ? null : (
        <MenuItem disabled>
          {errorMessage(projects.error, 'The projects could not be loaded.')}
        </MenuItem>
      )}
      {projects.hasMore ? <div role="none" ref={sentinelRef} /> : null}
    </>
  );
}

/**
 * Renders a menu button named after the current project that opens another
 * of the org's projects, or the project list.
 *
 * @param props - The org and the current project.
 * @returns The switcher.
 */
export function ProjectSwitcher({ org, project }: ProjectSwitcherProps) {
  const navigate = useNavigate();
  return (
    <Menu
      label="Projects"
      className="fv-scroll-menu"
      trigger={
        <Button
          variant="ghost"
          size="sm"
          aria-label={project === undefined ? 'Choose a project' : `Project: ${project}`}
        >
          {project ?? 'Choose a project'}
        </Button>
      }
    >
      <ProjectMenuItems org={org} />
      <MenuSeparator />
      <MenuItem
        onSelect={() => {
          void navigate(orgPath(org));
        }}
      >
        All projects
      </MenuItem>
    </Menu>
  );
}
