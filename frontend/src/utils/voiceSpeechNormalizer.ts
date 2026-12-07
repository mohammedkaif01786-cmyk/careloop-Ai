import type { ConversationTurnResponse } from "../types/api.ts";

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
};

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
  const cleaned = rawYear.trim().toLowerCase().replace(/-/g, " ");
  if (/^(19\d{2}|20\d{2})$/.test(cleaned)) {
    return Number(cleaned);
  }
  const tokens = cleaned.split(/\s+/).filter((t) => t && t !== "and");
  if (tokens.length === 0) return null;

  // Pattern: "two thousand" [0..99] -> e.g. "two thousand two" (2002), "two thousand twenty six" (2026)
  if (tokens[0] === "two" && tokens[1] === "thousand") {
    if (tokens.length === 2) return 2000;
    const rem = parseSubHundred(tokens.slice(2));
    if (rem !== null && rem >= 0 && rem <= 99) return 2000 + rem;
    return null;
  }

  // Pattern: "nineteen ninety five", "nineteen eighty", "twenty twenty six", "twenty zero two"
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
  `\\b(${DAY_KEYS_PATTERN})(?:\\s+of)?\\s+(${MONTH_KEYS_PATTERN})\\s+(${YEAR_PHRASE_PATTERN})\\b`,
  "gi",
);

const SPOKEN_MDY_REGEX = new RegExp(
  `\\b(${MONTH_KEYS_PATTERN})\\s+(${DAY_KEYS_PATTERN})(?:,|\\s)+(${YEAR_PHRASE_PATTERN})\\b`,
  "gi",
);

export function normalizeSpokenDates(text: string): {
  text: string;
  normalizedCount: number;
  invalidDateDetected: boolean;
} {
  let out = text;
  let normalizedCount = 0;
  let invalidDateDetected = false;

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
    if (!isValidCalendarDate(year, monthInfo.num, day)) {
      invalidDateDetected = true;
      return fullMatch;
    }
    normalizedCount += 1;
    const dd = day < 10 ? `0${day}` : `${day}`;
    return `${dd} ${monthInfo.label} ${year}`;
  };

  out = out.replace(SPOKEN_DMY_REGEX, (match, d, m, y) => formatIfValid(match, d, m, y));
  out = out.replace(SPOKEN_MDY_REGEX, (match, m, d, y) => formatIfValid(match, d, m, y));

  return { text: out, normalizedCount, invalidDateDetected };
}

const SINGLE_DIGIT_WORDS: Record<string, string> = {
  zero: "0", oh: "0", o: "0",
  one: "1", two: "2", three: "3", four: "4", five: "5",
  six: "6", seven: "7", eight: "8", nine: "9",
  "0": "0", "1": "1", "2": "2", "3": "3", "4": "4",
  "5": "5", "6": "6", "7": "7", "8": "8", "9": "9",
};

const PHONE_SEQUENCE_REGEX =
  /\b((?:my\s+)?(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact(?:\s+number)?|tel(?:ephone)?)\s*(?::|=|\bis\b)?\s*)((?:\+|plus\s+|zero|oh|o|one|two|three|four|five|six|seven|eight|nine|double|triple|\d)[\w\s+\-]{4,70})/gi;

export function parseSpokenPhoneDigits(rawSeq: string): {
  formatted: string | null;
  digitCount: number;
} {
  const cleaned = rawSeq.trim();
  const tokens = cleaned.toLowerCase().replace(/-/g, " ").split(/\s+/);
  let hasPlus = cleaned.startsWith("+") || tokens[0] === "plus";
  let digits = "";

  for (let i = 0; i < tokens.length; i += 1) {
    const tok = tokens[i];
    if (tok === "plus" && i === 0) {
      hasPlus = true;
      continue;
    }
    if ((tok === "double" || tok === "triple") && i + 1 < tokens.length) {
      const nextDigit = SINGLE_DIGIT_WORDS[tokens[i + 1]];
      if (nextDigit !== undefined) {
        digits += nextDigit.repeat(tok === "double" ? 2 : 3);
        i += 1;
        continue;
      }
    }
    if (tok in SINGLE_DIGIT_WORDS) {
      digits += SINGLE_DIGIT_WORDS[tok];
      continue;
    }
    if (/^\+?\d+$/.test(tok)) {
      if (tok.startsWith("+")) hasPlus = true;
      digits += tok.replace(/\D/g, "");
      continue;
    }
    // Stop cleanly if trailing non-numeric words begin (e.g. "9900007722 and email ...")
    if (digits.length > 0) {
      break;
    }
  }

  if (digits.length === 10) {
    return { formatted: hasPlus ? `+91${digits}` : digits, digitCount: 10 };
  }
  if (digits.length === 12 && digits.startsWith("91")) {
    return { formatted: `+91 ${digits.slice(2)}`, digitCount: 12 };
  }
  if (digits.length === 11 && digits.startsWith("0")) {
    return { formatted: digits.slice(1), digitCount: 10 };
  }
  return { formatted: null, digitCount: digits.length };
}

