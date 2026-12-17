export interface SegmentedOption<T extends string | number> {
  value: T;
  label: string;
  title?: string;
}

export interface SegmentedControlProps<T extends string | number> {
  value: T;
  onChange: (value: T) => void;
  options: Array<SegmentedOption<T>>;
  size?: "xs" | "sm" | "md";
  fullWidth?: boolean;
  ariaLabel?: string;
  className?: string;
}

const TRACK_SIZE_CLASSES: Record<"xs" | "sm" | "md", string> = {
  xs: "h-7",
  sm: "h-8",
  md: "h-9",
};

const ITEM_SIZE_CLASSES: Record<"xs" | "sm" | "md", string> = {
  xs: "px-2.5 text-xs rounded-[6px]",
  sm: "px-2.5 text-xs rounded-[6px]",
  md: "px-3 text-xs sm:text-sm rounded-[6px]",
};

export function SegmentedControl<T extends string | number>({
  value,
  onChange,
  options,
  size = "sm",
  fullWidth = false,
  ariaLabel,
  className = "",
}: SegmentedControlProps<T>) {
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={`inline-flex items-center p-0.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border-color)]/80 ${
        fullWidth ? "w-full" : ""
      } ${TRACK_SIZE_CLASSES[size]} ${className}`.trim()}
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={String(opt.value)}
            type="button"
            role="radio"
            aria-checked={active}
            title={opt.title || opt.label}
            onClick={() => onChange(opt.value)}
            className={`h-full inline-flex items-center justify-center whitespace-nowrap transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/35 ${
              fullWidth ? "flex-1" : ""
            } ${ITEM_SIZE_CLASSES[size]} ${
              active
                ? "bg-[var(--surface-card)] text-[var(--text-primary)] shadow-[0_1px_2px_rgba(15,23,42,0.08)] font-medium"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
