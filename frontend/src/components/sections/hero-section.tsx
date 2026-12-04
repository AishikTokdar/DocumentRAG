import { ArrowDown, ArrowUpRight, Terminal } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { MotionScene } from "@/components/ui/motion-scene";

const examples = [
  { label: "Rollout timing", question: "When does each rollout finish?", values: ["Week 4", "Week 6"], check: "Verify the completion dates", summary: "Plan A finishes two weeks before Plan B." },
  { label: "Pilot start", question: "When does the pilot start in each plan?", values: ["Week 1", "Week 1"], check: "Verify the start dates", summary: "Both plans start the pilot in week one." },
] as const;

export function HeroSection() {
  const [active, setActive] = useState(0);
  const example = examples[active]!;
  return (
    <>
    <section className="signal-region signal-hero" aria-labelledby="home-title">
      <MotionScene scene="core" viewAngle={active * 40} highlight={active === 0 ? 0 : 0.5} />
      <div className="signal-frame signal-hero-grid">
        <div className="signal-hero-copy">
          <p className="signal-kicker"><Terminal size={16} /> PDF retrieval and evidence</p>
          <h1 id="home-title">Interrogate<br /><span>your PDFs.</span></h1>
          <p className="signal-lead">Ask across up to five documents. See what they say, where they differ, and exactly which pages support the answer.</p>
          <div className="signal-actions">
            <Link className="signal-button" to="/chat">Open workspace <ArrowUpRight size={18} /></Link>
            <a className="signal-secondary" href="#pipeline">Follow the workflow <ArrowDown size={16} /></a>
          </div>
        </div>
        <ul className="signal-facts"><li>Up to 5 PDFs · 50 MB combined</li><li>Page-level citations</li><li>Multi-document comparisons</li></ul>
      </div>
    </section>
    <section className="signal-region signal-retrieval" aria-labelledby="retrieval-title">
      <MotionScene scene="terrain" viewAngle={active * 40} highlight={active === 0 ? 0 : 0.5} />
      <div className="signal-frame signal-section signal-scene-layout">
        <div>
          <p className="signal-kicker"><Terminal size={17} /> Retrieval demo</p>
          <h2 id="retrieval-title">Two PDFs. Two questions.</h2>
          <p className="signal-lead">Switch between two sample questions to see how the same documents support different answers.</p>
          <a className="signal-secondary" href="#evidence">Read the sample sources <ArrowDown size={16} /></a>
        </div>
        <div className="signal-terminal" aria-label="Example retrieval trace">
          <div className="signal-terminal-bar"><span><Terminal size={15} /> Example retrieval trace</span><span>Sample PDFs</span></div>
          <div className="signal-terminal-body">
            <div className="signal-terminal-queries" role="group" aria-label="Sample questions">
              {examples.map(({ label }, index) => (
                <button key={label} type="button" aria-controls="retrieval-example" aria-pressed={active === index}
                  onClick={() => setActive(index)}>{label}</button>
              ))}
            </div>
            <div id="retrieval-example" aria-live="polite">
              <div key={example.label} className="signal-source-text">
                <p className="signal-terminal-question">› {example.question}</p>
                <dl className="signal-terminal-trace">
                  <div><dt>[retrieve]</dt><dd>Keyword + semantic search</dd></div>
                  <div><dt>[rank]</dt><dd>Merge passage rankings</dd></div>
                  <div><dt>[check]</dt><dd>{example.check}</dd></div>
                </dl>
                <div className="signal-terminal-results">
                  <p>Plan A <strong>{example.values[0]}</strong><span>Plan A.pdf · p. 8</span></p>
                  <p>Plan B <strong>{example.values[1]}</strong><span>Plan B.pdf · p. 11</span></p>
                </div>
                <p className="signal-terminal-summary">{example.summary}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
    </>
  );
}
