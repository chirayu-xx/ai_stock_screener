import { cn } from "@/lib/utils";

/**
 * The application mark: a hallmark, the eight-sided stamp pressed into gold once a cupel has
 * tested it, cut through by a rising price line that ends on the pure bead the cupel leaves.
 *
 * A solid shape, so it stands on the page by itself and needs no tile behind it. Drawn as plain
 * paths, not a mask, whose id would repeat when two marks share a page. app/icon.svg,
 * app/favicon.ico, public/email/cupel-mark.png and public/og.png carry the same shape.
 *
 * `mono` draws the bead in the text colour, for a mark on a coloured control.
 */
export function BrandMark({ className, mono = false }: { className?: string; mono?: boolean }) {
  return (
    <svg viewBox="0 0 48 48" className={cn("size-full shrink-0", className)} aria-hidden focusable="false">
      <path
        fill="currentColor"
        d="M15 3H30.58A10.2 10.2 0 0 0 29.77 16.02L21.69 26.62 14.44 19.5 3 26.26V15zM3 33L13.56 26.76 22.31 35.38 34.38 19.54A10.2 10.2 0 0 0 45 17.42V33L33 45H15L3 33z"
      />
      <circle cx="38" cy="10" r="7" fill={mono ? "currentColor" : "var(--rating-strong-buy)"} />
    </svg>
  );
}
