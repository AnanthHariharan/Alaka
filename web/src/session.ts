// The one place api.ts learns about the signed-in session, so the API client never imports the auth provider.
// The real provider registers itself here; with the mock (VITE_AUTH unset) nothing is registered and no header is sent.
export type SessionProblem = "not_invited" | "session_expired";

interface Hooks {
  token: () => Promise<string | null>;
  rejected: (problem: SessionProblem) => void;
}
let hooks: Hooks | null = null;

export function registerSession(h: Hooks | null) { hooks = h; }
export const sessionToken = async (): Promise<string | null> => (hooks ? hooks.token() : null);
/** The server turned a request down for who the visitor is: the provider signs out and the entry page explains. */
export const sessionRejected = (problem: SessionProblem) => { hooks?.rejected(problem); };
