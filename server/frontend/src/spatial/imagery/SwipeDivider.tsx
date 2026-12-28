/**
 * The draggable divider of a swipe comparison. Its parent must be the
 * positioned box being compared: the drag is measured against it.
 */
export function SwipeDivider({ split, onSplit, label }: {
  /** Percent from the left edge. */
  split: number;
  onSplit: (split: number) => void;
  label: string;
}) {
  const move = (value: number) => onSplit(Math.min(98, Math.max(2, value)));

  function splitFromPointer(event: React.PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.parentElement?.getBoundingClientRect();
    if (!rect || rect.width === 0) return;
    move(((event.clientX - rect.left) / rect.width) * 100);
  }

  function onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    splitFromPointer(event);
  }

  function onPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) splitFromPointer(event);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 10 : 2;
    if (event.key === "ArrowLeft") move(split - step);
    else if (event.key === "ArrowRight") move(split + step);
    else if (event.key === "Home") move(2);
    else if (event.key === "End") move(98);
    else return;
    event.preventDefault();
  }

  return (
    <div
      className="map-compare-divider"
      style={{ left: `${split}%` }}
      role="slider"
      tabIndex={0}
      aria-label={label}
      aria-orientation="horizontal"
      aria-valuemin={2}
      aria-valuemax={98}
      aria-valuenow={Math.round(split)}
      aria-valuetext={`${Math.round(split)} percent left`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onKeyDown={onKeyDown}
    >
      <span className="map-compare-grip" aria-hidden="true" />
    </div>
  );
}
