/** Identifies grade and learning area. Returns null when the evidence is missing or conflicting; it never guesses. */
export type Classification = { grade: string | null; learningArea: string | null };

export const GRADES = ["PP1", "PP2", ...Array.from({ length: 12 }, (_, i) => `Grade ${i + 1}`)];

// Longer phrases are listed first so "Computer Science" is not read as another subject.
const AREAS: Array<[string, string[]]> = [
  ["Fasihi ya Kiswahili", ["fasihi ya kiswahili", "fasihi"]],
  ["Christian Religious Education", ["christian religious education", "cre"]],
  ["Islamic Religious Education", ["islamic religious education", "ire"]],
  ["Hindu Religious Education", ["hindu religious education", "hre"]],
  ["Agriculture and Nutrition", ["agriculture and nutrition", "agriculture nutrition", "agriculture"]],
  ["Creative Arts and Sports", ["creative arts and sports", "creative arts sports"]],
  ["Creative Activities", ["creative activities"]],
  ["Creative Arts", ["creative arts"]],
  ["Environmental Activities", ["environmental activities"]],
  ["Integrated Science", ["integrated science"]],
  ["Computer Science", ["computer science"]],
  ["Home Science", ["home science"]],
  ["Physical Education", ["physical and health education", "physical health education", "physical education", "physical health", "pe"]],
  ["Health Education", ["health education"]],
  ["Social Studies", ["social studies"]],
  ["Pre-Technical Studies", ["pre technical studies", "pre technical"]],
  ["Business Studies", ["business studies"]],
  ["Life Skills", ["life skills"]],
  ["Visual Arts", ["visual arts"]],
  ["Fine Arts", ["fine arts"]],
  ["Theatre and Film", ["theatre and film", "theater and film"]],
  ["Sports and Recreation", ["sports and recreation"]],
  ["Power Mechanics", ["power mechanics"]],
  ["Metalwork", ["metal technology", "metalwork"]],
  ["Woodwork", ["wood technology", "woodwork"]],
  ["Electricity", ["electricity"]],
  ["Marine & Fisheries Technology", ["marine and fisheries technology", "marine fisheries technology"]],
  ["Media Technology", ["media technology"]],
  ["Computer Studies", ["computer studies"]],
  ["Information Communication Technology", ["information communication technology", "ict"]],
  ["General Science", ["general science"]],
  ["Core Mathematics", ["core mathematics"]],
  ["Essential Mathematics", ["essential mathematics"]],
  ["History and Citizenship", ["history and citizenship"]],
  ["Community Service Learning", ["community service learning"]],
  ["Literature in English", ["literature in english"]],
  ["Mandarin Chinese", ["mandarin chinese"]],
  ["Indigenous Languages", ["indigenous languages", "indigenous language"]],
  ["Aviation Technology", ["aviation technology"]],
  ["Building Construction", ["building construction"]],
  ["Electrical Technology", ["electrical technology"]],
  ["Mathematics", ["mathematics", "mathematical activities", "maths"]],
  ["English", ["english"]],
  ["Kiswahili", ["kiswahili"]],
  ["Arabic", ["arabic"]],
  ["French", ["french"]],
  ["German", ["german"]],
  ["Chinese", ["chinese", "mandarin"]],
  ["Biology", ["biology"]],
  ["Chemistry", ["chemistry"]],
  ["Physics", ["physics"]],
  ["Music and Dance", ["music and dance", "music"]],
];

export const LEARNING_AREAS = AREAS.map(([name]) => name).sort();

const normalise = (value: string) => ` ${value.toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim()} `;

function gradesIn(value: string): string[] {
  const text = normalise(value);
  const found = new Set<string>();
  for (const m of Array.from(text.matchAll(/ pp ?([12])(?= )/g))) found.add(`PP${m[1]}`);
  for (const m of Array.from(text.matchAll(/ (?:grade|gredi) ?(1[0-2]|[1-9])(?= )/g))) found.add(`Grade ${m[1]}`);
  return Array.from(found);
}

function areasIn(value: string): string[] {
  let text = normalise(value);
  const found: string[] = [];
  for (const [area, aliases] of AREAS) {
    for (const alias of aliases) {
      if (!text.includes(` ${alias} `)) continue;
      if (!found.includes(area)) found.push(area);
      text = text.split(` ${alias} `).join(" | ");
    }
  }
  return found;
}

export function classify(fileName: string, folderPath: string, openingText: string): Classification {
  // The most specific evidence wins; a source with several different answers is ambiguous.
  const pick = (find: (value: string) => string[]) => {
    const sources = [fileName.replace(/\.[a-z0-9]{2,5}$/i, ""), ...folderPath.split("/").reverse(), openingText.slice(0, 600)];
    for (const source of sources) {
      const found = find(source);
      if (found.length) return found.length === 1 ? found[0] : null;
    }
    return null;
  };
  return { grade: pick(gradesIn), learningArea: pick(areasIn) };
}
