export type Experience = {
  company: string;
  role: string;
  location: string;
  /** Display string, e.g. "May 2026". */
  start: string;
  end: string | "Present";
  bullets: string[];
  tags: string[];
};

export const experience: Experience[] = [
  {
    company: "Scaffold Education",
    role: "Software Engineer, Platform and Infrastructure",
    location: "Charlottesville, VA",
    start: "May 2026",
    end: "Present",
    bullets: [
      "Architected and shipped a chemical engineering LMS (66 course pages, 55 modules) in daily production use by 90+ students, built as static React 18 pages with no build step and every dependency self-hosted so it loads on a university network that may block CDNs.",
      "Run the platform on Cloudflare Workers: a JavaScript worker serves the site and routes API calls to a standard-library Python Worker backed by a D1 (SQLite) database. Migrating the remaining routes off the original FastAPI service, with Alembic as the schema source of truth and every push to main deployed automatically.",
      "Built the telemetry pipeline and instructor progress dashboard (14,700+ per-question attempt events); diagnosed session-expiry and reveal-forfeit bugs from the event data, then shipped server-derived completion and a backfill restoring progress for 30 students. Python ops scripts generate enrollment files, completion reports, and a weekly digest.",
      "Designed the identity system: HMAC-SHA256 pseudonymization with a custodian-held pepper, httpOnly HS256 JWT cookie sessions, PBKDF2-SHA256 password hashing sized to the Workers CPU limit, role-gated instructor access, and a re-sealable identity map so only the grading professor can de-pseudonymize progress.",
    ],
    tags: ["Cloudflare Workers", "Python", "D1 (SQLite)", "React", "Auth", "Telemetry"],
  },
];
