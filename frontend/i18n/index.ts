import en, { type Locale, type Translation } from "./messages/en";
import ar from "./messages/ar";
import id from "./messages/id";

export type { Locale, Translation };
export { en, ar, id };

export type Direction = "ltr" | "rtl";

export interface LocaleConfig {
  code: Locale;
  /** Label shown in the language switcher, written in the language itself. */
  label: string;
  dir: Direction;
}

/**
 * Single source of truth for the locales the app supports. Everything that
 * decides which locales exist (routing, static params, switcher, direction)
 * reads from this list.
 */
export const locales: readonly LocaleConfig[] = [
  { code: "en", label: "English", dir: "ltr" },
  { code: "ar", label: "العربية", dir: "rtl" },
  { code: "id", label: "Bahasa Indonesia", dir: "ltr" },
];

export const localeCodes: readonly Locale[] = locales.map((l) => l.code);

export const defaultLocale: Locale = "en";

const translations: Record<Locale, Translation> = { en, ar, id };

export function isLocale(value: string | null | undefined): value is Locale {
  return !!value && locales.some((l) => l.code === value);
}

export function getTranslations(locale: Locale): Translation {
  return translations[locale];
}

export function getDirection(locale: Locale): Direction {
  return locales.find((l) => l.code === locale)?.dir ?? "ltr";
}

/** First path segment when it is a supported locale, otherwise the default. */
export function resolveLocale(pathname: string | null | undefined): Locale {
  const first = (pathname ?? "").split("/").filter(Boolean)[0];
  return isLocale(first) ? first : defaultLocale;
}

/** Same page in another locale, e.g. localeHref("id", "/en/patient") -> "/id/patient". */
export function localeHref(locale: Locale, pathname: string | null | undefined): string {
  const segments = (pathname ?? "/").split("/").filter(Boolean);
  if (isLocale(segments[0])) segments.shift();
  return segments.length ? `/${locale}/${segments.join("/")}` : `/${locale}`;
}
