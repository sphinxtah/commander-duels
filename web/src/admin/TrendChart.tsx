import { useEffect, useId, useRef, useState } from "react";
import {
  axisSteps,
  bucketLabel,
  counted,
  type Bucket,
  type Metric,
} from "./activity";
import styles from "./activity.module.css";

// One measure over time, as bars from a common baseline (v1.0.5): a count a day, a week or a
// month. One series, so no legend: the heading names it. Each bar answers the pointer with its
// own day and count, the axis and its lines stay quiet, and the same numbers stand in a table
// for a reader who does not see the chart.

// The plot is drawn a unit to a pixel, at the width it is given: its text stays the size of the
// page's own, and a bar's edge falls on a pixel. This width stands until the frame is measured.
const WIDTH = 720;
const HEIGHT = 240;
const LEFT = 44;
const RIGHT = 10;
const TOP = 12;
const BOTTOM = 26;

export type Point = { start: string; count: number };

/** The labels under the bars: as many as fit without touching, the first and the last among
 * them. */
function ticks(points: Point[], room: number): number[] {
  if (points.length <= room) return points.map((_, index) => index);
  const step = Math.ceil(points.length / Math.max(1, room - 1));
  const found = [];
  for (let index = 0; index < points.length; index += step) found.push(index);
  const last = points.length - 1;
  // The last day is said unless its label would sit on the one before it.
  if (last - found[found.length - 1]! >= step / 2) found.push(last);
  return found;
}

/** A bar from the baseline with its top corners rounded, as one path. */
function bar(x: number, y: number, width: number, height: number): string {
  const radius = Math.min(4, width / 2, height);
  return [
    `M${x},${y + height}`,
    `V${y + radius}`,
    `Q${x},${y} ${x + radius},${y}`,
    `H${x + width - radius}`,
    `Q${x + width},${y} ${x + width},${y + radius}`,
    `V${y + height}`,
    "Z",
  ].join(" ");
}

export function TrendChart({
  points,
  bucket,
  metric,
  title,
}: {
  points: Point[];
  bucket: Bucket;
  metric: Metric;
  /** What the chart shows, for a reader who hears it: "Sign-ups by day, …". */
  title: string;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const [width, setWidth] = useState(WIDTH);
  const frame = useRef<HTMLDivElement>(null);
  const tableId = useId();
  useEffect(() => {
    const node = frame.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const measured = Math.round(entry?.contentRect.width ?? 0);
      if (measured > 0) setWidth(measured);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const most = Math.max(0, ...points.map((point) => point.count));
  const steps = axisSteps(most);
  const top = steps[steps.length - 1]!;
  const plotWidth = Math.max(40, width - LEFT - RIGHT);
  const plotHeight = HEIGHT - TOP - BOTTOM;
  const slot = points.length ? plotWidth / points.length : plotWidth;
  // A gap of the surface between bars: two units where the bars are wide enough to spare it.
  const gap = Math.min(2, slot * 0.25);
  const y = (count: number) => TOP + plotHeight - (count / top) * plotHeight;
  const shown = hovered === null ? null : points[hovered];
  return (
    <div className={styles.chart}>
      <div className={styles.plot} ref={frame}>
        <svg
          viewBox={`0 0 ${width} ${HEIGHT}`}
          role="img"
          aria-label={title}
          onMouseLeave={() => setHovered(null)}
        >
          {steps.map((step) => (
            <g key={step}>
              <line
                className={step === 0 ? styles.baseline : styles.grid}
                x1={LEFT}
                x2={width - RIGHT}
                y1={y(step)}
                y2={y(step)}
              />
              <text
                className={styles.axis}
                x={LEFT - 8}
                y={y(step) + 4}
                textAnchor="end"
              >
                {step.toLocaleString("en-US")}
              </text>
            </g>
          ))}
          {ticks(points, Math.floor(plotWidth / 84)).map((index) => (
            <text
              key={index}
              className={styles.axis}
              x={LEFT + slot * index + slot / 2}
              y={HEIGHT - 8}
              textAnchor="middle"
            >
              {bucketLabel(points[index]!.start, bucket).replace(
                "Week of ",
                "",
              )}
            </text>
          ))}
          {points.map((point, index) => {
            const height = (point.count / top) * plotHeight;
            return (
              <g key={point.start}>
                {point.count > 0 && (
                  <path
                    className={hovered === index ? styles.barOn : styles.bar}
                    d={bar(
                      LEFT + slot * index + gap / 2,
                      y(point.count),
                      Math.max(1, slot - gap),
                      height,
                    )}
                  />
                )}
                {/* The whole column answers the pointer, not only the bar: a day with one
                    sign-up is as easy to point at as a day with a hundred. */}
                <rect
                  className={styles.hit}
                  x={LEFT + slot * index}
                  y={TOP}
                  width={slot}
                  height={plotHeight}
                  onMouseEnter={() => setHovered(index)}
                />
              </g>
            );
          })}
        </svg>
        {shown && hovered !== null && (
          <p
            className={styles.tooltip}
            style={{
              // Over its bar, but never past the plot's own edges.
              left: Math.min(
                width - 70,
                Math.max(70, LEFT + slot * hovered + slot / 2),
              ),
            }}
          >
            <strong>{bucketLabel(shown.start, bucket)}</strong>
            {counted(metric, shown.count)}
          </p>
        )}
      </div>
      <button
        type="button"
        className={styles.link}
        aria-expanded={asTable}
        aria-controls={tableId}
        onClick={() => setAsTable((value) => !value)}
      >
        {asTable ? "Hide the table" : "Show as a table"}
      </button>
      {asTable && (
        <div className={styles.numbers} id={tableId}>
          <table>
            <caption>{title}</caption>
            <thead>
              <tr>
                <th scope="col">
                  {bucket === "day"
                    ? "Day"
                    : bucket === "week"
                      ? "Week"
                      : "Month"}
                </th>
                <th scope="col">Count</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.start}>
                  <th scope="row">{bucketLabel(point.start, bucket)}</th>
                  <td>{point.count.toLocaleString("en-US")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
