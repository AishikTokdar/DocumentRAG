import { ArrowUp, ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { MotionScene } from "@/components/ui/motion-scene";
import { SOCIAL_LINKS } from "@/lib/constants";

export function Footer() {
  return (
    <footer className="signal-region signal-footer">
      <MotionScene scene="horizon" />
      <div className="signal-frame signal-footer-inner">
        <div>
          <Link to="/" className="desk-wordmark"><img className="desk-logo" src="/logo.svg" width={36} height={36} alt="" />DocumentRAG</Link>
          <p>A document workspace by Aishik Tokdar.</p>
        </div>
        <nav aria-label="Footer">
          <Link to="/chat">Workspace</Link>
          <Link to="/api-status">API status</Link>
          <Link to="/about">About & help</Link>
          <Link to="/privacy">Privacy policy</Link>
          <Link to="/terms">Terms and conditions</Link>
          <a href={SOCIAL_LINKS.repository} target="_blank" rel="noopener noreferrer">Source code <ArrowUpRight size={14} /></a>
        </nav>
        <a href="#main-content" className="signal-back">Back to content <ArrowUp size={15} /></a>
      </div>
    </footer>
  );
}
