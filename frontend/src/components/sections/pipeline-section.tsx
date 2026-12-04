import { useState } from "react";
import { ArrowDownRight, Brain, Download, Filter, Package, ShieldCheck, SlidersHorizontal, Sparkles } from "lucide-react";
import { MotionScene } from "@/components/ui/motion-scene";

const stages = [
  { name: "Extractor", title: "Retrieve relevant passages", description: "Keyword and semantic search find candidate passages across the indexed PDFs. Reciprocal Rank Fusion combines the rankings.", example: "Both plans contribute passages about rollout timing.", icon: Download },
  { name: "Analyzer", title: "Filter the retrieved passages", description: "The analyzer removes empty passages and duplicate text from the same document.", example: "A repeated milestone paragraph from Plan A appears once.", icon: Filter },
  { name: "Preprocessor", title: "Clean the passage text", description: "The preprocessor normalizes whitespace and text encoding while preserving references to the original pages.", example: "Extra line breaks are removed from the rollout schedule.", icon: Sparkles },
  { name: "Optimizer", title: "Fit the evidence into context", description: "The optimizer expands relevant context and fits the evidence within the token budget. For comparisons, it balances passages across documents.", example: "Both plans retain room in the model’s input.", icon: SlidersHorizontal },
  { name: "Synthesizer", title: "Draft an answer", description: "The configured language model drafts an answer using the selected evidence. Comparison questions can produce a matrix with a column for each document.", example: "The draft puts week four and week six side by side.", icon: Brain },
  { name: "Validator", title: "Check draft quality", description: "The validator records length issues and flags wording that indicates uncertainty. Finalization also checks grounding for details such as numbers and quotations.", example: "If the draft says it could not find a rollout date, it is flagged as uncertain.", icon: ShieldCheck },
  { name: "Assembler", title: "Attach page citations", description: "DocumentRAG packages the final answer with source references. Open a citation in the workspace to see the filename, page, and supporting excerpt.", example: "Open Plan A.pdf, page 8, to read the passage.", icon: Package },
];

export function PipelineSection() {
  const [active, setActive] = useState(0);
  const stage = stages[active]!;
  const Icon = stage.icon;

  return (
    <section className="signal-region signal-pipeline" id="pipeline" aria-labelledby="pipeline-title">
      <MotionScene scene="network" highlight={active / (stages.length - 1)} viewAngle={active * 25} />
      <div className="signal-frame signal-section">
        <p className="signal-kicker"><ArrowDownRight size={17} /> Interactive workflow</p>
        <h2 id="pipeline-title">From question to citation.</h2>
        <p className="signal-lead">After upload, DocumentRAG indexes the readable text by page. Hover, focus, or tap a stage to see what happens when you ask a question.</p>
        <div className="signal-pipeline-layout">
          <div className="signal-stage-list" role="group" aria-label="Workflow stages">
            {stages.map(({ name, icon: StageIcon }, index) => (
              <button key={name} type="button" aria-controls="pipeline-detail" aria-pressed={active === index}
                onPointerEnter={(event) => { if (event.pointerType === "mouse") setActive(index); }}
                onFocus={() => setActive(index)} onClick={() => setActive(index)}>
                <span aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
                <StageIcon size={17} aria-hidden="true" />
                {name}
              </button>
            ))}
          </div>
          <article className="signal-stage-detail signal-region" id="pipeline-detail" aria-live="polite">
            <MotionScene scene="orbit" highlight={active / (stages.length - 1)} viewAngle={active * 22} />
            <p className="signal-kicker">Stage {active + 1} of {stages.length} / {stage.name}</p>
            <Icon className="signal-stage-icon" size={32} aria-hidden="true" />
            <h3>{stage.title}</h3>
            <p>{stage.description}</p>
            <p className="signal-stage-example"><span>Sample trace</span>{stage.example}</p>
          </article>
        </div>
      </div>
    </section>
  );
}
