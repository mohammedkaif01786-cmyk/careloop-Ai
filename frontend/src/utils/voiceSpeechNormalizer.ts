import type { ConversationTurnResponse } from "../types/api.ts";
import { getUiCopy } from "./i18n.ts";
import type { SpeechLocale } from "./voiceController.ts";

export type ExpectedInputField =
  | "full_name"
  | "dob"
  | "phone"
  | "specialty"
  | "preferred_date"
  | "consent"
  | "confirmation"
  | "general";

const UNICODE_DIGIT_RANGES: Array<[number, number]> = [
  [0x0966, 0x096f], // Devanagari (Hindi / Marathi)
  [0x0ce6, 0x0cef], // Kannada
  [0x0660, 0x0669], // Arabic-Indic
  [0x06f0, 0x06f9], // Extended Arabic-Indic (Urdu / Persian)
  [0x0c66, 0x0c6f], // Telugu
  [0x0be6, 0x0bef], // Tamil
  [0x0d66, 0x0d6f], // Malayalam
];

/** Convert native-script Unicode decimal digits (Devanagari, Kannada, Urdu, etc.) to ASCII 0-9. */
export function normalizeUnicodeDigits(input: string): string {
  if (!input) return input;
  let out = "";
  for (let i = 0; i < input.length; i += 1) {
    const code = input.charCodeAt(i);
    let mapped = false;
    for (const [start, end] of UNICODE_DIGIT_RANGES) {
      if (code >= start && code <= end) {
        out += String(code - start);
        mapped = true;
        break;
      }
    }
    if (!mapped) {
      out += input[i];
    }
  }
  return out;
}

/** Determine what backend field the receptionist is currently expecting from trusted state. */
export function resolveExpectedField(
  response: ConversationTurnResponse | null,
): ExpectedInputField {
  if (!response) return "general";
  const stage = response.session_state.workflow_stage;
  if (response.session_state.consent_status !== "granted" || stage === "CONSENT") {
    return "consent";
  }
  if (stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") {
    return "confirmation";
  }
  if (stage === "DEPARTMENT_SELECTION") {
    return "specialty";
  }
  if (stage === "SLOT_SELECTION") {
    return "preferred_date";
  }
  const missing = response.missing_fields ?? [];
  if (stage === "REGISTRATION") {
    if (missing.includes("phone") && !missing.includes("full_name") && !missing.includes("dob")) {
      return "phone";
    }
    if (missing.includes("dob") && !missing.includes("full_name")) {
      return "dob";
    }
    if (missing.includes("full_name")) {
      return "full_name";
    }
    if (missing.includes("phone")) {
      return "phone";
    }
  }
  return "general";
}

/** Format an ISO date (YYYY-MM-DD) or ISO timestamp into Indian DD-MM-YYYY (Asia/Kolkata). */
export function formatDateDDMMYYYY(raw: string | null | undefined): string {
  if (!raw || !raw.trim()) return "—";
  const trimmed = raw.trim();
  const isoMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (isoMatch) {
    return `${isoMatch[3]}-${isoMatch[2]}-${isoMatch[1]}`;
  }
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) {
    return trimmed;
  }
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).formatToParts(parsed);
  const dd = parts.find((p) => p.type === "day")?.value ?? "01";
  const mm = parts.find((p) => p.type === "month")?.value ?? "01";
  const yyyy = parts.find((p) => p.type === "year")?.value ?? "2026";
  return `${dd}-${mm}-${yyyy}`;
}

const SPOKEN_DAY_MAP: Record<string, number> = {
  "1": 1, "1st": 1, first: 1, one: 1,
  "2": 2, "2nd": 2, second: 2, two: 2,
  "3": 3, "3rd": 3, third: 3, three: 3,
  "4": 4, "4th": 4, fourth: 4, four: 4,
  "5": 5, "5th": 5, fifth: 5, five: 5,
  "6": 6, "6th": 6, sixth: 6, six: 6,
  "7": 7, "7th": 7, seventh: 7, seven: 7,
  "8": 8, "8th": 8, eighth: 8, eight: 8,
  "9": 9, "9th": 9, ninth: 9, nine: 9,
  "10": 10, "10th": 10, tenth: 10, ten: 10,
  "11": 11, "11th": 11, eleventh: 11, eleven: 11,
  "12": 12, "12th": 12, twelfth: 12, twelve: 12,
  "13": 13, "13th": 13, thirteenth: 13, thirteen: 13,
  "14": 14, "14th": 14, fourteenth: 14, fourteen: 14,
  "15": 15, "15th": 15, fifteenth: 15, fifteen: 15,
  "16": 16, "16th": 16, sixteenth: 16, sixteen: 16,
  "17": 17, "17th": 17, seventeenth: 17, seventeen: 17,
  "18": 18, "18th": 18, eighteenth: 18, eighteen: 18,
  "19": 19, "19th": 19, nineteenth: 19, nineteen: 19,
  "20": 20, "20th": 20, twentieth: 20, twenty: 20,
  "21": 21, "21st": 21, "twenty first": 21, "twenty one": 21, "twenty-first": 21, "twenty-one": 21,
  "22": 22, "22nd": 22, "twenty second": 22, "twenty two": 22, "twenty-second": 22, "twenty-two": 22,
  "23": 23, "23rd": 23, "twenty third": 23, "twenty three": 23, "twenty-third": 23, "twenty-three": 23,
  "24": 24, "24th": 24, "twenty fourth": 24, "twenty four": 24, "twenty-fourth": 24, "twenty-four": 24,
  "25": 25, "25th": 25, "twenty fifth": 25, "twenty five": 25, "twenty-fifth": 25, "twenty-five": 25,
  "26": 26, "26th": 26, "twenty sixth": 26, "twenty six": 26, "twenty-sixth": 26, "twenty-six": 26,
  "27": 27, "27th": 27, "twenty seventh": 27, "twenty seven": 27, "twenty-seventh": 27, "twenty-seven": 27,
  "28": 28, "28th": 28, "twenty eighth": 28, "twenty eight": 28, "twenty-eighth": 28, "twenty-eight": 28,
  "29": 29, "29th": 29, "twenty ninth": 29, "twenty nine": 29, "twenty-ninth": 29, "twenty-nine": 29,
  "30": 30, "30th": 30, thirtieth: 30, thirty: 30,
  "31": 31, "31st": 31, "thirty first": 31, "thirty one": 31, "thirty-first": 31, "thirty-one": 31,
};

