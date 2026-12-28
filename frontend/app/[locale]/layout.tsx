import type { Metadata } from "next";
import LocaleShell from "@/components/shared/LocaleShell";
import { defaultLocale, getTranslations, isLocale, localeCodes, type Locale } from "@/i18n";

/** Prerender one route tree per supported locale: /en, /ar and /id. */
export function generateStaticParams() {
  return localeCodes.map((locale) => ({ locale }));
}

/** The tab title and description follow the locale, not the root layout's English. */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  const { locale } = await params;
  const active: Locale = isLocale(locale) ? locale : defaultLocale;
  const t = getTranslations(active);
  return { title: t.meta.title, description: t.meta.description };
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
