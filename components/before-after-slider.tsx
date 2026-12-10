'use client';
import { useRef, useState } from 'react';
import { Maximize2 } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';

type Props = {
  beforeSrc: string;
  afterSrc: string;
  beforeDate: string;
  afterDate: string;
};

export function clampPercent(value: number) {
  return Math.min(100, Math.max(0, Math.round(value * 10) / 10));
}

/** Two true-colour pictures of the same box, overlaid; drag the divider to compare them. */
function Comparison({ beforeSrc, afterSrc, beforeDate, afterDate, large = false }: Props & { large?: boolean }) {
  const [position, setPosition] = useState(50);
  const frame = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const moveTo = (clientX: number) => {
    const box = frame.current?.getBoundingClientRect();
    if (box && box.width > 0) setPosition(clampPercent(((clientX - box.left) / box.width) * 100));
  };
  return (
    <div
      ref={frame}
      className={`before-after${large ? ' before-after-large' : ''}`}
      onPointerDown={(event) => {
        dragging.current = true;
        event.currentTarget.setPointerCapture(event.pointerId);
        moveTo(event.clientX);
      }}
      onPointerMove={(event) => {
        if (dragging.current) moveTo(event.clientX);
      }}
      onPointerUp={() => {
        dragging.current = false;
      }}
      onPointerCancel={() => {
        dragging.current = false;
      }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={afterSrc} alt={`After, true colour, ${afterDate}`} draggable={false} />
      <div className="before-after-clip" style={{ clipPath: `inset(0 ${100 - position}% 0 0)` }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={beforeSrc} alt={`Before, true colour, ${beforeDate}`} draggable={false} />
      </div>
      <span className="before-after-label before">BEFORE · {beforeDate}</span>
      <span className="before-after-label after">AFTER · {afterDate}</span>
      <input
        className="before-after-range"
        type="range"
        min={0}
        max={100}
        step={1}
        value={Math.round(position)}
        aria-label="Before and after divider"
        aria-valuetext={`${Math.round(position)}% showing the ${beforeDate} image`}
        onChange={(event) => setPosition(clampPercent(Number(event.target.value)))}
        onKeyDown={(event) => {
          if (event.shiftKey && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) {
            event.preventDefault();
            const sign = event.key === 'ArrowLeft' || event.key === 'ArrowDown' ? -1 : 1;
            setPosition((value) => clampPercent(value + sign * 10));
          }
        }}
      />
      <div className="before-after-handle" style={{ left: `${position}%` }} aria-hidden="true">
        <span>‹ ›</span>
      </div>
    </div>
  );
}

export default function BeforeAfterSlider(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <section className="before-after-card" aria-label="Before and after comparison">
      <div className="before-after-head">
        <h3>Before ↔ After</h3>
        <button type="button" onClick={() => setOpen(true)}>
          <Maximize2 size={16} aria-hidden="true" /> Full screen
        </button>
      </div>
      <Comparison {...props} />
      <p className="module-note">Drag the divider, or focus it and use the arrow keys (Shift for bigger steps).</p>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="image-lightbox before-after-dialog">
          <DialogTitle>
            Before ({props.beforeDate}) ↔ After ({props.afterDate})
          </DialogTitle>
          <DialogDescription>Drag the divider or use the arrow keys to compare the two images.</DialogDescription>
          {open && <Comparison {...props} large />}
        </DialogContent>
      </Dialog>
    </section>
  );
}
