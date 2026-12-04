export type CurriculumLookup = {
  status: "verified" | "upload_required";
  grade: string;
  subject: string;
  sourceDocument: string;
  sourceUrl: string;
  readerUrl: string;
  version: string;
  section: string;
  cacheKey: string;
  message: string;
  content: null;
};

type Source = Omit<CurriculumLookup, "status" | "grade" | "subject" | "cacheKey" | "message" | "content"> & { grade: string; subject: string };

const KICD_INDEX = "https://kicd.ac.ke/cbc-materials/curriculum-designs/";
const KICD_JUNIOR = "https://kicd.ac.ke/cbc-materials/curriculum-designs/junior-school-designs/";

// These are the official online-reader entries published by KICD. The reader documents
// currently require owner/editor download permission, so NEXUS must not pretend to have
// extracted their wording. An authorised curriculum upload can populate the same cache key.
const SOURCES: Source[] = [
  { grade: "Grade 7", subject: "CRE", sourceDocument: "Grade 7 Christian Religious Education Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1Vx6Y8lWUiSpWO-MBO58nEOtPlFDM7JA3/preview", version: "KICD online reader · current listing", section: "Grade 7 / Christian Religious Education" },
  { grade: "Grade 8", subject: "English", sourceDocument: "Grade 8 English Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1WmQXD4FTiFrInrCQMu1w-cjmPPaLEvw5/preview", version: "KICD online reader · current listing", section: "Grade 8 / English" },
  { grade: "Grade 9", subject: "Mathematics", sourceDocument: "Grade 9 Mathematics Curriculum Design", sourceUrl: KICD_INDEX, readerUrl: "https://drive.google.com/file/d/1HgntYl8nS1zydy8k00KrjEt_zJiMqISL/preview", version: "KICD online reader · current listing", section: "Grade 9 / Mathematics" },
];

const normalizeSubject = (subject: string) => subject.toLowerCase().replace(/christian religious education|christian religious|cre/g, "cre").replace(/[^a-z0-9]/g, "");
const normalizeGrade = (grade: string) => grade.toLowerCase().replace(/[^0-9]/g, "");

export function lookupKicdCurriculum(grade: string, subject: string): CurriculumLookup {
  const source = SOURCES.find(item => normalizeGrade(item.grade) === normalizeGrade(grade) && normalizeSubject(item.subject) === normalizeSubject(subject));
  const selected = source ?? { grade, subject, sourceDocument: "Matching KICD curriculum design", sourceUrl: KICD_INDEX, readerUrl: KICD_JUNIOR, version: "Not resolved", section: `${grade} / ${subject}` };
  const cacheKey = `kicd:${normalizeGrade(selected.grade)}:${normalizeSubject(selected.subject)}`;
  return {
    status: "upload_required",
    ...selected,
    cacheKey,
    content: null,
    message: "The official KICD reader is identified, but its document text is not available for permitted server extraction. Upload the authorised curriculum design to verify this document before generation.",
  };
}
