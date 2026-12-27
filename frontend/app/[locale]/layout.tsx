import LocaleShell from "@/components/shared/LocaleShell";
import { defaultLocale, isLocale, localeCodes, type Locale } from "@/i18n";

/** Prerender one route tree per supported locale: /en, /ar and /id. */
export function generateStaticParams() {
  return localeCodes.map((locale) => ({ locale }));
}

/** Unsupported first segments are a 404 instead of a silent English fallback. */
export const dynamicParams = false;

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  const active: Locale = isLocale(locale) ? locale : defaultLocale;

  return <LocaleShell locale={active}>{children}</LocaleShell>;
}
