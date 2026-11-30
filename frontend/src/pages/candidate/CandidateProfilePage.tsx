import React, { useState, useEffect } from "react";
import { candidateService } from "../../services/candidateService";
import { CandidateProfile } from "../../types";
import { useToast } from "../../context/ToastContext";
import {
  User,
  Save,
  GraduationCap,
  Sparkles,
  CheckCircle2,
} from "lucide-react";

interface CandidateProfilePageProps {
  onNavigate: (page: string) => void;
}

export const CandidateProfilePage: React.FC<CandidateProfilePageProps> = ({
  onNavigate,
}) => {
  const { success } = useToast();

  const [profile, setProfile] = useState<CandidateProfile | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    const loadProfile = async () => {
      try {
        const data = await candidateService.getProfile();
        setProfile(data);
      } catch (error) {
        console.error("Erreur de chargement du profil :", error);
      } finally {
        setIsLoading(false);
      }
    };

    loadProfile();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!profile) return;

    setIsSaving(true);

    try {
      const updated = await candidateService.updateProfile(profile);
      setProfile(updated);

      success(
        "Profil mis à jour",
        "Vos informations ont été enregistrées avec succès.",
      );
    } catch (error) {
      console.error("Erreur de sauvegarde :", error);
    } finally {
      setIsSaving(false);
    }
  };

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <p className="text-slate-600">Chargement de votre profil...</p>
      </div>
    );
  }

  if (!profile) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-slate-50 gap-4">
        <p className="text-slate-600">Impossible de charger votre profil.</p>
        <button
          onClick={() => onNavigate("candidate-dashboard")}
          className="text-sky-600 font-semibold"
        >
          Retour au tableau de bord
        </button>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4 sm:px-6 lg:px-8">
      <div className="max-w-4xl mx-auto space-y-6">
        {/* En-tête */}
        <div className="flex items-center justify-between border-b border-slate-200 pb-4">
          <div>
            <h1 className="text-2xl font-extrabold text-navy-900">
              Profil Académique & Candidature
            </h1>
            <p className="text-xs text-slate-500 mt-0.5">
              Ces données alimentent l'algorithme d'orientation et les
              recommandations officielles.
            </p>
          </div>

          <button
            onClick={() => onNavigate("candidate-dashboard")}
            className="text-xs font-semibold text-slate-600 hover:text-navy-900"
          >
            &larr; Retour au Dashboard
          </button>
        </div>

        <form
          onSubmit={handleSave}
          className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-6"
        >
          {/* Section 1 : Informations personnelles */}
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900 mb-4 flex items-center gap-2">
              <User className="w-4 h-4 text-sky-600" />
              État Civil & Contact
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Prénom
                </label>
                <input
                  type="text"
                  value={profile.firstName}
                  onChange={(e) =>
                    setProfile({ ...profile, firstName: e.target.value })
                  }
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                  required
                />
              </div>

              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Nom de famille
                </label>
                <input
                  type="text"
                  value={profile.lastName}
                  onChange={(e) =>
                    setProfile({ ...profile, lastName: e.target.value })
                  }
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                  required
                />
              </div>

              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Adresse Email
                </label>
                <input
                  type="email"
                  value={profile.email}
                  disabled
                  className="w-full p-2.5 bg-slate-100 border border-slate-200 rounded-lg text-slate-500 cursor-not-allowed"
                />
              </div>

              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Téléphone mobile
                </label>
                <input
                  type="text"
                  value={profile.phone}
                  onChange={(e) =>
                    setProfile({ ...profile, phone: e.target.value })
                  }
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                  required
                />
              </div>
            </div>
          </div>

          {/* Section 2 : Parcours académique */}
          <div className="pt-6 border-t border-slate-100">
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900 mb-4 flex items-center gap-2">
              <GraduationCap className="w-4 h-4 text-sky-600" />
              Parcours Académique & Baccalauréat
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Section du Bac
                </label>

                <select
                  value={profile.bacSection ?? ""}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      bacSection: e.target.value
                        ? (e.target.value as CandidateProfile["bacSection"])
                        : undefined,
                    })
                  }
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                >
                  <option value="">Sélectionnez votre section</option>
                  <option value="Mathématiques">Mathématiques</option>
                  <option value="Sciences Expérimentales">
                    Sciences Expérimentales
                  </option>
                  <option value="Sciences Techniques">
                    Sciences Techniques
                  </option>
                  <option value="Informatique">Informatique</option>
                  <option value="Économie et Gestion">
                    Économie et Gestion
                  </option>
                  <option value="Lettres">Lettres</option>
                  <option value="Autre">Autre</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Année d'obtention
                </label>

                <input
                  type="number"
                  value={profile.bacYear ?? ""}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      bacYear: e.target.value
                        ? parseInt(e.target.value, 10)
                        : undefined,
                    })
                  }
                  placeholder="Ex : 2026"
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                />
              </div>

              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Moyenne au Bac (/20)
                </label>

                <input
                  type="number"
                  step="0.01"
                  min="0"
                  max="20"
                  value={profile.bacAverage ?? ""}
                  onChange={(e) =>
                    setProfile({
                      ...profile,
                      bacAverage: e.target.value
                        ? parseFloat(e.target.value)
                        : undefined,
                    })
                  }
                  placeholder="Ex : 15.42"
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500"
                />
              </div>
            </div>
          </div>

          {/* Section 3 : Projet professionnel */}
          <div className="pt-6 border-t border-slate-100">
            <h3 className="text-xs font-bold uppercase tracking-wider text-navy-900 mb-4 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-teal-600" />
              Centres d'Intérêt & Projet Professionnel
            </h3>

            <div className="space-y-4 text-xs">
              <div>
                <label className="block text-slate-700 font-semibold mb-1">
                  Projet Professionnel Visé
                </label>

                <textarea
                  rows={3}
                  value={profile.careerGoals ?? ""}
                  onChange={(e) =>
                    setProfile({ ...profile, careerGoals: e.target.value })
                  }
                  placeholder="Décrivez votre ambition professionnelle..."
                  className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:bg-white focus:ring-2 focus:ring-sky-500 leading-relaxed"
                />
              </div>
            </div>
          </div>

          {/* Enregistrement */}
          <div className="pt-6 border-t border-slate-100 flex items-center justify-between">
            <div className="text-xs text-slate-500 flex items-center gap-1.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              <span>
                Complétude du profil :{" "}
                <strong>{profile.completenessPercentage}%</strong>
              </span>
            </div>

            <button
              type="submit"
              disabled={isSaving}
              className="px-6 py-2.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white font-bold text-xs shadow-sm flex items-center gap-2 transition disabled:opacity-50"
            >
              <Save className="w-4 h-4" />
              <span>
                {isSaving ? "Enregistrement..." : "Enregistrer mon Profil"}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
