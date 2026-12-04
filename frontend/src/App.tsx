import { useEffect } from "react";
import { BrowserRouter, Routes, Route, useLocation } from "react-router-dom";
import { AnimatePresence, MotionConfig } from "framer-motion";
import { Sentry } from "@/lib/sentry";
import { ThemeProvider } from "@/context/theme-context";
import { HealthProvider } from "@/context/health-context";
import { BackendNotice } from "@/components/layout/backend-notice";
import { ChatProvider } from "@/context/chat-context";
import { ScrollToTop } from "@/components/layout/scroll-to-top";
import { HomePage } from "@/pages/home";
import { ChatPage } from "@/pages/chat";
import { ApiStatusPage } from "@/pages/api-status";
import { NotFoundPage, SitePage } from "@/pages/site-pages";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";

const pageTitles = new Map([
  ["/", "Your document workspace"], ["/chat", "Document workspace"],
  ["/api-status", "API status"], ["/about", "About"],
  ["/privacy", "Privacy policy"], ["/terms", "Terms and conditions"],
]);

function PageMetadata() {
  const { pathname } = useLocation();
  useEffect(() => {
    const path = pathname.replace(/\/$/, "") || "/";
    const title = pageTitles.get(path);
    document.title = `${title ?? "Page not found"} | DocumentRAG`;
    const indexable = !!title && path !== "/chat";
    document.querySelector('meta[name="robots"]')?.setAttribute("content", indexable ? "index, follow, max-image-preview:large" : "noindex, follow");
    const canonical = document.querySelector<HTMLLinkElement>('link[rel="canonical"]');
    const url = new URL(path, "https://document-rag.vercel.app").href;
    canonical?.setAttribute("href", url);
    document.querySelector('meta[property="og:url"]')?.setAttribute("content", url);
  }, [pathname]);
  return null;
}

function AppFallback() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-zinc-950 text-zinc-100">
      <div className="text-center max-w-md px-6">
        <h1 className="text-2xl font-bold mb-3">Something went wrong</h1>
        <p className="text-zinc-400 mb-6">
          An unexpected error occurred.
        </p>
        <button
          onClick={() => window.location.reload()}
          className="px-6 py-2.5 rounded-xl bg-zinc-100 text-zinc-900 font-medium hover:bg-zinc-200 transition-colors"
        >
          Reload page
        </button>
      </div>
    </div>
  );
}

function App() {
  return (
    <Sentry.ErrorBoundary fallback={<AppFallback />} showDialog>
      <MotionConfig reducedMotion="user">
      <ThemeProvider>
        <HealthProvider>
        <BrowserRouter>
          <TooltipProvider delayDuration={350}>
            <Toaster />
            <ScrollToTop />
              <PageMetadata />
            <BackendNotice />
            <ChatProvider>
              <AnimatePresence mode="wait">
                <Routes>
                  <Route path="/" element={<HomePage />} />
                  <Route path="/chat" element={<ChatPage />} />
                  <Route path="/api-status" element={<ApiStatusPage />} />
                  <Route path="/about" element={<SitePage kind="about" />} />
                  <Route path="/privacy" element={<SitePage kind="privacy" />} />
                  <Route path="/terms" element={<SitePage kind="terms" />} />
                  <Route path="*" element={<NotFoundPage />} />
                </Routes>
              </AnimatePresence>
            </ChatProvider>
          </TooltipProvider>
        </BrowserRouter>
        </HealthProvider>
      </ThemeProvider>
      </MotionConfig>
    </Sentry.ErrorBoundary>
  );
}

export default App;
