import { Icon } from "./Icon";
import { dismissToast, toasts } from "../store";

export function Toast() {
  const items = toasts.use((state) => state);
  if (items.length === 0) return null;
  return (
    <div className="toasts" role="status" aria-live="polite">
      {items.map((item) => (
        <div key={item.id} className={`toast toast-${item.tone}`}>
          <span>{item.text}</span>
          <button type="button" className="toast-close" onClick={() => dismissToast(item.id)} aria-label="Dismiss">
              <Icon name="close" size={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
