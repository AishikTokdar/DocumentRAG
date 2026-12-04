import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { PageWrapper } from "@/components/layout/page-wrapper";
import { FeaturesSection } from "@/components/sections/features-section";
import { HeroSection } from "@/components/sections/hero-section";
import { PipelineSection } from "@/components/sections/pipeline-section";
import { SceneViewer } from "@/components/ui/scene-viewer";

export function HomePage() {
  return (
    <PageWrapper>
      <HeroSection />
      <PipelineSection />
      <FeaturesSection />
      <section className="signal-region signal-launch" aria-labelledby="launch-title">
        <div className="signal-frame signal-section signal-scene-layout">
          <div>
            <h2 id="launch-title">What’s in your documents?</h2>
            <p className="signal-lead">Bring a PDF with readable text, ask your first question, and check the answer against the cited pages.</p>
            <div className="signal-actions">
              <Link className="signal-button" to="/chat">Open workspace <ArrowUpRight size={18} /></Link>
              <Link className="signal-secondary" to="/about">About DocumentRAG <ArrowUpRight size={16} /></Link>
            </div>
          </div>
          <SceneViewer scene="layers" label="index layers" />
        </div>
      </section>
    </PageWrapper>
  );
}

export default HomePage;