export function normalizeSpokenPhoneExpressions(text: string): {
  text: string;
  incompletePhoneDetected: boolean;
} {
  let incompletePhoneDetected = false;
  const out = text.replace(PHONE_SEQUENCE_REGEX, (fullMatch, prefix: string, seq: string) => {
    // Capture trailing prose after the spoken digits so we never swallow subsequent clauses.
    const tokens = seq.split(/\s+/);
    const digitTokens: string[] = [];
    let consumed = 0;
    for (let i = 0; i < tokens.length; i += 1) {
      const lower = tokens[i].toLowerCase();
      if (
        lower in SINGLE_DIGIT_WORDS ||
        lower === "plus" ||
        lower === "double" ||
        lower === "triple" ||
        /^\+?\d+$/.test(lower)
      ) {
        digitTokens.push(tokens[i]);
        consumed = i + 1;
      } else {
        break;
      }
    }
    if (digitTokens.length === 0) return fullMatch;
    const parsed = parseSpokenPhoneDigits(digitTokens.join(" "));
    const remainder = tokens.slice(consumed).join(" ").trim();
    if (!parsed.formatted) {
      if (parsed.digitCount >= 3 && parsed.digitCount < 10) {
        incompletePhoneDetected = true;
      }
      return fullMatch;
    }
    return `${prefix}${parsed.formatted}${remainder ? ` ${remainder}` : ""}`;
  });
  return { text: out, incompletePhoneDetected };
}

const CLINICAL_SYMPTOM_GUARD =
  /\b(?:chest\s+pain|shortness\s+of\s+breath|breathing|bleeding|unconscious|stroke|faint|seizure|emergency|severe|suicide|overdose|fever|dizzy)\b/i;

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
  normalizedText: string;
  clarificationNotice: string | null;
  safeForAutoSubmit: boolean;
}

/**
 * Cleanly prepares finalized speech recognition text for patient review and optional
 * Smart Conversation Mode auto-submission without guessing ambiguous facts.
 */
export function prepareVoiceTranscript(rawTranscript: string): PreparedVoiceTranscript {
  const collapsed = rawTranscript.replace(/\s+/g, " ").trim();
  if (!collapsed || collapsed.length < 2 || PURE_FILLER_REGEX.test(collapsed)) {
    return {
      normalizedText: collapsed,
      clarificationNotice: "Speech was too short or unclear. Please repeat clearly or edit below.",
      safeForAutoSubmit: false,
    };
  }

  const datePass = normalizeSpokenDates(collapsed);
  const phonePass = normalizeSpokenPhoneExpressions(datePass.text);
  const finalNormalized = normalizeAdministrativeTerminology(phonePass.text);

  if (datePass.invalidDateDetected) {
    return {
      normalizedText: finalNormalized,
      clarificationNotice:
        "That date could not be verified as a valid calendar date. Please clarify (for example: 15 June 2002) or edit before sending.",
      safeForAutoSubmit: false,
    };
  }

  if (phonePass.incompletePhoneDetected) {
    return {
      normalizedText: finalNormalized,
      clarificationNotice:
        "That phone number looks incomplete. Please state or edit all 10 digits before sending.",
      safeForAutoSubmit: false,
    };
  }

  return {
    normalizedText: finalNormalized,
    clarificationNotice: null,
    safeForAutoSubmit: true,
  };
}

/**
 * Derive concise, helpful receptionist guidance directly from verified backend state
 * (never inventing availability, registration, or appointment claims).
 */
export function buildProactiveSpokenReply(response: ConversationTurnResponse): string {
  // Priority 1: Emergency 112 guidance always spoken faithfully first.
  if (response.safety_status.emergency_guidance_shown) {
    return (
      response.safety_status.guidance_message ??
      response.assistant_message
    );
  }

  const stage = response.session_state.workflow_stage;
  const missing = response.missing_fields ?? [];
  const backendMsg = response.assistant_message.trim();

  if (response.session_state.consent_status !== "granted") {
    return backendMsg;
  }

  if (stage === "REGISTRATION") {
    // Preserve validation clarification messages returned by backend!
    if (/could not be verified|ambiguous|valid 10-digit|using letters only|check the email/i.test(backendMsg)) {
      return backendMsg;
    }
    if (missing.length === 1) {
      if (missing[0] === "full_name") return "May I have your full name?";
      if (missing[0] === "dob") return "Thank you. What is your date of birth?";
      if (missing[0] === "phone") return "Thank you. What is your synthetic 10-digit phone number?";
    }
    if (missing.includes("full_name") && missing.includes("dob")) {
      return "May I have your full name, date of birth, and synthetic phone number?";
    }
    return backendMsg;
  }

  if (stage === "DEPARTMENT_SELECTION") {
    return "Which department would you prefer — Primary Care, Cardiology, Pediatrics, or Urgent Care?";
  }

  if (stage === "SLOT_SELECTION") {
    if (response.available_slots && response.available_slots.length > 0) {
      const first = response.available_slots[0];
      return `I found ${response.available_slots.length} available ${first.specialty} appointments, starting with ${first.provider_name}. Please select a time on screen.`;
    }
    return backendMsg;
  }

  if (stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") {
    return "Please review the summary on screen and click Confirm to continue.";
  }

  if (stage === "VERIFIED_BOOKING" && response.booking_verification_status?.verified_post_commit) {
    return "Your appointment is confirmed and verified. Please keep your appointment receipt for reference.";
  }

  return backendMsg;
}
