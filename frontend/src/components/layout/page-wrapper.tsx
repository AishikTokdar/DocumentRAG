import * as React from "react";
import { motion, useReducedMotion, useScroll, type Variants } from "framer-motion";
import { cn } from "@/lib/utils";
import { Header } from "./header";
import { Footer } from "./footer";

export interface PageWrapperProps {
  children: React.ReactNode;
  showBackground?: boolean;
  showFooter?: boolean;
  className?: string;
  noAnimation?: boolean;
  clipHorizontal?: boolean;
}

const pageVariants: Variants = {
  initial: {
    opacity: 0,
    y: 10,
  },
  animate: {
    opacity: 1,
    y: 0,
    transition: {
      duration: 0.25,
      ease: "easeOut",
    },
  },
  exit: {
    opacity: 0,
    y: -10,
    transition: {
      duration: 0.15,
    },
  },
};

function ReadingProgress() {
  const { scrollYProgress } = useScroll();
  return <motion.div className="signal-reading-progress" aria-hidden="true" style={{ scaleX: scrollYProgress }} />;
}

export function PageWrapper({
  children,
  showFooter = true,
  className,
  noAnimation = false,
  clipHorizontal = true,
}: PageWrapperProps) {
  const reduceMotion = useReducedMotion();
  const content = (
    <main id="main-content" tabIndex={-1} className={cn("flex-1 min-h-0", className)}>{children}</main>
  );

  return (
    <div
      className={cn(
        "app-shell min-h-screen w-full flex flex-col relative",
        clipHorizontal ? "overflow-x-clip" : "overflow-x-visible",
      )}
    >
      <Header />
      {!reduceMotion && <ReadingProgress />}

      {noAnimation || reduceMotion ? (
        content
      ) : (
        <motion.div
          className="flex-1 min-h-0 flex flex-col"
          initial="initial"
          animate="animate"
          exit="exit"
          variants={pageVariants}
        >
          {content}
        </motion.div>
      )}

      {showFooter && <Footer />}
    </div>
  );
}

export interface SectionWrapperProps {
  children: React.ReactNode;
  className?: string;
  id?: string;
  ariaLabel?: string;
}

export function SectionWrapper({
  children,
  className,
  id,
  ariaLabel,
}: SectionWrapperProps) {
  return (
    <section
      id={id}
      aria-label={ariaLabel}
      className={cn(
        "w-full max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 sm:py-16",
        className,
      )}
    >
      {children}
    </section>
  );
}
