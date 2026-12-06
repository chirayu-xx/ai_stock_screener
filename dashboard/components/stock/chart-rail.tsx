"use client";

import type { ComponentType } from "react";
import {
  AlignVerticalSpaceAround,
  ArrowBigDown,
  ArrowBigUp,
  ArrowRightFromLine,
  ArrowUpRight,
  Activity,
  Brush,
  Check,
  ChevronDown,
  Circle,
  Columns4,
  Eye,
  EyeOff,
  Fan,
  Info,
  ListOrdered,
  ListPlus,
  Lock,
  LockOpen,
  Magnet,
  MessageSquare,
  Minus,
  Mountain,
  MoveDiagonal,
  MoveHorizontal,
  MoveUpRight,
  MoveVertical,
  Pencil,
  Plus,
  Rows2,
  Ruler,
  SeparatorVertical,
  Slash,
  Spline,
  Square,
  SquareDashed,
  Tag,
  Trash2,
  TrendingDown,
  TrendingUp,
  Triangle,
  TriangleRight,
  Type,
  Waypoints,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { TOOL_GROUPS } from "@/lib/chart-drawings.mjs";
import { cn } from "@/lib/utils";

type Icon = ComponentType<{ className?: string }>;
export type MagnetMode = "normal" | "weak_magnet" | "strong_magnet";

export const TOOL_ICONS: Record<string, Icon> = {
  segment: Slash,
  rayLine: MoveUpRight,
  cupelInfoLine: Info,
  straightLine: MoveDiagonal,
  horizontalStraightLine: Minus,
  horizontalRayLine: ArrowRightFromLine,
  verticalStraightLine: SeparatorVertical,
  cupelCrossLine: Plus,
  parallelStraightLine: Rows2,
  priceChannelLine: AlignVerticalSpaceAround,
  fibonacciLine: ListOrdered,
  cupelFibExtension: ListPlus,
  cupelFibTimeZone: Columns4,
  cupelFibFan: Fan,
  cupelXabcd: Waypoints,
  cupelHeadShoulders: Mountain,
  cupelAbcd: Spline,
  cupelTrianglePattern: Triangle,
  cupelLongPosition: TrendingUp,
  cupelShortPosition: TrendingDown,
  cupelVwap: Activity,
  cupelPriceRange: MoveVertical,
  cupelDateRange: MoveHorizontal,
  cupelDatePriceRange: SquareDashed,
  brush: Brush,
  cupelArrow: ArrowUpRight,
  cupelArrowUp: ArrowBigUp,
  cupelArrowDown: ArrowBigDown,
  cupelRect: Square,
  cupelCircle: Circle,
  cupelTriangle: TriangleRight,
  cupelText: Type,
  simpleAnnotation: MessageSquare,
  priceLine: Tag,
};

const MAGNETS: { value: MagnetMode; label: string }[] = [
  { value: "normal", label: "Off" },
  { value: "weak_magnet", label: "Weak magnet" },
  { value: "strong_magnet", label: "Strong magnet" },
];

const ICON = "text-muted-foreground aria-pressed:bg-(--control) aria-pressed:text-foreground";

function RailButton({
  label,
  icon: Glyph,
  pressed,
  disabled,
  onClick,
  className,
}: {
  label: string;
  icon: Icon;
  pressed?: boolean;
  disabled?: boolean;
  onClick: () => void;
  className?: string;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
      className={cn(ICON, className)}
    >
      <Glyph />
    </Button>
  );
}

const Divider = () => <span aria-hidden className="m-0.5 shrink-0 bg-border max-md:h-5 max-md:w-px md:h-px md:w-5" />;

/**
 * The candle chart's drawing rail, in aayq's order: a button per group (its last-used
 * tool) with the group's other tools one press away, then measuring, zoom, magnet and
 * the controls over every drawing. A column beside the chart from md up, a scrolling
 * row above it on a phone.
 */
export function ChartRail({
  tool,
  choices,
  onPick,
  magnet,
  onMagnet,
  stay,
  onStay,
  locked,
  onLock,
  hidden,
  onHide,
  onZoom,
  canDelete,
  onDelete,
  canClear,
  onClear,
}: {
  tool: string | null;
  choices: Record<string, string>;
  onPick: (group: string, name: string) => void;
  magnet: MagnetMode;
  onMagnet: (mode: MagnetMode) => void;
  stay: boolean;
  onStay: () => void;
  locked: boolean;
  onLock: () => void;
  hidden: boolean;
  onHide: () => void;
  onZoom: (scale: number) => void;
  canDelete: boolean;
  onDelete: () => void;
  canClear: boolean;
  onClear: () => void;
}) {
  return (
    <div role="toolbar" aria-label="Drawing tools" className="flex shrink-0 items-center gap-0.5 max-md:overflow-x-auto md:flex-col">
      {TOOL_GROUPS.map((group) => {
        const current = group.tools.find((t) => t.name === choices[group.id]) ?? group.tools[0];
        const Glyph = TOOL_ICONS[current.name];
        return (
          <div key={group.id} className="flex shrink-0 items-center">
            <RailButton label={current.label} icon={Glyph} pressed={tool === current.name} onClick={() => onPick(group.id, current.name)} />
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Open the ${group.label} menu`}
                    className="w-3.5 text-muted-foreground md:-ml-0.5"
                  />
                }
              >
                <ChevronDown className="md:-rotate-90" aria-hidden />
              </DropdownMenuTrigger>
              <DropdownMenuContent side="right" align="start" className="min-w-56">
                <p className="px-2.5 pt-1.5 pb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">{group.label}</p>
                {group.tools.map((t) => {
                  const ToolGlyph = TOOL_ICONS[t.name];
                  return (
                    <DropdownMenuItem key={t.name} onClick={() => onPick(group.id, t.name)} className="gap-2">
                      <ToolGlyph className="size-4" aria-hidden />
                      {t.label}
                      {tool === t.name ? <Check className="ml-auto size-3.5 text-muted-foreground" aria-hidden /> : null}
                    </DropdownMenuItem>
                  );
                })}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        );
      })}
      <Divider />
      <RailButton label="Measure" icon={Ruler} pressed={tool === "cupelDatePriceRange"} onClick={() => onPick("forecasting", "cupelDatePriceRange")} />
      <RailButton label="Zoom in" icon={ZoomIn} onClick={() => onZoom(1.25)} />
      <RailButton label="Zoom out" icon={ZoomOut} onClick={() => onZoom(0.8)} />
      <Divider />
      <DropdownMenu>
        <DropdownMenuTrigger
          render={<Button type="button" variant="ghost" size="icon-sm" aria-label="Magnet" title="Magnet" aria-pressed={magnet !== "normal"} className={ICON} />}
        >
          <Magnet aria-hidden />
        </DropdownMenuTrigger>
        <DropdownMenuContent side="right" align="start">
          {MAGNETS.map((option) => (
            <DropdownMenuItem key={option.value} onClick={() => onMagnet(option.value)} className="gap-2">
              {option.label}
              {magnet === option.value ? <Check className="ml-auto size-3.5 text-muted-foreground" aria-hidden /> : null}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      <RailButton label="Stay in drawing mode" icon={Pencil} pressed={stay} onClick={onStay} />
      <RailButton label={locked ? "Unlock all drawings" : "Lock all drawings"} icon={locked ? Lock : LockOpen} pressed={locked} onClick={onLock} />
      <RailButton label={hidden ? "Show all drawings" : "Hide all drawings"} icon={hidden ? EyeOff : Eye} pressed={hidden} onClick={onHide} />
      <Divider />
      <RailButton label="Delete the selected drawing" icon={X} disabled={!canDelete} onClick={onDelete} />
      <RailButton label="Remove all drawings" icon={Trash2} disabled={!canClear} onClick={onClear} className="hover:text-(--negative)" />
    </div>
  );
}
