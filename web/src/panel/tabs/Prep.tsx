import { useEffect, useRef, useState } from "react";
import { invalidate, send, waitTask } from "../../api";
import type { Prep as PrepPack, Task } from "../../types";
import { Markdown } from "../../ui/Markdown";

type Stage = PrepPack["stage"];

const STAGES: { value: Stage; label: string }[] = [
  { value: "screening", label: "Screening" },
  { value: "interview", label: "Interview" },
  { value: "final", label: "Final" },
];

export function Prep({ applicationId, prep }: { applicationId: number; prep: PrepPack[] }) {
  const latest = prep
    .slice()
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const [stage, setStage] = useState<Stage>(latest?.stage ?? "interview");
  const [building, setBuilding] = useState(false);
  const stop = useRef<(() => void) | null>(null);

  useEffect(
    () => () => {
      stop.current?.();
    },
    [],
  );

  const build = () => {
    setBuilding(true);
    void send<{ task: Task }>("POST", `/api/applications/${applicationId}/prep`, { stage })
      .then((result) => {
        stop.current = waitTask(result.task.id, () => {
          stop.current = null;
          setBuilding(false);
          invalidate("/api/applications");
          invalidate("/api/timeline");
        });
      })
      .catch(() => setBuilding(false));
  };

  return (
    <div className="prep">
      <div className="prep-bar">
        <label>
          <span className="muted">Stage</span>
          <select value={stage} onChange={(event) => setStage(event.target.value as Stage)}>
            {STAGES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="btn btn-primary" onClick={build} disabled={building}>
          {building ? <span className="spinner" aria-hidden="true" /> : null}
          {building ? "Building…" : "Build pack"}
        </button>
      </div>

      {latest ? (
        <section className="pack">
          <div className="muted pack-meta">
            {latest.stage ? `${latest.stage[0].toUpperCase()}${latest.stage.slice(1)}` : "Prep"} ·{" "}
            {latest.model ?? "manual"}
          </div>
          <Markdown text={latest.pack_md} />
        </section>
      ) : (
        <p className="muted">No prep pack yet. Build one for the next stage.</p>
      )}
    </div>
  );
}
