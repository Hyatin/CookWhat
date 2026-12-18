"use client";

import Link from "next/link";
import {
  ArrowLeft,
  ExternalLink,
  Activity,
  Calendar,
  Layers,
  BarChart3,
  Boxes,
  Database,
  ShieldCheck,
  TriangleAlert,
  Rocket,
  Cpu,
  Camera,
  Gauge,
  Award,
} from "lucide-react";
import { Github } from "@/components/ui/icons";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useTranslation } from "@/lib/i18n";
import {
  ArchitectureDiagram,
  BodyText,
  BulletList,
  PlannedBadge,
  ShowcaseSection,
  StatGrid,
  StatTile,
  TimelineChart,
} from "@/components/projects/cookwhat/parts";

function SectionCard({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border/60 bg-card p-5">
      <h3 className="text-lg font-semibold text-foreground">{title}</h3>
      <div className="mt-3">{children}</div>
    </div>
  );
}

function ProductShot({
  src,
  alt,
  caption,
}: {
  src: string;
  alt: string;
  caption: string;
}) {
  return (
    <figure className="overflow-hidden rounded-xl border border-border/60 bg-card">
      <img src={src} alt={alt} className="w-full object-contain" loading="lazy" />
      <figcaption className="border-t border-border/60 px-4 py-3 text-sm text-muted-foreground">
        {caption}
      </figcaption>
    </figure>
  );
}

