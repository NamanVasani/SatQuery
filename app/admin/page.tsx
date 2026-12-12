"use client";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { API_URL, apiError, apiFetch } from "@/lib/api";
import SatelliteKeyCard from "@/components/satellite-key-card";
import ImageryProvidersCard from "@/components/imagery-providers-card";

type Row = { id: number; email: string; is_admin: boolean; created_at: string; reports: number };

export default function AdminPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Row[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    const response = await apiFetch(`${API_URL}/api/admin/users`);
    const payload = await response.json().catch(() => null);
    if (!response.ok) throw new Error(apiError(payload, "Users could not be loaded."));
    setRows(payload as Row[]);
  }, []);
  useEffect(() => {
    if (!user?.is_admin) return;
    let active = true;
    apiFetch(`${API_URL}/api/admin/users`)
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!active) return;
        if (response.ok) setRows(payload as Row[]);
        else setError(apiError(payload, "Users could not be loaded."));
      })
      .catch(() => active && setError("Users could not be loaded."));
    return () => {
      active = false;
    };
  }, [user]);
  if (!user?.is_admin)
    return (
      <section className="module-page">
        <header className="page-heading">
          <p>Admin</p>
          <h1>Admin</h1>
          <span>Only the admin account can open this page.</span>
        </header>
      </section>
    );
  return (
    <section className="module-page admin-page">
      <header className="page-heading">
        <p>Admin</p>
        <h1>Admin</h1>
        <span>Satellite key, imagery providers and user accounts.</span>
      </header>
      <SatelliteKeyCard />
      <ImageryProvidersCard />
      <section className="module-card" aria-labelledby="users-title">
        <h2 id="users-title">Users</h2>
        <p>Everyone with an account and how many reports they have saved.</p>
        {error && (
          <p className="api-error" role="alert">
            {error}
          </p>
        )}
        <table className="admin-table">
          <thead>
            <tr>
              <th>Email</th>
              <th>Role</th>
              <th>Joined</th>
              <th>Reports</th>
              <th>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>{row.email}</td>
                <td>{row.is_admin ? "Admin" : "User"}</td>
                <td>{new Date(row.created_at).toLocaleDateString()}</td>
                <td>{row.reports}</td>
                <td>
                  {row.id !== user.id && (
                    <button
                      type="button"
                      onClick={async () => {
                        if (!window.confirm(`Delete ${row.email} and all their reports? This cannot be undone.`)) return;
                        setError("");
                        const response = await apiFetch(`${API_URL}/api/admin/users/${row.id}`, { method: "DELETE" });
                        if (!response.ok) setError(apiError(await response.json().catch(() => null), "The user could not be deleted."));
                        await load().catch(() => undefined);
                      }}
                    >
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </section>
  );
}
