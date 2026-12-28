import { redirect } from "next/navigation";

/**
 * The locale root is a doorway, not a screen: a visitor who lands on /en or
 * /ar belongs on the sign-in page, not on an empty page under the header.
 */
export default async function LocaleRoot({
  params,
}: {
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  redirect(`/${locale}/login`);
}