const MONTH_CANONICAL: Record<string, { num: number; label: string }> = {
  jan: { num: 1, label: "January" },
  january: { num: 1, label: "January" },
  feb: { num: 2, label: "February" },
  february: { num: 2, label: "February" },
  mar: { num: 3, label: "March" },
  march: { num: 3, label: "March" },
  apr: { num: 4, label: "April" },
  april: { num: 4, label: "April" },
  may: { num: 5, label: "May" },
  jun: { num: 6, label: "June" },
  june: { num: 6, label: "June" },
  jul: { num: 7, label: "July" },
  july: { num: 7, label: "July" },
  aug: { num: 8, label: "August" },
  august: { num: 8, label: "August" },
  sep: { num: 9, label: "September" },
  sept: { num: 9, label: "September" },
  september: { num: 9, label: "September" },
  oct: { num: 10, label: "October" },
  october: { num: 10, label: "October" },
  nov: { num: 11, label: "November" },
  november: { num: 11, label: "November" },
  dec: { num: 12, label: "December" },
  december: { num: 12, label: "December" },
  // Hindi & Kannada month names
  "जनवरी": { num: 1, label: "January" },
  "फरवरी": { num: 2, label: "February" },
  "फ़रवरी": { num: 2, label: "February" },
  "मार्च": { num: 3, label: "March" },
  "अप्रैल": { num: 4, label: "April" },
  "मई": { num: 5, label: "May" },
  "जून": { num: 6, label: "June" },
  "जुलाई": { num: 7, label: "July" },
  "अगस्त": { num: 8, label: "August" },
  "सितंबर": { num: 9, label: "September" },
  "सितम्बर": { num: 9, label: "September" },
  "अक्टूबर": { num: 10, label: "October" },
  "अक्तूबर": { num: 10, label: "October" },
  "नवंबर": { num: 11, label: "November" },
  "नवम्बर": { num: 11, label: "November" },
  "दिसंबर": { num: 12, label: "December" },
  "दिसम्बर": { num: 12, label: "December" },
  "ಜನವರಿ": { num: 1, label: "January" },
  "ಫೆಬ್ರವರಿ": { num: 2, label: "February" },
  "ಮಾರ್ಚ್": { num: 3, label: "March" },
  "ಏಪ್ರಿಲ್": { num: 4, label: "April" },
  "ಮೇ": { num: 5, label: "May" },
  "ಜೂನ್": { num: 6, label: "June" },
  "ಜುಲೈ": { num: 7, label: "July" },
  "ಆಗಸ್ಟ್": { num: 8, label: "August" },
  "ಸೆಪ್ಟೆಂಬರ್": { num: 9, label: "September" },
  "ಅಕ್ಟೋಬರ್": { num: 10, label: "October" },
  "ನವೆಂಬರ್": { num: 11, label: "November" },
  "ಡಿಸೆಂಬರ್": { num: 12, label: "December" },
};

const TTS_MONTH_NAMES: Record<"en" | "hi" | "kn", string[]> = {
  en: [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
  ],
  hi: [
    "", "जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
  ],
  kn: [
    "", "ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್",
    "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್",
  ],
};

/**
 * Pronounce numeric dates (DD-MM-YYYY, DD/MM/YYYY, YYYY-MM-DD) with natural month names
 * in the active language for TTS playback while keeping UI/display formats DD-MM-YYYY.
 */
export function formatDatesForNaturalSpeech(text: string, locale: string = "en-IN"): string {
  if (!text) return text;
  const base: "en" | "hi" | "kn" = locale.toLowerCase().startsWith("hi")
    ? "hi"
    : locale.toLowerCase().startsWith("kn")
      ? "kn"
      : "en";
  const months = TTS_MONTH_NAMES[base];

  const withIso = text.replace(/\b((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})\b/g, (full, yRaw, mRaw, dRaw) => {
    const year = Number(yRaw);
    const month = Number(mRaw);
    const day = Number(dRaw);
    if (month < 1 || month > 12 || day < 1 || day > 31) return full;
    return `${day} ${months[month]} ${year}`;
  });

  const withDates = withIso.replace(/(?<!\d)(\d{1,2})[/-](\d{1,2})[/-]((?:19|20)\d{2})(?!\d)/g, (full, dRaw, mRaw, yRaw) => {
    const day = Number(dRaw);
    const month = Number(mRaw);
    const year = Number(yRaw);
    if (month < 1 || month > 12 || day < 1 || day > 31) return full;
    return `${day} ${months[month]} ${year}`;
  });

  if (base === "hi") {
    return withDates
      .replace(/\b(\d{1,2}:\d{2})\s*AM\b/gi, "$1 सुबह")
      .replace(/\b(\d{1,2}:\d{2})\s*PM\b/gi, "$1 दोपहर")
      .replace(/\bIST\b/g, "भारतीय समय");
  }
  if (base === "kn") {
    return withDates
      .replace(/\b(\d{1,2}:\d{2})\s*AM\b/gi, "$1 ಬೆಳಿಗ್ಗೆ")
      .replace(/\b(\d{1,2}:\d{2})\s*PM\b/gi, "$1 ಮಧ್ಯಾಹ್ನ")
      .replace(/\bIST\b/g, "ಭಾರತೀಯ ಸಮಯ");
  }
  return withDates;
}

