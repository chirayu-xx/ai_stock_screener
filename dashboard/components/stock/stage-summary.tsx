import type { ChartMarker } from "@/components/stock/price-chart";
import { STAGES, type SnapshotRow } from "@/lib/types";

type StageRow = Pick<SnapshotRow, "stage" | "stage2_entry_date" | "stage2_entry_censored" | "breakdown_date">;

/** Markers for the price chart: where the latest advance entered Stage 2, and
 *  where the current Stage 3/4 run began. */
export function stageMarkers(row: StageRow): ChartMarker[] {
  const markers: ChartMarker[] = [];
  if (row.stage2_entry_date && !row.stage2_entry_censored) {
    markers.push({ time: row.stage2_entry_date, label: "Stage 2", tone: "positive" });
  }
  if (row.breakdown_date) {
    const stage = STAGES.find((item) => item.value === row.stage);
    markers.push({ time: row.breakdown_date, label: stage?.short ?? "S3/S4", tone: "caution" });
  }
  return markers;
}
