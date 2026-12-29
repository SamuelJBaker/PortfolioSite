import { assetUrl } from "../lib/assets";

export type Profile = {
  name: string;
  /** Hero eyebrow. */
  tagline: string;
  /** Hero paragraphs; the first renders as the lead. */
  bio: string[];
  email: string;
  github: string;
  linkedin: string;
  siteUrl: string;
  /** Absolute URL of the resume PDF in the assets bucket; replace the object at /admin/assets to update it. */
  resumePath: string;
};

export const profile: Profile = {
  name: "Samuel J. Baker IV",
  tagline: "Computer Science (AI) graduate, UVA",
  bio: [
    "I completed my B.S. in Computer Science (AI & ML concentration) at the University of Virginia in December 2026, a semester early, and I focus on building production-minded ML systems with measurable performance. My work spans computer vision and applied ML, from data pipelines and model training to evaluation and inference optimization. In parallel, I do performance engineering in C++: profiling hot paths, improving memory layout, and building tooling that keeps systems fast as they scale. At Scaffold Education, I build the platform and infrastructure behind a production LMS used daily by 90+ students.",
    "Outside of code, I care about game design, weightlifting, film, music (guitar), and reading. If you want a quick snapshot of what I am doing other than projects, scroll to the Now section.",
  ],
  email: "samuel.j.baker908@gmail.com",
  github: "https://github.com/samueljbaker",
  linkedin: "https://www.linkedin.com/in/samuel-j-baker-iv/",
  siteUrl: "https://samueljbaker.dev",
  resumePath: assetUrl("resume/samuel_baker_resume.pdf"),
};

/** mailto link with the subject "Portfolio <en dash> {name}". */
export const mailtoHref = `mailto:${profile.email}?subject=${encodeURIComponent(
  `Portfolio \u2013 ${profile.name}`
)}`;

/** mailto link for the console's hire command and window.sjb.hire(). */
export const hireMailtoHref = `mailto:${profile.email}?subject=${encodeURIComponent(
  "Hiring: Samuel Baker"
)}`;
