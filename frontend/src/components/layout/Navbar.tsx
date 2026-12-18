import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, Globe, GraduationCap, LogIn, LogOut, Menu, UserPlus, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useLanguage } from '../../context/LanguageContext';
import { LanguageCode } from '../../types';
import { NavEntry, ROLE_HOME, ROLE_LABELS, isEntryActive, navigationFor } from '../../config/navigation';
import { cn } from '../../lib/cn';

interface NavbarProps {
  currentPage: string;
  onNavigate: (page: string) => void;
  onLogout: () => void;
}

const LANGUAGES: { code: LanguageCode; label: string }[] = [
  { code: 'fr', label: 'Français (FR)' },
  { code: 'ar_tn', label: 'تونسية (العربية)' },
  { code: 'arabizi', label: 'Arabizi (Derja)' },
  { code: 'en', label: 'English (EN)' },
];

/** Fermer un menu déroulant au clic extérieur ou avec Échap. */
function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && close();
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close();
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open, close]);
  return ref;
}

const linkClass = (active: boolean) => cn(
  'flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium transition',
  'focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500',
  active ? 'bg-navy-50 font-semibold text-navy-900' : 'text-slate-600 hover:bg-slate-50 hover:text-navy-900',
);

const DesktopEntry: React.FC<{ entry: NavEntry; currentPage: string; onNavigate: (p: string) => void }> = ({
  entry, currentPage, onNavigate,
}) => {
  const [open, setOpen] = useState(false);
  const ref = useDismiss(open, () => setOpen(false));
  const active = isEntryActive(entry, currentPage);
  const Icon = entry.icon;

  if (!entry.children) {
    return (
      <button onClick={() => onNavigate(entry.page)} className={linkClass(active)} aria-current={active ? 'page' : undefined}>
        <Icon className={cn('h-4 w-4', active ? 'text-sky-600' : 'text-slate-400')} />
        {entry.label}
      </button>
    );
  }
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen(o => !o)} className={linkClass(active)} aria-haspopup="menu" aria-expanded={open}>
        <Icon className={cn('h-4 w-4', active ? 'text-sky-600' : 'text-slate-400')} />
        {entry.label}
        <ChevronDown className={cn('h-3.5 w-3.5 transition', open && 'rotate-180')} />
      </button>
      {open && (
        <div role="menu" className="absolute left-0 z-50 mt-2 w-72 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
          {entry.children.map(child => {
            const ChildIcon = child.icon;
            const childActive = child.page === currentPage;
            return (
              <button
                key={child.page}
                role="menuitem"
                onClick={() => { setOpen(false); onNavigate(child.page); }}
                className={cn('flex w-full items-start gap-3 rounded-xl px-3 py-2 text-left transition',
                  childActive ? 'bg-sky-50' : 'hover:bg-slate-50')}
              >
                <ChildIcon className={cn('mt-0.5 h-4 w-4 shrink-0', childActive ? 'text-sky-600' : 'text-slate-400')} />
                <span>
                  <span className="block text-sm font-semibold text-navy-900">{child.label}</span>
                  {child.description && <span className="block text-xs text-slate-500">{child.description}</span>}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

export const Navbar: React.FC<NavbarProps> = ({ currentPage, onNavigate, onLogout }) => {
  const { user, role, isAuthenticated } = useAuth();
  const { language, setLanguage } = useLanguage();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [langOpen, setLangOpen] = useState(false);
  const [userOpen, setUserOpen] = useState(false);
  const langRef = useDismiss(langOpen, () => setLangOpen(false));
  const userRef = useDismiss(userOpen, () => setUserOpen(false));

  const entries = navigationFor(isAuthenticated ? role : 'visitor');
  const homePage = isAuthenticated ? ROLE_HOME[role] : 'home';
  const displayName = [user?.firstName, user?.lastName].filter(Boolean).join(' ') || user?.email || '';
  const initials = (displayName.match(/\b\p{L}/gu) || ['?']).slice(0, 2).join('').toUpperCase();

  const go = (page: string) => {
    setMobileOpen(false);
    setUserOpen(false);
    onNavigate(page);
  };

  return (
    <header className="sticky top-0 z-40 w-full border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex h-16 items-center justify-between gap-3">
          {/* Logo : page publique avant connexion, espace du rôle après */}
          <button onClick={() => go(homePage)} className="group flex min-w-0 items-center gap-3 text-left"
            aria-label={isAuthenticated ? 'Aller à mon espace' : "Aller à l'accueil"}>
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-navy-900 text-white shadow-md transition group-hover:bg-navy-800">
              <GraduationCap className="h-6 w-6 text-sky-400" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="text-lg font-extrabold tracking-tight text-navy-900">
                  SmartCampus<span className="text-sky-600"> AI</span>
                </span>
                <span className="hidden rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-sky-700 sm:inline">
                  IIT & ISB
                </span>
              </div>
              <p className="hidden truncate text-[10px] font-medium text-slate-500 xl:block">
                Orientation & Admission Universitaire Intelligente
              </p>
            </div>
          </button>

          {/* Navigation principale (desktop) */}
          <nav aria-label="Navigation principale" className="hidden items-center gap-1 lg:flex">
            {entries.map(entry => (
              <DesktopEntry key={entry.page} entry={entry} currentPage={currentPage} onNavigate={go} />
            ))}
          </nav>

          <div className="flex items-center gap-2">
            {/* Langue */}
            <div className="relative" ref={langRef}>
              <button onClick={() => setLangOpen(o => !o)} aria-haspopup="menu" aria-expanded={langOpen}
                aria-label="Choisir la langue"
                className="flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1.5 text-xs font-medium text-slate-600 hover:text-navy-900">
                <Globe className="h-3.5 w-3.5 text-slate-400" />
                <span className="uppercase">{language === 'ar_tn' ? 'TN' : language}</span>
              </button>
              {langOpen && (
                <div role="menu" className="absolute right-0 z-50 mt-1 w-40 rounded-xl border border-slate-200 bg-white py-1 shadow-lg">
                  {LANGUAGES.map(l => (
                    <button key={l.code} role="menuitem" onClick={() => { setLanguage(l.code); setLangOpen(false); }}
                      className={cn('w-full px-3 py-1.5 text-left text-xs',
                        language === l.code ? 'bg-sky-50 font-bold text-sky-700' : 'text-slate-700 hover:bg-slate-50')}>
                      {l.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {isAuthenticated ? (
              <div className="relative hidden sm:block" ref={userRef}>
                <button onClick={() => setUserOpen(o => !o)} aria-haspopup="menu" aria-expanded={userOpen}
                  className="flex items-center gap-2 rounded-xl border border-slate-200 py-1 pl-1 pr-2 hover:bg-slate-50">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-100 text-xs font-bold text-sky-800">{initials}</span>
                  <span className="hidden text-left md:block">
                    <span className="block max-w-[10rem] truncate text-xs font-semibold text-navy-900">{displayName}</span>
                    <span className="block text-[10px] text-slate-500">{ROLE_LABELS[role]}</span>
                  </span>
                  <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
                </button>
                {userOpen && (
                  <div role="menu" className="absolute right-0 z-50 mt-2 w-64 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl">
                    <div className="border-b border-slate-100 px-3 pb-2 pt-1">
                      <p className="truncate text-sm font-semibold text-navy-900">{displayName}</p>
                      <p className="truncate text-xs text-slate-500">{user?.email}</p>
                      <p className="mt-1 text-[11px] font-semibold text-sky-700">{ROLE_LABELS[role]}</p>
                    </div>
                    <button role="menuitem" onClick={() => go(homePage)}
                      className="mt-1 w-full rounded-xl px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50">
                      Mon espace
                    </button>
                    {role === 'candidate' && (
                      <button role="menuitem" onClick={() => go('profile')}
                        className="w-full rounded-xl px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50">
                        Mon profil
                      </button>
                    )}
                    <button role="menuitem" onClick={() => { setUserOpen(false); onLogout(); }}
                      className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm font-semibold text-red-600 hover:bg-red-50">
                      <LogOut className="h-4 w-4" /> Se déconnecter
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="hidden items-center gap-2 sm:flex">
                <button onClick={() => go('login')}
                  className={cn('flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition',
                    currentPage === 'login' ? 'bg-slate-100 text-navy-900' : 'text-navy-800 hover:bg-slate-100')}>
                  <LogIn className="h-3.5 w-3.5" /> Connexion
                </button>
                <button onClick={() => go('register')}
                  className="flex items-center gap-1.5 rounded-lg bg-navy-900 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-navy-800">
                  <UserPlus className="h-3.5 w-3.5" /> Inscription
                </button>
              </div>
            )}

            {/* Menu mobile / tablette */}
            <button onClick={() => setMobileOpen(o => !o)} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
              aria-label={mobileOpen ? 'Fermer le menu' : 'Ouvrir le menu'} aria-expanded={mobileOpen} aria-controls="mobile-menu">
              {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>
      </div>

      {mobileOpen && (
        <nav id="mobile-menu" aria-label="Navigation mobile"
          className="max-h-[calc(100vh-4rem)] overflow-y-auto border-t border-slate-200 bg-white px-4 pb-4 pt-2 lg:hidden">
          {isAuthenticated && (
            <div className="mb-2 flex items-center gap-3 rounded-xl bg-slate-50 px-3 py-2">
              <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-100 text-xs font-bold text-sky-800">{initials}</span>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-navy-900">{displayName}</p>
                <p className="text-[11px] text-slate-500">{ROLE_LABELS[role]}</p>
              </div>
            </div>
          )}
          <div className="space-y-1">
            {entries.map(entry => entry.children ? (
              <div key={entry.page} className="pt-2">
                <p className="px-3 pb-1 text-[11px] font-bold uppercase tracking-wider text-slate-400">{entry.label}</p>
                {entry.children.map(child => {
                  const ChildIcon = child.icon;
                  return (
                    <button key={child.page} onClick={() => go(child.page)} className={cn(linkClass(child.page === currentPage), 'w-full')}>
                      <ChildIcon className="h-4 w-4 text-slate-400" /> {child.label}
                    </button>
                  );
                })}
              </div>
            ) : (
              <button key={entry.page} onClick={() => go(entry.page)} className={cn(linkClass(entry.page === currentPage), 'w-full')}>
                <entry.icon className="h-4 w-4 text-slate-400" /> {entry.label}
              </button>
            ))}
          </div>
          <div className="mt-3 border-t border-slate-100 pt-3">
            {isAuthenticated ? (
              <button onClick={() => { setMobileOpen(false); onLogout(); }}
                className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-red-600 hover:bg-red-50">
                <LogOut className="h-4 w-4" /> Se déconnecter
              </button>
            ) : (
              <div className="grid grid-cols-2 gap-2 sm:hidden">
                <button onClick={() => go('login')} className="rounded-xl border border-slate-200 py-2 text-sm font-semibold text-navy-900">Connexion</button>
                <button onClick={() => go('register')} className="rounded-xl bg-navy-900 py-2 text-sm font-semibold text-white">Inscription</button>
              </div>
            )}
          </div>
        </nav>
      )}
    </header>
  );
};
