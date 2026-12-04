import { useId, useRef, useState, type PointerEvent } from "react";
import { MoveHorizontal, RotateCcw } from "lucide-react";
import { MotionScene, type Scene } from "./motion-scene";

export function SceneViewer({ scene, label }: { scene: Scene; label: string }) {
  const id = useId();
  const [rotation, setRotation] = useState(0);
  const drag = useRef<{ pointerId: number; x: number; rotation: number } | null>(null);

  function startDrag(event: PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary || event.button !== 0) return;
    drag.current = { pointerId: event.pointerId, x: event.clientX, rotation };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveDrag(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current;
    if (!start || start.pointerId !== event.pointerId) return;
    const degrees = ((event.clientX - start.x) / event.currentTarget.clientWidth) * 360;
    setRotation(Math.max(-180, Math.min(180, Math.round((start.rotation + degrees) / 5) * 5)));
  }

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointerId === event.pointerId) drag.current = null;
  }

  return (
    <div className="signal-scene-viewer" role="group" aria-label={label}>
      <div className="signal-scene-window signal-region" aria-hidden="true" onPointerDown={startDrag}
        onPointerMove={moveDrag} onLostPointerCapture={endDrag}>
        <MotionScene scene={scene} viewAngle={rotation} />
        <span className="signal-drag-hint"><MoveHorizontal size={15} /> Drag to rotate</span>
      </div>
      <div className="signal-scene-controls">
        <label htmlFor={id}>Rotate</label>
        <input id={id} type="range" min={-180} max={180} step={5} value={rotation}
          aria-label={`Rotate ${label}`} aria-valuetext={`${rotation} degrees`}
          onChange={(event) => setRotation(event.currentTarget.valueAsNumber)} />
        <output htmlFor={id} aria-hidden="true">{rotation}°</output>
        <button type="button" aria-label={`Reset ${label} rotation`} title="Reset rotation" onClick={() => setRotation(0)}>
          <RotateCcw size={16} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
