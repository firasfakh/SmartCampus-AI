import React, { useCallback, useEffect, useState } from 'react';
import { ShieldAlert } from 'lucide-react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';
import { LanguageProvider } from './context/LanguageContext';
import { Navbar } from './components/layout/Navbar';
import { Footer } from './components/layout/Footer';
import { ClaimHistoryModal } from './components/common/ClaimHistoryModal';
import { Button, LoadingState } from './components/ui';
import { ROLE_HOME, resolveAccess } from './config/navigation';

// Pages
import { HomePage } from './pages/public/HomePage';
import { ProgramsPage } from './pages/public/ProgramsPage';
import { ChatAssistantPage } from './pages/candidate/ChatAssistantPage';
import { CandidateDashboard } from './pages/candidate/CandidateDashboard';
import { CandidateProfilePage } from './pages/candidate/CandidateProfilePage';
import { RecommendationsPage } from './pages/candidate/RecommendationsPage';
import { PreRegistrationPage } from './pages/candidate/PreRegistrationPage';
import { QCMPage } from './pages/candidate/QCMPage';
import { AppointmentsPage } from './pages/candidate/AppointmentsPage';
import { InterviewPrepPage } from './pages/candidate/InterviewPrepPage';
import { AcademicWorkspacePage } from './pages/academic/AcademicWorkspacePage';
import { CatalogManagementPage } from './pages/catalog/CatalogManagementPage';
import { InterviewWorkspacePage } from './pages/interview/InterviewWorkspacePage';
import { DirectionDashboard } from './pages/direction/DirectionDashboard';
import { AdminDashboard } from './pages/admin/AdminDashboard';
import { LoginPage } from './pages/auth/LoginPage';
import { RegisterPage } from './pages/auth/RegisterPage';

/** La page courante est reflétée dans l'URL (#/programs) : retour arrière et rafraîchissement fonctionnent. */
function pageFromHash(): string {
  const page = window.location.hash.replace(/^#\/?/, '').split('?')[0];
  return page || 'home';
}

const AppContent: React.FC = () => {
  const { role, isAuthenticated, isLoading, logout } = useAuth();
  const [currentPage, setCurrentPage] = useState<string>(pageFromHash);

  const handleNavigate = useCallback((page: string) => {
    setCurrentPage(page);
    if (pageFromHash() !== page) window.history.pushState(null, '', `#/${page}`);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  useEffect(() => {
    const onPop = () => setCurrentPage(pageFromHash());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  // La décision d'accès se fait au rendu (et non au clic) : juste après une connexion,
  // l'état d'authentification n'est pas encore à jour dans la fonction appelante.
  const access = isLoading ? null : resolveAccess(currentPage, role, isAuthenticated);

  // Redirections : utilisateur connecté sur une page publique (accueil, connexion…)
  // -> espace de son rôle ; page inconnue -> page d'accueil adaptée.
  // (mise à jour d'état pendant le rendu : React relance immédiatement le rendu avec la bonne page).
  if (access?.kind === 'redirect' && access.page !== currentPage) setCurrentPage(access.page);
  // Sans dépendances : une redirection décidée pendant le rendu ne change pas forcément
  // la valeur précédente de currentPage, l'URL doit pourtant être corrigée.
  useEffect(() => {
    if (pageFromHash() !== currentPage) window.history.replaceState(null, '', `#/${currentPage}`);
  });

  const handleLogout = async () => {
    await logout();
    handleNavigate('home');
  };

  const renderCurrentPage = () => {
    if (!access || access.kind === 'redirect') return <LoadingState className="py-24" />;
    // Page protégée sans connexion : formulaire de connexion, puis retour à la page demandée.
    if (access.kind === 'login') return <LoginPage onNavigate={handleNavigate} redirectTo={currentPage} />;
    if (access.kind === 'forbidden') {
      return (
        <div className="mx-auto my-20 max-w-md space-y-3 rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-50 text-amber-600">
            <ShieldAlert className="h-6 w-6" />
          </div>
          <h2 className="text-lg font-bold text-navy-900">Accès refusé</h2>
          <p className="text-sm text-slate-600">Cet espace n'est pas accessible avec votre rôle.</p>
          <Button onClick={() => handleNavigate(ROLE_HOME[role])}>Retour à mon espace</Button>
        </div>
      );
    }
    switch (currentPage) {
      case 'home':
        return <HomePage onNavigate={handleNavigate} />;
      case 'programs':
        return <ProgramsPage onNavigate={handleNavigate} />;
      case 'chat':
        return <ChatAssistantPage onNavigate={handleNavigate} />;

      // Espace candidat
      case 'candidate-dashboard':
        return <CandidateDashboard onNavigate={handleNavigate} />;
      case 'profile':
        return <CandidateProfilePage onNavigate={handleNavigate} />;
      case 'recommendations':
        return <RecommendationsPage onNavigate={handleNavigate} />;
      case 'pre-registration':
        return <PreRegistrationPage onNavigate={handleNavigate} />;
      case 'qcm':
        return <QCMPage onNavigate={handleNavigate} />;
      case 'appointments':
        return <AppointmentsPage onNavigate={handleNavigate} />;
      case 'interview-prep':
        return <InterviewPrepPage onNavigate={handleNavigate} />;

      // Espaces internes (SA-3 / SA-5)
      case 'academic-iit':
        return <AcademicWorkspacePage onNavigate={handleNavigate} targetInstitution="IIT" />;
      case 'academic-isb':
        return <AcademicWorkspacePage onNavigate={handleNavigate} targetInstitution="ISB" />;
      case 'catalog-management':
        return <CatalogManagementPage />;
      case 'interviews-workspace':
        return <InterviewWorkspacePage onNavigate={handleNavigate} />;
      case 'direction-dashboard':
        return <DirectionDashboard onNavigate={handleNavigate} />;
      case 'admin-dashboard':
        return <AdminDashboard onNavigate={handleNavigate} />;

      // Authentification
      case 'login':
        return <LoginPage onNavigate={handleNavigate} />;
      case 'register':
        return <RegisterPage onNavigate={handleNavigate} />;

      default:
        return <HomePage onNavigate={handleNavigate} />;
    }
  };

  const isChatPage = currentPage === 'chat';

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-800">
      <button
        type="button"
        onClick={() => document.getElementById('main')?.focus()}
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow"
      >
        Aller au contenu
      </button>
      <Navbar currentPage={currentPage} onNavigate={handleNavigate} onLogout={handleLogout} />

      <main id="main" tabIndex={-1} className="flex-1 outline-none">
        {renderCurrentPage()}
      </main>

      {!isChatPage && <Footer />}
      <ClaimHistoryModal />
    </div>
  );
};

export function App() {
  return (
    <AuthProvider>
      <LanguageProvider>
        <ToastProvider>
          <AppContent />
        </ToastProvider>
      </LanguageProvider>
    </AuthProvider>
  );
}

export default App;
