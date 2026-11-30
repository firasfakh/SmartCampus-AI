// SmartCampus AI — Navigation et accès par rôle (source unique).
//
// Utilisé par la Navbar (liens affichés), App (contrôle d'accès et redirections)
// et la page de connexion (destination après authentification).
// Le backend reste la vraie barrière de sécurité : ces règles évitent seulement
// d'afficher ou d'ouvrir des écrans dont l'API refuserait les données.
import type { LucideIcon } from 'lucide-react';
import {
  BookOpen,
  BookOpenCheck,
  Briefcase,
  CalendarClock,
  ClipboardCheck,
  ClipboardList,
  FileText,
  FolderKanban,
  GraduationCap,
  Home,
  LayoutDashboard,
  Library,
  MessageSquareCode,
  ShieldCheck,
  Sparkles,
  UserCircle2,
  Users,
} from 'lucide-react';
import { UserRole } from '../types';

export interface NavLink {
  page: string;
  label: string;
  icon: LucideIcon;
  description?: string;
}

export interface NavEntry extends NavLink {
  /** Sous-menu : l'entrée elle-même n'est pas une page. */
  children?: NavLink[];
}

const PROGRAMS: NavLink = { page: 'programs', label: 'Formations', icon: BookOpen, description: 'Catalogue IIT & ISB' };
const CHAT: NavLink = { page: 'chat', label: 'Assistant IA', icon: MessageSquareCode, description: 'Orientation conversationnelle' };
const CATALOG: NavLink = {
  page: 'catalog-management', label: 'Gestion du catalogue', icon: Library,
  description: 'Formations, programmes, tarifs, admissions',
};

/** Page d'accueil de chaque rôle après connexion (jamais la page publique « home »). */
export const ROLE_HOME: Record<UserRole, string> = {
  visitor: 'home',
  candidate: 'candidate-dashboard',
  academic_iit: 'academic-iit',
  academic_isb: 'academic-isb',
  interview_resp: 'interviews-workspace',
  direction: 'direction-dashboard',
  admin: 'admin-dashboard',
};

export const ROLE_LABELS: Record<UserRole, string> = {
  visitor: 'Visiteur',
  candidate: 'Candidat',
  academic_iit: 'Responsable académique · IIT',
  academic_isb: 'Responsable académique · ISB',
  interview_resp: 'Responsable entretiens',
  direction: 'Direction',
  admin: 'Administrateur',
};

const NAVIGATION: Record<UserRole, NavEntry[]> = {
  visitor: [
    { page: 'home', label: 'Accueil', icon: Home },
    PROGRAMS,
    CHAT,
  ],
  candidate: [
    { page: 'candidate-dashboard', label: 'Tableau de bord', icon: LayoutDashboard },
    CHAT,
    {
      page: 'candidate-file', label: 'Mon dossier', icon: FolderKanban,
      children: [
        { page: 'profile', label: 'Mon profil', icon: UserCircle2, description: 'Informations personnelles et scolaires' },
        { page: 'recommendations', label: 'Recommandations', icon: Sparkles, description: 'Orientations proposées' },
        { page: 'pre-registration', label: 'Préinscription', icon: FileText, description: 'Dossier et pièces justificatives' },
        { page: 'qcm', label: 'QCM', icon: ClipboardCheck, description: 'Évaluation avant entretien' },
        { page: 'appointments', label: 'Rendez-vous', icon: CalendarClock, description: 'Entretien et inscription' },
        { page: 'interview-prep', label: 'Préparer mon entretien', icon: BookOpenCheck },
      ],
    },
    PROGRAMS,
  ],
  academic_iit: [
    { page: 'academic-iit', label: 'Tableau de bord', icon: LayoutDashboard, description: 'Candidats orientés vers l\'IIT' },
    CATALOG,
    PROGRAMS,
  ],
  academic_isb: [
    { page: 'academic-isb', label: 'Tableau de bord', icon: LayoutDashboard, description: 'Candidats orientés vers l\'ISB' },
    CATALOG,
    PROGRAMS,
  ],
  interview_resp: [
    { page: 'interviews-workspace', label: 'Entretiens', icon: ClipboardList },
    PROGRAMS,
  ],
  direction: [
    { page: 'direction-dashboard', label: 'Tableau de bord', icon: LayoutDashboard },
    PROGRAMS,
  ],
  admin: [
    { page: 'admin-dashboard', label: 'Administration', icon: ShieldCheck, description: 'Comptes, rôles et système' },
    CATALOG,
    {
      page: 'workspaces', label: 'Espaces métiers', icon: Briefcase,
      children: [
        { page: 'academic-iit', label: 'Espace académique IIT', icon: GraduationCap },
        { page: 'academic-isb', label: 'Espace académique ISB', icon: GraduationCap },
        { page: 'interviews-workspace', label: 'Espace entretiens', icon: Users },
        { page: 'direction-dashboard', label: 'Tableau de bord direction', icon: LayoutDashboard },
      ],
    },
    PROGRAMS,
  ],
};

export function navigationFor(role: UserRole): NavEntry[] {
  return NAVIGATION[role] || NAVIGATION.visitor;
}

/** Rôles autorisés pour les pages qui exigent une connexion. */
export const PAGE_ROLES: Record<string, UserRole[]> = {
  'candidate-dashboard': ['candidate'],
  profile: ['candidate'],
  recommendations: ['candidate'],
  'pre-registration': ['candidate'],
  qcm: ['candidate'],
  appointments: ['candidate'],
  'interview-prep': ['candidate'],
  'academic-iit': ['academic_iit', 'admin'],
  'academic-isb': ['academic_isb', 'admin'],
  'catalog-management': ['academic_iit', 'academic_isb', 'admin'],
  'interviews-workspace': ['interview_resp', 'admin'],
  'direction-dashboard': ['direction', 'admin'],
  'admin-dashboard': ['admin'],
};

/** Pages réservées aux personnes non connectées : redirection vers l'espace du rôle. */
const GUEST_ONLY_PAGES = new Set(['home', 'login', 'register']);

/** L'assistant candidat est refusé par l'API aux comptes internes (403). */
const VISITOR_AND_CANDIDATE_PAGES = new Set(['chat']);

export const KNOWN_PAGES = new Set<string>([
  'home', 'programs', 'chat', 'login', 'register', ...Object.keys(PAGE_ROLES),
]);

export type PageAccess =
  | { kind: 'ok' }
  | { kind: 'login' }
  | { kind: 'forbidden' }
  | { kind: 'redirect'; page: string };

export function resolveAccess(page: string, role: UserRole, isAuthenticated: boolean): PageAccess {
  if (!KNOWN_PAGES.has(page)) return { kind: 'redirect', page: isAuthenticated ? ROLE_HOME[role] : 'home' };
  if (isAuthenticated && GUEST_ONLY_PAGES.has(page)) return { kind: 'redirect', page: ROLE_HOME[role] };
  if (isAuthenticated && VISITOR_AND_CANDIDATE_PAGES.has(page) && role !== 'candidate') {
    return { kind: 'redirect', page: ROLE_HOME[role] };
  }
  const allowed = PAGE_ROLES[page];
  if (!allowed) return { kind: 'ok' };
  if (!isAuthenticated) return { kind: 'login' };
  return allowed.includes(role) ? { kind: 'ok' } : { kind: 'forbidden' };
}

/** La page (ou un de ses sous-menus) est-elle active ? */
export function isEntryActive(entry: NavEntry, currentPage: string): boolean {
  return entry.page === currentPage || !!entry.children?.some(c => c.page === currentPage);
}
