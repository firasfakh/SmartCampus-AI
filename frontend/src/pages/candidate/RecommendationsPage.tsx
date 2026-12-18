import React, { useState, useEffect } from "react";
import { candidateService } from "../../services/candidateService";
import {
  formatTuition,
  useCatalogPrograms,
} from "../../services/catalogService";
import { CandidateProfile, OrientationRecommendation } from "../../types";
import {
  Sparkles,
  CheckCircle2,
  ArrowRight,
  Award,
  ShieldCheck,
  AlertCircle,
} from "lucide-react";

interface RecommendationsPageProps {
  onNavigate: (page: string) => void;
}

export const RecommendationsPage: React.FC<RecommendationsPageProps> = ({
  onNavigate,
}) => {
  const { programs: officialPrograms } = useCatalogPrograms();

  const [profile, setProfile] = useState<CandidateProfile | null>(null);
  const [recommendations, setRecommendations] = useState<
    OrientationRecommendation[]
  >([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        setIsLoading(true);
        setError(null);

        const candidateProfile = await candidateService.getProfile();
        setProfile(candidateProfile);

        const recs =
          await candidateService.getRecommendations(candidateProfile);
        setRecommendations(recs);
      } catch (err) {
        console.error("Erreur de chargement des recommandations :", err);
        setError("Impossible de charger vos recommandations pour le moment.");
      } finally {
        setIsLoading(false);
      }
    };

    load();
  }, []);

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        Chargement de vos recommandations...
      </div>
    );
  }

  const hasAcademicData = Boolean(
    profile?.bacSection ||
    profile?.bacAverage !== undefined ||
    profile?.currentLevel ||
    profile?.interests.length,
  );

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4 sm:px-6 lg:px-8">
      <div className="max-w-5xl mx-auto space-y-8">
        {/* En-tête */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 pb-6">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-teal-600 mb-1">
              <Sparkles className="w-4 h-4" />
              Intelligence Artificielle d'Orientation
            </div>

            <h1 className="text-3xl font-extrabold text-navy-900 tracking-tight">
              Recommandations Académiques Personnalisées
            </h1>

            <p className="text-xs sm:text-sm text-slate-600 mt-1 max-w-2xl">
              Découvrez les formations correspondant aux informations de votre
              profil académique.
            </p>
          </div>

          <button
            onClick={() => onNavigate("programs")}
            className="px-4 py-2 rounded-xl bg-slate-200 hover:bg-slate-300 text-navy-900 font-semibold text-xs transition shrink-0"
          >
            Comparer dans le catalogue
          </button>
        </div>

        {/* Erreur */}
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-4 flex items-center gap-3 text-sm text-red-800">
            <AlertCircle className="w-5 h-5 shrink-0" />
            {error}
          </div>
        )}

        {/* Avertissement */}
        <div className="bg-sky-50 border border-sky-200 rounded-xl p-4 flex items-start gap-3 text-xs text-sky-900">
          <ShieldCheck className="w-5 h-5 text-sky-600 shrink-0 mt-0.5" />
          <p className="leading-relaxed">
            Les recommandations sont des aides à l'orientation et ne constituent
            pas une décision d'admission.
            <strong>
              {" "}
              L'admission officielle reste soumise à l'évaluation du dossier et
              à la décision du jury académique.
            </strong>
          </p>
        </div>

        {/* Profil incomplet */}
        {!error && !hasAcademicData && (
          <div className="bg-amber-50 border border-amber-200 rounded-xl p-5">
            <h3 className="font-bold text-amber-900 text-sm mb-2">
              Votre profil académique est incomplet
            </h3>
            <p className="text-xs text-amber-800 mb-4">
              Renseignez votre parcours académique pour permettre une
              orientation pertinente. Aucune spécialité ni aucun score ne sera
              attribué arbitrairement.
            </p>
            <button
              onClick={() => onNavigate("profile")}
              className="px-4 py-2 rounded-xl bg-amber-700 text-white text-xs font-bold"
            >
              Compléter mon profil
            </button>
          </div>
        )}

        {/* Liste des recommandations */}
        {!error && recommendations.length > 0 && (
          <div className="space-y-6">
            {recommendations.map((rec, index) => {
              const officialProgram = officialPrograms.find(
                (p) => p.code === rec.program.code,
              );

              return (
                <div
                  key={rec.programId}
                  className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-xs"
                >
                  <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4 mb-4">
                    <div>
                      <div className="flex items-center gap-2 mb-2">
                        <span className="text-[10px] font-bold px-2.5 py-0.5 rounded bg-sky-100 text-sky-800">
                          {rec.program.institution} &bull; {rec.program.level}
                        </span>

                        {index === 0 && (
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 flex items-center gap-1">
                            <Award className="w-3 h-3" />
                            Meilleure correspondance
                          </span>
                        )}
                      </div>

                      <h3 className="text-xl font-bold text-navy-900">
                        {rec.program.name}
                      </h3>

                      <p className="text-xs text-slate-500 mt-1">
                        {rec.program.duration} &bull;{" "}
                        {formatTuition(
                          officialProgram ?? {
                            ...rec.program,
                            tuitionPerYearTND: null,
                          },
                        )}
                      </p>
                    </div>

                    <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 px-4 py-2 rounded-xl shrink-0">
                      <span className="text-xs text-slate-500">Affinité :</span>
                      <span className="text-xl font-extrabold text-navy-900">
                        {rec.compatibilityScore}%
                      </span>
                    </div>
                  </div>

                  <div className="space-y-4 my-5 text-xs text-slate-700">
                    <div className="bg-slate-50 p-4 rounded-xl border border-slate-100 space-y-2">
                      <h4 className="font-bold text-navy-900 uppercase text-[11px]">
                        Pourquoi cette recommandation ?
                      </h4>

                      <ul className="space-y-1.5">
                        {rec.reasons.map((reason, i) => (
                          <li key={i} className="flex items-start gap-2">
                            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                            <span>{reason}</span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <h4 className="font-bold text-slate-500 uppercase text-[10px] mb-1">
                          Forces académiques
                        </h4>
                        <p className="text-slate-800 font-medium">
                          {rec.academicStrengths.join(", ") ||
                            "Non renseignées"}
                        </p>
                      </div>

                      <div>
                        <h4 className="font-bold text-slate-500 uppercase text-[10px] mb-1">
                          Débouchés
                        </h4>
                        <p className="text-slate-800 font-medium">
                          {rec.careerMatch}
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-slate-100 flex flex-col sm:flex-row items-center justify-between gap-3">
                    <p className="text-xs text-slate-500 font-medium">
                      {rec.suggestedAction}
                    </p>

                    <button
                      onClick={() => onNavigate("pre-registration")}
                      className="px-5 py-2.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white font-bold text-xs shadow-xs transition flex items-center justify-center gap-1.5"
                    >
                      Postuler à cette formation
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Aucune recommandation */}
        {!error && hasAcademicData && recommendations.length === 0 && (
          <div className="bg-white border border-slate-200 rounded-2xl p-8 text-center">
            <Sparkles className="w-10 h-10 text-slate-400 mx-auto mb-3" />
            <h3 className="text-lg font-bold text-navy-900 mb-2">
              Aucune recommandation disponible
            </h3>
            <p className="text-sm text-slate-500">
              Le moteur de recommandation n'a pas encore fourni de résultats
              réels pour votre profil.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
