import React, { useRef, useState } from "react";
import { motion, useMotionTemplate, useMotionValue, useSpring } from "framer-motion";
import { Cpu, Database, FileSearch, Layers, Sparkles } from "lucide-react";
import { ScoreOSLogoMark } from "@/components/common/BrandLogo";
import type { DashboardSummary } from "@/types/api";

/**
 * Interactive cursor-tracked 3D stacked OS desk stage.
 * Uses pure CSS 3D perspective + Framer Motion springs (no heavy WebGL)
 * and displays live real ScoreOS telemetry (never fabricated stats).
 */
export function OSDeskStage3D({ dash }: { dash: DashboardSummary }) {
  const stageRef = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState(false);

  const mx = useMotionValue(0);
  const my = useMotionValue(0);
  const glareX = useMotionValue(50);
  const glareY = useMotionValue(30);

  const rotateY = useSpring(mx, { stiffness: 160, damping: 20, mass: 0.6 });
  const rotateX = useSpring(my, { stiffness: 160, damping: 20, mass: 0.6 });
  const glareBg = useMotionTemplate`radial-gradient(240px circle at ${glareX}% ${glareY}%, rgba(255,255,255,0.22), transparent 70%)`;

  const handleMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    mx.set((px - 0.5) * 16 - 9);
    my.set((0.5 - py) * 12 + 7);
    glareX.set(px * 100);
    glareY.set(py * 100);
  };

  const reset = () => {
    setHovered(false);
    mx.set(-9);
    my.set(7);
    glareX.set(50);
    glareY.set(30);
  };

  // Initialize calm architectural tilt angle
  React.useEffect(() => {
    mx.set(-9);
    my.set(7);
  }, [mx, my]);

  const docCount = dash.documents_count;
  const subjCount = dash.subjects_count;
  const chunkCount = dash.chunks_count;

  return (
    <div
      ref={stageRef}
      onMouseEnter={() => setHovered(true)}
      onMouseMove={handleMove}
      onMouseLeave={reset}
      className="relative hidden lg:flex h-[340px] w-[420px] shrink-0 items-center justify-center select-none"
      style={{ perspective: "1200px" }}
    >
      {/* Subtle studio ambient glow behind stack */}
      <div
        className="pointer-events-none absolute inset-6 rounded-full opacity-60 blur-3xl"
        style={{
          background:
            "radial-gradient(circle at 35% 35%, rgba(30,78,216,0.22), transparent 60%), radial-gradient(circle at 75% 70%, rgba(13,115,107,0.18), transparent 60%)",
        }}
      />

      <motion.div
        style={{
          rotateX,
          rotateY,
          transformStyle: "preserve-3d",
        }}
        className="relative h-[260px] w-[356px]"
      >
        {/* LAYER 1 (Deepest): Syllabus Index Plane */}
        <motion.div
          animate={{ y: hovered ? -10 : 0 }}
          transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
          className="absolute -right-6 -top-6 h-[138px] w-[248px] rounded-[16px] border border-[var(--border-default)] bg-[var(--surface-panel)]/95 p-3.5 shadow-[var(--shadow-md)] backdrop-blur-sm"
          style={{ transform: "translateZ(-42px)" }}
        >
          <div className="flex items-center justify-between text-[9.5px] font-mono text-[var(--text-tertiary)]">
            <span className="inline-flex items-center gap-1.5">
              <Layers className="h-3 w-3 text-[var(--accent-secondary)]" />
              SYLLABUS ENGINE
            </span>
            <span>{subjCount} SUBJ</span>
          </div>
          <div className="mt-3 space-y-2">
            {[
              { label: "Hierarchy Ready", bar: "w-3/4", color: "bg-[var(--accent-secondary)]/75" },
              { label: "Units & Topics", bar: "w-1/2", color: "bg-[var(--accent-primary)]/55" },
            ].map((row) => (
              <div key={row.label} className="space-y-1">
                <div className="flex items-center justify-between text-[9.5px] text-[var(--text-secondary)]">
                  <span>{row.label}</span>
                </div>
                <div className="h-1 w-full rounded-full bg-[var(--surface-inset)]">
                  <div className={`h-full rounded-full ${row.bar} ${row.color}`} />
                </div>
              </div>
            ))}
          </div>
        </motion.div>

        {/* LAYER 2 (Middle): Local Hybrid RAG Console */}
        <motion.div
          animate={{ y: hovered ? 12 : 4, x: hovered ? -8 : -2 }}
          transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
          className="absolute -left-10 -bottom-6 h-[112px] w-[282px] rounded-[16px] border border-[var(--border-default)] bg-[var(--surface-elevated)] p-3.5 shadow-[var(--shadow-lg)]"
          style={{ transform: "translateZ(-8px)" }}
        >
          <div className="flex items-center justify-between text-[9.5px] font-mono text-[var(--text-tertiary)]">
            <span className="inline-flex items-center gap-1.5">
              <FileSearch className="h-3 w-3 text-[var(--accent-primary)]" />
              RAG RETRIEVER
            </span>
            <span className="rounded bg-[var(--surface-subtle)] px-1.5 py-0.5 text-[8.5px] text-[var(--text-secondary)]">
              RRF · BM25
            </span>
          </div>
          <div className="mt-2 flex items-center gap-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--surface-inset)] px-2.5 py-1.5 text-[10px] font-mono text-[var(--text-secondary)]">
            <span className="text-[var(--accent-primary)]">&gt;</span>
            <span className="truncate">query indexed_chunks --local</span>
          </div>
          <div className="mt-2 flex items-center justify-between text-[10px]">
            <span className="text-[var(--text-tertiary)]">Chunks indexed</span>
            <span className="font-mono font-medium text-[var(--text-primary)] tabular-nums">
              {chunkCount}
            </span>
          </div>
        </motion.div>

        {/* LAYER 3 (Front Primary): ScoreOS Kernel Status Card */}
        <div
          className="absolute inset-x-4 top-[42px] h-[144px] overflow-hidden rounded-[20px] liquid-glass"
          style={{ transform: "translateZ(36px)" }}
        >
          {/* Specular cursor sheen overlay */}
          <motion.div
            className="pointer-events-none absolute inset-0"
            style={{ background: glareBg }}
          />
          {/* Top anodized header strip */}
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--surface-subtle)]/70 px-4 py-2">
            <div className="flex items-center gap-2">
              <ScoreOSLogoMark className="h-4.5 w-4.5 ring-1 ring-[var(--border-default)]" />
              <span className="font-mono text-[10px] font-medium tracking-[0.06em] uppercase text-[var(--text-secondary)]">
                ScoreOS · Local Vault
              </span>
            </div>
            <span className="font-mono text-[9.5px] text-[var(--text-tertiary)]">v0.1</span>
          </div>

          {/* Real Live Engine Readouts */}
          <div className="relative p-4 space-y-3">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-2">
                <p className="text-[9px] font-mono uppercase text-[var(--text-tertiary)]">Subjects</p>
                <p className="mt-0.5 text-[18px] font-semibold leading-none tracking-[-0.03em] text-[var(--text-primary)] tabular-nums">
                  {subjCount}
                </p>
              </div>
              <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-2">
                <p className="text-[9px] font-mono uppercase text-[var(--text-tertiary)]">Docs</p>
                <p className="mt-0.5 text-[18px] font-semibold leading-none tracking-[-0.03em] text-[var(--text-primary)] tabular-nums">
                  {docCount}
                </p>
              </div>
              <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--surface-panel)] px-2.5 py-2">
                <p className="text-[9px] font-mono uppercase text-[var(--text-tertiary)]">Vectors</p>
                <p className="mt-0.5 text-[18px] font-semibold leading-none tracking-[-0.03em] text-[var(--text-primary)] tabular-nums">
                  {dash.embedded_chunks_count}
                </p>
              </div>
            </div>

            <div className="flex items-center justify-between text-[10.5px] pt-0.5">
              <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                <Database className="h-3 w-3 text-[var(--status-success)]" />
                SQLite + FTS5
              </span>
              <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)] min-w-0">
                {dash.ai_chat_configured ? (
                  <>
                    <Sparkles className="h-3 w-3 shrink-0 text-[var(--accent-primary)]" />
                    <span
                      title={dash.ai_chat_provider_name || undefined}
                      className="truncate max-w-[165px]"
                    >
                      {dash.ai_chat_provider_name}
                    </span>
                  </>
                ) : (
                  <>
                    <Cpu className="h-3 w-3 text-[var(--text-tertiary)]" />
                    <span>No AI linked</span>
                  </>
                )}
              </span>
            </div>
          </div>
        </div>
      </motion.div>
    </div>
  );
}
