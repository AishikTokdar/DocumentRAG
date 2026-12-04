import * as React from "react";
import {
  Activity,
  BookOpen,
  ExternalLink,
  Files,
  MessageSquare,
  RefreshCw,
  Server,
  Cpu,
} from "lucide-react";
import { PageWrapper, SectionWrapper } from "@/components/layout/page-wrapper";
import { GlassCard, GlassCardContent } from "@/components/ui/glass-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { MotionScene } from "@/components/ui/motion-scene";
import { SceneViewer } from "@/components/ui/scene-viewer";
import { useHealth } from "@/hooks/use-health";
import { fetchRuntimeSummary } from "@/lib/api";
import { resolveApiBaseUrl, joinApiUrl } from "@/lib/constants";
import type { RuntimeSummary } from "@/types";

export function ApiStatusPage() {
  const health = useHealth();
  const abortRef = React.useRef<AbortController | null>(null);
  const [data, setData] = React.useState<RuntimeSummary | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [refreshing, setRefreshing] = React.useState(false);
  const [err, setErr] = React.useState<string | null>(null);
  const activeApiUrl = resolveApiBaseUrl() || (typeof window !== "undefined" ? window.location.origin : "");

  const load = React.useCallback(async (isRefresh: boolean) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    if (isRefresh) setRefreshing(true);
    else setLoading(true);
    setErr(null);
    try {
      const d = await fetchRuntimeSummary({ signal: controller.signal });
      if (controller.signal.aborted) return;
      setData(d);
    } catch (e) {
      if (controller.signal.aborted) return;
      setErr(e instanceof Error ? e.message : "Failed to load");
      setData(null);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
      if (!controller.signal.aborted) setRefreshing(false);
    }
  }, []);

  React.useEffect(() => {
    void load(false);
    return () => abortRef.current?.abort();
  }, [load]);

  const docsUrl = joinApiUrl("/docs");
  const missingValue = loading ? "Loading…" : "Unavailable";
  const metrics = [
    { label: "Upload requests", value: data?.total_pdf_uploads?.toLocaleString() ?? missingValue, icon: Files },
    { label: "Completed answers", value: data?.total_chat_completions?.toLocaleString() ?? missingValue, icon: MessageSquare },
    { label: "Providers ready", value: data?.llm_providers_ready != null ? `${data.llm_providers_ready} of ${data.providers}` : missingValue, icon: Server },
    { label: "Default model", value: data?.default_model ?? missingValue, icon: Cpu },
  ];

  return (
    <PageWrapper>
      <SectionWrapper className="desk-status">
        <div className="signal-region signal-status-hero signal-scene-layout mb-8">
          <div>
            <p className="signal-kicker"><Activity size={17} /> Service diagnostics</p>
            <h1>API status</h1>
            <p className="signal-endpoint">Base URL <span>{activeApiUrl}</span></p>
            <div className="signal-status-actions">
            <Button
              variant="outline"
              size="sm"
              onClick={() => { void load(true); void health.checkNow(); }}
              disabled={loading || refreshing}
            >
              <RefreshCw className={`w-3.5 h-3.5 mr-1 ${refreshing ? "animate-spin" : ""}`} />
              Refresh
            </Button>
            <Button variant="outline" size="sm" asChild>
              <a href={docsUrl} target="_blank" rel="noopener noreferrer">
                <BookOpen className="w-3.5 h-3.5 mr-1" />
                OpenAPI Docs
                <ExternalLink className="w-3 h-3 ml-1 opacity-50" />
              </a>
            </Button>
            </div>
          </div>
          <SceneViewer scene="radar" label="API radar" />
        </div>

        <p className="signal-status-summary mb-4" role="status">Backend connection: {health.status}. Last health check: {health.lastChecked?.toLocaleTimeString() ?? "Pending"}.</p>

        {(err || health.status === "disconnected") && (
          <GlassCard padding="default" className="mb-6 border-red-500/50 bg-red-50 dark:bg-red-950/20 text-red-700 dark:text-red-300">
            <p role="alert" className="text-sm font-medium">Could not load the backend status: {err || "Backend service offline"}</p>
            <p className="text-xs mt-1 opacity-90 leading-relaxed">
              Could not connect to <code className="font-mono bg-red-100 dark:bg-red-900/40 px-1 rounded">{activeApiUrl}</code>.
              <br />
              If you just started the backend, wait for it to finish starting and select Refresh.
              For a hosted frontend, check that <code>VITE_API_BASE_URL</code> was set to the backend origin when it was built and that the backend allows this site in <code>CORS_ORIGINS</code>.
            </p>
          </GlassCard>
        )}

        <section aria-labelledby="project-metrics" className="mb-8">
          <h2 id="project-metrics" className="text-lg font-bold mb-2">Project metrics</h2>
          <p className="signal-status-summary mb-4">
            Totals are for this backend deployment. Each successful upload request counts once, including a batch of PDFs.
          </p>
          <div className="signal-region signal-status-metrics grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <MotionScene scene="wave" />
            {metrics.map(({ label, value, icon: Icon }) => (
              <GlassCard key={label} padding="default">
                <GlassCardContent className="space-y-1">
                  <h3 className="flex items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400">
                    {label}
                    <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  </h3>
                  <p className="font-semibold text-zinc-900 dark:text-zinc-100 break-words">{value}</p>
                </GlassCardContent>
              </GlassCard>
            ))}
          </div>
          {data?.embedding_chunk_tokens != null && data.embedding_overlap_tokens != null && (
            <p className="signal-status-summary mt-3">
              Indexing uses {data.embedding_chunk_tokens}-token chunks with {data.embedding_overlap_tokens} tokens of overlap.
            </p>
          )}
        </section>

        <div className="signal-region signal-status-providers space-y-4">
          <MotionScene scene="network" />
            <h2 className="text-lg font-bold text-zinc-900 dark:text-zinc-100">
              Provider status
            </h2>
            <p className="signal-status-summary">Provider readiness reflects credentials and observed failures during use. It does not run live model checks.</p>
            {data?.providers_detail?.length ? <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {data.providers_detail.map((provider) => (
                <GlassCard key={provider.id} padding="default">
                  <GlassCardContent className="flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100 capitalize">
                        {provider.display_name}
                      </h3>
                    </div>
                    <Badge variant={provider.status === "working" ? "success" : provider.status === "partial" ? "warning" : "secondary"}>
                      {provider.status === "working" ? "Ready" : provider.status.replace(/_/g, " ")}
                    </Badge>
                  </GlassCardContent>
                </GlassCard>
              ))}
            </div> : <p className="signal-status-summary">{loading ? "Checking provider configuration…" : data ? "No providers are configured." : "Provider configuration is unavailable."}</p>}
        </div>
      </SectionWrapper>
    </PageWrapper>
  );
}
