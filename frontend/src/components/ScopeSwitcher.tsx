/**
 * The header's organization and project switchers.
 */

import { usePagedList, usePolledQuery } from '@webbpulse/api-client/react';
import { MY_ORGS_PATH, parseOrgSummaries } from '@webbpulse/tenancy';
import { Button, Menu, MenuItem, MenuLabel, MenuSeparator } from '@webbpulse/ui';
import { useNavigate } from 'react-router-dom';

import { useFlagvaneApi } from '../api/context';
import { pageFetcher } from '../api/flagvane';
import { queryKeys } from '../api/query-keys';
import type { Project } from '../api/schemas';
import { orgPath, projectPath } from '../routes';

/** Props of {@link OrgSwitcher}. */
export interface OrgSwitcherProps {
  /** The current org id. */
  org: string;
}

/**
 * Renders a menu button named after the current org that opens any of the
 * signed-in user's orgs, or the org list.
 *
 * @param props - The current org.
 * @returns The switcher.
 */
export function OrgSwitcher({ org }: OrgSwitcherProps) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const orgs = usePolledQuery(
    async ({ signal }) => (await api.http.get(MY_ORGS_PATH, { signal })).data,
    { queryKey: queryKeys.myOrgs(), parse: parseOrgSummaries },
  );
  const orgName = orgs.data?.find((summary) => summary.orgId === org)?.name ?? 'Organization';

  return (
    <Menu
      label="Organizations"
      trigger={
        <Button variant="ghost" size="sm" aria-label={`Organization: ${orgName}`}>
          {orgName}
        </Button>
      }
    >
      <MenuLabel>Organizations</MenuLabel>
      {orgs.data?.map((summary) => (
        <MenuItem
          key={summary.orgId}
          onSelect={() => {
            void navigate(orgPath(summary.orgId));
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
 * Lists the org's first page of projects as menu items. It mounts only while
 * the menu is open, so the projects are read on demand.
 *
 * @param props - The org.
 * @returns The items.
 */
function ProjectMenuItems({ org }: Pick<ProjectSwitcherProps, 'org'>) {
  const api = useFlagvaneApi();
  const navigate = useNavigate();
  const projects = usePagedList<Project>({
    queryKey: queryKeys.projects(org),
    fetchPage: pageFetcher((options) => api.listProjects(org, options)),
    getKey: (project) => project.key,
  });
  return (
    <>
      {projects.items?.map((project) => (
        <MenuItem
          key={project.key}
          onSelect={() => {
            void navigate(projectPath(org, project.key));
          }}
        >
          {project.name}
        </MenuItem>
      ))}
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
      <MenuLabel>Projects</MenuLabel>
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
