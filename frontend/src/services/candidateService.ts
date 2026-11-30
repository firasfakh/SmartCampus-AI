import { api } from "./api";
import { authService } from "./authService";
import { CandidateProfile, OrientationRecommendation } from "../types";

interface ApiCandidateProfile {
  user_id: string;
  first_name: string | null;
  last_name: string | null;
  phone: string | null;
  academic_profile: {
    current_level: string | null;
    current_institution_name: string | null;
    grade_average: string | null;
    grade_scale: string | null;
  } | null;
  educations: Array<{
    id: string;
    institution_name: string;
    qualification: string;
    field_of_study: string | null;
    start_year: number | null;
    completion_year: number | null;
  }>;
}

export const candidateService = {
  async getProfile(): Promise<CandidateProfile> {
    const user = await authService.getCurrentUser();

    if (!user || user.role !== "candidate") {
      throw new Error("Utilisateur candidat non authentifié.");
    }

    const raw = await api.get<ApiCandidateProfile>("/candidates/me");

    if (raw.user_id !== user.id) {
      throw new Error("Le profil reçu ne correspond pas au compte connecté.");
    }

    const average = raw.academic_profile?.grade_average;

    return {
      id: raw.user_id,
      userId: raw.user_id,
      firstName: raw.first_name || user.firstName || "",
      lastName: raw.last_name || user.lastName || "",
      email: user.email,
      phone: raw.phone || "",
      currentLevel: raw.academic_profile?.current_level || "",
      higherEducationInstitution:
        raw.academic_profile?.current_institution_name || "",
      bacAverage:
        average !== null && average !== undefined ? Number(average) : undefined,
      interests: [],
      preferredSubjects: [],
      careerGoals: "",
      completenessPercentage: calculateCompleteness({
        firstName: raw.first_name || user.firstName || "",
        lastName: raw.last_name || user.lastName || "",
        phone: raw.phone || "",
        currentLevel: raw.academic_profile?.current_level || "",
        bacAverage:
          average !== null && average !== undefined
            ? Number(average)
            : undefined,
      }),
    };
  },

  async updateProfile(
    updates: Partial<CandidateProfile>,
  ): Promise<CandidateProfile> {
    const body = {
      first_name: updates.firstName,
      last_name: updates.lastName,
      phone: updates.phone,
      current_level: updates.currentLevel,
      current_institution_name: updates.higherEducationInstitution,
    };

    const cleanBody = Object.fromEntries(
      Object.entries(body).filter(([, value]) => value !== undefined),
    );

    await api.put("/candidates/me", cleanBody);

    // Recharger les données réellement enregistrées.
    return this.getProfile();
  },

  async getRecommendations(
    _profile: CandidateProfile,
  ): Promise<OrientationRecommendation[]> {
    // Aucune recommandation fictive : le moteur de recommandation
    // doit être connecté à un véritable service backend.
    return [];
  },

  async listCandidatesForResponsible(): Promise<CandidateProfile[]> {
    const rows = await api.get<
      Array<{
        user_id: string;
        first_name: string | null;
        last_name: string | null;
        phone: string | null;
      }>
    >("/candidates/");

    return rows.map((row) => ({
      id: row.user_id,
      userId: row.user_id,
      firstName: row.first_name || "",
      lastName: row.last_name || "",
      email: "",
      phone: row.phone || "",
      currentLevel: "",
      interests: [],
      preferredSubjects: [],
      careerGoals: "",
      completenessPercentage: 0,
    }));
  },
};

function calculateCompleteness(profile: {
  firstName: string;
  lastName: string;
  phone: string;
  currentLevel: string;
  bacAverage?: number;
}): number {
  const fields = [
    profile.firstName,
    profile.lastName,
    profile.phone,
    profile.currentLevel,
    profile.bacAverage,
  ];

  const filled = fields.filter(
    (value) => value !== undefined && value !== null && value !== "",
  ).length;

  return Math.round((filled / fields.length) * 100);
}
