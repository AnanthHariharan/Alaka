import { type ReactNode, useEffect, useState } from "react";

/** A short confirmation that fades after a few seconds. Returns the element to render and a function to show a message. */
export function useToast(ms = 3500): [ReactNode, (msg: string) => void] {
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), ms);
    return () => clearTimeout(t);
  }, [msg, ms]);
  return [msg ? <div className="toast" role="status"><span>{msg}</span></div> : null, setMsg];
}
