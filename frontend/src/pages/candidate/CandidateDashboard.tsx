import React, { useState, useEffect } from "react";
import { useAuth } from "../../context/AuthContext";
import { candidateService } from "../../services/candidateService";
import { preRegistrationService } from "../../services/preRegistrationService";
import { appointmentService } from "../../services/appointmentService";
import { qcmService } from "../../services/qcmService";
import {
  CandidateProfile,
  PreRegistrationDossier,
  Appointment,
  QCMTest,
} from "../../types";
import {
  FileText,
  CheckCircle2,
  Clock,
  Calendar,
  Sparkles,
  GraduationCap,
  ChevronRight,
  ClipboardCheck,
  User,
} from "lucide-react";

interface CandidateDashboardProps {
  onNavigate: (page: string) => void;
}

export const CandidateDashboard: React.FC<CandidateDashboardProps> = ({
  onNavigate,
}) => {
  const { user } = useAuth();

  const [profile, setProfile] = useState<CandidateProfile | null>(null);
  const [dossier, setDossier] = useState<PreRegistrationDossier | null>(null);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [qcm, setQcm] = useState<QCMTest | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const loadData = async () => {
      try {
        const [p, d, a, q] = await Promise.all([
          candidateService.getProfile(),
          preRegistrationService.getDossier(),
          appointmentService.getMyAppointments(),
          qcmService.getPersonalizedTest(),
        ]);

        setProfile(p);
        setDossier(d);
        setAppointments(a);
        setQcm(q);
      } catch (error) {
        console.error("Erreur de chargement du dashboard :", error);
      } finally {
        setIsLoading(false);
      }
    };

    loadData();
  }, []);

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        Chargement de votre espace candidat...
      </div>
    );
  }

  const upcomingAppointment = appointments.find(
    (a) => a.status === "confirmed" || a.status === "scheduled",
  );

  const completeness = profile?.completenessPercentage ?? 0;

  const formatDate = (date?: string) => {
    if (!date) return "Non renseignée";

    const parsed = new Date(date);
    if (Number.isNaN(parsed.getTime())) return date;

    return parsed.toLocaleDateString("fr-FR");
  };

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4 sm:px-6 lg:px-8">
      <div className="max-w-7xl mx-auto space-y-8">
        {/* Welcome */}
        <div className="bg-gradient-to-r from-navy-950 via-navy-900 to-navy-800 rounded-2xl p-6 sm:p-8 text-white shadow-md">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
            <div className="space-y-2">
              <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-navy-800 text-teal-300 text-xs font-semibold">
                <GraduationCap className="w-3.5 h-3.5" />
                Espace Candidat Intelligent
              </div>

              <h1 className="text-2xl sm:text-3xl font-extrabold">
                Bienvenue, {profile?.firstName || user?.firstName || "Candidat"}{" "}
                {profile?.lastName || user?.lastName || ""} !
              </h1>

              <p className="text-xs sm:text-sm text-slate-300">
                Suivez l'évolution de votre candidature et de vos démarches
                d'admission.
              </p>
            </div>

            <div className="bg-navy-800/80 p-4 rounded-xl border border-navy-700 sm:w-64">
              <div className="flex items-center justify-between text-xs font-semibold mb-2">
                <span>Complétude du profil</span>
                <span className="text-teal-400">{completeness}%</span>
              </div>

              <div className="w-full h-2 rounded-full bg-navy-950 overflow-hidden">
                <div
                  className="h-full bg-teal-400 transition-all"
                  style={{ width: `${completeness}%` }}
                />
              </div>

              <p className="text-[10px] text-slate-400 mt-2">
                {profile?.currentLevel || "Niveau académique non renseigné"}
              </p>
            </div>
          </div>
        </div>

        {/* Status cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
          {/* Dossier */}
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <FileText className="w-5 h-5 text-sky-600 mb-3" />
            <h3 className="text-sm font-bold text-navy-900 mb-1">
              Dossier de Préinscription
            </h3>
            <p className="text-xs text-slate-500">
              {dossier
                ? `${dossier.documentsUploadedCount}/${dossier.documentsRequiredCount} documents déposés`
                : "Aucun dossier disponible."}
            </p>
            <p className="text-xs mt-2">{dossier?.status || "Non commencé"}</p>
            <button
              onClick={() => onNavigate("pre-registration")}
              className="mt-4 pt-3 border-t w-full text-xs font-bold text-sky-600 flex justify-between"
            >
              Consulter mon dossier <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          {/* QCM */}
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <ClipboardCheck className="w-5 h-5 text-teal-600 mb-3" />
            <h3 className="text-sm font-bold text-navy-900 mb-1">
              Test QCM Personnalisé
            </h3>
            <p className="text-xs text-slate-500">
              {qcm?.score !== undefined
                ? `Score obtenu : ${qcm.score}%`
                : "Aucun résultat disponible."}
            </p>
            <p className="text-xs mt-2">{qcm?.status || "Non commencé"}</p>
            <button
              onClick={() => onNavigate("qcm")}
              className="mt-4 pt-3 border-t w-full text-xs font-bold text-teal-600 flex justify-between"
            >
              Voir mes résultats <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          {/* Appointment */}
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <Calendar className="w-5 h-5 text-purple-600 mb-3" />
            <h3 className="text-sm font-bold text-navy-900 mb-1">
              Entretien d'Admission
            </h3>
            <p className="text-xs text-slate-500">
              {upcomingAppointment
                ? `Rendez-vous : ${formatDate(upcomingAppointment.date)}`
                : "Aucun rendez-vous planifié."}
            </p>
            <button
              onClick={() => onNavigate("appointments")}
              className="mt-4 pt-3 border-t w-full text-xs font-bold text-purple-600 flex justify-between"
            >
              Gérer mes rendez-vous <ChevronRight className="w-4 h-4" />
            </button>
          </div>

          {/* Orientation */}
          <div className="bg-white p-5 rounded-2xl border border-slate-200">
            <Sparkles className="w-5 h-5 text-sky-600 mb-3" />
            <h3 className="text-sm font-bold text-navy-900 mb-1">
              Orientation & Recommandation
            </h3>
            <p className="text-xs text-slate-500">
              Consultez les recommandations disponibles à partir de votre
              profil.
            </p>
            <button
              onClick={() => onNavigate("recommendations")}
              className="mt-4 pt-3 border-t w-full text-xs font-bold text-navy-900 flex justify-between"
            >
              Mes recommandations <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Main panels */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-6 space-y-6">
            <div>
              <h3 className="text-base font-bold text-navy-900">
                Suivi de ma candidature
              </h3>
              <p className="text-xs text-slate-500 mt-1">
                État des informations disponibles dans votre espace.
              </p>
            </div>

            <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
              <h4 className="text-sm font-bold text-navy-900 mb-2">
                Prochaine étape
              </h4>

              <p className="text-xs text-slate-600">
                {upcomingAppointment
                  ? `Votre prochain rendez-vous est prévu le ${formatDate(upcomingAppointment.date)} à ${upcomingAppointment.timeSlot}.`
                  : "Aucune étape planifiée pour le moment. Consultez votre dossier ou contactez le service des admissions."}
              </p>

              {upcomingAppointment && (
                <button
                  onClick={() => onNavigate("appointments")}
                  className="mt-3 px-4 py-2 rounded-xl bg-navy-900 text-white font-bold text-xs"
                >
                  Consulter mon rendez-vous
                </button>
              )}
            </div>

            <div>
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">
                Accès rapides
              </h4>

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                <button
                  onClick={() => onNavigate("profile")}
                  className="p-3 text-left rounded-xl border border-slate-200 hover:bg-slate-50"
                >
                  <User className="w-4 h-4 mb-2 text-sky-600" />
                  <p className="text-xs font-bold">Mon Profil Académique</p>
                </button>

                <button
                  onClick={() => onNavigate("recommendations")}
                  className="p-3 text-left rounded-xl border border-slate-200 hover:bg-slate-50"
                >
                  <Sparkles className="w-4 h-4 mb-2 text-sky-600" />
                  <p className="text-xs font-bold">Mes Recommandations</p>
                </button>

                <button
                  onClick={() => onNavigate("pre-registration")}
                  className="p-3 text-left rounded-xl border border-slate-200 hover:bg-slate-50"
                >
                  <FileText className="w-4 h-4 mb-2 text-sky-600" />
                  <p className="text-xs font-bold">Mes Documents</p>
                </button>
              </div>
            </div>
          </div>

          {/* Profile status */}
          <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
            <h3 className="text-sm font-bold text-navy-900 border-b pb-3">
              Informations de mon profil
            </h3>

            <div>
              <p className="text-xs text-slate-500">Nom complet</p>
              <p className="text-sm font-semibold">
                {profile?.firstName} {profile?.lastName}
              </p>
            </div>

            <div>
              <p className="text-xs text-slate-500">Téléphone</p>
              <p className="text-sm font-semibold">
                {profile?.phone || "Non renseigné"}
              </p>
            </div>

            <div>
              <p className="text-xs text-slate-500">Niveau académique</p>
              <p className="text-sm font-semibold">
                {profile?.currentLevel || "Non renseigné"}
              </p>
            </div>

            <button
              onClick={() => onNavigate("profile")}
              className="w-full mt-2 px-4 py-2 rounded-xl bg-navy-900 text-white text-xs font-bold"
            >
              Compléter mon profil
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