const ONES_AND_TEENS: Record<string, number> = {
  zero: 0, oh: 0,
  one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9,
  ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15,
  sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19,
};

const TENS_MAP: Record<string, number> = {
  twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90,
};

function parseSubHundred(tokens: string[]): number | null {
  if (tokens.length === 0) return null;
  if (tokens.length === 1) {
    const t = tokens[0];
    if (t in ONES_AND_TEENS) return ONES_AND_TEENS[t];
    if (t in TENS_MAP) return TENS_MAP[t];
    if (/^\d{1,2}$/.test(t)) return Number(t);
    return null;
  }
  if (tokens.length === 2) {
    if (tokens[0] === "zero" || tokens[0] === "oh") {
      return tokens[1] in ONES_AND_TEENS && ONES_AND_TEENS[tokens[1]] < 10
        ? ONES_AND_TEENS[tokens[1]]
        : null;
    }
    const tens = TENS_MAP[tokens[0]];
    const ones = ONES_AND_TEENS[tokens[1]];
    if (tens !== undefined && ones !== undefined && ones >= 1 && ones <= 9) {
      return tens + ones;
    }
  }
  return null;
}

export function parseSpokenYear(rawYear: string): number | null {
  const cleaned = normalizeUnicodeDigits(rawYear).trim().toLowerCase().replace(/-/g, " ");
  if (/^(19\d{2}|20\d{2})$/.test(cleaned)) {
    return Number(cleaned);
  }
  const tokens = cleaned.split(/\s+/).filter((t) => t && t !== "and");
  if (tokens.length === 0) return null;

  if (tokens[0] === "two" && tokens[1] === "thousand") {
    if (tokens.length === 2) return 2000;
    const rem = parseSubHundred(tokens.slice(2));
    if (rem !== null && rem >= 0 && rem <= 99) return 2000 + rem;
    return null;
  }

  if (tokens[0] === "nineteen" && tokens.length >= 2) {
    const rem = parseSubHundred(tokens.slice(1));
    if (rem !== null && rem >= 0 && rem <= 99) return 1900 + rem;
  }
  if (tokens[0] === "twenty" && tokens.length >= 2) {
    const rem = parseSubHundred(tokens.slice(1));
    if (rem !== null && rem >= 0 && rem <= 99) return 2000 + rem;
  }

  return null;
}

function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (year < 1900 || year > 2099 || month < 1 || month > 12 || day < 1 || day > 31) {
    return false;
  }
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

const DAY_KEYS_PATTERN = Object.keys(SPOKEN_DAY_MAP)
  .sort((a, b) => b.length - a.length)
  .map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
  .join("|");

const MONTH_KEYS_PATTERN = Object.keys(MONTH_CANONICAL)
  .sort((a, b) => b.length - a.length)
  .join("|");

const YEAR_NUMBER_TOKEN =
  "(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)";

const YEAR_PHRASE_PATTERN = `(?:19\\d{2}|20\\d{2}|(?:two\\s+thousand(?:\\s+and)?(?:\\s+${YEAR_NUMBER_TOKEN}(?:[-\\s]+${YEAR_NUMBER_TOKEN})?)?)|(?:(?:nineteen|twenty)\\s+${YEAR_NUMBER_TOKEN}(?:[-\\s]+${YEAR_NUMBER_TOKEN})?))`;

const SPOKEN_DMY_REGEX = new RegExp(
  `(?:^|\\b)(${DAY_KEYS_PATTERN})(?:ನೇ)?(?:\\s+of)?[\\s,.-]+(${MONTH_KEYS_PATTERN})[\\s,.-]+(${YEAR_PHRASE_PATTERN})(?:$|\\b)`,
  "gi",
);

const SPOKEN_MDY_REGEX = new RegExp(
  `(?:^|\\b)(${MONTH_KEYS_PATTERN})\\s+(${DAY_KEYS_PATTERN})(?:ನೇ)?(?:,|\\s)+(${YEAR_PHRASE_PATTERN})(?:$|\\b)`,
  "gi",
);

function isFutureCalendarDate(year: number, month: number, day: number): boolean {
  const now = new Date();
  const candidateUtc = Date.UTC(year, month - 1, day);
  const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return candidateUtc > todayUtc;
}

