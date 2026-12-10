/**
 * The landing page: choose the org whose projects to manage.
 */

import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { orgPath } from '../routes';

/**
 * Renders a form taking an org id and opens that org's projects.
 *
 * @returns The page.
 */
export function OrgPicker() {
  const navigate = useNavigate();
  const [org, setOrg] = useState('');

  /**
   * Opens the entered org.
   *
   * @param event - The form submission.
   */
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = org.trim();
    if (trimmed !== '') {
      void navigate(orgPath(trimmed));
    }
  };

  return (
    <section>
      <h2>Choose an organization</h2>
      <form onSubmit={submit}>
        <label>
          Organization ID
          <input
            name="org"
            required
            value={org}
            onChange={(event) => {
              setOrg(event.target.value);
            }}
          />
        </label>
        <button type="submit">Open</button>
      </form>
    </section>
  );
}
