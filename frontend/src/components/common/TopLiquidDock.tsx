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

const DOCK_SPRING = { stiffness: 420, damping: 26, mass: 0.35 };

function useDockMagnify(
  ref: React.RefObject<HTMLElement | null>,
  mouseX: MotionValue<number>,
  maxScale = 1.13
) {
  const distance = useTransform(mouseX, (val) => {
    const bounds = ref.current?.getBoundingClientRect();
    if (!bounds || val === Infinity) return 220;
    return val - (bounds.left + bounds.width / 2);
  });

  const rawScale = useTransform(distance, [-135, -65, 0, 65, 135], [1, 1.04, maxScale, 1.04, 1]);
  const rawY = useTransform(distance, [-135, -65, 0, 65, 135], [0, -0.8, -2.5, -0.8, 0]);

  return {
    scale: useSpring(rawScale, DOCK_SPRING),
    y: useSpring(rawY, DOCK_SPRING),
  };
}

function DockNavItem({
  item,
  mouseX,
  badgeCount,
}: {
  item: NavItemSpec;
  mouseX: MotionValue<number>;
  badgeCount?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { scale, y } = useDockMagnify(ref, mouseX, 1.13);
  const Icon = item.icon;

  return (
    <div ref={ref} className="relative flex items-center justify-center px-[1px]">
      <NavLink
        to={item.to}
        end={item.end}
        title={item.shortcut ? `${item.label} (Alt+${item.shortcut})` : item.label}
        aria-label={item.label}
        className="focus:outline-none"
      >
        {({ isActive }) => (
          <motion.div
            style={{ scale, y }}
            whileTap={{ scale: 0.94 }}
            className={cn(
              "relative flex h-8 origin-center items-center gap-1.5 rounded-full px-3 text-[12.5px] font-medium whitespace-nowrap transition-colors duration-150 will-change-transform",
              isActive
                ? "text-[var(--text-primary)]"
                : "text-[var(--text-secondary)] hover:bg-[var(--navbar-hover-bg)]/85 hover:text-[var(--text-primary)]"
            )}
          >
            {isActive && (
              <motion.span
                layoutId="nav-active-pill"
                transition={{ type: "spring", stiffness: 460, damping: 34 }}
                className="absolute inset-0 rounded-full bg-[var(--navbar-active-bg)]"
              />
            )}
            <Icon
              className={cn(
                "relative z-10 h-[14.5px] w-[14.5px] shrink-0 transition-colors duration-150",
                isActive ? "text-[var(--accent-primary)]" : "text-[var(--text-tertiary)]"
              )}
            />
            <span className="relative z-10 hidden lg:inline">{item.label}</span>
            {badgeCount !== undefined && badgeCount > 0 && (
              <motion.span
                initial={{ scale: 0.6, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                className="relative z-10 flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--accent-primary)] px-1 font-mono text-[9.5px] font-semibold text-white tabular-nums"
              >
                {badgeCount}
              </motion.span>
            )}
          </motion.div>
        )}
      </NavLink>
    </div>
  );
}

function DockIconButton({
  mouseX,
  onClick,
  title,
  ariaLabel,
  className,
  children,
}: {
  mouseX: MotionValue<number>;
  onClick: () => void;
  title?: string;
  ariaLabel: string;
  className?: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const { scale, y } = useDockMagnify(ref, mouseX, 1.16);

  return (
    <motion.button
      ref={ref}
      type="button"
      style={{ scale, y }}
      whileTap={{ scale: 0.92 }}
      onClick={onClick}
      title={title}
      aria-label={ariaLabel}
      className={cn("origin-center will-change-transform", className)}
    >
      {children}
    </motion.button>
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
  const brandRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLButtonElement>(null);
  const newRef = useRef<HTMLButtonElement>(null);

  const brandMag = useDockMagnify(brandRef, mouseX, 1.1);
  const searchMag = useDockMagnify(searchRef, mouseX, 1.09);
  const newMag = useDockMagnify(newRef, mouseX, 1.09);

  return (
    <div className="pointer-events-none fixed inset-x-0 top-0 z-40 flex justify-center px-3 sm:px-5 pt-3">
      <motion.header
        initial={{ opacity: 0, y: -12, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
        onMouseMove={(e) => mouseX.set(e.clientX)}
        onMouseLeave={() => mouseX.set(Infinity)}
        aria-label="Primary navigation"
        className="pointer-events-auto top-navbar flex h-[52px] max-w-full items-center gap-1.5 sm:gap-2 rounded-full px-2.5 sm:px-3 overflow-visible"
      >
        {/* Left: Brand with subtle Dock magnification */}
        <motion.button
          ref={brandRef}
          type="button"
          style={brandMag}
          whileTap={{ scale: 0.95 }}
          onClick={() => navigate("/")}
          title="ScoreOS Home"
          className="flex shrink-0 origin-center items-center gap-2 rounded-full pl-1 pr-2.5 py-1 hover:bg-[var(--navbar-hover-bg)] transition-colors cursor-pointer will-change-transform"
        >
          <ScoreOSLogoMark className="h-7 w-7 ring-1 ring-[var(--border-default)]" />
          <span className="hidden sm:inline font-[var(--font-display)] text-[13.5px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
            ScoreOS
          </span>
        </motion.button>

        <span className="hidden md:block h-4 w-px bg-[var(--border-default)] shrink-0" />

        {/* Center: Floating Dock Navigation with magnification + sliding active pill */}
        <nav aria-label="Main sections" className="hidden md:flex items-center gap-1 px-0.5">
          {primaryNav.map((item) => (
            <DockNavItem
              key={item.to}
              item={item}
              mouseX={mouseX}
              badgeCount={item.to === "/library" ? activeJobsCount : undefined}
            />
          ))}

          <span className="mx-1.5 h-4 w-px bg-[var(--border-default)] shrink-0" />

          {systemNav.map((item) => (
            <DockNavItem key={item.to} item={item} mouseX={mouseX} />
          ))}
        </nav>

        <span className="hidden md:block h-4 w-px bg-[var(--border-default)] shrink-0" />

        {/* Right: Utilities with matching Dock magnification */}
        <div className="flex shrink-0 items-center gap-1.5">
          <motion.button
            ref={searchRef}
            type="button"
            style={searchMag}
            whileTap={{ scale: 0.94 }}
            onClick={onOpenSearch}
            title="Search workspace (Ctrl+K)"
            aria-label="Search workspace"
            className="flex h-8 origin-center items-center gap-1.5 rounded-full border border-[var(--navbar-control-border)] bg-[var(--navbar-control-bg)] px-2.5 text-[12px] text-[var(--text-secondary)] hover:bg-[var(--navbar-control-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer will-change-transform"
          >
            <Search className="h-3.5 w-3.5" />
            <kbd className="hidden sm:inline font-sans text-[10px] font-medium leading-none text-[var(--text-tertiary)]">
              Ctrl K
            </kbd>
          </motion.button>

          {/* Quick Add */}
          <div className="relative">
            <motion.button
              ref={newRef}
              type="button"
              style={newMag}
              whileTap={{ scale: 0.94 }}
              onClick={() => setQuickOpen((o) => !o)}
              title="Quick add"
              aria-label="Quick add"
              className="flex h-8 origin-center items-center gap-1 rounded-full bg-[var(--cta-bg)] px-2.5 sm:px-3 text-[12px] font-medium text-[var(--cta-fg)] hover:bg-[var(--cta-hover)] shadow-[var(--cta-shadow)] cursor-pointer transition-colors will-change-transform"
            >
              <motion.span
                animate={{ rotate: quickOpen ? 45 : 0 }}
                transition={{ type: "spring", stiffness: 460, damping: 28 }}
                className="flex items-center justify-center"
              >
                <Plus className="h-3.5 w-3.5" />
              </motion.span>
              <span className="hidden sm:inline">New</span>
            </motion.button>
            <AnimatePresence>
              {quickOpen && (
                <>
                  <div className="fixed inset-0 z-30" onClick={() => setQuickOpen(false)} />
                  <motion.div
                    initial={{ opacity: 0, y: 6, scale: 0.95 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 4, scale: 0.95 }}
                    transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                    className="absolute right-0 mt-2.5 w-48 z-50 rounded-[14px] surface-elevated p-1.5 origin-top-right"
                  >
                    <button
                      type="button"
                      onClick={() => { setQuickOpen(false); navigate("/workspace?new=1"); }}
                      className="w-full flex items-center gap-2.5 rounded-[9px] px-2.5 py-2 text-[12.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
                    >
                      <BookOpen className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
                      New Subject
                    </button>
                    <button
                      type="button"
                      onClick={() => { setQuickOpen(false); navigate("/library?upload=1"); }}
                      className="w-full flex items-center gap-2.5 rounded-[9px] px-2.5 py-2 text-[12.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
                    >
                      <Upload className="h-3.5 w-3.5 text-[var(--accent-secondary)]" />
                      Upload Documents
                    </button>
                    <button
                      type="button"
                      onClick={() => { setQuickOpen(false); navigate("/chat"); }}
                      className="w-full flex items-center gap-2.5 rounded-[9px] px-2.5 py-2 text-[12.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--surface-hover)] transition-colors cursor-pointer"
                    >
                      <MessageSquareText className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
                      New Chat Session
                    </button>
                  </motion.div>
                </>
              )}
            </AnimatePresence>
          </div>

          <DockIconButton
            mouseX={mouseX}
            onClick={onToggleTheme}
            title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
            ariaLabel="Toggle theme"
            className="flex h-8 w-8 items-center justify-center rounded-full border border-[var(--navbar-control-border)] bg-[var(--navbar-control-bg)] text-[var(--text-secondary)] hover:bg-[var(--navbar-control-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer overflow-hidden"
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={theme}
                initial={{ rotate: -60, opacity: 0, scale: 0.6 }}
                animate={{ rotate: 0, opacity: 1, scale: 1 }}
                exit={{ rotate: 60, opacity: 0, scale: 0.6 }}
                transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                className="flex items-center justify-center"
              >
                {theme === "light" ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
              </motion.span>
            </AnimatePresence>
          </DockIconButton>

          <DockIconButton
            mouseX={mouseX}
            onClick={() => navigate("/settings?tab=providers")}
            title={aiConfigured ? "AI Connected · Settings" : "Local only · Configure AI"}
            ariaLabel="Profile and AI settings"
            className="relative hidden sm:flex h-8 w-8 items-center justify-center rounded-full border border-[var(--navbar-control-border)] bg-[var(--navbar-control-bg)] text-[11px] font-semibold text-[var(--text-primary)] hover:bg-[var(--navbar-control-hover)] transition-colors cursor-pointer"
          >
            {initials}
            <span
              className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-[var(--navbar-bg)] ${
                aiConfigured ? "bg-emerald-500" : "bg-amber-400"
              }`}
            />
          </DockIconButton>

          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Open menu"
            className="md:hidden flex h-8 w-8 items-center justify-center rounded-full border border-[var(--navbar-control-border)] bg-[var(--navbar-control-bg)] text-[var(--text-primary)] cursor-pointer"
          >
            <Menu className="h-4 w-4" />
          </button>
        </div>
      </motion.header>
    </div>
  );
}
