/**
 * Guards curriculum text before it is used to build a Scheme of Work, Lesson Plan or assessment.
 *
 * Curriculum text must come from a real curriculum design (PDF, Word or text). A saved web page, a
 * page's CSS or a navigation listing is not curriculum content, and building documents from it
 * produces rows of code. We reject such text instead of trying to clean it: a web page with its
 * styles removed is still a page of menus, not a curriculum design.
 */

export type CurriculumTextCheck =
  | { ok: true }
  | { ok: false; reason: "too_short" | "markup" | "no_structure"; message: string };

const MIN_CHARACTERS = 200;

/** Signs of HTML, CSS or script text. Ordinary curriculum wording does not contain these. */
const MARKUP_SIGNS = /<\s*\/?\s*(?:style|script|html|head|body|iframe|svg|link|meta)\b|<!--|-->|!important|sourceURL=|--wp--|\bwp-block-|\bwp-content\b|\bwp-includes\b/i;

/** Words every KICD curriculum design table uses. At least two kinds must be present. */
const STRUCTURE_SIGNS: RegExp[] = [
  /\bstrands?\b/i,
  /\bsub[\s-]*strands?\b/i,
  /\blearning\s+outcomes?\b/i,
  /\blearning\s+experiences?\b/i,
  /\bkey\s+inquiry\s+questions?\b/i,
];

const braceDensity = (text: string) => {
  const braces = (text.match(/[{}]/g) ?? []).length;
  return { braces, perThousand: (braces / text.length) * 1000 };
};

export function validateCurriculumText(text: string | null | undefined): CurriculumTextCheck {
  const value = (text ?? "").trim();
  if (value.length < MIN_CHARACTERS) {
    return { ok: false, reason: "too_short", message: "The curriculum source has too little text to build a document from. Upload the actual curriculum design file." };
  }
  const density = braceDensity(value);
  if (MARKUP_SIGNS.test(value) || (density.braces >= 20 && density.perThousand > 5)) {
    return { ok: false, reason: "markup", message: "The curriculum source contains web-page code (HTML or CSS), not curriculum text. Upload the actual curriculum design PDF or Word file." };
  }
  if (STRUCTURE_SIGNS.filter(sign => sign.test(value)).length < 2) {
    return { ok: false, reason: "no_structure", message: "The curriculum source has no recognisable strands, learning outcomes or learning experiences. Upload the actual curriculum design file." };
  }
  return { ok: true };
}
