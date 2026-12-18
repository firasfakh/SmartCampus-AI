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
  tuitionPerYearTND: number | null;
  tuitionCurrency?: string;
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

// ============================================================
// DOCUMENTS OFFICIELS — SA-42
// ============================================================

export type OfficialDocumentCategory =
  | "programs"
  | "admission_conditions"
  | "faq"
  | "procedures"
  | "brochures"
  | "institutional";

export type OfficialDocumentStatus = "draft" | "published" | "archived";

export interface OfficialDocumentVersion {
  id: string;
  document_id: string;
  version_number: number;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  checksum_sha256: string | null;
  uploaded_by_user_id: string;
  uploaded_at: string;
}

export interface OfficialDocument {
  id: string;
  title: string;
  description: string | null;
  category: OfficialDocumentCategory;
  status: OfficialDocumentStatus;
  institution_id: number;
  program_id: number | null;
  created_by_user_id: string;
  updated_by_user_id: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  versions: OfficialDocumentVersion[];
}

// ============================================================
// EXTRACTION DE TEXTE — SA-44
// ============================================================

export type OfficialDocumentExtractionStatus = "success" | "empty" | "partial";

export type OfficialDocumentExtractionMethod = "native" | "ocr" | "hybrid";

export interface OfficialDocumentExtractedPage {
  page: number;
  source: "native" | "ocr" | "empty";
  ocr_attempted?: boolean;
  text: string;
  ocr_confidence: number | null;
  word_count: number | null;
  warnings: string[];
}

export interface OfficialDocumentTextExtraction {
  document_id: string;
  version_id: string;
  filename: string;
  status: OfficialDocumentExtractionStatus;
  text: string;
  page_count: number | null;
  warnings: string[];
  extraction_method?: OfficialDocumentExtractionMethod;
  ocr_used?: boolean;
  ocr_pages?: number[];
  ocr_attempted_pages?: number[];
  ocr_confidence?: number | null;
  pages?: OfficialDocumentExtractedPage[];
}