/** Normalize spoken and numeric dates into Indian DD-MM-YYYY format without guessing invalid dates. */
export function normalizeSpokenDates(
  text: string,
  options: { expectedField?: ExpectedInputField } = {},
): {
  text: string;
  normalizedCount: number;
  invalidDateDetected: boolean;
} {
  let out = normalizeUnicodeDigits(text);
  let normalizedCount = 0;
  let invalidDateDetected = false;
  const isDobExpected = options.expectedField === "dob";

  const formatIfValid = (
    fullMatch: string,
    rawDay: string,
    rawMonth: string,
    rawYear: string,
  ): string => {
    const dayKey = rawDay.trim().toLowerCase().replace(/\s+/g, " ");
    const day = SPOKEN_DAY_MAP[dayKey];
    const monthInfo = MONTH_CANONICAL[rawMonth.trim().toLowerCase()];
    const year = parseSpokenYear(rawYear);
    if (!day || !monthInfo || !year) {
      return fullMatch;
    }
    if (!isValidCalendarDate(year, monthInfo.num, day) || (isDobExpected && isFutureCalendarDate(year, monthInfo.num, day))) {
      invalidDateDetected = true;
      return fullMatch;
    }
    normalizedCount += 1;
    const dd = day < 10 ? `0${day}` : `${day}`;
    const mm = monthInfo.num < 10 ? `0${monthInfo.num}` : `${monthInfo.num}`;
    return `${dd}-${mm}-${year}`;
  };

  out = out.replace(SPOKEN_DMY_REGEX, (match, d, m, y) => formatIfValid(match, d, m, y));
  out = out.replace(SPOKEN_MDY_REGEX, (match, m, d, y) => formatIfValid(match, d, m, y));

  if (isDobExpected) {
    out = out.replace(/(?<!\d)(\d{1,2})\s+(\d{1,2})\s+((?:19|20)\d{2})(?!\d)/g, (full, dRaw, mRaw, yRaw) => {
      const day = Number(dRaw);
      const month = Number(mRaw);
      const year = Number(yRaw);
      if (!isValidCalendarDate(year, month, day) || isFutureCalendarDate(year, month, day)) {
        invalidDateDetected = true;
        return full;
      }
      normalizedCount += 1;
      const dd = day < 10 ? `0${day}` : `${day}`;
      const mm = month < 10 ? `0${month}` : `${month}`;
      return `${dd}-${mm}-${year}`;
    });

    out = out.replace(/(?<!\d)(\d{1,2})([/-])(\d{1,2})\2((?:19|20)\d{2})(?!\d)/g, (full, dRaw, _sep, mRaw, yRaw) => {
      const day = Number(dRaw);
      const month = Number(mRaw);
      const year = Number(yRaw);
      if (!isValidCalendarDate(year, month, day) || isFutureCalendarDate(year, month, day)) {
        invalidDateDetected = true;
        return full;
      }
      const dd = day < 10 ? `0${day}` : `${day}`;
      const mm = month < 10 ? `0${month}` : `${month}`;
      const formatted = `${dd}-${mm}-${year}`;
      if (formatted !== full) normalizedCount += 1;
      return formatted;
    });
  }

  return { text: out, normalizedCount, invalidDateDetected };
}

// Primary language digit words (English, Hindi, Kannada)
const EXACT_DIGIT_WORDS: Record<string, string> = {
  zero: "0", oh: "0", o: "0",
  one: "1", two: "2", three: "3", four: "4", five: "5",
  six: "6", seven: "7", eight: "8", nine: "9",
  "0": "0", "1": "1", "2": "2", "3": "3", "4": "4",
  "5": "5", "6": "6", "7": "7", "8": "8", "9": "9",
  // Hindi digit words
  "शून्य": "0", "ज़िरो": "0", "जीरो": "0", "सिफर": "0",
  "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
  "पांच": "5", "पाँच": "5", "छह": "6", "छे": "6", "सात": "7", "आठ": "8", "नौ": "9",
  // Kannada digit words
  "ಸೊನ್ನೆ": "0", "ಒಂದು": "1", "ಎರಡು": "2", "ಮೂರು": "3", "ನಾಲ್ಕು": "4",
  "ಐದು": "5", "ಆರು": "6", "ಏಳು": "7", "ಎಂಟು": "8", "ಒಂಬತ್ತು": "9",
};

// Common acoustic confusions ONLY considered inside verified numerical phone sequences
const ACOUSTIC_DIGIT_ALIASES: Record<string, string> = {
  to: "2",
  too: "2",
  for: "4",
  ate: "8",
  line: "9",
};

const MULTIPLIER_WORDS: Record<string, number> = {
  double: 2,
  triple: 3,
  "डबल": 2,
  "ट्रिपल": 3,
  "ಡಬಲ್": 2,
  "ಟ್ರಿಪಲ್": 3,
};

export interface ParsedSpokenPhoneResult {
  formatted: string | null;
  rawDigits: string;
  digitCount: number;
  usedAcousticSubstitution: boolean;
  incomplete: boolean;
  excess: boolean;
}

