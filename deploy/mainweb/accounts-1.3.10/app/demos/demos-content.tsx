"use client";

import { ExternalLink } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useTranslation } from "@/lib/i18n";

const demoKeys = [
  {
    slug: "cookwhat",
    titleKey: "demos.items.cookwhat.title",
    descKey: "demos.items.cookwhat.desc",
    typeKey: "demos.items.cookwhat.type",
    /* Plain HTML link into the CookWhat app: avoids RSC / client-nav / prefetch. */
    launchUrl: "/cookwhat",
  },
  {
    slug: "ai-deploy-assistant",
    titleKey: "demos.items.aiDeploy.title",
    descKey: "demos.items.aiDeploy.desc",
    typeKey: "demos.items.aiDeploy.type",
    launchUrl: null,
  },
  {
    slug: "resume-analyzer",
    titleKey: "demos.items.resumeAnalyzer.title",
    descKey: "demos.items.resumeAnalyzer.desc",
    typeKey: "demos.items.resumeAnalyzer.type",
    launchUrl: null,
  },
];

export function DemosContent() {
  const { t } = useTranslation();

  return (
    <div className="mx-auto max-w-6xl px-4 py-16">
      <h1 className="text-3xl font-bold tracking-tight md:text-4xl">
        {t("demos.title")}
      </h1>
      <p className="mt-4 max-w-2xl text-muted-foreground">
        {t("demos.description")}
      </p>

      <div className="mt-10 grid gap-6 sm:grid-cols-2">
        {demoKeys.map((demo) => (
          <div key={demo.slug} className="flex flex-col rounded-xl border border-border/60 p-6">
            <div className="mb-2">
              <span className="rounded-full bg-muted px-2.5 py-0.5 text-xs text-muted-foreground">
                {t(demo.typeKey)}
              </span>
            </div>
            <h3 className="text-lg font-semibold">{t(demo.titleKey)}</h3>
            <p className="mt-2 flex-1 text-sm text-muted-foreground">{t(demo.descKey)}</p>
            <div className="mt-4">
              {demo.launchUrl ? (
                <a
                  href={demo.launchUrl}
                  className={cn(buttonVariants({ variant: "default", size: "sm" }))}
                >
                  {t("demos.launchApp")}
                  <ExternalLink className="size-4" />
                </a>
              ) : (
                <span className="text-xs text-muted-foreground">{t("demos.comingSoon")}</span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
