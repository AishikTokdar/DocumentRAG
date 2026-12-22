import { ArrowUpRight, BookOpen, FileText, ScanSearch, ShieldCheck } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { PageWrapper } from "@/components/layout/page-wrapper";
import { MotionScene, type Scene } from "@/components/ui/motion-scene";
import { SceneViewer } from "@/components/ui/scene-viewer";
import { SOCIAL_LINKS } from "@/lib/constants";
import { SESSION_INDEX_RETENTION_DAYS } from "@/lib/session-retention";

type Topic = { id: string; title: string; content: ReactNode };
type PageKind = "about" | "privacy" | "terms";

const repository = SOCIAL_LINKS.repository;
const pages = {
  about: {
    title: "About DocumentRAG",
    intro: "An open-source workspace for asking questions about PDFs, comparing documents, and inspecting the pages behind an answer.",
    icon: BookOpen, scene: "orbit", sceneLabel: "evidence network",
    topics: [
      { id: "documents", title: "What can I upload?", content: <>Upload up to five PDFs, up to 50 MB combined. OCR can read scans and images on pages with selectable text. Detected tables keep their column headings when possible. Check important numbers against the original page. If some pages could not be read, the workspace shows available coverage information.</> },
      { id: "answers", title: "How do I ask and verify an answer?", content: <>In the <Link to="/chat">workspace</Link>, upload a PDF and ask a question about a specific section. Open a citation to see its file, page, and excerpt. In Answer preferences, choose Strict to Source for answers grounded in the PDFs or Hybrid Brain for labeled background knowledge.</> },
      { id: "save-and-reset", title: "How do I keep or clear my work?", content: <>Use Export Chat to save a copy. Saved conversations stay in this browser. Remove documents and start again clears the active document session. Delete a saved conversation separately from Saved conversations.</> },
      { id: "help", title: "Where can I get help?", content: <>If the workspace cannot answer, check <Link to="/api-status">API status</Link> for connectivity and provider readiness. For self-hosting, see the <a href={repository + "/blob/HEAD/README.md"}>setup and deployment guide</a>. Report bugs in the <a href={repository + "/issues"}>GitHub issue tracker</a> and keep private documents out of public issues.</> },
    ],
  },
  privacy: {
    title: "Privacy policy",
    intro: "How DocumentRAG processes PDFs, questions, and conversation data, and how to remove them.",
    icon: ShieldCheck, scene: "shield", sceneLabel: "privacy shield",
    topics: [
      { id: "processing", title: "Documents and questions", content: <>The backend receives your PDFs to extract readable text, index passages, and answer questions. It uses a browser-held session identifier to look up your document workspace. The selected AI provider receives your question and context for answer generation and evidence verification. Context can include document excerpts and prior questions. Deployments that enable cross-provider failover may send that information to another configured provider. Embeddings run locally by default, and optional remote embeddings send text to the configured embedding provider.</> },
      { id: "storage", title: "Browser storage and server retention", content: <>This browser stores the session identifier and preferences. Anonymous workspaces can save conversations on this device. Workspaces behind an authenticated gateway disable browser conversation archives. Server-side indexes can survive a restart when the host preserves storage. Idle indexes expire at startup or during an hourly sweep after {SESSION_INDEX_RETENTION_DAYS} days under the default retention policy. Hosting and AI providers apply their own processing and retention policies.</> },
      { id: "diagnostics", title: "Optional diagnostics", content: <>Application error reporting is off unless the deployment configures Sentry. When enabled, the browser sends redacted error events. The configuration excludes session replay, tracing, and document content.</> },
      { id: "controls", title: "Your controls", content: <>Reset the document session in the workspace to request removal of its server-side document state. Delete saved conversations from workspace history, or clear this site’s data in your browser to remove local copies. Exported files are managed through your device.</> },
      { id: "contact", title: "Privacy questions", content: <>Use the project maintainer’s <a href={SOCIAL_LINKS.github}>GitHub profile</a> to find a contact channel. Keep sensitive information out of public issues. For a self-hosted deployment, contact its operator about its settings and providers.</> },
    ],
  },
  terms: {
    title: "Terms and conditions",
    intro: "Conditions for using this DocumentRAG workspace and its generated answers.",
    icon: FileText, scene: "layers", sceneLabel: "document layers",
    topics: [
      { id: "permitted-use", title: "Permitted use", content: <>Upload and process only documents you have permission to use. You are responsible for following the confidentiality, copyright, and privacy obligations that apply to the documents you provide. Use the service lawfully and respect its access controls, file limits, and request limits.</> },
      { id: "generated-answers", title: "Generated answers", content: <>AI output can be incomplete or contain mistakes. Check important details against the cited pages and original documents before relying on a response. Treat the workspace as a reading and research aid.</> },
      { id: "availability", title: "Availability and exports", content: <>The service is provided as available. Hosting and model availability may change, and server-side document state may expire. Keep your own copies of original documents and export any conversations you need to retain.</> },
      { id: "license", title: "Open-source license", content: <>The project source is available under the <a href={repository + "/blob/HEAD/LICENSE"}>MIT License</a>. Review the <Link to="/privacy">privacy policy</Link> for details about how the hosted workspace handles documents and conversation data.</> },
    ],
  },
} satisfies Record<PageKind, { title: string; intro: string; icon: typeof FileText; scene: Scene; sceneLabel: string; topics: Topic[] }>;

