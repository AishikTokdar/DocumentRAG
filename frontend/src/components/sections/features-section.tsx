import { useState } from "react";
import { ArrowUpRight, Columns3, Download, ScanSearch } from "lucide-react";
import { MotionScene } from "@/components/ui/motion-scene";

const features = [
  { title: "Find a precise answer", description: "Look up a requirement, date, or definition and inspect the original passage.", icon: ScanSearch },
  { title: "Compare documents", description: "See where PDFs agree or differ in a matrix with citations for individual findings.", icon: Columns3 },
  { title: "Keep a record", description: "Revisit conversations in this browser or export as PDF, text, or Markdown.", icon: Download },
];

const sources = [
  { file: "Plan A.pdf", page: 8, week: "Week 4", excerpt: "The pilot starts in week one. The rollout will conclude in week four." },
  { file: "Plan B.pdf", page: 11, week: "Week 6", excerpt: "Pilot activities begin in week one. Full deployment is scheduled for the end of week six." },
];

export function FeaturesSection() {
  const [active, setActive] = useState(0);
  const source = sources[active]!;

  return (
    <section className="signal-region signal-evidence" id="evidence" aria-labelledby="evidence-title">
      <MotionScene scene="pages" highlight={active} viewAngle={active * 38} />
      <div className="signal-frame signal-section">
        <div className="signal-evidence-layout">
          <div>
            <p className="signal-kicker"><ScanSearch size={17} /> Evidence preview</p>
            <h2 id="evidence-title">Open the page behind the answer.</h2>
            <p className="signal-lead">Try a citation from this comparison of two fictional rollout plans.</p>
          </div>
          <div className="signal-comparison">
            <p>When does each rollout finish?</p>
            <div className="signal-citations" role="group" aria-label="Example citations">
              {sources.map(({ file, page, week }, index) => (
                <button key={file} type="button" aria-pressed={index === active} aria-controls="source-excerpt" onClick={() => setActive(index)}>
                  <strong>{week}</strong><span>{file} · p. {page} <ArrowUpRight size={14} /></span>
                </button>
              ))}
            </div>
            <blockquote id="source-excerpt" aria-live="polite">
              <span key={source.file} className="signal-source-text">“{source.excerpt}”<cite>{source.file} · page {source.page}</cite></span>
            </blockquote>
          </div>
        </div>
        <div className="signal-feature-grid">
          {features.map(({ title, description, icon: Icon }) => (
            <article key={title}><Icon size={24} aria-hidden="true" /><h3>{title}</h3><p>{description}</p></article>
          ))}
        </div>
      </div>
    </section>
  );
}