export function parseSpokenPhoneDigits(
  rawSeq: string,
  options: { allowAcousticAliases?: boolean } = {},
): ParsedSpokenPhoneResult {
  const cleaned = normalizeUnicodeDigits(rawSeq).trim();
  const tokens = cleaned
    .toLowerCase()
    .replace(/-/g, " ")
    .split(/\s+/)
    .map((t) => t.replace(/^[.,!?;:()[\]]+|[.,!?;:()[\]]+$/g, ""))
    .filter(Boolean);
  let hasPlus = cleaned.startsWith("+") || tokens[0] === "plus" || tokens[0] === "प्लस";
  let digits = "";
  let usedAcousticSubstitution = false;

  const lookupDigit = (tok: string): string | null => {
    if (tok in EXACT_DIGIT_WORDS) return EXACT_DIGIT_WORDS[tok];
    if (options.allowAcousticAliases && tok in ACOUSTIC_DIGIT_ALIASES) {
      usedAcousticSubstitution = true;
      return ACOUSTIC_DIGIT_ALIASES[tok];
    }
    return null;
  };

  for (let i = 0; i < tokens.length; i += 1) {
    const tok = tokens[i];
    if ((tok === "plus" || tok === "प्लस") && i === 0) {
      hasPlus = true;
      continue;
    }
    const mult = MULTIPLIER_WORDS[tok];
    if (mult && i + 1 < tokens.length) {
      const nextRaw = tokens[i + 1];
      if (/^\d$/.test(nextRaw)) {
        digits += nextRaw.repeat(mult);
        i += 1;
        continue;
      }
      const nextDigit = lookupDigit(nextRaw);
      if (nextDigit !== null) {
        digits += nextDigit.repeat(mult);
        i += 1;
        continue;
      }
    }
    const exact = lookupDigit(tok);
    if (exact !== null) {
      digits += exact;
      continue;
    }
    if (/^\+?\d+$/.test(tok)) {
      if (tok.startsWith("+")) hasPlus = true;
      digits += tok.replace(/\D/g, "");
      continue;
    }
    if (digits.length > 0) {
      break;
    }
  }

  // Canonical Indian 10-digit or +91 formatting
  if (digits.length === 10) {
    return {
      formatted: hasPlus ? `+91${digits}` : digits,
      rawDigits: digits,
      digitCount: 10,
      usedAcousticSubstitution,
      incomplete: false,
      excess: false,
    };
  }
  if (digits.length === 12 && digits.startsWith("91")) {
    return {
      formatted: `+91${digits.slice(2)}`,
      rawDigits: digits,
      digitCount: 12,
      usedAcousticSubstitution,
      incomplete: false,
      excess: false,
    };
  }
  if (digits.length === 11 && digits.startsWith("0")) {
    return {
      formatted: digits.slice(1),
      rawDigits: digits,
      digitCount: 11,
      usedAcousticSubstitution,
      incomplete: false,
      excess: false,
    };
  }

  return {
    formatted: null,
    rawDigits: digits,
    digitCount: digits.length,
    usedAcousticSubstitution,
    incomplete: digits.length > 0 && digits.length < 10,
    excess: digits.length > 10 && !(digits.length === 12 && digits.startsWith("91")),
  };
}

const PHONE_LABELED_REGEX =
  /(?:^|\b)((?:my\s+)?(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact(?:\s+number)?|tel(?:ephone)?|फ़ोन(?:\s*नंबर)?|मोबाइल(?:\s*नंबर)?|ಫೋನ್(?:\s*ನಂಬರ್)?|ಮೊಬೈಲ್)\s*(?::|=|\bis\b|\bहै\b|\bಇದೆ\b)?\s*)([^\n,.;|]{3,120})/gi;

function isDigitLikeToken(tok: string, allowAcoustic: boolean): boolean {
  const lower = normalizeUnicodeDigits(tok)
    .toLowerCase()
    .replace(/^[.,!?;:()[\]]+|[.,!?;:()[\]]+$/g, "");
  if (!lower) return false;
  return (
    lower in EXACT_DIGIT_WORDS ||
    lower in MULTIPLIER_WORDS ||
    lower === "plus" ||
    lower === "प्लस" ||
    /^\+?\d+(?:-\d+)*$/.test(lower) ||
    (allowAcoustic && lower in ACOUSTIC_DIGIT_ALIASES)
  );
}

export interface SpokenPhoneNormalizationResult {
  text: string;
  normalizedPhone: string | null;
  digitCount: number;
  incompletePhoneDetected: boolean;
  excessPhoneDetected: boolean;
  uncertainSubstitutionDetected: boolean;
}

/**
 * Context-aware spoken phone number normalization.
 * - Normalizes labeled phone phrases ("My phone number is ...").
 * - When expectedField === "phone", normalizes bare spoken digit runs without requiring a keyword.
 * - Even in general registration, normalizes standalone spoken digit sequences >= 7 digits.
 * - Never guesses missing digits, never truncates excess digits, and flags acoustic aliases.
 */
