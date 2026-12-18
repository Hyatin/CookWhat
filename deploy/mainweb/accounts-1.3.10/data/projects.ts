import type { Project } from "@/types/project";

export const projects: Project[] = [
  {
    slug: "ai-deploy-assistant",
    title: "AI Deploy Assistant",
    shortDescription:
      "An intelligent deployment assistant that automates AI model deployment and configuration.",
    description:
      "AI Deploy Assistant streamlines the process of deploying machine learning models to production environments. It handles model packaging, environment configuration, API endpoint generation, and health monitoring.",
    category: "applied-ai",
    status: "active",
    featured: true,
    technologies: ["Python", "FastAPI", "Docker", "YOLO", "PaddleOCR"],
    coverImage: "/images/projects/ai-deploy-assistant.jpg",
    demoUrl: "/demos/ai-deploy-assistant",
    repositoryUrl: "https://github.com/Hyatin/ai-deploy-assistant",
    startDate: "2025-09",
    updatedDate: "2026-07",
  },
  {
    slug: "dushi",
    title: "Dushi — Gemstone Trading Simulation",
    shortDescription:
      "A full-stack gemstone trading simulation featuring blind auctions, stone processing, dynamic appraisal, and a data-driven game economy built with ASP.NET Core, Unity, and PostgreSQL.",
    description:
      "Dushi is a full-stack gemstone trading simulation game that recreates the uncertainty, risk, and decision-making involved in the rough-stone market. Players acquire unidentified stones through blind bidding, choose how to process them, estimate their potential value, and sell them through different market channels.\n\nThe project focuses on building a game economy in which every decision has measurable consequences. A stone may be opened, cut, polished, or turned into a finished product, but each additional step introduces cost and risk. Players must balance incomplete information, processing expenses, market conditions, and expected returns before deciding whether to continue investing or sell.",
    category: "game-dev",
    status: "active",
    featured: true,
    technologies: ["C#", ".NET", "ASP.NET Core", "Unity 6", "PostgreSQL", "SQLite", "xUnit"],
    coverImage: "/images/projects/dushi.jpg",
    repositoryUrl: "https://github.com/Hyatin/dushi",
    startDate: "2026-03",
    updatedDate: "2026-07",
  },
  {
    slug: "mengyin-yishu",
    title: "梦吟忆述 — Mengyin Yishu",
    shortDescription:
      "A long-form Chinese urban mystery novel combining supernatural dreams, family secrets, historical puzzles, and a structured narrative system designed for consistent serialized storytelling.",
    description:
      "《梦吟忆述》is a long-form Chinese mystery novel combining urban suspense, supernatural dreams, family secrets, historical puzzles, and the conflict between modern capital and an ancient secret.\n\nThe story follows Lin Yi, a recent graduate whose immediate goal is simple: find a programming job, earn a stable income, and live an ordinary life. That expectation begins to collapse when a technology company he has never contacted invites him to an unusual interview.\n\nWhat initially appears to be a series of coincidences gradually becomes evidence of a much larger mystery involving inherited dream abilities, a secretive family with a history spanning centuries, and a black object that has repeatedly appeared at critical moments in Chinese history.",
    category: "creative",
    status: "active",
    featured: true,
    technologies: ["Markdown", "Narrative Architecture", "Worldbuilding", "Continuity System"],
    coverImage: "/images/projects/mengyin-yishu.png",
    startDate: "2024-01",
    updatedDate: "2026-07",
  },
  {
    slug: "castle-intrigue",
    title: "Castle Intrigue",
    shortDescription:
      "A multiplayer social deduction game built with Unreal Engine 5, combining hidden motives, environmental murder systems, spatial evidence, AI simulation, and server-authoritative gameplay.",
    description:
      "Castle Intrigue is a multiplayer social deduction and covert-action game set inside a stylised 3D castle. Designed for 4–8 players, the game combines hidden motives, environmental interactions, spatial reasoning, evidence collection, and social deduction.\n\nUnlike conventional deduction games built around fixed opposing teams, most players may have a motive to kill the castle lord, but they are not necessarily allies. Each player has an independent identity, objective, access route, and set of opportunities.\n\nThe central mystery is not simply identifying who wanted the castle lord dead. Players must reconstruct what actually happened through photographs, environmental changes, guard records, room transitions, sound cues, and timeline analysis.",
    category: "game-dev",
    status: "active",
    featured: true,
    technologies: ["Unreal Engine 5", "C++", "Python", "Server-Authoritative Multiplayer"],
    coverImage: "/images/projects/castle-intrigue.jpg",
    startDate: "2025-01",
    updatedDate: "2026-07",
  },
  {
    slug: "cookwhat",
    title: "CookWhat",
    shortDescription:
      "Edge AI ingredient recognition and recipe recommendation — 237 classes of on-device vision on Raspberry Pi 5, paired with a deterministic recipe engine.",
    description:
      "CookWhat answers a practical household question: what can I cook with the ingredients I already have? Photos taken in a real kitchen are processed locally on a Raspberry Pi 5 — multi-scale overlapping crops feed a frozen SigLIP 2 visual encoder and 237 class-specific scoring heads, and every candidate is confirmed or corrected by the user before it enters the cooking session.\n\nConfirmed ingredients map onto a standardized ingredient ontology of 1,181 entities and match against 2,855 active bilingual recipe records with per-recipe provenance. Results come as two ranked groups — dishes you can cook now and dishes that need only a few more ingredients — with difficulty, time estimates, missing items, substitutions and full recipe steps.\n\nThe product is live at hyatin.com/cook with photo recognition (1.3.9 Beta), ingredient search, kitchen profiles, accounts, favorites and recipe detail. Vision inference is entirely on-device: no cloud AI calls, photos never leave the home server, and nothing enters the ingredient list without explicit user confirmation.",
    category: "applied-ai",
    status: "active",
    featured: true,
    technologies: ["Python", "FastAPI", "SQLite", "ONNX Runtime", "SigLIP 2", "PyTorch", "Raspberry Pi 5"],
    coverImage: "/images/projects/cookwhat/vision-recognize.png",
    demoUrl: "/cookwhat",
    startDate: "2026-08",
    updatedDate: "2026-12",
  },
  {
    slug: "resume-analyzer",
    title: "Resume Analyzer",
    shortDescription:
      "An AI-powered tool that analyzes resumes and provides improvement suggestions.",
    description:
      "Resume Analyzer uses natural language processing to evaluate resumes against job descriptions, providing detailed feedback on content relevance, keyword optimization, and structural improvements.",
    category: "applied-ai",
    status: "planned",
    featured: false,
    technologies: ["Python", "FastAPI", "NLP", "React"],
    coverImage: "/images/projects/resume-analyzer.jpg",
    startDate: "2026-08",
  },
];

export function getProjectBySlug(slug: string): Project | undefined {
  return projects.find((p) => p.slug === slug);
}

export function getFeaturedProjects(): Project[] {
  return projects.filter((p) => p.featured);
}

export function getProjectsByCategory(category: Project["category"]): Project[] {
  return projects.filter((p) => p.category === category);
}
