import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
  description?: string;
  leading?: ReactNode;
  badge?: ReactNode;
  disabled?: boolean;
  title?: string;
}

export interface SelectProps {
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  size?: "sm" | "md";
  className?: string;
  menuClassName?: string;
  align?: "left" | "right";
  placeholder?: string;
  emptyText?: string;
  disabled?: boolean;
  ariaLabel?: string;
  id?: string;
  renderValue?: (option: SelectOption) => ReactNode;
}

interface MenuPosition {
  top: number;
  left?: number;
  right?: number;
  minWidth: number;
  maxHeight: number;
}

const TRIGGER_SIZE_CLASSES: Record<"sm" | "md", string> = {
  sm: "h-8 px-2.5 text-xs rounded-lg gap-2",
  md: "h-9 px-3 text-sm rounded-lg gap-2",
};

export function Select({
  value,
  onChange,
  options,
  size = "md",
  className = "",
  menuClassName = "",
  align = "left",
  placeholder = "请选择",
  emptyText = "暂无可选项",
  disabled = false,
  ariaLabel,
  id,
  renderValue,
}: SelectProps) {
  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(-1);
  const [menuPos, setMenuPos] = useState<MenuPosition | null>(null);

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const listboxId = useId();

  const selectedIndex = options.findIndex((o) => o.value === value);
  const selectedOption = selectedIndex >= 0 ? options[selectedIndex] : undefined;

  const findEnabledIndex = useCallback(
    (startIndex: number, step: 1 | -1): number => {
      if (options.length === 0) return -1;
      for (let i = 0; i < options.length; i += 1) {
        const idx = (startIndex + i * step + options.length) % options.length;
        if (!options[idx].disabled) return idx;
      }
      return -1;
    },
    [options]
  );

  const updatePosition = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const gap = 6;
    const viewportMargin = 8;
    const spaceBelow = window.innerHeight - rect.bottom - viewportMargin;
    const spaceAbove = rect.top - viewportMargin;
    const openUpward = spaceBelow < 260 && spaceAbove > spaceBelow;
    const availableHeight = openUpward ? spaceAbove - gap : spaceBelow - gap;
    const maxHeight = Math.max(120, Math.min(256, availableHeight));
    const estimatedHeight = Math.min(
      maxHeight,
      Math.max(44, options.length * 42 + 12)
    );
    const top = openUpward
      ? Math.max(viewportMargin, rect.top - gap - estimatedHeight)
      : Math.min(window.innerHeight - viewportMargin - 44, rect.bottom + gap);

    if (align === "right") {
      const right = Math.max(viewportMargin, window.innerWidth - rect.right);
      setMenuPos({
        top,
        right,
        minWidth: rect.width,
        maxHeight,
      });
    } else {
      const left = Math.max(
        viewportMargin,
        Math.min(rect.left, window.innerWidth - rect.width - viewportMargin)
      );
      setMenuPos({
        top,
        left,
        minWidth: rect.width,
        maxHeight,
      });
    }
  }, [align, options.length]);

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();
    const initialIndex =
      selectedIndex >= 0 && !options[selectedIndex]?.disabled
        ? selectedIndex
        : findEnabledIndex(0, 1);
    setHighlightedIndex(initialIndex);
  }, [open, updatePosition, selectedIndex, options, findEnabledIndex]);

  useLayoutEffect(() => {
    if (!open || !menuRef.current || !triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const menuHeight = menuRef.current.offsetHeight;
    const menuWidth = menuRef.current.offsetWidth;
    const gap = 6;
    const viewportMargin = 8;
    const spaceBelow = window.innerHeight - rect.bottom - viewportMargin;
    const spaceAbove = rect.top - viewportMargin;
    const openUpward = spaceBelow < menuHeight + gap && spaceAbove > spaceBelow;

    const top = openUpward
      ? Math.max(viewportMargin, rect.top - gap - menuHeight)
      : Math.min(
          window.innerHeight - viewportMargin - Math.min(menuHeight, 120),
          rect.bottom + gap
        );

    setMenuPos((prev) => {
      if (!prev) return prev;
      if (align === "right") {
        const clampedRight = Math.max(
          viewportMargin,
          Math.min(
            window.innerWidth - rect.right,
            window.innerWidth - menuWidth - viewportMargin
          )
        );
        if (prev.top === top && prev.right === clampedRight) return prev;
        return { ...prev, top, right: clampedRight };
      }
      const clampedLeft = Math.max(
        viewportMargin,
        Math.min(rect.left, window.innerWidth - menuWidth - viewportMargin)
      );
      if (prev.top === top && prev.left === clampedLeft) return prev;
      return { ...prev, top, left: clampedLeft };
    });
  }, [open, align, options.length]);

  useEffect(() => {
    if (!open) return;

    const handleOutside = (e: Event) => {
      const target = e.target as Node | null;
      if (
        target &&
        (triggerRef.current?.contains(target) || menuRef.current?.contains(target))
      ) {
        return;
      }
      setOpen(false);
    };

    const handleScroll = (e: Event) => {
      const target = e.target as Node | null;
      if (target && menuRef.current?.contains(target)) return;
      updatePosition();
    };

    const handleResize = () => updatePosition();

    document.addEventListener("pointerdown", handleOutside);
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("resize", handleResize);
    window.addEventListener("scroll", handleScroll, true);
    return () => {
      document.removeEventListener("pointerdown", handleOutside);
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open || highlightedIndex < 0) return;
    optionRefs.current[highlightedIndex]?.scrollIntoView({ block: "nearest" });
  }, [open, highlightedIndex]);

  function selectOption(opt: SelectOption) {
    if (opt.disabled) return;
    onChange(opt.value);
    setOpen(false);
    triggerRef.current?.focus();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLButtonElement>) {
    if (disabled) return;

    if (!open) {
      if (
        e.key === "ArrowDown" ||
        e.key === "ArrowUp" ||
        e.key === "Enter" ||
        e.key === " "
      ) {
        e.preventDefault();
        setOpen(true);
      }
      return;
    }

    switch (e.key) {
      case "ArrowDown": {
        e.preventDefault();
        const next = findEnabledIndex(highlightedIndex + 1, 1);
        if (next >= 0) setHighlightedIndex(next);
        break;
      }
      case "ArrowUp": {
        e.preventDefault();
        const prev = findEnabledIndex(
          highlightedIndex <= 0 ? options.length - 1 : highlightedIndex - 1,
          -1
        );
        if (prev >= 0) setHighlightedIndex(prev);
        break;
      }
      case "Home": {
        e.preventDefault();
        const first = findEnabledIndex(0, 1);
        if (first >= 0) setHighlightedIndex(first);
        break;
      }
      case "End": {
        e.preventDefault();
        const last = findEnabledIndex(options.length - 1, -1);
        if (last >= 0) setHighlightedIndex(last);
        break;
      }
      case "Enter":
      case " ": {
        e.preventDefault();
        const current = options[highlightedIndex];
        if (current && !current.disabled) {
          selectOption(current);
        }
        break;
      }
      case "Escape": {
        e.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
        break;
      }
      case "Tab": {
        setOpen(false);
        break;
      }
      default:
        break;
    }
  }

  const triggerBase =
    "w-full inline-flex items-center justify-between border bg-[var(--surface-card)] text-[var(--text-primary)] shadow-[0_1px_1.5px_rgba(15,23,42,0.03)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--surface-subtle)]/40 focus-visible:outline-none focus-visible:border-blue-500 focus-visible:ring-2 focus-visible:ring-blue-500/30 disabled:opacity-50 disabled:pointer-events-none";

  const triggerBorder = open
    ? "border-blue-500 ring-2 ring-blue-500/20"
    : "border-[var(--border-color)]";

  return (
    <div className={`relative ${className}`.trim()}>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={listboxId}
        aria-label={ariaLabel}
        disabled={disabled}
        title={selectedOption?.title || selectedOption?.label}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={handleKeyDown}
        className={`${triggerBase} ${triggerBorder} ${TRIGGER_SIZE_CLASSES[size]}`}
      >
        <span className="flex items-center gap-2 min-w-0 flex-1 truncate text-left">
          {selectedOption ? (
            renderValue ? (
              renderValue(selectedOption)
            ) : (
              <>
                {selectedOption.leading && (
                  <span className="shrink-0 flex items-center">
                    {selectedOption.leading}
                  </span>
                )}
                <span className="truncate">{selectedOption.label}</span>
              </>
            )
          ) : (
            <span className="text-[var(--text-muted)] truncate">
              {placeholder}
            </span>
          )}
        </span>
        <ChevronDown
          className={`w-3.5 h-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-150 ${
            open ? "rotate-180 text-blue-500" : ""
          }`}
        />
      </button>

      {open &&
        menuPos &&
        createPortal(
          <div
            ref={menuRef}
            id={listboxId}
            role="listbox"
            aria-label={ariaLabel}
            style={{
              top: menuPos.top,
              left: menuPos.left,
              right: menuPos.right,
              minWidth: menuPos.minWidth,
              maxWidth: "calc(100vw - 16px)",
              maxHeight: menuPos.maxHeight,
            }}
            className={`fixed z-[100] rounded-xl border border-[var(--border-color)] bg-[var(--surface-card)] p-1 shadow-[0_10px_30px_-6px_rgba(15,23,42,0.16),0_4px_10px_-4px_rgba(15,23,42,0.08)] dark:shadow-[0_12px_32px_-4px_rgba(0,0,0,0.55)] overflow-y-auto animate-popover-in ${menuClassName}`.trim()}
          >
            {options.length === 0 ? (
              <div className="px-3 py-2.5 text-xs text-[var(--text-muted)] text-center">
                {emptyText}
              </div>
            ) : (
              options.map((opt, idx) => {
                const isSelected = opt.value === value;
                const isHighlighted = idx === highlightedIndex;
                return (
                  <button
                    key={opt.value}
                    ref={(el) => {
                      optionRefs.current[idx] = el;
                    }}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    aria-disabled={opt.disabled}
                    disabled={opt.disabled}
                    title={opt.title || opt.label}
                    onMouseEnter={() => {
                      if (!opt.disabled) setHighlightedIndex(idx);
                    }}
                    onClick={() => selectOption(opt)}
                    className={`w-full flex items-center justify-between gap-2.5 px-2.5 py-2 rounded-lg text-left transition-colors ${
                      opt.disabled
                        ? "opacity-45 cursor-not-allowed"
                        : isSelected
                        ? "bg-blue-600/8 text-blue-700 dark:text-blue-300 font-medium"
                        : isHighlighted
                        ? "bg-[var(--surface-subtle)] text-[var(--text-primary)]"
                        : "text-[var(--text-primary)] hover:bg-[var(--surface-subtle)]"
                    }`}
                  >
                    <div className="flex items-start gap-2 min-w-0 flex-1">
                      {opt.leading && (
                        <span className="shrink-0 mt-1 flex items-center">
                          {opt.leading}
                        </span>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span
                            className={`truncate ${
                              size === "sm" ? "text-xs" : "text-[13px]"
                            } ${opt.description ? "font-mono" : ""}`}
                          >
                            {opt.label}
                          </span>
                          {opt.badge}
                        </div>
                        {opt.description && (
                          <div className="text-[11px] text-[var(--text-muted)] truncate mt-0.5 tabular-nums font-normal">
                            {opt.description}
                          </div>
                        )}
                      </div>
                    </div>
                    {isSelected && (
                      <Check className="w-3.5 h-3.5 shrink-0 text-blue-600 dark:text-blue-400" />
                    )}
                  </button>
                );
              })
            )}
          </div>,
          document.body
        )}
    </div>
  );
}