export function CookWhatShowcase() {
  const { t } = useTranslation();
  const btnOutlineSm = cn(buttonVariants({ variant: "outline", size: "sm" }));

  return (
    <div className="mx-auto max-w-6xl px-4 py-16">
      {/* Back link */}
      <Link
        href="/projects"
        className="mb-10 inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="size-4" />
        {t("project.backToProjects")}
      </Link>

      {/* ================= Header ================= */}
      <header>
        <h1 className="text-4xl font-bold tracking-tight md:text-5xl">CookWhat</h1>
        <p className="mt-3 max-w-3xl text-xl text-muted-foreground leading-relaxed">
          {t("cookwhatShowcase.subtitleEn")}
        </p>
        <p className="mt-1.5 max-w-3xl text-base text-muted-foreground leading-relaxed">
          {t("cookwhatShowcase.subtitleZh")}
        </p>

        <div className="mt-6 flex flex-wrap items-center gap-3">
          {/* Plain HTML link into the CookWhat app: avoids RSC / client-nav / prefetch. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/cookwhat" className={btnOutlineSm}>
            <ExternalLink className="size-4" />
            {t("project.liveDemo")}
          </a>
          {/* Verified public GitHub profile — the CookWhat repository itself is private. */}
          <a
            href="https://github.com/Hyatin"
            target="_blank"
            rel="noopener noreferrer"
            className={btnOutlineSm}
          >
            <Github className="size-4" />
            {t("cookwhatShowcase.githubLabel")}
          </a>
          <span className="text-xs text-muted-foreground">
            {t("cookwhatShowcase.githubNote")}
          </span>
        </div>

        {/* Meta cards */}
        <div className="mt-8 grid gap-4 sm:grid-cols-3">
          <div className="flex items-center gap-3 rounded-xl border border-border/60 bg-card p-4">
            <Activity className="size-5 text-primary" />
            <div>
              <p className="text-xs text-muted-foreground">{t("project.statusLabel")}</p>
              <div className="text-sm font-medium">
                <span className="inline-block rounded-full bg-green-500/10 px-2.5 py-0.5 text-xs font-medium text-green-600 dark:text-green-400">
                  {t("cookwhatShowcase.meta.statusValue")}
                </span>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-3 rounded-xl border border-border/60 bg-card p-4">
            <Calendar className="size-5 text-primary" />
            <div>
              <p className="text-xs text-muted-foreground">{t("project.period")}</p>
              <div className="text-sm font-medium">2026-08 — {t("project.present")}</div>
            </div>
          </div>
          <div className="flex items-center gap-3 rounded-xl border border-border/60 bg-card p-4">
            <Layers className="size-5 text-primary" />
            <div>
              <p className="text-xs text-muted-foreground">{t("cookwhatShowcase.meta.versionLabel")}</p>
              <div className="text-sm font-medium">1.3.9 Beta</div>
            </div>
          </div>
        </div>

        {/* Tech stack */}
        <div className="mt-6 flex flex-wrap gap-2">
          {[
            "Python",
            "FastAPI",
            "SQLite",
            "ONNX Runtime",
            "SigLIP 2",
            "PyTorch",
            "Raspberry Pi 5",
          ].map((tech) => (
            <span
              key={tech}
              className="rounded-lg bg-muted px-3 py-1.5 text-sm font-medium text-foreground"
            >
              {tech}
            </span>
          ))}
        </div>
      </header>

      <div className="mt-16 space-y-16">
        {/* ================= Project Overview ================= */}
        <ShowcaseSection
          id="overview"
          icon={<Boxes className="size-5" />}
          title={t("cookwhatShowcase.overview.title")}
          description={t("cookwhatShowcase.overview.lead")}
        >
          <div className="space-y-4">
            <BodyText>{t("cookwhatShowcase.overview.body1")}</BodyText>
            <BodyText>{t("cookwhatShowcase.overview.body2")}</BodyText>
          </div>
        </ShowcaseSection>

        {/* ================= Product Showcase ================= */}
        <ShowcaseSection
          id="product"
          icon={<Camera className="size-5" />}
          title={t("cookwhatShowcase.product.title")}
          description={t("cookwhatShowcase.product.lead")}
        >
          <div className="grid gap-6 lg:grid-cols-2">
            <ProductShot
              src="/images/projects/cookwhat/vision-recognize.png"
              alt={t("cookwhatShowcase.product.shot1Alt")}
              caption={t("cookwhatShowcase.product.shot1Caption")}
            />
            <ProductShot
              src="/images/projects/cookwhat/vision-confirm.png"
              alt={t("cookwhatShowcase.product.shot2Alt")}
              caption={t("cookwhatShowcase.product.shot2Caption")}
            />
            <ProductShot
              src="/images/projects/cookwhat/ingredient-search.png"
              alt={t("cookwhatShowcase.product.shot3Alt")}
              caption={t("cookwhatShowcase.product.shot3Caption")}
            />
            <ProductShot
              src="/images/projects/cookwhat/recipe-recommend.png"
              alt={t("cookwhatShowcase.product.shot4Alt")}
              caption={t("cookwhatShowcase.product.shot4Caption")}
            />
            <ProductShot
              src="/images/projects/cookwhat/recipe-detail.png"
              alt={t("cookwhatShowcase.product.shot5Alt")}
              caption={t("cookwhatShowcase.product.shot5Caption")}
            />
            <ProductShot
              src="/images/projects/cookwhat/kitchen-manage.png"
              alt={t("cookwhatShowcase.product.shot6Alt")}
              caption={t("cookwhatShowcase.product.shot6Caption")}
            />
          </div>
        </ShowcaseSection>

        {/* ================= Key Metrics ================= */}
        <ShowcaseSection
          id="metrics"
          icon={<BarChart3 className="size-5" />}
          title={t("cookwhatShowcase.metrics.title")}
          description={t("cookwhatShowcase.metrics.lead")}
        >
          <StatGrid>
            <StatTile value="237" label={t("cookwhatShowcase.metrics.m1")} />
            <StatTile value="52" label={t("cookwhatShowcase.metrics.m2")} />
            <StatTile value="185" label={t("cookwhatShowcase.metrics.m3")} />
            <StatTile value="2,855" label={t("cookwhatShowcase.metrics.m4")} />
            <StatTile value="1,181" label={t("cookwhatShowcase.metrics.m5")} />
            <StatTile
              value="15.86 s"
              label={t("cookwhatShowcase.metrics.m6")}
              hint={t("cookwhatShowcase.metrics.m6Hint")}
            />
            <StatTile value="Pi 5" label={t("cookwhatShowcase.metrics.m7")} />
            <StatTile value="1.3.9" label={t("cookwhatShowcase.metrics.m8")} />
          </StatGrid>
          <p className="mt-4 text-xs text-muted-foreground">
            {t("cookwhatShowcase.metrics.footnote")}
          </p>
        </ShowcaseSection>

        {/* ================= System Architecture ================= */}
        <ShowcaseSection
          id="architecture"
          icon={<Cpu className="size-5" />}
          title={t("cookwhatShowcase.arch.title")}
          description={t("cookwhatShowcase.arch.lead")}
        >
          <ArchitectureDiagram />
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <SectionCard title={t("cookwhatShowcase.arch.inferenceTitle")}>
              <BodyText>{t("cookwhatShowcase.arch.inferenceBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.arch.servingTitle")}>
              <BodyText>{t("cookwhatShowcase.arch.servingBody")}</BodyText>
            </SectionCard>
          </div>
        </ShowcaseSection>

        {/* ================= Resource-Constrained Edge Computing ================= */}
        <ShowcaseSection
          id="edge"
          icon={<Gauge className="size-5" />}
          title={t("cookwhatShowcase.edge.title")}
          description={t("cookwhatShowcase.edge.lead")}
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <SectionCard title={t("cookwhatShowcase.edge.cpuTitle")}>
              <BodyText>{t("cookwhatShowcase.edge.cpuBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.edge.tradeoffTitle")}>
              <BodyText>{t("cookwhatShowcase.edge.tradeoffBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.edge.reuseTitle")}>
              <BodyText>{t("cookwhatShowcase.edge.reuseBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.edge.acceptTitle")}>
              <BodyText>{t("cookwhatShowcase.edge.acceptBody")}</BodyText>
            </SectionCard>
          </div>
        </ShowcaseSection>

        {/* ================= Dataset Engineering ================= */}
        <ShowcaseSection
          id="dataset"
          icon={<Database className="size-5" />}
          title={t("cookwhatShowcase.dataset.title")}
          description={t("cookwhatShowcase.dataset.lead")}
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <SectionCard title={t("cookwhatShowcase.dataset.sourceTitle")}>
              <BodyText>{t("cookwhatShowcase.dataset.sourceBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.dataset.cleanTitle")}>
              <BodyText>{t("cookwhatShowcase.dataset.cleanBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.dataset.ontologyTitle")}>
              <BodyText>{t("cookwhatShowcase.dataset.ontologyBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.dataset.evalTitle")}>
              <BodyText>{t("cookwhatShowcase.dataset.evalBody")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.dataset.countsTitle")}>
              <BodyText>{t("cookwhatShowcase.dataset.countsBody")}</BodyText>
            </SectionCard>
          </div>
        </ShowcaseSection>

        {/* ================= AI Model Development ================= */}
        <ShowcaseSection
          id="ai-model"
          icon={<Layers className="size-5" />}
          title={t("cookwhatShowcase.ai.title")}
          description={t("cookwhatShowcase.ai.lead")}
        >
          <div className="space-y-4">
            <SectionCard title={t("cookwhatShowcase.ai.exploreTitle")}>
              <BulletList
                items={[
                  t("cookwhatShowcase.ai.explore1"),
                  t("cookwhatShowcase.ai.explore2"),
                  t("cookwhatShowcase.ai.explore3"),
                  t("cookwhatShowcase.ai.explore4"),
                ]}
              />
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.ai.finalTitle")}>
              <BulletList
                items={[
                  t("cookwhatShowcase.ai.final1"),
                  t("cookwhatShowcase.ai.final2"),
                  t("cookwhatShowcase.ai.final3"),
                  t("cookwhatShowcase.ai.final4"),
                  t("cookwhatShowcase.ai.final5"),
                ]}
              />
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.ai.whyTitle")}>
              <BodyText>{t("cookwhatShowcase.ai.whyBody")}</BodyText>
            </SectionCard>
          </div>
        </ShowcaseSection>

        {/* ================= Development Timeline ================= */}
        <ShowcaseSection
          id="timeline"
          icon={<Calendar className="size-5" />}
          title={t("cookwhatShowcase.timeline.title")}
          description={t("cookwhatShowcase.timeline.lead")}
        >
          <TimelineChart />
        </ShowcaseSection>

        {/* ================= MLOps & Engineering ================= */}
        <ShowcaseSection
          id="mlops"
          icon={<Boxes className="size-5" />}
          title={t("cookwhatShowcase.mlops.title")}
          description={t("cookwhatShowcase.mlops.lead")}
        >
          <BulletList
            items={[
              t("cookwhatShowcase.mlops.i1"),
              t("cookwhatShowcase.mlops.i2"),
              t("cookwhatShowcase.mlops.i3"),
              t("cookwhatShowcase.mlops.i4"),
              t("cookwhatShowcase.mlops.i5"),
              t("cookwhatShowcase.mlops.i6"),
              t("cookwhatShowcase.mlops.i7"),
              t("cookwhatShowcase.mlops.i8"),
            ]}
          />
        </ShowcaseSection>

        {/* ================= Engineering Contributions ================= */}
        <ShowcaseSection
          id="contributions"
          icon={<Award className="size-5" />}
          title={t("cookwhatShowcase.contrib.title")}
          description={t("cookwhatShowcase.contrib.lead")}
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <SectionCard title={t("cookwhatShowcase.contrib.c1Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c1Body")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.contrib.c2Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c2Body")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.contrib.c3Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c3Body")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.contrib.c4Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c4Body")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.contrib.c5Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c5Body")}</BodyText>
            </SectionCard>
            <SectionCard title={t("cookwhatShowcase.contrib.c6Title")}>
              <BodyText>{t("cookwhatShowcase.contrib.c6Body")}</BodyText>
            </SectionCard>
          </div>
        </ShowcaseSection>

        {/* ================= Privacy & Security ================= */}
        <ShowcaseSection
          id="privacy"
          icon={<ShieldCheck className="size-5" />}
          title={t("cookwhatShowcase.privacy.title")}
          description={t("cookwhatShowcase.privacy.lead")}
        >
          <BulletList
            items={[
              t("cookwhatShowcase.privacy.i1"),
              t("cookwhatShowcase.privacy.i2"),
              t("cookwhatShowcase.privacy.i3"),
              t("cookwhatShowcase.privacy.i4"),
            ]}
          />
        </ShowcaseSection>

        {/* ================= Current Limitations ================= */}
        <ShowcaseSection
          id="limitations"
          icon={<TriangleAlert className="size-5" />}
          title={t("cookwhatShowcase.limits.title")}
          description={t("cookwhatShowcase.limits.lead")}
        >
          <BulletList
            items={[
              t("cookwhatShowcase.limits.i1"),
              t("cookwhatShowcase.limits.i2"),
              t("cookwhatShowcase.limits.i3"),
              t("cookwhatShowcase.limits.i4"),
            ]}
          />
        </ShowcaseSection>

        {/* ================= Future Roadmap ================= */}
        <ShowcaseSection
          id="roadmap"
          icon={<Rocket className="size-5" />}
          title={t("cookwhatShowcase.roadmap.title")}
          description={t("cookwhatShowcase.roadmap.lead")}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            {[
              t("cookwhatShowcase.roadmap.r1"),
              t("cookwhatShowcase.roadmap.r2"),
              t("cookwhatShowcase.roadmap.r3"),
              t("cookwhatShowcase.roadmap.r4"),
              t("cookwhatShowcase.roadmap.r5"),
              t("cookwhatShowcase.roadmap.r6"),
              t("cookwhatShowcase.roadmap.r7"),
              t("cookwhatShowcase.roadmap.r8"),
            ].map((item) => (
              <div
                key={item}
                className="flex items-start gap-3 rounded-xl border border-border/60 bg-card p-4"
              >
                <PlannedBadge />
                <span className="text-sm text-muted-foreground leading-relaxed">
                  {item}
                </span>
              </div>
            ))}
          </div>
        </ShowcaseSection>
      </div>

      {/* Footer CTA */}
      <div className="mt-20 rounded-xl border border-border/60 bg-card p-8 text-center">
        <h2 className="text-2xl font-bold tracking-tight">
          {t("cookwhatShowcase.cta.title")}
        </h2>
        <p className="mx-auto mt-3 max-w-2xl text-muted-foreground">
          {t("cookwhatShowcase.cta.body")}
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/cookwhat" className={cn(buttonVariants({ size: "sm" }))}>
            <ExternalLink className="size-4" />
            {t("cookwhatShowcase.cta.try")}
          </a>
          <Link href="/projects" className={btnOutlineSm}>
            {t("project.backToProjects")}
          </Link>
        </div>
      </div>
    </div>
  );
}