export function normalizeSpokenPhoneExpressions(
  text: string,
  options: { expectedField?: ExpectedInputField } = {},
): SpokenPhoneNormalizationResult {
  if (CLINICAL_SYMPTOM_GUARD.test(text)) {
    return {
      text,
      normalizedPhone: null,
      digitCount: 0,
      incompletePhoneDetected: false,
      excessPhoneDetected: false,
      uncertainSubstitutionDetected: false,
    };
  }
  const normalizedInput = normalizeUnicodeDigits(text);
  let incompletePhoneDetected = false;
  let excessPhoneDetected = false;
  let uncertainSubstitutionDetected = false;
  let normalizedPhone: string | null = null;
  let digitCount = 0;

  const isPhoneExpected = options.expectedField === "phone";

  // Pass 1: Explicitly labeled phone utterances
  let matchedLabeled = false;
  let out = normalizedInput.replace(PHONE_LABELED_REGEX, (fullMatch, prefix: string, seq: string) => {
    matchedLabeled = true;
    const tokens = seq.trim().split(/\s+/);
    const digitTokens: string[] = [];
    let consumed = 0;
    for (let i = 0; i < tokens.length; i += 1) {
      if (isDigitLikeToken(tokens[i], true)) {
        digitTokens.push(tokens[i]);
        consumed = i + 1;
      } else {
        break;
      }
    }
    if (digitTokens.length === 0) return fullMatch;

    const parsed = parseSpokenPhoneDigits(digitTokens.join(" "), { allowAcousticAliases: true });
    digitCount = parsed.digitCount;
    if (parsed.usedAcousticSubstitution) uncertainSubstitutionDetected = true;
    if (parsed.incomplete) incompletePhoneDetected = true;
    if (parsed.excess) excessPhoneDetected = true;

    const remainder = tokens.slice(consumed).join(" ").trim();
    if (!parsed.formatted) {
      // Preserve recognized digits visibly for review if >= 2 digits in phone context
      if (parsed.rawDigits.length >= 2) {
        return `${prefix}${parsed.rawDigits}${remainder ? ` ${remainder}` : ""}`;
      }
      return fullMatch;
    }
    normalizedPhone = parsed.formatted;
    return `${prefix}${parsed.formatted}${remainder ? ` ${remainder}` : ""}`;
  });

  // Pass 2: Context-aware bare digit sequences (no "My phone number is" keyword required)
  if (!matchedLabeled) {
    const tokens = out.trim().split(/\s+/).filter(Boolean);
    // Find longest contiguous numerical token run
    let bestStart = -1;
    let bestLen = 0;
    let curStart = -1;
    let curLen = 0;

    for (let i = 0; i < tokens.length; i += 1) {
      if (isDigitLikeToken(tokens[i], isPhoneExpected)) {
        if (curStart === -1) curStart = i;
        curLen += 1;
        if (curLen > bestLen) {
          bestStart = curStart;
          bestLen = curLen;
        }
      } else {
        curStart = -1;
        curLen = 0;
      }
    }

    const singleTokenDigits =
      bestStart !== -1 && bestLen === 1
        ? normalizeUnicodeDigits(tokens[bestStart]).replace(/\D/g, "")
        : "";
    const shouldConvertBareRun =
      bestStart !== -1 &&
      options.expectedField !== "dob" &&
      (isPhoneExpected
        ? bestLen >= 2 || singleTokenDigits.length >= 7
        : bestLen >= 7 || singleTokenDigits.length >= 10);

    if (shouldConvertBareRun) {
      const slice = tokens.slice(bestStart, bestStart + bestLen);
      const parsed = parseSpokenPhoneDigits(slice.join(" "), {
        allowAcousticAliases: isPhoneExpected,
      });
      digitCount = parsed.digitCount;
      if (parsed.usedAcousticSubstitution) uncertainSubstitutionDetected = true;
      if (parsed.incomplete) incompletePhoneDetected = true;
      if (parsed.excess) excessPhoneDetected = true;

      if (parsed.formatted) {
        normalizedPhone = parsed.formatted;
        const rebuilt = [
          ...tokens.slice(0, bestStart),
          parsed.formatted,
          ...tokens.slice(bestStart + bestLen),
        ];
        out = rebuilt.join(" ");
      } else if (isPhoneExpected && parsed.rawDigits.length >= 2) {
        const rebuilt = [
          ...tokens.slice(0, bestStart),
          parsed.rawDigits,
          ...tokens.slice(bestStart + bestLen),
        ];
        out = rebuilt.join(" ");
      }
    }
  }

  return {
    text: out,
    normalizedPhone,
    digitCount,
    incompletePhoneDetected,
    excessPhoneDetected,
    uncertainSubstitutionDetected,
  };
}

const CLINICAL_SYMPTOM_GUARD =
  /\b(?:chest\s+pain|chest\s+hurting|shortness\s+of\s+breath|breathless|breathing|not\s+able\s+to\s+breathe|bleeding|unconscious|stroke|faint|seizure|emergency|severe|suicide|overdose|fever|dizzy|seene\s+mein\s+dard|dil\s+ghabra|chakkar|ede\s+novu)\b|सीने\s+में\s+दर्द|छाती\s+में\s+दर्द|सांस|बेहोश|खून|दवा|गोली|ಎದೆ\s*ನೋವು|ಉಸಿರಾಟ|ಪ್ರಜ್ಞೆ|ರಕ್ತ|ಮಾತ್ರೆ|ಔಷಧಿ|سینے\s+میں\s+درد|سینے\s+میں\s+تکلیف|سانس|بے\s+ہوش|دوائی/i;

const DEPARTMENT_SYNONYMS: Array<[RegExp, string]> = [
  [/\b(?:general\s+medicine|general\s+physician|primary\s+care\s+doctor)\b/gi, "Primary Care"],
  [/\b(?:cardiology\s+department|cardiac\s+department|cardiologist)\b/gi, "Cardiology"],
  [/\b(?:paediatrics|pediatric\s+department|child\s+specialist|children\s+doctor)\b/gi, "Pediatrics"],
  [/\b(?:urgent\s+care\s+clinic|urgent\s+care\s+department)\b/gi, "Urgent Care"],
];

export function normalizeAdministrativeTerminology(text: string): string {
  if (!text.trim() || CLINICAL_SYMPTOM_GUARD.test(text)) {
    return text;
  }
  let out = text;
  for (const [pattern, replacement] of DEPARTMENT_SYNONYMS) {
    out = out.replace(pattern, replacement);
  }
  return out;
}

const PURE_FILLER_REGEX = /^(?:um+|uh+|ah+|er+|hmm+|like|okay|ok)$/i;

