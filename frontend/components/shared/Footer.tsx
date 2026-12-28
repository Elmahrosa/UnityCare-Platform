"use client";

import { useTranslation } from "@/hooks/useTranslation";

export default function Footer() {
  const { t } = useTranslation();
  return (
    <footer className="border-t border-gray-200 bg-white">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-6">
        <p className="text-sm text-gray-500">
          {/* The copyright half is Latin and stays LTR inside an RTL page. */}
          <span dir="ltr" style={{ unicodeBidi: "isolate" }}>
            {t.footer.copyright}
          </span>{" "}
          {t.footer.rights}
        </p>
        <div className="flex gap-4">
          <a href="mailto:contact@elmahrosa.org" className="text-sm text-gray-500 hover:text-gray-700">contact@elmahrosa.org</a>
        </div>
      </div>
    </footer>
  );
}
