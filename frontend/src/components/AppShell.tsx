import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "../features/auth/AuthContext";

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  `block rounded-md px-3 py-2 text-sm font-medium ${
    isActive ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"
  }`;

export function AppShell() {
  const { user, organisation, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="w-56 shrink-0 border-r border-slate-200 bg-white p-4">
        <div className="mb-6">
          <div className="text-lg font-bold tracking-tight text-slate-900">LedgerLens</div>
          <div className="truncate text-xs text-slate-500">{organisation?.name}</div>
        </div>
        <nav className="space-y-1" aria-label="Main navigation">
          <NavLink to="/documents" className={navLinkClass}>
            Documents
          </NavLink>
          <NavLink to="/exports" className={navLinkClass}>
            Exports
          </NavLink>
          <NavLink to="/dashboard" className={navLinkClass}>
            Dashboard
          </NavLink>
          {user?.role === "admin" && (
            <>
              <div className="pt-4 pb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
                Admin
              </div>
              <NavLink to="/admin/users" className={navLinkClass}>
                Users
              </NavLink>
              <NavLink to="/admin/organisation" className={navLinkClass}>
                Organisation
              </NavLink>
              <NavLink to="/admin/audit" className={navLinkClass}>
                Audit log
              </NavLink>
            </>
          )}
        </nav>
      </aside>

      <div className="flex flex-1 flex-col min-w-0">
        <header className="flex h-14 items-center justify-between border-b border-slate-200 bg-white px-6">
          <span className="text-sm text-slate-600">
            {user?.name} <span className="text-slate-400">({user?.role})</span>
          </span>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Sign out
          </button>
        </header>
        <main className="flex-1 p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