export interface PreparedVoiceTranscript {
  originalText: string;
  normalizedText: string;
  clarificationNotice: string | null;
  safeForAutoSubmit: boolean;
  phoneIssueDetected: boolean;
}

export interface CompactDobCheckResult {
  matched: boolean;
  resolvedDate: string | null;
  suggestions: string[];
  rawDigits: string;
  invalid: boolean;
}

/**
 * Inspect compact 6-8 digit numeric strings (e.g. "05062007" or Hindi STT "562007")
 * in DOB field context without ever silently guessing ambiguous splits.
 */
export function inspectCompactDobDigits(rawText: string): CompactDobCheckResult {
  const digitsOnly = normalizeUnicodeDigits(rawText).trim();
  const compactMatch = /(?:^|\s)(\d{6,8})(?:\s|$)/.exec(digitsOnly);
  if (!compactMatch) {
    return { matched: false, resolvedDate: null, suggestions: [], rawDigits: "", invalid: false };
  }
  const digits = compactMatch[1];
  if (digits.length === 8) {
    const dd = Number(digits.slice(0, 2));
    const mm = Number(digits.slice(2, 4));
    const yyyy = Number(digits.slice(4, 8));
    if (!isValidCalendarDate(yyyy, mm, dd) || isFutureCalendarDate(yyyy, mm, dd)) {
      return { matched: true, resolvedDate: null, suggestions: [], rawDigits: digits, invalid: true };
    }
    const fmt = `${dd < 10 ? `0${dd}` : dd}-${mm < 10 ? `0${mm}` : mm}-${yyyy}`;
    return { matched: true, resolvedDate: fmt, suggestions: [fmt], rawDigits: digits, invalid: false };
  }

  // 6 or 7 digits ending in 19xx / 20xx (e.g. "562007" from Hindi STT for "05-06-2007", or "1122003")
  const yyyy = Number(digits.slice(-4));
  if (yyyy < 1900 || yyyy > 2099) {
    return { matched: false, resolvedDate: null, suggestions: [], rawDigits: digits, invalid: false };
  }
  const prefix = digits.slice(0, -4);
  const suggestions: string[] = [];
  for (let idx = 1; idx < prefix.length; idx += 1) {
    const dStr = prefix.slice(0, idx);
    const mStr = prefix.slice(idx);
    if (dStr.length > 2 || mStr.length > 2) continue;
    const dd = Number(dStr);
    const mm = Number(mStr);
    if (isValidCalendarDate(yyyy, mm, dd) && !isFutureCalendarDate(yyyy, mm, dd)) {
      const fmt = `${dd < 10 ? `0${dd}` : dd}-${mm < 10 ? `0${mm}` : mm}-${yyyy}`;
      if (!suggestions.includes(fmt)) suggestions.push(fmt);
    }
  }
  if (suggestions.length === 0) {
    return { matched: true, resolvedDate: null, suggestions: [], rawDigits: digits, invalid: true };
  }
  return { matched: true, resolvedDate: null, suggestions, rawDigits: digits, invalid: false };
}

/**
 * Cleanly prepares finalized speech recognition text for patient review and optional
 * Smart Conversation Mode auto-submission without guessing ambiguous facts.
 */
export function prepareVoiceTranscript(
  rawTranscript: string,
  options: { expectedField?: ExpectedInputField; locale?: SpeechLocale } = {},
): PreparedVoiceTranscript {
  const ui = getUiCopy(options.locale ?? "en-IN");
  const collapsed = rawTranscript.replace(/\s+/g, " ").trim();
  if (!collapsed || collapsed.length < 2 || PURE_FILLER_REGEX.test(collapsed)) {
    return {
      originalText: collapsed,
      normalizedText: collapsed,
      clarificationNotice: ui.notices.speechTooShort,
      safeForAutoSubmit: false,
      phoneIssueDetected: false,
    };
  }

  // Clinical / emergency utterances must NEVER be rewritten or blocked by phone/date clarification.
  if (CLINICAL_SYMPTOM_GUARD.test(collapsed)) {
    return {
      originalText: collapsed,
      normalizedText: collapsed,
      clarificationNotice: null,
      safeForAutoSubmit: true,
      phoneIssueDetected: false,
    };
  }

  const datePass = normalizeSpokenDates(collapsed, {
    expectedField: options.expectedField,
  });

  if (options.expectedField === "dob" && datePass.normalizedCount === 0 && !datePass.invalidDateDetected) {
    const compact = inspectCompactDobDigits(datePass.text);
    if (compact.matched) {
      if (compact.invalid) {
        return {
          originalText: collapsed,
          normalizedText: datePass.text,
          clarificationNotice: ui.notices.invalidDateClarify,
          safeForAutoSubmit: false,
          phoneIssueDetected: false,
        };
      }
      if (compact.resolvedDate) {
        const replaced = datePass.text.replace(compact.rawDigits, compact.resolvedDate);
        return {
          originalText: collapsed,
          normalizedText: replaced,
          clarificationNotice: null,
          safeForAutoSubmit: true,
          phoneIssueDetected: false,
        };
      }
      if (compact.suggestions.length === 1) {
        return {
          originalText: collapsed,
          normalizedText: datePass.text,
          clarificationNotice: ui.notices.compactConfirmPrompt(compact.rawDigits, compact.suggestions[0]),
          safeForAutoSubmit: false,
          phoneIssueDetected: false,
        };
      }
      return {
        originalText: collapsed,
        normalizedText: datePass.text,
        clarificationNotice: ui.notices.compactAmbiguousPrompt(
          compact.rawDigits,
          compact.suggestions.slice(0, 3).join(" / "),
        ),
        safeForAutoSubmit: false,
        phoneIssueDetected: false,
      };
    }
  }

  const phonePass = normalizeSpokenPhoneExpressions(datePass.text, {
    expectedField: options.expectedField,
  });
  const finalNormalized = normalizeAdministrativeTerminology(phonePass.text);

  if (datePass.invalidDateDetected) {
    return {
      originalText: collapsed,
      normalizedText: finalNormalized,
      clarificationNotice: ui.notices.invalidDateClarify,
      safeForAutoSubmit: false,
      phoneIssueDetected: false,
    };
  }

  if (phonePass.incompletePhoneDetected) {
    return {
      originalText: collapsed,
      normalizedText: finalNormalized,
      clarificationNotice: ui.notices.incompletePhone(phonePass.digitCount),
      safeForAutoSubmit: false,
      phoneIssueDetected: true,
    };
  }

  if (phonePass.excessPhoneDetected) {
    return {
      originalText: collapsed,
      normalizedText: finalNormalized,
      clarificationNotice: ui.notices.excessPhone(phonePass.digitCount),
      safeForAutoSubmit: false,
      phoneIssueDetected: true,
    };
  }

  if (phonePass.uncertainSubstitutionDetected) {
    return {
      originalText: collapsed,
      normalizedText: finalNormalized,
      clarificationNotice: ui.notices.uncertainPhone,
      safeForAutoSubmit: false,
      phoneIssueDetected: false,
    };
  }

  return {
    originalText: collapsed,
    normalizedText: finalNormalized,
    clarificationNotice: null,
    safeForAutoSubmit: true,
    phoneIssueDetected: false,
  };
}

