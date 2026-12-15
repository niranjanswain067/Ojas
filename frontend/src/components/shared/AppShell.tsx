import React from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Folders,
  Code2,
  Sun,
  Moon,
  Laptop,
} from 'lucide-react';
import { useTheme } from '../../app/providers';
import { DisconnectedBanner } from './DisconnectedBanner';
import { ToastContainer } from './ToastContainer';

const NAV_ITEMS = [
  { label: 'Projects', to: '/projects', icon: Folders },
  { label: 'Workspace', to: '/workspace', icon: Code2 },
];

export const AppShell: React.FC = () => {
  const { theme, setTheme } = useTheme();

  const nextTheme = () => {
    if (theme === 'dark') setTheme('light');
    else if (theme === 'light') setTheme('system');
    else setTheme('dark');
  };

  const getThemeIcon = () => {
    if (theme === 'dark') return <Moon className="w-3.5 h-3.5" />;
    if (theme === 'light') return <Sun className="w-3.5 h-3.5" />;
    return <Laptop className="w-3.5 h-3.5" />;
  };

  const location = useLocation();
  const isWorkspace = location.pathname.startsWith('/workspace');

  return (
    <div className={`${isWorkspace ? 'h-screen overflow-hidden' : 'min-h-screen'} bg-bg text-text flex flex-col font-sans selection:bg-primary/20`}>
      <DisconnectedBanner />
      {/* Top Navigation Bar */}
      <header className="h-14 border-b border-border bg-surface flex items-center justify-between px-4 sm:px-6 z-10 sticky top-0 shadow-sm">
        {/* Left: Branding & Navigation */}
        <div className="flex items-center gap-6">
          <NavLink
            to="/projects"
            className="flex items-center gap-2.5 focus:outline-none group"
          >
            <div className="p-[1.5px] rounded-xl bg-gradient-to-tr from-primary/70 via-sky-400/60 to-primary/70 shadow-sm group-hover:from-primary group-hover:via-sky-400 group-hover:to-primary group-hover:shadow-md transition-all shrink-0">
              <div className="rounded-[10px] bg-bg/90 px-1.5 py-0.5 flex items-center justify-center">
                <img
                  src="/logo/Logo.png?v=2"
                  alt="Ojas Logo"
                  className="h-9 w-auto max-w-[170px] object-contain shrink-0 rounded-md"
                />
              </div>
            </div>
          </NavLink>

          <nav className="flex items-center gap-1">
            {NAV_ITEMS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                    isActive
                      ? 'bg-primary/10 text-primary dark:text-primary font-semibold'
                      : 'text-muted hover:text-text hover:bg-border/30'
                  }`
                }
              >
                <item.icon className="w-3.5 h-3.5" />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </nav>
        </div>

        {/* Right: Theme Switcher */}
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={nextTheme}
            title={`Current theme: ${theme} (click to toggle)`}
            className="p-1.5 rounded-lg border border-border bg-surface hover:bg-border/40 text-muted hover:text-text transition-colors flex items-center gap-1 text-xs"
          >
            {getThemeIcon()}
            <span className="capitalize text-[11px] hidden md:inline">{theme}</span>
          </button>
        </div>
      </header>

      {/* Main Outlet */}
      <main className={`flex-1 flex flex-col w-full ${isWorkspace ? 'min-h-0 overflow-hidden' : 'p-6 max-w-7xl mx-auto'}`}>
        <Outlet />
      </main>
      <ToastContainer />
    </div>
  );
};
