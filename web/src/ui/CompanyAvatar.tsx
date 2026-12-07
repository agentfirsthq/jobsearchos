import { useState } from "react";
import { initial } from "../view/columns";

export function CompanyAvatar({ name }: { name: string | null }) {
  const [failed, setFailed] = useState<string | null>(null);
  if (!name || failed === name) return <span className="av">{initial(name ?? "?")}</span>;
  return (
    <img
      className="av av-logo"
      src={`/api/logo?name=${encodeURIComponent(name)}`}
      alt=""
      loading="lazy"
      onError={() => setFailed(name)}
    />
  );
}