/**
 * Derive concise, helpful receptionist guidance directly from verified backend state
 * (never inventing availability, registration, or appointment claims).
 */
export function buildProactiveSpokenReply(response: ConversationTurnResponse): string {
  if (response.safety_status.emergency_guidance_shown) {
    return response.safety_status.guidance_message ?? response.assistant_message;
  }

  const stage = response.session_state.workflow_stage;
  const missing = response.missing_fields ?? [];
  const backendMsg = response.assistant_message.trim();
  const respLang = response.response_language ?? "en-IN";

  if (!respLang.startsWith("en")) {
    if (stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") {
      if (respLang.startsWith("hi"))
        return "कृपया स्क्रीन पर अपने विवरण की समीक्षा करें और जारी रखने के लिए पुष्टि करें पर क्लिक करें।";
      if (respLang.startsWith("kn"))
        return "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ನಿಮ್ಮ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ದೃಢೀಕರಿಸಿ ಒತ್ತಿರಿ.";
    }
    if (stage === "VERIFIED_BOOKING" && response.booking_verification_status?.verified_post_commit) {
      if (respLang.startsWith("hi"))
        return "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है। कृपया अपनी रसीद सुरक्षित रखें।";
      if (respLang.startsWith("kn"))
        return "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ.";
    }
    return formatDatesForNaturalSpeech(backendMsg, respLang);
  }

  if (response.session_state.consent_status !== "granted") {
    return formatDatesForNaturalSpeech(backendMsg, respLang);
  }

  if (stage === "REGISTRATION") {
    if (/could not be verified|ambiguous|valid 10-digit|using letters only|check the email|cannot be in the future|4-digit year/i.test(backendMsg)) {
      return formatDatesForNaturalSpeech(backendMsg, respLang);
    }
    if (missing.length === 1) {
      if (missing[0] === "full_name") return "May I have your full name?";
      if (missing[0] === "dob") return "Thank you. What is your date of birth?";
      if (missing[0] === "phone")
        return "Please tell me your ten-digit phone number, one digit at a time.";
    }
    if (missing.includes("full_name") && missing.includes("dob") && missing.includes("phone")) {
      return "May I have your full name, date of birth, and mobile number?";
    }
    if (missing.includes("full_name") && missing.includes("dob")) {
      return "May I have your full name and date of birth?";
    }
    if (missing.includes("dob") && missing.includes("phone")) {
      return "May I have your date of birth and ten-digit mobile number?";
    }
    if (missing.includes("full_name") && missing.includes("phone")) {
      return "May I have your full name and ten-digit mobile number?";
    }
    return formatDatesForNaturalSpeech(backendMsg, respLang);
  }

  if (stage === "DEPARTMENT_SELECTION") {
    return "Certainly. Which department would you prefer — Primary Care, Cardiology, Pediatrics, or Urgent Care?";
  }

  if (stage === "SLOT_SELECTION") {
    if (response.available_slots && response.available_slots.length > 0) {
      const first = response.available_slots[0];
      return `I found ${response.available_slots.length} available ${first.specialty} appointments, starting with ${first.provider_name}. Please select a time on screen.`;
    }
    return formatDatesForNaturalSpeech(backendMsg, respLang);
  }

  if (stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") {
    return "Please review your details on screen and click Confirm to continue.";
  }

  if (stage === "VERIFIED_BOOKING" && response.booking_verification_status?.verified_post_commit) {
    return "Your appointment is confirmed and verified. Please keep your appointment receipt for reference.";
  }

  return formatDatesForNaturalSpeech(backendMsg, respLang);
}
