// SmartCampus AI — Types & Models

export type UserRole =
  | "visitor"
  | "candidate"
  | "academic_iit"
  | "academic_isb"
  | "interview_resp"
  | "direction"
  | "admin";

export type Institution = "IIT" | "ISB";

export type LanguageCode = "fr" | "ar_tn" | "arabizi" | "en";

// ============================================================
// AUTHENTIFICATION
// ============================================================

export interface User {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  role: UserRole;
  /** Rôle tel que renvoyé par l'API. */
  backendRole?: string;
  institution?: Institution;
  avatarUrl?: string;
}

export interface AuthState {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
}

// ============================================================
// FORMATIONS
// ============================================================

export interface Program {
  id: string;
  name: string;
  shortName: string;
  code: string;
  institution: Institution;
  level: "Licence" | "Master" | "Ingénieur" | "Doctorat";
  duration: string;
  description: string;
  prerequisites: string[];
  careerOpportunities: string[];
  curriculumHighlights: string[];

  /**
   * Frais de scolarité annuels officiels.
   * null : aucun tarif officiel disponible.
   */
  tuitionPerYearTND: number | null;
  tuitionCurrency?: string;

  /** Identifiant numérique côté API. */
  apiId?: number;
  featured?: boolean;
}

// ============================================================
// ASSISTANT IA
// ============================================================

export interface SourceCitation {
  documentTitle: string;
  section: string;
  snippet: string;
  url?: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp: string;
  language?: LanguageCode;
  audioUrl?: string;
  audioDuration?: number;
  citations?: SourceCitation[];
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messages: Message[];
  candidateProfileContext?: Partial<CandidateProfile>;
}

// ============================================================
// PROFIL CANDIDAT
// ============================================================

export interface CandidateProfile {
  id: string;
  userId: string;
  firstName: string;
  lastName: string;
  email: string;
  phone: string;
  governorate?: string;

  currentLevel: string;

  bacSection?:
    | "Mathématiques"
    | "Sciences Expérimentales"
    | "Sciences Techniques"
    | "Informatique"
    | "Économie et Gestion"
    | "Lettres"
    | "Autre";

  bacYear?: number;
  bacAverage?: number;

  higherEducationLevel?: string;
  higherEducationInstitution?: string;

  interests: string[];
  preferredSubjects: string[];
  careerGoals: string;

  targetInstitution?: Institution;
  targetProgramId?: string;

  completenessPercentage: number;
}

// ============================================================
// ORIENTATION
// ============================================================

export interface OrientationRecommendation {
  programId: string;
  program: Program;
  compatibilityScore: number;
  reasons: string[];
  prerequisitesMet: boolean;
  academicStrengths: string[];
  careerMatch: string;
  suggestedAction: string;
}

// ============================================================
// DOCUMENTS CANDIDAT
// ============================================================

export type CandidateDocumentType =
  | "cin"
  | "bac_transcript"
  | "bac_diploma"
  | "higher_ed_transcripts"
  | "cv"
  | "motivation_letter";

export type CandidateDocumentStatus =
  | "pending"
  | "verified"
  | "rejected"
  | "supplement_needed";

export interface CandidateDocument {
  id: string;
  candidateId: string;

  documentType: CandidateDocumentType;

  name: string;
  fileName: string;
  fileSize: number;
  uploadedAt: string;

  /**
   * Correspondance frontend/backend :
   * pending  -> pending
   * accepted -> verified
   * rejected -> rejected
   */
  status: CandidateDocumentStatus;

  rejectionReason?: string;
}

// ============================================================
// PRÉINSCRIPTION
// ============================================================

export type PreRegistrationStatus =
  | "draft"
  | "submitted"
  | "under_review"
  | "supplement_requested"
  | "accepted"
  | "rejected";

export interface PreRegistrationDossier {
  id: string;
  candidateId: string;

  candidateName: string;
  candidateEmail: string;

  institution: Institution;
  programId: string;
  programName: string;

  status: PreRegistrationStatus;

  submittedAt?: string;
  reviewedAt?: string;
  reviewerNotes?: string;

  personalInfoCompleted: boolean;
  academicInfoCompleted: boolean;

  documentsUploadedCount: number;
  documentsRequiredCount: number;
}

// ============================================================
// TYPES QCM
// ============================================================

export interface QCMQuestion {
  id: string;
  question: string;
  options: string[];
  correctOptionIndex?: number;
  category: "Technique" | "Logique" | "Anglais" | "Culture Générale / Business";
}

export interface QCMTest {
  id: string;
  candidateId: string;
  targetProgramId: string;
  programName: string;
  institution: Institution;
  durationMinutes: number;
  questions: QCMQuestion[];
  status: "not_started" | "in_progress" | "completed";
  answers: Record<string, number>;
  score?: number;
  strengths?: string[];
  improvements?: string[];
  completedAt?: string;
}

// ============================================================
// RENDEZ-VOUS
// ============================================================

export interface Appointment {
  id: string;
  candidateId: string;
  candidateName: string;
  candidateEmail: string;
  candidatePhone?: string;
  programName: string;
  institution: Institution;
  date: string;
  timeSlot: string;
  modality: "in_person" | "online_video";
  locationOrLink: string;
  status: "scheduled" | "confirmed" | "completed" | "cancelled";
  notes?: string;
}

// ============================================================
// ENTRETIENS
// ============================================================

export interface InterviewRecord {
  id: string;
  candidateId: string;
  candidateName: string;
  candidateEmail: string;
  programName: string;
  institution: Institution;
  appointmentId: string;
  scheduledDate: string;
  scheduledTime: string;
  interviewerName: string;
  status: "scheduled" | "completed" | "in_evaluation";

  qcmScore?: number;
  qcmStrengths?: string[];
  conversationSummary?: string;

  motivationScore?: number;
  academicPotentialScore?: number;
  communicationScore?: number;

  observations?: string;

  decision:
    | "pending"
    | "admitted"
    | "conditionally_admitted"
    | "refused"
    | "supplement_requested";

  decisionRationale?: string;
}

// ============================================================
// STATISTIQUES DIRECTION
// ============================================================

export interface DirectionMetrics {
  totalConversations: number;
  totalCandidates: number;
  totalPreRegistrations: number;
  totalInterviewsCompleted: number;
  finalAdmissionsCount: number;

  iitCandidatesCount: number;
  isbCandidatesCount: number;

  iitPreRegistrationsCount: number;
  isbPreRegistrationsCount: number;

  conversionRate: number;

  topPrograms: {
    name: string;
    institution: Institution;
    candidateCount: number;
  }[];

  funnelStages: {
    name: string;
    count: number;
    percentage: number;
  }[];

  ragUsageCount: number;
  averageResponseTimeSeconds: number;
}
