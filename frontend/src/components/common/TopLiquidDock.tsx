import React, { useRef, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import {
  AnimatePresence,
  motion,
  useMotionValue,
  useSpring,
  useTransform,
  type MotionValue,
} from "framer-motion";
import {
  BookOpen,
  Menu,
  MessageSquareText,
  Moon,
  Plus,
  Search,
  Sun,
  Upload,
} from "lucide-react";
import { ScoreOSLogoMark } from "@/components/common/BrandLogo";
import { cn } from "@/utils/cn";

export interface NavItemSpec {
  to: string;
  label: string;
  icon: React.FC<{ className?: string }>;
  end?: boolean;
  shortcut?: string;
}

function LiquidDockItem({
  item,
  mouseX,
  badgeCount,
}: {
  item: NavItemSpec;
  mouseX: MotionValue<number>;
  badgeCount?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState(false);

  const distance = useTransform(mouseX, (val) => {
    const bounds = ref.current?.getBoundingClientRect();
    if (!bounds || val === Infinity) return 220;
    return val - (bounds.left + bounds.width / 2);
  });

  // Refined horizontal liquid-glass Dock magnification (zero overlap with neighbors)
  const rawScale = useTransform(distance, [-120, -60, 0, 60, 120], [1, 1.06, 1.15, 1.06, 1]);
  const rawY = useTransform(distance, [-120, -60, 0, 60, 120], [0, 1.5, 4, 1.5, 0]);

  const scale = useSpring(rawScale, { stiffness: 380, damping: 26, mass: 0.35 });
  const y = useSpring(rawY, { stiffness: 380, damping: 26, mass: 0.35 });

  const Icon = item.icon;

  return (
    <div
      ref={ref}
      className="relative flex items-center justify-center"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <NavLink
        to={item.to}
        end={item.end}
        aria-label={item.label}
        onClick={() => setHovered(false)}
        className="focus:outline-none"
      >
        {({ isActive }) => (
          <motion.div
            style={{ scale, y }}
            className={cn(
              "relative flex h-9 items-center gap-1.5 rounded-full px-3 transition-colors duration-150 will-change-transform origin-top",
              isActive
                ? "text-[var(--text-primary)]"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--glass-icon-hover)]/65"
            )}
          >
            {isActive && (
              <motion.span
                layoutId="liquid-nav-pill"
                transition={{ type: "spring", stiffness: 420, damping: 32 }}
                className="absolute inset-0 rounded-full liquid-active-pill"
              />
            )}

            <Icon
              className={cn(
                "relative z-10 h-[15px] w-[15px] shrink-0 transition-colors",
                isActive ? "text-[var(--accent-primary)]" : ""
              )}
            />
            <span className="relative z-10 hidden xl:inline text-[12px] font-medium tracking-[-0.01em] whitespace-nowrap">
              {item.label}
            </span>

            {badgeCount !== undefined && badgeCount > 0 && (
              <span className="relative z-10 flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--accent-primary)] px-1 font-mono text-[9px] font-semibold text-[var(--accent-primary-fg)] tabular-nums">
                {badgeCount}
              </span>
            )}

            {isActive && (
              <motion.span
                layoutId="liquid-active-dot"
                transition={{ type: "spring", stiffness: 420, damping: 32 }}
                className="absolute -bottom-1 left-1/2 -translate-x-1/2 h-[3px] w-3.5 rounded-full bg-[var(--accent-primary)] shadow-[0_0_8px_var(--accent-primary-ring)]"
              />
            )}
          </motion.div>
        )}
      </NavLink>

      {/* Floating frosted dock tooltip underneath */}
      <AnimatePresence>
        {hovered && (
          <motion.div
            initial={{ opacity: 0, y: -4, scale: 0.94 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -4, scale: 0.94 }}
            transition={{ duration: 0.13, ease: [0.22, 1, 0.36, 1] }}
            className="pointer-events-none absolute top-[calc(100%+14px)] left-1/2 -translate-x-1/2 z-50 flex items-center gap-1.5 rounded-full dock-tooltip px-2.5 py-1 text-[11px] font-medium whitespace-nowrap"
          >
            <span>{item.label}</span>
            {item.shortcut && <kbd className="keycap text-[8.5px]">Alt+{item.shortcut}</kbd>}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function TopLiquidDock({
  primaryNav,
  systemNav,
  activeJobsCount,
  theme,
  onToggleTheme,
  onOpenSearch,
  onOpenMobileMenu,
  initials,
  aiConfigured,
}: {
  primaryNav: NavItemSpec[];
  systemNav: NavItemSpec[];
  activeJobsCount: number;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onOpenSearch: () => void;
  onOpenMobileMenu: () => void;
  initials: string;
  aiConfigured: boolean;
}) {
  const navigate = useNavigate();
  const mouseX = useMotionValue(Infinity);
  const [quickOpen, setQuickOpen] = useState(false);

  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-40 flex justify-center px-3 sm:px-5 pt-3.5">
      <motion.nav
        initial={{ opacity: 0, y: -14, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.38, ease: [0.22, 1, 0.36, 1] }}
        onMouseMove={(e) => mouseX.set(e.clientX)}
        onMouseLeave={() => mouseX.set(Infinity)}
        aria-label="Primary navigation"
        className="pointer-events-auto liquid-glass flex h-[54px] max-w-full items-center gap-1.5 sm:gap-2 rounded-full px-2.5 sm:px-3"
      >
        {/* Left: Brand Logo → Dashboard (original homepage) */}
        <button
          onClick={() => navigate("/")}
          title="ScoreOS Dashboard"
          className="flex items-center gap-2 rounded-full pl-1 pr-2.5 py-1 hover:bg-[var(--glass-icon-hover)] transition-colors cursor-pointer shrink-0"
        >
          <ScoreOSLogoMark className="h-8 w-8 ring-1 ring-[var(--border-default)] shadow-[0_2px_8px_rgba(15,23,42,0.2)]" />
          <span className="hidden sm:inline font-[var(--font-display)] text-[13.5px] font-bold tracking-[-0.03em] text-[var(--text-primary)]">
            ScoreOS
          </span>
        </button>

        {/* Glass hairline separator */}
        <span className="hidden md:block h-5 w-px bg-[var(--border-default)] shrink-0" />

        {/* Center: Desktop Liquid Glass Dock Icons */}
        <div className="hidden md:flex items-center gap-1.5 px-1">
          {primaryNav.map((item) => (
            <LiquidDockItem
              key={item.to}
              item={item}
              mouseX={mouseX}
              badgeCount={item.to === "/library" ? activeJobsCount : undefined}
            />
          ))}

          <span className="mx-1 h-4 w-px bg-[var(--border-default)] shrink-0" />

          {systemNav.map((item) => (
            <LiquidDockItem key={item.to} item={item} mouseX={mouseX} />
          ))}
        </div>

        {/* Glass hairline separator */}
        <span className="hidden md:block h-5 w-px bg-[var(--border-default)] shrink-0" />

        {/* Right Utility Controls */}
        <div className="flex items-center gap-1 shrink-0">
          <button
            onClick={onOpenSearch}
            title="Search workspace (Ctrl+K)"
            aria-label="Search workspace"
            className="flex h-8 items-center gap-1.5 rounded-full border border-[var(--glass-icon-border)] bg-[var(--glass-icon-bg)] px-2.5 text-[11.5px] text-[var(--text-secondary)] hover:bg-[var(--glass-icon-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
          >
            <Search className="h-3.5 w-3.5" />
            <kbd className="hidden lg:inline font-mono text-[9.5px] text-[var(--text-tertiary)]">⌘K</kbd>
          </button>

          {/* Quick Add */}
          <div className="relative">
            <button
              onClick={() => setQuickOpen((o) => !o)}
              title="Quick add"
              aria-label="Quick add"
              className="flex h-8 items-center gap-1 rounded-full bg-[var(--cta-bg)] px-2.5 sm:px-3 text-[11.5px] font-medium text-[var(--cta-fg)] hover:bg-[var(--cta-hover)] shadow-[var(--cta-shadow)] cursor-pointer transition-all"
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">New</span>
            </button>
            <AnimatePresence>
              {quickOpen && (
                <>
                  <div className="fixed inset-0 z-30" onClick={() => setQuickOpen(false)} />
                  <motion.div
                    initial={{ opacity: 0, y: 6, scale: 0.96 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 4, scale: 0.96 }}
                    transition={{ duration: 0.14 }}
                    className="absolute right-0 mt-3 w-48 z-50 rounded-[16px] surface-elevated p-1.5"
                  >
                    <button
                      onClick={() => { setQuickOpen(false); navigate("/workspace?new=1"); }}
                      className="w-full flex items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                    >
                      <BookOpen className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                      New Subject
                    </button>
                    <button
                      onClick={() => { setQuickOpen(false); navigate("/library?upload=1"); }}
                      className="w-full flex items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                    >
                      <Upload className="h-3.5 w-3.5 text-[var(--accent-secondary)]" />
                      Upload Documents
                    </button>
                    <button
                      onClick={() => { setQuickOpen(false); navigate("/chat"); }}
                      className="w-full flex items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] cursor-pointer"
                    >
                      <MessageSquareText className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
                      New Chat Session
                    </button>
                  </motion.div>
                </>
              )}
            </AnimatePresence>
          </div>

          <button
            onClick={onToggleTheme}
            title={theme === "light" ? "Switch to dark glass" : "Switch to light glass"}
            aria-label="Toggle theme"
            className="flex h-8 w-8 items-center justify-center rounded-full border border-[var(--glass-icon-border)] bg-[var(--glass-icon-bg)] text-[var(--text-secondary)] hover:bg-[var(--glass-icon-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
          >
            {theme === "light" ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
          </button>

          <button
            onClick={() => navigate("/settings?tab=providers")}
            title={aiConfigured ? "AI Connected · Settings" : "Local only · Configure AI"}
            aria-label="Profile and AI settings"
            className="relative hidden sm:flex h-8 w-8 items-center justify-center rounded-full border border-[var(--glass-icon-border)] bg-[var(--glass-icon-bg)] text-[11px] font-semibold text-[var(--text-primary)] hover:bg-[var(--glass-icon-hover)] transition-colors cursor-pointer"
          >
            {initials}
            <span
              className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-[var(--bg-canvas)] ${
                aiConfigured ? "bg-emerald-500" : "bg-amber-400"
              }`}
            />
          </button>

          <button
            onClick={onOpenMobileMenu}
            aria-label="Open menu"
            className="md:hidden flex h-8 w-8 items-center justify-center rounded-full border border-[var(--glass-icon-border)] bg-[var(--glass-icon-bg)] text-[var(--text-primary)] cursor-pointer"
          >
            <Menu className="h-4 w-4" />
          </button>
        </div>
      </motion.nav>
    </div>
  );
}
