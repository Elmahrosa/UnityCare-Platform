import { usePathname } from "next/navigation";
import {
  getDirection,
  getTranslations,
  resolveLocale,
  type Direction,
  type Locale,
  type Translation,
} from "@/i18n";

export function useTranslation(): { t: Translation; locale: Locale; dir: Direction } {
  const pathname = usePathname();
  const locale = resolveLocale(pathname);

  return { t: getTranslations(locale), locale, dir: getDirection(locale) };
}
