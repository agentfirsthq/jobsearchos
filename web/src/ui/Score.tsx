import type { Verdict } from "../types";
import { scoreTone } from "../view/columns";

export const VERDICT_LABEL: Record<Verdict, string> = {
  shortlist: "Shortlist",
  later: "Later",
  reject: "Reject",
};

export const VERDICT_TONE: Record<Verdict, "violet" | "neutral" | "bad"> = {
  shortlist: "violet",
  later: "neutral",
  reject: "bad",
};

export function Score({ score, verdict }: { score: number | null; verdict?: Verdict | null }) {
  if (score === null && !verdict) return null;
  return (
    <span className="score-line">
      {score !== null ? <span className={`score ${scoreTone(score)}`}>{score.toFixed(1)}</span> : null}
      {verdict ? (
        <span
          className={[
            "badge",
            verdict === "shortlist" ? "badge-violet" : verdict === "reject" ? "badge-bad" : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          {VERDICT_LABEL[verdict]}
        </span>
      ) : null}
    </span>
  );
}