function TopicIndex({ topics }: { topics: Topic[] }) {
  const [active, setActive] = useState<string | null>(null);

  useEffect(() => {
    const sections = topics.map(({ id }) => document.getElementById(id)).reverse();
    let frame = 0;

    function update() {
      frame = 0;
      const readingLine = Math.min(96, window.innerHeight * 0.25);
      const current = sections.find((section) => section && section.getBoundingClientRect().top <= readingLine);
      const anchored = sections.find((section) => section && `#${section.id}` === window.location.hash);
      const anchoredTop = anchored?.getBoundingClientRect().top;
      if (anchoredTop !== undefined && anchoredTop >= 0 && anchoredTop < window.innerHeight / 2) {
        setActive(anchored?.id ?? null);
        return;
      }
      setActive(current?.id ?? null);
    }

    function schedule() {
      if (!frame) frame = requestAnimationFrame(update);
    }

    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    window.addEventListener("hashchange", schedule);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("hashchange", schedule);
    };
  }, [topics]);

  return (
    <nav aria-label="On this page" className="signal-site-index">
      <p>On this page</p>
      {topics.map(({ id, title }) => (
        <a key={id} href={`#${id}`} aria-current={id === active ? "location" : undefined}>{title}</a>
      ))}
    </nav>
  );
}

export function SitePage({ kind }: { kind: PageKind }) {
  const { title, intro, icon: Icon, scene, sceneLabel, topics } = pages[kind];
  return (
    <PageWrapper>
      <div className={`signal-site-page signal-site-page--${kind}`}>
        <section className="signal-region signal-site-hero" aria-labelledby="site-title">
          <div className="signal-frame signal-section signal-scene-layout">
            <div>
              <Icon className="signal-site-icon" size={34} aria-hidden="true" />
              <h1 id="site-title">{title}</h1>
              <p className="signal-lead">{intro}</p>
            </div>
            <SceneViewer key={kind} scene={scene} label={sceneLabel} />
          </div>
        </section>
        <div className="signal-frame signal-site-body">
          <TopicIndex topics={topics} />
          <div>
            {topics.map(({ id, title: heading, content }, index) => (
              <section key={id} id={id} className="signal-region signal-topic" aria-labelledby={`${id}-heading`}>
                <MotionScene scene={index % 2 === 0 ? scene : "horizon"} />
                <div><h2 id={`${id}-heading`}>{heading}</h2><p>{content}</p></div>
              </section>
            ))}
          </div>
        </div>
      </div>
    </PageWrapper>
  );
}

export function NotFoundPage() {
  return (
    <PageWrapper>
      <section className="signal-region signal-site-hero signal-not-found" aria-labelledby="not-found-title">
        <div className="signal-frame signal-section signal-scene-layout">
          <div>
            <p className="signal-kicker"><ScanSearch size={18} /> 404</p>
            <h1 id="not-found-title">Page not found</h1>
            <p className="signal-lead">The page may have moved. Use the overview or open your document workspace.</p>
            <div className="signal-actions"><Link className="signal-button" to="/">Back to overview <ArrowUpRight size={16} /></Link><Link className="signal-secondary" to="/chat">Open workspace <ArrowUpRight size={16} /></Link></div>
          </div>
          <SceneViewer scene="tunnel" label="wireframe tunnel" />
        </div>
      </section>
    </PageWrapper>
  );
}
